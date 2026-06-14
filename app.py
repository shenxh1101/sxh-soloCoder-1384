import os
import json
import zipfile
import tempfile
from werkzeug.utils import secure_filename
from flask import Flask, render_template, request, jsonify, send_file, send_from_directory, session

from config import Config
from core.parser import GeoParser
from core.converter import GeoConverter
from core.coord_transform import CoordTransformer
from core.spatial import SpatialAnalyzer
from core.task_manager import TaskManager

app = Flask(__name__)
app.config.from_object(Config)

task_manager = TaskManager(app.config['RESULT_FOLDER'])
spatial_analyzer = SpatialAnalyzer()

UPLOAD_SESSION_KEY = 'uploaded_datasets'


def get_session_datasets():
    if UPLOAD_SESSION_KEY not in session:
        session[UPLOAD_SESSION_KEY] = []
    return session[UPLOAD_SESSION_KEY]


def allowed_file(filename):
    ext = os.path.splitext(filename)[1].lower()
    return ext in app.config['ALLOWED_INPUT_EXTENSIONS']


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
    
    for file in files:
        if file and allowed_file(file.filename):
            filename = secure_filename(file.filename)
            file_id = os.urandom(8).hex()
            save_name = f"{file_id}_{filename}"
            filepath = os.path.join(app.config['UPLOAD_FOLDER'], save_name)
            file.save(filepath)
            
            file_size = os.path.getsize(filepath)
            is_large = file_size > app.config['LARGE_FILE_THRESHOLD']
            
            if is_large:
                task = task_manager.run_task_async(
                    'parse',
                    {'filepath': filepath, 'original_name': filename, 'file_id': file_id},
                    _parse_file_task
                )
                results.append({
                    'task_id': task.id,
                    'filename': filename,
                    'file_size': file_size,
                    'is_large': True,
                    'status': 'pending'
                })
            else:
                try:
                    parser = GeoParser(filepath)
                    info = parser.get_info()
                    geojson = parser.to_geojson()
                    
                    datasets = get_session_datasets()
                    dataset_info = {
                        'id': file_id,
                        'name': filename,
                        'filepath': filepath,
                        'info': info,
                        'file_size': file_size
                    }
                    datasets.append(dataset_info)
                    session[UPLOAD_SESSION_KEY] = datasets
                    
                    spatial_analyzer.add_dataset(file_id, parser.get_geodataframe())
                    
                    results.append({
                        'id': file_id,
                        'filename': filename,
                        'file_size': file_size,
                        'is_large': False,
                        'status': 'completed',
                        'info': info,
                        'geojson': geojson
                    })
                except Exception as e:
                    results.append({
                        'filename': filename,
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
    
    tm.update_task(task.id, progress=20, message='正在解析文件...')
    
    parser = GeoParser(filepath)
    tm.update_task(task.id, progress=60, message='提取数据信息...')
    
    info = parser.get_info()
    geojson = parser.to_geojson()
    
    tm.update_task(task.id, progress=90, message='保存数据...')
    
    spatial_analyzer.add_dataset(file_id, parser.get_geodataframe())
    
    tm.update_task(task.id, progress=100, message='解析完成', result={
        'id': file_id,
        'info': info,
        'geojson': geojson
    })
    
    tm.add_task_file(task.id, filepath)
    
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
    datasets = get_session_datasets()
    return jsonify({'datasets': datasets})


@app.route('/api/dataset/<dataset_id>/info')
def get_dataset_info(dataset_id):
    datasets = get_session_datasets()
    for ds in datasets:
        if ds['id'] == dataset_id:
            return jsonify(ds['info'])
    return jsonify({'error': '数据集不存在'}), 404


@app.route('/api/dataset/<dataset_id>/geojson')
def get_dataset_geojson(dataset_id):
    gdf = spatial_analyzer.datasets.get(dataset_id)
    if gdf is None:
        return jsonify({'error': '数据集不存在'}), 404
    
    return jsonify(json.loads(gdf.to_json()))


@app.route('/api/convert', methods=['POST'])
def convert_format():
    data = request.json
    dataset_id = data.get('dataset_id')
    output_format = data.get('format', 'geojson')
    coord_sys = data.get('coord_sys', None)
    
    if not dataset_id:
        return jsonify({'error': '缺少数据集ID'}), 400
    
    gdf = spatial_analyzer.datasets.get(dataset_id)
    if gdf is None:
        return jsonify({'error': '数据集不存在'}), 404
    
    file_size = 0
    datasets = get_session_datasets()
    for ds in datasets:
        if ds['id'] == dataset_id:
            file_size = ds.get('file_size', 0)
            break
    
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
    
    gdf = spatial_analyzer.datasets.get(dataset_id)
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
    
    gdf = spatial_analyzer.datasets.get(dataset_id)
    if gdf is None:
        return jsonify({'error': '数据集不存在'}), 404
    
    try:
        transformer = CoordTransformer(from_sys, to_sys)
        result_gdf = transformer.transform_geodataframe(gdf)
        
        new_id = f"{dataset_id}_{to_sys.lower()}"
        spatial_analyzer.add_dataset(new_id, result_gdf)
        
        datasets = get_session_datasets()
        original_info = None
        for ds in datasets:
            if ds['id'] == dataset_id:
                original_info = ds
                break
        
        if original_info:
            from core.parser import GeoParser
            import tempfile
            tmp_path = os.path.join(tempfile.gettempdir(), f'{new_id}.geojson')
            result_gdf.to_file(tmp_path, driver='GeoJSON')
            
            parser = GeoParser(tmp_path)
            info = parser.get_info()
            
            new_dataset = {
                'id': new_id,
                'name': f"{original_info['name']}_{to_sys}",
                'filepath': tmp_path,
                'info': info,
                'file_size': original_info.get('file_size', 0)
            }
            datasets.append(new_dataset)
            session[UPLOAD_SESSION_KEY] = datasets
        
        return jsonify({
            'success': True,
            'new_dataset_id': new_id,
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
        return jsonify({
            'count': len(result),
            'geojson': json.loads(result.to_json()),
            'fields': [col for col in result.columns if col != 'geometry']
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
        return jsonify({
            'count': len(result),
            'geojson': json.loads(result.to_json()),
            'fields': [col for col in result.columns if col != 'geometry']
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
    
    if not operation or not dataset1:
        return jsonify({'error': '缺少必要参数'}), 400
    
    try:
        result = None
        result_id = None
        
        if operation == 'intersection':
            result = spatial_analyzer.intersection(dataset1, dataset2)
            result_id = f'{dataset1}_intersect_{dataset2}'
        elif operation == 'union':
            result = spatial_analyzer.union(dataset1, dataset2)
            result_id = f'{dataset1}_union_{dataset2}'
        elif operation == 'difference':
            result = spatial_analyzer.difference(dataset1, dataset2)
            result_id = f'{dataset1}_diff_{dataset2}'
        elif operation == 'symmetric_difference':
            result = spatial_analyzer.symmetric_difference(dataset1, dataset2)
            result_id = f'{dataset1}_symdiff_{dataset2}'
        else:
            return jsonify({'error': f'不支持的操作: {operation}'}), 400
        
        if result is not None and not result.empty:
            spatial_analyzer.add_dataset(result_id, result)
            
            converter = GeoConverter(result)
            task_dir = tempfile.mkdtemp(dir=app.config['RESULT_FOLDER'])
            files = converter.convert(output_format, task_dir, result_id)
            
            if len(files) > 1:
                zip_path = GeoConverter.zip_files(files, task_dir, f'{result_id}.zip')
                download_url = f'/api/download/{os.path.basename(task_dir)}/{os.path.basename(zip_path)}'
            else:
                download_url = f'/api/download/{os.path.basename(task_dir)}/{os.path.basename(files[0])}'
            
            return jsonify({
                'success': True,
                'result_id': result_id,
                'count': len(result),
                'geojson': json.loads(result.to_json()),
                'download_url': download_url
            })
        else:
            return jsonify({
                'success': True,
                'count': 0,
                'geojson': {'type': 'FeatureCollection', 'features': []}
            })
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
            gdf = spatial_analyzer.datasets.get(ds_id)
            if gdf is not None:
                converter = GeoConverter(gdf)
                files = converter.convert(output_format, task_dir, ds_id)
                all_files.extend(files)
        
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
    datasets = get_session_datasets()
    datasets = [ds for ds in datasets if ds['id'] != dataset_id]
    session[UPLOAD_SESSION_KEY] = datasets
    
    spatial_analyzer.remove_dataset(dataset_id)
    
    return jsonify({'success': True})


@app.route('/api/coord-systems')
def list_coord_systems():
    return jsonify({'systems': Config.COORDINATE_SYSTEMS})


@app.route('/api/output-formats')
def list_output_formats():
    return jsonify({'formats': Config.ALLOWED_OUTPUT_FORMATS})


if __name__ == '__main__':
    app.run(debug=True, host='0.0.0.0', port=5000)
