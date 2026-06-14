import os
import json
import tempfile
import zipfile
import pandas as pd
from shapely.geometry import mapping, Point, LineString, Polygon
import shapefile
import geojson
import topojson as tp
import sqlite3


class GeoConverter:
    OUTPUT_FORMATS = ['geojson', 'topojson', 'csv', 'sqlite', 'gpkg', 'shp', 'kml', 'gpx']

    def __init__(self, gdf):
        self.gdf = gdf

    def convert(self, output_format, output_path=None, filename_prefix='output'):
        output_format = output_format.lower()
        
        if output_format not in self.OUTPUT_FORMATS:
            raise ValueError(f"不支持的输出格式: {output_format}")

        if output_path is None:
            output_path = tempfile.mkdtemp()

        method_name = f'_to_{output_format}'
        if hasattr(self, method_name):
            return getattr(self, method_name)(output_path, filename_prefix)
        else:
            raise ValueError(f"转换方法未实现: {output_format}")

    def _to_geojson(self, output_path, prefix):
        filename = f"{prefix}.geojson"
        filepath = os.path.join(output_path, filename)
        
        with open(filepath, 'w', encoding='utf-8') as f:
            f.write(self.gdf.to_json())
        
        return [filepath]

    def _to_topojson(self, output_path, prefix):
        filename = f"{prefix}.topojson"
        filepath = os.path.join(output_path, filename)
        
        features = []
        for i in range(len(self.gdf._geometry)):
            geom = self.gdf._geometry[i]
            props = self.gdf.df.iloc[i].to_dict() if len(self.gdf.df) > 0 else {}
            props = {k: (None if pd.isna(v) else v) for k, v in props.items()}
            feature = geojson.Feature(geometry=mapping(geom), properties=props)
            features.append(feature)
        fc = geojson.FeatureCollection(features)
        
        try:
            topo = tp.Topology(fc, prequantize=False)
            topo_data = topo.to_json()
            
            with open(filepath, 'w', encoding='utf-8') as f:
                f.write(topo_data)
        except Exception as e:
            with open(filepath, 'w', encoding='utf-8') as f:
                json.dump({"type": "Topology", "objects": {"data": fc}, "arcs": []}, f)
        
        return [filepath]

    def _to_csv(self, output_path, prefix):
        filename = f"{prefix}.csv"
        filepath = os.path.join(output_path, filename)
        
        df = self.gdf.df.copy()
        df['longitude'] = [g.centroid.x for g in self.gdf._geometry]
        df['latitude'] = [g.centroid.y for g in self.gdf._geometry]
        df['geometry_wkt'] = [g.wkt for g in self.gdf._geometry]
        
        df.to_csv(filepath, index=False, encoding='utf-8-sig')
        
        return [filepath]

    def _to_sqlite(self, output_path, prefix):
        return self._to_geopackage(output_path, prefix, use_sqlite_ext=True)

    def _to_gpkg(self, output_path, prefix):
        return self._to_geopackage(output_path, prefix, use_sqlite_ext=False)

    def _to_geopackage(self, output_path, prefix, use_sqlite_ext=False):
        ext = '.sqlite' if use_sqlite_ext else '.gpkg'
        filename = f"{prefix}{ext}"
        filepath = os.path.join(output_path, filename)
        
        if os.path.exists(filepath):
            os.remove(filepath)
        
        conn = sqlite3.connect(filepath)
        cursor = conn.cursor()
        
        cursor.execute('PRAGMA journal_mode = WAL')
        
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS gpkg_spatial_ref_sys (
                srs_name TEXT NOT NULL,
                srs_id INTEGER NOT NULL PRIMARY KEY,
                organization TEXT NOT NULL,
                organization_coordsys_id INTEGER NOT NULL,
                definition TEXT NOT NULL,
                description TEXT
            )
        ''')
        
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS gpkg_contents (
                table_name TEXT NOT NULL PRIMARY KEY,
                data_type TEXT NOT NULL,
                identifier TEXT UNIQUE,
                description TEXT DEFAULT '',
                last_change TEXT NOT NULL,
                min_x DOUBLE,
                min_y DOUBLE,
                max_x DOUBLE,
                max_y DOUBLE,
                srs_id INTEGER,
                FOREIGN KEY (srs_id) REFERENCES gpkg_spatial_ref_sys(srs_id)
            )
        ''')
        
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS gpkg_geometry_columns (
                table_name TEXT NOT NULL,
                column_name TEXT NOT NULL,
                geometry_type_name TEXT NOT NULL,
                srs_id INTEGER NOT NULL,
                z INTEGER NOT NULL DEFAULT 0,
                m INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (table_name, column_name),
                FOREIGN KEY (table_name) REFERENCES gpkg_contents(table_name)
            )
        ''')
        
        wgs84_wkt = 'GEOGCS["WGS 84",DATUM["WGS_1984",SPHEROID["WGS 84",6378137,298.257223563,AUTHORITY["EPSG","7030"]],AUTHORITY["EPSG","6326"]],PRIMEM["Greenwich",0,AUTHORITY["EPSG","8901"]],UNIT["degree",0.0174532925199433,AUTHORITY["EPSG","9122"]],AUTHORITY["EPSG","4326"]]'
        cursor.execute('''
            INSERT OR IGNORE INTO gpkg_spatial_ref_sys 
            (srs_name, srs_id, organization, organization_coordsys_id, definition, description)
            VALUES (?, ?, ?, ?, ?, ?)
        ''', ('WGS 84', 4326, 'EPSG', 4326, wgs84_wkt, 'World Geodetic System 1984'))
        
        columns = list(self.gdf.df.columns)
        col_defs = []
        col_defs.append('fid INTEGER PRIMARY KEY AUTOINCREMENT')
        col_defs.append('geom BLOB')
        
        for col in columns:
            dtype = 'TEXT'
            if self.gdf.df[col].dtype in ['int64', 'int32']:
                dtype = 'INTEGER'
            elif self.gdf.df[col].dtype in ['float64', 'float32']:
                dtype = 'REAL'
            safe_col = f'"{col}"'
            col_defs.append(f'{safe_col} {dtype}')
        
        safe_table = f'"{prefix}"'
        create_sql = f'CREATE TABLE {safe_table} ({", ".join(col_defs)})'
        cursor.execute(create_sql)
        
        from shapely.geometry import mapping
        import struct
        
        geom_types = set()
        bounds = [float('inf'), float('inf'), float('-inf'), float('-inf')]
        
        for geom in self.gdf._geometry:
            gtype = geom.geom_type
            if gtype.startswith('Multi'):
                gtype = gtype[5:]
            geom_types.add(gtype)
            
            b = geom.bounds
            bounds[0] = min(bounds[0], b[0])
            bounds[1] = min(bounds[1], b[1])
            bounds[2] = max(bounds[2], b[2])
            bounds[3] = max(bounds[3], b[3])
        
        main_geom_type = list(geom_types)[0] if len(geom_types) == 1 else 'Geometry'
        
        import datetime
        now = datetime.datetime.utcnow().strftime('%Y-%m-%dT%H:%M:%S.%fZ')
        cursor.execute('''
            INSERT OR IGNORE INTO gpkg_contents 
            (table_name, data_type, identifier, description, last_change, min_x, min_y, max_x, max_y, srs_id)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''', (prefix, 'features', prefix, f'Exported {prefix}', now, 
              bounds[0], bounds[1], bounds[2], bounds[3], 4326))
        
        cursor.execute('''
            INSERT OR IGNORE INTO gpkg_geometry_columns
            (table_name, column_name, geometry_type_name, srs_id, z, m)
            VALUES (?, ?, ?, ?, ?, ?)
        ''', (prefix, 'geom', main_geom_type, 4326, 0, 0))
        
        def encode_geometry(geom, srs_id=4326):
            wkb = geom.wkb
            
            header = bytearray()
            header.append(0x47)
            header.append(0x50)
            header.append(0x00)
            header.append(0x01)
            header.extend(struct.pack('<I', srs_id))
            header.extend(struct.pack('<d', 0.0))
            header.extend(struct.pack('<d', 0.0))
            header.extend(struct.pack('<d', 0.0))
            header.extend(struct.pack('<d', 0.0))
            
            envelope_len = 32
            flags = 0x01 | 0x10
            
            header[3] = flags
            result = bytes(header) + wkb
            return result
        
        for i in range(len(self.gdf._geometry)):
            geom = self.gdf._geometry[i]
            props = self.gdf.df.iloc[i].to_dict() if len(self.gdf.df) > 0 else {}
            
            placeholders = ['?'] * (len(columns) + 1)
            col_names = ['geom'] + [f'"{c}"' for c in columns]
            geom_blob = encode_geometry(geom)
            values = [geom_blob] + [props.get(k) for k in columns]
            
            insert_sql = f'INSERT INTO {safe_table} ({", ".join(col_names)}) VALUES ({", ".join(placeholders)})'
            cursor.execute(insert_sql, values)
        
        try:
            cursor.execute(f'SELECT CreateSpatialIndex("{prefix}", "geom")')
        except:
            try:
                rtree_table = f'rtree_{prefix}_geom'
                cursor.execute(f'CREATE VIRTUAL TABLE IF NOT EXISTS {rtree_table} USING rtree(id, minx, maxx, miny, maxy)')
                cursor.execute(f'''
                    INSERT OR REPLACE INTO {rtree_table} (id, minx, maxx, miny, maxy)
                    SELECT fid, 
                           ST_MinX(geom), ST_MaxX(geom), 
                           ST_MinY(geom), ST_MaxY(geom)
                    FROM "{prefix}"
                ''')
            except:
                pass
        
        conn.commit()
        conn.close()
        
        return [filepath]

    def _to_shp(self, output_path, prefix):
        shp_dir = os.path.join(output_path, prefix)
        os.makedirs(shp_dir, exist_ok=True)
        
        result_files = []
        
        geom_groups = {}
        for i in range(len(self.gdf._geometry)):
            geom = self.gdf._geometry[i]
            props = self.gdf.df.iloc[i].to_dict() if len(self.gdf.df) > 0 else {}
            
            base_type = geom.geom_type
            if base_type.startswith('Multi'):
                base_type = base_type[5:]
            
            if base_type not in geom_groups:
                geom_groups[base_type] = {'geoms': [], 'props': []}
            geom_groups[base_type]['geoms'].append(geom)
            geom_groups[base_type]['props'].append(props)
        
        columns = list(self.gdf.df.columns)
        
        for base_type, group in geom_groups.items():
            shp_name = f"{prefix}_{base_type.lower()}"
            filepath = os.path.join(shp_dir, f"{shp_name}.shp")
            
            w = shapefile.Writer(filepath)
            
            if base_type == 'Point':
                w.shapeType = shapefile.POINT
            elif base_type == 'LineString':
                w.shapeType = shapefile.POLYLINE
            elif base_type == 'Polygon':
                w.shapeType = shapefile.POLYGON
            else:
                continue
            
            for col in columns:
                col_name = str(col)[:10]
                dtype = 'C'
                if self.gdf.df[col].dtype in ['int64', 'int32']:
                    dtype = 'N'
                elif self.gdf.df[col].dtype in ['float64', 'float32']:
                    dtype = 'F'
                w.field(col_name, dtype)
            
            for i, geom in enumerate(group['geoms']):
                props = group['props'][i]
                
                if base_type == 'Point':
                    if geom.geom_type == 'Point':
                        w.point(geom.x, geom.y)
                    else:
                        for p in geom.geoms:
                            w.point(p.x, p.y)
                            record_vals = []
                            for col in columns:
                                val = props.get(col, '')
                                if val is None or (isinstance(val, float) and pd.isna(val)):
                                    val = ''
                                record_vals.append(val)
                            w.record(*record_vals)
                        continue
                elif base_type == 'LineString':
                    if geom.geom_type == 'LineString':
                        w.line([list(geom.coords)])
                    else:
                        lines = [list(line.coords) for line in geom.geoms]
                        w.line(lines)
                elif base_type == 'Polygon':
                    if geom.geom_type == 'Polygon':
                        w.poly([list(geom.exterior.coords)])
                    else:
                        polys = [list(poly.exterior.coords) for poly in geom.geoms]
                        w.poly(polys)
                
                record_vals = []
                for col in columns:
                    val = props.get(col, '')
                    if val is None or (isinstance(val, float) and pd.isna(val)):
                        val = ''
                    record_vals.append(val)
                w.record(*record_vals)
            
            w.close()
            
            prj_file = os.path.join(shp_dir, f"{shp_name}.prj")
            with open(prj_file, 'w') as f:
                f.write('GEOGCS["GCS_WGS_1984",DATUM["D_WGS_1984",SPHEROID["WGS_1984",6378137.0,298.257223563]],PRIMEM["Greenwich",0.0],UNIT["Degree",0.0174532925199433]]')
        
        for f in os.listdir(shp_dir):
            result_files.append(os.path.join(shp_dir, f))
        
        return result_files

    def _to_kml(self, output_path, prefix):
        filename = f"{prefix}.kml"
        filepath = os.path.join(output_path, filename)
        
        self._generate_kml_manual(filepath)
        
        return [filepath]

    def _generate_kml_manual(self, filepath):
        kml_content = '''<?xml version="1.0" encoding="UTF-8"?>
