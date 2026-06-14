import os
import json
import zipfile
import tempfile
import shutil
from werkzeug.utils import secure_filename
from flask import Flask, render_template, request, jsonify, send_file, send_from_directory, session

from config import Config
from core.parser import GeoParser, GeoDataFrame
from core.converter import GeoConverter
from core.coord_transform import CoordTransformer
from core.spatial import SpatialAnalyzer
from core.task_manager import TaskManager
from core.dataset_store import DatasetStore

app = Flask(__name__)
app.config.from_object(Config)

task_manager = TaskManager(app.config['RESULT_FOLDER'])
dataset_store = DatasetStore(app.config['DATA_STORE_DIR'])
spatial_analyzer = SpatialAnalyzer()


def init_spatial_from_store():
    spatial_analyzer.datasets.clear()
    for ds_id in dataset_store.list_datasets():
        gdf = dataset_store.get_dataset(ds_id)
        if gdf is not None:
            spatial_analyzer.datasets[ds_id] = gdf


init_spatial_from_store()


def allowed_file(filename):
    ext = os.path.splitext(filename)[1].lower()
    return ext in app.config['ALLOWED_INPUT_EXTENSIONS']


def is_shapefile_part(filename):
    ext = os.path.splitext(filename)[1].lower()
    return ext in app.config['SHAPEFILE_PARTS']


def get_shapefile_base(filename):
    name, ext = os.path.splitext(filename)
    if ext.lower() in app.config['SHAPEFILE_PARTS']:
        return name
    return None


def group_shapefile_parts(file_list):
    groups = {}
    standalone = []
    
    for f in file_list:
        fname = secure_filename(f.filename)
        base = get_shapefile_base(fname)
        if base:
            if base not in groups:
                groups[base] = []
            groups[base].append(f)
        else:
            standalone.append(f)
    
    return groups, standalone


def save_shapefile_group(file_group, file_id, upload_dir):
    saved_files = []
    shp_path = None
    
    for f in file_group:
        fname = secure_filename(f.filename)
        ext = os.path.splitext(fname)[1].lower()
        save_name = f"{file_id}_{fname}"
        filepath = os.path.join(upload_dir, save_name)
        f.save(filepath)
        saved_files.append(filepath)
        
        if ext == '.shp':
            shp_path = filepath
    
    return shp_path, saved_files


def extract_zip_to_temp(zip_path):
    tmpdir = tempfile.mkdtemp()
    with zipfile.ZipFile(zip_path, 'r') as zf:
        zf.extractall(tmpdir)
    return tmpdir


def find_main_file_in_dir(directory):
    shp_files = []
    other_files = []
    
    for root, dirs, files in os.walk(directory):
        for f in files:
            ext = os.path.splitext(f)[1].lower()
            if ext == '.shp':
                shp_files.append(os.path.join(root, f))
            elif ext in ['.geojson', '.json', '.kml', '.gpx']:
                other_files.append(os.path.join(root, f))
    
    if shp_files:
        return shp_files[0]
    if other_files:
        return other_files[0]
    return None


def process_single_file(filepath, file_id, original_name):
    parser = GeoParser(filepath)
    gdf = parser.get_geodataframe()
    info = parser.get_info()
    geojson_data = parser.to_geojson()
    
    total_size = 0
    if os.path.isfile(filepath):
        total_size = os.path.getsize(filepath)
    else:
        d = os.path.dirname(filepath)
        for root, dirs, files in os.walk(d):
            for f in files:
                total_size += os.path.getsize(os.path.join(root, f))
    
    meta = dataset_store.add_dataset(
        file_id,
        original_name,
        gdf,
        file_size=total_size,
        source_file=filepath
    )
    
    spatial_analyzer.add_dataset(file_id, gdf)
    
    return meta, geojson_data


@app.route('/')
def index():
    return render_template('index.html')


