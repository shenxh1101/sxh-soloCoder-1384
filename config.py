import os

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

class Config:
    SECRET_KEY = os.environ.get('SECRET_KEY', 'geo-convert-secret-key')
    UPLOAD_FOLDER = os.path.join(BASE_DIR, 'uploads')
    RESULT_FOLDER = os.path.join(BASE_DIR, 'results')
    DATA_STORE_DIR = os.path.join(BASE_DIR, 'data_store')
    MAX_CONTENT_LENGTH = 500 * 1024 * 1024
    LARGE_FILE_THRESHOLD = 50 * 1024 * 1024
    
    ALLOWED_INPUT_EXTENSIONS = {
        '.shp', '.shx', '.dbf', '.prj', '.cpg', '.sbn', '.sbx',
        '.geojson', '.json',
        '.kml',
        '.gpx',
        '.zip'
    }
    
    SHAPEFILE_PARTS = {'.shp', '.shx', '.dbf', '.prj', '.cpg', '.sbn', '.sbx'}
    
    ALLOWED_OUTPUT_FORMATS = [
        'geojson',
        'topojson',
        'csv',
        'sqlite',
        'gpkg'
    ]
    
    COORDINATE_SYSTEMS = ['WGS84', 'GCJ02', 'BD09']
    
    TASK_EXPIRE_TIME = 3600 * 24
    
    os.makedirs(UPLOAD_FOLDER, exist_ok=True)
    os.makedirs(RESULT_FOLDER, exist_ok=True)
    os.makedirs(DATA_STORE_DIR, exist_ok=True)
