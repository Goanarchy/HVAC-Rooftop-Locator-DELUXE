/**
 * Módulo de Visualización Satelital HD y Visión por Computadora (Leaflet.js)
 * Conecta con el endpoint /api/detect-rtus para detección fotogramétrica real en azoteas,
 * renderiza cajas delimitadoras (Bounding Boxes L x W), lupa de aumento 4x y capas HD.
 */

const HVACMapManager = {
  map: null,
  canvasRenderer: null,
  activeBuilding: null,
  buildingsOverlayLayerGroup: null,
  processedLayerGroup: null,
  zonesOverlayLayerGroup: null,
  somersetBoundaryLayerGroup: null,
  isSomersetBoundsVisible: true,
  _somersetBoundaries: null,
  activeLayerGroup: null,
  caliperLayerGroup: null,
  boundingBoxLayerGroup: null,
  solarLayerGroup: null,
  isBuildingsOverlayVisible: true,
  isZonesOverlayVisible: true,
  isCaliperActive: false,
  isPinningActive: false,
  isLoupeActive: false,
  isScanning: false,
  caliperPoints: [],
  layers: {},
  currentFilter: 'sharp',
  _unitLayers: new Map(),
  _auxLayers: new Map(),
  _suppressMapClickUntil: 0,
  _hasFocusedOnce: false,
  _scanSeq: 0,
  _scanAbortController: null,
  _loupeRafPending: false,
  _pendingLoupeEvent: null,
  _lastLoupeKey: '',
  _toastTimer: null,
  _lastProcessedOverlaySignature: '',

  _escapeHtml(s) {
    return String(s == null ? '' : s)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  },

  // ===== OFFLINE CACHE (S3 / LOCAL) =====
  _offlineCache: {
    enabled: false,
    db: null,
    downloadQueue: [],
    isDownloading: false,
    totalTiles: 0,
    downloadedTiles: 0,
    currentLayer: 'njOrtho2020',
    bbox: null,
    minZoom: 15,
    maxZoom: 21
  },

  /**
   * Inicializa el visor de mapa con Google Satellite HD nativo y motor Canvas
   */
  initMap(containerId = "map") {
    const somersetCenter = [40.532334, -74.528674];

    this.canvasRenderer = L.canvas({ padding: 0.35 });

    this.map = L.map(containerId, {
      center: somersetCenter,
      zoom: 20,
      maxZoom: 21,
      minZoom: 11,
      zoomControl: false,
      preferCanvas: true,
      renderer: this.canvasRenderer,
      tapTolerance: 18,
      zoomSnap: 0.5,
      wheelDebounceTime: 40,
      inertiaDeceleration: 2800
    });

    L.control.zoom({ position: 'bottomright' }).addTo(this.map);
    L.control.scale({ imperial: true, metric: true, position: 'bottomleft' }).addTo(this.map);

    this.layers = {
      googleSatellite: L.tileLayer('https://mt1.google.com/vt/lyrs=s&x={x}&y={y}&z={z}', {
        attribution: '&copy; Google Maps Satellite HD',
        maxNativeZoom: 20,
        maxZoom: 21
      }),
      googleHybrid: L.tileLayer('https://mt1.google.com/vt/lyrs=y&x={x}&y={y}&z={z}', {
        attribution: '&copy; Google Maps Hybrid HD',
        maxNativeZoom: 20,
        maxZoom: 21
      }),
      esriSatellite: L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}', {
        attribution: 'Tiles &copy; Esri, Maxar',
        maxNativeZoom: 19,
        maxZoom: 21
      }),
      osm: L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
        attribution: '&copy; OpenStreetMap contributors',
        maxZoom: 19
      }),
      // NJOGIS Orthoimagery (Gratis, sin API Key) — WMTS endpoint con GoogleMapsCompatible
      // Solo 2012, 2015, 2020 tienen WMTS; 2025 no disponible en WMTS público
      njOrtho2020: L.tileLayer('https://maps.nj.gov/arcgis/rest/services/Basemap/Orthos_Natural_2020_NJ_WM/MapServer/WMTS/tile/1.0.0/Basemap_Orthos_Natural_2020_NJ_WM/default/GoogleMapsCompatible/{z}/{y}/{x}', {
        attribution: '&copy; NJOGIS 2020 Orthoimagery (1ft)',
        maxNativeZoom: 18,
        maxZoom: 22,
        bounds: L.latLngBounds([[40.1, -75.6], [41.4, -73.9]])
      }),
      njOrtho2015: L.tileLayer('https://maps.nj.gov/arcgis/rest/services/Basemap/Orthos_Natural_2015_NJ_WM/MapServer/WMTS/tile/1.0.0/Basemap_Orthos_Natural_2015_NJ_WM/default/GoogleMapsCompatible/{z}/{y}/{x}', {
        attribution: '&copy; NJOGIS 2015 Orthoimagery (1ft)',
        maxNativeZoom: 18,
        maxZoom: 22,
        bounds: L.latLngBounds([[40.1, -75.6], [41.4, -73.9]])
      }),
      njOrtho2012: L.tileLayer('https://maps.nj.gov/arcgis/rest/services/Basemap/Orthos_Natural_2012_NJ_WM/MapServer/WMTS/tile/1.0.0/Basemap_Orthos_Natural_2012_NJ_WM/default/GoogleMapsCompatible/{z}/{y}/{x}', {
        attribution: '&copy; NJOGIS 2012 Orthoimagery (1ft)',
        maxNativeZoom: 18,
        maxZoom: 22,
        bounds: L.latLngBounds([[40.1, -75.6], [41.4, -73.9]])
      }),
      // NYC Open Data Orthoimagery - endpoint no accesible públicamente, comentado
      // nycOrtho: L.tileLayer('...', { ... }),
      // USGS NAIP - WMTS GoogleMapsCompatible solo hasta zoom 13, no práctico para inspección de tejados
      // usgsNaip: L.tileLayer('https://basemap.nationalmap.gov/arcgis/rest/services/USGSImageryOnly/MapServer/WMTS/tile/1.0.0/USGSImageryOnly/default/GoogleMapsCompatible/{z}/{y}/{x}', {
      //   attribution: '&copy; USGS NAIP (60cm)',
      //   maxNativeZoom: 13,
      //   maxZoom: 13,
      //   bounds: L.latLngBounds([[24.5, -125], [49.4, -66.9]])
      // })
    };

    // Google Satellite HD como predeterminado
    this.layers.googleSatellite.addTo(this.map);

    // Grupos de capas
    this.somersetBoundaryLayerGroup = L.layerGroup().addTo(this.map);
    this.zonesOverlayLayerGroup = L.layerGroup().addTo(this.map);
    this.buildingsOverlayLayerGroup = L.layerGroup().addTo(this.map);
    this.processedLayerGroup = L.layerGroup().addTo(this.map);
    this.activeLayerGroup = L.layerGroup().addTo(this.map);
    this.boundingBoxLayerGroup = L.layerGroup().addTo(this.map);
    this.caliperLayerGroup = L.layerGroup().addTo(this.map);
    this.solarLayerGroup = L.layerGroup();

    this.loadSomersetBoundaries();
    this.map.on('moveend', () => this._updateSomersetZoneBadge());

    // Filtro de nitidez
    this.setTileFilter('sharp');

    // Eventos — bloquear propagación desde toolbars y botones flotantes para que nunca disparen escaneos accidentales
    ['mapFloatingToolbar', 'isolatedScanBar', 'addCircleBanner', 'caliperBanner', 'mapToolsPopover', 'rooftopLoupe', 'somersetZoneBadge'].forEach(domId => {
      const el = document.getElementById(domId);
      if (el && L && L.DomEvent) {
        L.DomEvent.disableClickPropagation(el);
        L.DomEvent.disableScrollPropagation(el);
      }
    });

    this.map.on('click', (e) => {
      if (performance.now() < (this._suppressMapClickUntil || 0)) {
        return;
      }
      const orig = e.originalEvent;
      if (orig && orig.target && orig.target.closest && orig.target.closest('.map-floating-toolbar, #isolatedScanBar, #addCircleBanner, #caliperBanner, #mapToolsPopover, .leaflet-control, .leaflet-popup, .rtu-circle-ctrl')) {
        return;
      }
      this._handleMapClick(e);
    });
    this.map.on('mousemove', (e) => this._handleMouseMove(e));

    window.addEventListener('resize', () => {
      if (this.map) this.map.invalidateSize({ animate: false });
    });

    setTimeout(() => {
      if (this.map) this.map.invalidateSize({ animate: false });
    }, 300);

    // Event listener para selector de capas base
    const layerSel = document.getElementById('mapLayerSelect');
    if (layerSel) {
      layerSel.addEventListener('change', (e) => {
        this.setBaseLayer(e.target.value);
        this._showToast(`🗺️ Capa: ${this._getLayerDisplayName(e.target.value)}`);
      });
    }

    // Event listener para selector de filtro de nitidez
    const filterSel = document.getElementById('mapFilterSelect');
    if (filterSel) {
      filterSel.addEventListener('change', (e) => {
        this.setTileFilter(e.target.value);
        this._showToast(`🎨 Filtro: ${e.target.options[e.target.selectedIndex].text}`);
      });
    }

    console.log("HVAC Map Manager con motor de Visión por Computadora + Canvas activo.");
  },

  setBaseLayer(layerKey) {
    Object.values(this.layers).forEach(layer => {
      if (this.map.hasLayer(layer)) {
        this.map.removeLayer(layer);
      }
    });

    if (this.layers[layerKey]) {
      this.layers[layerKey].addTo(this.map);
      this.setTileFilter(this.currentFilter);
    }
  },

  autoSelectBestLayer() {
    if (!this.map) return;
    const center = this.map.getCenter();
    const zoom = this.map.getZoom();
    const lat = center.lat;
    const lng = center.lng;

    // Definir límites aproximados
    const inNJ = lat >= 40.1 && lat <= 41.4 && lng >= -75.6 && lng <= -73.9;

    let bestLayer = 'googleSatellite'; // fallback

    if (inNJ) {
      // NJ: 2020 (1ft) es la mejor disponible via WMTS (max zoom 18)
      if (zoom <= 18) {
        bestLayer = 'njOrtho2020';
      } else {
        bestLayer = 'googleSatellite';
      }
    } else {
      // Fuera de NJ: Google Satélite
      bestLayer = 'googleSatellite';
    }

    // Verificar que la capa existe y tiene tiles en el zoom actual
    const layer = this.layers[bestLayer];
    if (layer && zoom > (layer.options.maxNativeZoom || 21)) {
      // Si zoom excede maxNativeZoom, bajar a una capa que sí soporte
      if (bestLayer === 'njOrtho2020' && zoom > 18) bestLayer = 'googleSatellite';
    }

    this.setBaseLayer(bestLayer);
    this._updateLayerSelectorUI(bestLayer);
    this._showToast(`🎯 Capa óptima: ${this._getLayerDisplayName(bestLayer)}`);
  },

  _getLayerDisplayName(key) {
    const names = {
      googleSatellite: 'Google Satélite HD',
      googleHybrid: 'Google Híbrido HD',
      esriSatellite: 'Esri Clarity HD',
      osm: 'OpenStreetMap',
      njOrtho2020: 'NJ 2020 (1ft)',
      njOrtho2015: 'NJ 2015 (1ft)',
      njOrtho2012: 'NJ 2012 (1ft)'
    };
    return names[key] || key;
  },

  _updateLayerSelectorUI(layerKey) {
    const sel = document.getElementById('mapLayerSelect');
    if (sel) sel.value = layerKey;
  },

  // ===== COMPARADOR TEMPORAL / TIME SLIDER =====
  _timeCompareState: {
    enabled: false,
    baseLayer: 'njOrtho2015',
    targetLayer: 'njOrtho2020',
    swipePosition: 50, // 0-100, 50 = mitad
    changeDetection: false,
    baseLayerInstance: null,
    targetLayerInstance: null,
    swipeDiv: null
  },

  toggleTimeCompare() {
    const section = document.getElementById('timeCompareSection');
    const state = this._timeCompareState;
    const btnOpen = document.getElementById('toolBtnTimeCompare');

    if (!state.enabled) {
      state.enabled = true;
      const baseSel = document.getElementById('timeBaseYear');
      const targetSel = document.getElementById('timeCompareYear');
      state.baseLayer = (baseSel && this.layers[baseSel.value]) ? baseSel.value : 'njOrtho2015';
      state.targetLayer = (targetSel && this.layers[targetSel.value]) ? targetSel.value : 'njOrtho2020';

      this._createSwipeLayers();

      if (section) section.classList.remove('hidden');
      if (btnOpen) btnOpen.classList.add('active');
      this._showToast(`🕐 Comparador temporal: ${this._getLayerDisplayName(state.baseLayer)} ↔ ${this._getLayerDisplayName(state.targetLayer)}`);
    } else {
      this.closeTimeCompare();
    }
  },

  closeTimeCompare() {
    const section = document.getElementById('timeCompareSection');
    const state = this._timeCompareState;
    const btnOpen = document.getElementById('toolBtnTimeCompare');
    if (section) section.classList.add('hidden');
    if (btnOpen) btnOpen.classList.remove('active');
    if (!state.enabled) return;
    this._destroySwipeLayers();
    state.enabled = false;
    state.changeDetection = false;
    this.setBaseLayer(this._lastBaseLayer || 'googleSatellite');
    this._showToast('🕐 Comparador temporal desactivado');
  },

  _createSwipeLayers() {
    const state = this._timeCompareState;
    const map = this.map;
    
    // Guardar capa base actual
    this._lastBaseLayer = this._getCurrentBaseLayer();
    
    // Remover capa base actual
    Object.values(this.layers).forEach(layer => {
      if (map.hasLayer(layer)) map.removeLayer(layer);
    });
    
    // Crear instancias separadas para swipe (clonar opciones y garantizar zoom 22)
    const baseSrc = this.layers[state.baseLayer] || this.layers.njOrtho2015;
    const targetSrc = this.layers[state.targetLayer] || this.layers.njOrtho2020;
    const baseOpts = baseSrc.options;
    const targetOpts = targetSrc.options;
    
    state.baseLayerInstance = L.tileLayer(baseSrc._url, { ...baseOpts, maxZoom: Math.max(baseOpts.maxZoom || 18, 22) });
    state.targetLayerInstance = L.tileLayer(targetSrc._url, { ...targetOpts, maxZoom: Math.max(targetOpts.maxZoom || 18, 22) });
    
    // Añadir ambas capas
    state.baseLayerInstance.addTo(map);
    state.targetLayerInstance.addTo(map);
    
    // Crear div de swipe (clip-path en target layer)
    this._createSwipeContainer();
    this.updateSwipe(state.swipePosition);
  },

  _createSwipeContainer() {
    const state = this._timeCompareState;
    const map = this.map;
    const targetPane = map && map.getPanes().tilePane;
    if (!targetPane || !state.targetLayerInstance) return;

    const attach = () => {
      if (!state.enabled || !state.targetLayerInstance) return;
      const targetContainer = state.targetLayerInstance._container;
      if (targetContainer) {
        targetContainer.style.position = 'absolute';
        targetContainer.style.inset = '0';
        state.swipeContainer = targetContainer;
        this.updateSwipe(state.swipePosition);
        if (state.changeDetection) this._applyChangeDetection();
      }
    };
    attach();
    if (!state.swipeContainer) {
      state.targetLayerInstance.once('load', attach);
      requestAnimationFrame(attach);
    }
  },

  _destroySwipeLayers() {
    const state = this._timeCompareState;
    const map = this.map;
    
    if (state.baseLayerInstance && map.hasLayer(state.baseLayerInstance)) {
      map.removeLayer(state.baseLayerInstance);
    }
    if (state.targetLayerInstance && map.hasLayer(state.targetLayerInstance)) {
      map.removeLayer(state.targetLayerInstance);
    }
    state.baseLayerInstance = null;
    state.targetLayerInstance = null;
    state.swipeContainer = null;
  },

  setTimeCompareBase(layerKey) {
    const state = this._timeCompareState;
    if (layerKey === state.targetLayer) {
      // Evitar mismo layer en ambos
      document.getElementById('timeBaseYear').value = state.baseLayer;
      return;
    }
    state.baseLayer = layerKey;
    if (state.enabled) {
      this._destroySwipeLayers();
      this._createSwipeLayers();
    }
  },

  setTimeCompareTarget(layerKey) {
    const state = this._timeCompareState;
    if (layerKey === state.baseLayer) {
      document.getElementById('timeCompareYear').value = state.targetLayer;
      return;
    }
    state.targetLayer = layerKey;
    if (state.enabled) {
      this._destroySwipeLayers();
      this._createSwipeLayers();
    }
  },

  updateSwipe(percent) {
    const state = this._timeCompareState;
    state.swipePosition = parseInt(percent, 10);
    
    const valEl = document.getElementById('swipeValue');
    if (valEl) valEl.textContent = `${state.swipePosition}%`;
    
    if (!state.enabled || !state.swipeContainer) return;
    
    // Clip-path: polygon para efecto swipe vertical
    // 0% = todo base (izquierda), 100% = todo target (derecha)
    const pct = state.swipePosition / 100;
    const clipPath = `polygon(${pct * 100}% 0, 100% 0, 100% 100%, ${pct * 100}% 100%)`;
    state.swipeContainer.style.clipPath = clipPath;
    state.swipeContainer.style.webkitClipPath = clipPath;
  },

  toggleChangeDetection() {
    const state = this._timeCompareState;
    const btn = document.getElementById('btnChangeDetection');
    
    state.changeDetection = !state.changeDetection;
    
    if (state.changeDetection) {
      if (btn) {
        btn.classList.remove('bg-amber-900/50', 'hover:bg-amber-900');
        btn.classList.add('bg-emerald-900/50', 'hover:bg-emerald-900', 'border-emerald-500/40');
        btn.innerHTML = '🔍 Cambios Activos';
      }
      this._applyChangeDetection();
      this._showToast('🔍 Detección de cambios activada (experimental)');
    } else {
      if (btn) {
        btn.classList.remove('bg-emerald-900/50', 'hover:bg-emerald-900', 'border-emerald-500/40');
        btn.classList.add('bg-amber-900/50', 'hover:bg-amber-900', 'border-amber-500/40');
        btn.innerHTML = '🔍 Detectar Cambios';
      }
      this._removeChangeDetection();
      this._showToast('🔍 Detección de cambios desactivada');
    }
  },

  _applyChangeDetection() {
    const state = this._timeCompareState;
    if (!state.enabled || !state.targetLayerInstance) return;
    
    const container = state.targetLayerInstance._container;
    if (container) {
      // Filtro CSS para resaltar diferencias: difference blend mode
      container.style.mixBlendMode = 'difference';
      container.style.opacity = '0.7';
      container.style.filter = 'contrast(200%) brightness(120%)';
    }
  },

  _removeChangeDetection() {
    const state = this._timeCompareState;
    if (!state.targetLayerInstance) return;
    
    const container = state.targetLayerInstance._container;
    if (container) {
      container.style.mixBlendMode = 'normal';
      container.style.opacity = '1';
      container.style.filter = 'none';
    }
  },

  resetTimeCompare() {
    const state = this._timeCompareState;
    
    // Reset selects
    document.getElementById('timeBaseYear').value = 'njOrtho2015';
    document.getElementById('timeCompareYear').value = 'njOrtho2020';
    document.getElementById('timeSwipeSlider').value = 50;
    document.getElementById('swipeValue').textContent = '50%';
    
    // Reset state
    state.baseLayer = 'njOrtho2015';
    state.targetLayer = 'njOrtho2020';
    state.swipePosition = 50;
    
    if (state.enabled) {
      this._destroySwipeLayers();
      this._createSwipeLayers();
    }
    
    // Reset change detection
    if (state.changeDetection) {
      this.toggleChangeDetection();
    }
    
    this._showToast('↩️ Comparador temporal reiniciado');
  },

  // ===== OFFLINE CACHE (S3 / INDEXEDDB) =====
  async _initOfflineCacheDB() {
    return new Promise((resolve, reject) => {
      const request = indexedDB.open('HVAC_OfflineCache', 1);
      request.onerror = () => reject(request.error);
      request.onsuccess = () => {
        this._offlineCache.db = request.result;
        resolve(request.result);
      };
      request.onupgradeneeded = (event) => {
        const db = event.target.result;
        if (!db.objectStoreNames.contains('tiles')) {
          const store = db.createObjectStore('tiles', { keyPath: 'key' });
          store.createIndex('layer', 'layer', { unique: false });
          store.createIndex('z', 'z', { unique: false });
        }
        if (!db.objectStoreNames.contains('metadata')) {
          db.createObjectStore('metadata', { keyPath: 'key' });
        }
      };
    });
  },

  async openOfflineCacheManager() {
    if (!this._offlineCache.db) {
      await this._initOfflineCacheDB();
    }
    
    // Calcular bbox actual del mapa
    const bounds = this.map.getBounds();
    this._offlineCache.bbox = {
      north: bounds.getNorth(),
      south: bounds.getSouth(),
      east: bounds.getEast(),
      west: bounds.getWest()
    };
    
    // Mostrar modal de gestión de caché
    this._showOfflineCacheModal();
  },

  _showOfflineCacheModal() {
    const cache = this._offlineCache;
    const bbox = cache.bbox || this.map.getBounds();
    
    // Estimar tiles
    const tileCount = this._estimateTileCount(bbox, cache.minZoom, cache.maxZoom);
    
    const modalHtml = `
      <div id="offlineCacheModal" class="fixed inset-0 z-[1000] flex items-center justify-center bg-black/70 backdrop-blur-sm" onclick="event.target===this && HVACMapManager.closeOfflineCacheModal()">
        <div class="bg-slate-950 border border-slate-700 rounded-xl p-4 w-full max-w-md max-h-[80vh] overflow-y-auto shadow-2xl">
          <div class="flex items-center justify-between mb-4">
            <h3 class="text-lg font-bold text-white">📦 Caché Offline (S3 / IndexedDB)</h3>
            <button onclick="HVACMapManager.closeOfflineCacheModal()" class="text-slate-400 hover:text-white text-xl">✕</button>
          </div>
          
          <div class="space-y-3 text-sm">
            <div class="bg-slate-900/50 p-3 rounded-lg">
              <div class="text-slate-300">Capa: <span class="text-cyan-300 font-mono" id="cacheLayerName">${this._getLayerDisplayName(cache.currentLayer)}</span></div>
              <div class="text-slate-300">Zooms: <span class="text-cyan-300 font-mono" id="cacheZoomRange">${cache.minZoom}–${cache.maxZoom}</span></div>
              <div class="text-slate-300">Tiles estimados: <span class="text-amber-300 font-mono" id="cacheTileEstimate">${tileCount.toLocaleString()}</span></div>
              <div class="text-slate-300">Tamaño estimado: <span class="text-amber-300 font-mono" id="cacheSizeEstimate">${(tileCount * 25 / 1024).toFixed(1)} MB</span></div>
            </div>
            
            <div class="grid grid-cols-2 gap-2">
              <select id="cacheLayerSelect" class="col-span-2 bg-slate-900 text-slate-200 text-xs px-2 py-1.5 rounded border-slate-700 outline-none" onchange="HVACMapManager.setCacheLayer(this.value)">
                <option value="njOrtho2020" ${cache.currentLayer === 'njOrtho2020' ? 'selected' : ''}>NJ 2020 (1ft)</option>
                <option value="njOrtho2015" ${cache.currentLayer === 'njOrtho2015' ? 'selected' : ''}>NJ 2015 (1ft)</option>
                <option value="njOrtho2012" ${cache.currentLayer === 'njOrtho2012' ? 'selected' : ''}>NJ 2012 (1ft)</option>
                <option value="esriSatellite" ${cache.currentLayer === 'esriSatellite' ? 'selected' : ''}>Esri Clarity HD</option>
                <option value="googleSatellite" ${cache.currentLayer === 'googleSatellite' ? 'selected' : ''}>Google Satélite HD</option>
              </select>
              <input type="number" id="cacheMinZoom" value="${cache.minZoom}" min="10" max="21" class="bg-slate-900 text-slate-200 text-xs px-2 py-1.5 rounded border-slate-700 outline-none" placeholder="Min Zoom" onchange="HVACMapManager.setCacheMinZoom(this.value)">
              <input type="number" id="cacheMaxZoom" value="${cache.maxZoom}" min="10" max="21" class="bg-slate-900 text-slate-200 text-xs px-2 py-1.5 rounded border-slate-700 outline-none" placeholder="Max Zoom" onchange="HVACMapManager.setCacheMaxZoom(this.value)">
            </div>
            
            <div class="flex gap-2">
              <button onclick="HVACMapManager.useCurrentBoundsForCache()" class="flex-1 bg-slate-800 hover:bg-slate-700 text-slate-200 text-xs py-2 rounded border border-slate-700">📍 Usar Vista Actual</button>
              <button onclick="HVACMapManager.useSomersetBoundsForCache()" class="flex-1 bg-indigo-900/50 hover:bg-indigo-900 text-indigo-200 text-xs py-2 rounded border border-indigo-500/40">🗺️ Todo Somerset</button>
            </div>
            
            <div id="cacheProgressSection" class="hidden space-y-2">
              <div class="flex justify-between text-xs">
                <span class="text-slate-300">Progreso:</span>
                <span id="cacheProgressText" class="text-cyan-300 font-mono">0 / 0</span>
              </div>
              <div class="h-2 bg-slate-800 rounded-full overflow-hidden">
                <div id="cacheProgressBar" class="h-full bg-emerald-500 transition-all duration-300" style="width: 0%"></div>
              </div>
              <div id="cacheStatusText" class="text-[10px] text-slate-400 text-center">Preparando...</div>
            </div>
            
            <div class="flex gap-2 pt-2">
              <button id="btnStartCacheDownload" onclick="HVACMapManager.startOfflineCacheDownload()" class="flex-1 bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-bold py-2 rounded border border-emerald-400/50">⬇️ Descargar Caché</button>
              <button onclick="HVACMapManager.clearOfflineCache()" class="bg-red-900/50 hover:bg-red-900 text-red-300 text-xs font-semibold py-2 px-3 rounded border border-red-500/40">🗑️ Limpiar</button>
            </div>
            
            <div class="flex gap-2">
              <button onclick="HVACMapManager.toggleOfflineMode()" id="btnToggleOfflineMode" class="flex-1 bg-amber-900/50 hover:bg-amber-900 text-amber-200 text-xs font-bold py-2 rounded border border-amber-500/40" title="Usar solo tiles locales (sin red)">
                📴 Modo Offline: OFF
              </button>
              <button onclick="HVACMapManager.exportCacheManifest()" class="bg-slate-800 hover:bg-slate-700 text-slate-300 text-xs font-semibold py-2 px-3 rounded border border-slate-700">📋 Manifest</button>
            </div>
            
            <p class="text-[10px] text-slate-500 text-center mt-2">Fuente: NJOGIS vía S3 público (s3://njogis-imagery/) — ArcGIS REST cacheado. Cero coste, sin API Key.</p>
          </div>
        </div>
      </div>
    `;
    
    // Remover modal anterior si existe
    const existing = document.getElementById('offlineCacheModal');
    if (existing) existing.remove();
    
    document.body.insertAdjacentHTML('beforeend', modalHtml);
  },

  closeOfflineCacheModal() {
    const modal = document.getElementById('offlineCacheModal');
    if (modal) modal.remove();
  },

  setCacheLayer(layerKey) {
    this._offlineCache.currentLayer = layerKey;
    this._updateCacheEstimates();
  },

  setCacheMinZoom(val) {
    const v = parseInt(val, 10);
    if (v >= 10 && v <= this._offlineCache.maxZoom) {
      this._offlineCache.minZoom = v;
      this._updateCacheEstimates();
    }
  },

  setCacheMaxZoom(val) {
    const v = parseInt(val, 10);
    if (v >= this._offlineCache.minZoom && v <= 21) {
      this._offlineCache.maxZoom = v;
      this._updateCacheEstimates();
    }
  },

  useCurrentBoundsForCache() {
    const bounds = this.map.getBounds();
    this._offlineCache.bbox = {
      north: bounds.getNorth(),
      south: bounds.getSouth(),
      east: bounds.getEast(),
      west: bounds.getWest()
    };
    this._updateCacheEstimates();
    this._showToast('📍 BBox actualizada a vista actual del mapa');
  },

  useSomersetBoundsForCache() {
    this._offlineCache.bbox = {
      north: 41.4,
      south: 40.1,
      east: -73.9,
      west: -75.6
    };
    this._updateCacheEstimates();
    this._showToast('🗺️ BBox actualizada a todo Somerset County');
  },

  _estimateTileCount(bbox, minZoom, maxZoom) {
    let total = 0;
    for (let z = minZoom; z <= maxZoom; z++) {
      const nw = this._latLonToTile(bbox.north, bbox.west, z);
      const se = this._latLonToTile(bbox.south, bbox.east, z);
      const tilesX = Math.abs(se.x - nw.x) + 1;
      const tilesY = Math.abs(se.y - nw.y) + 1;
      total += tilesX * tilesY;
    }
    return total;
  },

  _latLonToTile(lat, lon, zoom) {
    const n = Math.pow(2, zoom);
    const x = Math.floor((lon + 180) / 360 * n);
    const y = Math.floor((1 - Math.log(Math.tan(lat * Math.PI / 180) + 1 / Math.cos(lat * Math.PI / 180)) / Math.PI) / 2 * n);
    return { x, y };
  },

  _tileToLatLon(x, y, zoom) {
    const n = Math.pow(2, zoom);
    const lon = x / n * 360 - 180;
    const lat = Math.atan(Math.sinh(Math.PI * (1 - 2 * y / n))) * 180 / Math.PI;
    return { lat, lon };
  },

  _updateCacheEstimates() {
    const cache = this._offlineCache;
    const bbox = cache.bbox || this.map.getBounds();
    const tileCount = this._estimateTileCount(bbox, cache.minZoom, cache.maxZoom);
    
    const elTile = document.getElementById('cacheTileEstimate');
    const elSize = document.getElementById('cacheSizeEstimate');
    const elLayer = document.getElementById('cacheLayerName');
    const elZoom = document.getElementById('cacheZoomRange');
    
    if (elTile) elTile.textContent = tileCount.toLocaleString();
    if (elSize) elSize.textContent = (tileCount * 25 / 1024).toFixed(1) + ' MB';
    if (elLayer) elLayer.textContent = this._getLayerDisplayName(cache.currentLayer);
    if (elZoom) elZoom.textContent = `${cache.minZoom}–${cache.maxZoom}`;
  },

  async startOfflineCacheDownload() {
    const cache = this._offlineCache;
    
    if (cache.isDownloading) {
      this._showToast('⚠️ Ya hay una descarga en curso');
      return;
    }
    
    if (!cache.db) {
      await this._initOfflineCacheDB();
    }
    
    const bbox = cache.bbox;
    if (!bbox) {
      this._showToast('⚠️ Define un área (BBox) primero');
      return;
    }
    
    // Verificar almacenamiento disponible
    if (navigator.storage && navigator.storage.estimate) {
      const estimate = await navigator.storage.estimate();
      const tileCount = this._estimateTileCount(bbox, cache.minZoom, cache.maxZoom);
      const neededBytes = tileCount * 25 * 1024; // ~25 KB por tile
      if (estimate.quota - estimate.usage < neededBytes * 1.2) {
        this._showToast(`⚠️ Espacio insuficiente: necesitas ~${(neededBytes/1024/1024).toFixed(1)} MB`);
        return;
      }
    }
    
    cache.isDownloading = true;
    cache.downloadQueue = [];
    cache.totalTiles = 0;
    cache.downloadedTiles = 0;
    
    // Generar cola de tiles
    for (let z = cache.minZoom; z <= cache.maxZoom; z++) {
      const nw = this._latLonToTile(bbox.north, bbox.west, z);
      const se = this._latLonToTile(bbox.south, bbox.east, z);
      const minX = Math.min(nw.x, se.x);
      const maxX = Math.max(nw.x, se.x);
      const minY = Math.min(nw.y, se.y);
      const maxY = Math.max(nw.y, se.y);
      
      for (let x = minX; x <= maxX; x++) {
        for (let y = minY; y <= maxY; y++) {
          cache.downloadQueue.push({ x, y, z, layer: cache.currentLayer });
        }
      }
    }
    
    cache.totalTiles = cache.downloadQueue.length;
    
    // Mostrar UI de progreso con guards por si se cierra el modal
    const progSec = document.getElementById('cacheProgressSection');
    const btnStart = document.getElementById('btnStartCacheDownload');
    if (progSec) progSec.classList.remove('hidden');
    if (btnStart) {
      btnStart.disabled = true;
      btnStart.textContent = '⏳ Descargando...';
    }
    
    this._showToast(`⬇️ Iniciando descarga de ${cache.totalTiles.toLocaleString()} tiles...`);
    
    // Procesar cola en lotes
    await this._processDownloadQueue();
  },

  async _processDownloadQueue() {
    const cache = this._offlineCache;
    const batchSize = 8; // Descargas concurrentes
    const layer = this.layers[cache.currentLayer] || this.layers.njOrtho2020 || this.layers.esriSatellite;
    if (!layer || !layer._url) {
      cache.isDownloading = false;
      this._showToast('⚠️ Capa no disponible para descarga offline');
      return;
    }
    const baseUrl = layer._url;
    
    const processBatch = async (batch) => {
      const promises = batch.map(async ({ x, y, z, layer: layerKey }) => {
        const key = `${layerKey}/${z}/${x}/${y}`;
        
        // Verificar si ya existe
        const existing = await this._getTileFromCache(key);
        if (existing) {
          cache.downloadedTiles++;
          this._updateCacheProgress();
          return;
        }
        
        const url = baseUrl.replace('{z}', z).replace('{x}', x).replace('{y}', y);
        
        try {
          const response = await fetch(url, { 
            mode: 'cors',
            credentials: 'omit'
          });
          
          if (response.ok) {
            const blob = await response.blob();
            await this._saveTileToCache(key, blob, layerKey, z);
          }
        } catch (e) {
          // Silenciar errores individuales, continuar con el resto
        }
        
        cache.downloadedTiles++;
        this._updateCacheProgress();
      });
      
      await Promise.all(promises);
    };
    
    while (cache.downloadQueue.length > 0) {
      if (!cache.isDownloading) break; // Permitir cancelación
      
      const batch = cache.downloadQueue.splice(0, batchSize);
      await processBatch(batch);
    }
    
    cache.isDownloading = false;
    
    // Actualizar UI final (el usuario pudo haber cerrado el modal durante la descarga)
    const btnDone = document.getElementById('btnStartCacheDownload');
    if (btnDone) {
      btnDone.disabled = false;
      btnDone.textContent = '✅ Completado';
    }
    setTimeout(() => {
      const btnReset = document.getElementById('btnStartCacheDownload');
      const progReset = document.getElementById('cacheProgressSection');
      if (btnReset) btnReset.textContent = '⬇️ Descargar Caché';
      if (progReset) progReset.classList.add('hidden');
    }, 3000);
    
    this._showToast(`✅ Caché offline completada: ${cache.downloadedTiles.toLocaleString()} tiles guardados`);
    
    // Actualizar contador en metadata
    await this._updateCacheMetadata();
  },

  _updateCacheProgress() {
    const cache = this._offlineCache;
    const pct = cache.totalTiles > 0 ? Math.round((cache.downloadedTiles / cache.totalTiles) * 100) : 0;
    
    const bar = document.getElementById('cacheProgressBar');
    const text = document.getElementById('cacheProgressText');
    const status = document.getElementById('cacheStatusText');
    
    if (bar) bar.style.width = `${pct}%`;
    if (text) text.textContent = `${cache.downloadedTiles.toLocaleString()} / ${cache.totalTiles.toLocaleString()}`;
    if (status) status.textContent = `${pct}% — ${cache.currentLayer} Z${cache.minZoom}–${cache.maxZoom}`;
  },

  async _saveTileToCache(key, blob, layer, z) {
    return new Promise((resolve, reject) => {
      if (!this._offlineCache.db) return resolve();
      
      const tx = this._offlineCache.db.transaction('tiles', 'readwrite');
      const store = tx.objectStore('tiles');
      store.put({ key, data: blob, layer, z, timestamp: Date.now() });
      tx.oncomplete = () => resolve();
      tx.onerror = () => reject(tx.error);
    });
  },

  async _getTileFromCache(key) {
    return new Promise((resolve, reject) => {
      if (!this._offlineCache.db) return resolve(null);
      
      const tx = this._offlineCache.db.transaction('tiles', 'readonly');
      const store = tx.objectStore('tiles');
      const request = store.get(key);
      request.onsuccess = () => resolve(request.result?.data || null);
      request.onerror = () => resolve(null);
    });
  },

  async _updateCacheMetadata() {
    const cache = this._offlineCache;
    return new Promise((resolve) => {
      if (!cache.db) return resolve();
      
      const tx = cache.db.transaction('metadata', 'readwrite');
      const store = tx.objectStore('metadata');
      store.put({
        key: 'stats',
        layer: cache.currentLayer,
        minZoom: cache.minZoom,
        maxZoom: cache.maxZoom,
        tileCount: cache.downloadedTiles,
        bbox: cache.bbox,
        updatedAt: Date.now()
      });
      tx.oncomplete = () => resolve();
    });
  },

  async clearOfflineCache() {
    if (!confirm('¿Eliminar TODO el caché offline? Esto liberará espacio pero requerirá redescargar.')) return;
    
    if (this._offlineCache.db) {
      const tx = this._offlineCache.db.transaction(['tiles', 'metadata'], 'readwrite');
      tx.objectStore('tiles').clear();
      tx.objectStore('metadata').clear();
      await new Promise(r => tx.oncomplete = r);
    }
    
    this._offlineCache.downloadedTiles = 0;
    this._updateCacheEstimates();
    this._showToast('🗑️ Caché offline limpiada');
  },

  toggleOfflineMode() {
    const cache = this._offlineCache;
    cache.enabled = !cache.enabled;
    
    const btn = document.getElementById('btnToggleOfflineMode');
    if (cache.enabled) {
      btn.classList.remove('bg-amber-900/50', 'hover:bg-amber-900', 'border-amber-500/40', 'text-amber-200');
      btn.classList.add('bg-emerald-900/50', 'hover:bg-emerald-900', 'border-emerald-500/40', 'text-emerald-200');
      btn.textContent = '📴 Modo Offline: ON';
      this._showToast('📴 Modo OFFLINE activado — solo tiles locales');
      this._enableOfflineTileLayer();
    } else {
      btn.classList.remove('bg-emerald-900/50', 'hover:bg-emerald-900', 'border-emerald-500/40', 'text-emerald-200');
      btn.classList.add('bg-amber-900/50', 'hover:bg-amber-900', 'border-amber-500/40', 'text-amber-200');
      btn.textContent = '📴 Modo Offline: OFF';
      this._showToast('🌐 Modo ONLINE — tiles desde servidor');
      this._disableOfflineTileLayer();
    }
  },

  _enableOfflineTileLayer() {
    // Crear capa personalizada que sirva desde IndexedDB
    const cache = this._offlineCache;
    const layerKey = cache.currentLayer;
    
    if (this._offlineTileLayer && this.map.hasLayer(this._offlineTileLayer)) {
      this.map.removeLayer(this._offlineTileLayer);
    }
    
    this._offlineTileLayer = L.tileLayer('', {
      async: true,
      tileSize: 256,
      maxZoom: 21,
      minZoom: cache.minZoom,
      bounds: cache.bbox ? L.latLngBounds([[cache.bbox.south, cache.bbox.west], [cache.bbox.north, cache.bbox.east]]) : undefined,
      createTile: (coords, done) => {
        const key = `${layerKey}/${coords.z}/${coords.x}/${coords.y}`;
        const img = document.createElement('img');
        img.crossOrigin = 'anonymous';
        
        this._getTileFromCache(key).then(blob => {
          if (blob) {
            const objUrl = URL.createObjectURL(blob);
            const cleanupUrl = () => { try { URL.revokeObjectURL(objUrl); } catch (_) {} };
            img.onload = cleanupUrl;
            img.onerror = cleanupUrl;
            img.src = objUrl;
            done(null, img);
          } else {
            // Tile no en caché - mostrar placeholder
            img.src = 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAQAAAAEACAYAAABccqhmAAAAFUlEQVR4Ae3BAQ0AAADCoPdPbQ43oAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAIB7A8cBAAAF2uUJAAAAAElFTkSuQmCC'; // 1px transparent
            done(null, img);
          }
        }).catch(() => {
          img.src = 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAQAAAAEACAYAAABccqhmAAAAFUlEQVR4Ae3BAQ0AAADCoPdPbQ43oAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAIB7A8cBAAAF2uUJAAAAAElFTkSuQmCC';
          done(null, img);
        });
        
        return img;
      }
    });
    
    // Remover capa base actual y añadir offline
    Object.values(this.layers).forEach(l => this.map.removeLayer(l));
    this._offlineTileLayer.addTo(this.map);
  },

  _disableOfflineTileLayer() {
    if (this._offlineTileLayer && this.map.hasLayer(this._offlineTileLayer)) {
      this.map.removeLayer(this._offlineTileLayer);
    }
    // Restaurar capa base por defecto
    this.setBaseLayer('googleSatellite');
  },

  async exportCacheManifest() {
    if (!this._offlineCache.db) {
      this._showToast('⚠️ No hay caché para exportar');
      return;
    }
    
    const allTiles = await new Promise((resolve) => {
      const tx = this._offlineCache.db.transaction('tiles', 'readonly');
      const store = tx.objectStore('tiles');
      const request = store.getAll();
      request.onsuccess = () => resolve(request.result);
    });
    
    const manifest = {
      version: 1,
      exportedAt: new Date().toISOString(),
      layer: this._offlineCache.currentLayer,
      minZoom: this._offlineCache.minZoom,
      maxZoom: this._offlineCache.maxZoom,
      bbox: this._offlineCache.bbox,
      tileCount: allTiles.length,
      tiles: allTiles.map(t => ({
        key: t.key,
        z: t.z,
        layer: t.layer,
        size: t.data?.size || 0,
        timestamp: t.timestamp
      }))
    };
    
    const blob = new Blob([JSON.stringify(manifest, null, 2)], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `hvac-offline-cache-${this._offlineCache.currentLayer}-${Date.now()}.json`;
    a.click();
    URL.revokeObjectURL(url);
    
    this._showToast('📋 Manifest exportado');
  },

  _getCurrentBaseLayer() {
    for (const [key, layer] of Object.entries(this.layers)) {
      if (this.map.hasLayer(layer)) return key;
    }
    return 'googleSatellite';
  },

  setTileFilter(filterName) {
    this.currentFilter = filterName;
    const tilePane = this.map.getPanes().tilePane;
    if (!tilePane) return;

    if (filterName === 'sharp') {
      tilePane.style.filter = 'contrast(135%) brightness(103%) saturate(115%)';
    } else if (filterName === 'solar') {
      tilePane.style.filter = 'contrast(165%) brightness(96%) saturate(85%)';
    } else if (filterName === 'thermal') {
      tilePane.style.filter = 'invert(1) hue-rotate(180deg) contrast(140%)';
    } else {
      tilePane.style.filter = 'none';
    }
  },

  /**
   * Renderiza la capa arquitectónica de edificios (Zona Industrial, Colegios, Iglesias, Salones, Comercial)
   * directamente sobre el mapa satelital para selección directa sin depender de pines GPS.
   */
  renderBuildingsOverlay(buildings) {
    if (!this.buildingsOverlayLayerGroup) return;
    // v1.5.0 · Si el conjunto y la geometría no cambiaron, no reconstruimos
    // 1.654 polígonos de Leaflet en cada tecla del buscador ni en cada check.
    // categoryColors y los círculos de RTU quedan intactos.
    const sig = buildings.map(b => [
      b.id, b.category || '', b.name || '', b.badge || '',
      (b.buildingMetrics && b.buildingMetrics.roofSqFt) || b.roofSqFt || '',
      (b.roofPolygon || []).length,
      b.roofPolygon && b.roofPolygon[0] ? b.roofPolygon[0].join(',') : ''
    ].join('~')).join('|');
    if (sig === this._lastBuildingsOverlaySignature && this.buildingsOverlayLayerGroup.getLayers().length) return;
    this._lastBuildingsOverlaySignature = sig;
    this.buildingsOverlayLayerGroup.clearLayers();

    const categoryColors = {
      industrial: '#f59e0b',
      school: '#3b82f6',
      church: '#a855f7',
      hall: '#ec4899',
      retail: '#14b8a6',
      office: '#10b981',
      medical: '#06b6d4',
      medical_hospitality: '#06b6d4',
      hospitality: '#06b6d4',
      municipal: '#ec4899',
      commercial: '#64748b'
    };

    buildings.forEach(b => {
      if (!b.roofPolygon || b.roofPolygon.length < 3) return;
      const color = categoryColors[b.category] || '#10b981';
      const multiRing = (b.innerPolygons && b.innerPolygons.length > 0)
        ? [b.roofPolygon, ...b.innerPolygons]
        : b.roofPolygon;

      const poly = L.polygon(multiRing, {
        renderer: this.canvasRenderer,
        color: color,
        weight: 1.5,
        fillColor: color,
        fillOpacity: 0.14
      });

      const sqFt = b.buildingMetrics && b.buildingMetrics.roofSqFt ? b.buildingMetrics.roofSqFt.toLocaleString() : 'N/A';
      const badgeLabel = this._escapeHtml(b.badge || (b.category ? b.category.toUpperCase() : 'COMERCIAL'));
      const safeName = this._escapeHtml(b.name || 'Inmueble');
      poly.bindTooltip(`
        <div style="font-size:11px; line-height:1.35;">
          <strong style="color:${color}">${badgeLabel}</strong><br>
          <strong>${safeName}</strong><br>
          <span style="color:#94a3b8;">Azotea: ${sqFt} sq ft • Clic para escanear RTUs</span>
        </div>
      `, { sticky: true });

      poly.on('click', (e) => {
        L.DomEvent.stopPropagation(e);
        if (performance.now() < (this._suppressMapClickUntil || 0)) return;
        if (this.isPinningActive || this.isCaliperActive) {
          this._handleMapClick(e);
          return;
        }
        if (window.HVACApp) {
          window.HVACApp.selectBuilding(b.id);
        }
      });

      poly.addTo(this.buildingsOverlayLayerGroup);
    });
  },

  /**
   * Capa macro: pinta en verde transparente solo los edificios con los 3 checks aprobados.
   * No es interactiva para no robar el clic de selección de las azoteas ni alterar los círculos de RTU.
   */
  renderProcessedOverlay(buildings) {
    if (!this.processedLayerGroup) return;
    const processedList = (buildings || []).filter(b => b && b.processed && b.roofPolygon && b.roofPolygon.length >= 3);
    const sig = processedList.map(b => `${b.id}:${b.roofPolygon.length}`).join('|');
    if (sig === this._lastProcessedOverlaySignature && this.processedLayerGroup.getLayers().length === processedList.length) return;
    this._lastProcessedOverlaySignature = sig;
    this.processedLayerGroup.clearLayers();
    processedList.forEach(b => {
      if (!b.processed || !b.roofPolygon || b.roofPolygon.length < 3) return;
      const multiRing = (b.innerPolygons && b.innerPolygons.length > 0)
        ? [b.roofPolygon, ...b.innerPolygons]
        : b.roofPolygon;
      L.polygon(multiRing, {
        renderer: this.canvasRenderer,
        color: '#22c55e',
        weight: 1,
        fillColor: '#22c55e',
        fillOpacity: 0.09,
        interactive: false
      }).addTo(this.processedLayerGroup);
    });
  },

  toggleBuildingsOverlay(forceState = null) {
    this.isBuildingsOverlayVisible = forceState !== null ? forceState : !this.isBuildingsOverlayVisible;
    const btn = document.getElementById("toolBtnRoofLayer");
    if (this.isBuildingsOverlayVisible) {
      if (!this.map.hasLayer(this.buildingsOverlayLayerGroup)) this.buildingsOverlayLayerGroup.addTo(this.map);
      if (this.processedLayerGroup && !this.map.hasLayer(this.processedLayerGroup)) this.processedLayerGroup.addTo(this.map);
      if (btn) btn.classList.add("active");
    } else {
      if (this.map.hasLayer(this.buildingsOverlayLayerGroup)) this.map.removeLayer(this.buildingsOverlayLayerGroup);
      if (this.processedLayerGroup && this.map.hasLayer(this.processedLayerGroup)) this.map.removeLayer(this.processedLayerGroup);
      if (btn) btn.classList.remove("active");
    }
  },

  /**
   * Demarca explícitamente en el mapa las zonas de Parqueo (amarillo) y Patios/Áreas Verdes (rosa),
   * garantizando separación visual frente a las azoteas de los edificios.
   */
  renderZonesOverlay(zonesData) {
    if (!this.zonesOverlayLayerGroup || !zonesData) return;
    this.zonesOverlayLayerGroup.clearLayers();

    (zonesData.parking || []).forEach(pk => {
      if (!pk.polygon || pk.polygon.length < 3) return;
      const p = L.polygon(pk.polygon, {
        renderer: this.canvasRenderer,
        color: '#eab308',
        weight: 1.5,
        dashArray: '4, 4',
        fillColor: '#eab308',
        fillOpacity: 0.08,
        interactive: true
      }).addTo(this.zonesOverlayLayerGroup);
      p.bindTooltip(`🅿️ <strong>Zona de Parqueo (Excluida de Azoteas)</strong><br>${pk.area_sqft ? pk.area_sqft.toLocaleString() + ' sq ft' : ''}`, { sticky: true });
    });

    (zonesData.patios || []).forEach(pt => {
      if (!pt.polygon || pt.polygon.length < 3) return;
      const p = L.polygon(pt.polygon, {
        renderer: this.canvasRenderer,
        color: '#f43f5e',
        weight: 1.5,
        dashArray: '3, 3',
        fillColor: '#f43f5e',
        fillOpacity: 0.09,
        interactive: true
      }).addTo(this.zonesOverlayLayerGroup);
      p.bindTooltip(`🌳 <strong>Patio / Zona Verde (Excluida de Azoteas)</strong><br>${this._escapeHtml(pt.name || '')}`, { sticky: true });
    });
  },

  toggleZonesOverlay(forceState = null) {
    this.isZonesOverlayVisible = forceState !== null ? forceState : !this.isZonesOverlayVisible;
    const btn = document.getElementById("toolBtnZonesLayer");
    if (this.isZonesOverlayVisible) {
      if (!this.map.hasLayer(this.zonesOverlayLayerGroup)) this.zonesOverlayLayerGroup.addTo(this.map);
      if (btn) btn.classList.add("active");
    } else {
      if (this.map.hasLayer(this.zonesOverlayLayerGroup)) this.map.removeLayer(this.zonesOverlayLayerGroup);
      if (btn) btn.classList.remove("active");
    }
  },

  async loadSomersetBoundaries() {
    if (!this.map || !this.somersetBoundaryLayerGroup) return;
    try {
      const resp = await fetch('/data/somerset_boundaries.json');
      if (!resp.ok) return;
      const data = await resp.json();
      this._somersetBoundaries = data;
      this.somersetBoundaryLayerGroup.clearLayers();

      const countyRings = (data.somerset_county && data.somerset_county.rings) || [];
      const franklinRings = (data.somerset_franklin && data.somerset_franklin.rings) || [];

      // Sombreado sutil exterior fuera de Somerset / Franklin Twp (08873) para saber al instante si cruzaste el límite
      if (franklinRings.length > 0 && franklinRings[0].length >= 3) {
        const worldOuter = [[39.0, -76.5], [39.0, -72.5], [42.0, -72.5], [42.0, -76.5]];
        L.polygon([worldOuter, ...franklinRings], {
          renderer: this.canvasRenderer,
          stroke: false,
          fillColor: '#020617',
          fillOpacity: 0.16,
          interactive: false
        }).addTo(this.somersetBoundaryLayerGroup);
      }

      // Límite exterior Condado de Somerset, NJ (Ámbar discontinuo)
      countyRings.forEach(ring => {
        if (!ring || ring.length < 3) return;
        L.polygon(ring, {
          renderer: this.canvasRenderer,
          color: '#f59e0b',
          weight: 2.5,
          opacity: 0.8,
          dashArray: '8, 7',
          fill: false,
          interactive: false
        }).addTo(this.somersetBoundaryLayerGroup);
      });

      // Límite principal Somerset / Franklin Twp 08873 (Cian brillante)
      franklinRings.forEach(ring => {
        if (!ring || ring.length < 3) return;
        const p = L.polygon(ring, {
          renderer: this.canvasRenderer,
          color: '#06b6d4',
          weight: 3.5,
          opacity: 0.95,
          dashArray: '12, 6',
          fill: false,
          interactive: false
        }).addTo(this.somersetBoundaryLayerGroup);
        this._somersetFranklinBounds = p.getBounds();
      });

      this._updateSomersetZoneBadge();
    } catch (e) {
      console.warn('No se pudieron cargar límites de Somerset NJ:', e);
    }
  },

  toggleSomersetBounds(forceState = null) {
    this.isSomersetBoundsVisible = forceState !== null ? forceState : !this.isSomersetBoundsVisible;
    const btn = document.getElementById("toolBtnSomersetBounds");
    if (this.isSomersetBoundsVisible) {
      if (this.somersetBoundaryLayerGroup && !this.map.hasLayer(this.somersetBoundaryLayerGroup)) {
        this.somersetBoundaryLayerGroup.addTo(this.map);
      }
      if (btn) btn.classList.add("active");
    } else {
      if (this.somersetBoundaryLayerGroup && this.map.hasLayer(this.somersetBoundaryLayerGroup)) {
        this.map.removeLayer(this.somersetBoundaryLayerGroup);
      }
      if (btn) btn.classList.remove("active");
    }
  },

  fitSomersetZone() {
    if (!this.map) return;
    if (!this.isSomersetBoundsVisible) this.toggleSomersetBounds(true);
    if (this._somersetFranklinBounds) {
      this.map.fitBounds(this._somersetFranklinBounds, { padding: [24, 24], maxZoom: 13, animate: true });
      this._showToast("🗺️ Mostrando perímetro completo de Somerset / Franklin Twp (08873) y Condado Somerset.");
    } else {
      this.map.setView([40.532334, -74.528674], 13, { animate: true });
    }
  },

  _pointInRingLatLon(lat, lon, rings) {
    if (!Array.isArray(rings)) return false;
    for (let r = 0; r < rings.length; r++) {
      const poly = rings[r];
      if (!poly || poly.length < 3) continue;
      let inside = false;
      for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
        const yi = poly[i][0], xi = poly[i][1];
        const yj = poly[j][0], xj = poly[j][1];
        const intersect = ((yi > lat) !== (yj > lat)) && (lon < ((xj - xi) * (lat - yi)) / ((yj - yi) || 1e-12) + xi);
        if (intersect) inside = !inside;
      }
      if (inside) return true;
    }
    return false;
  },

  _updateSomersetZoneBadge() {
    if (!this.map || !this._somersetBoundaries) return;
    const badge = document.getElementById("somersetZoneBadge");
    const txtEl = document.getElementById("somersetZoneBadgeText");
    if (!badge || !txtEl) return;
    const c = this.map.getCenter();
    const inFranklin = this._pointInRingLatLon(c.lat, c.lng, (this._somersetBoundaries.somerset_franklin || {}).rings);
    const inCounty = inFranklin || this._pointInRingLatLon(c.lat, c.lng, (this._somersetBoundaries.somerset_county || {}).rings);

    if (inFranklin) {
      badge.className = "flex absolute bottom-[52px] left-2 sm:bottom-11 sm:left-3 z-[450] cursor-pointer items-center gap-1 px-2 py-0.5 sm:px-2.5 sm:py-1 rounded-full bg-slate-950/90 border border-cyan-500/55 text-[10px] font-bold text-cyan-200 shadow-lg backdrop-blur-sm transition";
      badge.firstElementChild.textContent = "🟢";
      txtEl.textContent = "Somerset (08873)";
    } else if (inCounty) {
      badge.className = "flex absolute bottom-[52px] left-2 sm:bottom-11 sm:left-3 z-[450] cursor-pointer items-center gap-1 px-2 py-0.5 sm:px-2.5 sm:py-1 rounded-full bg-slate-950/90 border border-amber-500/65 text-[10px] font-bold text-amber-200 shadow-lg backdrop-blur-sm transition";
      badge.firstElementChild.textContent = "🟡";
      txtEl.textContent = "Condado Somerset (Fuera 08873)";
    } else {
      badge.className = "flex absolute bottom-[52px] left-2 sm:bottom-11 sm:left-3 z-[450] cursor-pointer items-center gap-1 px-2 py-0.5 sm:px-2.5 sm:py-1 rounded-full bg-rose-950/95 border border-rose-500/75 text-[10px] font-bold text-rose-200 shadow-lg backdrop-blur-sm transition";
      badge.firstElementChild.textContent = "🔴";
      txtEl.textContent = "Fuera de Somerset NJ";
    }
  },

  /**
   * Aborta cualquier escaneo de detección en curso para evitar colisiones o renders obsoletos.
   */
  abortActiveScan() {
    this._scanSeq += 1;
    if (this._scanAbortController) {
      try { this._scanAbortController.abort(); } catch (e) {}
      this._scanAbortController = null;
    }
    this.isScanning = false;
    const radar = document.getElementById("scanningRadar");
    if (radar) radar.classList.remove("active");
  },

  _drawActiveRoofHighlight(building) {
    if (!this.activeLayerGroup || !building) return;
    this.activeLayerGroup.clearLayers();
    if (Array.isArray(building.parcelPolygon) && building.parcelPolygon.length >= 3) {
      L.polygon(building.parcelPolygon, {
        renderer: this.canvasRenderer,
        color: '#f59e0b',
        weight: 1.8,
        fillColor: '#f59e0b',
        fillOpacity: 0.03,
        dashArray: '5, 7',
        interactive: false
      }).addTo(this.activeLayerGroup);
    }
    const parts = building.roofPartsPolygons || [];
    const inners = building.innerPolygons || [];
    if (parts.length > 1) {
      parts.forEach((partPoly, pIdx) => {
        const partRing = (pIdx === 0 && inners.length > 0) ? [partPoly, ...inners] : partPoly;
        L.polygon(partRing, {
          renderer: this.canvasRenderer,
          color: pIdx === 0 ? '#10b981' : '#34d399',
          weight: 2.5,
          fillColor: '#10b981',
          fillOpacity: 0.08,
          dashArray: '6, 5',
          interactive: false
        }).addTo(this.activeLayerGroup);
      });
    } else if (building.roofPolygon && building.roofPolygon.length >= 3) {
      const multiRing = inners.length > 0 ? [building.roofPolygon, ...inners] : building.roofPolygon;
      L.polygon(multiRing, {
        renderer: this.canvasRenderer,
        color: '#10b981',
        weight: 2.5,
        fillColor: '#10b981',
        fillOpacity: 0.08,
        dashArray: '6, 5',
        interactive: false
      }).addTo(this.activeLayerGroup);
    }
  },

  focusBuilding(building, triggerScan = true, options = {}) {
    if (!building || !building.coordinates) return;
    this.abortActiveScan();
    this.activeBuilding = building;

    const targetLat = building.coordinates.lat;
    const targetLon = building.coordinates.lon;

    // Use roofPolygon bounds if available for better framing, otherwise use a moderate zoom
    if (building.roofPolygon && building.roofPolygon.length >= 3) {
      const bounds = L.latLngBounds(building.roofPolygon);
      if (!this._hasFocusedOnce || options.immediate) {
        this._hasFocusedOnce = true;
        this.map.fitBounds(bounds, { padding: [40, 40], maxZoom: 19, animate: false });
      } else {
        this.map.stop();
        this.map.fitBounds(bounds, { padding: [40, 40], maxZoom: 19, duration: 0.85, easeLinearity: 0.25 });
      }
    } else {
      if (!this._hasFocusedOnce || options.immediate) {
        this._hasFocusedOnce = true;
        this.map.setView([targetLat, targetLon], 18, { animate: false });
      } else {
        const currentCenter = this.map.getCenter();
        const distMeters = currentCenter.distanceTo(L.latLng(targetLat, targetLon));
        const curZoom = this.map.getZoom();
        this.map.stop();
        if (curZoom >= 18 && distMeters <= 300) {
          this.map.panTo([targetLat, targetLon], { animate: true, duration: 0.4 });
        } else {
          this.map.flyTo([targetLat, targetLon], 18, {
            duration: 0.85,
            easeLinearity: 0.25
          });
        }
      }
    }

    this.activeLayerGroup.clearLayers();
    this.boundingBoxLayerGroup.clearLayers();
    this._unitLayers.clear();
    this._auxLayers.clear();
    this.caliperPoints = [];
    this.caliperLayerGroup.clearLayers();

    if (triggerScan) {
      this._drawActiveRoofHighlight(building);
      this.runDetectionScan(building);
    } else {
      this._drawActiveRoofHighlight(building);
      this.renderRTUMarkers();
      this._resolvePropertyComplexBoundary(building);
    }
    this._scrollToMapIfMobile();
  },

  async _resolvePropertyComplexBoundary(building) {
    if (!building || !building.coordinates || building._parcelResolved) return;
    building._parcelResolved = true;
    try {
      const { lat, lon } = building.coordinates;
      const osmParam = building.osm_id ? `&osm_id=${encodeURIComponent(building.osm_id)}` : '';
      const resp = await fetch(`/api/resolve-roof?lat=${lat}&lon=${lon}${osmParam}`);
      if (!resp.ok) return;
      const data = await resp.json();
      if (data.status !== 'success') return;
      let changed = false;
      if (Array.isArray(data.roofPartsPolygons) && data.roofPartsPolygons.length > 0) {
        building.roofPartsPolygons = data.roofPartsPolygons;
        building.roofPolygon = data.roofPartsPolygons[0];
        changed = true;
      }
      if (Array.isArray(data.innerPolygons)) {
        building.innerPolygons = data.innerPolygons;
      }
      if (Array.isArray(data.parcelPolygon) && data.parcelPolygon.length >= 3) {
        building.parcelPolygon = data.parcelPolygon;
        changed = true;
      }
      if (data.parcelInfo) {
        building.parcelInfo = data.parcelInfo;
        building.contact = building.contact || {};
        if (!building.contact.parcel) building.contact.parcel = data.parcelInfo;
        if (data.parcelInfo.ownerName && (!building.contact.propertyManager || building.contact.propertyManager.includes('Por consultar'))) {
          building.contact.propertyManager = data.parcelInfo.ownerName;
        }
        if (data.parcelInfo.propLoc && (!building.address || building.address.startsWith('Somerset Corridor') || building.address.startsWith('Coordenadas'))) {
          building.address = data.parcelInfo.propLoc;
        }
        changed = true;
      }
      if (data.roofAreaSqFt && (!building.buildingMetrics || !building.buildingMetrics.roofAreaSqFt)) {
        building.buildingMetrics = building.buildingMetrics || {};
        building.buildingMetrics.roofAreaSqFt = data.roofAreaSqFt;
      }
      if (changed && this.activeBuilding === building) {
        this._drawActiveRoofHighlight(building);
        if (window.HVACApp && window.HVACApp.currentBuilding === building) {
          window.HVACApp.renderProspectDrawer(building);
        }
      }
    } catch (e) {}
  },

  /**
   * Ejecuta el escaneo real llamando a la API de Visión por Computadora (/api/detect-rtus)
   * Etapa 1: Delimita exactamente la azotea; Etapa 2: Reconoce gabinetes y círculos de ventiladores.
    */
  async runDetectionScan(targetBuilding = null, options = {}) {
    // If caller provides a signal (e.g., app.js runFullBuildingScan), they manage abort.
    // Otherwise, we manage our own abort to avoid concurrent scans.
    const callerManagesAbort = !!options.signal;
    if (!callerManagesAbort) {
      this.abortActiveScan();
    }
    const seq = ++this._scanSeq;
    const controller = new AbortController();
    this._scanAbortController = controller;

    if (options.signal) {
      if (options.signal.aborted) {
        controller.abort();
        return null;
      }
      options.signal.addEventListener('abort', () => controller.abort(), { once: true });
    }

    const scanBuilding = targetBuilding || this.activeBuilding;
    this.isScanning = true;
    const radar = document.getElementById("scanningRadar");
    if (radar) radar.classList.add("active");

    const lat = scanBuilding ? scanBuilding.coordinates.lat : this.map.getCenter().lat;
    const lon = scanBuilding ? scanBuilding.coordinates.lon : this.map.getCenter().lng;
    const zoom = Math.round(Math.max(20, this.map.getZoom()));
    const osmParam = (scanBuilding && scanBuilding.osm_id) ? `&osm_id=${encodeURIComponent(scanBuilding.osm_id)}` : '';

    try {
      let keys = {};
      try { keys = JSON.parse(localStorage.getItem('hvac_ai_keys') || '{}'); } catch (e) { }
      const gKey = keys.gemini || localStorage.getItem('hvac_gemini_api_key') || '';
      const headers = {};
      if (gKey) headers['X-Gemini-Key'] = gKey;
      if (keys.groq) headers['X-Groq-Key'] = keys.groq;
      if (keys.openrouter) headers['X-OpenRouter-Key'] = keys.openrouter;
      if (keys.mistral) headers['X-Mistral-Key'] = keys.mistral;
      if (keys.moondream) headers['X-Moondream-Key'] = keys.moondream;
      if (keys.roboflow) headers['X-Roboflow-Key'] = keys.roboflow;
      if (keys.roboflowModel || keys.roboflow_model) {
        headers['X-Roboflow-Model'] = keys.roboflowModel || keys.roboflow_model;
      }
      const mKey = (localStorage.getItem('hvac_maps_api_key') || '').trim();
      const mplKey = (localStorage.getItem('hvac_mapillary_api_key') || '').trim();
      if (mKey) headers['X-Maps-Key'] = mKey;
      if (mplKey) headers['X-Mapillary-Key'] = mplKey;
      const activeCount = [gKey, keys.groq, keys.openrouter, keys.mistral].filter(Boolean).length;

      this._showToast(
        activeCount >= 2
          ? `✨ Consenso Multi-IA rápido (${activeCount} motores) + Z21 analizando azotea...`
          : (activeCount === 1 ? "✨ Analizando azotea con Visión IA + Barrido Z21..." : "🤖 Delimitando azotea y filtrando RTUs con memoria aprendida...")
      );
      const reqUrl = `/api/detect-rtus?lat=${lat}&lon=${lon}&zoom=${zoom}${osmParam}`;
      let response = await fetch(reqUrl, {
        headers,
        signal: controller.signal
      });
      if (response.status >= 500 && response.status <= 504 && !controller.signal.aborted) {
        await new Promise(r => setTimeout(r, 650));
        if (!controller.signal.aborted) {
          response = await fetch(reqUrl, {
            headers,
            signal: controller.signal
          });
        }
      }
      if (!response.ok) {
        let errDetail = '';
        try {
          const errJson = await response.json();
          if (errJson && errJson.message) errDetail = `: ${errJson.message}`;
        } catch (_) { }
        throw new Error(`HTTP ${response.status}${errDetail}`);
      }
      const data = await response.json();

      if (seq !== this._scanSeq || controller.signal.aborted) return null;
      if (scanBuilding && this.activeBuilding !== scanBuilding) return null;

      if (radar) radar.classList.remove("active");

      if (data.status === 'success') {
        const units = data.units || [];
        const doubtful = data.doubtfulUnits || [];
        const imgCond = (data.imageTelemetry && data.imageTelemetry.condition) ? data.imageTelemetry.condition : 'Nítida HD';
        console.log(`Motor [${data.engineUsed} | ${imgCond} | ${data.roofSource}]: ${units.length} RTUs, ${doubtful.length} dudas.`);
        if (this.activeBuilding) {
          this.activeBuilding.doubtfulUnits = doubtful;
          if (Array.isArray(data.parcelPolygon) && data.parcelPolygon.length >= 3) {
            this.activeBuilding.parcelPolygon = data.parcelPolygon;
          }
          if (data.parcelInfo) {
            this.activeBuilding.parcelInfo = data.parcelInfo;
          }
          if (data.evidenceSnapshot) {
            this.activeBuilding.evidenceSnapshot = data.evidenceSnapshot;
          }
          this.activeBuilding._parcelResolved = true;
        }
        this._renderCVDetections(
          units,
          data.roofPolygon,
          data.roofAreaSqFt,
          data.buildingInfo,
          data.innerPolygons,
          data.engineUsed,
          data.imageTelemetry,
          data.consensusPhases,
          data.roofPartsPolygons,
          { skipInternalLookup: !!options.skipInternalLookup, evidenceSnapshot: data.evidenceSnapshot || null }
        );
        const condTag = (data.imageTelemetry && data.imageTelemetry.correctionApplied) ? ` • ${imgCond}` : '';
        if (units.length > 0) {
          this._showToast(`✅ ${data.totalUnitsDetected} RTUs detectadas${doubtful.length ? ` (${doubtful.length} dudas Captcha)` : ''}${condTag}`);
        } else if (doubtful.length > 0) {
          this._showToast(`🧩 ${doubtful.length} casos dudosos en azotea — abriendo Captcha para confirmación exacta.`);
        } else {
          this._showToast(`ℹ️ Azotea delimitada (${imgCond}). Sin RTUs en cubierta.`);
        }
        return data;
      } else {
        this._showToast(`⚠️ Error analizando el sector de azotea${data.message ? `: ${data.message}` : '.'}`);
        this.renderRTUMarkers();
        return null;
      }
    } catch (e) {
      if (e && e.name === 'AbortError') return null;
      if (seq !== this._scanSeq) return null;
      console.warn("API de detección no disponible:", e);
      this._showToast(`⚠️ Error conectando con detector de azotea (${e.message || 'red'}).`);
      if (!scanBuilding || this.activeBuilding === scanBuilding) {
        this.renderRTUMarkers();
      }
      return null;
    } finally {
      if (seq === this._scanSeq) {
        this.isScanning = false;
        this._scanAbortController = null;
        if (radar) radar.classList.remove("active");
      }
    }
  },

  /**
   * Renderiza la Capa de Reconocimiento de Azotea (con huecos de patios interiores) y RTUs
   */
  _renderCVDetections(cvUnits, roofPolygon, roofAreaSqFt, buildingInfo = null, innerPolygons = null, engineUsed = 'cv-v6', imageTelemetry = null, consensusPhases = null, roofPartsPolygons = null, renderOpts = {}) {
    this.boundingBoxLayerGroup.clearLayers();
    this._unitLayers.clear();
    this._auxLayers.clear();
    this.activeLayerGroup.clearLayers();

    // 1. CAPA DECORATIVA DE DELIMITACIÓN DE AZOTEA (no intercepta clics ni duplica tooltips)
    const polyToDraw = (roofPolygon && roofPolygon.length >= 3) ? roofPolygon : (this.activeBuilding ? this.activeBuilding.roofPolygon : null);
    const innersToDraw = (innerPolygons && innerPolygons.length > 0) ? innerPolygons : (this.activeBuilding ? (this.activeBuilding.innerPolygons || []) : []);
    const partsToDraw = (roofPartsPolygons && roofPartsPolygons.length > 0) ? roofPartsPolygons : (this.activeBuilding ? (this.activeBuilding.roofPartsPolygons || []) : []);
    if (polyToDraw) {
      if (this.activeBuilding) {
        this.activeBuilding.roofPolygon = polyToDraw;
        if (innersToDraw.length > 0) this.activeBuilding.innerPolygons = innersToDraw;
        if (partsToDraw.length > 0) this.activeBuilding.roofPartsPolygons = partsToDraw;
      }
      if (partsToDraw.length > 1) {
        partsToDraw.forEach((partPoly, pIdx) => {
          const partRing = (pIdx === 0 && innersToDraw.length > 0) ? [partPoly, ...innersToDraw] : partPoly;
          L.polygon(partRing, {
            renderer: this.canvasRenderer,
            color: pIdx === 0 ? '#10b981' : '#34d399',
            weight: 2.5,
            fillColor: '#10b981',
            fillOpacity: 0.08,
            dashArray: '6, 5',
            interactive: false
          }).addTo(this.activeLayerGroup);
        });
      } else {
        const multiRing = innersToDraw.length > 0 ? [polyToDraw, ...innersToDraw] : polyToDraw;
        L.polygon(multiRing, {
          renderer: this.canvasRenderer,
          color: '#10b981',
          weight: 2.5,
          fillColor: '#10b981',
          fillOpacity: 0.08,
          dashArray: '6, 5',
          interactive: false
        }).addTo(this.activeLayerGroup);
      }
    }

    // 2. CAPA DE UNIDADES TIPO PAQUETE (Únicamente Círculo Verde + ✓ / ✕)
    const mappedUnits = cvUnits.map((u) => {
      const fanCount = u.fanCount || 1;
      const radiusFt = u.circleRadiusFt || Math.max(u.lengthFt, u.widthFt) * 0.62;
      const realHeightFt = u.heightFt ?? u.solarDsmHeightFt ?? null;
      return {
        id: u.id,
        equipmentClass: u.equipmentClass || 'rtu_package',
        confirmed: !!u.confirmed,
        label: `${u.id} (${u.lengthFt}' × ${u.widthFt}', ${fanCount}F)`,
        brand: 'No requerido (solo rango)',
        modelSeries: 'Sin marca inferida',
        brandConfidenceStatus: 'not_used',
        topBrandMatches: [],
        capacityMethod: u.capacityMethod || (u.lengthFt > 0 && u.widthFt > 0 ? 'N2' : 'N4'),
        capacityStatus: u.capacityStatus || (u.lengthFt > 0 && u.widthFt > 0 ? 'estimated' : 'unknown'),
        capacityConfidence: Number.isFinite(Number(u.capacityConfidence)) ? Number(u.capacityConfidence) : (Number.isFinite(Number(u.confidence)) ? Number(u.confidence) : 0),
        capacityRangeObj: u.capacityRangeObj || null,
        estimatedTonnage: (u.capacityMethod === 'N0' || u.capacityMethod === 'N1') ? u.estimatedTonnage : null,
        capacityRange: (u.capacityRangeObj && u.capacityRangeObj.minTons != null)
          ? `${u.capacityRangeObj.minTons === u.capacityRangeObj.maxTons ? u.capacityRangeObj.minTons : `${u.capacityRangeObj.minTons}–${u.capacityRangeObj.maxTons}`} TR · por huella · pendiente de placa`
          : (u.capacityRange ? `${u.capacityRange} · pendiente de placa` : 'Sin medir'),
        dimensions: { lengthFt: u.lengthFt || null, widthFt: u.widthFt || null, heightFt: realHeightFt, areaSqFt: u.areaSqFt || null },
        heightSource: u.heightSource || (u.solarDsmHeightFt != null ? 'LiDAR 3D' : 'Catálogo OEM est.'),
        circleRadiusFt: radiusFt,
        fanCount: fanCount,
        fansDetectedVisually: (u.fansDetectedVisually !== undefined ? u.fansDetectedVisually : fanCount),
        fanCountSource: u.fanCountSource || (u.fansDetectedVisually > 0 ? 'Detectados en Z21' : 'Estimado por huella'),
        fanGridObserved: u.fanGridObserved || null,
        fanLayout: u.fanLayout || `${fanCount} Ventilador(es) cenital(es)`,
        surfaceFinish: u.surfaceFinish || null,
        visualFeatures: u.visualFeatures || null,
        refrigerant: u.refrigerantLikely || "Por confirmar en placa",
        ageRangeEst: u.ageRangeEst || "Por confirmar en placa",
        ageYears: (u.ageYears !== undefined ? u.ageYears : null),
        conditionTier: u.conditionTier || (u.confirmed
          ? "Tier 2: Confirmada Visualmente (IA Activa)"
          : "Pendiente verificación visual / placa"),
        replacementUrgency: (u.conditionTier && u.conditionTier.includes("Tier 4")) ? "Inmediata" : ((u.conditionTier && u.conditionTier.includes("Tier 3")) ? "Alta" : "Media"),
        visualDefects: Array.isArray(u.visualDefects) && u.visualDefects.length ? u.visualDefects : ["Verificada por similitud cenital + catálogo OEM"],
        coordinates: { lat: u.lat, lon: u.lon },
        estReplacementCost: (u.capacityMethod === 'N0' || u.capacityMethod === 'N1') ? u.replacementCost : null,
        replacementCostRange: (u.capacityMethod === 'N0' || u.capacityMethod === 'N1') ? (u.replacementCostRange || null) : null,
        annualPmValue: (u.capacityMethod === 'N0' || u.capacityMethod === 'N1') ? u.annualPmEst : null,
        externalRefScore: u.externalRefScore || null,
        esriPersistence: u.esriPersistence || null,
        solarDsmHeightFt: (u.solarDsmHeightFt !== undefined ? u.solarDsmHeightFt : null),
        dsmSource: u.dsmSource || null,
        lidarVerified: u.lidarVerified || false,
        lidarHeightFt: u.lidarHeightFt || null,
        multiDateScore: (u.multiDateScore !== undefined ? u.multiDateScore : null),
        rowCollinear: !!u.rowCollinear,
        axisAlignErr: (u.axisAlignErr !== undefined ? u.axisAlignErr : null),
        shadowVecMatch: u.shadowVecMatch,
        mlProbPct: (u.mlProbPct !== undefined ? u.mlProbPct : null),
        aiConsensus: u.aiConsensus || null,
        aiProviders: u.aiProviders || [],
        accessoryVariant: u.accessoryVariant || null,
        shadowFiltered: !!u.shadowFiltered,
        confidence: Number.isFinite(Number(u.confidence)) ? Number(u.confidence) : null
      };
    });

    const safeRoofSqFt = roofAreaSqFt || (this.activeBuilding && this.activeBuilding.buildingMetrics && this.activeBuilding.buildingMetrics.roofSqFt) || null;
    const capSum = (window.HVACApp && typeof window.HVACApp.summarizeBuildingCapacity === 'function')
      ? window.HVACApp.summarizeBuildingCapacity({ preAuditRTUs: mappedUnits, buildingMetrics: { roofSqFt: safeRoofSqFt } })
      : null;
    const totalTonnage = (capSum && capSum.allN0N1 && capSum.tonnageRange) ? capSum.tonnageRange.min : null;
    const totalPipeline = capSum ? capSum.pipelineVal : null;
    const totalPm = capSum ? capSum.pmVal : null;

    // 3. ACTUALIZAR PROSPECTOR COMERCIAL Y MÉTRICAS SINCRONIZADAS
    if (this.activeBuilding) {
      this.activeBuilding.imageTelemetry = imageTelemetry || this.activeBuilding.imageTelemetry || null;
      this.activeBuilding.consensusPhases = consensusPhases || null;
      this.activeBuilding.rejectedSpots = this.activeBuilding.rejectedSpots || [];
      if (this.activeBuilding.auditStatus !== 'saved') {
        this.activeBuilding.auditStatus = 'scanned';
      }
      this.activeBuilding.preAuditRTUs = mappedUnits;
      this.activeBuilding.hvacSummary = {
        ...this.activeBuilding.hvacSummary,
        pendingCVScan: false,
        totalUnits: mappedUnits.length,
        totalTonnage: totalTonnage,
        tonnageRange: capSum ? capSum.tonnageRange : null,
        capacityText: capSum ? capSum.headlineText : 'Pendiente de placa',
        estimatedPipelineValue: totalPipeline,
        annualMaintenanceContractEst: totalPm
      };
      if (roofAreaSqFt) {
        this.activeBuilding.buildingMetrics = this.activeBuilding.buildingMetrics || {};
        this.activeBuilding.buildingMetrics.roofSqFt = Math.round(roofAreaSqFt);
        if (!this.activeBuilding.buildingMetrics.totalSqFt) {
          this.activeBuilding.buildingMetrics.totalSqFt = Math.round(roofAreaSqFt * 1.2);
        }
      }
      this._drawUnitCirclesOnMap();
      if (window.HVACApp) {
        window.HVACApp.renderProspectDrawer(this.activeBuilding);
        window.HVACApp.renderBuildingsList();
        window.HVACApp.renderGlobalStats();
      }
    } else {
      const centerLat = this.map.getCenter().lat;
      const centerLon = this.map.getCenter().lng;
      const bName = (buildingInfo && buildingInfo.name) ? buildingInfo.name : `Inmueble Auditado (${mappedUnits.length} RTUs en Techo)`;
      const bAddr = (buildingInfo && buildingInfo.address) ? buildingInfo.address : `Coordenadas: ${centerLat.toFixed(5)}, ${centerLon.toFixed(5)}`;
      const dynamicBuilding = {
        id: `audited-${Date.now()}`,
        osm_id: buildingInfo ? buildingInfo.osm_id : null,
        name: bName,
        badge: (buildingInfo && buildingInfo.category) ? buildingInfo.category.toUpperCase() : "AZOTEA DETECTADA",
        category: (buildingInfo && buildingInfo.category) ? buildingInfo.category : "commercial",
        industry: (buildingInfo && buildingInfo.category) ? buildingInfo.category : "Comercial / Industrial",
        address: bAddr,
        city: "Somerset",
        state: "NJ",
        zip: "08873",
        coordinates: { lat: centerLat, lon: centerLon },
        roofPolygon: polyToDraw,
        roofPartsPolygons: partsToDraw,
        innerPolygons: innersToDraw,
        imageTelemetry: imageTelemetry,
        evidenceSnapshot: (renderOpts && renderOpts.evidenceSnapshot) || null,
        consensusPhases: consensusPhases || null,
        auditStatus: 'scanned',
        rejectedSpots: [],
        contact: {
          phone: (buildingInfo && buildingInfo.phone) ? buildingInfo.phone : "",
          altPhone: "",
          email: (buildingInfo && buildingInfo.email) ? buildingInfo.email : "",
          website: (buildingInfo && buildingInfo.website) ? buildingInfo.website : "",
          propertyManager: "",
          decisionMakerTitle: "",
          leasingCompany: ""
        },
        buildingMetrics: {
          totalSqFt: Math.round((roofAreaSqFt || 40000) * 1.3),
          roofSqFt: Math.round(roofAreaSqFt || 40000),
          roofMembrane: "Membrana Delimitada por Visión Computacional"
        },
        hvacSummary: {
          pendingCVScan: false,
          totalUnits: mappedUnits.length,
          totalTonnage: totalTonnage,
          tonnageRange: capSum ? capSum.tonnageRange : null,
          capacityText: capSum ? capSum.headlineText : 'Pendiente de placa',
          estimatedPipelineValue: totalPipeline,
          annualMaintenanceContractEst: totalPm
        },
        preAuditRTUs: mappedUnits,
        trainingMarkers: this.trainingMarkers || []
      };
      this.activeBuilding = dynamicBuilding;
      this._drawUnitCirclesOnMap();

      if (window.HVACApp && typeof window.HVACApp.syncDynamicBuilding === 'function') {
        window.HVACApp.syncDynamicBuilding(dynamicBuilding);
      } else if (window.HVACApp) {
        window.HVACApp.currentBuilding = dynamicBuilding;
        window.HVACApp.renderProspectDrawer(dynamicBuilding);
        window.HVACApp.renderGlobalStats();
      }

      // Enriquecer dirección vía Nominatim si vino vacía (solo si no lo hace runFullBuildingScan)
      if (!renderOpts.skipInternalLookup && (!buildingInfo || !buildingInfo.address)) {
        fetch(`/api/lookup-business?lat=${centerLat}&lon=${centerLon}`)
          .then(r => (r.ok ? r.json() : null))
          .then(res => {
            if (res && res.status === 'success' && res.info) {
              if (res.info.name && dynamicBuilding.name.startsWith('Inmueble Auditado')) {
                dynamicBuilding.name = res.info.name;
              }
              if (res.info.address) {
                dynamicBuilding.address = res.info.address;
                dynamicBuilding.zip = res.info.zip || "08873";
              }
              if (window.HVACApp && this.activeBuilding === dynamicBuilding) {
                window.HVACApp.renderProspectDrawer(dynamicBuilding);
              }
            }
          }).catch(() => { });
      }
    }
  },

  _buildUnitPopupHtml(u) {
    const isConfirmed = !!u.confirmed;
    const loc = this.unitLocator(u);
    const dims = u.dimensions || {};
    const finishLine = u.surfaceFinish
      ? `<strong>Acabado Cenital:</strong> ${u.surfaceFinish}<br>`
      : '';
    const heightStr = dims.heightFt != null ? ` × ${dims.heightFt}' H (${u.heightSource || 'Est.'})` : '';
    const aiLine = u.aiConsensus
      ? `<strong>Consenso IA:</strong> <span style="color:#059669; font-weight:bold;">${u.aiConsensus}</span><br>`
      : '';
    const sotaParts = [];
    if (u.solarDsmHeightFt != null) sotaParts.push(`3D ${u.solarDsmHeightFt}ft`);
    if (u.multiDateScore != null) sotaParts.push(`Multi-Fecha ${Math.round(u.multiDateScore * 100)}%`);
    if (u.mlProbPct != null) sotaParts.push(`ML ${Math.round(u.mlProbPct)}%`);
    if (u.rowCollinear) sotaParts.push('En Fila');
    const sotaLine = sotaParts.length ? `<strong>Telemetría SOTA:</strong> ${sotaParts.join(' • ')}<br>` : '';
    const latStr = (u.coordinates && Number.isFinite(u.coordinates.lat)) ? u.coordinates.lat.toFixed(5) : '0.00000';
    const lonStr = (u.coordinates && Number.isFinite(u.coordinates.lon)) ? u.coordinates.lon.toFixed(5) : '0.00000';

    const uCapLabel = (typeof u.capacityRange === 'object' && u.capacityRange)
      ? (u.capacityRange.minTons != null ? `${u.capacityRange.minTons === u.capacityRange.maxTons ? u.capacityRange.minTons : `${u.capacityRange.minTons}–${u.capacityRange.maxTons}`} TR · ${u.capacityRange.method}` : 'Sin medir')
      : (u.capacityRange || 'Sin medir · pendiente de placa');
    const uMethod = u.capacityMethod || (u.capacityRange && u.capacityRange.method) || (dims.lengthFt > 0 ? 'N2' : 'N4');
    const uMoneyStr = (u.estReplacementCost != null && (uMethod === 'N0' || uMethod === 'N1'))
      ? `$${Number(u.estReplacementCost).toLocaleString()}`
      : 'Pendiente de placa';

    // N0 LiDAR badge
    const lidarBadge = u.lidarVerified
      ? `<span style="font-size: 10px; font-weight: bold; padding: 2px 6px; border-radius: 4px; white-space: nowrap; background: #dcfce7; color: #166534; margin-right: 6px;">N0 LiDAR ✅</span>`
      : '';

    return `
      <div style="font-family: sans-serif; min-width: 245px;">
        <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 6px; gap: 6px;">
          <strong style="color: #0f172a; font-size: 13px;">${u.id}: RTU · solo rango</strong>
          <span style="font-size: 10px; font-weight: bold; padding: 2px 6px; border-radius: 4px; white-space: nowrap; background: ${isConfirmed ? '#dcfce7' : '#e0f2fe'}; color: ${isConfirmed ? '#166534' : '#0369a1'};">
            ${lidarBadge}${isConfirmed ? '✓ Confirmada • ' : ''}${uCapLabel}
          </span>
        </div>
        <div style="font-size: 11px; color: #475569; margin-bottom: 6px; line-height: 1.4;">
          <strong>Método:</strong> ${uMethod} · rango aproximado, sin marca inferida<br>
          ${finishLine}
          <strong>Dimensiones:</strong> ${dims.lengthFt != null ? `${dims.lengthFt}' L × ${dims.widthFt}' W${heightStr} (${dims.areaSqFt || 0} sq ft)` : 'Sin medir'}<br>
          ${u.lidarVerified ? `<strong>Altura LiDAR 3DEP:</strong> ${u.lidarHeightFt} ft (${u.dsmSource || 'USGS 3DEP'}) — <span style="color:#059669;font-weight:bold;">N0 VERIFICADO</span><br>` : ''}
          <strong>Edad / Refrigerante:</strong> ${u.ageRangeEst || 'Confirmar placa'} • ${u.refrigerant || 'Confirmar placa'}<br>
          <strong>Coord:</strong> ${latStr}, ${lonStr}<br>
          ${aiLine}${sotaLine}
          <strong>Confianza Capacidad:</strong> ${Number.isFinite(Number(u.capacityConfidence ?? u.confidence)) ? `${u.capacityConfidence ?? u.confidence}%` : 'Pendiente'}
        </div>
        <div style="border-top: 1px solid #e2e8f0; padding-top: 6px; display: flex; justify-content: space-between; font-size: 11px;">
          <span>Reemplazo Llave en Mano:</span>
          <strong style="color: #059669;">${uMoneyStr}</strong>
        </div>
        <div style="display: flex; gap: 5px; margin-top: 8px;">
          ${!isConfirmed ? `<button onclick="HVACApp.confirmRTUUnit('${u.id}', null, '${loc}')" style="flex:1; background:#dcfce7; color:#166534; border:1px solid #86efac; border-radius:4px; padding:4px 5px; font-size:10px; font-weight:bold; cursor:pointer;">✓ Confirmar</button>` : ''}
          <button onclick="HVACApp.rejectFalsePositiveRTU('${u.id}', null, '${loc}')" style="flex:1; background:#fef2f2; color:#b91c1c; border:1px solid #fca5a5; border-radius:4px; padding:4px 5px; font-size:10px; font-weight:bold; cursor:pointer;">✕ Falso Pos.</button>
          <button onclick="HVACApp.deleteMistakenRTU('${u.id}', null, '${loc}')" title="Quitar círculo puesto por error y revertir muestra si existía" style="background:#f1f5f9; color:#475569; border:1px solid #cbd5e1; border-radius:4px; padding:4px 6px; font-size:10px; font-weight:bold; cursor:pointer;">🗑️</button>
        </div>
      </div>
    `;
  },

  _createCtrlIcon(u) {
    const isConfirmed = !!u.confirmed;
    const loc = this.unitLocator(u);
    const isCoarse = (typeof window !== 'undefined') && (window.innerWidth <= 767 || (window.matchMedia && window.matchMedia('(pointer: coarse)').matches));
    const capInfo = (window.HVACApp && typeof window.HVACApp.getUnitCapacityInfo === 'function') ? window.HVACApp.getUnitCapacityInfo(u) : null;
    const badgeTxt = (capInfo && capInfo.allowMoney && capInfo.minTons != null)
      ? `${capInfo.minTons}T`
      : (capInfo && capInfo.minTons != null)
        ? (capInfo.minTons === capInfo.maxTons ? `~${capInfo.minTons}T` : `${capInfo.minTons}–${capInfo.maxTons}T`)
        : (u.estimatedTonnage ? `${u.estimatedTonnage}T` : '?T');
    // N0 LiDAR badge for circle marker
    const lidarBadge = u.lidarVerified ? `<span class="rtu-ctrl-lidar" style="font-size:9px;font-weight:bold;background:#dcfce7;color:#166534;padding:1px 4px;border-radius:3px;margin-right:3px;">N0</span>` : '';
    const ctrlHtml = isConfirmed
      ? `<div class="rtu-circle-ctrl confirmed" title="${u.id} Confirmada — Arrastra para mover">
           <span class="rtu-ctrl-ton" data-unit-key="${this.unitKey(u)}" data-unit-focus="${u.id}">${lidarBadge}✓ ${badgeTxt}</span>
           <button type="button" class="rtu-ctrl-btn reject" title="Eliminar círculo por error" onclick="event.stopPropagation(); HVACApp.deleteMistakenRTU('${u.id}', null, '${loc}');">🗑</button>
         </div>`
      : `<div class="rtu-circle-ctrl pending" title="${u.id} — Arrastra para ajustar área o pulsa ✓/✕">
           <span class="rtu-ctrl-ton" data-unit-key="${this.unitKey(u)}" data-unit-focus="${u.id}">${lidarBadge}${badgeTxt}</span>
           <button type="button" class="rtu-ctrl-btn check" title="Confirmar unidad real (pasa a Confirmados)" onclick="event.stopPropagation(); HVACApp.confirmRTUUnit('${u.id}', null, '${loc}');">✓</button>
           <button type="button" class="rtu-ctrl-btn reject" title="Falso positivo — Eliminar y entrenar IA" onclick="event.stopPropagation(); HVACApp.rejectFalsePositiveRTU('${u.id}', null, '${loc}');">✕</button>
         </div>`;

    return L.divIcon({
      className: 'rtu-circle-ctrl-wrapper',
      html: ctrlHtml,
      iconSize: isCoarse ? (isConfirmed ? [96, 40] : [126, 42]) : (isConfirmed ? [78, 28] : [98, 30]),
      iconAnchor: isCoarse ? [-14, 20] : [-14, 15]
    });
  },

  _bindCtrlMarkerEvents(marker) {
    const el = marker && typeof marker.getElement === 'function' ? marker.getElement() : null;
    if (!el || !window.L || !L.DomEvent) return;
    el.querySelectorAll('.rtu-circle-ctrl button, .rtu-ctrl-btn').forEach(btn => {
      L.DomEvent.disableClickPropagation(btn);
      ['mousedown', 'touchstart', 'pointerdown', 'dblclick'].forEach(evtName => {
        L.DomEvent.on(btn, evtName, (ev) => {
          L.DomEvent.stopPropagation(ev);
          this._suppressMapClickUntil = performance.now() + 260;
          if (marker.dragging && marker.dragging.enabled()) {
            marker.dragging.disable();
            clearTimeout(marker._reDragTimer);
            marker._reDragTimer = setTimeout(() => {
              try { if (marker.dragging && marker._map) marker.dragging.enable(); } catch (e) {}
            }, 320);
          }
        });
      });
    });
    const tonEl = el.querySelector('.rtu-ctrl-ton[data-unit-key]');
    if (tonEl) {
      L.DomEvent.disableClickPropagation(tonEl);
      L.DomEvent.on(tonEl, 'click', (ev) => {
        L.DomEvent.stopPropagation(ev);
        const key = tonEl.getAttribute('data-unit-key');
        const entry = key && this._unitLayers ? this._unitLayers.get(key) : null;
        if (entry && entry.circle && performance.now() >= (this._suppressMapClickUntil || 0)) {
          if (entry.circle.isPopupOpen()) entry.circle.closePopup();
          else entry.circle.openPopup();
        }
      });
    }
  },

  _focusUnitLatLng(lat, lon) {
    if (!this.map || !Number.isFinite(lat) || !Number.isFinite(lon)) return;
    const curZoom = this.map.getZoom();
    const pt = this.map.latLngToContainerPoint([lat, lon]);
    const size = this.map.getSize();
    const padX = Math.min(100, size.x * 0.22);
    const padTop = Math.min(140, size.y * 0.28);
    const padBottom = Math.min(90, size.y * 0.20);
    const nearEdge = pt.x < padX || pt.x > (size.x - padX) || pt.y < padTop || pt.y > (size.y - padBottom);

    if (curZoom < 21) {
      this.map.stop();
      this.map.flyTo([lat, lon], 21, { duration: 0.35, easeLinearity: 0.3 });
    } else if (nearEdge) {
      this.map.stop();
      this.map.panTo([lat, lon], { animate: true, duration: 0.35 });
    }
  },

  _scrollToMapIfMobile() {
    if (window.innerWidth > 767) return;
    window.scrollTo({ top: 0, behavior: 'smooth' });
  },

  /**
   * Identidad estable de un círculo: id + coordenadas. Los auditorios guardados
   * pueden traer ids repetidos (RTU-07 dos veces), así que el id solo no basta
   * para saber qué círculo se está borrando.
   */
  unitLocator(u) {
    const c = (u && u.coordinates) || {};
    const lat = Number.isFinite(Number(c.lat)) ? Number(c.lat).toFixed(6) : 'na';
    const lon = Number.isFinite(Number(c.lon)) ? Number(c.lon).toFixed(6) : 'na';
    return `${lat},${lon}`;
  },

  markerLocator(m) {
    const lat = Number.isFinite(Number(m && m.lat)) ? Number(m.lat).toFixed(6) : 'na';
    const lon = Number.isFinite(Number(m && m.lon)) ? Number(m.lon).toFixed(6) : 'na';
    return `${lat},${lon}`;
  },

  unitKey(u) {
    return `${String((u && u.id) || '')}@${this.unitLocator(u)}`;
  },

  focusUnitById(unitId, locator = null) {
    if (!this.activeBuilding || !Array.isArray(this.activeBuilding.preAuditRTUs)) return;
    const list = this.activeBuilding.preAuditRTUs;
    const u = (locator && list.find(item => String(item.id) === String(unitId) && this.unitLocator(item) === String(locator)))
      || list.find(item => String(item.id) === String(unitId));
    if (!u || !u.coordinates) return;
    this._scrollToMapIfMobile();
    this._focusUnitLatLng(u.coordinates.lat, u.coordinates.lon);
  },

  removeUnitLayerInPlace(unitId, locator = null) {
    if (!this._unitLayers || !this.boundingBoxLayerGroup) return false;
    const key = locator ? `${String(unitId)}@${String(locator)}` : null;
    const entry = key ? this._unitLayers.get(key) : null;
    if (entry) {
      if (entry.circle) this.boundingBoxLayerGroup.removeLayer(entry.circle);
      if (entry.marker) this.boundingBoxLayerGroup.removeLayer(entry.marker);
      this._unitLayers.delete(key);
      return true;
    }
    // Compatibilidad: si no hay localizador, limpia todas las capas con ese id
    // en vez de dejar círculos huérfanos que parecen "bloqueados".
    let removed = false;
    for (const [k, e] of Array.from(this._unitLayers.entries())) {
      if (String(k).split('@')[0] !== String(unitId)) continue;
      if (e.circle) this.boundingBoxLayerGroup.removeLayer(e.circle);
      if (e.marker) this.boundingBoxLayerGroup.removeLayer(e.marker);
      this._unitLayers.delete(k);
      removed = true;
    }
    return removed;
  },

  removeAuxMarkerInPlace(locator) {
    if (!this._auxLayers || !this.boundingBoxLayerGroup || !locator) return false;
    const entry = this._auxLayers.get(String(locator));
    if (!entry) return false;
    if (entry.circle) this.boundingBoxLayerGroup.removeLayer(entry.circle);
    if (entry.marker) this.boundingBoxLayerGroup.removeLayer(entry.marker);
    this._auxLayers.delete(String(locator));
    return true;
  },

  showGpsLocation(lat, lon, accuracyM = 18) {
    if (!this.map) return;
    if (this._gpsLayerGroup) {
      this._gpsLayerGroup.clearLayers();
    } else {
      this._gpsLayerGroup = L.layerGroup().addTo(this.map);
    }
    L.circle([lat, lon], {
      radius: Math.max(8, Math.min(80, accuracyM || 18)),
      color: '#38bdf8',
      weight: 1.5,
      fillColor: '#0284c7',
      fillOpacity: 0.16,
      interactive: false
    }).addTo(this._gpsLayerGroup);
    L.circleMarker([lat, lon], {
      radius: 7,
      color: '#ffffff',
      weight: 2.5,
      fillColor: '#0ea5e9',
      fillOpacity: 1
    }).bindPopup('<strong>📍 Tu Ubicación GPS Actual</strong>').addTo(this._gpsLayerGroup);
    this.map.setView([lat, lon], 20, { animate: true });
    this._scrollToMapIfMobile();
  },

  updateUnitInPlace(u) {
    if (!u || !this._unitLayers) return false;
    const entry = this._unitLayers.get(this.unitKey(u));
    if (!entry) return false;
    const isConfirmed = !!u.confirmed;
    if (entry.circle) {
      entry.circle.setStyle({
        weight: isConfirmed ? 3 : 2.5,
        fillOpacity: isConfirmed ? 0.08 : 0.02,
        dashArray: isConfirmed ? null : '5, 3'
      });
      entry.circle.setPopupContent(this._buildUnitPopupHtml(u));
    }
    if (entry.marker) {
      entry.marker.setIcon(this._createCtrlIcon(u));
      this._bindCtrlMarkerEvents(entry.marker);
    }
    return true;
  },

  /**
   * Dibuja ÚNICAMENTE círculos verdes alrededor de cada RTU (sin cajas opacas encima del equipo)
   * junto con los controles inline ✓ (confirmar) y ✕ (falso positivo), más círculos auxiliares de entrenamiento.
   */
  _drawUnitCirclesOnMap() {
    this.boundingBoxLayerGroup.clearLayers();
    this._unitLayers.clear();
    this._auxLayers.clear();
    if (!this.activeBuilding) return;

    const units = this.activeBuilding.preAuditRTUs || [];
    units.forEach((u) => {
      if (!u.coordinates) return;
      const lat = u.coordinates.lat;
      const lon = u.coordinates.lon;
      const dims = u.dimensions || {};
      const radiusFt = u.circleRadiusFt || Math.max(dims.lengthFt || 8, dims.widthFt || 6) * 0.62;
      const radiusM = Math.max(1.5, radiusFt * 0.3048);
      const isConfirmed = !!u.confirmed;

      const unitCircle = L.circle([lat, lon], {
        renderer: this.canvasRenderer,
        radius: radiusM,
        color: '#22c55e',
        weight: isConfirmed ? 3 : 2.5,
        fillColor: '#22c55e',
        fillOpacity: isConfirmed ? 0.08 : 0.02,
        dashArray: isConfirmed ? null : '5, 3'
      }).addTo(this.boundingBoxLayerGroup);

      unitCircle.bindPopup(this._buildUnitPopupHtml(u), { autoPan: false });

      unitCircle.on('click', (e) => {
        L.DomEvent.stopPropagation(e);
        if (performance.now() < (this._suppressMapClickUntil || 0)) {
          this.map.closePopup();
          return;
        }
        if (this.isPinningActive || this.isCaliperActive) {
          this.map.closePopup();
          this._handleMapClick(e);
          return;
        }
      });

      const ctrlMarker = L.marker([lat, lon], {
        icon: this._createCtrlIcon(u),
        draggable: true
      });
      ctrlMarker.on('drag', (e) => {
        unitCircle.setLatLng(e.target.getLatLng());
      });
      ctrlMarker.on('dragend', (e) => {
        this._suppressMapClickUntil = performance.now() + 280;
        const newPos = e.target.getLatLng();
        const oldLat = u.coordinates.lat;
        const oldLon = u.coordinates.lon;
        const newLat = parseFloat(newPos.lat.toFixed(6));
        const newLon = parseFloat(newPos.lng.toFixed(6));
        u.coordinates.lat = newLat;
        u.coordinates.lon = newLon;

        const snappedPos = L.latLng(newLat, newLon);
        unitCircle.setLatLng(snappedPos);
        ctrlMarker.setLatLng(snappedPos);
        unitCircle.setPopupContent(this._buildUnitPopupHtml(u));
        if (unitCircle.isPopupOpen() && unitCircle.getPopup()) {
          unitCircle.getPopup().setLatLng(snappedPos);
        }

        if (window.HVACApp && typeof window.HVACApp.onRTUCircleMoved === 'function') {
          window.HVACApp.onRTUCircleMoved(u, oldLat, oldLon);
        } else {
          this._showToast(`📍 ${u.id} reposicionada en azotea.`);
        }
      });
      ctrlMarker.addTo(this.boundingBoxLayerGroup);
      this._bindCtrlMarkerEvents(ctrlMarker);

      this._unitLayers.set(this.unitKey(u), { unit: u, circle: unitCircle, marker: ctrlMarker });
    });

    // Círculos auxiliares para entrenar IA (Ventiladores, Condensadores, Tragaluces) — eliminables si se ponen por error
    const auxMarkers = this.activeBuilding.trainingMarkers || this.trainingMarkers || [];
    const auxColors = {
      exhaust_fan: { color: '#f59e0b', tag: '🌀 Fan' },
      condenser: { color: '#06b6d4', tag: '⚙️ Cond' },
      skylight: { color: '#ef4444', tag: '🪟 FP' }
    };
    auxMarkers.forEach((m, auxIdx) => {
      const cfg = auxColors[m.equipmentClass] || auxColors.exhaust_fan;
      const auxLoc = this.markerLocator(m);
      const auxCircle = L.circle([m.lat, m.lon], {
        renderer: this.canvasRenderer,
        radius: 1.45,
        color: cfg.color,
        weight: 2,
        fillOpacity: 0.06,
        dashArray: '3, 3'
      }).addTo(this.boundingBoxLayerGroup);
      auxCircle.bindPopup(
        `<div style="font-family:sans-serif;font-size:11px;min-width:170px;">
          <strong>${cfg.tag} (Aprendizaje IA)</strong><br>
          <span style="color:#64748b;">Coord: ${m.lat.toFixed(5)}, ${m.lon.toFixed(5)}</span><br>
          <button onclick="HVACApp.deleteLearningMarker(${auxIdx}, null, '${auxLoc}')" style="margin-top:6px;width:100%;background:#fee2e2;color:#b91c1c;border:1px solid #fca5a5;border-radius:4px;padding:4px 6px;font-weight:bold;cursor:pointer;">🗑️ Eliminar círculo de aprendizaje</button>
        </div>`,
        { autoPan: false }
      );
      auxCircle.on('click', (e) => {
        L.DomEvent.stopPropagation(e);
        if (this.isPinningActive || this.isCaliperActive) {
          this.map.closePopup();
          this._handleMapClick(e);
        }
      });

      const auxMarker = L.marker([m.lat, m.lon], {
        icon: L.divIcon({
          className: 'rtu-circle-ctrl-wrapper',
          html: `<div class="rtu-circle-ctrl aux" style="border-color:${cfg.color};">
                   <span>${cfg.tag}</span>
                   <button type="button" class="rtu-ctrl-btn reject" title="Eliminar este círculo de aprendizaje" onclick="event.stopPropagation(); HVACApp.deleteLearningMarker(${auxIdx}, null, '${auxLoc}');">✕</button>
                 </div>`,
          iconSize: [100, 36],
          iconAnchor: [-12, 18]
        }),
        interactive: true
      }).addTo(this.boundingBoxLayerGroup);
      this._bindCtrlMarkerEvents(auxMarker);
      this._auxLayers.set(auxLoc, { circle: auxCircle, marker: auxMarker });
    });
  },

  renderRTUMarkers() {
    if (!this.activeBuilding || !this.activeBuilding.preAuditRTUs) return;

    this._drawActiveRoofHighlight(this.activeBuilding);
    this._drawUnitCirclesOnMap();
  },

  openGoogle3DView() {
    if (!this.activeBuilding) return;
    const lat = this.activeBuilding.coordinates.lat;
    const lon = this.activeBuilding.coordinates.lon;
    const url = `https://www.google.com/maps/@${lat},${lon},50a,35y,0h,45t/data=!3m1!1e3`;
    window.open(url, '_blank');
  },

  toggleCaliperMode(forceState = null) {
    this.isCaliperActive = forceState !== null ? forceState : !this.isCaliperActive;
    if (this.isCaliperActive) {
      this.togglePinningMode(false);
      if (this.map) this.map.closePopup();
    }
    this.caliperPoints = [];
    this.caliperLayerGroup.clearLayers();

    const banner = document.getElementById("caliperBanner");
    const caliperBtn = document.getElementById("toolBtnCaliper");
    const scanBar = document.getElementById("isolatedScanBar");

    if (this.isCaliperActive) {
      if (caliperBtn) caliperBtn.classList.add("active");
      if (banner) banner.style.display = "flex";
      if (scanBar && window.innerWidth <= 767) scanBar.style.display = "none";
      this.map.getContainer().style.cursor = "crosshair";
    } else {
      if (caliperBtn) caliperBtn.classList.remove("active");
      if (banner) banner.style.display = "none";
      if (scanBar && !this.isPinningActive) scanBar.style.display = "";
      this.map.getContainer().style.cursor = "";
    }
  },

  setAddCircleClass(cls) {
    this.addCircleClass = cls || 'rtu_package';
    document.querySelectorAll('.cls-pill').forEach(btn => btn.classList.remove('active'));
    const activeBtn = document.getElementById(`clsBtn-${this.addCircleClass}`);
    if (activeBtn) activeBtn.classList.add('active');
    const labels = {
      rtu_package: '❄️ Unidad Rooftop (RTU) — se agregará a Equipos Confirmados',
      exhaust_fan: '🌀 Ventilador de Extracción — entrena la IA sin contarlo como RTU',
      condenser: '⚙️ Condensador Split — entrena la IA sin contarlo como RTU',
      skylight: '🪟 Tragaluz / Falso Positivo — la IA evitará este patrón'
    };
    this._showToast(labels[this.addCircleClass] || 'Clase seleccionada');
  },

  togglePinningMode(forceState = null) {
    this.isPinningActive = forceState !== null ? forceState : !this.isPinningActive;
    if (this.isPinningActive) {
      this.toggleCaliperMode(false);
      if (this.map) this.map.closePopup();
      if (!this.addCircleClass) this.addCircleClass = 'rtu_package';
    }

    const pinBtn = document.getElementById("toolBtnPinRTU");
    const banner = document.getElementById("addCircleBanner");
    const scanBar = document.getElementById("isolatedScanBar");
    if (this.isPinningActive) {
      if (pinBtn) pinBtn.classList.add("active");
      if (banner) banner.style.display = "flex";
      if (scanBar && window.innerWidth <= 767) scanBar.style.display = "none";
      this.map.getContainer().style.cursor = "crosshair";
      if (window.innerWidth > 767) {
        this._showToast("⭕ Haga clic sobre un equipo visible en el techo para encerrarlo con un círculo.");
      }
    } else {
      if (pinBtn) pinBtn.classList.remove("active");
      if (banner) banner.style.display = "none";
      if (scanBar && !this.isCaliperActive) scanBar.style.display = "";
      this.map.getContainer().style.cursor = "";
    }
  },

  /**
   * Conmuta la Lupa de Aumento 4x sobre la Azotea
   */
  toggleLoupe(forceState = null) {
    this.isLoupeActive = forceState !== null ? forceState : !this.isLoupeActive;
    const loupeEl = document.getElementById("rooftopLoupe");
    const loupeBtn = document.getElementById("toolBtnLoupe");

    if (this.isLoupeActive) {
      if (loupeBtn) loupeBtn.classList.add("active");
      if (loupeEl) loupeEl.style.display = "block";
      this._showToast("🔍 Lupa de Aumento 4x activa. Mueva el cursor sobre la azotea.");
    } else {
      this._pendingLoupeEvent = null;
      this._loupeRafPending = false;
      if (loupeBtn) loupeBtn.classList.remove("active");
      if (loupeEl) loupeEl.style.display = "none";
    }
  },

  _handleMouseMove(e) {
    if (!this.isLoupeActive || !e || !e.containerPoint || !e.latlng) return;
    this._pendingLoupeEvent = {
      x: e.containerPoint.x,
      y: e.containerPoint.y,
      lat: e.latlng.lat,
      lng: e.latlng.lng
    };
    if (this._loupeRafPending) return;
    this._loupeRafPending = true;
    requestAnimationFrame(() => {
      this._loupeRafPending = false;
      this._updateLoupePosition();
    });
  },

  _updateLoupePosition() {
    if (!this.isLoupeActive || !this._pendingLoupeEvent || !this.map) return;
    const loupeEl = document.getElementById("rooftopLoupe");
    if (!loupeEl) return;

    const { x: mouseX, y: mouseY, lat, lng } = this._pendingLoupeEvent;
    loupeEl.style.transform = `translate3d(${(mouseX - 80).toFixed(1)}px, ${(mouseY - 80).toFixed(1)}px, 0)`;

    const zoom = Math.min(21, Math.round(this.map.getZoom() + 2));
    const n = Math.pow(2, zoom);
    const exactX = (lng + 180) / 360 * n;
    const latRad = lat * Math.PI / 180;
    const exactY = (1 - Math.asinh(Math.tan(latRad)) / Math.PI) / 2 * n;
    const xtile = Math.floor(exactX);
    const ytile = Math.floor(exactY);
    const fracX = exactX - xtile;
    const fracY = exactY - ytile;

    const tileKey = `${zoom}/${xtile}/${ytile}`;
    if (this._lastLoupeKey !== tileKey) {
      this._lastLoupeKey = tileKey;
      loupeEl.style.backgroundImage = `url('https://mt1.google.com/vt/lyrs=s&x=${xtile}&y=${ytile}&z=${zoom}')`;
    }

    const tilePx = 512;
    const boxW = loupeEl.clientWidth || 154;
    const boxH = loupeEl.clientHeight || 154;
    const bgPosX = (boxW / 2) - (fracX * tilePx);
    const bgPosY = (boxH / 2) - (fracY * tilePx);
    loupeEl.style.backgroundSize = `${tilePx}px ${tilePx}px`;
    loupeEl.style.backgroundPosition = `${bgPosX.toFixed(1)}px ${bgPosY.toFixed(1)}px`;
  },

  _handleMapClick(e) {
    if (performance.now() < (this._suppressMapClickUntil || 0)) return;
    if (this.isPinningActive) {
      this._placeManualRTU(e.latlng);
      return;
    }

    if (this.isCaliperActive) {
      this.caliperPoints.push(e.latlng);

      L.circleMarker(e.latlng, {
        renderer: this.canvasRenderer,
        radius: 5,
        color: '#10b981',
        fillColor: '#ffffff',
        fillOpacity: 1,
        weight: 2
      }).addTo(this.caliperLayerGroup);

      if (this.caliperPoints.length === 1) {
        this._updateCaliperUI("Haga clic en el segundo extremo para completar la medición.");
      } else if (this.caliperPoints.length === 2) {
        const p1 = this.caliperPoints[0];
        const p2 = this.caliperPoints[1];

        const distance = RTUTonnageEngine.calculateGeodesicDistance(p1.lat, p1.lng, p2.lat, p2.lng);

        L.polyline([p1, p2], {
          renderer: this.canvasRenderer,
          color: '#10b981',
          weight: 3,
          dashArray: '6, 6'
        }).addTo(this.caliperLayerGroup);

        const measuredFt = distance.distanceFeet;
        const capRangeTxt = 'N4 · Sin medir (ancho pendiente)';

        const midLat = (p1.lat + p2.lat) / 2;
        const midLon = (p1.lng + p2.lng) / 2;

        const badgeHtml = `
          <div style="background: #0f172a; border: 1px solid #10b981; color: #fff; padding: 6px 10px; border-radius: 6px; font-size: 11px; white-space: nowrap; box-shadow: 0 4px 14px rgba(0,0,0,0.6);">
            📏 <strong>Longitud: ${measuredFt.toFixed(1)} ft</strong> (${distance.distanceMeters.toFixed(1)} m)<br>
            <span style="color: #34d399; font-weight: bold;">⚡ ${capRangeTxt}</span><br>
            <span style="color: #94a3b8; font-size: 9px;">Mide también el ancho para evaluar N2 · Dinero solo tras placa OEM (N0/N1)</span>
          </div>
        `;

        L.popup({ autoClose: false, closeOnClick: false, autoPan: false })
          .setLatLng([midLat, midLon])
          .setContent(badgeHtml)
          .addTo(this.caliperLayerGroup);

        this._updateCaliperUI(`Longitud: ${measuredFt.toFixed(1)} ft • ${capRangeTxt}. Mide el ancho para evaluar N2.`);
        this.caliperPoints = [];
      }
      return;
    }

    // Clic libre en cualquier área o edificio del mapa -> Seleccionar sin disparo accidental
    if (window.HVACApp && typeof window.HVACApp.selectAreaOnMap === 'function') {
      window.HVACApp.selectAreaOnMap(e.latlng.lat, e.latlng.lng);
    }
  },

  _placeManualRTU(latlng) {
    const cls = this.addCircleClass || 'rtu_package';
    const lat = parseFloat(latlng.lat.toFixed(6));
    const lon = parseFloat(latlng.lng.toFixed(6));
    this.trainingMarkers = this.trainingMarkers || [];

    if (cls !== 'rtu_package') {
      const auxItem = { lat, lon, equipmentClass: cls };
      this.trainingMarkers.push(auxItem);
      if (this.activeBuilding) {
        this.activeBuilding.trainingMarkers = this.activeBuilding.trainingMarkers || [];
        this.activeBuilding.trainingMarkers.push(auxItem);
      }
      this._drawUnitCirclesOnMap();
      if (window.HVACApp) {
        if (this.activeBuilding) window.HVACApp.renderProspectDrawer(this.activeBuilding);
        window.HVACApp.sendActiveLearningSample(lat, lon, 5.0, 5.0, 'false_positive', cls);
      }
      const clsNames = {
        exhaust_fan: '🌀 Ventilador de extracción',
        condenser: '⚙️ Condensador Split',
        skylight: '🪟 Tragaluz / Falso Positivo'
      };
      this._showToast(`🧠 ${clsNames[cls] || cls} guardado para entrenar IA (no sumado como RTU).`);
      return;
    }

    let createdManualBuilding = false;
    if (!this.activeBuilding) {
      createdManualBuilding = true;
      this.activeBuilding = {
        id: `manual-${Date.now()}`,
        name: "Inmueble Auditado Manualmente",
        badge: "AZOTEA MANUAL",
        category: "commercial",
        industry: "Comercial",
        address: `Coordenadas: ${lat}, ${lon}`,
        city: "Somerset",
        state: "NJ",
        zip: "08873",
        coordinates: { lat, lon },
        contact: { phone: "", altPhone: "", email: "", website: "", propertyManager: "", decisionMakerTitle: "", leasingCompany: "" },
        buildingMetrics: { totalSqFt: null, roofSqFt: null, roofMembrane: null },
        hvacSummary: { totalUnits: 0, totalTonnage: null, tonnageRange: null, capacityText: "Sin medir (proxy)", estimatedPipelineValue: null, annualMaintenanceContractEst: null, pendingCVScan: true, capacityMethod: "N3", capacityStatus: "suggested" },
        preAuditRTUs: [],
        trainingMarkers: []
      };
    }

    this.activeBuilding.preAuditRTUs = this.activeBuilding.preAuditRTUs || [];
    const idx = this.activeBuilding.preAuditRTUs.length + 1;
    const idLabel = idx < 10 ? `RTU-0${idx}` : `RTU-${idx}`;
    const capUnknown = (window.RTUTonnageEngine && window.RTUTonnageEngine.estimateCapacityFromDimensions)
      ? window.RTUTonnageEngine.estimateCapacityFromDimensions(null, null, 'ft', { dimensionsSource: 'manual_circle' })
      : null;
    const newUnit = {
      id: idLabel,
      equipmentClass: "rtu_package",
      confirmed: true,
      label: `${idLabel} (Círculo Confirmado Manual)`,
      brand: "No requerido (solo rango)",
      modelSeries: "Sin marca inferida",
      brandConfidenceStatus: "not_used",
      topBrandMatches: [],
      capacityMethod: "N4",
      capacityStatus: "unknown",
      capacityConfidence: 0,
      capacityRangeObj: capUnknown || { minTons: null, maxTons: null, method: "N4", status: "unknown", confidence: 0, source: "manual_circle" },
      estimatedTonnage: null,
      capacityRange: "Sin medir · pendiente de placa",
      dimensions: { lengthFt: null, widthFt: null, heightFt: null, areaSqFt: null },
      heightSource: "Por medir en campo",
      circleRadiusFt: 6.5,
      fanCount: null,
      fansDetectedVisually: 0,
      fanCountSource: "Pendiente de inspección",
      fanLayout: "Pendiente de placa",
      refrigerant: "Por confirmar en placa",
      ageRangeEst: "Por confirmar en placa",
      ageYears: null,
      conditionTier: "Confirmada Manualmente (Sin medir)",
      replacementUrgency: "Media",
      visualDefects: ["Marcada manualmente sobre azotea; requiere medición o placa"],
      coordinates: { lat, lon },
      _trainedCoords: { lat, lon },
      estReplacementCost: null,
      annualPmValue: null,
      confidence: 0
    };

    this.activeBuilding.preAuditRTUs.push(newUnit);
    const allUnits = this.activeBuilding.preAuditRTUs;
    const manSum = (window.HVACApp && typeof window.HVACApp.summarizeBuildingCapacity === 'function')
      ? window.HVACApp.summarizeBuildingCapacity(this.activeBuilding)
      : null;
    this.activeBuilding.hvacSummary = {
      ...this.activeBuilding.hvacSummary,
      pendingCVScan: false,
      totalUnits: allUnits.length,
      totalTonnage: (manSum && manSum.allN0N1 && manSum.tonnageRange) ? manSum.tonnageRange.min : null,
      tonnageRange: manSum ? manSum.tonnageRange : null,
      capacityText: manSum ? manSum.headlineText : "Sin medir",
      estimatedPipelineValue: manSum ? manSum.pipelineVal : null,
      annualMaintenanceContractEst: manSum ? manSum.pmVal : null
    };
    this._drawUnitCirclesOnMap();
    if (window.HVACApp) {
      if (createdManualBuilding && typeof window.HVACApp.syncDynamicBuilding === 'function') {
        window.HVACApp.syncDynamicBuilding(this.activeBuilding);
      } else {
        window.HVACApp.renderProspectDrawer(this.activeBuilding);
        window.HVACApp.renderBuildingsList();
        window.HVACApp.renderGlobalStats();
      }
      window.HVACApp.sendActiveLearningSample(lat, lon, 10.5, 5.8, 'rtu', 'rtu_package', { priorityGolden: true });
    }
    this._showToast(`✅ ${newUnit.id} agregada a Equipos Confirmados y aprendida por IA Activa.`);
  },

  _updateCaliperUI(text) {
    const textEl = document.getElementById("caliperInstructionText");
    if (textEl) textEl.textContent = text;
  },

  clearCaliper() {
    this.caliperPoints = [];
    this.caliperLayerGroup.clearLayers();
    this._updateCaliperUI("Haga clic en el primer extremo de la unidad en la azotea.");
  },

  _showToast(msg) {
    let toast = document.getElementById("mapToast");
    if (!toast) {
      toast = document.createElement("div");
      toast.id = "mapToast";
      toast.className = "map-toast";
      document.body.appendChild(toast);
    }
    toast.textContent = msg;
    toast.classList.add("visible");
    if (this._toastTimer) clearTimeout(this._toastTimer);
    this._toastTimer = setTimeout(() => {
      toast.classList.remove("visible");
    }, 3500);
  }
};

// Polyfill Math.radians
if (!Math.radians) {
  Math.radians = function (deg) { return deg * (Math.PI / 180); };
}

if (typeof window !== "undefined") {
  window.HVACMapManager = HVACMapManager;
}