@app.route('/api/upload', methods=['POST'])
def upload_file():
    if 'files' not in request.files:
        return jsonify({'error': '未找到文件'}), 400
    
    files = request.files.getlist('files')
    if not files or files[0].filename == '':
        return jsonify({'error': '未选择文件'}), 400
    
    results = []
    
    shp_groups, standalone_files = group_shapefile_parts(files)
    
    for base_name, file_group in shp_groups.items():
        file_id = os.urandom(8).hex()
        display_name = f"{base_name}.shp"
        
        total_size = sum(getattr(f, 'content_length', 0) or 0 for f in file_group)
        is_large = total_size > app.config['LARGE_FILE_THRESHOLD']
        
        shp_path, saved_files = save_shapefile_group(file_group, file_id, app.config['UPLOAD_FOLDER'])
        
        if shp_path is None:
            results.append({
                'filename': display_name,
                'status': 'failed',
                'error': 'Shapefile组中缺少.shp主文件'
            })
            continue
        
        if is_large:
            task = task_manager.run_task_async(
                'parse',
                {
                    'filepath': shp_path,
                    'original_name': display_name,
                    'file_id': file_id,
                    'is_shapefile': True
                },
                _parse_file_task
            )
            results.append({
                'task_id': task.id,
                'filename': display_name,
                'file_size': total_size,
                'is_large': True,
                'status': 'pending'
            })
        else:
            try:
                meta, geojson_data = process_single_file(shp_path, file_id, display_name)
                results.append({
                    'id': file_id,
                    'filename': display_name,
                    'file_size': meta['file_size'],
                    'is_large': False,
                    'status': 'completed',
                    'info': meta['info'],
                    'geojson': geojson_data
                })
            except Exception as e:
                results.append({
                    'filename': display_name,
                    'file_size': total_size,
                    'status': 'failed',
                    'error': str(e)
                })
    
    for f in standalone_files:
        if not f or not allowed_file(f.filename):
            continue
        
        filename = secure_filename(f.filename)
        ext = os.path.splitext(filename)[1].lower()
        file_id = os.urandom(8).hex()
        save_name = f"{file_id}_{filename}"
        filepath = os.path.join(app.config['UPLOAD_FOLDER'], save_name)
        f.save(filepath)
        
        file_size = os.path.getsize(filepath)
        is_large = file_size > app.config['LARGE_FILE_THRESHOLD']
        
        display_name = filename
        
        if ext == '.zip':
            if is_large:
                task = task_manager.run_task_async(
                    'parse',
                    {
                        'filepath': filepath,
                        'original_name': display_name,
                        'file_id': file_id,
                        'is_zip': True
                    },
                    _parse_file_task
                )
                results.append({
                    'task_id': task.id,
                    'filename': display_name,
                    'file_size': file_size,
                    'is_large': True,
                    'status': 'pending'
                })
            else:
                try:
                    tmpdir = extract_zip_to_temp(filepath)
                    main_file = find_main_file_in_dir(tmpdir)
                    if main_file:
                        zip_base = os.path.splitext(filename)[0]
                        display_name = f"{zip_base}_{os.path.basename(main_file)}"
                        meta, geojson_data = process_single_file(main_file, file_id, display_name)
                        results.append({
                            'id': file_id,
                            'filename': display_name,
                            'file_size': file_size,
                            'is_large': False,
                            'status': 'completed',
                            'info': meta['info'],
                            'geojson': geojson_data
                        })
                    else:
                        results.append({
                            'filename': display_name,
                            'status': 'failed',
                            'error': 'ZIP包中未找到支持的地理数据文件'
                        })
                except Exception as e:
                    results.append({
                        'filename': display_name,
                        'file_size': file_size,
                        'status': 'failed',
                        'error': str(e)
                    })
        else:
            if is_large:
                task = task_manager.run_task_async(
                    'parse',
                    {
                        'filepath': filepath,
                        'original_name': display_name,
                        'file_id': file_id
                    },
                    _parse_file_task
                )
                results.append({
                    'task_id': task.id,
                    'filename': display_name,
                    'file_size': file_size,
                    'is_large': True,
                    'status': 'pending'
                })
            else:
                try:
                    meta, geojson_data = process_single_file(filepath, file_id, display_name)
                    results.append({
                        'id': file_id,
                        'filename': display_name,
                        'file_size': meta['file_size'],
                        'is_large': False,
                        'status': 'completed',
                        'info': meta['info'],
                        'geojson': geojson_data
                    })
                except Exception as e:
                    results.append({
                        'filename': display_name,
                        'file_size': file_size,
                        'status': 'failed',
                        'error': str(e)
                    })
    
    return jsonify({'results': results})


