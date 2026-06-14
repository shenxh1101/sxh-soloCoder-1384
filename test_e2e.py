import requests
import json
import os
import time

BASE_URL = 'http://127.0.0.1:5000'

def test_1_upload_geojson():
    print('\n=== 测试1: 上传GeoJSON文件 ===')
    with open('test_data.geojson', 'rb') as f:
        files = {'files': ('test_data.geojson', f, 'application/json')}
        resp = requests.post(f'{BASE_URL}/api/upload', files=files)
    data = resp.json()
    print(f'上传结果: {json.dumps(data, ensure_ascii=False, indent=2)[:300]}')
    
    results = data.get('results', [])
    if results and results[0].get('status') == 'completed':
        ds_id = results[0]['id']
        print(f'上传成功，数据集ID: {ds_id}')
        print(f'要素数量: {results[0]["info"]["feature_count"]}')
        return ds_id
    return None

def test_2_list_datasets(ds_id):
    print('\n=== 测试2: 获取数据集列表 ===')
    resp = requests.get(f'{BASE_URL}/api/datasets')
    data = resp.json()
    print(f'数据集数量: {len(data["datasets"])}')
    for ds in data['datasets']:
        print(f'  - {ds["name"]}: {ds["info"]["feature_count"]} 要素')
    return len(data['datasets']) > 0

def test_3_coord_transform(ds_id):
    print('\n=== 测试3: 坐标系转换 WGS84 -> GCJ02 ===')
    resp = requests.post(f'{BASE_URL}/api/coord-transform', json={
        'dataset_id': ds_id,
        'from': 'WGS84',
        'to': 'GCJ02'
    })
    data = resp.json()
    print(f'转换结果: {json.dumps(data, ensure_ascii=False, indent=2)[:500]}')
    if data.get('success'):
        new_id = data['new_dataset_id']
        print(f'新数据集ID: {new_id}')
        print(f'新数据集名称: {data["new_dataset_name"]}')
        print(f'要素数量: {data["info"]["feature_count"]}')
        return new_id
    return None

def test_4_datasets_persist(orig_id, gcj_id):
    print('\n=== 测试4: 数据集持久化验证 ===')
    resp = requests.get(f'{BASE_URL}/api/datasets')
    data = resp.json()
    ids = [ds['id'] for ds in data['datasets']]
    print(f'当前数据集IDs: {ids}')
    
    orig_ok = orig_id in ids
    gcj_ok = gcj_id in ids
    
    print(f'原始数据集保留: {orig_ok}')
    print(f'坐标转换结果保留: {gcj_ok}')
    return orig_ok and gcj_ok

def test_5_spatial_query(ds_id):
    print('\n=== 测试5: 空间查询(点查询) ===')
    resp = requests.post(f'{BASE_URL}/api/query/point', json={
        'dataset_id': ds_id,
        'lon': 116.397,
        'lat': 39.908,
        'buffer': 0.1
    })
    data = resp.json()
    print(f'查询到 {data.get("count", 0)} 个要素')
    
    if data.get('count', 0) > 0:
        print(f'保存查询结果为数据集...')
        resp2 = requests.post(f'{BASE_URL}/api/query/save', json={
            'geojson': data['geojson'],
            'name': 'test_query_result'
        })
        data2 = resp2.json()
        print(f'保存结果: {data2}')
        if data2.get('success'):
            return data2['id']
    return None

def test_6_spatial_analysis(ds1, ds2):
    print('\n=== 测试6: 空间分析(求交) ===')
    resp = requests.post(f'{BASE_URL}/api/spatial-analysis', json={
        'operation': 'intersection',
        'dataset1': ds1,
        'dataset2': ds2,
        'format': 'geojson',
        'save_result': True
    })
    data = resp.json()
    print(f'分析结果: {json.dumps(data, ensure_ascii=False, indent=2)[:500]}')
    if data.get('success'):
        print(f'分析要素数量: {data.get("count", 0)}')
        if data.get('result_id'):
            print(f'分析结果数据集ID: {data["result_id"]}')
            print(f'分析结果名称: {data["result_name"]}')
            return data['result_id']
    return None

def test_7_format_convert(ds_id, fmt='gpkg'):
    print(f'\n=== 测试7: 格式转换为 {fmt.upper()} ===')
    resp = requests.post(f'{BASE_URL}/api/convert', json={
        'dataset_id': ds_id,
        'format': fmt
    })
    data = resp.json()
    print(f'转换结果: {json.dumps(data, indent=2)[:300]}')
    if data.get('download_url'):
        print(f'下载链接: {data["download_url"]}')
        dl_resp = requests.get(f'{BASE_URL}{data["download_url"]}')
        print(f'下载文件大小: {len(dl_resp.content)} bytes')
        if fmt in ('gpkg', 'sqlite'):
            output_path = f'test_output_{fmt}.{fmt}'
            with open(output_path, 'wb') as f:
                f.write(dl_resp.content)
            print(f'GeoPackage文件已保存: {output_path}')
            import sqlite3
            conn = sqlite3.connect(output_path)
            cursor = conn.cursor()
            cursor.execute("SELECT name FROM sqlite_master WHERE type='table'")
            tables = cursor.fetchall()
            print(f'数据库表: {[t[0] for t in tables]}')
            cursor.execute("SELECT * FROM gpkg_contents")
            contents = cursor.fetchall()
            print(f'gpkg_contents: {contents}')
            cursor.execute("SELECT * FROM gpkg_geometry_columns")
            geom_cols = cursor.fetchall()
            print(f'gpkg_geometry_columns: {geom_cols}')
            conn.close()
        return True
    return False

def test_8_download_analysis_result(ds_id):
    print('\n=== 测试8: 批量下载 ===')
    resp = requests.post(f'{BASE_URL}/api/batch-download', json={
        'dataset_ids': [ds_id],
        'format': 'geojson'
    })
    data = resp.json()
    print(f'下载结果: {json.dumps(data, indent=2)}')
    if data.get('download_url'):
        dl_resp = requests.get(f'{BASE_URL}{data["download_url"]}')
        print(f'批量下载ZIP大小: {len(dl_resp.content)} bytes')
        return True
    return False

if __name__ == '__main__':
    print('='*60)
    print('开始端到端完整流程测试')
    print('='*60)
    
    all_pass = True
    
    try:
        ds1 = test_1_upload_geojson()
        if not ds1:
            print('❌ 上传失败，终止测试')
            exit(1)
        
        time.sleep(0.5)
        ok = test_2_list_datasets(ds1)
        all_pass = all_pass and ok
        
        gcj_id = test_3_coord_transform(ds1)
        all_pass = all_pass and (gcj_id is not None)
        
        time.sleep(0.5)
        ok = test_4_datasets_persist(ds1, gcj_id)
        all_pass = all_pass and ok
        
        query_id = test_5_spatial_query(ds1)
        all_pass = all_pass and (query_id is not None)
        
        time.sleep(0.5)
        analysis_id = test_6_spatial_analysis(ds1, gcj_id)
        all_pass = all_pass and (analysis_id is not None)
        
        ok = test_7_format_convert(ds1, 'gpkg')
        all_pass = all_pass and ok
        
        ok = test_7_format_convert(ds1, 'sqlite')
        all_pass = all_pass and ok
        
        if analysis_id:
            ok = test_8_download_analysis_result(analysis_id)
            all_pass = all_pass and ok
        
        print('\n' + '='*60)
        if all_pass:
            print('✅ 所有测试通过!')
        else:
            print('⚠️ 部分测试未通过')
        print('='*60)
    except Exception as e:
        import traceback
        print(f'测试异常: {e}')
        traceback.print_exc()
