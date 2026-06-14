import math
from shapely.geometry import Point, LineString, Polygon, MultiPoint, MultiLineString, MultiPolygon
from .parser import GeoDataFrame


class CoordTransformer:
    PI = 3.14159265358979324
    A = 6378245.0
    EE = 0.00669342162296594323
    X_PI = PI * 3000.0 / 180.0

    COORD_SYSTEMS = ['WGS84', 'GCJ02', 'BD09']

    def __init__(self, from_sys='WGS84', to_sys='GCJ02'):
        self.from_sys = from_sys.upper()
        self.to_sys = to_sys.upper()
        
        if self.from_sys not in self.COORD_SYSTEMS:
            raise ValueError(f"不支持的源坐标系: {from_sys}")
        if self.to_sys not in self.COORD_SYSTEMS:
            raise ValueError(f"不支持的目标坐标系: {to_sys}")

    def transform(self, lon, lat):
        if self.from_sys == self.to_sys:
            return lon, lat
        
        if self.from_sys == 'WGS84' and self.to_sys == 'GCJ02':
            return self._wgs84_to_gcj02(lon, lat)
        elif self.from_sys == 'GCJ02' and self.to_sys == 'WGS84':
            return self._gcj02_to_wgs84(lon, lat)
        elif self.from_sys == 'GCJ02' and self.to_sys == 'BD09':
            return self._gcj02_to_bd09(lon, lat)
        elif self.from_sys == 'BD09' and self.to_sys == 'GCJ02':
            return self._bd09_to_gcj02(lon, lat)
        elif self.from_sys == 'WGS84' and self.to_sys == 'BD09':
            lon_gcj, lat_gcj = self._wgs84_to_gcj02(lon, lat)
            return self._gcj02_to_bd09(lon_gcj, lat_gcj)
        elif self.from_sys == 'BD09' and self.to_sys == 'WGS84':
            lon_gcj, lat_gcj = self._bd09_to_gcj02(lon, lat)
            return self._gcj02_to_wgs84(lon_gcj, lat_gcj)
        else:
            raise ValueError(f"不支持的转换: {self.from_sys} -> {self.to_sys}")

    def _out_of_china(self, lon, lat):
        if lon < 72.004 or lon > 137.8347:
            return True
        if lat < 0.8293 or lat > 55.8271:
            return True
        return False

    def _transform_lat(self, x, y):
        ret = -100.0 + 2.0 * x + 3.0 * y + 0.2 * y * y + 0.1 * x * y + 0.2 * math.sqrt(abs(x))
        ret += (20.0 * math.sin(6.0 * x * self.PI) + 20.0 * math.sin(2.0 * x * self.PI)) * 2.0 / 3.0
        ret += (20.0 * math.sin(y * self.PI) + 40.0 * math.sin(y / 3.0 * self.PI)) * 2.0 / 3.0
        ret += (160.0 * math.sin(y / 12.0 * self.PI) + 320 * math.sin(y * self.PI / 30.0)) * 2.0 / 3.0
        return ret

    def _transform_lon(self, x, y):
        ret = 300.0 + x + 2.0 * y + 0.1 * x * x + 0.1 * x * y + 0.1 * math.sqrt(abs(x))
        ret += (20.0 * math.sin(6.0 * x * self.PI) + 20.0 * math.sin(2.0 * x * self.PI)) * 2.0 / 3.0
        ret += (20.0 * math.sin(x * self.PI) + 40.0 * math.sin(x / 3.0 * self.PI)) * 2.0 / 3.0
        ret += (150.0 * math.sin(x / 12.0 * self.PI) + 300.0 * math.sin(x / 30.0 * self.PI)) * 2.0 / 3.0
        return ret

    def _wgs84_to_gcj02(self, lon, lat):
        if self._out_of_china(lon, lat):
            return lon, lat
        
        dlat = self._transform_lat(lon - 105.0, lat - 35.0)
        dlon = self._transform_lon(lon - 105.0, lat - 35.0)
        
        radlat = lat / 180.0 * self.PI
        magic = math.sin(radlat)
        magic = 1 - self.EE * magic * magic
        sqrtmagic = math.sqrt(magic)
        
        dlat = (dlat * 180.0) / ((self.A * (1 - self.EE)) / (magic * sqrtmagic) * self.PI)
        dlon = (dlon * 180.0) / (self.A / sqrtmagic * math.cos(radlat) * self.PI)
        
        mglat = lat + dlat
        mglon = lon + dlon
        
        return mglon, mglat

    def _gcj02_to_wgs84(self, lon, lat):
        if self._out_of_china(lon, lat):
            return lon, lat
        
        dlat = self._transform_lat(lon - 105.0, lat - 35.0)
        dlon = self._transform_lon(lon - 105.0, lat - 35.0)
        
        radlat = lat / 180.0 * self.PI
        magic = math.sin(radlat)
        magic = 1 - self.EE * magic * magic
        sqrtmagic = math.sqrt(magic)
        
        dlat = (dlat * 180.0) / ((self.A * (1 - self.EE)) / (magic * sqrtmagic) * self.PI)
        dlon = (dlon * 180.0) / (self.A / sqrtmagic * math.cos(radlat) * self.PI)
        
        mglat = lat - dlat
        mglon = lon - dlon
        
        return mglon, mglat

    def _gcj02_to_bd09(self, lon, lat):
        z = math.sqrt(lon * lon + lat * lat) + 0.00002 * math.sin(lat * self.X_PI)
        theta = math.atan2(lat, lon) + 0.000003 * math.cos(lon * self.X_PI)
        bd_lon = z * math.cos(theta) + 0.0065
        bd_lat = z * math.sin(theta) + 0.006
        return bd_lon, bd_lat

    def _bd09_to_gcj02(self, lon, lat):
        x = lon - 0.0065
        y = lat - 0.006
        z = math.sqrt(x * x + y * y) - 0.00002 * math.sin(y * self.X_PI)
        theta = math.atan2(y, x) - 0.000003 * math.cos(x * self.X_PI)
        gg_lon = z * math.cos(theta)
        gg_lat = z * math.sin(theta)
        return gg_lon, gg_lat

    def transform_geometry(self, geom):
        geom_type = geom.geom_type
        
        if geom_type == 'Point':
            lon, lat = self.transform(geom.x, geom.y)
            return Point(lon, lat)
        
        elif geom_type == 'MultiPoint':
            points = []
            for p in geom.geoms:
                lon, lat = self.transform(p.x, p.y)
                points.append(Point(lon, lat))
            return MultiPoint(points)
        
        elif geom_type == 'LineString':
            coords = []
            for coord in geom.coords:
                lon, lat = self.transform(coord[0], coord[1])
                coords.append((lon, lat))
            return LineString(coords)
        
        elif geom_type == 'MultiLineString':
            lines = []
            for line in geom.geoms:
                coords = []
                for coord in line.coords:
                    lon, lat = self.transform(coord[0], coord[1])
                    coords.append((lon, lat))
                lines.append(LineString(coords))
            return MultiLineString(lines)
        
        elif geom_type == 'Polygon':
            exterior_coords = []
            for coord in geom.exterior.coords:
                lon, lat = self.transform(coord[0], coord[1])
                exterior_coords.append((lon, lat))
            
            interiors = []
            for interior in geom.interiors:
                int_coords = []
                for coord in interior.coords:
                    lon, lat = self.transform(coord[0], coord[1])
                    int_coords.append((lon, lat))
                interiors.append(int_coords)
            
            return Polygon(exterior_coords, interiors)
        
        elif geom_type == 'MultiPolygon':
            polygons = []
            for poly in geom.geoms:
                exterior_coords = []
                for coord in poly.exterior.coords:
                    lon, lat = self.transform(coord[0], coord[1])
                    exterior_coords.append((lon, lat))
                
                interiors = []
                for interior in poly.interiors:
                    int_coords = []
                    for coord in interior.coords:
                        lon, lat = self.transform(coord[0], coord[1])
                        int_coords.append((lon, lat))
                    interiors.append(int_coords)
                
                polygons.append(Polygon(exterior_coords, interiors))
            return MultiPolygon(polygons)
        
        else:
            return geom

    def transform_geodataframe(self, gdf):
        result = gdf.copy()
        result._geometry = [self.transform_geometry(g) for g in gdf._geometry]
        
        if self.to_sys == 'WGS84':
            result.crs = 'EPSG:4326'
        
        return result