def _parse_file_task(task, tm):
    params = task.params
    filepath = params['filepath']
    original_name = params['original_name']
    file_id = params['file_id']
    is_zip = params.get('is_zip', False)
    
    tm.update_task(task.id, progress=20, message='正在解析文件...')
    
    actual_file = filepath
    if is_zip:
        tmpdir = extract_zip_to_temp(filepath)
        actual_file = find_main_file_in_dir(tmpdir)
        if not actual_file:
            raise ValueError('ZIP包中未找到支持的地理数据文件')
        zip_base = os.path.splitext(original_name)[0]
        original_name = f"{zip_base}_{os.path.basename(actual_file)}"
    
    tm.update_task(task.id, progress=50, message='读取数据...')
    
    parser = GeoParser(actual_file)
    gdf = parser.get_geodataframe()
    info = parser.get_info()
    geojson_data = parser.to_geojson()
    
    tm.update_task(task.id, progress=80, message='保存数据...')
    
    total_size = 0
    if os.path.isfile(filepath):
        total_size = os.path.getsize(filepath)
    
    dataset_store.add_dataset(
        file_id,
        original_name,
        gdf,
        file_size=total_size,
        source_file=filepath
    )
    spatial_analyzer.add_dataset(file_id, gdf)
    
    tm.update_task(task.id, progress=100, message='解析完成', result={
        'id': file_id,
        'name': original_name,
        'info': info,
        'geojson': geojson_data
    })
    
    return {
        'id': file_id,
        'name': original_name,
        'filepath': filepath,
        'info': info
    }


@app.route('/api/task/<task_id>')
def get_task_status(task_id):
    task = task_manager.get_task(task_id)
    if not task:
        return jsonify({'error': '任务不存在'}), 404
    return jsonify(task.to_dict())


@app.route('/api/datasets')
def list_datasets():
    all_meta = dataset_store.get_all_meta()
    all_meta.sort(key=lambda x: x.get('created_at', 0), reverse=True)
    return jsonify({'datasets': all_meta})


@app.route('/api/dataset/<dataset_id>/info')
def get_dataset_info(dataset_id):
    meta = dataset_store.get_meta(dataset_id)
    if meta:
        return jsonify(meta['info'])
    return jsonify({'error': '数据集不存在'}), 404


@app.route('/api/dataset/<dataset_id>/geojson')
def get_dataset_geojson(dataset_id):
    geojson = dataset_store.get_geojson(dataset_id)
    if geojson:
        return jsonify(geojson)
    return jsonify({'error': '数据集不存在'}), 404


