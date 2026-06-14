import os
import json
import zipfile
import tempfile
import pandas as pd
import shapefile
from shapely.geometry import shape, mapping, Point, LineString, Polygon, MultiPoint, MultiLineString, MultiPolygon
from shapely import wkt
import geojson
import gpxpy
from fastkml import kml
from lxml import etree


class GeoDataFrame:
    def __init__(self, data=None, geometry=None, crs=None):
        if data is not None and geometry is not None:
            if isinstance(data, pd.DataFrame):
                self.df = data.copy()
            else:
                self.df = pd.DataFrame(data)
            self._geometry = list(geometry)
        elif data is not None and hasattr(data, 'df') and hasattr(data, '_geometry'):
            self.df = data.df.copy()
            self._geometry = list(data._geometry)
            self.crs = data.crs
            return
        else:
            self.df = pd.DataFrame()
            self._geometry = []
        
        self.crs = crs
        if len(self._geometry) != len(self.df):
            if len(self.df) == 0:
                pass
            else:
                raise ValueError("Geometry length must match DataFrame length")

    @property
    def geometry(self):
        return pd.Series(self._geometry)

    @geometry.setter
    def geometry(self, values):
        self._geometry = list(values)

    @property
    def columns(self):
        return list(self.df.columns)

    @property
    def empty(self):
        return len(self._geometry) == 0 and self.df.empty

    def __len__(self):
        return len(self._geometry)

    def copy(self):
        new_gdf = GeoDataFrame()
        new_gdf.df = self.df.copy()
        new_gdf._geometry = [g for g in self._geometry]
        new_gdf.crs = self.crs
        return new_gdf

    def __getitem__(self, key):
        if isinstance(key, pd.Series) and key.dtype == bool:
            indices = key[key].index.tolist()
            new_gdf = GeoDataFrame()
            new_gdf.df = self.df.iloc[indices].copy()
            new_gdf._geometry = [self._geometry[i] for i in indices]
            new_gdf.crs = self.crs
            return new_gdf
        elif isinstance(key, str):
            if key == 'geometry':
                return pd.Series(self._geometry)
            return self.df[key]
        return self.df[key]

    def __setitem__(self, key, value):
        if key == 'geometry':
            self._geometry = list(value)
        else:
            self.df[key] = value

    def drop(self, columns=None, axis=1):
        new_gdf = self.copy()
        if columns:
            cols = [c for c in columns if c != 'geometry']
            new_gdf.df = new_gdf.df.drop(columns=cols)
        return new_gdf

    def to_json(self):
        features = []
        for i in range(len(self._geometry)):
            geom = self._geometry[i]
            props = self.df.iloc[i].to_dict() if len(self.df) > 0 else {}
            props = {k: (None if pd.isna(v) else v) for k, v in props.items()}
            feature = geojson.Feature(geometry=mapping(geom), properties=props)
            features.append(feature)
        fc = geojson.FeatureCollection(features)
        return geojson.dumps(fc)

    @property
    def total_bounds(self):
        if not self._geometry:
            return (0, 0, 0, 0)
        minx = miny = float('inf')
        maxx = maxy = float('-inf')
        for g in self._geometry:
            b = g.bounds
            minx = min(minx, b[0])
            miny = min(miny, b[1])
            maxx = max(maxx, b[2])
            maxy = max(maxy, b[3])
        return (minx, miny, maxx, maxy)

    @property
    def geom_type(self):
        types = set()
        for g in self._geometry:
            types.add(g.geom_type)
        return list(types)

    def set_crs(self, crs, allow_override=False):
        if self.crs is None or allow_override:
            self.crs = crs
        return self

    def to_crs(self, crs):
        if self.crs == crs:
            return self.copy()
        new_gdf = self.copy()
        new_gdf.crs = crs
        return new_gdf

    def intersects(self, other):
        if hasattr(other, 'geometry'):
            other_geoms = other._geometry if hasattr(other, '_geometry') else other.geometry.tolist()
            result = []
            for g in self._geometry:
                inter = False
                for og in other_geoms:
                    if g.intersects(og):
                        inter = True
                        break
                result.append(inter)
            return pd.Series(result)
        else:
            return pd.Series([g.intersects(other) for g in self._geometry])

    def buffer(self, distance):
        new_gdf = self.copy()
        new_gdf._geometry = [g.buffer(distance) for g in self._geometry]
        return new_gdf

    @property
    def area(self):
        return pd.Series([g.area for g in self._geometry])

    @property
    def length(self):
        return pd.Series([g.length for g in self._geometry])

    @property
    def centroid(self):
        return pd.Series([g.centroid for g in self._geometry])

    def dissolve(self, by=None):
        from shapely.ops import unary_union
        
        if by is None:
            merged = unary_union(self._geometry)
            new_gdf = GeoDataFrame()
            new_gdf.df = pd.DataFrame([{}])
            new_gdf._geometry = [merged]
            new_gdf.crs = self.crs
            return new_gdf
        else:
            groups = {}
            for i in range(len(self.df)):
                key = self.df.iloc[i][by]
                if key not in groups:
                    groups[key] = []
                groups[key].append(self._geometry[i])
            
            rows = []
            geoms = []
            for key, geoms_list in groups.items():
                merged = unary_union(geoms_list)
                rows.append({by: key})
                geoms.append(merged)
            
            new_gdf = GeoDataFrame(pd.DataFrame(rows), geoms, crs=self.crs)
            return new_gdf


