import sys
import json
sys.path.insert(0, '.')

from core.parser import GeoParser
from core.converter import GeoConverter
import os
import tempfile
import requests
import zipfile
import shutil

BASE_URL = 'http://127.0.0.1:5000'

print('=== 准备Shapefile测试数据 ===')
parser = GeoParser('test_data.geojson')
gdf = parser.get_geodataframe()

tmpdir = tempfile.mkdtemp()
print(f'临时目录: {tmpdir}')

converter = GeoConverter(gdf)
files = converter.convert('shp', tmpdir, 'test_shape')
print(f'生成的Shapefile文件:')
for f in files:
    if os.path.isdir(f):
        for root, dirs, filenames in os.walk(f):
            for fn in filenames:
                fp = os.path.join(root, fn)
                print(f'  - {fn} ({os.path.getsize(fp)} bytes)')
    else:
        print(f'  - {os.path.basename(f)} ({os.path.getsize(f)} bytes)')

shp_dir = files[0] if os.path.isdir(files[0]) else os.path.dirname(files[0])
print(f'\nShapefile目录: {shp_dir}')

print('\n=== 测试Shapefile多文件上传 ===')
mult_files = []
for fn in os.listdir(shp_dir):
    fp = os.path.join(shp_dir, fn)
    if os.path.isfile(fp):
        mult_files.append(('files', (fn, open(fp, 'rb'), 'application/octet-stream')))

resp = requests.post(f'{BASE_URL}/api/upload', files=mult_files)
data = resp.json()
print(f'上传结果: {json.dumps(data, indent=2, ensure_ascii=False)[:500]}')

if data.get('results') and len(data['results']) > 0:
    r = data['results'][0]
    print(f'\n✅ 多文件Shapefile上传成功!')
    print(f'  状态: {r["status"]}')
    if r.get('info'):
        print(f'  要素数: {r["info"]["feature_count"]}')
        print(f'  几何类型: {r["info"]["feature_types"]}')

print('\n=== 测试ZIP压缩包上传 ===')
zip_path = os.path.join(tmpdir, 'test_data.zip')
with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_DEFLATED) as zf:
    for fn in os.listdir(shp_dir):
        fp = os.path.join(shp_dir, fn)
        if os.path.isfile(fp):
            zf.write(fp, fn)

print(f'ZIP文件: {zip_path} ({os.path.getsize(zip_path)} bytes)')

with open(zip_path, 'rb') as f:
    resp = requests.post(f'{BASE_URL}/api/upload', files=[('files', ('test_data.zip', f, 'application/zip'))])

data = resp.json()
print(f'\nZIP上传结果: {json.dumps(data, indent=2, ensure_ascii=False)[:500]}')
if data.get('results') and len(data['results']) > 0:
    r = data['results'][0]
    print(f'\n✅ ZIP Shapefile上传成功!')
    print(f'  状态: {r["status"]}')
    if r.get('info'):
        print(f'  要素数: {r["info"]["feature_count"]}')
        print(f'  几何类型: {r["info"]["feature_types"]}')

print('\n=== 检查数据集列表 ===')
resp = requests.get(f'{BASE_URL}/api/datasets')
data = resp.json()
print(f'当前总数据集: {len(data["datasets"])} 个')
for ds in data['datasets']:
    print(f'  - {ds["name"]}: {ds["info"]["feature_count"]} 要素')

shutil.rmtree(tmpdir, ignore_errors=True)
print('\n✅ Shapefile多文件 & ZIP压缩包上传测试完成!')
