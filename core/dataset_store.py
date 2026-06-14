import os
import json
import time
import threading
from core.parser import GeoDataFrame, GeoParser


class DatasetStore:
    def __init__(self, data_dir):
        self.data_dir = data_dir
        self.index_file = os.path.join(data_dir, 'datasets.json')
        self._lock = threading.Lock()
        self.datasets = {}
        self._ensure_dirs()
        self._load_index()

    def _ensure_dirs(self):
        os.makedirs(self.data_dir, exist_ok=True)
        geojson_dir = os.path.join(self.data_dir, 'geojson')
        os.makedirs(geojson_dir, exist_ok=True)

    def _load_index(self):
        if os.path.exists(self.index_file):
            try:
                with open(self.index_file, 'r', encoding='utf-8') as f:
                    index = json.load(f)
                
                for ds_id, meta in index.items():
                    try:
                        geojson_path = os.path.join(self.data_dir, 'geojson', f'{ds_id}.geojson')
                        if os.path.exists(geojson_path):
                            parser = GeoParser(geojson_path)
                            gdf = parser.get_geodataframe()
                            self.datasets[ds_id] = {
                                'meta': meta,
                                'gdf': gdf
                            }
                    except Exception as e:
                        print(f'加载数据集 {ds_id} 失败: {e}')
            except Exception as e:
                print(f'加载数据集索引失败: {e}')
                self.datasets = {}

    def _save_index(self):
        index = {}
        for ds_id, data in self.datasets.items():
            index[ds_id] = data['meta']
        
        with open(self.index_file, 'w', encoding='utf-8') as f:
            json.dump(index, f, ensure_ascii=False, indent=2)

    def add_dataset(self, ds_id, name, gdf, file_size=0, source_file=None, extra_meta=None):
        geojson_path = os.path.join(self.data_dir, 'geojson', f'{ds_id}.geojson')
        
        with open(geojson_path, 'w', encoding='utf-8') as f:
            f.write(gdf.to_json())
        
        parser = GeoParser(geojson_path)
        info = parser.get_info()
        
        meta = {
            'id': ds_id,
            'name': name,
            'file_size': file_size,
            'source_file': source_file,
            'geojson_path': geojson_path,
            'info': info,
            'created_at': time.time()
        }
        
        if extra_meta:
            meta.update(extra_meta)
        
        with self._lock:
            self.datasets[ds_id] = {
                'meta': meta,
                'gdf': gdf.copy()
            }
            self._save_index()
        
        return meta

    def get_dataset(self, ds_id):
        data = self.datasets.get(ds_id)
        if data:
            return data['gdf'].copy()
        return None

    def get_meta(self, ds_id):
        data = self.datasets.get(ds_id)
        if data:
            return data['meta']
        return None

    def get_all_meta(self):
        return [data['meta'] for data in self.datasets.values()]

    def list_datasets(self):
        return list(self.datasets.keys())

    def remove_dataset(self, ds_id):
        with self._lock:
            if ds_id in self.datasets:
                meta = self.datasets[ds_id]['meta']
                geojson_path = meta.get('geojson_path')
                if geojson_path and os.path.exists(geojson_path):
                    try:
                        os.remove(geojson_path)
                    except:
                        pass
                
                del self.datasets[ds_id]
                self._save_index()
                return True
        return False

    def update_dataset(self, ds_id, gdf=None, name=None):
        with self._lock:
            if ds_id not in self.datasets:
                return False
            
            if gdf is not None:
                geojson_path = os.path.join(self.data_dir, 'geojson', f'{ds_id}.geojson')
                with open(geojson_path, 'w', encoding='utf-8') as f:
                    f.write(gdf.to_json())
                self.datasets[ds_id]['gdf'] = gdf.copy()
                
                parser = GeoParser(geojson_path)
                self.datasets[ds_id]['meta']['info'] = parser.get_info()
            
            if name is not None:
                self.datasets[ds_id]['meta']['name'] = name
            
            self._save_index()
            return True

    def get_geojson(self, ds_id):
        data = self.datasets.get(ds_id)
        if data:
            return json.loads(data['gdf'].to_json())
        return None