def overlay(gdf1, gdf2, how='intersection'):
    from shapely.ops import unary_union
    
    result_geoms = []
    result_props = []
    
    for i, geom1 in enumerate(gdf1._geometry):
        props1 = gdf1.df.iloc[i].to_dict() if len(gdf1.df) > 0 else {}
        
        for j, geom2 in enumerate(gdf2._geometry):
            props2 = gdf2.df.iloc[j].to_dict() if len(gdf2.df) > 0 else {}
            
            if how == 'intersection':
                if geom1.intersects(geom2):
                    inter = geom1.intersection(geom2)
                    if not inter.is_empty:
                        result_geoms.append(inter)
                        merged_props = {**props1, **{f'{k}_2': v for k, v in props2.items()}}
                        result_props.append(merged_props)
            
            elif how == 'union':
                if geom1.intersects(geom2):
                    union = geom1.union(geom2)
                    result_geoms.append(union)
                    merged_props = {**props1, **{f'{k}_2': v for k, v in props2.items()}}
                    result_props.append(merged_props)
            
            elif how == 'difference':
                diff = geom1.difference(geom2)
                if not diff.is_empty:
                    result_geoms.append(diff)
                    result_props.append(props1.copy())
            
            elif how == 'symmetric_difference':
                if geom1.intersects(geom2):
                    sym_diff = geom1.symmetric_difference(geom2)
                    if not sym_diff.is_empty:
                        result_geoms.append(sym_diff)
                        result_props.append(props1.copy())
    
    result_gdf = GeoDataFrame(pd.DataFrame(result_props), result_geoms, crs=gdf1.crs)
    return result_gdf


def sjoin(gdf1, gdf2, how='inner', predicate='intersects'):
    result_props = []
    result_geoms = []
    
    for i, geom1 in enumerate(gdf1._geometry):
        props1 = gdf1.df.iloc[i].to_dict() if len(gdf1.df) > 0 else {}
        matched = False
        
        for j, geom2 in enumerate(gdf2._geometry):
            props2 = gdf2.df.iloc[j].to_dict() if len(gdf2.df) > 0 else {}
            
            match = False
            if predicate == 'intersects':
                match = geom1.intersects(geom2)
            elif predicate == 'contains':
                match = geom1.contains(geom2)
            elif predicate == 'within':
                match = geom1.within(geom2)
            
            if match:
                matched = True
                merged_props = {**props1, **{f'right_{k}': v for k, v in props2.items()}}
                result_props.append(merged_props)
                result_geoms.append(geom1)
        
        if how == 'left' and not matched:
            result_props.append(props1.copy())
            result_geoms.append(geom1)
    
    result_gdf = GeoDataFrame(pd.DataFrame(result_props), result_geoms, crs=gdf1.crs)
    return result_gdf


