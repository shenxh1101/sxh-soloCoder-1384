from core.parser import GeoParser, GeoDataFrame
from core.converter import GeoConverter
from core.coord_transform import CoordTransformer
from core.spatial import SpatialAnalyzer
import json
import os
import tempfile

print('=== 1. 测试文件解析 ===')
parser = GeoParser('test_data.geojson')
info = parser.get_info()
print('解析成功!')
print(f'要素数量:', info['feature_count'])
print(f'要素类型:', info['feature_types'])
print(f'几何类型:', info['geometry_types'])
print(f'字段数量:', len(info['fields']))
print(f'坐标范围:', info['bounds'])
print('字段:', [f['name'] for f in info['fields']])

print()
print('=== 2. 测试格式转换 ===')
gdf = parser.get_geodataframe()
converter = GeoConverter(gdf)

tmpdir = tempfile.mkdtemp()

files = converter.convert('geojson', tmpdir, 'test')
print('GeoJSON转换成功, 文件:', [os.path.basename(f) for f in files])

files = converter.convert('csv', tmpdir, 'test')
print('CSV转换成功, 文件:', [os.path.basename(f) for f in files])

files = converter.convert('shp', tmpdir, 'test')
print('Shapefile转换成功, 文件数:', len(files))

files = converter.convert('kml', tmpdir, 'test')
print('KML转换成功, 文件:', [os.path.basename(f) for f in files])

files = converter.convert('gpx', tmpdir, 'test')
print('GPX转换成功, 文件:', [os.path.basename(f) for f in files])

print()
print('=== 3. 测试坐标转换 ===')
transformer = CoordTransformer('WGS84', 'GCJ02')
lon, lat = 116.3975, 39.9087
result = transformer.transform(lon, lat)
print(f'WGS84 -> GCJ02: ({lon}, {lat}) -> ({result[0]:.6f}, {result[1]:.6f})')

transformer2 = CoordTransformer('GCJ02', 'BD09')
result2 = transformer2.transform(result[0], result[1])
print(f'GCJ02 -> BD09: ({result[0]:.6f}, {result[1]:.6f}) -> ({result2[0]:.6f}, {result2[1]:.6f})')

result_gdf = transformer.transform_geodataframe(gdf)
print(f'GeoDataFrame坐标转换完成, 要素数: {len(result_gdf)}')

print()
print('=== 4. 测试空间分析 ===')
analyzer = SpatialAnalyzer()
analyzer.add_dataset('test', gdf)

result = analyzer.query_by_point('test', 116.3975, 39.9087, buffer=0.01)
print(f'点查询结果: {len(result)} 个要素')

result = analyzer.query_by_bbox('test', 116.39, 39.90, 116.42, 39.92)
print(f'矩形查询结果: {len(result)} 个要素')

print()
print('=== 所有测试通过! ✓')
