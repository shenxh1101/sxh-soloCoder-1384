class GeoApp {
    constructor() {
        this.map = null;
        this.datasets = {};
        this.layers = {};
        this.drawLayer = null;
        this.drawControl = null;
        this.currentQueryResult = null;
        this.queryLayer = null;
        this.analysisLayer = null;
        this.layerColors = ['#667eea', '#f5222d', '#fa8c16', '#52c41a', '#13c2c2', '#722ed1', '#eb2f96', '#faad14'];
        this.tasks = {};
        this.taskPollTimers = {};
        
        this.init();
    }

    init() {
        this.initMap();
        this.bindEvents();
        this.loadDatasets();
    }

    initMap() {
        this.map = L.map('map').setView([39.9042, 116.4074], 10);
        
        L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
            attribution: '© OpenStreetMap contributors',
            maxZoom: 18
        }).addTo(this.map);

        this.drawLayer = new L.FeatureGroup();
        this.map.addLayer(this.drawLayer);

        this.drawControl = new L.Control.Draw({
            draw: {
                polygon: true,
                rectangle: true,
                circle: false,
                marker: true,
                polyline: false,
                circlemarker: false
            },
            edit: {
                featureGroup: this.drawLayer,
                edit: false,
                remove: true
            }
        });
        this.map.addControl(this.drawControl);

        this.map.on(L.Draw.Event.CREATED, (e) => {
            this.drawLayer.clearLayers();
            const layer = e.layer;
            this.drawLayer.addLayer(layer);
            this.handleDrawCreate(layer, e.layerType);
        });
    }

    bindEvents() {
        const uploadArea = document.getElementById('uploadArea');
        const fileInput = document.getElementById('fileInput');
        const uploadBtn = document.getElementById('uploadBtn');

        uploadBtn.addEventListener('click', () => fileInput.click());
        uploadArea.addEventListener('click', (e) => {
            if (e.target.id !== 'uploadBtn') {
                fileInput.click();
            }
        });

        fileInput.addEventListener('change', (e) => this.handleFileSelect(e.target.files));

        uploadArea.addEventListener('dragover', (e) => {
            e.preventDefault();
            uploadArea.classList.add('dragover');
        });

        uploadArea.addEventListener('dragleave', () => {
            uploadArea.classList.remove('dragover');
        });

        uploadArea.addEventListener('drop', (e) => {
            e.preventDefault();
            uploadArea.classList.remove('dragover');
            this.handleFileSelect(e.dataTransfer.files);
        });

        document.getElementById('convertBtn').addEventListener('click', () => this.convertFormat());
        document.getElementById('batchDownloadBtn').addEventListener('click', () => this.batchDownload());
        document.getElementById('coordTransformBtn').addEventListener('click', () => this.coordTransform());
        document.getElementById('startQueryBtn').addEventListener('click', () => this.startQuery());
        document.getElementById('drawQueryBtn').addEventListener('click', () => this.startDrawQuery());
        document.getElementById('exportQueryBtn').addEventListener('click', () => this.exportQueryResult());
        document.getElementById('saveQueryBtn').addEventListener('click', () => this.saveQueryResultAsDataset());
        document.getElementById('analysisBtn').addEventListener('click', () => this.runSpatialAnalysis());

        document.getElementById('modalClose').addEventListener('click', () => this.closeModal());
        document.getElementById('modal').addEventListener('click', (e) => {
            if (e.target.id === 'modal') this.closeModal();
        });

        document.getElementById('queryType').addEventListener('change', (e) => {
            document.getElementById('pointQueryGroup').style.display = 
                e.target.value === 'point' ? 'block' : 'none';
        });
    }

    async handleFileSelect(files) {
        if (!files || files.length === 0) return;

        const formData = new FormData();
        for (let file of files) {
            formData.append('files', file);
        }

        this.showProgress('正在上传文件...', 10);

        try {
            const response = await fetch('/api/upload', {
                method: 'POST',
                body: formData
            });

            const data = await response.json();
            
            this.hideProgress();
            this.handleUploadResult(data.results, files);
            
        } catch (error) {
            this.hideProgress();
            alert('上传失败: ' + error.message);
        }
    }

    handleUploadResult(results, files) {
        const fileList = document.getElementById('fileList');
        
        results.forEach((result, index) => {
            const fileItem = document.createElement('div');
            fileItem.className = 'file-item';
            
            const statusClass = result.status === 'completed' ? 'status-success' : 
                               result.status === 'failed' ? 'status-error' : 'status-pending';
            const statusText = result.status === 'completed' ? '✓ 完成' :
                              result.status === 'failed' ? '✗ 失败' : '⏳ 处理中';
            
            fileItem.innerHTML = `
                <span class="file-name">${result.filename}</span>
                <span class="file-status ${statusClass}">${statusText}</span>
            `;
            fileList.appendChild(fileItem);

            if (result.task_id) {
                this.pollTaskStatus(result.task_id, (task) => {
                    const statusEl = fileItem.querySelector('.file-status');
                    statusEl.className = `file-status status-${task.status === 'completed' ? 'success' : task.status === 'failed' ? 'error' : 'pending'}`;
                    statusEl.textContent = task.status === 'completed' ? '✓ 完成' :
                                           task.status === 'failed' ? '✗ 失败' : `⏳ ${task.progress}%`;
                    
                    if (task.status === 'completed' && task.result) {
                        const dsId = task.result.id;
                        this.addDataset({
                            id: dsId,
                            name: task.result.name,
                            info: task.result.info,
                            file_size: result.file_size
                        });
                        if (task.result.geojson) {
                            this.addDatasetToMap(dsId, task.result.name, task.result.geojson);
                        } else {
                            this.loadDatasetGeoJSON(dsId);
                        }
                    }
                });
            } else if (result.status === 'completed') {
                this.addDataset({
                    id: result.id,
                    name: result.filename,
                    info: result.info,
                    file_size: result.file_size
                });
                this.addDatasetToMap(result.id, result.filename, result.geojson);
            }
        });

        this.updateDatasetSelects();
    }

    async loadDatasets() {
        try {
            const response = await fetch('/api/datasets');
            const data = await response.json();
            
            data.datasets.forEach(ds => {
                this.addDataset(ds);
                this.loadDatasetGeoJSON(ds.id);
            });
            
            this.updateDatasetSelects();
        } catch (e) {
            console.log('加载数据集失败', e);
        }
    }

    addDataset(dataset) {
        this.datasets[dataset.id] = dataset;
        this.renderDatasetList();
    }

    async loadDatasetGeoJSON(datasetId) {
        try {
            const response = await fetch(`/api/dataset/${datasetId}/geojson`);
            const geojson = await response.json();
            
            const ds = this.datasets[datasetId];
            if (ds) {
                this.addDatasetToMap(datasetId, ds.name, geojson);
            }
        } catch (e) {
            console.error('加载GeoJSON失败', e);
        }
    }

    addDatasetToMap(id, name, geojson) {
        if (this.layers[id]) {
            return;
        }
        
        const colorIndex = Object.keys(this.layers).length % this.layerColors.length;
        const color = this.layerColors[colorIndex];

        const layer = L.geoJSON(geojson, {
            style: (feature) => ({
                color: color,
                weight: 2,
                opacity: 0.8,
                fillColor: color,
                fillOpacity: 0.3
            }),
            pointToLayer: (feature, latlng) => {
                return L.circleMarker(latlng, {
                    radius: 5,
                    fillColor: color,
                    color: color,
                    weight: 1,
                    opacity: 1,
                    fillOpacity: 0.8
                });
            },
            onEachFeature: (feature, layer) => {
                const props = feature.properties || {};
                let popupContent = `<h4>${name}</h4>`;
                for (let key in props) {
                    if (key !== 'geometry') {
                        popupContent += `<div class="popup-attr">
                            <span class="attr-label">${key}:</span>
                            <span class="attr-value">${props[key]}</span>
                        </div>`;
                    }
                }
                layer.bindPopup(popupContent);
                
                layer.on('click', () => {
                    this.showFeatureProperties(feature.properties);
                });
            }
        });

        this.layers[id] = {
            layer: layer,
            name: name,
            color: color,
            visible: true
        };

        layer.addTo(this.map);
        try {
            const bounds = layer.getBounds();
            if (bounds.isValid()) {
                this.map.fitBounds(bounds);
            }
        } catch(e) {}

        this.renderLayerControls();
    }

    renderDatasetList() {
        const list = document.getElementById('datasetList');
        
        if (Object.keys(this.datasets).length === 0) {
            list.innerHTML = '<p class="empty-hint">暂无数据，请先上传文件</p>';
            return;
        }

        list.innerHTML = '';
        for (let id in this.datasets) {
            const ds = this.datasets[id];
            const item = document.createElement('div');
            item.className = 'dataset-item';
            item.dataset.id = id;
            
            const info = ds.info || {};
            const infoText = `${info.feature_count || 0} 个要素 | ${(info.feature_types || []).join(', ') || '未知'}`;
            
            const typeBadge = ds.source_dataset ? 
                `<span class="badge badge-ct">坐标转换</span>` :
                ds.operation ?
                `<span class="badge badge-an">空间分析</span>` :
                '';
            
            item.innerHTML = `
                <div class="ds-name">${ds.name} ${typeBadge}</div>
                <div class="ds-info">${infoText}</div>
                <div class="ds-actions">
                    <button class="btn btn-outline" onclick="app.zoomToDataset('${id}')">定位</button>
                    <button class="btn btn-danger" onclick="app.deleteDataset('${id}')">删除</button>
                </div>
            `;
            list.appendChild(item);
        }
    }

    renderLayerControls() {
        const controls = document.getElementById('layerControls');
        controls.innerHTML = '';

        for (let id in this.layers) {
            const layerInfo = this.layers[id];
            const item = document.createElement('div');
            item.className = 'layer-item';
            item.innerHTML = `
                <input type="checkbox" ${layerInfo.visible ? 'checked' : ''} id="layer-${id}">
                <div class="layer-color" style="background: ${layerInfo.color}"></div>
                <span>${layerInfo.name}</span>
            `;
            
            item.querySelector('input').addEventListener('change', (e) => {
                this.toggleLayer(id, e.target.checked);
            });
            
            controls.appendChild(item);
        }

        const legend = document.getElementById('legend');
        if (Object.keys(this.layers).length > 0) {
            legend.style.display = 'block';
            const legendContent = document.getElementById('legendContent');
            legendContent.innerHTML = '';
            for (let id in this.layers) {
                const layerInfo = this.layers[id];
                const legendItem = document.createElement('div');
                legendItem.className = 'layer-item';
                legendItem.innerHTML = `
                    <div class="layer-color" style="background: ${layerInfo.color}"></div>
                    <span>${layerInfo.name}</span>
                `;
                legendContent.appendChild(legendItem);
            }
        }
    }

    toggleLayer(id, visible) {
        const layerInfo = this.layers[id];
        if (!layerInfo) return;

        layerInfo.visible = visible;
        if (visible) {
            layerInfo.layer.addTo(this.map);
        } else {
            this.map.removeLayer(layerInfo.layer);
        }
    }

    zoomToDataset(id) {
        const layerInfo = this.layers[id];
        if (layerInfo && layerInfo.layer) {
            try {
                const bounds = layerInfo.layer.getBounds();
                if (bounds.isValid()) {
                    this.map.fitBounds(bounds);
                }
            } catch(e) {}
        }
    }

    async deleteDataset(id) {
        if (!confirm('确定要删除这个数据集吗？')) return;

        try {
            await fetch(`/api/dataset/${id}`, { method: 'DELETE' });
            
            delete this.datasets[id];
            
            if (this.layers[id]) {
                this.map.removeLayer(this.layers[id].layer);
                delete this.layers[id];
            }
            
            this.renderDatasetList();
            this.renderLayerControls();
            this.updateDatasetSelects();
        } catch (e) {
            alert('删除失败: ' + e.message);
        }
    }

    updateDatasetSelects() {
        const selects = ['convertDataset', 'coordDataset', 'queryDataset', 'analysisDataset1', 'analysisDataset2'];
        
        selects.forEach(selectId => {
            const select = document.getElementById(selectId);
            if (!select) return;
            
            const currentValue = select.value;
            select.innerHTML = '<option value="">请选择</option>';
            
            for (let id in this.datasets) {
                const ds = this.datasets[id];
                const option = document.createElement('option');
                option.value = id;
                option.textContent = ds.name;
                select.appendChild(option);
            }
            
            if (currentValue && this.datasets[currentValue]) {
                select.value = currentValue;
            }
        });
    }

    async convertFormat() {
        const datasetId = document.getElementById('convertDataset').value;
        const coordSys = document.getElementById('convertCoordSys').value;
        
        const formatCheckboxes = document.querySelectorAll('#outputFormats input:checked');
        const formats = Array.from(formatCheckboxes).map(cb => cb.value);

        if (!datasetId) {
            alert('请选择数据集');
            return;
        }
        if (formats.length === 0) {
            alert('请至少选择一种输出格式');
            return;
        }

        this.showProgress('正在转换格式...', 10);

        try {
            const response = await fetch('/api/convert', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    dataset_id: datasetId,
                    format: formats[0],
                    coord_sys: coordSys
                })
            });

            const data = await response.json();

            if (data.is_async) {
                this.hideProgress();
                this.addTask(data.task_id, '格式转换');
            } else {
                this.hideProgress();
                if (data.download_url) {
                    window.location.href = data.download_url;
                }
            }
        } catch (error) {
            this.hideProgress();
            alert('转换失败: ' + error.message);
        }
    }

    async batchDownload() {
        const datasetIds = Object.keys(this.datasets);
        if (datasetIds.length === 0) {
            alert('没有可下载的数据集');
            return;
        }

        if (!confirm(`确定要打包下载 ${datasetIds.length} 个数据集吗？`)) return;

        this.showProgress('正在打包...', 30);

        try {
            const response = await fetch('/api/batch-download', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ dataset_ids: datasetIds, format: 'geojson' })
            });

            const data = await response.json();
            this.hideProgress();

            if (data.success && data.download_url) {
                window.location.href = data.download_url;
            } else {
                alert('打包失败');
            }
        } catch (error) {
            this.hideProgress();
            alert('打包失败: ' + error.message);
        }
    }

    async coordTransform() {
        const datasetId = document.getElementById('coordDataset').value;
        const fromCoord = document.getElementById('fromCoord').value;
        const toCoord = document.getElementById('toCoord').value;

        if (!datasetId) {
            alert('请选择数据集');
            return;
        }

        if (fromCoord === toCoord) {
            alert('源坐标系和目标坐标系不能相同');
            return;
        }

        this.showProgress('正在转换坐标系...', 20);

        try {
            const response = await fetch('/api/coord-transform', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    dataset_id: datasetId,
                    from: fromCoord,
                    to: toCoord
                })
            });

            const data = await response.json();
            this.hideProgress();

            if (data.success) {
                this.addDataset({
                    id: data.new_dataset_id,
                    name: data.new_dataset_name,
                    info: data.info,
                    file_size: this.datasets[datasetId]?.file_size || 0,
                    source_dataset: datasetId
                });
                
                this.addDatasetToMap(data.new_dataset_id, data.new_dataset_name, data.geojson);
                this.updateDatasetSelects();
                
                alert(`坐标系转换完成！\n新数据集: ${data.new_dataset_name}\n已添加到数据列表，刷新页面后仍然存在。`);
            } else {
                alert('转换失败: ' + data.error);
            }
        } catch (error) {
            this.hideProgress();
            alert('转换失败: ' + error.message);
        }
    }

    startQuery() {
        const queryType = document.getElementById('queryType').value;
        const datasetId = document.getElementById('queryDataset').value;

        if (!datasetId) {
            alert('请选择要查询的数据集');
            return;
        }

        if (queryType === 'point') {
            const pointStr = document.getElementById('queryPoint').value;
            const buffer = parseFloat(document.getElementById('queryBuffer').value) || 0;
            
            if (!pointStr) {
                alert('请输入查询坐标');
                return;
            }

            const parts = pointStr.split(',').map(s => parseFloat(s.trim()));
            if (parts.length !== 2 || isNaN(parts[0]) || isNaN(parts[1])) {
                alert('坐标格式不正确，请输入：经度, 纬度');
                return;
            }

            this.queryByPoint(datasetId, parts[0], parts[1], buffer);
        } else if (queryType === 'bbox') {
            alert('请点击"在地图上绘制"按钮，在地图上绘制矩形进行查询');
        }
    }

    startDrawQuery() {
        const datasetId = document.getElementById('queryDataset').value;
        if (!datasetId) {
            alert('请先选择要查询的数据集');
            return;
        }
        
        const queryType = document.getElementById('queryType').value;
        this.drawLayer.clearLayers();
        
        alert(`请在地图上${queryType === 'point' ? '点击绘制点' : '绘制矩形'}进行查询`);
    }

    handleDrawCreate(layer, layerType) {
        const datasetId = document.getElementById('queryDataset').value;
        if (!datasetId) return;

        if (layerType === 'marker') {
            const latlng = layer.getLatLng();
            const buffer = parseFloat(document.getElementById('queryBuffer').value) || 0;
            this.queryByPoint(datasetId, latlng.lng, latlng.lat, buffer);
        } else if (layerType === 'rectangle') {
            const bounds = layer.getBounds();
            this.queryByBbox(datasetId, bounds.getWest(), bounds.getSouth(), bounds.getEast(), bounds.getNorth());
        }
    }

    async queryByPoint(datasetId, lon, lat, buffer) {
        this.showProgress('正在查询...', 30);

        try {
            const response = await fetch('/api/query/point', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ dataset_id: datasetId, lon, lat, buffer })
            });

            const data = await response.json();
            this.hideProgress();

            this.showQueryResult(data, datasetId);
        } catch (error) {
            this.hideProgress();
            alert('查询失败: ' + error.message);
        }
    }

    async queryByBbox(datasetId, minx, miny, maxx, maxy) {
        this.showProgress('正在查询...', 30);

        try {
            const response = await fetch('/api/query/bbox', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ dataset_id: datasetId, minx, miny, maxx, maxy })
            });

            const data = await response.json();
            this.hideProgress();

            this.showQueryResult(data, datasetId);
        } catch (error) {
            this.hideProgress();
            alert('查询失败: ' + error.message);
        }
    }

    showQueryResult(data, datasetId) {
        const resultDiv = document.getElementById('queryResult');
        resultDiv.innerHTML = `<span class="query-count">查询到 ${data.count} 个要素</span>`;
        
        document.getElementById('exportQueryBtn').style.display = data.count > 0 ? 'inline-block' : 'none';
        document.getElementById('saveQueryBtn').style.display = data.count > 0 ? 'inline-block' : 'none';

        if (this.queryLayer) {
            this.map.removeLayer(this.queryLayer);
        }

        if (data.count > 0) {
            this.currentQueryResult = data.geojson;
            
            this.queryLayer = L.geoJSON(data.geojson, {
                style: {
                    color: '#ff4d4f',
                    weight: 3,
                    opacity: 1,
                    fillColor: '#ff4d4f',
                    fillOpacity: 0.5
                },
                pointToLayer: (feature, latlng) => {
                    return L.circleMarker(latlng, {
                        radius: 6,
                        fillColor: '#ff4d4f',
                        color: '#fff',
                        weight: 2,
                        opacity: 1,
                        fillOpacity: 1
                    });
                },
                onEachFeature: (feature, layer) => {
                    const props = feature.properties || {};
                    let popupContent = '<h4>查询结果</h4>';
                    for (let key in props) {
                        if (key !== 'geometry') {
                            popupContent += `<div class="popup-attr">
                                <span class="attr-label">${key}:</span>
                                <span class="attr-value">${props[key]}</span>
                            </div>`;
                        }
                    }
                    layer.bindPopup(popupContent);
                }
            }).addTo(this.map);
        }
    }

    exportQueryResult() {
        if (!this.currentQueryResult) return;

        const dataStr = JSON.stringify(this.currentQueryResult);
        const blob = new Blob([dataStr], { type: 'application/json' });
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = 'query_result.geojson';
        a.click();
        URL.revokeObjectURL(url);
    }

    async saveQueryResultAsDataset() {
        if (!this.currentQueryResult) {
            alert('没有查询结果可保存');
            return;
        }

        const name = prompt('请输入查询结果数据集名称：', '查询结果_' + new Date().toLocaleString().replace(/[:\/]/g, '-'));
        if (!name) return;

        try {
            const response = await fetch('/api/query/save', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    geojson: this.currentQueryResult,
                    name: name
                })
            });

            const data = await response.json();

            if (data.success) {
                this.addDataset({
                    id: data.id,
                    name: data.name,
                    info: data.info,
                    file_size: 0
                });
                this.addDatasetToMap(data.id, data.name, this.currentQueryResult);
                this.updateDatasetSelects();
                alert(`查询结果已保存为数据集：${data.name}\n可用于后续空间分析和格式转换，刷新页面后仍然存在。`);
            } else {
                alert('保存失败: ' + data.error);
            }
        } catch (error) {
            alert('保存失败: ' + error.message);
        }
    }

    async runSpatialAnalysis() {
        const operation = document.getElementById('analysisOperation').value;
        const dataset1 = document.getElementById('analysisDataset1').value;
        const dataset2 = document.getElementById('analysisDataset2').value;
        const format = document.getElementById('analysisFormat').value;

        if (!dataset1 || !dataset2) {
            alert('请选择两个数据集');
            return;
        }

        if (dataset1 === dataset2) {
            alert('请选择不同的数据集');
            return;
        }

        const opNames = {
            'intersection': '求交',
            'union': '求并',
            'difference': '求差',
            'symmetric_difference': '对称差'
        };

        this.showProgress(`正在执行${opNames[operation]}分析...`, 20);

        try {
            const response = await fetch('/api/spatial-analysis', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    operation,
                    dataset1,
                    dataset2,
                    format,
                    save_result: true
                })
            });

            const data = await response.json();
            this.hideProgress();

            if (data.success) {
                if (this.analysisLayer) {
                    this.map.removeLayer(this.analysisLayer);
                }

                if (data.count > 0) {
                    this.analysisLayer = L.geoJSON(data.geojson, {
                        style: {
                            color: '#52c41a',
                            weight: 3,
                            opacity: 1,
                            fillColor: '#52c41a',
                            fillOpacity: 0.5
                        },
                        onEachFeature: (feature, layer) => {
                            const props = feature.properties || {};
                            let popupContent = '<h4>分析结果</h4>';
                            for (let key in props) {
                                if (key !== 'geometry') {
                                    popupContent += `<div class="popup-attr">
                                        <span class="attr-label">${key}:</span>
                                        <span class="attr-value">${props[key]}</span>
                                    </div>`;
                                }
                            }
                            layer.bindPopup(popupContent);
                        }
                    }).addTo(this.map);

                    try {
                        this.map.fitBounds(this.analysisLayer.getBounds());
                    } catch(e) {}

                    if (data.result_id && data.result_name) {
                        this.addDataset({
                            id: data.result_id,
                            name: data.result_name,
                            info: data.info,
                            file_size: 0,
                            operation: operation
                        });
                        this.addDatasetToMap(data.result_id, data.result_name, data.geojson);
                        this.updateDatasetSelects();
                    }
                }

                let msg = `分析完成！共 ${data.count} 个要素`;
                if (data.result_name) {
                    msg += `\n\n结果已保存为数据集：${data.result_name}\n可在数据列表中选择用于后续操作，刷新页面后仍然存在。`;
                }
                if (data.download_url) {
                    msg += `\n\n是否立即下载结果？点击确定下载。`;
                    if (confirm(msg)) {
                        window.location.href = data.download_url;
                    }
                } else {
                    alert(msg);
                }
            } else {
                alert('分析失败: ' + data.error);
            }
        } catch (error) {
            this.hideProgress();
            alert('分析失败: ' + error.message);
        }
    }

    showFeatureProperties(props) {
        const modalBody = document.getElementById('modalBody');
        let html = '<table class="attr-table">';
        
        for (let key in props) {
            if (key !== 'geometry') {
                html += `<tr><th>${key}</th><td>${props[key]}</td></tr>`;
            }
        }
        
        html += '</table>';
        modalBody.innerHTML = html;
        
        document.getElementById('modal').style.display = 'flex';
    }

    closeModal() {
        document.getElementById('modal').style.display = 'none';
    }

    showProgress(title, progress) {
        document.getElementById('progressTitle').textContent = title;
        document.getElementById('progressFill').style.width = progress + '%';
        document.getElementById('progressText').textContent = progress + '%';
        document.getElementById('progressOverlay').style.display = 'flex';
    }

    updateProgress(progress, message) {
        document.getElementById('progressFill').style.width = progress + '%';
        document.getElementById('progressText').textContent = progress + '%';
        if (message) {
            document.getElementById('progressMessage').textContent = message;
        }
    }

    hideProgress() {
        document.getElementById('progressOverlay').style.display = 'none';
    }

    addTask(taskId, type) {
        this.tasks[taskId] = { id: taskId, type, status: 'running' };
        this.renderTaskList();
        this.pollTaskStatus(taskId, (task) => {
            this.tasks[taskId] = task;
            this.renderTaskList();
        });
    }

    pollTaskStatus(taskId, callback) {
        const poll = async () => {
            try {
                const response = await fetch(`/api/task/${taskId}`);
                const task = await response.json();
                callback(task);

                if (task.status === 'completed' || task.status === 'failed') {
                    delete this.taskPollTimers[taskId];
                } else {
                    this.taskPollTimers[taskId] = setTimeout(poll, 1000);
                }
            } catch (e) {
                console.error('轮询任务状态失败', e);
            }
        };
        
        if (this.taskPollTimers[taskId]) {
            clearTimeout(this.taskPollTimers[taskId]);
        }
        poll();
    }

    renderTaskList() {
        const list = document.getElementById('taskList');
        const taskIds = Object.keys(this.tasks);

        if (taskIds.length === 0) {
            list.innerHTML = '<p class="empty-hint">暂无任务</p>';
            return;
        }

        list.innerHTML = '';
        taskIds.forEach(id => {
            const task = this.tasks[id];
            const item = document.createElement('div');
            item.className = 'task-item';
            
            const statusText = task.status === 'completed' ? '✓ 完成' :
                              task.status === 'failed' ? '✗ 失败' :
                              task.status === 'running' ? '⏳ 运行中' : '⏳ 等待中';
            const statusClass = task.status === 'completed' ? 'status-success' :
                               task.status === 'failed' ? 'status-error' : 'status-pending';

            let downloadLink = '';
            if (task.status === 'completed' && task.result && task.result.download_url) {
                downloadLink = `<a href="${task.result.download_url}" class="btn btn-outline" style="font-size:11px;padding:2px 6px;margin-top:4px;">下载</a>`;
            }

            item.innerHTML = `
                <div class="task-header">
                    <span class="task-type">${task.type}</span>
                    <span class="task-status ${statusClass}">${statusText}</span>
                </div>
                <div class="task-progress">
                    <div class="task-progress-fill" style="width:${task.progress || 0}%"></div>
                </div>
                <div class="task-msg">${task.message || ''}</div>
                ${downloadLink}
            `;
            list.appendChild(item);
        });
    }
}

const app = new GeoApp();