class GeoParser:
    SUPPORTED_FORMATS = {
        '.geojson': 'GeoJSON',
        '.json': 'GeoJSON',
        '.shp': 'Shapefile',
        '.kml': 'KML',
        '.gpx': 'GPX'
    }

    def __init__(self, filepath):
        self.filepath = filepath
        self.gdf = None
        self._parse()

    def _parse(self):
        ext = os.path.splitext(self.filepath)[1].lower()
        
        if ext == '.zip':
            self._parse_zip()
        elif ext in ['.geojson', '.json']:
            self._parse_geojson()
        elif ext == '.shp':
            self._parse_shapefile()
        elif ext == '.kml':
            self._parse_kml()
        elif ext == '.gpx':
            self._parse_gpx()
        else:
            raise ValueError(f"不支持的文件格式: {ext}")

    def _parse_zip(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            with zipfile.ZipFile(self.filepath, 'r') as zf:
                zf.extractall(tmpdir)
            
            shp_files = [f for f in os.listdir(tmpdir) if f.lower().endswith('.shp')]
            if shp_files:
                self.filepath = os.path.join(tmpdir, shp_files[0])
                self._parse_shapefile()
                return
            
            for f in os.listdir(tmpdir):
                ext = os.path.splitext(f)[1].lower()
                if ext in self.SUPPORTED_FORMATS:
                    self.filepath = os.path.join(tmpdir, f)
                    self._parse()
                    return
            
            raise ValueError("ZIP包中未找到支持的地理数据文件")

    def _parse_geojson(self):
        with open(self.filepath, 'r', encoding='utf-8') as f:
            data = geojson.load(f)
        
        features = data.get('features', []) if hasattr(data, 'get') else data.features
        
        geoms = []
        props_list = []
        
        for feature in features:
            geom = shape(feature.geometry)
            props = feature.properties or {}
            geoms.append(geom)
            props_list.append(props)
        
        self.gdf = GeoDataFrame(pd.DataFrame(props_list), geoms, crs='EPSG:4326')

    def _parse_shapefile(self):
        sf = shapefile.Reader(self.filepath)
        fields = [f[0] for f in sf.fields[1:]]
        
        geoms = []
        props_list = []
        
        for shape_record in sf.shapeRecords():
            s = shape_record.shape
            rec = shape_record.record
            
            if s.shapeType in [1, 11, 21]:
                if len(s.points) == 1:
                    geom = Point(s.points[0])
                else:
                    geom = MultiPoint([Point(p) for p in s.points])
            elif s.shapeType in [3, 13, 23]:
                if len(s.parts) == 1:
                    geom = LineString(s.points)
                else:
                    lines = []
                    for i in range(len(s.parts)):
                        start = s.parts[i]
                        end = s.parts[i+1] if i+1 < len(s.parts) else len(s.points)
                        lines.append(LineString(s.points[start:end]))
                    geom = MultiLineString(lines)
            elif s.shapeType in [5, 15, 25]:
                if len(s.parts) == 1:
                    geom = Polygon(s.points)
                else:
                    rings = []
                    for i in range(len(s.parts)):
                        start = s.parts[i]
                        end = s.parts[i+1] if i+1 < len(s.parts) else len(s.points)
                        rings.append(s.points[start:end])
                    
                    if rings:
                        geom = Polygon(rings[0], rings[1:])
                    else:
                        continue
            else:
                continue
            
            props = {}
            for i, field in enumerate(fields):
                val = rec[i]
                if isinstance(val, bytes):
                    val = val.decode('utf-8', errors='ignore')
                props[field] = val
            
            geoms.append(geom)
            props_list.append(props)
        
        self.gdf = GeoDataFrame(pd.DataFrame(props_list), geoms)
        
        prj_file = os.path.splitext(self.filepath)[0] + '.prj'
        if os.path.exists(prj_file):
            try:
                with open(prj_file, 'r') as f:
                    prj_text = f.read()
                self.gdf.crs = prj_text.strip()
            except:
                self.gdf.crs = 'EPSG:4326'
        else:
            self.gdf.crs = 'EPSG:4326'

    def _parse_kml(self):
        try:
            with open(self.filepath, 'rb') as f:
                doc = f.read()
            
            k = kml.KML()
            k.from_string(doc)
            
            geoms = []
            props_list = []
            
            def extract_features(features):
                for feature in features:
                    if hasattr(feature, 'features'):
                        extract_features(feature.features())
                    else:
                        geom = feature.geometry
                        if geom:
                            props = {}
                            if hasattr(feature, 'name') and feature.name:
                                props['name'] = feature.name
                            if hasattr(feature, 'description') and feature.description:
                                props['description'] = feature.description
                            if hasattr(feature, 'extended_data') and feature.extended_data:
                                for elem in feature.extended_data.elements:
                                    if hasattr(elem, 'name') and hasattr(elem, 'value'):
                                        props[elem.name] = elem.value
                            
                            if hasattr(geom, 'geoms'):
                                shapely_geoms = [shape(geometry.__geo_interface__) if hasattr(geometry, '__geo_interface__') else geometry for geometry in geom.geoms]
                                if isinstance(geom, kml.kml.MultiGeometry):
                                    pass
                                geoms.append(shape(geom.__geo_interface__) if hasattr(geom, '__geo_interface__') else geom)
                            else:
                                geoms.append(shape(geom.__geo_interface__) if hasattr(geom, '__geo_interface__') else geom)
                            props_list.append(props)
            
            for feature in k.features():
                extract_features([feature])
            
            if geoms:
                self.gdf = GeoDataFrame(pd.DataFrame(props_list), geoms, crs='EPSG:4326')
            else:
                raise ValueError("KML文件中未找到有效要素")
        except Exception as e:
            self._parse_kml_simple()

    def _parse_kml_simple(self):
        tree = etree.parse(self.filepath)
        root = tree.getroot()
        
        ns = {'kml': 'http://www.opengis.net/kml/2.2'}
        
        geoms = []
        props_list = []
        
        for placemark in root.findall('.//kml:Placemark', ns):
            name_elem = placemark.find('kml:name', ns)
            name = name_elem.text if name_elem is not None else ''
            
            desc_elem = placemark.find('kml:description', ns)
            description = desc_elem.text if desc_elem is not None else ''
            
            point = placemark.find('.//kml:Point/kml:coordinates', ns)
            line = placemark.find('.//kml:LineString/kml:coordinates', ns)
            polygon = placemark.find('.//kml:Polygon/kml:outerBoundaryIs/kml:LinearRing/kml:coordinates', ns)
            
            geom = None
            if point is not None and point.text:
                coords = point.text.strip().split(',')
                if len(coords) >= 2:
                    geom = Point(float(coords[0]), float(coords[1]))
            elif line is not None and line.text:
                coord_list = []
                for coord_str in line.text.strip().split():
                    coords = coord_str.split(',')
                    if len(coords) >= 2:
                        coord_list.append((float(coords[0]), float(coords[1])))
                if len(coord_list) >= 2:
                    geom = LineString(coord_list)
            elif polygon is not None and polygon.text:
                coord_list = []
                for coord_str in polygon.text.strip().split():
                    coords = coord_str.split(',')
                    if len(coords) >= 2:
                        coord_list.append((float(coords[0]), float(coords[1])))
                if len(coord_list) >= 3:
                    geom = Polygon(coord_list)
            
            if geom:
                geoms.append(geom)
                props_list.append({'name': name, 'description': description})
        
        if geoms:
            self.gdf = GeoDataFrame(pd.DataFrame(props_list), geoms, crs='EPSG:4326')
        else:
            raise ValueError("KML文件中未找到有效要素")

    def _parse_gpx(self):
        with open(self.filepath, 'r', encoding='utf-8') as f:
            gpx = gpxpy.parse(f)
        
        geoms = []
        props_list = []
        
        for track in gpx.tracks:
            for segment in track.segments:
                if len(segment.points) >= 2:
                    coords = [(p.longitude, p.latitude) for p in segment.points]
                    geom = LineString(coords)
                    props = {
                        'name': track.name or '',
                        'type': 'track',
                        'length_2d': segment.length_2d(),
                    }
                    geoms.append(geom)
                    props_list.append(props)
                elif len(segment.points) == 1:
                    p = segment.points[0]
                    geom = Point(p.longitude, p.latitude)
                    props = {
                        'name': track.name or '',
                        'type': 'track_point',
                        'elevation': p.elevation or 0,
                    }
                    geoms.append(geom)
                    props_list.append(props)
        
        for waypoint in gpx.waypoints:
            geom = Point(waypoint.longitude, waypoint.latitude)
            props = {
                'name': waypoint.name or '',
                'type': 'waypoint',
                'elevation': waypoint.elevation or 0,
                'description': waypoint.description or '',
            }
            geoms.append(geom)
            props_list.append(props)
        
        if geoms:
            self.gdf = GeoDataFrame(pd.DataFrame(props_list), geoms, crs='EPSG:4326')
        else:
            raise ValueError("GPX文件中未找到有效要素")

    def get_info(self):
        if self.gdf is None or self.gdf.empty:
            return None
        
        geom_types = self.gdf.geom_type
        geom_type_map = {
            'Point': '点',
            'MultiPoint': '点',
            'LineString': '线',
            'MultiLineString': '线',
            'Polygon': '面',
            'MultiPolygon': '面',
            'GeometryCollection': '几何集合'
        }
        feature_types = list(set([geom_type_map.get(gt, gt) for gt in geom_types]))
        
        bounds = self.gdf.total_bounds
        crs_info = self.gdf.crs
        
        fields = []
        for col in self.gdf.df.columns:
            dtype = str(self.gdf.df[col].dtype)
            fields.append({
                'name': col,
                'type': dtype
            })
        
        return {
            'feature_count': len(self.gdf),
            'feature_types': feature_types,
            'geometry_types': geom_types,
            'fields': fields,
            'bounds': {
                'minx': float(bounds[0]),
                'miny': float(bounds[1]),
                'maxx': float(bounds[2]),
                'maxy': float(bounds[3])
            },
            'crs': {
                'epsg': None,
                'name': str(crs_info) if crs_info else 'Unknown',
                'proj4': ''
            }
        }

    def to_geojson(self):
        if self.gdf is None:
            return None
        return json.loads(self.gdf.to_json())

    def get_geodataframe(self):
        return self.gdf.copy()
