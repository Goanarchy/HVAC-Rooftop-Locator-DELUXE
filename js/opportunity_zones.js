/**
 * Radar de Zonas — agrupa los edificios del catálogo en celdas de barrio y
 * presenta las zonas con mayor densidad de RTUs potenciales.
 *
 * Solo lectura: usa GET /api/opportunity-zones. Nunca entrena IA, nunca calcula
 * tonelaje, pipeline, PM ni dólares. Todo queda marcado como proxy_BETA.
 */

const HVACOpportunityZones = {
  panel: null,
  layer: null,
  zones: [],
  loaded: false,
  sortedByGps: false,
  totalZones: 0,
  center: { lat: 40.535462, lon: -74.540955 },

  init() {
    this.panel = document.getElementById("zonesPanel");
    if (!this.panel) return;

    const openBtn = document.getElementById("zonesBtnOpen");
    if (openBtn) openBtn.addEventListener("click", () => this.togglePanel(true));

    const mapBtn = document.getElementById("toolBtnZones");
    if (mapBtn) mapBtn.addEventListener("click", () => this.togglePanel());

    const closeBtn = document.getElementById("zonesBtnClose");
    if (closeBtn) closeBtn.addEventListener("click", () => this.togglePanel(false));

    const refreshBtn = document.getElementById("zonesBtnRefresh");
    if (refreshBtn) refreshBtn.addEventListener("click", () => this.loadZones());

    const gpsBtn = document.getElementById("zonesBtnGps");
    if (gpsBtn) gpsBtn.addEventListener("click", () => this.sortByGps());

    // La capa se crea de forma diferida: al init del DOM el mapa de HVACApp aún no existe.
    this._ensureLayer();
  },

  _esc(v) {
    return String(v == null ? "" : v)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  },

  _ensureLayer() {
    if (this.layer) return true;
    if (!window.L || !window.HVACMapManager || !HVACMapManager.map) return false;
    this.layer = L.layerGroup().addTo(HVACMapManager.map);
    HVACMapManager.map.removeLayer(this.layer);
    return true;
  },

  togglePanel(force) {
    if (!this.panel) return;
    const show = typeof force === "boolean" ? force : this.panel.classList.contains("hidden");
    this.panel.classList.toggle("hidden", !show);

    if (show && !this.loaded) {
      this.loadZones();
    }
    if (show && this._ensureLayer() && !HVACMapManager.map.hasLayer(this.layer)) {
      this.layer.addTo(HVACMapManager.map);
    } else if (!show && this.layer && window.HVACMapManager && HVACMapManager.map && HVACMapManager.map.hasLayer(this.layer)) {
      HVACMapManager.map.removeLayer(this.layer);
    }
  },

  _params() {
    const radiusEl = document.getElementById("zonesRadius");
    const cellEl = document.getElementById("zonesCell");
    const catEl = document.getElementById("zonesCategory");
    const onlyEl = document.getElementById("zonesOnlyUnconfirmed");
    return {
      miles: parseFloat(radiusEl && radiusEl.value ? radiusEl.value : "5"),
      cell: parseFloat(cellEl && cellEl.value ? cellEl.value : "0.25"),
      category: String((catEl && catEl.value) || ""),
      onlyUnconfirmed: !!(onlyEl && onlyEl.checked)
    };
  },

  async loadZones() {
    const listEl = document.getElementById("zonesList");
    if (!listEl) return;
    listEl.innerHTML = '<div class="p-3 text-[11px] text-slate-400">Buscando zonas...</div>';

    const p = this._params();
    const qs = new URLSearchParams({
      lat: String(this.center.lat),
      lon: String(this.center.lon),
      miles: String(Number.isFinite(p.miles) ? p.miles : 5),
      cellMiles: String(Number.isFinite(p.cell) ? p.cell : 0.25),
      category: p.category,
      onlyUnconfirmed: p.onlyUnconfirmed ? "true" : "false",
      limit: "12"
    });

    try {
      const resp = await fetch("/api/opportunity-zones?" + qs.toString());
      if (!resp.ok) throw new Error("HTTP " + resp.status);
      const data = await resp.json();
      if (data.status !== "success") throw new Error(data.message || "respuesta inválida");
      this.zones = Array.isArray(data.zones) ? data.zones : [];
      this.totalZones = Number(data.totalZones) || this.zones.length;
      this.loaded = true;
      this.sortedByGps = false;
      this.renderZones();
      this.renderMapLayer();
    } catch (e) {
      listEl.innerHTML = '<div class="p-3 text-[11px] text-amber-300">No se pudieron cargar las zonas: ' + String(e.message || e) + '</div>';
    }
  },

  renderZones() {
    const listEl = document.getElementById("zonesList");
    if (!listEl) return;
    const metaEl = document.getElementById("zonesMeta");
    if (metaEl) {
      const shown = this.zones.length + (this.totalZones > this.zones.length ? " de " + this.totalZones : "");
      metaEl.textContent = this.sortedByGps
        ? shown + " zonas · ordenadas por GPS · $0 · sin PM"
        : shown + " zonas · ranking proxy_BETA · $0 · sin PM";
    }
    if (!this.zones.length) {
      listEl.innerHTML = '<div class="p-3 text-[11px] text-slate-500">No hay zonas con esos filtros. Prueba con otro radio o categoría.</div>';
      return;
    }

    const frag = document.createDocumentFragment();
    this.zones.forEach((z, idx) => {
      const card = document.createElement("div");
      card.className = "p-2.5 rounded-xl bg-slate-900/80 border border-slate-800 hover:border-cyan-700/50 transition-colors";
      const ready = z.countedBuildings ? " · ✅ " + z.countedBuildings + " conteado(s)" : "";
      card.innerHTML =
        '<div class="flex items-start justify-between gap-2">' +
          '<div class="min-w-0">' +
            '<h5 class="text-[11px] font-bold text-white truncate">🔥 ' + this._esc(idx + 1) + '. ' + this._esc(z.name || "Zona") + '</h5>' +
            '<p class="text-[9px] text-slate-500 font-mono mt-0.5">' + this._esc(z.buildingCount) + ' edificios · ' + this._esc(z.distanceMiles) + ' mi · ' + this._esc(z.radiusMiles) + ' mi/celda</p>' +
          '</div>' +
          '<span class="text-[10px] font-bold font-mono px-1.5 py-0.5 rounded bg-cyan-950/60 text-cyan-300 border border-cyan-800/50">' + this._esc(z.opportunityScore) + '</span>' +
        '</div>' +
        '<div class="grid grid-cols-2 gap-1.5 mt-2 text-[10px]">' +
          '<div><span class="text-slate-500 block text-[9px] uppercase">RTUs potenciales</span><span class="font-mono font-bold text-emerald-300">' + this._esc(z.rtuRange) + '</span></div>' +
          '<div><span class="text-slate-500 block text-[9px] uppercase">Confirmadas</span><span class="font-mono font-bold text-slate-200">' + this._esc(z.verifiedCount) + this._esc(ready) + '</span></div>' +
        '</div>' +
        '<div class="text-[9px] text-slate-500 mt-1.5 leading-tight">Sin medir / pendiente de placa · señal ' + this._esc(z.opportunityScore) + ' · frescura ' + this._esc(z.avgFreshness) + '</div>' +
        '<div class="flex gap-1.5 mt-2">' +
          '<button data-action="view" class="flex-1 py-1 rounded-lg bg-cyan-700/30 hover:bg-cyan-700/50 text-cyan-200 text-[10px] font-bold border border-cyan-700/40">Ver en mapa</button>' +
          '<button data-action="copy" class="py-1 px-2 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-300 text-[10px] font-bold border border-slate-700">Copiar</button>' +
        '</div>';

      const viewBtn = card.querySelector('[data-action="view"]');
      if (viewBtn) viewBtn.onclick = () => this.focusZone(z);
      const copyBtn = card.querySelector('[data-action="copy"]');
      if (copyBtn) copyBtn.onclick = () => this.copyZone(z);
      frag.appendChild(card);
    });

    listEl.innerHTML = "";
    listEl.appendChild(frag);
  },

  renderMapLayer() {
    if (!this._ensureLayer()) return;
    this.layer.clearLayers();
    this.zones.forEach((z) => {
      const score = Number(z.opportunityScore) || 0;
      const color = score >= 70 ? "#ef4444" : (score >= 45 ? "#f59e0b" : "#10b981");
      const radiusM = Math.max(150, (Number(z.radiusMiles) || 0.2) * 1609.34);
      L.circle(z.center, {
        renderer: HVACMapManager.canvasRenderer,
        radius: radiusM,
        color: color,
        fillColor: color,
        fillOpacity: 0.10,
        weight: 1.5,
        interactive: true
      })
        .bindTooltip(this._esc(z.name || "Zona") + ": " + this._esc(z.rtuRange) + " · " + this._esc(score), { sticky: true })
        .addTo(this.layer);
    });
  },

  focusZone(z) {
    if (!z || !window.HVACMapManager || !HVACMapManager.map) return;
    HVACMapManager.map.flyTo(z.center, 16, { duration: 0.8 });
    const id = (z.sampleBuildingIds || [])[0];
    if (id && window.HVACApp && typeof HVACApp.selectBuilding === "function") {
      const b = (HVACApp.allBuildings || []).find(item => item.id === id || String(item.osm_id) === String(id));
      if (b) HVACApp.selectBuilding(b.id);
    }
  },

  async copyZone(z) {
    if (!z) return;
    const name = (z.sampleNames || [])[0] || (z.name || "Zona");
    const text = name + " · " + String(z.dominantCategory || "comercial") + " · " + String(z.rtuRange) + " · " + String(z.center[0]) + "," + String(z.center[1]);
    try {
      await navigator.clipboard.writeText(text);
      HVACMapManager._showToast("📋 Zona copiada (" + this._esc(name) + ").");
    } catch (e) {
      HVACMapManager._showToast("ℹ️ Copia manual: " + this._esc(text));
    }
  },

  sortByGps() {
    if (!navigator.geolocation) {
      if (window.HVACMapManager) HVACMapManager._showToast("⚠️ Este navegador no ofrece GPS.");
      return;
    }
    navigator.geolocation.getCurrentPosition((pos) => {
      this.center = { lat: pos.coords.latitude, lon: pos.coords.longitude };
      const R = 3958.8;
      const rad = (d) => d * Math.PI / 180;
      const dist = (z) => {
        const c = z.center || [0, 0];
        const dLat = rad(c[0] - this.center.lat);
        const dLon = rad(c[1] - this.center.lon);
        const a = Math.sin(dLat / 2) * Math.sin(dLat / 2)
          + Math.cos(rad(this.center.lat)) * Math.cos(rad(c[0])) * Math.sin(dLon / 2) * Math.sin(dLon / 2);
        return 2 * R * Math.asin(Math.sqrt(a));
      };
      this.zones.forEach(z => {
        z.distanceMiles = Math.round(dist(z) * 100) / 100;
      });
      this.zones.sort((a, b) => a.distanceMiles - b.distanceMiles);
      this.sortedByGps = true;
      this.renderZones();
      this.renderMapLayer();
      if (window.HVACMapManager) HVACMapManager._showToast("📍 Zonas ordenadas desde tu ubicación.");
    }, () => {
      if (window.HVACMapManager) HVACMapManager._showToast("⚠️ No se pudo obtener la ubicación.");
    }, { enableHighAccuracy: false, timeout: 8000 });
  }
};

if (typeof window !== "undefined") {
  window.addEventListener("DOMContentLoaded", () => HVACOpportunityZones.init());
}
