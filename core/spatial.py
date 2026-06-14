import json
import pandas as pd
from shapely.geometry import Point, Polygon, box
from .parser import GeoDataFrame
from . import parser as parser_module


class SpatialAnalyzer:
    def __init__(self):
        self.datasets = {}

    def add_dataset(self, name, gdf):
        self.datasets[name] = gdf.copy()
        if self.datasets[name].crs is None:
            self.datasets[name].crs = 'EPSG:4326'

    def remove_dataset(self, name):
        if name in self.datasets:
            del self.datasets[name]

    def list_datasets(self):
        return list(self.datasets.keys())

    def query_by_point(self, dataset_name, lon, lat, buffer=0.001):
        if dataset_name not in self.datasets:
            raise ValueError(f"数据集不存在: {dataset_name}")
        
        gdf = self.datasets[dataset_name]
        point = Point(lon, lat)
        
        if buffer > 0:
            query_geom = point.buffer(buffer)
        else:
            query_geom = point
        
        mask = gdf.intersects(query_geom)
        result = gdf[mask]
        
        return result

    def query_by_bbox(self, dataset_name, minx, miny, maxx, maxy):
        if dataset_name not in self.datasets:
            raise ValueError(f"数据集不存在: {dataset_name}")
        
        gdf = self.datasets[dataset_name]
        bbox = box(minx, miny, maxx, maxy)
        
        mask = gdf.intersects(bbox)
        result = gdf[mask]
        
        return result

    def query_by_polygon(self, dataset_name, polygon_coords):
        if dataset_name not in self.datasets:
            raise ValueError(f"数据集不存在: {dataset_name}")
        
        gdf = self.datasets[dataset_name]
        poly = Polygon(polygon_coords)
        
        mask = gdf.intersects(poly)
        result = gdf[mask]
        
        return result

    def intersection(self, dataset1_name, dataset2_name):
        if dataset1_name not in self.datasets:
            raise ValueError(f"数据集不存在: {dataset1_name}")
        if dataset2_name not in self.datasets:
            raise ValueError(f"数据集不存在: {dataset2_name}")
        
        gdf1 = self.datasets[dataset1_name]
        gdf2 = self.datasets[dataset2_name]
        
        result = parser_module.overlay(gdf1, gdf2, how='intersection')
        
        return result

    def union(self, dataset1_name, dataset2_name):
        if dataset1_name not in self.datasets:
            raise ValueError(f"数据集不存在: {dataset1_name}")
        if dataset2_name not in self.datasets:
            raise ValueError(f"数据集不存在: {dataset2_name}")
        
        gdf1 = self.datasets[dataset1_name]
        gdf2 = self.datasets[dataset2_name]
        
        result = parser_module.overlay(gdf1, gdf2, how='union')
        
        return result

    def difference(self, dataset1_name, dataset2_name):
        if dataset1_name not in self.datasets:
            raise ValueError(f"数据集不存在: {dataset1_name}")
        if dataset2_name not in self.datasets:
            raise ValueError(f"数据集不存在: {dataset2_name}")
        
        gdf1 = self.datasets[dataset1_name]
        gdf2 = self.datasets[dataset2_name]
        
        result = parser_module.overlay(gdf1, gdf2, how='difference')
        
        return result

    def symmetric_difference(self, dataset1_name, dataset2_name):
        if dataset1_name not in self.datasets:
            raise ValueError(f"数据集不存在: {dataset1_name}")
        if dataset2_name not in self.datasets:
            raise ValueError(f"数据集不存在: {dataset2_name}")
        
        gdf1 = self.datasets[dataset1_name]
        gdf2 = self.datasets[dataset2_name]
        
        result = parser_module.overlay(gdf1, gdf2, how='symmetric_difference')
        
        return result

    def spatial_join(self, dataset1_name, dataset2_name, how='inner', predicate='intersects'):
        if dataset1_name not in self.datasets:
            raise ValueError(f"数据集不存在: {dataset1_name}")
        if dataset2_name not in self.datasets:
            raise ValueError(f"数据集不存在: {dataset2_name}")
        
        gdf1 = self.datasets[dataset1_name]
        gdf2 = self.datasets[dataset2_name]
        
        result = parser_module.sjoin(gdf1, gdf2, how=how, predicate=predicate)
        
        return result

    def buffer_analysis(self, dataset_name, distance):
        if dataset_name not in self.datasets:
            raise ValueError(f"数据集不存在: {dataset_name}")
        
        gdf = self.datasets[dataset_name]
        result = gdf.buffer(distance)
        
        return result

    def dissolve(self, dataset_name, by=None):
        if dataset_name not in self.datasets:
            raise ValueError(f"数据集不存在: {dataset_name}")
        
        gdf = self.datasets[dataset_name]
        result = gdf.dissolve(by=by)
        
        return result

    def centroid(self, dataset_name):
        if dataset_name not in self.datasets:
            raise ValueError(f"数据集不存在: {dataset_name}")
        
        gdf = self.datasets[dataset_name].copy()
        centroids = gdf.centroid
        gdf._geometry = centroids.tolist()
        
        return gdf

    def area_calculation(self, dataset_name, crs=None):
        if dataset_name not in self.datasets:
            raise ValueError(f"数据集不存在: {dataset_name}")
        
        gdf = self.datasets[dataset_name].copy()
        areas = gdf.area
        
        result = gdf.copy()
        result.df['area'] = areas.values
        
        return result

    def length_calculation(self, dataset_name, crs=None):
        if dataset_name not in self.datasets:
            raise ValueError(f"数据集不存在: {dataset_name}")
        
        gdf = self.datasets[dataset_name].copy()
        lengths = gdf.length
        
        result = gdf.copy()
        result.df['length'] = lengths.values
        
        return result

    def gdf_to_geojson(self, gdf):
        return json.loads(gdf.to_json())

    def gdf_to_dict(self, gdf):
        return {
            'type': 'FeatureCollection',
            'features': json.loads(gdf.to_json())['features'],
            'count': len(gdf),
            'fields': list(gdf.df.columns)
        }
