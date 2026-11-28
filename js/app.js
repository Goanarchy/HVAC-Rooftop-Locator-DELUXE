/**
 * Controlador Principal de la Aplicación (HVAC Rooftop Units & Packages Locator)
 * Coordina la lista de edificios de Somerset, NJ, la visualización en mapa,
 * el panel de prospección comercial, el cálculo de cargas y la exportación de propuestas.
 */

const HVACApp = {
  allBuildings: [],
  currentBuilding: null,
  filteredBuildings: [],
  activeFilter: 'all',
  activeCardId: null,
  isFullScanning: false,
  _scanSeq: 0,
  _fullScanAbortController: null,
  _lastDrawerBuildingId: null,
  _unitActionLocks: new Set(),

  async init() {
    console.log("Iniciando HVAC Locator Tool con Capa Arquitectónica + Visión CV...");

    HVACMapManager.initMap("map");
    this.allBuildings = [...SOMERSET_BUILDINGS_DATABASE];
    this.filteredBuildings = [...this.allBuildings];

    this.renderGlobalStats();
    this.setupEventListeners();

    // Sincronizar llaves guardadas en navegador y cargar capas/auditorías en paralelo
    const storedKeys = this.getStoredAiKeys();
    const storedSupport = this.getStoredSupportKeys();
    const storedMapsKey = this.getStoredMapsKey();
    const storedMapillaryKey = this.getStoredMapillaryKey();
    const hasAnyStoredKey = (
      Object.values(storedKeys).some(Boolean)
      || Boolean(storedSupport.moondream || storedSupport.roboflow || storedMapsKey || storedMapillaryKey)
    );
    const syncKeysPromise = hasAnyStoredKey
      ? fetch('/api/sync-ai-keys', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            ...storedKeys,
            moondream: storedSupport.moondream,
            roboflow: storedSupport.roboflow,
            roboflow_model: storedSupport.roboflowModel,
            mapillary: storedMapillaryKey,
            maps: storedMapsKey
          })
        }).catch(() => {})
      : Promise.resolve();

    const [archData, auditsData] = await Promise.all([
      this._fetchArchitecturalData(),
      this._fetchSavedAuditsData(),
      this.loadZonesLayer(),
      syncKeysPromise.then(() => this.refreshActiveLearningStats())
    ]);

    if (archData) {
      this._mergeArchitecturalBuildings(archData);
    }
    if (auditsData) {
      this._mergeSavedAudits(auditsData);
    }

    // Única renderización inicial de filtros, lista y capa de edificios
    this.applyFilters();
    this.renderGlobalStats();
    this.updateGeminiButtonLabel();

    // Seleccionar primer inmueble destacado por defecto (sin animación de brinco inicial)
    if (this.filteredBuildings.length > 0) {
      const target = this.filteredBuildings.find(b => b.id === 'somerset-pierce-270') || this.filteredBuildings[0];
      this.selectBuilding(target.id, false, { immediate: true });
    }

    // Abrir Wizard de inicio la primera vez que el usuario abre la herramienta
    if (!localStorage.getItem('hvac_wizard_done')) {
      this.openWizardModal();
    }
  },

  async _fetchSavedAuditsData() {
    try {
      const resp = await fetch('/api/saved-audits');
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const data = await resp.json();
      if (data.status !== 'success' || !data.audits) return null;
      return data.audits;
    } catch (e) {
      console.warn("No se pudieron cargar auditorías guardadas:", e);
      return null;
    }
  },

  _mergeSavedAudits(audits) {
    if (!audits) return;
    Object.values(audits).forEach(au => {
      const confirmed = (au.confirmedUnits || []).map(u => ({
        ...u,
        confirmed: true,
        _trainedCoords: u.coordinates ? { lat: u.coordinates.lat, lon: u.coordinates.lon } : null
      }));
      const pending = (au.pendingUnits || []).map(u => ({ ...u, confirmed: false }));
      const mergedUnits = [...confirmed, ...pending];

      let b = this.allBuildings.find(item => item.id === au.buildingId || (au.osm_id && item.osm_id && String(item.osm_id) === String(au.osm_id)));
      if (!b) {
        b = {
          id: au.buildingId,
          osm_id: au.osm_id || null,
          name: au.name || 'Inmueble Guardado',
          badge: au.badge || 'AUDITADO',
          category: 'commercial',
          industry: 'Comercial',
          address: au.address || 'Somerset Corridor',
          city: 'Somerset',
          state: 'NJ',
          zip: '08873',
          coordinates: au.coordinates || { lat: 40.5323, lon: -74.5286 },
          roofPolygon: au.roofPolygon || null,
          roofPartsPolygons: au.roofPartsPolygons || null,
          innerPolygons: au.innerPolygons || [],
          contact: au.contact || {},
          buildingMetrics: au.buildingMetrics || { totalSqFt: 25000, roofSqFt: 20000, roofMembrane: 'Cubierta Auditada' },
          hvacSummary: au.hvacSummary || { totalUnits: mergedUnits.length, totalTonnage: 0, estimatedPipelineValue: 0, annualMaintenanceContractEst: 0 },
          preAuditRTUs: mergedUnits
        };
        this.allBuildings.unshift(b);
      } else {
        if (mergedUnits.length > 0 || (au.confirmedUnits && au.confirmedUnits.length === 0 && au.auditStatus === 'saved')) {
          b.preAuditRTUs = mergedUnits;
        }
        if (au.contact) b.contact = { ...b.contact, ...au.contact };
        if (au.hvacSummary) b.hvacSummary = { ...b.hvacSummary, ...au.hvacSummary, pendingCVScan: false };
        if (au.roofPolygon) b.roofPolygon = au.roofPolygon;
        if (au.roofPartsPolygons) b.roofPartsPolygons = au.roofPartsPolygons;
      }
      b.trainingMarkers = au.trainingMarkers || [];
      b.imageTelemetry = au.imageTelemetry || null;
      if (au.evidenceSnapshot) b.evidenceSnapshot = au.evidenceSnapshot;
      if (au.isHoldout !== undefined) b.isHoldout = !!au.isHoldout;
      b.auditStatus = 'saved';
    });
  },

  async loadSavedAudits() {
    const audits = await this._fetchSavedAuditsData();
    if (!audits) return;
    this._mergeSavedAudits(audits);
    this.applyFilters();
    this.renderGlobalStats();
  },

  async loadZonesLayer() {
    try {
      const resp = await fetch('/api/zones');
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const data = await resp.json();
      if (data.status === 'success') {
        HVACMapManager.renderZonesOverlay(data);
        console.log(`Capa zonas cargada: ${data.parkingCount} parqueos, ${data.patioCount} patios/jardines.`);
      }
    } catch (e) {
      console.warn("No se pudo cargar /api/zones:", e);
    }
  },

  async refreshActiveLearningStats() {
    try {
      const resp = await fetch('/api/active-learn/stats');
      if (!resp.ok) return;
      const data = await resp.json();
      if (data.status === 'success') {
        this.activeStats = data;
        const trainCount = data.trainingSessionsCount || 0;
        const ev = data.selfEvolution || {};
        const aw = data.adaptiveWeights || {};

        const badge = document.getElementById('alStatsBadge');
        if (badge) {
          const bc = data.byClass || {};
          const auxCount = (bc.exhaust_fan || 0) + (bc.condenser || 0) + (bc.skylight || 0);
          badge.textContent = auxCount > 0
            ? `${trainCount} entrenamientos • ${data.positiveCount} RTUs • ${data.negativeCount} desc. (${auxCount} aux.)`
            : `${trainCount} entrenamientos • ${data.positiveCount}✅ • ${data.negativeCount}❌`;
        }

        const pill = document.getElementById('aiTrainingCounterPill');
        if (pill) {
          pill.innerHTML = `<span>🧠 Entrenado: ${trainCount}x</span><span class="text-cyan-300">• Gen v${ev.generation || 1} (${ev.estimatedAccuracyPct || 74}%)</span>`;
          pill.title = `Veces entrenado: ${trainCount} | Madurez: ${ev.maturityPct || 0}% | Cobertura Captcha: ${data.coveredBuildings || 0}/${data.totalBuildings || 1636} edificios | Bóveda: ${data.vaultPath || ''}`;
        }

        const capBadge = document.getElementById('captchaToolbarBadge');
        if (capBadge) {
          capBadge.textContent = trainCount > 0 ? `Entrenar IA (${trainCount})` : 'Entrenar IA';
        }

        const evoEl = document.getElementById('aiEvolutionDetails');
        if (evoEl) {
          const tm = data.trainedModelMeta || {};
          const mlLine = tm.trained
            ? `Modelo ML Supervisado: <strong>${tm.accuracyPct}%</strong> bal. • Rechazo Falsos Pos.: <strong>${tm.negRejectionPct}%</strong> (${tm.posSamples}+/${tm.negSamples}- → ${tm.augmentedTotal} parches${tm.hardNegCount ? ` · ${tm.hardNegCount} neg. duros 2.5×` : ''}${tm.optimalThreshold ? ` · τ=${Number(tm.optimalThreshold).toFixed(2)}` : ''})<br>`
            : '';
          evoEl.innerHTML = `
            Gen v${ev.generation || 1} • Madurez: <strong>${ev.maturityPct || 0}%</strong> • Precisión est.: <strong>${ev.estimatedAccuracyPct || 74}%</strong> • Sesiones: <strong>${trainCount}</strong><br>
            ${mlLine}
            Pesos adaptativos → Fans×${aw.fan_weight || 1.0} | Sombra×${aw.shadow_weight || 1.0} | Similitud×${aw.al_similarity_gain || 1.0} | Umbral:${aw.score_threshold_offset >= 0 ? '+' : ''}${aw.score_threshold_offset || 0}<br>
            <span class="text-slate-400">Bóveda persistente: ${data.vaultPath || 'Local + Perfil Usuario'}</span>
          `;
        }

        this.renderLiveApiTelemetry();
        const barWrap = document.getElementById('continuousHitRateMount');
        if (barWrap) barWrap.innerHTML = this._renderContinuousHitRateHTML();
        this.updateGeminiButtonLabel();
      }
    } catch (e) {}
  },

  _renderContinuousHitRateHTML() {
    const st = this.activeStats || {};
    const rm = st.recognitionMetrics || {};
    const ev = st.selfEvolution || {};
    const overall = Number(rm.overallAccuracyPct ?? ev.estimatedAccuracyPct ?? 74.0);
    const baseline = Number(rm.baselinePct ?? 62.0);
    const delta = Number(rm.improvementDeltaPct ?? Math.max(0, overall - baseline)).toFixed(1);
    const mlAcc = Number(rm.mlAccuracyPct ?? overall);
    const capHit = Number(rm.captchaHitRatePct ?? overall);
    const fieldHit = rm.fieldHitRatePct;
    const negRej = Number(rm.negRejectionPct ?? 80.0);
    const sess = st.trainingSessionsCount || 0;
    const barW = Math.max(12, Math.min(100, Math.round(overall)));
    const ho = rm.holdout || {};
    const hoCnt = Number(ho.count || 0);
    const hoBm = ho.lastBenchmark || null;
    const hoIsQa = Boolean(hoBm && Array.isArray(hoBm.perBuilding) && hoBm.perBuilding.some(pb => String(pb.buildingId || '').startsWith('qa-')));
    const hoIsValid = Boolean(hoCnt > 0 && hoBm && hoBm.evaluatedBuildings > 0 && hoBm.isValid !== false && !hoIsQa);
    const hoRow = `
      <div class="pt-1 border-t border-slate-800/80 flex items-center justify-between gap-1.5 flex-wrap text-[9.5px]">
        <span class="font-mono text-slate-300">
          ${hoIsValid
            ? `🎯 Holdout (${hoBm.evaluatedBuildings} edif.): <strong class="text-emerald-300">Recall ${hoBm.recallPct}%</strong> · <strong class="text-cyan-300">Prec ${hoBm.precisionPct}%</strong> · F1 ${hoBm.f1Pct}%`
            : `🎯 Censo Holdout: <strong class="text-amber-300">${hoCnt} edificio(s)</strong>${(hoBm && hoBm.evaluatedBuildings > 0) ? ' <span class="text-slate-500">(prueba interna QA, no válida)</span>' : ' (fuera de entrenamiento)'}`}
        </span>
        ${hoCnt > 0 ? `<button type="button" onclick="HVACApp.runHoldoutBenchmarkNow()" class="px-1.5 py-0.5 rounded bg-indigo-950/80 hover:bg-indigo-800/70 border border-indigo-500/40 text-indigo-200 font-bold text-[9px]">${this._isRunningHoldout ? '⏳ Evaluando...' : '🧪 Medir Recall'}</button>` : ''}
      </div>
    `;
    return `
      <div class="mt-2 bg-slate-900/95 border border-emerald-500/35 rounded-xl p-2.5 space-y-1.5">
        <div class="flex items-center justify-between gap-2">
          <span class="text-[10px] font-bold uppercase tracking-wider text-emerald-300">📈 Mejora Continua &amp; Hit Rate Real</span>
          <span class="text-xs font-extrabold font-mono text-white tabular-nums">${overall.toFixed(1)}% <span class="text-[10px] text-emerald-400">(+${delta}% vs v1)</span></span>
        </div>
        <div class="w-full h-2 bg-slate-800 rounded-full overflow-hidden border border-slate-700/70">
          <div class="h-full bg-gradient-to-r from-emerald-500 via-cyan-400 to-sky-400 transition-all duration-500" style="width: ${barW}%"></div>
        </div>
        <div class="flex items-center justify-between gap-1.5 flex-wrap text-[9.5px] font-mono text-slate-300">
          <span class="px-1.5 py-0.5 rounded bg-slate-950/90 border border-slate-800">ML OOF: <strong class="text-cyan-300">${mlAcc.toFixed(1)}%</strong></span>
          <span class="px-1.5 py-0.5 rounded bg-slate-950/90 border border-slate-800">Captcha Hit: <strong class="text-emerald-300">${capHit.toFixed(1)}%</strong></span>
          <span class="px-1.5 py-0.5 rounded bg-slate-950/90 border border-slate-800">Campo: <strong class="text-amber-300">${fieldHit != null ? fieldHit.toFixed(1) + '%' : `${sess} ses.`}</strong></span>
          <span class="px-1.5 py-0.5 rounded bg-slate-950/90 border border-slate-800">Rechazo F.P.: <strong class="text-teal-300">${negRej.toFixed(1)}%</strong></span>
        </div>
        ${hoRow}
      </div>
    `;
  },

  async toggleCurrentBuildingHoldout() {
    const b = this.currentBuilding;
    if (!b) return;
    const holdoutIds = ((this.activeStats && this.activeStats.recognitionMetrics && this.activeStats.recognitionMetrics.holdout && this.activeStats.recognitionMetrics.holdout.buildingIds) || []);
    const currentlyOn = !!b.isHoldout || holdoutIds.includes(b.id);
    const nextOn = !currentlyOn;
    const units = Array.isArray(b.preAuditRTUs) ? b.preAuditRTUs : [];
    const confirmed = units.filter(u => u.confirmed);
    const gt = confirmed.length > 0 ? confirmed : units;
    try {
      const resp = await fetch('/api/holdout/toggle', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          buildingId: b.id,
          osm_id: b.osm_id || null,
          name: b.name || '',
          coordinates: b.coordinates || null,
          roofPolygon: b.roofPolygon || null,
          roofPartsPolygons: b.roofPartsPolygons || null,
          innerPolygons: b.innerPolygons || [],
          groundTruthUnits: gt,
          isHoldout: nextOn
        })
      });
      const data = await resp.json();
      if (resp.ok && data.status === 'success') {
        b.isHoldout = !!data.isHoldout;
        await this.refreshActiveLearningStats();
        if (this.currentBuilding === b) this.renderProspectDrawer(b);
        HVACMapManager._showToast(
          b.isHoldout
            ? `🔒 "${b.name}" fijado como Censo Holdout (${gt.length} RTUs patrón • aislado del entrenamiento).`
            : `🔓 "${b.name}" removido del Censo Holdout.`
        );
      }
    } catch (e) {
      HVACMapManager._showToast('⚠️ Error actualizando Censo Holdout.');
    }
  },

  async runHoldoutBenchmarkNow() {
    if (this._isRunningHoldout) return;
    this._isRunningHoldout = true;
    const mount = document.getElementById('continuousHitRateMount');
    if (mount) mount.innerHTML = this._renderContinuousHitRateHTML();
    try {
      HVACMapManager._showToast('🧪 Ejecutando evaluación real de Recall / Precision sobre Censo Holdout...');
      const resp = await fetch('/api/holdout/benchmark', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ maxBuildings: 10, useAi: false })
      });
      const data = await resp.json();
      await this.refreshActiveLearningStats();
      if (resp.ok && data.status === 'success' && data.evaluatedBuildings > 0) {
        HVACMapManager._showToast(`🎯 Holdout (${data.evaluatedBuildings} edif.): Recall ${data.recallPct}% • Precision ${data.precisionPct}% • F1 ${data.f1Pct}%`);
      } else {
        HVACMapManager._showToast(data.message || '⚠️ Registra al menos 1 edificio en Censo Holdout primero.');
      }
    } catch (e) {
      HVACMapManager._showToast('⚠️ Error evaluando Censo Holdout.');
    } finally {
      this._isRunningHoldout = false;
      const m2 = document.getElementById('continuousHitRateMount');
      if (m2) m2.innerHTML = this._renderContinuousHitRateHTML();
    }
  },

  renderLiveApiTelemetry() {
    const grid = document.getElementById('liveApiTelemetryGrid');
    if (!grid) return;
    const tel = (this.activeStats && this.activeStats.apiTelemetry) || null;
    if (!tel) {
      grid.innerHTML = `<div class="col-span-full text-slate-400">Sin telemetría aún — pulsa Verificar Ahora.</div>`;
      return;
    }
    const labels = {
      gemini: '1. Gemini Vision',
      groq: '2. Groq Vision',
      openrouter: '3. OpenRouter',
      mistral: '4. Mistral AI',
      moondream: '6. Moondream',
      roboflow: '7. Roboflow CV',
      mapillary: '5. Mapillary HD',
      usgs_lidar: '📐 USGS LiDAR 3D',
      njogis_mod4: '🏛️ NJ Catastro MOD-IV'
    };
    const order = ['gemini', 'groq', 'openrouter', 'mistral', 'moondream', 'roboflow', 'mapillary', 'usgs_lidar', 'njogis_mod4'];
    grid.innerHTML = order.filter(k => tel[k]).map(k => {
      const t = tel[k];
      const st = t.status;
      const badgeCls = st === 'active'
        ? 'border-emerald-700/50 bg-emerald-950/35 text-emerald-300'
        : ((st === 'quota_429' || st === 'billing_402' || st === 'cooldown' || st === 'degraded')
          ? 'border-amber-700/50 bg-amber-950/35 text-amber-300'
          : (st === 'error'
            ? 'border-red-700/50 bg-red-950/35 text-red-300'
            : 'border-slate-800 bg-slate-900/70 text-slate-400'));
      const icon = st === 'active' ? '✅' : ((st === 'quota_429' || st === 'billing_402' || st === 'cooldown' || st === 'degraded') ? '⚠️' : (st === 'error' ? '❌' : '⚪'));
      const latTxt = t.latencyMs ? `${t.latencyMs}ms` : '';
      const voteTxt = (t.rightVotes || t.wrongVotes) ? ` • ${t.rightVotes}✓/${t.wrongVotes}✕` : '';
      const modTxt = t.preferredModel ? `<div class="text-[9px] text-cyan-300/90 font-mono truncate">${t.preferredModel}${latTxt ? ' · ' + latTxt : ''}${voteTxt}</div>` : '';
      const actionLink = (k === 'mapillary' && st === 'unconfigured')
        ? `<button type="button" onclick="const el=document.getElementById('mapillaryApiKeyInput'); if(el){el.scrollIntoView({behavior:'smooth',block:'center'}); el.focus();}" class="mt-0.5 text-[9px] text-cyan-300 underline font-semibold">Pegar Token $0 abajo ↓</button>`
        : '';
      return `
        <div class="rounded-lg border px-2 py-1.5 ${badgeCls}">
          <div class="flex items-center justify-between gap-1">
            <span class="font-bold truncate">${icon} ${labels[k] || k}</span>
            ${t.keyMask ? `<span class="font-mono text-[9px] px-1 rounded bg-slate-950/80 text-slate-300 shrink-0">${t.keyMask}</span>` : ''}
          </div>
          <div class="text-[9px] opacity-90 truncate">${t.statusText || ''}</div>
          ${modTxt}
          ${actionLink}
        </div>
      `;
    }).join('');
  },

  async verifyLiveApisNow() {
    const grid = document.getElementById('liveApiTelemetryGrid');
    if (grid) grid.innerHTML = `<div class="col-span-full text-cyan-300 font-semibold">⏳ Ejecutando prueba real en vivo contra las APIs del servidor...</div>`;
    await this.optimizeAllAiApis(false);
    await this.refreshActiveLearningStats();
    this.openGeminiModal();
  },

  async importAiMemoryFile(inputEl) {
    const file = inputEl && inputEl.files && inputEl.files[0];
    if (!file) return;
    try {
      const txt = await file.text();
      const parsed = JSON.parse(txt);
      const resp = await fetch('/api/memory/import', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(parsed)
      });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const data = await resp.json();
      if (data.status === 'success') {
        await Promise.all([this.refreshActiveLearningStats(), this.loadSavedAudits()]);
        if (window.HVACCaptchaTrainer) await window.HVACCaptchaTrainer.refreshStats();
        HVACMapManager._showToast(`📥 Respaldo IA restaurado (${data.trainingSessionsCount} entrenamientos, ${data.positiveCount} RTUs).`);
      } else {
        HVACMapManager._showToast(`⚠️ Archivo de respaldo IA inválido${data.message ? `: ${data.message}` : '.'}`);
      }
    } catch (e) {
      HVACMapManager._showToast("⚠️ No se pudo importar el archivo JSON de memoria IA.");
    } finally {
      inputEl.value = '';
    }
  },

  async _fetchArchitecturalData() {
    try {
      const resp = await fetch('/api/buildings?min_area=0');
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const data = await resp.json();
      if (data.status !== 'success' || !data.buildings) return null;
      return data.buildings;
    } catch (e) {
      console.warn("No se pudo cargar /api/buildings:", e);
      return null;
    }
  },

  _mergeArchitecturalBuildings(osmList) {
    if (!Array.isArray(osmList)) return;
    const usedOsmIds = new Set();

    // Vincular polígonos arquitectónicos exactos a los inmuebles curados de Somerset
    this.allBuildings.forEach(cur => {
      if (!cur.coordinates) return;
      let best = null;
      let bestDist = 65;
      osmList.forEach(ob => {
        const dLat = (ob.center[0] - cur.coordinates.lat) * 111132.0;
        const dLon = (ob.center[1] - cur.coordinates.lon) * 84600.0;
        const dist = Math.hypot(dLat, dLon);
        if (dist < bestDist) {
          bestDist = dist;
          best = ob;
        }
      });
      if (best) {
        cur.osm_id = best.osm_id;
        cur.roofPolygon = best.polygon;
        cur.innerPolygons = best.inner_polygons || [];
        cur.coordinates = { lat: best.center[0], lon: best.center[1] };
        cur.buildingMetrics = cur.buildingMetrics || {};
        cur.buildingMetrics.roofSqFt = best.area_sqft;
        usedOsmIds.add(String(best.osm_id));
      }
    });

    const badgeMap = {
      industrial: "Zona Industrial / Bodega",
      school: "Colegio / Institución",
      church: "Iglesia / Templo",
      hall: "Salón / Centro Cívico",
      retail: "Comercial / Retail",
      office: "Oficinas / Corporativo",
      medical_hospitality: "Salud / Hotelería",
      commercial: "Inmueble Comercial"
    };

    const existingIds = new Set(this.allBuildings.map(b => b.id));

    // Incorporar TODOS los edificios reales de Somerset para hacerlos revisables
    osmList.forEach(ob => {
      const osmIdStr = String(ob.osm_id);
      const targetId = `osm-${ob.osm_id}`;
      if (usedOsmIds.has(osmIdStr) || existingIds.has(targetId)) return;
      const estUnits = Math.max(1, Math.round((ob.area_sqft || 10000) / 11000));
      const estTons = estUnits * 15;
      existingIds.add(targetId);
      this.allBuildings.push({
        id: targetId,
        osm_id: ob.osm_id,
        name: ob.name,
        industry: badgeMap[ob.category] || "Comercial",
        category: ob.category,
        badge: badgeMap[ob.category] || "Comercial",
        address: ob.address || "Somerset Corridor",
        city: "Somerset",
        state: "NJ",
        zip: "08873",
        county: "Somerset County",
        coordinates: { lat: ob.center[0], lon: ob.center[1] },
        zoom: 20,
        roofPolygon: ob.polygon,
        innerPolygons: ob.inner_polygons || [],
        auditStatus: 'unreviewed',
        rejectedSpots: [],
        contact: {
          phone: ob.phone || "Pendiente de escaneo completo",
          altPhone: "N/D",
          email: ob.email || "Pendiente de escaneo completo",
          website: ob.website || "",
          propertyManager: "Administrador de Planta / Facilities",
          decisionMakerTitle: "Director de Operaciones & Mantenimiento",
          leasingCompany: badgeMap[ob.category] || "Propietario Comercial",
          sources: ob.phone || ob.website || ob.email ? ["OSM"] : []
        },
        buildingMetrics: {
          yearBuilt: 2002,
          totalSqFt: Math.round((ob.area_sqft || 0) * 1.15),
          roofSqFt: ob.area_sqft || 0,
          roofMembrane: "Cubierta Comercial Identificada",
          stories: 1
        },
        hvacSummary: {
          totalUnits: estUnits,
          totalTonnage: estTons,
          estimatedPipelineValue: estTons * 2100,
          annualMaintenanceContractEst: estTons * 75,
          pendingCVScan: true
        },
        preAuditRTUs: []
      });
    });
    console.log(`Capa arquitectónica cargada: ${this.allBuildings.length} edificios revisables en Somerset, NJ.`);
  },

  async loadArchitecturalLayer() {
    const osmList = await this._fetchArchitecturalData();
    if (!osmList) return;
    this._mergeArchitecturalBuildings(osmList);
    this.applyFilters();
    this.renderGlobalStats();
  },

  /**
   * Renderiza las estadísticas globales en la cabecera
   */
  renderGlobalStats() {
    const list = this.allBuildings.length > 0 ? this.allBuildings : SOMERSET_BUILDINGS_DATABASE;
    let totalRTUs = 0;
    let totalTonnage = 0;
    let totalPipeline = 0;
    list.forEach(b => {
      if (b.preAuditRTUs && b.preAuditRTUs.length > 0) {
        totalRTUs += b.preAuditRTUs.length;
        b.preAuditRTUs.forEach(u => {
          totalTonnage += u.estimatedTonnage || 0;
          totalPipeline += u.estReplacementCost || 0;
        });
      } else if (b.hvacSummary) {
        totalRTUs += b.hvacSummary.totalUnits || 0;
        totalTonnage += b.hvacSummary.totalTonnage || 0;
        totalPipeline += b.hvacSummary.estimatedPipelineValue || 0;
      }
    });
    const statsContainer = document.getElementById("headerStatsBar");
    if (!statsContainer) return;

    statsContainer.innerHTML = `
      <div class="flex items-center gap-4 text-xs whitespace-nowrap">
        <div class="flex items-center gap-1.5">
          <span class="text-slate-400">Edificios:</span>
          <span class="font-bold text-white font-mono bg-slate-800 px-2 py-0.5 rounded border border-slate-700">${list.length}</span>
        </div>
        <div class="flex items-center gap-1.5">
          <span class="text-slate-400">RTUs:</span>
          <span class="font-bold text-emerald-400 font-mono bg-emerald-950/40 px-2 py-0.5 rounded border border-emerald-800/40">${totalRTUs}</span>
        </div>
        <div class="flex items-center gap-1.5">
          <span class="text-slate-400">Capacidad:</span>
          <span class="font-bold text-cyan-400 font-mono bg-cyan-950/40 px-2 py-0.5 rounded border border-cyan-800/40">${Math.round(totalTonnage).toLocaleString()} TR</span>
        </div>
        <div class="flex items-center gap-1.5 hidden xl:flex">
          <span class="text-slate-400">Pipeline:</span>
          <span class="font-bold text-emerald-400 font-mono">$${(totalPipeline / 1000).toFixed(0)}k</span>
        </div>
      </div>
    `;
  },

  /**
   * Renderiza las tarjetas de edificios en la barra lateral izquierda usando DocumentFragment
   * y preservando scrollTop para evitar brincos al refrescar estados.
   */
  renderBuildingsList() {
    const listEl = document.getElementById("buildingsList");
    if (!listEl) return;

    const prevScrollTop = listEl.scrollTop;

    if (this.filteredBuildings.length === 0) {
      listEl.innerHTML = `
        <div class="p-8 text-center text-slate-500 text-xs">
          No se encontraron inmuebles comerciales con los filtros aplicados.
        </div>
      `;
      this.activeCardId = null;
      return;
    }

    const frag = document.createDocumentFragment();
    const limit = this.showAllBuildings ? this.filteredBuildings.length : 150;
    const visibleSlice = this.filteredBuildings.slice(0, limit);
    const activeId = this.currentBuilding ? this.currentBuilding.id : null;
    this.activeCardId = activeId;

    visibleSlice.forEach(b => {
      const card = document.createElement("div");
      card.className = `building-card ${activeId === b.id ? 'active' : ''}`;
      card.id = `card-${b.id}`;

      const allRTUs = b.preAuditRTUs || [];
      const confCount = allRTUs.filter(u => !!u.confirmed).length;
      const unitCount = (allRTUs.length > 0) ? allRTUs.length : (b.hvacSummary ? (b.hvacSummary.totalUnits || 0) : 0);
      const isSaved = b.auditStatus === 'saved';
      const isScanned = isSaved || b.auditStatus === 'scanned' || (allRTUs.length > 0 && b.hvacSummary && !b.hvacSummary.pendingCVScan);
      const tonVal = b.hvacSummary ? (b.hvacSummary.totalTonnage || 0) : 0;
      const roofFt = b.buildingMetrics && b.buildingMetrics.roofSqFt ? b.buildingMetrics.roofSqFt.toLocaleString() : 'N/D';

      const statusLabel = isSaved ? `💾 Guardado (${confCount}✓)` : (isScanned ? '🔍 Escaneado' : '🆕 Sin Revisar');
      const statusCls = isSaved ? 'text-emerald-400' : (isScanned ? 'text-cyan-400' : 'text-amber-400');

      card.innerHTML = `
        <div class="flex items-start justify-between gap-2">
          <h4 class="font-bold text-sm text-white leading-tight">${b.name || 'Inmueble'}</h4>
          <span class="text-[10px] font-semibold px-2 py-0.5 rounded bg-slate-800 text-slate-300 border border-slate-700 whitespace-nowrap">${b.badge || 'Comercial'}</span>
        </div>
        <p class="text-xs text-slate-400 mt-1">${b.address || 'Somerset Corridor'}, Somerset NJ</p>
        
        <div class="grid grid-cols-3 gap-2 mt-3 pt-2.5 border-t border-slate-800/80 text-[11px]">
          <div>
            <span class="text-slate-500 block text-[9px] uppercase">${isScanned ? 'Auditadas CV' : 'Techo (sq ft)'}</span>
            <span class="font-mono tabular-nums font-bold text-slate-200">${isScanned ? `${unitCount} RTUs` : roofFt}</span>
          </div>
          <div>
            <span class="text-slate-500 block text-[9px] uppercase">Capacidad</span>
            <span class="font-mono tabular-nums font-bold text-emerald-400">${tonVal} TR</span>
          </div>
          <div>
            <span class="text-slate-500 block text-[9px] uppercase">Estado</span>
            <span class="font-mono tabular-nums font-bold ${statusCls}">${statusLabel}</span>
          </div>
        </div>
      `;

      card.onclick = () => this.selectBuilding(b.id);
      frag.appendChild(card);
    });

    if (!this.showAllBuildings && this.filteredBuildings.length > limit) {
      const moreBtn = document.createElement("button");
      moreBtn.className = "w-full mt-2 py-2 px-3 rounded-xl bg-slate-800 hover:bg-slate-700 text-cyan-300 text-xs font-bold border border-slate-700 transition-colors";
      moreBtn.textContent = `Mostrar todos los edificios (${this.filteredBuildings.length})`;
      moreBtn.onclick = () => {
        this.showAllBuildings = true;
        this.renderBuildingsList();
      };
      frag.appendChild(moreBtn);
    }

    listEl.innerHTML = "";
    listEl.appendChild(frag);
    listEl.scrollTop = prevScrollTop;
  },

  _abortActiveScan() {
    this._scanSeq += 1;
    if (this._fullScanAbortController) {
      try { this._fullScanAbortController.abort(); } catch (e) {}
      this._fullScanAbortController = null;
    }
    if (window.HVACMapManager) {
      HVACMapManager.abortActiveScan();
    }
    if (this.currentBuilding) {
      this.currentBuilding._isLookingUpContact = false;
    }
    this.isFullScanning = false;
    const isoBtn = document.getElementById("btnIsolatedScan");
    const isoLbl = document.getElementById("btnIsolatedScanLabel");
    if (isoBtn) isoBtn.classList.remove("scanning");
    if (isoLbl) isoLbl.textContent = "ESCANEAR EDIFICIO";
  },

  /**
   * Selecciona un inmueble, enfoca el mapa SIN disparar escaneo involuntario salvo que se pulse el botón Escanear
   */
  selectBuilding(buildingId, triggerScan = false, focusOptions = {}) {
    const building = this.allBuildings.find(b => b.id === buildingId);
    if (!building) return;

    if (!this.currentBuilding || this.currentBuilding.id !== buildingId) {
      this._abortActiveScan();
    }

    this.currentBuilding = building;

    if (this.activeCardId && this.activeCardId !== buildingId) {
      const prevCard = document.getElementById(`card-${this.activeCardId}`);
      if (prevCard) prevCard.classList.remove("active");
    }
    this.activeCardId = buildingId;
    const activeCard = document.getElementById(`card-${buildingId}`);
    if (activeCard) activeCard.classList.add("active");

    this.renderProspectDrawer(building);
    HVACMapManager.focusBuilding(building, false, focusOptions);

    if (triggerScan) {
      this.runFullBuildingScan(building);
    } else if (building.auditStatus === 'saved') {
      HVACMapManager._showToast(`💾 Auditoría guardada: ${building.name}. Pulsa ESCANEAR EDIFICIO si deseas re-analizar.`);
    } else if (buildingId !== 'somerset-pierce-270') {
      HVACMapManager._showToast(`🏢 ${building.name} seleccionado. Pulsa "🔍 ESCANEAR EDIFICIO" para analizarlo.`);
    }
  },

  findNearestBuilding(lat, lon, maxDistMeters = 42.0, areaMaxDistMeters = 35.0) {
    let best = null;
    let bestDist = Infinity;
    const lonScale = Math.cos(lat * Math.PI / 180) * 111320.0;
    this.allBuildings.forEach(b => {
      if (!b || !b.coordinates) return;
      const dLat = (b.coordinates.lat - lat) * 111132.0;
      const dLon = (b.coordinates.lon - lon) * lonScale;
      const d = Math.hypot(dLat, dLon);
      const limit = String(b.id || '').startsWith('area-') ? areaMaxDistMeters : maxDistMeters;
      if (d < limit && d < bestDist) {
        bestDist = d;
        best = b;
      }
    });
    return best;
  },

  syncDynamicBuilding(dynamicBuilding) {
    if (!dynamicBuilding) return null;
    const coords = dynamicBuilding.coordinates;
    let existing = this.allBuildings.find(item => item.id === dynamicBuilding.id);
    if (!existing && coords) {
      existing = this.findNearestBuilding(coords.lat, coords.lon, 35.0, 35.0);
    }
    if (existing && String(existing.id || '').startsWith('area-')) {
      const preservedName = (existing.name && !existing.name.startsWith('Área Seleccionada')) ? existing.name : dynamicBuilding.name;
      Object.assign(existing, dynamicBuilding, { id: existing.id, name: preservedName });
      dynamicBuilding = existing;
      HVACMapManager.activeBuilding = dynamicBuilding;
    } else if (!existing) {
      this.allBuildings.unshift(dynamicBuilding);
      this.applyFilters(null, { skipOverlay: true });
    }
    this.currentBuilding = dynamicBuilding;
    this.activeCardId = dynamicBuilding.id;
    this.renderProspectDrawer(dynamicBuilding);
    this.renderBuildingsList();
    this.renderGlobalStats();
    return dynamicBuilding;
  },

  /**
   * Selecciona cualquier área/edificio libre al hacer clic en el mapa sin iniciar escaneo automático inesperado
   */
  async selectAreaOnMap(lat, lon) {
    const best = this.findNearestBuilding(lat, lon, 42.0, 35.0);
    if (best) {
      this.selectBuilding(best.id, false);
      return;
    }

    const customId = `area-${lat.toFixed(5)}-${lon.toFixed(5)}`;
    const newB = {
      id: customId,
      osm_id: null,
      name: `Área Seleccionada (${lat.toFixed(5)}, ${lon.toFixed(5)})`,
      badge: "ÁREA AUDITABLE",
      category: "commercial",
      industry: "Comercial / En Revisión",
      address: `Coordenadas ${lat.toFixed(5)}, ${lon.toFixed(5)}`,
      city: "Somerset",
      state: "NJ",
      zip: "08873",
      coordinates: { lat, lon },
      auditStatus: 'unreviewed',
      rejectedSpots: [],
      contact: {
        phone: "Pendiente de escaneo",
        altPhone: "N/D",
        email: "Pendiente de escaneo",
        website: "",
        propertyManager: "Administrador / Dueño (Por consultar)",
        decisionMakerTitle: "Operaciones / Mantenimiento",
        leasingCompany: "Propiedad Identificada en Mapa",
        sources: []
      },
      buildingMetrics: { yearBuilt: 2005, totalSqFt: 25000, roofSqFt: 22000, roofMembrane: "Por delimitar" },
      hvacSummary: { totalUnits: 0, totalTonnage: 0, estimatedPipelineValue: 0, annualMaintenanceContractEst: 0, pendingCVScan: true },
      preAuditRTUs: [],
      trainingMarkers: []
    };
    this.allBuildings.unshift(newB);
    this.applyFilters(null, { skipOverlay: true });
    this.selectBuilding(customId, false);
  },

  async awaitPendingLookup(b, timeoutMs = 9000) {
    if (!b || !b._lookupPromise) return null;
    try {
      let timedOut = false;
      const timerP = new Promise(resolve => setTimeout(() => { timedOut = true; resolve('__timeout__'); }, timeoutMs));
      const res = await Promise.race([b._lookupPromise, timerP]);
      if (timedOut) {
        b.contact = b.contact || {};
        b.contact.fieldProvenance = b.contact.fieldProvenance || {};
        b.contact.fieldProvenance._lookupTimeout = {
          status: 'timeout',
          source: 'Lookup Async',
          fetchedAtIso: new Date().toISOString(),
          attempts: [{ source: 'lookup-business', url: '/api/lookup-business', reason: `timeout > ${timeoutMs}ms`, at: new Date().toISOString() }]
        };
      }
      return res === '__timeout__' ? null : res;
    } catch (_) {
      return null;
    }
  },

  _applyLookupInfoToBuilding(b, bizRes) {
    if (!b) return;
    b._isLookingUpContact = false;
    if (bizRes && bizRes.status === 'success' && bizRes.info) {
      const info = bizRes.info;
      const fp = info.fieldProvenance || {};
      const notFoundTxt = (fk) => {
        const e = fp[fk];
        if (e && e.lastReason) return e.lastReason;
        if (e && Array.isArray(e.attempts) && e.attempts.length) {
          return `No encontrado tras ${e.attempts.length} fuentes`;
        }
        return "No listado públicamente";
      };
      const isGenericName = !b.name || b.name.startsWith("Edificio") || b.name.startsWith("Área Seleccionada") || b.name.startsWith("Inmueble");
      if (info.name && isGenericName && !info.multiTenantNeedsReview) b.name = info.name;
      if (info.address && (!b.address || b.address.startsWith("Somerset Corridor") || b.address.startsWith("Coordenadas"))) {
        b.address = info.address;
      }
      if (info.city) b.city = info.city;
      if (info.zip) b.zip = info.zip;

      b.contact = b.contact || {};
      const isPlaceholderPhone = !b.contact.phone || b.contact.phone.includes("Pendiente") || b.contact.phone.includes("Buscando") || b.contact.phone.includes("Directorio Somerset") || b.contact.phone.includes("Consultar") || b.contact.phone.includes("No listado") || b.contact.phone.includes("No encontrado");
      const isPlaceholderEmail = !b.contact.email || b.contact.email.includes("Pendiente") || b.contact.email.includes("Buscando") || b.contact.email.includes("somerset-commercial.org") || b.contact.email.includes("audit-prospect") || b.contact.email.includes("No listado") || b.contact.email.includes("No encontrado");
      const isPlaceholderWeb = !b.contact.website || b.contact.website.includes("franklintwpnj.org");

      if (info.phone && (isPlaceholderPhone || String(info.phone).startsWith('+'))) b.contact.phone = info.phone;
      else if (isPlaceholderPhone && !info.phone) b.contact.phone = notFoundTxt('phone');
      if (info.altPhone) b.contact.altPhone = info.altPhone;

      if (info.email && isPlaceholderEmail) b.contact.email = info.email;
      else if (isPlaceholderEmail && !info.email) b.contact.email = notFoundTxt('email');

      if (info.website && (isPlaceholderWeb || info.multiTenantNeedsReview)) b.contact.website = info.website;
      if (info.operator) b.contact.leasingCompany = info.operator;
      if (info.ownerName) b.contact.propertyManager = info.ownerName;
      b.contact.primaryTenant = (info.primaryTenant !== undefined ? info.primaryTenant : null);
      b.contact.multiTenantNeedsReview = !!info.multiTenantNeedsReview;
      if (Array.isArray(info.tenants)) b.contact.tenants = info.tenants;
      if (Array.isArray(info.tenantCandidates)) b.contact.tenantCandidates = info.tenantCandidates;
      if (info.streetSignage && info.streetSignage.length > 0) b.contact.streetSignage = info.streetSignage;
      if (info.streetPhotosCount !== undefined) b.contact.streetPhotosCount = info.streetPhotosCount;
      if (info.streetPreviewUrls && info.streetPreviewUrls.length > 0) b.contact.streetPreviewUrls = info.streetPreviewUrls;
      if (info.openingHours) b.contact.openingHours = info.openingHours;
      if (info.googleMapsUrl) b.contact.googleMapsUrl = info.googleMapsUrl;
      if (info.linkedinSearchUrl) b.contact.linkedinSearchUrl = info.linkedinSearchUrl;
      if (info.linkedinCompanyUrl) b.contact.linkedinCompanyUrl = info.linkedinCompanyUrl;
      if (info.parcel) b.contact.parcel = info.parcel;
      if (info.decisionMakers && info.decisionMakers.length > 0) b.contact.decisionMakers = info.decisionMakers;
      if (info.emailProvider) b.contact.emailProvider = info.emailProvider;
      if (info.secCorporate && Object.keys(info.secCorporate).length > 0) b.contact.secCorporate = info.secCorporate;
      if (info.buildingPhotos && info.buildingPhotos.length > 0) b.contact.buildingPhotos = info.buildingPhotos;
      if (info.fieldProvenance) b.contact.fieldProvenance = info.fieldProvenance;
      if (Array.isArray(info.conflictSources)) b.contact.conflictSources = info.conflictSources;
      if (info.contactVerification) b.contact.contactVerification = info.contactVerification;
      if (Array.isArray(info.licenseMatrix)) b.contact.licenseMatrix = info.licenseMatrix;
      if (info.sources && info.sources.length > 0) b.contact.sources = info.sources;
    }
    if (this.currentBuilding === b) {
      this.renderProspectDrawer(b);
    }
    this.renderBuildingsList();
  },

  /**
   * Botón único de Escaneo Completo: escanea azotea en Z21 inmediatamente y enriquece contacto en paralelo sin bloquear el mapa
   */
  async runFullBuildingScan(targetBuilding = null, checkPan = false) {
    if (!targetBuilding && checkPan && HVACMapManager.map) {
      const center = HVACMapManager.map.getCenter();
      const cur = this.currentBuilding;
      if (!cur || !cur.coordinates) {
        await this.selectAreaOnMap(center.lat, center.lng);
      } else {
        const dLat = (center.lat - cur.coordinates.lat) * 111132.0;
        const dLon = (center.lng - cur.coordinates.lon) * 84600.0;
        if (Math.hypot(dLat, dLon) > 55.0) {
          await this.selectAreaOnMap(center.lat, center.lng);
        }
      }
    }

    this._abortActiveScan();
    const scanSeq = ++this._scanSeq;
    const controller = new AbortController();
    this._fullScanAbortController = controller;

    let b = targetBuilding || this.currentBuilding;
    const mapCenter = HVACMapManager.map ? HVACMapManager.map.getCenter() : { lat: 40.532334, lng: -74.528674 };
    const scanLat = (b && b.coordinates) ? b.coordinates.lat : mapCenter.lat;
    const scanLon = (b && b.coordinates) ? b.coordinates.lon : mapCenter.lng;

    this.isFullScanning = true;
    if (b) b._isLookingUpContact = true;
    const isoBtn = document.getElementById("btnIsolatedScan");
    const isoLbl = document.getElementById("btnIsolatedScanLabel");
    if (isoBtn) isoBtn.classList.add("scanning");
    if (isoLbl) isoLbl.textContent = "ESCANEANDO...";
    if (b) this.renderProspectDrawer(b);

    let pendingBizRes = null;
    let lookupFinished = false;

    try {
      const keys = this.getStoredAiKeys();
      const mapsKey = this.getStoredMapsKey();
      const mapillaryKey = this.getStoredMapillaryKey();
      const activeAiCnt = Object.values(keys).filter(Boolean).length;
      HVACMapManager._showToast(
        activeAiCnt >= 2
          ? `🔍 Escaneo Rápido + Consenso (${activeAiCnt} IAs) + Rótulos Calle + Dueño...`
          : "🔍 Escaneo Completo: leyendo fachada callejera, propietario y azotea aislada Z21..."
      );

      const lookupHeaders = {};
      if (keys.gemini) lookupHeaders['X-Gemini-Key'] = keys.gemini;
      if (keys.groq) lookupHeaders['X-Groq-Key'] = keys.groq;
      if (keys.openrouter) lookupHeaders['X-OpenRouter-Key'] = keys.openrouter;
      if (keys.mistral) lookupHeaders['X-Mistral-Key'] = keys.mistral;
      if (mapillaryKey) lookupHeaders['X-Mapillary-Key'] = mapillaryKey;
      if (mapsKey) lookupHeaders['X-Maps-Key'] = mapsKey;

      const osmParam = (b && b.osm_id) ? `&osm_id=${encodeURIComponent(b.osm_id)}` : '';
      const nameParam = (b && b.name) ? `&name=${encodeURIComponent(b.name)}` : '';

      // Búsqueda de contacto no bloqueante: actualiza el drawer apenas resuelva y permite esperar al guardar/PDF
      const lookupPromise = fetch(`/api/lookup-business?lat=${scanLat}&lon=${scanLon}${osmParam}${nameParam}`, {
        headers: lookupHeaders,
        signal: controller.signal
      })
        .then(r => (r.ok ? r.json() : null))
        .catch(() => null)
        .then(bizRes => {
          lookupFinished = true;
          if (scanSeq !== this._scanSeq || controller.signal.aborted) return null;
          if (!b) {
            pendingBizRes = bizRes;
            return bizRes;
          }
          this._applyLookupInfoToBuilding(b, bizRes);
          return bizRes;
        });
      if (b) b._lookupPromise = lookupPromise;
      this._lastLookupPromise = lookupPromise;
      void lookupPromise;

      // Escaneo visual de azotea: renderiza círculos RTU inmediatamente sin esperar al lookup
      const scanRes = await HVACMapManager.runDetectionScan(b, {
        signal: controller.signal,
        skipInternalLookup: true
      });

      if (scanSeq !== this._scanSeq || controller.signal.aborted) return;

      if (!b) {
        b = HVACMapManager.activeBuilding || this.currentBuilding;
        if (b) {
          b = this.syncDynamicBuilding(b);
          if (lookupFinished) {
            this._applyLookupInfoToBuilding(b, pendingBizRes);
            pendingBizRes = null;
          } else {
            b._isLookingUpContact = true;
          }
        }
      }

      if (b && scanRes) {
        if (scanRes.buildingInfo && !b.osm_id && scanRes.buildingInfo.osm_id) {
          b.osm_id = scanRes.buildingInfo.osm_id;
        }
        if (Array.isArray(scanRes.roofPartsPolygons)) {
          b.roofPartsPolygons = scanRes.roofPartsPolygons;
        }
        if (Array.isArray(scanRes.parcelPolygon) && scanRes.parcelPolygon.length >= 3) {
          b.parcelPolygon = scanRes.parcelPolygon;
        }
        if (scanRes.parcelInfo) {
          b.parcelInfo = scanRes.parcelInfo;
          b.contact = b.contact || {};
          if (!b.contact.parcel) b.contact.parcel = scanRes.parcelInfo;
        }
        if (scanRes.trainingSessionsCount !== undefined) {
          this.refreshActiveLearningStats();
        }
      }

      this.isFullScanning = false;
      if (isoBtn) isoBtn.classList.remove("scanning");
      if (isoLbl) isoLbl.textContent = "ESCANEAR EDIFICIO";

      if (b && this.currentBuilding === b) {
        this.renderProspectDrawer(b);
      }
      this.renderBuildingsList();

      // Ante dudas en la azotea de ESTE edificio, abrir Captcha específico del edificio para perfeccionar la detección
      if (b && scanRes && Array.isArray(scanRes.doubtfulUnits) && scanRes.doubtfulUnits.length > 0 && window.HVACCaptchaTrainer) {
        setTimeout(() => {
          if (scanSeq === this._scanSeq && this.currentBuilding === b) {
            window.HVACCaptchaTrainer.openBuildingDoubtModal(b, scanRes.doubtfulUnits);
          }
        }, 350);
      }
    } finally {
      if (scanSeq === this._scanSeq) {
        this.isFullScanning = false;
        if (this._fullScanAbortController === controller) {
          this._fullScanAbortController = null;
        }
        if (isoBtn) isoBtn.classList.remove("scanning");
        if (isoLbl) isoLbl.textContent = "ESCANEAR EDIFICIO";
      }
    }
  },

  applyCaptchaDoubtResolutionToBuilding(building, approvedItems, rejectedItems) {
    if (!building) return;
    building.preAuditRTUs = building.preAuditRTUs || [];
    building.rejectedSpots = building.rejectedSpots || [];

    approvedItems.forEach(it => {
      const exists = building.preAuditRTUs.some(u =>
        u.coordinates && Math.hypot((u.coordinates.lat - it.lat) * 111132.0, (u.coordinates.lon - it.lon) * 84600.0) * 3.28084 < 10.0
      );
      if (!exists) {
        const nextIdx = building.preAuditRTUs.length + 1;
        const idLbl = nextIdx < 10 ? `RTU-0${nextIdx}` : `RTU-${nextIdx}`;
        const lFt = it.lengthFt || 10.0;
        const wFt = it.widthFt || 6.0;
        const capEst = (window.RTUTonnageEngine && window.RTUTonnageEngine.estimateCapacityFromDimensions)
          ? window.RTUTonnageEngine.estimateCapacityFromDimensions(lFt, wFt, 'ft')
          : null;
        const tons = capEst ? capEst.estimatedTonnage : (lFt * wFt >= 95 ? 20.0 : (lFt * wFt >= 55 ? 12.5 : 7.5));
        const capCands = capEst && capEst.candidateBrands ? capEst.candidateBrands.slice(0, 3) : [];
        building.preAuditRTUs.push({
          id: idLbl,
          equipmentClass: "rtu_package",
          confirmed: true,
          label: `${idLbl} (Confirmada vía Captcha del Edificio)`,
          brand: capCands.length >= 2 ? `Compatible: ${capCands[0].brand} / ${capCands[1].brand}` : "Confirmada (Por verificar placa)",
          modelSeries: capCands.length ? `Chasis ~${tons} TR (${capCands[0].series})` : "Chasis comercial",
          topBrandMatches: capCands.map(c => ({ brand: c.brand, series: c.series, similarityPct: c.confidence, reasons: [c.reason] })),
          estimatedTonnage: tons,
          capacityRange: `${tons} TR (por huella)`,
          dimensions: { lengthFt: lFt, widthFt: wFt, heightFt: null, areaSqFt: Math.round(lFt * wFt) },
          heightSource: "Por medir",
          circleRadiusFt: Math.max(4.5, Math.min(13.0, Math.hypot(lFt, wFt) * 0.55)),
          fanCount: it.z21Fans || (capEst ? capEst.probableFans : 2),
          fansDetectedVisually: it.z21Fans || 0,
          fanLayout: `${it.z21Fans || (capEst ? capEst.probableFans : 2)} Ventilador(es)`,
          refrigerant: "Por confirmar en placa",
          ageRangeEst: "Por confirmar en placa",
          ageYears: null,
          conditionTier: "Confirmada Visualmente (Captcha + IA)",
          replacementUrgency: "Media",
          visualDefects: ["Validada por usuario ante duda en azotea"],
          coordinates: { lat: it.lat, lon: it.lon },
          _trainedCoords: { lat: it.lat, lon: it.lon },
          estReplacementCost: capEst ? Math.round((capEst.estimatedCostRange[0] + capEst.estimatedCostRange[1]) / 2) : Math.round(tons * 2250),
          annualPmValue: capEst ? capEst.annualPmEstimate : Math.round(tons * 90),
          aiConsensus: "Captcha Edificio ✓",
          confidence: 99
        });
      }
    });

    rejectedItems.forEach(it => {
      building.rejectedSpots.push({
        lat: it.lat, lon: it.lon,
        lengthFt: it.lengthFt || 8.0, widthFt: it.widthFt || 6.0,
        equipmentClass: it.negativeClass || "false_positive"
      });
    });

    const allUnits = building.preAuditRTUs;
    building.hvacSummary = {
      ...building.hvacSummary,
      pendingCVScan: false,
      totalUnits: allUnits.length,
      totalTonnage: allUnits.reduce((a, u) => a + (u.estimatedTonnage || 0), 0),
      estimatedPipelineValue: allUnits.reduce((a, u) => a + (u.estReplacementCost || 0), 0),
      annualMaintenanceContractEst: allUnits.reduce((a, u) => a + (u.annualPmValue || 0), 0)
    };
    building.doubtfulUnits = [];

    if (HVACMapManager.activeBuilding === building) {
      HVACMapManager._drawUnitCirclesOnMap();
    }
    if (this.currentBuilding === building) {
      this.renderProspectDrawer(building);
    }
    this.renderBuildingsList();
    this.renderGlobalStats();
    HVACMapManager._showToast(`✅ ${approvedItems.length} equipo(s) confirmados agregados a ${building.name} y ${rejectedItems.length} descartados guardados.`);
  },

  /**
   * Guarda el edificio revisado y entrena INMEDIATAMENTE la IA Activa con todos los círculos positivos confirmados
   */
  async saveCurrentBuildingAudit() {
    const b = this.currentBuilding;
    if (!b) {
      HVACMapManager._showToast("ℹ️ Selecciona o escanea un edificio antes de guardar.");
      return;
    }
    if (this._isSavingAudit) return;
    this._isSavingAudit = true;

    const topBtn = document.getElementById("toolBtnSaveAudit");
    const drawerBtn = document.getElementById("btnDrawerSaveAudit");
    const origTopHtml = topBtn ? topBtn.innerHTML : null;
    const origDrawerHtml = drawerBtn ? drawerBtn.innerHTML : null;
    if (topBtn) {
      topBtn.disabled = true;
      topBtn.innerHTML = `<span>⏳</span><span>Guardando...</span>`;
    }
    if (drawerBtn) {
      drawerBtn.disabled = true;
      drawerBtn.innerHTML = `<span>⏳</span><span>Guardando & Entrenando...</span>`;
    }

    const allUnits = b.preAuditRTUs || [];
    const confirmedUnits = allUnits.filter(u => !!u.confirmed);
    const pendingUnits = allUnits.filter(u => !u.confirmed);
    HVACMapManager._showToast("💾 Esperando datos de contacto y guardando auditoría...");
    await this.awaitPendingLookup(b, 9000);

    try {
      const resp = await fetch('/api/save-building-audit', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          buildingId: b.id,
          osm_id: b.osm_id || null,
          name: b.name,
          badge: b.badge,
          address: b.address,
          coordinates: b.coordinates,
          roofPolygon: b.roofPolygon || null,
          roofPartsPolygons: b.roofPartsPolygons || null,
          innerPolygons: b.innerPolygons || [],
          contact: b.contact,
          contactVerification: (b.contact && b.contact.contactVerification) || null,
          fieldProvenance: (b.contact && b.contact.fieldProvenance) || {},
          conflictSources: (b.contact && b.contact.conflictSources) || [],
          licenseMatrix: (b.contact && b.contact.licenseMatrix) || (b.evidenceSnapshot && b.evidenceSnapshot.licenseMatrix) || [],
          buildingMetrics: b.buildingMetrics,
          hvacSummary: b.hvacSummary,
          imageTelemetry: b.imageTelemetry || null,
          evidenceSnapshot: b.evidenceSnapshot || null,
          isHoldout: !!b.isHoldout,
          confirmedUnits,
          pendingUnits,
          trainingMarkers: b.trainingMarkers || HVACMapManager.trainingMarkers || [],
          rejectedSpots: b.rejectedSpots || []
        })
      });
      if (!resp.ok) {
        throw new Error(`HTTP ${resp.status}`);
      }
      const data = await resp.json();
      if (data.status === 'success') {
        b.auditStatus = 'saved';
        await this.refreshActiveLearningStats();
        this.renderBuildingsList();
        if (this.currentBuilding === b) this.renderProspectDrawer(b);
        HVACMapManager._showToast(
          `💾 Guardado OK • IA entrenada (+${data.trainedPositiveNow} RTUs, sesión #${data.trainingSessionsCount || 1}). Total banco: ${data.positiveCount} RTUs / ${data.negativeCount} X.`
        );
      } else {
        HVACMapManager._showToast(`⚠️ No se pudo guardar la auditoría: ${data.message || 'error'}`);
      }
    } catch (e) {
      console.error("Error guardando auditoría:", e);
      HVACMapManager._showToast(`⚠️ Error guardando auditoría (${e.message || 'conexión'}).`);
    } finally {
      this._isSavingAudit = false;
      if (topBtn && origTopHtml !== null) {
        topBtn.disabled = false;
        topBtn.innerHTML = origTopHtml;
      }
      const latestDrawerBtn = document.getElementById("btnDrawerSaveAudit");
      if (latestDrawerBtn) {
        latestDrawerBtn.disabled = false;
        if (origDrawerHtml !== null && b.auditStatus !== 'saved') {
          latestDrawerBtn.innerHTML = origDrawerHtml;
        }
      }
    }
  },

  /**
   * Pueblan todos los datos comerciales y de ingeniería del inmueble en el drawer derecho
   */
  renderProspectDrawer(b) {
    if (!b) return;
    const wfBadge = document.getElementById("workflowTargetBadge");
    if (wfBadge) wfBadge.textContent = b.name || 'Edificio seleccionado';
    const drawerEl = document.getElementById("prospectDrawerContent");
    if (!drawerEl) return;

    const isSameBuilding = this._lastDrawerBuildingId === b.id;
    const prevScrollTop = isSameBuilding ? drawerEl.scrollTop : 0;
    this._lastDrawerBuildingId = b.id;

    const units = Array.isArray(b.preAuditRTUs) ? b.preAuditRTUs : [];
    let totalTonnage = 0;
    let pipelineVal = 0;
    let pmVal = 0;
    let criticalCount = 0;
    let r22Count = 0;
    let r410aCount = 0;

    units.forEach(u => {
      totalTonnage += u.estimatedTonnage || 0;
      pipelineVal += u.estReplacementCost || 0;
      pmVal += u.annualPmValue || 0;
      const tierStr = u.conditionTier || '';
      const refStr = u.refrigerant || '';
      if (tierStr.includes("Tier 4") || u.replacementUrgency === "Inmediata") criticalCount++;
      if (refStr.includes("R-22")) r22Count++;
      if (refStr.includes("R-410A")) r410aCount++;
    });

    const totalSqFt = (b.buildingMetrics && b.buildingMetrics.totalSqFt) || 0;
    const coolingDensity = (totalSqFt / (totalTonnage || 1)).toFixed(0);
    const tel = b.imageTelemetry;
    const cp = b.consensusPhases;
    const ds = cp && cp.doubtSupport;
    const dsBadge = (ds && ds.enabled)
      ? `<div class="text-[9px] text-emerald-300 font-mono leading-tight">🛡️ Soporte Dudas (${(ds.providers || []).join('+') || 'Visión'}): revisadas=${ds.reviewed} • aprobadas=${ds.approved} • descartadas=${ds.rejected} • Captcha=${ds.escalatedToCaptcha}</div>`
      : '';
    const superConsBanner = ((cp && cp.enabled && cp.providers && cp.providers.length > 0) || (ds && ds.enabled && ds.reviewed > 0))
      ? `<div class="mt-2 bg-indigo-950/40 border border-indigo-700/40 rounded-lg px-2.5 py-1.5 text-[10px] text-indigo-200 space-y-1">
           ${(cp && cp.enabled && cp.providers && cp.providers.length > 0) ? `
           <div class="flex items-center justify-between gap-2 flex-wrap">
             <span class="font-bold">🧠 Arquitectura 4 Roles IA (${cp.providers.join(' + ')})${cp.batchesEvaluated > 1 ? ` · ${cp.batchesEvaluated} lotes` : ''}</span>
             <span class="font-mono text-cyan-300">F1:${cp.phase1Unanimous} • F2:${cp.phase2Debated}→${cp.phase2ResolvedYes} • Conf:${cp.phase3Confirmed}</span>
           </div>
           ${cp.rolesUsed ? `<div class="text-[9px] text-slate-300 font-mono leading-tight">${Object.entries(cp.rolesUsed).map(([rk, rv]) => `${rk}: ${rv}`).join(' | ')}</div>` : ''}` : ''}
           ${dsBadge}
         </div>`
      : '';
    const imgBadge = tel
      ? `<span class="text-[10px] px-2 py-0.5 rounded border font-semibold ${tel.correctionApplied ? 'bg-amber-950/50 text-amber-300 border-amber-600/40' : 'bg-emerald-950/40 text-emerald-300 border-emerald-700/40'}" title="Sobreexposición: ${tel.overexpPct || 0}% | Nitidez Laplacian: ${tel.blurScore || 0}">📷 ${tel.condition}</span>`
      : '';
    const auditBadge = b.auditStatus === 'saved'
      ? `<span class="text-[10px] px-2 py-0.5 rounded bg-emerald-600/20 text-emerald-300 border border-emerald-500/40 font-bold">💾 Guardado</span>`
      : `<span class="text-[10px] px-2 py-0.5 rounded bg-slate-800 text-amber-300 border border-slate-700 font-semibold">${b.auditStatus === 'scanned' ? '🔍 Escaneado' : '🆕 Sin Revisar'}</span>`;
    const partsCount = (b.roofPartsPolygons && b.roofPartsPolygons.length) ? b.roofPartsPolygons.length : 1;
    const multiPartBadge = partsCount > 1
      ? `<span class="text-[10px] px-2 py-0.5 rounded bg-cyan-950/60 text-cyan-300 border border-cyan-600/40 font-bold" title="Edificio compuesto detectado y aislado con sus ${partsCount} secciones conectadas">🧩 ${partsCount} Partes</span>`
      : '';
    const dsmBadge = (tel && tel.solarDsmActive)
      ? `<span class="text-[10px] px-2 py-0.5 rounded bg-emerald-950/60 text-emerald-300 border border-emerald-600/40 font-bold" title="Elevación real de unidades medida sobre la losa (${tel.dsmSource || 'USGS 3DEP LiDAR 3D'})">📐 ${tel.dsmSource && tel.dsmSource.includes('Google') ? 'Solar 3D' : 'LiDAR 3D Gratis'}</span>`
      : '';
    const evSnap = b.evidenceSnapshot || null;
    const snapBadge = evSnap
      ? `<span class="text-[10px] px-2 py-0.5 rounded bg-sky-950/60 text-sky-300 border border-sky-600/40 font-mono font-semibold" title="Snapshot trazable: ${evSnap.tileSource || 'Satélite Z21'} • PIN ${evSnap.pamsPin || 'N/D'} • Hash ${evSnap.roofPolygonHash || ''}">🛡️ Evidencia #${(evSnap.roofPolygonHash || 'Z21').slice(0, 6)}</span>`
      : '';
    const holdoutIdsList = ((this.activeStats && this.activeStats.recognitionMetrics && this.activeStats.recognitionMetrics.holdout && this.activeStats.recognitionMetrics.holdout.buildingIds) || []);
    const isHoldoutB = !!b.isHoldout || holdoutIdsList.includes(b.id);
    const holdoutBtnCls = isHoldoutB
      ? 'bg-indigo-600/35 text-indigo-200 border-indigo-400/60'
      : 'bg-slate-800/80 hover:bg-slate-700 text-slate-300 border-slate-700';

    const cvf = b.contact && b.contact.contactVerification;
    const hasLocalRealContact = Boolean(
      b.contact && (
        (b.contact.phone && !String(b.contact.phone).includes('No listado') && !String(b.contact.phone).includes('Pendiente') && !String(b.contact.phone).includes('Consultar'))
        || (b.contact.email && String(b.contact.email).includes('@') && !String(b.contact.email).includes('audit-prospect'))
        || (b.contact.propertyManager && !String(b.contact.propertyManager).includes('Administrador de Planta'))
      )
    );
    const effectiveBadge = (cvf && !(cvf.tier === 'unverified' && hasLocalRealContact))
      ? cvf.badgeLabel
      : (hasLocalRealContact
          ? ((b.contact && b.contact.parcel && b.contact.parcel.pamsPin) ? '🟡 Catastro NJ + Base Local' : '🟡 Base Local (Verificar)')
          : '⚪ Sin datos de contacto');
    const verifBadge = (cvf || hasLocalRealContact)
      ? `<span class="text-[9.5px] px-1.5 py-0.5 rounded border font-semibold ${
          (cvf && cvf.tier === 'verified')
            ? 'bg-emerald-950/50 text-emerald-300 border-emerald-600/40'
            : ((cvf && cvf.needsHumanReview) ? 'bg-amber-950/55 text-amber-200 border-amber-500/40' : 'bg-sky-950/45 text-sky-300 border-sky-700/40')
        }" title="${cvf ? `Puntuación verificación: ${cvf.scorePct || 0}/100` : 'Registro local'}">${effectiveBadge}</span>`
      : '';
    const contactStatusBadge = b._isLookingUpContact
      ? `<span class="text-cyan-300 text-[10px]">⏳ Buscando en línea...</span>`
      : `<div class="flex items-center gap-1 flex-wrap">${verifBadge}</div>`;

    drawerEl.innerHTML = `
      <!-- Cabecera del Inmueble -->
      <div class="drawer-header">
        <div class="flex items-center justify-between gap-2 flex-wrap">
          <div class="flex items-center gap-1.5 flex-wrap">
            <span class="brand-badge">${b.badge || 'COMERCIAL'}</span>
            ${auditBadge}
            ${multiPartBadge}
            ${dsmBadge}
            ${imgBadge}
            ${snapBadge}
          </div>
          <button onclick="HVACMapManager.openGoogle3DView()" class="text-xs bg-slate-800 hover:bg-slate-700 text-cyan-400 font-semibold px-2.5 py-1 rounded border border-slate-700 flex items-center gap-1 transition-colors">
            <span>🛰️</span>
            <span>Vista 3D</span>
          </button>
        </div>
        <h2 class="text-lg font-extrabold text-white mt-1.5 leading-snug">${b.name || 'Inmueble'}</h2>
        <p class="text-xs text-slate-400 mt-0.5">${b.address || 'Somerset Corridor'}, ${b.city || 'Somerset'}, ${b.state || 'NJ'} ${b.zip || '08873'}</p>
        <div class="grid grid-cols-3 gap-1.5 mt-2.5">
          <button onclick="HVACApp.runFullBuildingScan()" class="py-1.5 px-2 rounded-lg text-[10.5px] font-bold ${this.isFullScanning ? 'bg-amber-600/30 text-amber-200 border-amber-500/40' : 'bg-emerald-600/25 hover:bg-emerald-600/40 text-emerald-300 border-emerald-500/40'} border flex items-center justify-center gap-1 transition-colors">
            <span>🔍</span>
            <span>${this.isFullScanning ? 'Escaneando...' : 'Escanear'}</span>
          </button>
          <button id="btnDrawerSaveAudit" onclick="HVACApp.saveCurrentBuildingAudit()" class="py-1.5 px-2 rounded-lg text-[10.5px] font-bold bg-cyan-600 hover:bg-cyan-500 text-white shadow flex items-center justify-center gap-1 transition-colors">
            <span>💾</span>
            <span>${isHoldoutB ? 'Guardar Patrón' : 'Guardar & IA'}</span>
          </button>
          <button onclick="HVACApp.toggleCurrentBuildingHoldout()" class="py-1.5 px-2 rounded-lg text-[10.5px] font-bold border ${holdoutBtnCls} flex items-center justify-center gap-1 transition-colors" title="Congelar como edificio patrón Holdout para medir Recall real sin entrenar sobre él">
            <span>${isHoldoutB ? '🔒' : '🎯'}</span>
            <span>${isHoldoutB ? 'Holdout ✓' : 'Holdout'}</span>
          </button>
        </div>
        ${superConsBanner}
        <div id="continuousHitRateMount">${this._renderContinuousHitRateHTML()}</div>
      </div>

      <!-- Métricas Clave de Negocio -->
      <div class="drawer-section">
        <div class="section-title">
          <span>Potencial de Servicio HVAC</span>
          <span class="text-emerald-400 text-[11px]">BETA · rango estimado</span>
        </div>
        <div class="stat-grid">
          <div class="stat-box highlight">
            <div class="stat-label">Valor Reemplazo Estimado</div>
            <div class="stat-value text-emerald-400">$${Math.round(pipelineVal).toLocaleString()}</div>
            <div class="stat-sub">BETA · verificación en campo pendiente</div>
          </div>
          <div class="stat-box">
            <div class="stat-label">Contrato Preventivo Anual</div>
            <div class="stat-value text-cyan-400">$${Math.round(pmVal).toLocaleString()}<span class="text-xs text-slate-400 font-normal">/año</span></div>
            <div class="stat-sub">Rango estimado estacional</div>
          </div>
          <div class="stat-box">
            <div class="stat-label">Capacidad en Techo</div>
            <div class="stat-value">${totalTonnage} <span class="text-xs text-slate-400 font-normal">TR</span></div>
            <div class="stat-sub">1 Ton / ${coolingDensity} sq ft · rango estimado</div>
          </div>
          <div class="stat-box">
            <div class="stat-label">Equipos en Riesgo</div>
            <div class="stat-value text-amber-400">${criticalCount} <span class="text-xs text-slate-400 font-normal">/ ${units.length}</span></div>
            <div class="stat-sub">Edad > 15 años</div>
          </div>
        </div>
      </div>

      <!-- Ficha de Contacto de Decisión Comercial (B2B Lead Profile) -->
      <div class="drawer-section">
        <div class="section-title flex-wrap gap-1.5">
          <span class="shrink-0">Contacto de Decisión Comercial</span>
          ${contactStatusBadge}
        </div>
        ${(b.contact && b.contact.sources && b.contact.sources.length) ? `<div class="text-[9.5px] text-slate-400 mb-1.5 leading-snug">Fuentes: ${b.contact.sources.join(' • ')}${((b.contact.licenseMatrix || (evSnap && evSnap.licenseMatrix) || []).length) ? ` <span class="text-slate-500">• ⚖️ ${(b.contact.licenseMatrix || evSnap.licenseMatrix).filter(l => l.requiresAttribution).map(l => l.attribution).filter((v,i,a) => a.indexOf(v) === i).slice(0,3).join(', ') || 'Public Domain / ODbL'}</span>` : ''}</div>` : ''}

        <div class="bg-slate-900/90 rounded-xl p-3.5 border border-slate-800 space-y-2 text-xs">
          <div class="flex items-center justify-between pb-2 border-b border-slate-800">
            <div>
              <div class="font-bold text-white text-sm">${(b.contact && b.contact.propertyManager) || 'Administrador de Planta'}</div>
              <div class="text-[11px] text-emerald-400">${(b.contact && b.contact.decisionMakerTitle) || 'Operaciones & Mantenimiento'}</div>
            </div>
            <span class="text-[10px] bg-slate-800 text-slate-300 px-2 py-0.5 rounded border border-slate-700">${(b.contact && b.contact.leasingCompany) || 'Propietario Comercial'}</span>
          </div>

          <div class="flex items-center justify-between text-slate-300">
            <span class="text-slate-500">Teléfono Directo:</span>
            ${(b.contact && b.contact.phone && !String(b.contact.phone).includes('No listado') && !String(b.contact.phone).includes('Pendiente'))
              ? `<a href="tel:${String(b.contact.phone).replace(/[^0-9+]/g, '')}" class="text-cyan-400 font-mono hover:underline font-semibold">${b.contact.phone}</a>`
              : `<span class="text-slate-400 italic">${(b.contact && b.contact.phone) || 'No listado públicamente'}</span>`}
          </div>

          <div class="flex items-center justify-between text-slate-300">
            <span class="text-slate-500">Línea Alterna:</span>
            <span class="text-slate-300 font-mono">${(b.contact && b.contact.altPhone) || 'N/D'}</span>
          </div>

          <div class="flex items-center justify-between text-slate-300">
            <span class="text-slate-500">Correo Electrónico:</span>
            ${(b.contact && b.contact.email && String(b.contact.email).includes('@'))
              ? `<a href="mailto:${b.contact.email}" class="text-emerald-400 hover:underline">${b.contact.email}</a>`
              : `<span class="text-slate-400 italic">${(b.contact && b.contact.email) || 'No listado públicamente'}</span>`}
          </div>

          <div class="flex items-center justify-between text-slate-300 gap-2">
            <span class="text-slate-500">Sitio Web:</span>
            ${(b.contact && b.contact.website && String(b.contact.website).startsWith('http'))
              ? (() => {
                  const wp = b.contact.fieldProvenance && b.contact.fieldProvenance.website;
                  const cvfW = b.contact.contactVerification || {};
                  const suspW = Boolean(b.contact.multiTenantNeedsReview || cvfW.websiteSuspiciousDomain || (wp && wp.status === 'needs_review'));
                  return `<span class="flex items-center gap-1 flex-wrap justify-end"><a href="${b.contact.website}" target="_blank" rel="noopener noreferrer" class="${suspW ? 'text-amber-300' : 'text-blue-400'} hover:underline truncate max-w-[180px]">${String(b.contact.website).replace(/^https?:\/\//, '')}</a>${suspW ? '<span class="text-[9px] px-1 py-0.5 rounded bg-amber-950/70 text-amber-200 border border-amber-500/40 font-semibold">Revisar inquilino</span>' : ''}</span>`;
                })()
              : `<span class="text-slate-400 italic">${(b.contact && b.contact.fieldProvenance && b.contact.fieldProvenance.website && b.contact.fieldProvenance.website.lastReason) || 'No listado públicamente'}</span>`}
          </div>

          ${(b.contact && b.contact.tenants && b.contact.tenants.length > 0)
            ? `<div class="pt-1.5 border-t border-slate-800/70 text-[10px] text-slate-400">
                ${(b.contact.multiTenantNeedsReview || (b.contact.tenants.length >= 2 && !b.contact.primaryTenant))
                  ? `<div class="text-amber-300 font-semibold mb-0.5">⚠️ Múltiples inquilinos plausibles (tier: needs_review • sin selección automática):</div>`
                  : `<strong class="text-slate-300">Inquilino principal:</strong> ${b.contact.primaryTenant || b.contact.tenants[0]} • `}
                <span>${b.contact.tenants.join(' • ')}</span>
              </div>`
            : ''}
          ${(() => {
            const p = (b.contact && b.contact.parcel) || b.parcelInfo || null;
            if (!p) return '';
            const valTxt = p.netValue ? `$${Math.round(Number(p.netValue) / 1000).toLocaleString()}k avalúo` : '';
            const impTxt = p.impValue ? `Mejoras $${Math.round(Number(p.impValue) / 1000).toLocaleString()}k` : '';
            const acreTxt = p.calcAcre ? `${Number(p.calcAcre).toFixed(2)} acres` : '';
            const blkLot = (p.block || p.lot) ? `Bloque ${p.block || '?'} / Lote ${p.lot || '?'}` : '';
            const zoneTxt = p.zoning ? `Zona ${p.zoning}` : '';
            const taxVal = p.annualTax || p.lastYrTax;
            const taxTxt = taxVal ? `Imp. $${Math.round(Number(taxVal)).toLocaleString()}/año` : '';
            const mailTxt = p.mailAddress ? ` · Reg. Fiscal: ${p.mailAddress}` : '';
            const extraParts = [
              impTxt,
              p.deedRef ? `📜 ${p.deedRef}` : '',
              p.lastSale ? `Últ. Venta: ${p.lastSale}` : '',
              p.utilityProvider ? `⚡ ${p.utilityProvider}` : '',
            ].filter(Boolean);
            const conflicts = (b.contact && Array.isArray(b.contact.conflictSources)) ? b.contact.conflictSources : [];
            return `<div class="pt-1.5 border-t border-slate-800/70 text-[10px] text-amber-200/90 space-y-0.5">
              <div><strong class="text-amber-300">🏛️ Catastro NJ (${p.propClassLabel || p.propClass || 'Comercial'}):</strong> ${[blkLot, zoneTxt, valTxt, taxTxt, acreTxt].filter(Boolean).join(' · ')}${mailTxt}</div>
              ${extraParts.length ? `<div class="text-[9.5px] text-cyan-200/90">${extraParts.join(' · ')}</div>` : ''}
              ${p.pamsPin ? `<div class="text-[9px] text-slate-400 font-mono">PIN: ${p.pamsPin}${p.propLoc ? ' • Loc: ' + p.propLoc : ''}</div>` : ''}
              ${conflicts.length ? `<div class="mt-1 rounded border border-amber-700/40 bg-amber-950/35 px-1.5 py-1 text-[9px] text-amber-200"><strong>⚠️ Discrepancia entre fuentes (${conflicts.length}):</strong> ${conflicts.slice(0, 3).map(c => `${c.field}: <span class="text-emerald-300">${c.winner.value}</span> (${c.winner.source}) vs <span class="text-slate-400">${c.alternative.value}</span> (${c.alternative.source})`).join(' • ')}</div>` : ''}
            </div>`;
          })()}
          ${(b.contact && b.contact.decisionMakers && b.contact.decisionMakers.length > 0)
            ? `<div class="pt-1.5 border-t border-slate-800/70 text-[10px] space-y-1">
                <div class="font-bold text-indigo-300">👔 Directivos / Encargados Detectados:</div>
                ${b.contact.decisionMakers.map(dm => `
                  <div class="flex items-center justify-between gap-2 text-slate-300">
                    <span>${dm.verified ? '✅' : '👁️'} <strong>${dm.name}</strong> <span class="text-slate-400">— ${dm.title || 'Contacto'}</span>${dm.needsHumanReview ? ' <span class="text-[8.5px] text-amber-300">(Pendiente de confirmar en placa/sitio)</span>' : ''}</span>
                    ${dm.profileUrl ? `<a href="${dm.profileUrl}" target="_blank" rel="noopener noreferrer" class="text-cyan-400 hover:underline shrink-0">LinkedIn →</a>` : ''}
                  </div>
                `).join('')}
              </div>`
            : ''}
          ${(cvf && ((cvf.warnings && cvf.warnings.length > 0) || cvf.emailDomainMatch || cvf.mxVerified))
            ? `<div class="pt-1 border-t border-slate-800/70 text-[9px] space-y-0.5">
                <div class="flex items-center gap-1.5 flex-wrap text-slate-300">
                  ${cvf.emailDomainMatch ? `<span class="px-1 py-0.5 rounded bg-emerald-950/60 text-emerald-300 border border-emerald-700/40">✓ Dominio Web = Email</span>` : ''}
                  ${cvf.mxVerified ? `<span class="px-1 py-0.5 rounded bg-cyan-950/60 text-cyan-300 border border-cyan-700/40">✓ MX Activo (${b.contact.emailProvider})</span>` : ''}
                  ${cvf.independentSourcesCount ? `<span class="text-slate-400">${cvf.independentSourcesCount} fuente(s) indep.</span>` : ''}
                </div>
                ${(cvf.warnings || []).map(w => `<div class="text-amber-300/90">👁️ ${w}</div>`).join('')}
              </div>`
            : ''}
          ${(b.contact && (b.contact.emailProvider || (b.contact.secCorporate && b.contact.secCorporate.corporateLegalName)))
            ? `<div class="pt-1.5 border-t border-slate-800/70 text-[10px] text-slate-400">
                ${b.contact.emailProvider ? `<span>📧 Servidor Correo: <strong class="text-emerald-300">${b.contact.emailProvider}</strong></span>` : ''}
                ${(b.contact.secCorporate && b.contact.secCorporate.corporateLegalName) ? `<span class="ml-2">🏢 SEC: <strong class="text-cyan-300">${b.contact.secCorporate.corporateLegalName}</strong></span>` : ''}
              </div>`
            : ''}
          ${(() => {
            const photos = (b.contact && b.contact.buildingPhotos) || [];
            if (!photos.length) return '';
            return `<div class="pt-1.5 border-t border-slate-800/70">
              <div class="text-[10px] font-bold text-emerald-300 mb-1">📸 Fotos de Negocio / Fachada (${photos.length})</div>
              <div class="flex gap-1.5 overflow-x-auto pb-1">
                ${photos.map(ph => `
                  <a href="${ph.url}" target="_blank" rel="noopener noreferrer" class="shrink-0 block w-24 rounded-lg overflow-hidden border border-slate-700 bg-slate-950" title="${ph.title || ph.source}">
                    <img src="${ph.url}" class="w-24 h-16 object-cover" loading="lazy" alt="${ph.source || 'Foto'}">
                    <div class="text-[8.5px] text-slate-400 px-1 py-0.5 truncate">${ph.source || 'Web'}</div>
                  </a>
                `).join('')}
              </div>
            </div>`;
          })()}
          ${(b.contact && b.contact.streetSignage && b.contact.streetSignage.length > 0)
            ? `<div class="pt-1.5 border-t border-slate-800/70 text-[10px] text-cyan-300"><strong class="text-emerald-300">🏬 Rótulos detectados en calle (${b.contact.streetPhotosCount || 0} fotos):</strong> ${b.contact.streetSignage.join(' • ')}</div>`
            : ((b.contact && b.contact.streetPhotosCount > 0)
              ? `<div class="pt-1.5 border-t border-slate-800/70 text-[10px] text-slate-400">📷 ${b.contact.streetPhotosCount} vista(s) de calle analizadas</div>`
              : '')}
          <div class="pt-1.5 flex items-center gap-2 flex-wrap text-[10px]">
            ${(b.contact && b.contact.googleMapsUrl) || b.coordinates
              ? `<a href="${(b.contact && b.contact.googleMapsUrl) || `https://www.google.com/maps/search/?api=1&query=${b.coordinates.lat},${b.coordinates.lon}`}" target="_blank" rel="noopener noreferrer" class="px-2 py-0.5 rounded bg-slate-800 hover:bg-slate-700 text-cyan-300 border border-slate-700">📍 Ver en Google Maps</a>`
              : ''}
            ${(b.contact && b.contact.linkedinCompanyUrl)
              ? `<a href="${b.contact.linkedinCompanyUrl}" target="_blank" rel="noopener noreferrer" class="px-2 py-0.5 rounded bg-slate-800 hover:bg-slate-700 text-sky-300 border border-slate-700">💼 LinkedIn Empresa</a>`
              : ''}
            ${(b.contact && b.contact.linkedinSearchUrl)
              ? `<a href="${b.contact.linkedinSearchUrl}" target="_blank" rel="noopener noreferrer" class="px-2 py-0.5 rounded bg-slate-800 hover:bg-slate-700 text-indigo-300 border border-slate-700">👔 Buscar Dueño / Facilities</a>`
              : ''}
          </div>
        </div>
      </div>

      <!-- Alerta Regulatoria EPA AIM Act -->
      <div class="drawer-section">
        <div class="section-title">
          <span>Cumplimiento EPA AIM Act (2025-2026)</span>
          <span class="text-amber-400 text-[10px]">Riesgo Regulatorio</span>
        </div>

        <div class="bg-amber-950/20 border border-amber-800/40 rounded-xl p-3 text-xs space-y-2">
          <div class="flex items-center gap-2 text-amber-300 font-semibold">
            <span>⚠️</span>
            <span>${r22Count > 0 ? `${r22Count} Unidades R-22 y ` : ''}${r410aCount} Unidades R-410A sujetas a retiro</span>
          </div>
          <p class="text-slate-300 text-[11px] leading-relaxed">
            A partir de 2025/2026 rige la prohibición de fabricación comercial para refrigerantes con GWP > 700. 
            La reducción del 70% de cuota virgen de R-410A hacia 2029 elevará los costos de recarga de gas por encima de $150/lb, volviendo crítico el cambio a tecnología <strong>A2L (R-454B / R-32)</strong>.
          </p>
        </div>
      </div>

      <!-- Inventario Verificado vs Pendiente de Unidades RTU en Techo -->
      ${(() => {
        const allUnits = units;
        const confirmedUnits = allUnits.filter(u => !!u.confirmed);
        const pendingUnits = allUnits.filter(u => !u.confirmed);
        const confirmedTons = confirmedUnits.reduce((acc, u) => acc + (u.estimatedTonnage || 0), 0);
        const auxMarkers = (b.trainingMarkers || HVACMapManager.trainingMarkers || []);
        return `
      <div class="drawer-section">
        <div class="section-title">
          <span class="text-emerald-400">✅ Equipos Confirmados — Rooftop (${confirmedUnits.length})</span>
          <span class="text-emerald-300 font-mono tabular-nums text-[10px] font-bold">${confirmedTons} TR confirmadas</span>
        </div>
        ${confirmedUnits.length > 0
          ? `<div class="space-y-2.5">${confirmedUnits.map(u => this._renderRTUCardHTML(u)).join('')}</div>`
          : `<div class="text-[11px] text-slate-400 bg-slate-900/60 border border-slate-800 rounded-lg p-2.5 mb-2">Haga clic en el botón <strong class="text-emerald-400">✓</strong> junto a cualquier círculo verde tras hacer zoom en la azotea para confirmarlo.</div>`
        }
      </div>

      <div class="drawer-section">
        <div class="section-title">
          <span>🔍 Pendientes por Verificar (${pendingUnits.length})</span>
          <div class="flex items-center gap-2">
            ${pendingUnits.length > 0 ? `<button onclick="HVACApp.zoomNextPendingUnit()" class="text-amber-300 text-[10px] hover:underline font-bold" title="Hacer Zoom 21 automático sobre el siguiente equipo pendiente">🎯 Verificar (Z21)</button>` : ''}
            <button onclick="HVACMapManager.togglePinningMode()" class="text-cyan-400 text-[10px] hover:underline flex items-center gap-1 font-bold">
              <span>⭕ Agregar</span>
            </button>
            <button onclick="HVACMapManager.runDetectionScan()" class="text-emerald-400 text-[10px] hover:underline flex items-center gap-1">
              <span>Barrido Z21</span>
            </button>
          </div>
        </div>

        <p class="text-[11px] text-slate-400 mb-2">💡 <em>Haga clic en un círculo verde para hacer Zoom 21, pulse <strong class="text-emerald-400">✓</strong> para confirmar o <strong class="text-red-400">✕</strong> para eliminar falsos positivos y entrenar la IA.</em></p>

        <div class="space-y-2.5">
          ${pendingUnits.length > 0
            ? pendingUnits.map(u => this._renderRTUCardHTML(u)).join('')
            : `<div class="text-[11px] text-emerald-400/90 bg-emerald-950/20 border border-emerald-800/30 rounded-lg p-2.5">Todas las detecciones de esta azotea han sido auditadas.</div>`
          }
        </div>
        ${auxMarkers.length > 0 ? `
          <div class="mt-2.5 bg-slate-900/70 border border-slate-800 rounded-lg p-2 space-y-1.5">
            <div class="text-[10px] text-slate-300 font-semibold">🧠 Círculos de Aprendizaje (${auxMarkers.length}) — haz clic en ✕ para eliminar si pusiste uno por error:</div>
            <div class="flex flex-wrap gap-1.5">
              ${auxMarkers.map((m, idx) => {
                const icon = m.equipmentClass === 'exhaust_fan' ? '🌀 Fan' : (m.equipmentClass === 'condenser' ? '⚙️ Cond' : '🪟 FP');
                return `<span class="inline-flex items-center gap-1 text-[10px] px-2 py-0.5 rounded-full bg-slate-800 border border-slate-700 text-slate-200">
                  <span>${icon}</span>
                  <button onclick="HVACApp.deleteLearningMarker(${idx})" class="text-red-400 hover:text-red-300 font-bold ml-0.5" title="Eliminar círculo de aprendizaje">✕</button>
                </span>`;
              }).join('')}
            </div>
          </div>` : ''}
      </div>
        `;
      })()}

      <!-- Acciones y Exportaciones -->
      <div class="drawer-section">
        <div class="section-title">
          <span>Exportación & Informe Técnico PDF</span>
        </div>
        <div class="flex flex-col gap-2">
          <button id="btnGeneratePdfReport" onclick="HVACLeadExporter.exportFullPdfReport(HVACApp.currentBuilding)" 
                  class="w-full bg-emerald-600 hover:bg-emerald-500 text-white font-bold py-2.5 px-4 rounded-xl text-xs flex items-center justify-center gap-2 shadow-lg transition-colors">
            <span>📑</span>
            <span>Descargar Informe Completo (PDF con Foto + Equipos)</span>
          </button>
          <button onclick="HVACLeadExporter.exportPrintableLeadSheet(HVACApp.currentBuilding)" 
                  class="w-full bg-slate-800 hover:bg-slate-700 text-cyan-300 font-semibold py-2 px-4 rounded-xl text-xs flex items-center justify-center gap-2 border border-slate-700 transition-colors">
            <span>🖨️</span>
            <span>Vista Rápida para Impresión</span>
          </button>
          <button onclick="HVACLeadExporter.exportBuildingsToCSV(HVACApp.allBuildings.length ? HVACApp.allBuildings : SOMERSET_BUILDINGS_DATABASE)" 
                  class="w-full bg-slate-800 hover:bg-slate-700 text-slate-200 font-semibold py-2 px-4 rounded-xl text-xs flex items-center justify-center gap-2 border border-slate-700 transition-colors">
            <span>📊</span>
            <span>Descargar Pipeline Completo (CSV para CRM)</span>
          </button>
        </div>
      </div>
    `;

    drawerEl.scrollTop = prevScrollTop;
  },

  _renderRTUCardHTML(u) {
    let tierClass = "tier-operational";
    let badgeColor = "bg-cyan-500/10 text-cyan-400 border-cyan-500/30";
    const tierStr = u.conditionTier || "";
    if (tierStr.includes("Tier 4") || u.replacementUrgency === "Inmediata") {
      tierClass = "tier-critical";
      badgeColor = "bg-red-500/10 text-red-400 border-red-500/30";
    } else if (tierStr.includes("Tier 3") || u.replacementUrgency === "Alta") {
      tierClass = "tier-aged";
      badgeColor = "bg-amber-500/10 text-amber-400 border-amber-500/30";
    } else if (tierStr.includes("Tier 1")) {
      tierClass = "tier-new";
      badgeColor = "bg-emerald-500/10 text-emerald-400 border-emerald-500/30";
    }

    const dims = u.dimensions || {};
    const topMatches = Array.isArray(u.topBrandMatches) ? u.topBrandMatches : [];
    const oemPills = topMatches.length
      ? topMatches.slice(0, 3).map((m, idx) => `
          <span class="text-[9px] px-1.5 py-0.5 rounded ${idx === 0 ? 'bg-cyan-950/80 text-cyan-200 border border-cyan-600/50' : 'bg-slate-800/90 text-slate-300 border border-slate-700/70'} font-semibold"
                title="${(m.reasons || []).join(' • ')}">
            ${idx + 1}. ${m.brand} ${m.similarityPct}%${m.modelCode ? ` (${m.modelCode})` : ''}
          </span>
        `).join('')
      : '';
    const capTxt = u.capacityRange || `${u.estimatedTonnage || 0} TR`;
    const htTxt = dims.heightFt != null ? ` × ${dims.heightFt}'H` : '';
    const ageBadgeTxt = u.ageRangeEst || (u.ageYears != null ? `~${u.ageYears} años` : 'Confirmar placa');
    const visFinishTxt = u.surfaceFinish || 'Apariencia estándar comercial';
    const visFeatures = u.visualFeatures || {};
    const rustNote = (visFeatures.rustPct != null && visFeatures.rustPct >= 2.5) ? ` • Óxido ${visFeatures.rustPct}%` : '';

    return `
      <div class="rtu-unit-card ${tierClass}">
        <div class="flex items-start justify-between gap-2">
          <div>
            <div class="flex items-center gap-1.5 flex-wrap">
              <span class="font-mono font-bold text-white text-xs">${u.id}</span>
              <span class="text-xs text-slate-200 font-semibold">${u.brand || 'Compatible 6 OEM'}</span>
            </div>
            <div class="text-[10px] text-slate-400 mt-0.5">${u.modelSeries || 'Clasificación por geometría y vista cenital'}</div>
          </div>
          <span class="font-mono tabular-nums font-extrabold text-xs px-2 py-0.5 rounded bg-emerald-950/70 text-emerald-300 border border-emerald-700/40 whitespace-nowrap">${capTxt}</span>
        </div>

        ${oemPills ? `<div class="mt-1.5 flex items-center gap-1 flex-wrap">${oemPills}</div>` : ''}

        <div class="text-[10px] text-slate-300/90 mt-1.5 px-2 py-1 rounded bg-slate-900/70 border border-slate-800/90">
          <span class="text-slate-400">Aspecto cenital Z21:</span> ${visFinishTxt}${rustNote}
        </div>

        <div class="text-[11px] text-slate-400 mt-1 flex items-center justify-between gap-2 flex-wrap">
          <span>${u.label || u.id}</span>
          <div class="flex items-center gap-1 flex-wrap justify-end">
            ${u.solarDsmHeightFt != null ? `<span class="text-[9px] px-1 py-0.5 rounded bg-emerald-950/70 text-emerald-300 border border-emerald-700/40 font-semibold" title="Altura 3D real medida por ${u.dsmSource || 'USGS 3DEP LiDAR 3D'}">📐 3D ${u.solarDsmHeightFt}ft</span>` : ''}
            ${u.multiDateScore != null ? `<span class="text-[9px] px-1 py-0.5 rounded bg-sky-950/70 text-sky-300 border border-sky-700/40 font-semibold" title="Persistencia registrada multi-fecha (Esri + NJGIN 2020 + Wayback)">Multi-Fecha ${Math.round(u.multiDateScore * 100)}%</span>` : ''}
            ${u.rowCollinear ? `<span class="text-[9px] px-1 py-0.5 rounded bg-amber-950/70 text-amber-300 border border-amber-700/40 font-semibold" title="Alineado en fila estructural de la azotea">En Fila</span>` : ''}
            ${u.aiConsensus ? `<span class="text-[9px] px-1.5 py-0.5 rounded bg-indigo-950/70 text-indigo-300 border border-indigo-700/40 font-semibold">${u.aiConsensus}</span>` : ''}
          </div>
        </div>

        <div class="grid grid-cols-2 gap-2 mt-2 pt-2 border-t border-slate-800/80 text-[10px]">
          <div>
            <span class="text-slate-500 block">Dimensiones / Altura:</span>
            <span class="text-slate-300 font-mono tabular-nums">${dims.lengthFt || 0}'×${dims.widthFt || 0}'${htTxt} (${dims.areaSqFt || 0} ft²)</span>
          </div>
          <div>
            <span class="text-slate-500 block">Ventiladores (Vista Arriba):</span>
            <span class="text-slate-300">${u.fanLayout || `${u.fanCount || 1} vent.`}</span>
          </div>
          <div>
            <span class="text-slate-500 block">Refrig. / Similitud OEM:</span>
            <span class="text-slate-300">${u.refrigerant || 'Confirmar placa'}${u.externalRefScore ? ` • ${u.externalRefScore}%` : ''}</span>
          </div>
          <div>
            <span class="text-slate-500 block">Costo Reemplazo Est.:</span>
            <span class="text-emerald-400 font-bold font-mono tabular-nums">$${(u.estReplacementCost || 0).toLocaleString()}</span>
          </div>
        </div>

        <div class="mt-2 flex items-center justify-between gap-2 text-[10px]">
          <span class="px-2 py-0.5 rounded border ${u.confirmed ? 'bg-emerald-500/15 text-emerald-300 border-emerald-500/40' : badgeColor} font-semibold">
            ${u.confirmed ? '✓ Confirmada' : `${ageBadgeTxt} • Pendiente`}
          </span>
          <div class="flex items-center gap-1.5">
            <button onclick="HVACMapManager.focusUnitById('${u.id}')" class="text-cyan-400 hover:underline mr-1 font-bold" title="Acercar en Zoom 21">Zoom 21</button>
            ${!u.confirmed ? `<button onclick="HVACApp.confirmRTUUnit('${u.id}')" class="px-1.5 py-0.5 rounded bg-emerald-950/60 hover:bg-emerald-800/60 text-emerald-300 border border-emerald-700/40 font-bold" title="Confirmar unidad real (pasa a Equipos Confirmados)">✓</button>` : ''}
            <button onclick="HVACApp.rejectFalsePositiveRTU('${u.id}')" class="px-1.5 py-0.5 rounded bg-red-950/60 hover:bg-red-800/60 text-red-300 border border-red-700/40 font-bold" title="Eliminar falso positivo y entrenar IA Activa">✕</button>
            <button onclick="HVACApp.deleteMistakenRTU('${u.id}')" class="px-1.5 py-0.5 rounded bg-slate-800 hover:bg-slate-700 text-slate-300 border border-slate-700 font-bold" title="Borrar círculo colocado por error">🗑️</button>
          </div>
        </div>
      </div>
    `;
  },

  zoomNextPendingUnit() {
    if (!this.currentBuilding || !this.currentBuilding.preAuditRTUs) return;
    const pending = this.currentBuilding.preAuditRTUs.find(u => !u.confirmed);
    if (!pending) {
      HVACMapManager._showToast("✅ Todas las unidades de esta azotea ya están confirmadas.");
      return;
    }
    HVACMapManager.focusUnitById(pending.id);
    HVACMapManager._showToast(`🔍 Inspeccionando ${pending.id} (${pending.estimatedTonnage || 0} TR) en Zoom 21.`);
  },

  _scheduleBuildingsListRefresh(delayMs = 320) {
    clearTimeout(this._listRefreshTimer);
    this._listRefreshTimer = setTimeout(() => {
      requestAnimationFrame(() => {
        this.renderBuildingsList();
        this.renderGlobalStats();
      });
    }, delayMs);
  },

  _scheduleActiveStatsRefresh(delayMs = 420) {
    clearTimeout(this._statsRefreshTimer);
    this._statsRefreshTimer = setTimeout(() => {
      this.refreshActiveLearningStats();
    }, delayMs);
  },

  async sendActiveLearningSample(lat, lon, lengthFt, widthFt, label, equipmentClass = null, extra = {}) {
    try {
      const resp = await fetch('/api/active-learn', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          lat,
          lon,
          lengthFt,
          widthFt,
          label,
          equipmentClass,
          ...extra
        })
      });
      if (!resp.ok) {
        HVACMapManager._showToast(`⚠️ Error guardando muestra IA (HTTP ${resp.status}).`);
        return false;
      }
      const data = await resp.json();
      if (data.status === 'success') {
        if (!extra.deferStatsRefresh) {
          await this.refreshActiveLearningStats();
        } else {
          this._scheduleActiveStatsRefresh(450);
        }
        return true;
      }
      if (data.status === 'error') {
        HVACMapManager._showToast(`⚠️ ${data.message || 'Error en aprendizaje activo.'}`);
        return false;
      }
      return true;
    } catch (e) {
      HVACMapManager._showToast("⚠️ No se pudo conectar con /api/active-learn.");
      return false;
    }
  },

  async onRTUCircleMoved(u, oldLat, oldLon) {
    if (!u || !u.coordinates) return;
    if (u.confirmed || u._trainedCoords) {
      const dims = u.dimensions || {};
      const prevLat = (u._trainedCoords && Number.isFinite(u._trainedCoords.lat)) ? u._trainedCoords.lat : oldLat;
      const prevLon = (u._trainedCoords && Number.isFinite(u._trainedCoords.lon)) ? u._trainedCoords.lon : oldLon;
      const ok = await this.sendActiveLearningSample(
        u.coordinates.lat,
        u.coordinates.lon,
        dims.lengthFt || 10.0,
        dims.widthFt || 6.0,
        'rtu',
        'rtu_package',
        {
          replaceLat: prevLat,
          replaceLon: prevLon,
          priorityGolden: true
        }
      );
      if (ok) {
        u._trainedCoords = { lat: u.coordinates.lat, lon: u.coordinates.lon };
        HVACMapManager._showToast("📍 Círculo reubicado — IA reentrenada exactamente en esta nueva área.");
      }
    } else {
      HVACMapManager._showToast("📍 Círculo ajustado — al pulsar ✓ la IA aprenderá de esta área exacta.");
    }
  },

  async confirmRTUUnit(unitId, targetBuilding = null) {
    const b = targetBuilding || this.currentBuilding;
    if (!b || !Array.isArray(b.preAuditRTUs)) return;
    const lockKey = `${b.id}::${unitId}`;
    if (this._unitActionLocks.has(lockKey)) return;

    const u = b.preAuditRTUs.find(item => item.id === unitId);
    if (!u || u.confirmed) return;

    this._unitActionLocks.add(lockKey);
    try {
      // Actualización optimista instantánea (<5ms)
      u.confirmed = true;
      u.conditionTier = "Tier 2: Confirmada Visualmente (IA Activa)";
      if (HVACMapManager.activeBuilding === b) {
        if (!HVACMapManager.updateUnitInPlace(u)) {
          HVACMapManager._drawUnitCirclesOnMap();
        }
      }
      if (this.currentBuilding === b) {
        this.renderProspectDrawer(b);
      }
      this._scheduleBuildingsListRefresh(350);
      HVACMapManager._showToast(`✅ ${u.id} confirmada — entrenando IA...`);

      const dims = u.dimensions || {};
      const ok = await this.sendActiveLearningSample(
        u.coordinates.lat,
        u.coordinates.lon,
        dims.lengthFt || 10.0,
        dims.widthFt || 6.0,
        'rtu',
        'rtu_package',
        { priorityGolden: true, aiProviders: u.aiProviders || [], deferStatsRefresh: true }
      );
      if (ok) {
        u._trainedCoords = { lat: u.coordinates.lat, lon: u.coordinates.lon };
      }
    } finally {
      this._unitActionLocks.delete(lockKey);
    }
  },

  async rejectFalsePositiveRTU(unitId, targetBuilding = null) {
    const b = targetBuilding || this.currentBuilding;
    if (!b || !Array.isArray(b.preAuditRTUs)) return;
    const lockKey = `${b.id}::${unitId}`;
    if (this._unitActionLocks.has(lockKey)) return;

    const u = b.preAuditRTUs.find(item => item.id === unitId);
    if (!u) return;

    this._unitActionLocks.add(lockKey);
    try {
      const lat = u.coordinates ? u.coordinates.lat : null;
      const lon = u.coordinates ? u.coordinates.lon : null;
      const dims = u.dimensions || {};
      const aiProvs = u.aiProviders || [];
      if (lat !== null && lon !== null) {
        b.rejectedSpots = b.rejectedSpots || [];
        b.rejectedSpots.push({
          lat, lon,
          lengthFt: dims.lengthFt || 8.0,
          widthFt: dims.widthFt || 6.0,
          equipmentClass: 'false_positive'
        });
      }
      // Remover del mapa y resumen al instante sin esperar al servidor ni redibujar 1,636 edificios
      this.deleteRTUUnit(unitId, b);
      HVACMapManager._showToast(`✕ ${unitId} descartada — IA aprendió.`);

      if (lat !== null && lon !== null) {
        this.sendActiveLearningSample(
          lat, lon,
          dims.lengthFt || 8.0,
          dims.widthFt || 6.0,
          'false_positive',
          'false_positive',
          { aiProviders: aiProvs, deferStatsRefresh: true }
        ).catch(() => {});
      }
    } finally {
      this._unitActionLocks.delete(lockKey);
    }
  },

  deleteRTUUnit(unitId, targetBuilding = null) {
    const b = targetBuilding || this.currentBuilding;
    if (!b || !Array.isArray(b.preAuditRTUs)) return;
    b.preAuditRTUs = b.preAuditRTUs.filter(u => u.id !== unitId);
    const totalTonnage = b.preAuditRTUs.reduce((a, u) => a + (u.estimatedTonnage || 0), 0);
    const totalPipeline = b.preAuditRTUs.reduce((a, u) => a + (u.estReplacementCost || 0), 0);
    const totalPm = b.preAuditRTUs.reduce((a, u) => a + (u.annualPmValue || 0), 0);
    b.hvacSummary = {
      ...b.hvacSummary,
      totalUnits: b.preAuditRTUs.length,
      totalTonnage,
      estimatedPipelineValue: totalPipeline,
      annualMaintenanceContractEst: totalPm
    };
    if (HVACMapManager.activeBuilding === b) {
      if (!HVACMapManager.removeUnitLayerInPlace(unitId)) {
        HVACMapManager._drawUnitCirclesOnMap();
      }
    }
    if (this.currentBuilding === b) {
      this.renderProspectDrawer(b);
    }
    this._scheduleBuildingsListRefresh(320);
  },

  async deleteMistakenRTU(unitId, targetBuilding = null) {
    const b = targetBuilding || this.currentBuilding;
    if (!b || !Array.isArray(b.preAuditRTUs)) return;
    const lockKey = `${b.id}::${unitId}`;
    if (this._unitActionLocks.has(lockKey)) return;

    const u = b.preAuditRTUs.find(item => item.id === unitId);
    if (!u) return;

    this._unitActionLocks.add(lockKey);
    try {
      const coords = u.coordinates ? { lat: u.coordinates.lat, lon: u.coordinates.lon } : null;
      // Borrado visual instantáneo (<5ms)
      this.deleteRTUUnit(unitId, b);
      HVACMapManager._showToast(`🗑️ Círculo ${unitId} eliminado.`);

      if (coords) {
        fetch('/api/active-learn/delete', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ lat: coords.lat, lon: coords.lon, buildingId: b.id })
        })
          .then(resp => {
            if (resp.ok) this._scheduleActiveStatsRefresh(450);
          })
          .catch(() => {});
      }
    } finally {
      this._unitActionLocks.delete(lockKey);
    }
  },

  async deleteLearningMarker(idx, targetBuilding = null) {
    const b = targetBuilding || this.currentBuilding;
    const list = (b && b.trainingMarkers) ? b.trainingMarkers : (HVACMapManager.trainingMarkers || []);
    const target = list[idx];
    if (!target) return;
    const lockKey = `aux::${b ? b.id : 'global'}::${target.lat}::${target.lon}`;
    if (this._unitActionLocks.has(lockKey)) return;

    this._unitActionLocks.add(lockKey);
    try {
      if (b && Array.isArray(b.trainingMarkers)) {
        b.trainingMarkers.splice(idx, 1);
      }
      if (Array.isArray(HVACMapManager.trainingMarkers)) {
        HVACMapManager.trainingMarkers = HVACMapManager.trainingMarkers.filter(
          m => !(Math.abs(m.lat - target.lat) < 1e-5 && Math.abs(m.lon - target.lon) < 1e-5)
        );
      }
      if (!b || HVACMapManager.activeBuilding === b) {
        HVACMapManager._drawUnitCirclesOnMap();
      }
      if (b && this.currentBuilding === b) {
        this.renderProspectDrawer(b);
      }
      HVACMapManager._showToast(`🗑️ Marca eliminada del mapa.`);
      fetch('/api/active-learn/delete', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          lat: target.lat,
          lon: target.lon,
          buildingId: b ? b.id : null
        })
      })
        .then(r => { if (r.ok) this._scheduleActiveStatsRefresh(450); })
        .catch(() => {});
    } finally {
      this._unitActionLocks.delete(lockKey);
    }
  },

  applyFilters(queryText = null, options = {}) {
    if (queryText && typeof queryText === 'object') {
      options = queryText;
      queryText = null;
    }
    const searchEl = document.getElementById("buildingSearchInput");
    const rawQuery = queryText !== null ? queryText : (searchEl ? searchEl.value : "");
    const query = String(rawQuery || "").toLowerCase().trim();
    const cat = this.activeFilter;

    this.filteredBuildings = this.allBuildings.filter(b => {
      let catOk = (cat === "all");
      if (!catOk) {
        if (cat === "unreviewed") {
          catOk = !b.auditStatus || b.auditStatus === 'unreviewed';
        } else if (cat === "saved") {
          catOk = b.auditStatus === 'saved';
        } else if (cat === "office") {
          catOk = ["office", "medical", "medical_hospitality", "hospitality"].includes(b.category);
        } else if (cat === "hall") {
          catOk = ["hall", "municipal"].includes(b.category);
        } else {
          catOk = (b.category === cat);
        }
      }
      if (!catOk) return false;
      if (!query) return true;
      return (
        (b.name || "").toLowerCase().includes(query) ||
        (b.address || "").toLowerCase().includes(query) ||
        (b.industry || "").toLowerCase().includes(query) ||
        (b.category || "").toLowerCase().includes(query)
      );
    });

    this.renderBuildingsList();
    if (!options.skipOverlay) {
      HVACMapManager.renderBuildingsOverlay(this.filteredBuildings);
    }
  },

  setupEventListeners() {
    // Búsqueda de edificios con debounce 160ms
    const searchInput = document.getElementById("buildingSearchInput");
    if (searchInput) {
      let searchTimer = null;
      searchInput.addEventListener("input", (e) => {
        const val = e.target.value;
        clearTimeout(searchTimer);
        searchTimer = setTimeout(() => {
          this.applyFilters(val);
        }, 160);
      });
    }

    // Filtros de categoría
    const chips = document.querySelectorAll(".filter-chip");
    chips.forEach(chip => {
      chip.addEventListener("click", () => {
        chips.forEach(c => c.classList.remove("active"));
        chip.classList.add("active");
        this.activeFilter = chip.getAttribute("data-category");
        this.applyFilters();
      });
    });

    // Selector de capa satelital
    const layerSelect = document.getElementById("mapLayerSelect");
    if (layerSelect) {
      layerSelect.addEventListener("change", (e) => {
        HVACMapManager.setBaseLayer(e.target.value);
      });
    }

    // Selector de filtro de nitidez satelital
    const filterSelect = document.getElementById("mapFilterSelect");
    if (filterSelect) {
      filterSelect.addEventListener("change", (e) => {
        HVACMapManager.setTileFilter(e.target.value);
      });
    }

    // Botón Calibrador
    const caliperBtn = document.getElementById("toolBtnCaliper");
    if (caliperBtn) {
      caliperBtn.addEventListener("click", () => {
        HVACMapManager.toggleCaliperMode();
      });
    }

    // Botón Pin Manual RTU
    const pinBtn = document.getElementById("toolBtnPinRTU");
    if (pinBtn) {
      pinBtn.addEventListener("click", () => {
        HVACMapManager.togglePinningMode();
      });
    }

    // Botón Guía Visual
    const guideBtn = document.getElementById("toolBtnGuide");
    if (guideBtn) {
      guideBtn.addEventListener("click", () => {
        this.openVisualGuideModal();
      });
    }
  },

  openVisualGuideModal() {
    const modal = document.getElementById("visualGuideModal");
    const modalBody = document.getElementById("visualGuideModalBody");
    if (!modal || !modalBody) return;

    modalBody.innerHTML = RTUVisualGuide.getBrandGuideHTML();
    modal.classList.add("open");
    RTUVisualGuide.showBrandDetail("carrier");
  },

  closeVisualGuideModal() {
    const modal = document.getElementById("visualGuideModal");
    if (modal) modal.classList.remove("open");
  },

  getStoredAiKeys() {
    let keys = {};
    try { keys = JSON.parse(localStorage.getItem('hvac_ai_keys') || '{}'); } catch (e) {}
    const legacyGem = localStorage.getItem('hvac_gemini_api_key') || '';
    if (!keys.gemini && legacyGem) keys.gemini = legacyGem;
    return {
      gemini: (keys.gemini || '').trim(),
      groq: (keys.groq || '').trim(),
      openrouter: (keys.openrouter || '').trim(),
      mistral: (keys.mistral || '').trim()
    };
  },

  getStoredSupportKeys() {
    let keys = {};
    try { keys = JSON.parse(localStorage.getItem('hvac_ai_keys') || '{}'); } catch (e) {}
    return {
      moondream: (keys.moondream || '').trim(),
      roboflow: (keys.roboflow || '').trim(),
      roboflowModel: ((keys.roboflowModel || keys.roboflow_model || 'hvac-detection/1').trim() === 'hvac-detection/1' ? 'hvac-detection/1' : (keys.roboflowModel || keys.roboflow_model || 'hvac-detection/1').trim()) || 'hvac-detection/1'
    };
  },

  getStoredMapsKey() {
    return (localStorage.getItem('hvac_maps_api_key') || '').trim();
  },

  getStoredMapillaryKey() {
    return (localStorage.getItem('hvac_mapillary_api_key') || '').trim();
  },

  _collectModalAiPayload() {
    const primary = {
      gemini: (document.getElementById("geminiApiKeyInput")?.value || '').trim(),
      groq: (document.getElementById("groqApiKeyInput")?.value || '').trim(),
      openrouter: (document.getElementById("openrouterApiKeyInput")?.value || '').trim(),
      mistral: (document.getElementById("mistralApiKeyInput")?.value || '').trim()
    };
    const moondream = (document.getElementById("moondreamApiKeyInput")?.value || '').trim();
    const roboflow = (document.getElementById("roboflowApiKeyInput")?.value || '').trim();
    const roboflowModel = (document.getElementById("roboflowModelInput")?.value || '').trim() || 'hvac-detection/1';
    const mapillaryKey = (document.getElementById("mapillaryApiKeyInput")?.value || '').trim();
    const mapsKey = (document.getElementById("mapsApiKeyInput")?.value || '').trim();
    return { primary, moondream, roboflow, roboflowModel, mapillaryKey, mapsKey };
  },

  openGeminiModal() {
    const modal = document.getElementById("geminiAiModal");
    const keys = this.getStoredAiKeys();
    const sup = this.getStoredSupportKeys();
    const srvPrimary = new Set(this.activeStats?.serverAiProviders || []);
    const srvSupport = new Set(this.activeStats?.supportProviders || []);
    const fieldMap = [
      ["geminiApiKeyInput", "gemini", keys.gemini, true],
      ["groqApiKeyInput", "groq", keys.groq, true],
      ["openrouterApiKeyInput", "openrouter", keys.openrouter, true],
      ["mistralApiKeyInput", "mistral", keys.mistral, true],
      ["moondreamApiKeyInput", "moondream", sup.moondream, false],
      ["roboflowApiKeyInput", "roboflow", sup.roboflow, false]
    ];
    fieldMap.forEach(([elId, prov, localVal, isPrimary]) => {
      const el = document.getElementById(elId);
      if (el) {
        if (!el.dataset.origPlaceholder) el.dataset.origPlaceholder = el.placeholder || "";
        const inServer = isPrimary ? srvPrimary.has(prov) : srvSupport.has(prov);
        el.value = localVal || "";
        el.placeholder = (!localVal && inServer)
          ? "🔒 Activa en servidor (compartida con móvil)"
          : el.dataset.origPlaceholder;
      }
      const stEl = document.getElementById(`status-${prov}`);
      if (stEl && !localVal && (isPrimary ? srvPrimary.has(prov) : srvSupport.has(prov))) {
        stEl.className = "text-[10px] text-emerald-400 font-semibold";
        stEl.textContent = "✅ Activa en Bóveda del Servidor (lista para móvil)";
      }
    });
    const mplEl = document.getElementById("mapillaryApiKeyInput");
    const mpEl = document.getElementById("mapsApiKeyInput");
    const rfmEl = document.getElementById("roboflowModelInput");
    if (mplEl) {
      if (!mplEl.dataset.origPlaceholder) mplEl.dataset.origPlaceholder = mplEl.placeholder || "";
      const localMpl = this.getStoredMapillaryKey();
      mplEl.value = localMpl;
      mplEl.placeholder = (!localMpl && this.activeStats?.hasServerMapillaryKey)
        ? "🔒 Activa en servidor (compartida con móvil)"
        : mplEl.dataset.origPlaceholder;
    }
    if (mpEl) mpEl.value = this.getStoredMapsKey();
    if (rfmEl) rfmEl.value = sup.roboflowModel;

    const totalPrimary = new Set([
      ...Object.keys(keys).filter(k => keys[k]),
      ...srvPrimary
    ]).size;
    const totalSupport = new Set([
      ...(sup.moondream ? ["moondream"] : []),
      ...(sup.roboflow ? ["roboflow"] : []),
      ...srvSupport
    ]).size;
    const sumEl = document.getElementById("multiAiSummaryBadge");
    if (sumEl) {
      const srvTag = Object.values(keys).some(Boolean) ? "" : (totalPrimary > 0 ? " • Servidor" : "");
      sumEl.textContent = `${totalPrimary} Roles IA${totalSupport > 0 ? ` + ${totalSupport} Soporte` : ''}${srvTag}`;
    }
    this.renderLiveApiTelemetry();
    this.refreshActiveLearningStats();
    if (modal) modal.classList.add("open");
  },

  closeGeminiModal() {
    const modal = document.getElementById("geminiAiModal");
    if (modal) modal.classList.remove("open");
  },

  async saveAllAiKeys() {
    if (this._isSavingKeys) return;
    const { primary: keys, moondream, roboflow, roboflowModel, mapillaryKey, mapsKey } = this._collectModalAiPayload();
    const activeCount = Object.values(keys).filter(Boolean).length;
    const supportCount = (moondream ? 1 : 0) + (roboflow ? 1 : 0);
    if (activeCount === 0 && supportCount === 0 && !mapsKey && !mapillaryKey) {
      alert("Ingrese al menos una API Key gratuita o pulse Limpiar para usar solo Visión CV Local.");
      return;
    }

    this._isSavingKeys = true;
    try {
      const storedBundle = { ...keys, moondream, roboflow, roboflowModel };
      localStorage.setItem('hvac_ai_keys', JSON.stringify(storedBundle));
      if (mapillaryKey) localStorage.setItem('hvac_mapillary_api_key', mapillaryKey);
      else localStorage.removeItem('hvac_mapillary_api_key');
      if (mapsKey) localStorage.setItem('hvac_maps_api_key', mapsKey);
      else localStorage.removeItem('hvac_maps_api_key');
      if (keys.gemini) localStorage.setItem('hvac_gemini_api_key', keys.gemini);
      else localStorage.removeItem('hvac_gemini_api_key');

      const sumEl = document.getElementById("multiAiSummaryBadge");
      if (sumEl) sumEl.textContent = `${activeCount} Roles IA${supportCount > 0 ? ` + ${supportCount} Soporte` : ''}`;
      this.updateGeminiButtonLabel();
      HVACMapManager._showToast(`⚡ Sincronizando ${activeCount} Roles + ${supportCount} API(s) Soporte Dudas...`);

      try {
        const syncResp = await fetch('/api/sync-ai-keys', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            ...keys,
            moondream,
            roboflow,
            roboflow_model: roboflowModel,
            mapillary: mapillaryKey,
            maps: mapsKey,
            replace: false
          })
        });
        if (!syncResp.ok) {
          HVACMapManager._showToast(`⚠️ Error sincronizando llaves con bóveda (HTTP ${syncResp.status}).`);
        }
      } catch (e) {
        HVACMapManager._showToast("⚠️ No se pudo conectar con /api/sync-ai-keys.");
      }

      await this.optimizeAllAiApis(true);
      this.closeGeminiModal();
    } finally {
      this._isSavingKeys = false;
    }
  },

  saveGeminiKey() {
    this.saveAllAiKeys();
  },

  async optimizeAllAiApis(silent = false) {
    const { primary: keys, moondream, roboflow, roboflowModel, mapillaryKey } = this._collectModalAiPayload();
    const payload = { ...keys, moondream, roboflow, roboflow_model: roboflowModel, mapillary: mapillaryKey };
    ['gemini', 'groq', 'openrouter', 'mistral', 'moondream', 'roboflow', 'mapillary'].forEach(p => {
      const el = document.getElementById(`status-${p}`);
      const hasSrv = this.activeStats?.apiTelemetry?.[p]?.configured;
      if (el) el.textContent = (payload[p] || hasSrv) ? '⚡ Consultando catálogo en vivo y calibrando visión HD...' : '⚪ No configurada';
    });
    try {
      const resp = await fetch('/api/optimize-ai-configs', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
      });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const data = await resp.json();
      if (data.status === 'success' && data.results) {
        let okCount = 0;
        Object.entries(data.results).forEach(([prov, res]) => {
          const el = document.getElementById(`status-${prov}`);
          if (!el) return;
          if (!res.configured) {
            el.className = 'text-[10px] text-slate-400';
            el.textContent = '⚪ No configurada';
          } else if (res.ok) {
            okCount++;
            el.className = 'text-[10px] text-emerald-400 font-semibold';
            el.textContent = `✅ ${res.detail}`;
          } else {
            el.className = 'text-[10px] text-amber-300 font-semibold';
            el.textContent = `⚠️ ${res.detail}`;
          }
        });
        await this.refreshActiveLearningStats();
        if (!silent) {
          HVACMapManager._showToast(`✅ ${okCount} API(s) calibradas en vivo (Roles + Soporte Dudas).`);
        }
      } else if (!silent) {
        HVACMapManager._showToast(`⚠️ ${data.message || 'No se pudieron optimizar las APIs.'}`);
      }
    } catch (e) {
      if (!silent) HVACMapManager._showToast(`⚠️ Error optimizando APIs Multi-IA (${e.message || 'red'}).`);
    }
  },

  async testAllAiKeys() {
    const { primary: keys, moondream, roboflow, roboflowModel, mapillaryKey } = this._collectModalAiPayload();
    const payload = { ...keys, moondream, roboflow, roboflow_model: roboflowModel, mapillary: mapillaryKey };
    ['gemini', 'groq', 'openrouter', 'mistral', 'moondream', 'roboflow', 'mapillary'].forEach(p => {
      const el = document.getElementById(`status-${p}`);
      const hasSrv = this.activeStats?.apiTelemetry?.[p]?.configured;
      if (el) el.textContent = (payload[p] || hasSrv) ? '⏳ Probando conexión en vivo...' : '⚪ Opcional (sin key)';
    });
    try {
      const resp = await fetch('/api/test-ai-keys', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
      });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const data = await resp.json();
      if (data.status === 'success' && data.results) {
        Object.entries(data.results).forEach(([prov, res]) => {
          const el = document.getElementById(`status-${prov}`);
          if (!el) return;
          if (!res.configured) {
            el.className = 'text-[10px] text-slate-400';
            el.textContent = '⚪ No configurada';
          } else if (res.ok) {
            el.className = 'text-[10px] text-emerald-400 font-semibold';
            el.textContent = `✅ ${res.detail}`;
          } else {
            el.className = 'text-[10px] text-red-400 font-semibold';
            el.textContent = `❌ ${res.detail}`;
          }
        });
        await this.refreshActiveLearningStats();
        HVACMapManager._showToast('✅ Verificación en vivo de APIs completada.');
      }
    } catch (e) {
      HVACMapManager._showToast(`⚠️ Error verificando llaves Multi-IA (${e.message || 'red'}).`);
    }
  },

  async retrainAndExportYolo() {
    const el = document.getElementById('status-roboflow');
    if (el) {
      el.className = 'text-[10px] text-cyan-300 font-semibold';
      el.textContent = '⏳ Minando negativos duros por azotea, reentrenando ONNX/RBF y generando Dataset YOLOv8...';
    }
    try {
      const resp = await fetch('/api/active-learn/export-yolo', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({})
      });
      const data = await resp.json();
      if (resp.ok && data.status === 'success') {
        await this.refreshActiveLearningStats();
        if (el) {
          el.className = 'text-[10px] text-emerald-300 font-semibold';
          el.innerHTML = `✅ Reentrenado: <strong>${data.mlAccuracyPct}%</strong> OOF (${data.negRejectionPct}% rechazo F.P.) · ${data.trainImages + data.valImages} imgs YOLO · <a href="/api/active-learn/download-yolo.zip" class="underline text-cyan-300">Descargar ZIP (${data.zipSizeKb} KB)</a>`;
        }
        HVACMapManager._showToast(`🧠 ML reentrenado (${data.mlAccuracyPct}% OOF) + Dataset YOLO (${data.trainImages + data.valImages} imgs) listo.`);
      } else {
        const msg = data.message || `HTTP ${resp.status}`;
        if (el) { el.className = 'text-[10px] text-amber-300 font-semibold'; el.textContent = `⚠️ ${msg}`; }
      }
    } catch (e) {
      if (el) { el.className = 'text-[10px] text-rose-400'; el.textContent = `❌ ${e.message || 'Error de red'}`; }
    }
  },

  async uploadRoboflowDataset() {
    const { roboflow, roboflowModel } = this._collectModalAiPayload();
    const el = document.getElementById('status-roboflow');
    if (!roboflow) {
      HVACMapManager._showToast('⚠️ Pega tu Roboflow API Key primero para subir el dataset.');
      return;
    }
    if (el) {
      el.className = 'text-[10px] text-cyan-300 font-semibold';
      el.textContent = '⏳ Exportando recortes Z21 (RTUs + negativos duros) a Roboflow...';
    }
    try {
      const resp = await fetch('/api/roboflow/upload-and-train', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ roboflow, roboflow_model: roboflowModel || 'hvac-detection/1' })
      });
      const data = await resp.json();
      if (resp.ok && data.status === 'success') {
        if (el) {
          el.className = 'text-[10px] text-emerald-400 font-semibold';
          el.textContent = `✅ ${data.detail}`;
        }
        HVACMapManager._showToast(`🚀 Roboflow: +${data.uploadedPos} RTUs y +${data.uploadedNegNull} negativos subidos.`);
      } else {
        const msg = data.message || data.detail || `HTTP ${resp.status}`;
        if (el) {
          el.className = 'text-[10px] text-amber-300 font-semibold';
          el.textContent = `⚠️ ${msg}`;
        }
        HVACMapManager._showToast(`⚠️ Roboflow Dataset: ${msg}`);
      }
    } catch (e) {
      if (el) el.textContent = `❌ ${e.message || 'Error de red'}`;
    }
  },

  clearGeminiKey() {
    localStorage.removeItem('hvac_gemini_api_key');
    localStorage.removeItem('hvac_ai_keys');
    localStorage.removeItem('hvac_maps_api_key');
    localStorage.removeItem('hvac_mapillary_api_key');
    fetch('/api/sync-ai-keys', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ replace: true })
    }).catch(() => {});
    ['geminiApiKeyInput', 'groqApiKeyInput', 'openrouterApiKeyInput', 'mistralApiKeyInput', 'mapillaryApiKeyInput', 'mapsApiKeyInput', 'moondreamApiKeyInput', 'roboflowApiKeyInput'].forEach(id => {
      const el = document.getElementById(id);
      if (el) el.value = '';
    });
    const rfmEl = document.getElementById('roboflowModelInput');
    if (rfmEl) rfmEl.value = 'hvac-detection/1';
    ['gemini', 'groq', 'openrouter', 'mistral', 'moondream', 'roboflow', 'mapillary'].forEach(p => {
      const el = document.getElementById(`status-${p}`);
      if (el) { el.className = 'text-[10px] text-slate-400'; el.textContent = ''; }
    });
    this.updateGeminiButtonLabel();
    this.closeGeminiModal();
    HVACMapManager._showToast("🤖 Modo CV Precisión + IA Activa Local restaurado.");
  },

  updateGeminiButtonLabel() {
    const lbl = document.getElementById("geminiBtnLabel");
    if (!lbl) return;
    const keys = this.getStoredAiKeys();
    const sup = this.getStoredSupportKeys();
    let count = Object.values(keys).filter(Boolean).length;
    let supCount = (sup.moondream ? 1 : 0) + (sup.roboflow ? 1 : 0);
    if (count === 0 && this.activeStats) {
      count = (this.activeStats.serverAiProviders || []).length || (this.activeStats.hasServerGeminiKey ? 1 : 0);
    }
    if (supCount === 0 && this.activeStats && this.activeStats.supportProviders) {
      supCount = this.activeStats.supportProviders.length;
    }
    const alCount = this.activeStats ? (this.activeStats.positiveCount + this.activeStats.negativeCount) : 0;
    const supSuffix = supCount > 0 ? ` +${supCount}S` : '';
    if (count >= 2) {
      lbl.textContent = `Super Consenso (${count}${supSuffix})`;
    } else if (count === 1) {
      lbl.textContent = `Visión IA ON${supSuffix}`;
    } else if (supCount > 0) {
      lbl.textContent = `Soporte Dudas (${supCount})`;
    } else if (alCount > 0) {
      lbl.textContent = `IA Activa (${alCount})`;
    } else {
      lbl.textContent = "IA Activa";
    }
  },

  toggleMapToolsPopover(forceState = null) {
    const pop = document.getElementById("mapToolsPopover");
    if (!pop) return;
    if (forceState === true) pop.classList.remove("hidden");
    else if (forceState === false) pop.classList.add("hidden");
    else pop.classList.toggle("hidden");
  },

  wizardStep: 1,

  openWizardModal() {
    this.wizardStep = 1;
    const chk = document.getElementById("wizardDontShowCheck");
    if (chk) chk.checked = localStorage.getItem('hvac_wizard_done') === '1';
    this.renderWizardStep();
    const modal = document.getElementById("startupWizardModal");
    if (modal) modal.classList.add("open");
  },

  closeWizardModal() {
    const chk = document.getElementById("wizardDontShowCheck");
    if (chk && chk.checked) {
      localStorage.setItem('hvac_wizard_done', '1');
    } else if (chk && !chk.checked) {
      localStorage.removeItem('hvac_wizard_done');
    }
    const modal = document.getElementById("startupWizardModal");
    if (modal) modal.classList.remove("open");
  },

  wizardPrevStep() {
    if (this.wizardStep > 1) {
      this.wizardStep -= 1;
      this.renderWizardStep();
    }
  },

  wizardNextStep() {
    if (this.wizardStep < 4) {
      this.wizardStep += 1;
      this.renderWizardStep();
    } else {
      this.closeWizardModal();
    }
  },

  renderWizardStep() {
    const body = document.getElementById("wizardStepContent");
    const prev = document.getElementById("wizardBtnPrev");
    const next = document.getElementById("wizardBtnNext");
    if (!body) return;

    const steps = {
      1: {
        badge: "PASO 1 DE 4 • SELECCIÓN",
        title: "1. Selecciona cualquier edificio o haz clic directo en un techo",
        text: "Explora los más de 1,600 edificios de Somerset NJ en la lista izquierda (con filtros Sin Revisar / Guardados), haz clic sobre cualquier techo en el mapa o desplaza el visor hacia cualquier propiedad."
      },
      2: {
        badge: "PASO 2 DE 4 • SUPER CONSENSO MULTI-IA",
        title: "2. Conecta tus APIs gratuitas para Super Consenso en 3 Fases",
        text: "Pulsa <strong>✨ IA Activa</strong> y agrega tus APIs gratuitas (Gemini, Groq, OpenRouter, Mistral). En cada edificio, todas analizan por separado en Zoom 21, debaten diferencias (evitando confundir sombras solares o accesorios) y reconfirman en conjunto.",
        extraBtn: `<button onclick="HVACApp.closeWizardModal(); HVACApp.openGeminiModal();" class="mt-2 px-3 py-1.5 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-white font-bold text-[11px] transition">✨ Conectar mis APIs ahora →</button>`
      },
      3: {
        badge: "PASO 3 DE 4 • AUDITORÍA EN ZOOM 21",
        title: "3. Escanea, acerca en Zoom 21 y valida con ✓ / ✕",
        text: "Pulsa <strong>2. 🔍 Escanear</strong> para obtener contacto completo del edificio y detectar unidades tipo paquete. Haz clic sobre cualquier círculo verde para acercarte en Zoom 21: pulsa <strong>✓</strong> para confirmar, <strong>✕</strong> para enseñarle a la IA qué sombras/tragaluces ignorar, o <strong>3. ⭕ + Círculo</strong> para agregar equipos faltantes."
      },
      4: {
        badge: "PASO 4 DE 4 • GUARDAR Y APRENDER",
        title: "4. Pulsa 💾 Guardar para entrenar la IA y conservar tu progreso",
        text: "Al pulsar <strong>4. 💾 Guardar</strong>, la herramienta guarda el edificio y el contacto, y entrena inmediatamente la IA con todos tus círculos positivos para mejorar automáticamente los próximos escaneos."
      }
    };

    const st = steps[this.wizardStep] || steps[1];
    body.innerHTML = `
      <div class="flex items-center justify-between">
        <span class="text-[10px] font-bold px-2 py-0.5 rounded bg-emerald-950/70 text-emerald-300 border border-emerald-700/40">${st.badge}</span>
        <div class="flex gap-1">
          ${[1,2,3,4].map(n => `<span class="w-5 h-1.5 rounded-full ${n === this.wizardStep ? 'bg-emerald-400' : 'bg-slate-700'}"></span>`).join('')}
        </div>
      </div>
      <h4 class="text-sm font-extrabold text-white">${st.title}</h4>
      <p class="text-slate-300 leading-relaxed">${st.text}</p>
      ${st.extraBtn || ''}
    `;

    if (prev) prev.style.visibility = this.wizardStep > 1 ? 'visible' : 'hidden';
    if (next) next.textContent = this.wizardStep < 4 ? 'Siguiente →' : '✅ Comenzar Auditoría';
  },

  scrollToMobileSection(section) {
    const mapSel = section === 'map'
      ? '.map-viewport-container'
      : (section === 'drawer' ? '#prospectDrawerContent' : '.sidebar-buildings');
    const el = document.querySelector(mapSel);
    if (!el) return;
    if (section === 'map') {
      window.scrollTo({ top: 0, behavior: 'smooth' });
      return;
    }
    const targetTop = Math.max(0, el.getBoundingClientRect().top + window.scrollY - 6);
    window.scrollTo({ top: targetTop, behavior: 'smooth' });
  },

  locateUserOnMap() {
    if (!navigator.geolocation) {
      HVACMapManager._showToast('⚠️ Tu navegador o teléfono no soporta geolocalización.');
      return;
    }
    HVACMapManager._showToast('📍 Obteniendo tu ubicación GPS precisa...');
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        const { latitude, longitude, accuracy } = pos.coords;
        HVACMapManager.showGpsLocation(latitude, longitude, accuracy);
        HVACMapManager._showToast(`📍 GPS activo (±${Math.round(accuracy || 10)}m) — seleccionando techo cercano...`);
        this.selectAreaOnMap(latitude, longitude);
      },
      (err) => {
        HVACMapManager._showToast(`⚠️ No se pudo obtener GPS (${err.message || 'permiso denegado'}).`);
      },
      { enableHighAccuracy: true, timeout: 10000, maximumAge: 15000 }
    );
  }
};

window.HVACApp = HVACApp;

window.addEventListener("DOMContentLoaded", () => {
  HVACApp.init();
});