<kml xmlns="http://www.opengis.net/kml/2.2">
<Document>
<name>Export</name>
'''
        for i in range(len(self.gdf._geometry)):
            geom = self.gdf._geometry[i]
            props = self.gdf.df.iloc[i].to_dict() if len(self.gdf.df) > 0 else {}
            name = str(props.get('name', f'feature_{i}'))
            
            desc_parts = []
            for k, v in props.items():
                if k != 'name' and v is not None and not (isinstance(v, float) and pd.isna(v)):
                    desc_parts.append(f'{k}: {v}')
            description = '<br>'.join(desc_parts)
            
            if geom.geom_type == 'Point':
                coords = f"{geom.x},{geom.y},0"
                kml_content += f'''<Placemark>
<name>{name}</name>
<description><![CDATA[{description}]]></description>
<Point>
<coordinates>{coords}</coordinates>
</Point>
</Placemark>
'''
            elif geom.geom_type == 'MultiPoint':
                for p in geom.geoms:
                    coords = f"{p.x},{p.y},0"
                    kml_content += f'''<Placemark>
<name>{name}</name>
<description><![CDATA[{description}]]></description>
<Point>
<coordinates>{coords}</coordinates>
</Point>
</Placemark>
'''
            elif geom.geom_type == 'LineString':
                coords = ' '.join([f"{x},{y},0" for x, y in geom.coords])
                kml_content += f'''<Placemark>