@app.route('/api/convert', methods=['POST'])
def convert_format():
    data = request.json
    dataset_id = data.get('dataset_id')
    output_format = data.get('format', 'geojson')
    coord_sys = data.get('coord_sys', None)
    
    if not dataset_id:
        return jsonify({'error': '缺少数据集ID'}), 400
    
    gdf = dataset_store.get_dataset(dataset_id)
    if gdf is None:
        return jsonify({'error': '数据集不存在'}), 404
    
    meta = dataset_store.get_meta(dataset_id)
    file_size = meta.get('file_size', 0) if meta else 0
    is_large = file_size > app.config['LARGE_FILE_THRESHOLD']
    
    if is_large:
        task = task_manager.run_task_async(
            'convert',
            {
                'dataset_id': dataset_id,
                'format': output_format,
                'coord_sys': coord_sys
            },
            _convert_task
        )
        return jsonify({
            'task_id': task.id,
            'is_async': True
        })
    else:
        try:
            result_gdf = gdf.copy()
            
            if coord_sys and coord_sys != 'WGS84':
                transformer = CoordTransformer('WGS84', coord_sys)
                result_gdf = transformer.transform_geodataframe(result_gdf)
            
            converter = GeoConverter(result_gdf)
            task_dir = tempfile.mkdtemp(dir=app.config['RESULT_FOLDER'])
            files = converter.convert(output_format, task_dir, f'output_{dataset_id}')
            
            if len(files) > 1:
                zip_path = GeoConverter.zip_files(files, task_dir, 'result.zip')
                download_url = f'/api/download/{os.path.basename(task_dir)}/result.zip'
            else:
                download_url = f'/api/download/{os.path.basename(task_dir)}/{os.path.basename(files[0])}'
            
            return jsonify({
                'is_async': False,
                'download_url': download_url,
                'files': [os.path.basename(f) for f in files]
            })
        except Exception as e:
            return jsonify({'error': str(e)}), 500


def _convert_task(task, tm):
    params = task.params
    dataset_id = params['dataset_id']
    output_format = params['format']
    coord_sys = params.get('coord_sys')
    
    gdf = dataset_store.get_dataset(dataset_id)
    if gdf is None:
        raise ValueError('数据集不存在')
    
    tm.update_task(task.id, progress=20, message='准备转换...')
    
    result_gdf = gdf.copy()
    
    if coord_sys and coord_sys != 'WGS84':
        tm.update_task(task.id, progress=40, message='转换坐标系...')
        transformer = CoordTransformer('WGS84', coord_sys)
        result_gdf = transformer.transform_geodataframe(result_gdf)
    
    tm.update_task(task.id, progress=60, message=f'转换为 {output_format} 格式...')
    
    converter = GeoConverter(result_gdf)
    files = converter.convert(output_format, task.result_dir, f'output_{dataset_id}')
    
    tm.update_task(task.id, progress=90, message='打包结果...')
    
    if len(files) > 1:
        zip_path = GeoConverter.zip_files(files, task.result_dir, 'result.zip')
        task.files.append(zip_path)
        download_filename = 'result.zip'
    else:
        task.files.extend(files)
        download_filename = os.path.basename(files[0])
    
    tm.update_task(task.id, progress=100, message='转换完成')
    
    return {
        'download_url': f'/api/download/{task.id}/{download_filename}',
        'files': [os.path.basename(f) for f in files]
    }


@app.route('/api/download/<path:filename>')
def download_file(filename):
    return send_from_directory(app.config['RESULT_FOLDER'], filename, as_attachment=True)


