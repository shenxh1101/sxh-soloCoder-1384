import os

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

class Config:
    SECRET_KEY = os.environ.get('SECRET_KEY', 'geo-convert-secret-key')
    UPLOAD_FOLDER = os.path.join(BASE_DIR, 'uploads')
    RESULT_FOLDER = os.path.join(BASE_DIR, 'results')
    MAX_CONTENT_LENGTH = 500 * 1024 * 1024
    LARGE_FILE_THRESHOLD = 50 * 1024 * 1024
    
    ALLOWED_INPUT_EXTENSIONS = {
        '.shp', '.shx', '.dbf', '.prj', '.cpg',
        '.geojson', '.json',
        '.kml',
        '.gpx'
    }
    
    ALLOWED_OUTPUT_FORMATS = [
        'geojson',
        'topojson',
        'csv',
        'sqlite'
    ]
    
    COORDINATE_SYSTEMS = ['WGS84', 'GCJ02', 'BD09']
    
    TASK_EXPIRE_TIME = 3600
    
    os.makedirs(UPLOAD_FOLDER, exist_ok=True)
    os.makedirs(RESULT_FOLDER, exist_ok=True)
