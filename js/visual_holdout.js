/**
 * Auditoría Visual — holdout externo, métricas por clase y calibración por vista.
 *
 * Módulo aislado: no modifica el pipeline Z20→Z21, los filtros físicos, LiDAR,
 * el captcha, los radios de parcela ni los conteos confirmados. Solo captura
 * instantáneas, etiquetas con doble revisión y calcula métricas externales.
 */

const HVACVisualQA = {
  panel: null,
  status: null,
  benchmark: null,
  base: '/api/visual-qa',

  init() {
    this.panel = document.getElementById('visualQaPanel');
    if (!this.panel) return;

    const openBtn = document.getElementById('visualQaBtnOpen');
    const mapBtn = document.getElementById('toolBtnVisualQa');
    const closeBtn = document.getElementById('visualQaBtnClose');
    if (openBtn) openBtn.addEventListener('click', () => this.togglePanel(true));
    if (mapBtn) mapBtn.addEventListener('click', () => this.togglePanel());
    if (closeBtn) closeBtn.addEventListener('click', () => this.togglePanel(false));

    const bind = (id, fn) => {
      const node = document.getElementById(id);
      if (node) node.addEventListener('click', fn);
    };
    bind('visualQaBtnSnapshot', () => this.snapshotCurrent());
    bind('visualQaBtnLock', () => this.lockCurrent());
    bind('visualQaBtnUnlock', () => this.unlockCurrent());
    bind('visualQaBtnHardNeg', () => this.hardNegativeCurrent());
    bind('visualQaBtnBenchmark', () => this.refresh(true));
    bind('visualQaBtnCanary', () => this.canary());
    bind('visualQaBtnPromote', () => this.promote());
    bind('visualQaBtnExport', () => this.exportReport());

    this.refresh();
  },

  togglePanel(show) {
    if (!this.panel) return;
    const next = show === undefined ? this.panel.classList.contains('hidden') : !!show;
    this.panel.classList.toggle('hidden', !next);
    if (next) this.refresh(true);
  },

  _headers(json) {
    const h = {};
    if (json) h['Content-Type'] = 'application/json';
    const tok = (document.getElementById('visualQaToken') || {}).value || '';
    if (tok.trim()) h['X-Holdout-Admin-Token'] = tok.trim();
    return h;
  },

  async _get(path) {
    const r = await fetch(this.base + path + (path.includes('?') ? '&' : '?') + 'cb=' + Date.now(), { headers: this._headers(false) });
    if (!r.ok) throw new Error('HTTP ' + r.status);
    return r.json();
  },

  async _post(path, body) {
    const r = await fetch(this.base + path, {
      method: 'POST',
      headers: this._headers(true),
      body: JSON.stringify(body || {})
    });
    let data = null;
    try { data = await r.json(); } catch (e) { data = {}; }
    if (!r.ok) throw new Error(data.message || data.error || ('HTTP ' + r.status));
    return data;
  },

  _esc(v) {
    return String(v == null ? '' : v)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  },

  _toast(msg) {
    if (window.HVACMapManager && HVACMapManager._showToast) HVACMapManager._showToast(msg);
    else console.info('[Auditoría Visual] ' + msg);
  },

  _value(id, fallback) {
    const n = document.getElementById(id);
    return n && n.value !== undefined && n.value !== '' ? n.value : fallback;
  },

  async refresh(force) {
    try {
      const paths = ['/status', '/benchmark'];
      const settled = await Promise.allSettled(paths.map(p => this._get(p)));
      if (settled[0].status === 'fulfilled') this.status = settled[0].value;
      if (settled[1].status === 'fulfilled') this.benchmark = settled[1].value;
      this.render();
    } catch (e) {
      this._toast('No se pudo cargar la Auditoría Visual: ' + e.message);
    }
  },

  _currentBuilding() {
    return (window.HVACApp && HVACApp.currentBuilding) || null;
  },

  _mapInfo() {
    let zoom = 20;
    try {
      if (window.HVACMapManager && HVACMapManager.map && HVACMapManager.map.getZoom) {
        zoom = HVACMapManager.map.getZoom();
      }
    } catch (e) { /* zoom por defecto */ }
    return {
      viewZoom: Number(zoom) || 20,
      tileSource: this._value('visualQaTileSource', 'Z20 Esri'),
      captureDate: this._value('visualQaCaptureDate', new Date().toISOString().slice(0, 10)),
      season: this._value('visualQaSeason', 'sin-estacion')
    };
  },

  _snapshotFromBuilding(b) {
    const meta = this._mapInfo();
    const units = (b.preAuditRTUs || [])
      .filter(u => u && u.coordinates && Number.isFinite(Number(u.coordinates.lat)) && Number.isFinite(Number(u.coordinates.lon)))
      .map((u, idx) => ({
        id: u.id || ('pred-' + idx),
        lat: Number(u.coordinates.lat),
        lon: Number(u.coordinates.lon),
        class: String(u.equipmentClass || (u.doubtful ? 'doubtful' : 'rtu_package')),
        confidence: Number.isFinite(Number(u.confidence)) ? Number(u.confidence) : null,
        detectorStage: 'circle_candidate',
        classifierStage: u.aiConsensus ? String(u.aiConsensus) : String(u.equipmentClass || 'unclassified'),
        reviewRequired: !!u.doubtful
      }));
    return Object.assign(meta, {
      capturedAt: Math.floor(Date.now() / 1000),
      generation: Number((this.status && this.status.generation) || 1),
      threshold: Number((this.benchmark && this.benchmark.recommendedThreshold) || 0.5),
      units
    });
  },

  _groundTruthFromBuilding(b) {
    const gt = [];
    (b.preAuditRTUs || []).forEach((u, idx) => {
      if (!u || !u.confirmed || !u.coordinates) return;
      if (!Number.isFinite(Number(u.coordinates.lat)) || !Number.isFinite(Number(u.coordinates.lon))) return;
      gt.push({
        id: u.id || ('gt-' + idx),
        lat: Number(u.coordinates.lat),
        lon: Number(u.coordinates.lon),
        class: String(u.equipmentClass || 'rtu_package'),
        note: 'círculo confirmado en azotea'
      });
    });
    (b.rejectedSpots || []).forEach((s, idx) => {
      if (!s || !Number.isFinite(Number(s.lat)) || !Number.isFinite(Number(s.lon))) return;
      gt.push({
        id: s.id || ('neg-' + idx),
        lat: Number(s.lat),
        lon: Number(s.lon),
        class: String(s.equipmentClass || 'false_positive'),
        note: 'rechazado visualmente'
      });
    });
    return gt;
  },

  _baseBuildingPayload(b) {
    const p = this._mapInfo();
    return {
      buildingId: b.id || b.buildingId || b.osm_id,
      osm_id: b.osm_id || null,
      name: b.name || b.displayName || 'Azotea',
      coordinates: b.coordinates || { lat: b.lat, lon: b.lon },
      roofPolygon: b.roofPolygon || b.roofFootprint || null,
      tileSource: p.tileSource,
      captureDate: p.captureDate,
      season: p.season,
      viewZoom: p.viewZoom,
      generation: Number((this.status && this.status.generation) || 1)
    };
  },

  async snapshotCurrent() {
    const b = this._currentBuilding();
    if (!b) return this._toast('Abre un edificio antes de capturar la instantánea.');
    try {
      const out = await this._post('/snapshot', Object.assign(
        this._baseBuildingPayload(b), { snapshot: this._snapshotFromBuilding(b) }
      ));
      this._toast('Instantánea guardada · ' + (out.snapshotUnitsCount || 0) + ' candidatos · gen ' + (out.generation || 1));
      this.refresh(true);
    } catch (e) {
      this._toast('No se pudo guardar la instantánea: ' + e.message);
    }
  },

  async lockCurrent() {
    const b = this._currentBuilding();
    if (!b) return this._toast('Abre un edificio antes de bloquearlo como holdout.');
    const r1 = (document.getElementById('visualQaReviewer1') || {}).value || '';
    const r2 = (document.getElementById('visualQaReviewer2') || {}).value || '';
    if (!r1.trim() || !r2.trim()) return this._toast('La doble revisión necesita dos nombres distintos.');
    if (r1.trim().toLowerCase() === r2.trim().toLowerCase()) return this._toast('Los dos revisores deben ser distintos.');
    const gt = this._groundTruthFromBuilding(b);
    if (!gt.length) return this._toast('Esta azotea aún no tiene círculos confirmados ni rechazos etiquetados.');
    try {
      const out = await this._post('/lock', Object.assign(this._baseBuildingPayload(b), {
        groundTruth: gt,
        reviews: { first: { by: r1.trim(), at: Math.floor(Date.now() / 1000) }, second: { by: r2.trim(), at: Math.floor(Date.now() / 1000) } },
        snapshot: this._snapshotFromBuilding(b),
        canary: !!(document.getElementById('visualQaCanary') || {}).checked
      }));
      this._toast(out.eligible ? 'Holdout visual bloqueado y aislado del entrenamiento.' : 'Bloqueado, pero marcado como contaminado: no cuenta para métricas.');
      this.refresh(true);
    } catch (e) {
      this._toast('No se pudo bloquear: ' + e.message);
    }
  },

  async unlockCurrent() {
    const b = this._currentBuilding();
    if (!b) return this._toast('Abre el edificio que quieres desbloquear.');
    const buildingId = this._baseBuildingPayload(b).buildingId;
    if (!buildingId) return this._toast('Este edificio no tiene identificador para desbloquear.');
    try {
      const out = await this._post('/lock', { buildingId: buildingId, remove: true });
      this._toast(out.removed ? 'Holdout visual desbloqueado; ya no bloquea entrenamiento.' : 'No había un holdout registrado con ese identificador.');
      this.refresh(true);
    } catch (e) {
      this._toast('No se pudo desbloquear: ' + e.message);
    }
  },

  async hardNegativeCurrent() {
    const b = this._currentBuilding();
    if (!b) return this._toast('Abre un edificio antes de capturar negativos difíciles.');
    const spots = (b.rejectedSpots || []).filter(s => s && Number.isFinite(Number(s.lat)) && Number.isFinite(Number(s.lon)));
    if (!spots.length) return this._toast('No hay rechazos etiquetados en este edificio.');
    const meta = this._mapInfo();
    const cls = this._value('visualQaNegClass', 'false_positive');
    try {
      const out = await this._post('/hard-negative', Object.assign(this._baseBuildingPayload(b), {
        items: spots.map(s => ({
          lat: Number(s.lat), lon: Number(s.lon),
          class: String(s.equipmentClass || cls),
          note: 'minería de hard negatives desde azotea revisada'
        }))
      }));
      this._toast((out.addedCount || spots.length) + ' negativo(s) difícil(es) guardado(s) en el expediente visual.');
      this.refresh(true);
    } catch (e) {
      this._toast('No se pudo guardar el negativo: ' + e.message);
    }
  },

  async canary() {
    try {
      const out = await this._post('/canary', {});
      this._toast(out.passed ? 'Canary OK · sin regresión.' : 'Canary FALLÓ · no aceptar la generación nueva.');
      this.refresh(true);
    } catch (e) {
      this._toast('No se pudo correr el canary: ' + e.message);
    }
  },

  async promote() {
    try {
      const out = await this._post('/promote', {});
      this._toast((out.promotedCount || 0) + ' negativo(s) exportado(s) al banco revisado · ' + (out.skippedCount || 0) + ' omitido(s).');
      this.refresh(true);
    } catch (e) {
      this._toast('No se pudo promover: ' + e.message);
    }
  },

  async exportReport() {
    try {
      const data = await this._get('/export');
      const text = JSON.stringify(data, null, 2);
      if (navigator.clipboard && navigator.clipboard.writeText) {
        await navigator.clipboard.writeText(text);
        this._toast('Informe de auditoría visual copiado al portapapeles.');
      } else {
        console.log(text);
        this._toast('Informe impreso en la consola del navegador.');
      }
    } catch (e) {
      this._toast('No se pudo exportar: ' + e.message);
    }
  },

  render() {
    const s = this.status || {};
    const b = this.benchmark || {};
    const meta = document.getElementById('visualQaMeta');
    const metrics = document.getElementById('visualQaMetrics');
    const list = document.getElementById('visualQaList');
    if (!meta || !metrics || !list) return;

    const valid = !!b.isValid;
    meta.innerHTML =
      '<div class="flex items-center justify-between gap-2">' +
        '<span class="font-bold ' + (valid ? 'text-emerald-300' : 'text-amber-300') + '">' +
          (valid ? '✅ Medición externa válida' : '⚠️ Sin medir / pendiente de holdout visual') +
        '</span>' +
        '<span class="font-mono text-slate-400">gen ' + this._esc(s.generation || 1) + '</span>' +
      '</div>' +
      '<div class="mt-1">' + this._esc(b.message || s.message || 'Cerrando azoteas con doble revisión...') + '</div>' +
      '<div class="mt-1">' + this._esc(s.count || 0) + ' azoteas · ' + this._esc(s.agreedCount || 0) +
        ' con doble revisión · ' + this._esc(s.canaryCount || 0) + ' canario · ' +
        this._esc(s.hardNegativeCount || 0) + ' negativos difíciles</div>';

    const rows = (b.perClass || []).map(c =>
      '<tr><td class="py-0.5 pr-2">' + this._esc(c.class) + '</td>' +
      '<td class="text-right font-mono">' + this._esc(c.support) + '</td>' +
      '<td class="text-right font-mono text-emerald-300">' + this._esc(c.precisionPct) + '</td>' +
      '<td class="text-right font-mono text-cyan-300">' + this._esc(c.recallPct) + '</td></tr>'
    ).join('');

    const views = (b.thresholdsByView || []).map(v =>
      '<div class="flex justify-between gap-2"><span>' + this._esc(v.view) + '</span>' +
      '<span class="font-mono ' + (v.recommendedThreshold ? 'text-amber-300' : 'text-slate-500') + '">' +
        (v.recommendedThreshold ? 'umbral ' + this._esc(v.recommendedThreshold) : this._esc(v.message || 'sin datos')) +
      '</span></div>'
    ).join('');

    metrics.innerHTML =
      '<div class="grid grid-cols-3 gap-1.5 text-[10px]">' +
        '<div class="rounded bg-slate-950/60 p-1.5 border border-slate-800"><div class="text-slate-500 uppercase text-[8px]">Precisión RTU</div><div class="font-mono text-emerald-300">' + this._esc(b.precisionRangeText || 'Sin medir') + '</div></div>' +
        '<div class="rounded bg-slate-950/60 p-1.5 border border-slate-800"><div class="text-slate-500 uppercase text-[8px]">Recall RTU</div><div class="font-mono text-cyan-300">' + this._esc(b.recallRangeText || 'Sin medir') + '</div></div>' +
        '<div class="rounded bg-slate-950/60 p-1.5 border border-slate-800"><div class="text-slate-500 uppercase text-[8px]">F1 externo</div><div class="font-mono text-slate-200">' + this._esc(b.f1Pct != null ? b.f1Pct + '%' : 'Sin medir') + '</div></div>' +
      '</div>' +
      '<div class="mt-1.5 text-[9px] text-slate-500 leading-tight">' +
        'TP ' + this._esc(b.tp || 0) + ' · FP ' + this._esc(b.fp || 0) + ' · FN ' + this._esc(b.fn || 0) +
        ' · detección ' + this._esc(b.detectionRecallPct != null ? b.detectionRecallPct + '%' : 'Sin medir') +
        ' · clasificación ' + this._esc(b.classificationPrecisionPct != null ? b.classificationPrecisionPct + '%' : 'Sin medir') +
      '</div>' +
      (rows ? '<table class="w-full mt-1.5 text-[9px]"><thead><tr class="text-slate-500 uppercase"><th class="text-left">Clase</th><th>n</th><th>P</th><th>R</th></tr></thead><tbody>' + rows + '</tbody></table>' : '') +
      (views ? '<div class="mt-1.5 space-y-0.5 text-[9px] text-slate-400"><div class="uppercase text-slate-500">Calibración por vista</div>' + views + '</div>' : '') +
      '<div class="mt-1.5 text-[8px] text-slate-600 leading-tight">Métrica externa sobre azoteas nunca entrenadas. No sustituye ni se mezcla con mlAccuracyPct/overallAccuracyPct internos. Sin dinero, sin PM, sin tonelaje.</div>';

    const buildings = s.buildings || [];
    list.innerHTML = buildings.length
      ? buildings.slice(0, 12).map(x =>
          '<div class="rounded border border-slate-800 bg-slate-950/50 px-1.5 py-1 text-[9px]">' +
            '<div class="flex justify-between gap-2"><span class="truncate text-slate-300">' + this._esc(x.name || x.buildingId) + '</span>' +
            '<span class="' + (x.eligible ? 'text-emerald-400' : 'text-amber-400') + '">' + (x.eligible ? 'limpio' : 'contaminado') + '</span></div>' +
            '<div class="font-mono text-slate-500">' + this._esc(x.groundTruthCount || 0) + ' etiquetas · ' +
              this._esc(x.reviewCount || 0) + '/2 revisiones · ' + this._esc(x.snapshotCount || 0) + ' instantánea(s)' +
              (x.canary ? ' · canario' : '') + '</div>' +
          '</div>'
        ).join('')
      : '<div class="text-[9px] text-slate-500">Aún no hay azoteas bloqueadas. Abre un edificio etiquetado y usa «Bloquear holdout».</div>';
  }
};

document.addEventListener('DOMContentLoaded', () => {
  if (window.HVACVisualQA) HVACVisualQA.init();
});

window.HVACVisualQA = HVACVisualQA;