@app.route('/api/coord-transform', methods=['POST'])
def coord_transform():
    data = request.json
    dataset_id = data.get('dataset_id')
    from_sys = data.get('from', 'WGS84')
    to_sys = data.get('to', 'GCJ02')
    
    if not dataset_id:
        return jsonify({'error': '缺少数据集ID'}), 400
    
    gdf = dataset_store.get_dataset(dataset_id)
    if gdf is None:
        return jsonify({'error': '数据集不存在'}), 404
    
    meta = dataset_store.get_meta(dataset_id)
    original_name = meta.get('name', dataset_id) if meta else dataset_id
    
    try:
        transformer = CoordTransformer(from_sys, to_sys)
        result_gdf = transformer.transform_geodataframe(gdf)
        
        new_id = f"{dataset_id}_{to_sys.lower()}_{os.urandom(4).hex()}"
        new_name = f"{original_name}_{to_sys}"
        
        file_size = meta.get('file_size', 0) if meta else 0
        new_meta = dataset_store.add_dataset(
            new_id,
            new_name,
            result_gdf,
            file_size=file_size,
            source_file=None,
            extra_meta={
                'source_dataset': dataset_id,
                'coord_transform': f'{from_sys}->{to_sys}'
            }
        )
        spatial_analyzer.add_dataset(new_id, result_gdf)
        
        return jsonify({
            'success': True,
            'new_dataset_id': new_id,
            'new_dataset_name': new_name,
            'info': new_meta['info'],
            'geojson': json.loads(result_gdf.to_json())
        })
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/query/point', methods=['POST'])
def query_by_point():
    data = request.json
    dataset_id = data.get('dataset_id')
    lon = data.get('lon')
    lat = data.get('lat')
    buffer = data.get('buffer', 0.001)
    
    if not dataset_id or lon is None or lat is None:
        return jsonify({'error': '缺少必要参数'}), 400
    
    try:
        result = spatial_analyzer.query_by_point(dataset_id, float(lon), float(lat), float(buffer))
        fields = [col for col in result.df.columns]
        
        return jsonify({
            'count': len(result),
            'geojson': json.loads(result.to_json()),
            'fields': fields
        })
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/query/bbox', methods=['POST'])
def query_by_bbox():
    data = request.json
    dataset_id = data.get('dataset_id')
    minx = data.get('minx')
    miny = data.get('miny')
    maxx = data.get('maxx')
    maxy = data.get('maxy')
    
    if not all([dataset_id, minx is not None, miny is not None, maxx is not None, maxy is not None]):
        return jsonify({'error': '缺少必要参数'}), 400
    
    try:
        result = spatial_analyzer.query_by_bbox(dataset_id, float(minx), float(miny), float(maxx), float(maxy))
        fields = [col for col in result.df.columns]
        
        return jsonify({
            'count': len(result),
            'geojson': json.loads(result.to_json()),
            'fields': fields
        })
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/query/save', methods=['POST'])
def save_query_result():
    data = request.json
    geojson_data = data.get('geojson')
    name = data.get('name', 'query_result')
    
    if not geojson_data:
        return jsonify({'error': '缺少查询结果数据'}), 400
    
    try:
        from shapely.geometry import shape
        import pandas as pd
        
        geoms = []
        props_list = []
        
        for feat in geojson_data.get('features', []):
            geom = shape(feat['geometry'])
            props = feat.get('properties', {}) or {}
            geoms.append(geom)
            props_list.append(props)
        
        gdf = GeoDataFrame(pd.DataFrame(props_list), geoms, crs='EPSG:4326')
        new_id = f"query_{os.urandom(8).hex()}"
        
        meta = dataset_store.add_dataset(
            new_id,
            name,
            gdf,
            file_size=0,
            extra_meta={'type': 'query_result'}
        )
        spatial_analyzer.add_dataset(new_id, gdf)
        
        return jsonify({
            'success': True,
            'id': new_id,
            'name': name,
            'info': meta['info']
        })
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/spatial-analysis', methods=['POST'])
def spatial_analysis():
    data = request.json
    operation = data.get('operation')
    dataset1 = data.get('dataset1')
    dataset2 = data.get('dataset2')
    output_format = data.get('format', 'geojson')
    save_result = data.get('save_result', True)
    
    if not operation or not dataset1 or not dataset2:
        return jsonify({'error': '缺少必要参数'}), 400
    
    gdf1 = dataset_store.get_dataset(dataset1)
    gdf2 = dataset_store.get_dataset(dataset2)
    if gdf1 is None:
        return jsonify({'error': f'数据集不存在: {dataset1}'}), 404
    if gdf2 is None:
        return jsonify({'error': f'数据集不存在: {dataset2}'}), 404
    
    meta1 = dataset_store.get_meta(dataset1)
    meta2 = dataset_store.get_meta(dataset2)
    name1 = meta1.get('name', dataset1) if meta1 else dataset1
    name2 = meta2.get('name', dataset2) if meta2 else dataset2
    
    try:
        result = None
        result_id = None
        
        if operation == 'intersection':
            result = spatial_analyzer.intersection(dataset1, dataset2)
            result_id = f"intersect_{os.urandom(6).hex()}"
            result_name = f"{name1}∩{name2}"
        elif operation == 'union':
            result = spatial_analyzer.union(dataset1, dataset2)
            result_id = f"union_{os.urandom(6).hex()}"
            result_name = f"{name1}∪{name2}"
        elif operation == 'difference':
            result = spatial_analyzer.difference(dataset1, dataset2)
            result_id = f"diff_{os.urandom(6).hex()}"
            result_name = f"{name1}-{name2}"
        elif operation == 'symmetric_difference':
            result = spatial_analyzer.symmetric_difference(dataset1, dataset2)
            result_id = f"symdiff_{os.urandom(6).hex()}"
            result_name = f"{name1}△{name2}"
        else:
            return jsonify({'error': f'不支持的操作: {operation}'}), 400
        
        geojson_result = json.loads(result.to_json()) if result and not result.empty else {'type': 'FeatureCollection', 'features': []}
        
        response = {
            'success': True,
            'count': len(result) if result else 0,
            'geojson': geojson_result
        }
        
        if result is not None and not result.empty:
            if save_result:
                meta = dataset_store.add_dataset(
                    result_id,
                    result_name,
                    result,
                    file_size=0,
                    extra_meta={
                        'type': 'spatial_analysis',
                        'operation': operation,
                        'dataset1': dataset1,
                        'dataset2': dataset2
                    }
                )
                spatial_analyzer.add_dataset(result_id, result)
                response['result_id'] = result_id
                response['result_name'] = result_name
                response['info'] = meta['info']
            
            try:
                converter = GeoConverter(result)
                task_dir = tempfile.mkdtemp(dir=app.config['RESULT_FOLDER'])
                files = converter.convert(output_format, task_dir, result_id)
                
                if len(files) > 1:
                    zip_path = GeoConverter.zip_files(files, task_dir, f'{result_id}.zip')
                    download_url = f'/api/download/{os.path.basename(task_dir)}/{os.path.basename(zip_path)}'
                else:
                    download_url = f'/api/download/{os.path.basename(task_dir)}/{os.path.basename(files[0])}'
                
                response['download_url'] = download_url
            except Exception as e:
                response['convert_error'] = str(e)
        
        return jsonify(response)
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/batch-download', methods=['POST'])
def batch_download():
    data = request.json
    dataset_ids = data.get('dataset_ids', [])
    output_format = data.get('format', 'geojson')
    
    if not dataset_ids:
        return jsonify({'error': '请选择要下载的数据集'}), 400
    
    try:
        task_dir = tempfile.mkdtemp(dir=app.config['RESULT_FOLDER'])
        all_files = []
        
        for ds_id in dataset_ids:
            gdf = dataset_store.get_dataset(ds_id)
            meta = dataset_store.get_meta(ds_id)
            if gdf is not None:
                ds_name = meta.get('name', ds_id) if meta else ds_id
                safe_name = ''.join(c for c in ds_name if c.isalnum() or c in ('-', '_'))
                converter = GeoConverter(gdf)
                files = converter.convert(output_format, task_dir, f'{ds_id}_{safe_name}')
                all_files.extend(files)
        
        if not all_files:
            return jsonify({'error': '没有可下载的数据'}), 400
        
        zip_name = 'batch_result.zip'
        zip_path = GeoConverter.zip_files(all_files, task_dir, zip_name)
        
        download_url = f'/api/download/{os.path.basename(task_dir)}/{zip_name}'
        
        return jsonify({
            'success': True,
            'download_url': download_url,
            'file_count': len(all_files)
        })
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/dataset/<dataset_id>', methods=['DELETE'])
def delete_dataset(dataset_id):
    dataset_store.remove_dataset(dataset_id)
    spatial_analyzer.remove_dataset(dataset_id)
    return jsonify({'success': True})


@app.route('/api/coord-systems')
def list_coord_systems():
    return jsonify({'systems': Config.COORDINATE_SYSTEMS})


@app.route('/api/output-formats')
def list_output_formats():
    formats = Config.ALLOWED_OUTPUT_FORMATS[:]
    if 'gpkg' not in formats:
        formats.append('gpkg')
    return jsonify({'formats': formats})


if __name__ == '__main__':
    app.run(debug=True, host='0.0.0.0', port=5000)