<name>{name}</name>
<description><![CDATA[{description}]]></description>
<LineString>
<coordinates>{coords}</coordinates>
</LineString>
</Placemark>
'''
            elif geom.geom_type == 'MultiLineString':
                for line in geom.geoms:
                    coords = ' '.join([f"{x},{y},0" for x, y in line.coords])
                    kml_content += f'''<Placemark>
<name>{name}</name>
<description><![CDATA[{description}]]></description>
<LineString>
<coordinates>{coords}</coordinates>
</LineString>
</Placemark>
'''
            elif geom.geom_type == 'Polygon':
                coords = ' '.join([f"{x},{y},0" for x, y in geom.exterior.coords])
                kml_content += f'''<Placemark>
<name>{name}</name>
<description><![CDATA[{description}]]></description>
<Polygon>
<outerBoundaryIs><LinearRing>
<coordinates>{coords}</coordinates>
</LinearRing></outerBoundaryIs>
</Polygon>
</Placemark>
'''
            elif geom.geom_type == 'MultiPolygon':
                for poly in geom.geoms:
                    coords = ' '.join([f"{x},{y},0" for x, y in poly.exterior.coords])
                    kml_content += f'''<Placemark>
<name>{name}</name>
<description><![CDATA[{description}]]></description>
<Polygon>
<outerBoundaryIs><LinearRing>
<coordinates>{coords}</coordinates>
</LinearRing></outerBoundaryIs>
</Polygon>
</Placemark>
'''
        
        kml_content += '</Document>\n</kml>'
        
        with open(filepath, 'w', encoding='utf-8') as f:
            f.write(kml_content)

    def _to_gpx(self, output_path, prefix):
        filename = f"{prefix}.gpx"
        filepath = os.path.join(output_path, filename)
        
        gpx_content = '''<?xml version="1.0" encoding="UTF-8"?>
