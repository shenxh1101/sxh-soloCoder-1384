import sys
sys.path.insert(0, '.')

from core.parser import GeoParser
from core.converter import GeoConverter
import os
import tempfile

print('测试GeoPackage导出...')
parser = GeoParser('test_data.geojson')
gdf = parser.get_geodataframe()
print(f'加载要素: {len(gdf)} 个')

tmpdir = tempfile.mkdtemp()
print(f'临时目录: {tmpdir}')

try:
    converter = GeoConverter(gdf)
    print('开始转换为GeoPackage...')
    files = converter.convert('gpkg', tmpdir, 'test_output')
    print(f'转换成功, 文件数: {len(files)}')
    
    for f in files:
        print(f'  - {f} ({os.path.getsize(f)} bytes)')
    
    import sqlite3
    conn = sqlite3.connect(files[0])
    cursor = conn.cursor()
    
    print('\n数据库表:')
    cursor.execute("SELECT name FROM sqlite_master WHERE type='table'")
    for t in cursor.fetchall():
        print(f'  - {t[0]}')
    
    print('\ngpkg_contents:')
    cursor.execute("SELECT * FROM gpkg_contents")
    for row in cursor.fetchall():
        print(f'  {row}')
    
    print('\ngpkg_geometry_columns:')
    cursor.execute("SELECT * FROM gpkg_geometry_columns")
    for row in cursor.fetchall():
        print(f'  {row}')
    
    print('\n要素表结构:')
    cursor.execute("PRAGMA table_info(test_output)")
    for row in cursor.fetchall():
        print(f'  {row}')
    
    print('\n要素表数据(前2行):')
    cursor.execute("SELECT fid, geom FROM test_output LIMIT 2")
    for row in cursor.fetchall():
        print(f'  fid={row[0]}, geom长度={len(row[1]) if row[1] else 0} bytes')
    
    conn.close()
    print('\n✅ GeoPackage导出测试成功!')
    
except Exception as e:
    import traceback
    print(f'❌ 出错: {e}')
    traceback.print_exc()