<gpx version="1.1" creator="GeoConvertCenter">
'''
        
        for i in range(len(self.gdf._geometry)):
            geom = self.gdf._geometry[i]
            props = self.gdf.df.iloc[i].to_dict() if len(self.gdf.df) > 0 else {}
            name = str(props.get('name', f'feature_{i}'))
            elev = props.get('elevation', 0) or 0
            
            if geom.geom_type == 'Point':
                gpx_content += f'<wpt lat="{geom.y}" lon="{geom.x}">\n'
                gpx_content += f'<name>{name}</name>\n'
                gpx_content += f'<ele>{elev}</ele>\n'
                gpx_content += '</wpt>\n'
            elif geom.geom_type == 'MultiPoint':
                for p in geom.geoms:
                    gpx_content += f'<wpt lat="{p.y}" lon="{p.x}">\n'
                    gpx_content += f'<name>{name}</name>\n'
                    gpx_content += f'<ele>{elev}</ele>\n'
                    gpx_content += '</wpt>\n'
            elif geom.geom_type == 'LineString':
                gpx_content += '<trk>\n'
                gpx_content += f'<name>{name}</name>\n'
                gpx_content += '<trkseg>\n'
                for coord in geom.coords:
                    gpx_content += f'<trkpt lat="{coord[1]}" lon="{coord[0]}">\n'
                    gpx_content += '</trkpt>\n'
                gpx_content += '</trkseg>\n'
                gpx_content += '</trk>\n'
            elif geom.geom_type == 'MultiLineString':
                for line in geom.geoms:
                    gpx_content += '<trk>\n'
                    gpx_content += f'<name>{name}</name>\n'
                    gpx_content += '<trkseg>\n'
                    for coord in line.coords:
                        gpx_content += f'<trkpt lat="{coord[1]}" lon="{coord[0]}">\n'
                        gpx_content += '</trkpt>\n'
                    gpx_content += '</trkseg>\n'
                    gpx_content += '</trk>\n'
        
        gpx_content += '</gpx>'
        
        with open(filepath, 'w', encoding='utf-8') as f:
            f.write(gpx_content)
        
        return [filepath]

    def convert_multiple(self, formats, output_path=None, prefix='output'):
        all_files = []
        for fmt in formats:
            files = self.convert(fmt, output_path, prefix)
            all_files.extend(files)
        return all_files

    @staticmethod
    def zip_files(file_list, zip_path, zip_name=None):
        if zip_name is None:
            zip_name = 'result.zip'
        
        zip_filepath = os.path.join(zip_path, zip_name)
        
        with zipfile.ZipFile(zip_filepath, 'w', zipfile.ZIP_DEFLATED) as zf:
            for f in file_list:
                if os.path.isfile(f):
                    arcname = os.path.basename(f)
                    zf.write(f, arcname)
                elif os.path.isdir(f):
                    for root, dirs, files in os.walk(f):
                        for file in files:
                            filepath = os.path.join(root, file)
                            arcname = os.path.relpath(filepath, os.path.dirname(f))
                            zf.write(filepath, arcname)
        
        return zip_filepath
