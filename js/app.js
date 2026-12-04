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
  activeSort: 'potential',
  activeCardId: null,
  isFullScanning: false,
  _scanSeq: 0,
  _fullScanAbortController: null,
  _lastDrawerBuildingId: null,
  _unitActionLocks: new Set(),
  _hitRateEscHandler: null,

  async init() {
    console.log("Iniciando HVAC Locator Tool con Capa Arquitectónica + Visión CV...");

    HVACMapManager.initMap("map");
    this._initMobileView();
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
    this._refreshPreidentBadge();
    this._schedulePreidentBackgroundRefresh();

    // Seleccionar primer inmueble destacado por defecto (sin animación de brinco inicial)
    if (this.filteredBuildings.length > 0) {
      const target = this.filteredBuildings.find(b => b.id === 'somerset-pierce-270') || this.filteredBuildings[0];
      this.selectBuilding(target.id, false, { immediate: true });
    }

    // Inicializar DrawerManager modular
    if (window.DrawerManager) {
      this.drawerManager = new window.DrawerManager(this);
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
          contact: { ...(au.contact || {}), outreachContacts: this._normalizeOutreachContacts((au.contact || {}).outreachContacts) },
          buildingMetrics: au.buildingMetrics || { totalSqFt: 25000, roofSqFt: 20000, roofMembrane: 'Cubierta Auditada' },
          hvacSummary: au.hvacSummary || { totalUnits: mergedUnits.length, totalTonnage: 0, estimatedPipelineValue: 0, annualMaintenanceContractEst: 0 },
          preAuditRTUs: mergedUnits
        };
        this.allBuildings.unshift(b);
      } else {
        if (au.name && !/#\d{4,}/.test(String(au.name)) && (!b.name || b.name.startsWith('Edificio') || b.name.startsWith('Inmueble') || /#\d{4,}/.test(String(b.name)))) {
          b.name = au.name;
        }
        if (au.address && (!b.address || b.address.startsWith('Somerset Corridor'))) {
          b.address = au.address;
        }
        if (mergedUnits.length > 0 || (au.confirmedUnits && au.confirmedUnits.length === 0 && au.auditStatus === 'saved')) {
          b.preAuditRTUs = mergedUnits;
        }
        if (au.contact) {
          b.contact = { ...b.contact, ...au.contact };
          if (au.contact.outreachContacts !== undefined) {
            b.contact.outreachContacts = this._normalizeOutreachContacts(au.contact.outreachContacts);
          }
        }
        if (au.hvacSummary) b.hvacSummary = { ...b.hvacSummary, ...au.hvacSummary, pendingCVScan: false };
        if (au.roofPolygon) b.roofPolygon = au.roofPolygon;
        if (au.roofPartsPolygons) b.roofPartsPolygons = au.roofPartsPolygons;
      }
      const reCap = this.summarizeBuildingCapacity(b);
      b.hvacSummary = {
        ...(b.hvacSummary || {}),
        totalUnits: reCap.totalUnits,
        totalTonnage: reCap.allN0N1 && reCap.tonnageRange ? reCap.tonnageRange.min : null,
        tonnageRange: reCap.tonnageRange,
        capacityText: reCap.headlineText,
        estimatedPipelineValue: reCap.pipelineVal,
        annualMaintenanceContractEst: reCap.pmVal,
        capacityMethod: reCap.bestMethod,
        capacityStatus: reCap.bestStatus
      };
      b.trainingMarkers = au.trainingMarkers || [];
      b.imageTelemetry = au.imageTelemetry || null;
      if (au.evidenceSnapshot) b.evidenceSnapshot = au.evidenceSnapshot;
      if (au.isHoldout !== undefined) b.isHoldout = !!au.isHoldout;
      const scannedWithZero = Boolean(au.hvacSummary && au.hvacSummary.pendingCVScan === false && (b.preAuditRTUs || []).length === 0 && !(au.doubtfulUnits || []).length);
      b.noEquipment = au.noEquipment !== undefined ? !!au.noEquipment : scannedWithZero;
      b.auditStatus = au.auditStatus || 'saved';
      b.countConfirmed = !!au.countConfirmed;
      b.countConfirmedAt = au.countConfirmedAt || null;
      b.confirmedCount = au.confirmedCount != null ? au.confirmedCount : null;
      b.countEvidence = au.countEvidence || null;
      b.countNote = au.countNote || '';
      // Flujo comercial: 3 aprobaciones manuales. Procesado = 3/3, si no, En trabajo.
      b.workflowChecks = this._normalizeWorkflowChecks(au.workflowChecks);
      // La etapa se recalcula desde los checks: un registro legado con 0 aprobaciones
      // no debe quedar «en trabajo» aunque guarde workflowStatus antiguo.
      b.workflowStatus = this._deriveWorkflowStatus(b.workflowChecks, true);
      b.processed = b.workflowStatus === 'processed';
      const wfTimes = Object.values(b.workflowChecks).map(x => x.approvedAt || 0);
      b.processedAt = wfTimes.length ? (Math.max(...wfTimes, b.updatedAt || 0) || null) : null;
      b.photoEvidence = this._normalizePhotoEvidence(au.photoEvidence || b.photoEvidence);
      b.commercialDossier = {
        dataOrigin: 'app', appNotes: '', ownResearch: '', clientSummary: '', updatedAt: null,
        ...(au.commercialDossier || {})
      };
      // Un conteo real también es un conteo listo, aunque el registro legado no traiga countConfirmed.
      const confirmedNow = (b.preAuditRTUs || []).filter(u => !!u.confirmed).length;
      b.countReady = !!b.countConfirmed || confirmedNow > 0;
      b.countReadyCount = b.confirmedCount != null ? b.confirmedCount : confirmedNow;
    });
  },

  _normalizeWorkflowChecks(raw) {
    const src = (raw && typeof raw === 'object') ? raw : {};
    const out = {};
    ['count', 'contact', 'photos'].forEach(key => {
      const item = (src[key] && typeof src[key] === 'object') ? src[key] : {};
      out[key] = {
        approved: !!item.approved,
        approvedAt: Number.isFinite(Number(item.approvedAt)) && item.approvedAt ? Number(item.approvedAt) : null,
        source: String(item.source || 'manual'),
        note: String(item.note || '')
      };
    });
    return out;
  },

  _deriveWorkflowStatus(checks, hasRecord) {
    const n = Object.values(checks || {}).filter(x => x && x.approved).length;
    // Etapas excluyentes: sin aprobaciones no se está «en trabajo», aunque haya auditoría guardada.
    if (!hasRecord || n === 0) return 'unreviewed';
    return n === 3 ? 'processed' : 'in_progress';
  },

  /** Etapa única y excluyente de cada edificio para chips, tarjetas y «Mis estudios». */
  _stageOf(b) {
    if (!b) return 'all';
    if (b.noEquipment) return 'noequipment';
    if (b.processed || b.workflowStatus === 'processed') return 'processed';
    const checks = this._normalizeWorkflowChecks(b.workflowChecks);
    if (b.workflowStatus === 'in_progress' || Object.values(checks).some(x => x.approved)) return 'work';
    return 'unprocessed';
  },

  _isLegacyStreetViewUrl(url) {
    const s = String(url || '').trim().toLowerCase();
    if (!s || !/^https?:\/\//i.test(s)) return true;
    return (s.includes('layer=c') && s.includes('cbll=')) ||
      (!s.includes('map_action=pano') && !s.includes('/@?') && !s.includes('/@') && !s.includes('maps.app.goo.gl') && !s.includes('pano='));
  },

  _normalizePhotoEvidence(raw) {
    const src = (raw && typeof raw === 'object') ? raw : {};
    const seen = new Set();
    const photos = [];
    (Array.isArray(src.photos) ? src.photos : []).forEach(item => {
      if (typeof item !== 'string') return;
      const url = item.trim();
      if (!/^https?:\/\//i.test(url) || seen.has(url)) return;
      seen.add(url);
      photos.push(url);
    });
    const rawStreet = String(src.streetViewUrl || '').trim();
    const street = (/^https?:\/\//i.test(rawStreet) && !this._isLegacyStreetViewUrl(rawStreet)) ? rawStreet : '';
    const svRev = !!src.streetViewReviewed;
    const svRevAt = Number.isFinite(Number(src.streetViewReviewedAt)) && src.streetViewReviewedAt ? Number(src.streetViewReviewedAt) : null;
    return {
      photos: photos.slice(0, 24),
      streetViewUrl: street,
      streetViewReviewed: svRev,
      streetViewReviewedAt: svRev ? svRevAt : null
    };
  },

  _normalizeOutreachContacts(raw) {
    const out = [];
    (Array.isArray(raw) ? raw : []).forEach(item => {
      if (!item || typeof item !== 'object') return;
      const str = v => String(v == null ? '' : v).trim().slice(0, 200);
      const rec = {
        id: str(item.id) || `manual-${Date.now()}-${out.length}`,
        category: str(item.category) || 'Otro',
        name: str(item.name),
        role: str(item.role),
        email: str(item.email),
        phone: str(item.phone),
        website: str(item.website),
        note: str(item.note),
        source: str(item.source) || 'Añadido manualmente',
        createdAt: Number.isFinite(Number(item.createdAt)) ? Number(item.createdAt) : null
      };
      if (!rec.name && !rec.email && !rec.phone && !rec.website) return;
      if (out.some(x => this._outreachKey(x) === this._outreachKey(rec))) return;
      out.push(rec);
    });
    return out.slice(0, 24);
  },

  _outreachKey(entry) {
    return [
      String((entry && entry.email) || '').trim().toLowerCase(),
      String((entry && entry.phone) || '').replace(/\D/g, ''),
      String((entry && entry.name) || '').trim().toLowerCase()
    ].filter(Boolean).join('|');
  },

  /** Contactos posibles para acercamiento: derivados de fuentes reales + añadidos a mano. Nunca inventa datos. */
  buildOutreachContacts(b) {
    const c = (b && b.contact) || {};
    const fp = c.fieldProvenance || {};
    const out = [];
    const add = entry => {
      if (!this._outreachKey(entry)) return;
      const idx = out.findIndex(x => this._outreachKey(x) === this._outreachKey(entry));
      if (idx >= 0) {
        // Un contacto añadido a mano prevalece sobre el mismo dato detectado.
        if (entry.manual) out[idx] = entry;
        return;
      }
      out.push(entry);
    };
    const usable = v => {
      const s = String(v || '').trim();
      return s && !/pendiente|buscando|no listado|no encontrado|consultar|directorio somerset|audit-prospect/i.test(s);
    };
    if (usable(c.propertyManager) && !/administrador de planta/i.test(c.propertyManager)) {
      add({ category: 'Personas', name: c.propertyManager, role: c.decisionMakerTitle || 'Responsable / propietario', source: (fp.ownerName && fp.ownerName.source) || 'Base local / OSM' });
    }
    if (usable(c.leasingCompany) && !/propietario comercial/i.test(c.leasingCompany)) {
      add({ category: 'Organizaciones', name: c.leasingCompany, role: 'Propietario / operador', source: (fp.operator && fp.operator.source) || 'Catastro NJ / OSM' });
    }
    (Array.isArray(c.decisionMakers) ? c.decisionMakers : []).forEach(dm => {
      if (!dm || !usable(dm.name)) return;
      add({
        category: 'Personas', name: dm.name, role: dm.title || 'Contacto',
        source: dm.source || 'Sitio web / datos públicos',
        verified: !!dm.verified, needsReview: !!dm.needsHumanReview, profileUrl: dm.profileUrl || ''
      });
    });
    if (usable(c.email) && String(c.email).includes('@')) {
      add({ category: 'Correos electrónicos', name: '', email: c.email, role: 'Correo detectado', source: (fp.email && fp.email.source) || 'Fuentes públicas' });
    }
    [c.phone, c.altPhone].forEach((p, i) => {
      if (!usable(p)) return;
      add({ category: 'Teléfonos', name: '', phone: p, role: i === 0 ? 'Teléfono principal' : 'Línea alterna', source: (fp.phone && fp.phone.source) || 'Fuentes públicas' });
    });
    if (usable(c.website) && /^https?:\/\//i.test(c.website)) {
      add({ category: 'Web y enlaces', name: '', website: c.website, role: 'Sitio web / ficha', source: (fp.website && fp.website.source) || 'Fuentes públicas' });
    }
    this._normalizeOutreachContacts(c.outreachContacts).forEach(item => {
      add({ ...item, category: item.category || 'Añadidos a mano', source: item.source || 'Añadido manualmente', manual: true });
    });
    const order = ['Personas', 'Organizaciones', 'Correos electrónicos', 'Teléfonos', 'Web y enlaces', 'Añadidos a mano'];
    return out.sort((a, b2) => {
      const oa = order.indexOf(a.category);
      const ob = order.indexOf(b2.category);
      return (oa < 0 ? 99 : oa) - (ob < 0 ? 99 : ob);
    });
  },

  _workflowApprovedCount(b) {
    return Object.values(this._normalizeWorkflowChecks(b && b.workflowChecks)).filter(x => x.approved).length;
  },

  /** Los edificios marcados «sin equipos» se ocultan por defecto; el interruptor los devuelve a la vista. */
  _showNoEquipment() {
    const el = document.getElementById("showNoEquipmentToggle");
    return el ? !!el.checked : false;
  },

  async toggleNoEquipmentFlag() {
    const b = this.currentBuilding;
    if (!b) return;
    if (!b.noEquipment && this.countRooftopCircles(b) > 0) {
      HVACMapManager._showToast("⚠️ No se puede marcar: hay círculos de RTU en la azotea. Bórralos primero.");
      return;
    }
    b.noEquipment = !b.noEquipment;
    if (b.noEquipment) b.doubtfulUnits = [];
    this.renderProspectDrawer(b);
    this.applyFilters();
    this.renderGlobalStats();
    HVACMapManager._showToast(b.noEquipment
      ? "🚫 Marcado sin equipos · oculto del trabajo y de estadísticas"
      : "↩️ Marca quitada · vuelve a la cola");
    try {
      await fetch('/api/set-no-equipment', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ buildingId: b.id, noEquipment: !!b.noEquipment, name: b.name || '' })
      });
    } catch (e) {
      console.warn('No se pudo persistir la marca sin equipos:', e);
    }
  },

  /** Potencial rápido: conteo real si hay círculos; si no, rango por huella (mismo criterio proxy del Radar). */
  _isMobileViewport() {
    return window.matchMedia("(max-width: 767px)").matches;
  },

  _initMobileView() {
    if (!this._mobileView) this._mobileView = "map";
    this._syncMobileView();
  },

  _syncMobileView() {
    const body = document.body;
    body.classList.remove("mobile-view-map", "mobile-view-drawer", "mobile-view-buildings");
    if (this._isMobileViewport()) {
      const view = this._mobileView || "map";
      body.classList.add(`mobile-view-${view}`);
      this._setActiveMobileNav(view === "buildings" ? "buildings" : view);
    } else {
      this._setActiveMobileNav(null);
    }
  },

  _setActiveMobileNav(view) {
    document.querySelectorAll('[data-mobile-nav]').forEach(btn => {
      const on = view && btn.getAttribute('data-mobile-nav') === view;
      btn.classList.toggle('active', !!on);
    });
  },

  _potentialUnits(b) {
    const circles = (b && b.preAuditRTUs || []).filter(u => u && u.coordinates
      && Number.isFinite(Number(u.coordinates.lat)) && Number.isFinite(Number(u.coordinates.lon))).length;
    if (circles > 0) return { min: circles, max: circles, mid: circles, basis: 'conteo círculos' };
    const roof = Number((b && b.buildingMetrics && b.buildingMetrics.roofSqFt) || (b && b.roofSqFt) || 0);
    if (!Number.isFinite(roof) || roof <= 0) return { min: 0, max: 0, mid: 0, basis: 'sin huella' };
    const lo = Math.max(1, Math.min(40, Math.round(roof / 4000)));
    const hi = Math.max(lo, Math.min(40, Math.round(roof / 2500)));
    return { min: lo, max: hi, mid: (lo + hi) / 2, basis: 'proxy N3' };
  },

  _defaultStreetViewUrl(b) {
    if (b && b.streetViewUrl && !this._isLegacyStreetViewUrl(b.streetViewUrl)) return b.streetViewUrl;
    if (b && b.contact && b.contact.streetViewUrl && !this._isLegacyStreetViewUrl(b.contact.streetViewUrl)) return b.contact.streetViewUrl;
    const c = (b && b.coordinates) || {};
    const lat = Number(c.lat);
    const lon = Number(c.lon);
    if (!Number.isFinite(lat) || !Number.isFinite(lon)) return '';
    return `https://www.google.com/maps/@?api=1&map_action=pano&viewpoint=${lat},${lon}&pitch=4&fov=85`;
  },

  _wfEsc(v) {
    return String(v == null ? '' : v).replace(/[&<>"']/g, ch => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
    }[ch]));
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
          const traps = Array.isArray(ev.trapWarnings) && ev.trapWarnings.length ? ev.trapWarnings.join(' · ') : 'sin trampas registradas';
          evoEl.innerHTML = `
            <div class="font-bold text-emerald-300 mb-0.5">Ajustes internos autocalibrados — no se editan a mano</div>
            Gen v${ev.generation || 1} • Madurez: <strong>${ev.maturityPct || 0}%</strong> • Precisión est.: <strong>${ev.estimatedAccuracyPct || 74}%</strong> • Sesiones: <strong>${trainCount}</strong><br>
            ${mlLine}
            Pesos → Fans×${aw.fan_weight || 1.0} | Sombra×${aw.shadow_weight || 1.0} | Rect×${aw.rect_weight || 1.0} | Contraste×${aw.contrast_weight || 1.0} | Similitud×${aw.al_similarity_gain || 1.0}<br>
            Umbral adaptativo: ${aw.score_threshold_offset >= 0 ? '+' : ''}${aw.score_threshold_offset || 0} | Área aprendida: ${aw.learned_area_mean || 68}±${aw.learned_area_std || 42} ft² | Rechazo neg. ≥${aw.min_similarity_neg || 0.72}<br>
            Trampas: ${traps}<br>
            <span class="text-slate-400">Se recalculan solos con auditoría, Captcha y consenso. Bóveda: ${data.vaultPath || 'Local + Perfil Usuario'}</span>
          `;
        }

        this.renderLiveApiTelemetry();
        this._refreshAiDiagnosticHub();
        this.updateGeminiButtonLabel();
      }
    } catch (e) {}
  },

  _hitRateFigures() {
    const st = this.activeStats || {};
    const rm = st.recognitionMetrics || {};
    const ev = st.selfEvolution || {};
    const overall = Number(rm.overallAccuracyPct ?? ev.estimatedAccuracyPct ?? 74.0);
    const baseline = Number(rm.baselinePct ?? 62.0);
    const delta = Number(rm.improvementDeltaPct ?? Math.max(0, overall - baseline)).toFixed(1);
    return {
      overall,
      delta,
      barW: Math.max(12, Math.min(100, Math.round(overall))),
      mlAcc: Number(rm.mlAccuracyPct ?? overall),
      capHit: Number(rm.captchaHitRatePct ?? overall),
      fieldHit: rm.fieldHitRatePct,
      negRej: Number(rm.negRejectionPct ?? 80.0),
      sess: st.trainingSessionsCount || 0,
      rm,
      ev
    };
  },

  _renderContinuousHitRateHTML() {
    const f = this._hitRateFigures();
    return `
      <button type="button" onclick="HVACApp.toggleHitRateCard(this)"
        class="mt-2 w-full min-h-[34px] flex items-center gap-2 px-2 py-1 rounded-lg bg-slate-900/95 hover:bg-slate-800 border border-emerald-500/35 text-left transition-colors"
        title="Consultar detalle de Mejora Continua &amp; Hit Rate Real">
        <span class="text-[12px] text-emerald-300 shrink-0">📈</span>
        <span class="flex-1 min-w-0">
          <span class="flex items-center justify-between gap-2">
            <span class="text-[10px] font-bold uppercase tracking-wide text-emerald-300 truncate">Hit Rate Real</span>
            <span class="text-[10px] font-extrabold font-mono text-white tabular-nums whitespace-nowrap">${f.overall.toFixed(1)}% <span class="text-emerald-400">(+${f.delta}%)</span></span>
          </span>
          <span class="block h-1.5 mt-1 bg-slate-800 rounded-full overflow-hidden border border-slate-700/70">
            <span class="block h-full bg-gradient-to-r from-emerald-500 via-cyan-400 to-sky-400 transition-all duration-500" style="width: ${f.barW}%"></span>
          </span>
        </span>
        <span class="text-[10px] text-slate-400 shrink-0">▾</span>
      </button>
    `;
  },

  _renderHitRateDetailHTML(opts = {}) {
    const embedded = !!(opts && opts.embedded);
    const f = this._hitRateFigures();
    const rm = f.rm;
    const ho = rm.holdout || {};
    const hoCnt = Number(ho.count || 0);
    const hoBm = ho.lastBenchmark || null;
    const hoIsQa = Boolean(hoBm && Array.isArray(hoBm.perBuilding) && hoBm.perBuilding.some(pb => String(pb.buildingId || '').startsWith('qa-')));
    const hoIsValid = Boolean(hoCnt > 0 && hoBm && hoBm.evaluatedBuildings > 0 && hoBm.isValid !== false && !hoIsQa);
    const ch = rm.contactHoldout || {};
    const chCnt = Number(ch.count || 0);
    const chBm = this._lastContactBenchmark || ch.lastBenchmark || null;
    const chReady = chCnt >= 10;
    const chRangeTxt = (chReady && chBm && chBm.precisionRangeText) ? chBm.precisionRangeText : `${chCnt}/10 marcados · medición pendiente`;
    return `
      <div class="${embedded ? 'space-y-2' : 'p-3 space-y-2'}">
        <div class="flex items-center justify-between gap-2">
          <span class="text-[10px] font-bold uppercase tracking-wider text-emerald-300">📈 Mejora Continua &amp; Hit Rate Real</span>
          ${embedded ? '' : '<button type="button" onclick="HVACApp.closeHitRateCard()" class="text-slate-500 hover:text-slate-200 text-xs px-1.5" aria-label="Cerrar">✕</button>'}
        </div>
        <div class="text-xs font-extrabold font-mono text-white tabular-nums">${f.overall.toFixed(1)}% <span class="text-[10px] text-emerald-400">(+${f.delta}% vs v1)</span></div>
        <div class="w-full h-2 bg-slate-800 rounded-full overflow-hidden border border-slate-700/70">
          <div class="h-full bg-gradient-to-r from-emerald-500 via-cyan-400 to-sky-400" style="width: ${f.barW}%"></div>
        </div>
        <div class="grid grid-cols-2 gap-1 text-[9.5px] font-mono text-slate-300">
          <span class="px-1.5 py-0.5 rounded bg-slate-950/90 border border-slate-800">ML OOF: <strong class="text-cyan-300">${f.mlAcc.toFixed(1)}%</strong></span>
          <span class="px-1.5 py-0.5 rounded bg-slate-950/90 border border-slate-800">Captcha Hit: <strong class="text-emerald-300">${f.capHit.toFixed(1)}%</strong></span>
          <span class="px-1.5 py-0.5 rounded bg-slate-950/90 border border-slate-800">Campo: <strong class="text-amber-300">${f.fieldHit != null ? f.fieldHit.toFixed(1) + '%' : `${f.sess} ses.`}</strong></span>
          <span class="px-1.5 py-0.5 rounded bg-slate-950/90 border border-slate-800">Rechazo F.P.: <strong class="text-teal-300">${f.negRej.toFixed(1)}%</strong></span>
        </div>
        <div class="pt-2 border-t border-slate-800/80 space-y-2 text-[9.5px]">
          <div class="flex items-center justify-between gap-1.5 flex-wrap">
            <span class="font-mono text-slate-300">
              ${hoIsValid
                ? `🎯 Holdout (${hoBm.evaluatedBuildings} edif.): <strong class="text-emerald-300">Recall ${hoBm.recallPct}%</strong> · <strong class="text-cyan-300">Prec ${hoBm.precisionPct}%</strong> · F1 ${hoBm.f1Pct}%`
                : `🎯 Censo Holdout: <strong class="text-amber-300">${hoCnt} edificio(s)</strong>${(hoBm && hoBm.evaluatedBuildings > 0) ? ' <span class="text-slate-500">(prueba QA, no válida)</span>' : ' (fuera de entrenamiento)'}`}
            </span>
            ${hoCnt > 0 ? `<button type="button" onclick="HVACApp.runHoldoutBenchmarkNow()" class="px-1.5 py-0.5 rounded bg-indigo-950/80 hover:bg-indigo-800/70 border border-indigo-500/40 text-indigo-200 font-bold text-[9px]">${this._isRunningHoldout ? '⏳ Evaluando...' : '🧪 Medir Recall'}</button>` : ''}
          </div>
          <div class="flex items-center justify-between gap-1.5 flex-wrap">
            <span class="font-mono text-slate-300">
              🎯 Contacto Holdout: <strong class="${chReady ? 'text-emerald-300' : 'text-amber-300'}">${chCnt}/10</strong>${chReady ? ` · <span class="text-cyan-300">${chRangeTxt}</span>` : ' marcados · medición pendiente'}
            </span>
            ${chReady ? `<button type="button" onclick="HVACApp.runContactHoldoutBenchmarkNow()" class="px-1.5 py-0.5 rounded bg-teal-950/80 hover:bg-teal-800/70 border border-teal-500/40 text-teal-200 font-bold text-[9px]">${this._isRunningContactHoldout ? '⏳ Midiendo...' : '🧪 Medir contacto'}</button>` : ''}
          </div>
        </div>
        <div class="text-[8.5px] text-slate-600 leading-tight">Métricas internas de reconocimiento. No cambian detección, umbrales ni cálculo comercial.</div>
      </div>
    `;
  },

  toggleHitRateCard(anchor) {
    const existing = document.getElementById("hitRatePopoverRoot");
    if (existing) {
      this.closeHitRateCard();
      return;
    }
    const rect = anchor && anchor.getBoundingClientRect ? anchor.getBoundingClientRect() : null;
    const root = document.createElement("div");
    root.id = "hitRatePopoverRoot";
    root.innerHTML = `
      <div class="fixed inset-0 z-[1290]" onclick="HVACApp.closeHitRateCard()"></div>
      <div id="hitRateCard" class="fixed z-[1300] w-[min(360px,calc(100vw-24px))] max-h-[min(70vh,460px)] overflow-y-auto bg-slate-950/[0.98] border border-emerald-500/45 rounded-xl shadow-2xl"
        onclick="event.stopPropagation()">${this._renderHitRateDetailHTML()}</div>
    `;
    document.body.appendChild(root);
    const card = document.getElementById("hitRateCard");
    const w = card.offsetWidth || Math.min(360, window.innerWidth - 24);
    const h = card.offsetHeight || 300;
    const left = rect ? Math.max(12, Math.min(rect.right - w, window.innerWidth - w - 12)) : Math.max(12, window.innerWidth - w - 12);
    let top = rect ? rect.bottom + 8 : 72;
    if (rect && top + h > window.innerHeight - 12) top = Math.max(12, rect.top - h - 8);
    card.style.left = `${left}px`;
    card.style.top = `${top}px`;
    this._hitRateEscHandler = (e) => { if (e.key === "Escape") this.closeHitRateCard(); };
    document.addEventListener("keydown", this._hitRateEscHandler);
  },

  closeHitRateCard() {
    const root = document.getElementById("hitRatePopoverRoot");
    if (root) root.remove();
    if (this._hitRateEscHandler) {
      document.removeEventListener("keydown", this._hitRateEscHandler);
      this._hitRateEscHandler = null;
    }
  },

  _refreshAiDiagnosticHub() {
    const b = this.currentBuilding;
    const doubts = (b && Array.isArray(b.doubtfulUnits)) ? b.doubtfulUnits.length : 0;
    const badge = document.getElementById("aiBrainBadgeCount");
    if (badge) {
      if (doubts > 0) {
        badge.textContent = String(doubts);
        badge.classList.remove("hidden");
      } else {
        badge.textContent = "";
        badge.classList.add("hidden");
      }
    }
    const modal = document.getElementById("aiDiagnosticModal");
    if (modal && modal.classList.contains("open")) {
      this.renderAiDiagnosticModalBody();
    }
  },

  openAiDiagnosticModal() {
    const modal = document.getElementById("aiDiagnosticModal");
    if (!modal) return;
    this.renderAiDiagnosticModalBody();
    modal.classList.add("open");
    if (!this._aiDiagEscHandler) {
      this._aiDiagEscHandler = (e) => {
        if (e.key === "Escape") this.closeAiDiagnosticModal();
      };
      document.addEventListener("keydown", this._aiDiagEscHandler);
    }
  },

  closeAiDiagnosticModal() {
    const modal = document.getElementById("aiDiagnosticModal");
    if (modal) modal.classList.remove("open");
    if (this._aiDiagEscHandler) {
      document.removeEventListener("keydown", this._aiDiagEscHandler);
      this._aiDiagEscHandler = null;
    }
  },

  renderAiDiagnosticModalBody() {
    const body = document.getElementById("aiDiagnosticModalBody");
    if (!body) return;
    const b = this.currentBuilding;
    const cp = b && b.consensusPhases;
    const ds = cp && cp.doubtSupport;
    const doubts = (b && Array.isArray(b.doubtfulUnits)) ? b.doubtfulUnits : [];

    const hasConsensus = Boolean(cp && cp.enabled && cp.providers && cp.providers.length > 0);
    const hasSupport = Boolean(ds && ds.enabled);
    const rolesHtml = (cp && cp.rolesUsed && Object.keys(cp.rolesUsed).length > 0)
      ? `<div class="grid grid-cols-1 sm:grid-cols-2 gap-1.5 pt-1">
          ${Object.entries(cp.rolesUsed).map(([rk, rv]) => `
            <div class="px-2 py-1 rounded-lg bg-slate-950/90 border border-slate-800 text-[10px] font-mono text-slate-300">
              <span class="text-cyan-300 font-bold">${this._htmlEsc(rk)}:</span> ${this._htmlEsc(rv)}
            </div>`).join('')}
        </div>`
      : '';

    const supportHtml = hasSupport
      ? `<div class="rounded-lg bg-emerald-950/25 border border-emerald-700/40 px-2.5 py-2 text-[10.5px] font-mono text-emerald-300 flex items-center justify-between gap-2 flex-wrap">
          <span>🛡️ Soporte Dudas (${this._htmlEsc((ds.providers || []).join('+') || 'Visión')})</span>
          <span>revisadas=${ds.reviewed || 0} • aprobadas=${ds.approved || 0} • descartadas=${ds.rejected || 0} • Captcha=${ds.escalatedToCaptcha || 0}</span>
        </div>`
      : '';

    const doubtsHtml = b
      ? (doubts.length > 0 && window.HVACCaptchaTrainer
          ? `<div class="rounded-xl bg-amber-950/30 border border-amber-700/45 p-3 flex items-center justify-between gap-3 flex-wrap">
              <div>
                <div class="font-bold text-amber-200 text-xs">🎯 ${doubts.length} duda(s) limítrofe(s) opcional(es)</div>
                <div class="text-[10.5px] text-slate-400">Candidatos descartados en zona límite de ${this._htmlEsc(b.name || 'este edificio')} listos para revisión visual.</div>
              </div>
              <button type="button" onclick="HVACApp.closeAiDiagnosticModal(); window.HVACCaptchaTrainer.openBuildingDoubtModal(HVACApp.currentBuilding, HVACApp.currentBuilding.doubtfulUnits);"
                class="px-3 py-1.5 rounded-lg bg-amber-500 hover:bg-amber-400 text-slate-950 font-extrabold text-[11px] transition">
                🎯 Revisar Captcha
              </button>
            </div>`
          : `<div class="rounded-xl bg-slate-900/70 border border-slate-800 p-2.5 text-[11px] text-slate-400 flex items-center justify-between gap-2">
              <span>🎯 Dudas limítrofes Captcha (${this._htmlEsc(b.name || 'edificio actual')})</span>
              <span class="text-emerald-300 font-semibold font-mono">0 pendientes</span>
            </div>`)
      : `<div class="rounded-xl bg-slate-900/70 border border-slate-800 p-2.5 text-[11px] text-slate-400">Selecciona o escanea un edificio para ver sus dudas Captcha limítrofes.</div>`;

    body.innerHTML = `
      <div class="rounded-xl bg-slate-900/90 border border-indigo-700/40 p-3 space-y-2">
        <div class="flex items-center justify-between gap-2 flex-wrap">
          <span class="font-bold text-indigo-200 text-xs">🧠 Arquitectura 4 Roles IA${b ? ` · ${this._htmlEsc(b.name || '')}` : ''}</span>
          ${hasConsensus
            ? `<span class="text-[10.5px] font-mono px-2 py-0.5 rounded bg-indigo-950/70 text-cyan-300 border border-indigo-700/40">${this._htmlEsc(cp.providers.join(' + '))}${cp.batchesEvaluated > 1 ? ` · ${cp.batchesEvaluated} lotes` : ''}</span>`
            : `<span class="text-[10px] font-mono text-slate-400">Sin barrido IA activo en esta vista</span>`}
        </div>
        ${hasConsensus
          ? `<div class="grid grid-cols-4 gap-1.5 text-center font-mono text-[10.5px]">
              <div class="p-1.5 rounded-lg bg-slate-950/90 border border-slate-800"><div class="text-slate-400 text-[9px]">FASE 1 (UNÁN.)</div><div class="text-emerald-300 font-bold">F1:${cp.phase1Unanimous}</div></div>
              <div class="p-1.5 rounded-lg bg-slate-950/90 border border-slate-800"><div class="text-slate-400 text-[9px]">FASE 2 (DEBATE)</div><div class="text-amber-300 font-bold">F2:${cp.phase2Debated}→${cp.phase2ResolvedYes}</div></div>
              <div class="p-1.5 rounded-lg bg-slate-950/90 border border-slate-800"><div class="text-slate-400 text-[9px]">CONFIRMADAS</div><div class="text-cyan-300 font-bold">Conf:${cp.phase3Confirmed}</div></div>
              <div class="p-1.5 rounded-lg bg-slate-950/90 border border-slate-800"><div class="text-slate-400 text-[9px]">LOTES</div><div class="text-slate-200 font-bold">${cp.batchesEvaluated || 1}</div></div>
            </div>`
          : ''}
        ${rolesHtml}
        ${supportHtml}
      </div>

      ${doubtsHtml}

      <div class="rounded-xl bg-slate-900/90 border border-emerald-700/40 p-3">
        ${this._renderHitRateDetailHTML({ embedded: true })}
      </div>
    `;
  },

  scrollDrawerSection(sectionId) {
    const host = document.getElementById("prospectDrawerContent") || document.querySelector(".drawer-prospect");
    const section = document.getElementById(sectionId);
    if (!host || !section) return;
    if (this._isMobileViewport()) {
      const top = section.getBoundingClientRect().top + window.scrollY - 12;
      window.scrollTo({ top: Math.max(0, top), behavior: "smooth" });
      return;
    }
    if (host.scrollHeight <= host.clientHeight + 2) {
      section.scrollIntoView({ behavior: "smooth", block: "start" });
      return;
    }
    const hostTop = host.getBoundingClientRect().top;
    const targetTop = section.getBoundingClientRect().top;
    host.scrollTo({ top: host.scrollTop + (targetTop - hostTop) - 12, behavior: "smooth" });
  },

  setDrawerPanel(panelKey) {
    if (this.drawerManager && this.drawerManager.setActivePanel(panelKey)) {
      this.renderProspectDrawer(this.currentBuilding);
    }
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
    this._refreshAiDiagnosticHub();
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
      this._refreshAiDiagnosticHub();
    }
  },

  async runContactHoldoutBenchmarkNow() {
    if (this._isRunningContactHoldout) return;
    this._isRunningContactHoldout = true;
    this._refreshAiDiagnosticHub();
    try {
      HVACMapManager._showToast('🧪 Evaluando Contacto Holdout (10 edificios, IC 95%)...');
      const resp = await fetch('/api/holdout/contact-benchmark');
      const data = await resp.json();
      if (resp.ok && data.status === 'success') {
        this._lastContactBenchmark = data;
        await this.refreshActiveLearningStats();
        if (data.precisionRangeText) {
          HVACMapManager._showToast(`🎯 Contacto Holdout: ${data.precisionRangeText}`);
        } else {
          HVACMapManager._showToast(`🎯 Contacto Holdout: ${data.count || 0}/10 marcados.`);
        }
      } else {
        HVACMapManager._showToast(data.message || '⚠️ Registra al menos 10 edificios en Contacto Holdout primero.');
      }
    } catch (e) {
      HVACMapManager._showToast('⚠️ Error evaluando Contacto Holdout.');
    } finally {
      this._isRunningContactHoldout = false;
      this._refreshAiDiagnosticHub();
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

    // Populate new dynamic sections + actualizar badges resumen
    this.renderProviderStatusGrid(tel);
    this.renderFreeSourcesStatus(tel);
    this.renderSupportProvidersStatus(tel);
    const activeExt = ['gemini', 'groq', 'openrouter', 'mistral', 'moondream', 'roboflow', 'mapillary']
      .filter(k => tel[k] && (tel[k].status === 'active' || tel[k].configured)).length;
    const extBadge = document.getElementById('externalEnginesSummaryBadge');
    if (extBadge) extBadge.textContent = `${activeExt} activas`;
    const primarySrv = ['gemini', 'groq', 'openrouter', 'mistral'].filter(k => tel[k] && tel[k].configured).length;
    const supSrv = ['moondream', 'roboflow'].filter(k => tel[k] && tel[k].configured).length;
    const multiBadge = document.getElementById('multiAiSummaryBadge');
    if (multiBadge && (primarySrv > 0 || supSrv > 0)) {
      multiBadge.textContent = `${primarySrv} Roles IA${supSrv > 0 ? ` + ${supSrv} Soporte` : ''} • Servidor`;
    }
  },

  renderProviderStatusGrid(tel) {
    const grid = document.getElementById('providerStatusGrid');
    if (!grid) return;
    const providers = [
      { key: 'gemini', name: 'Google Gemini 3.5 Flash Vision', role: 'Sombras 3D + Grounding', badgeClass: 'bg-indigo-950/80 text-indigo-300 border-indigo-500/40' },
      { key: 'groq', name: 'Groq Vision (Qwen 3.8 / Llama 4)', role: 'Similitud Local', badgeClass: 'bg-orange-950/80 text-orange-300 border-orange-500/40' },
      { key: 'openrouter', name: 'OpenRouter Vision (Gemma 4 / Nemotron VL :free)', role: 'Internet + Local', badgeClass: 'bg-emerald-950/80 text-emerald-300 border-emerald-500/40' },
      { key: 'mistral', name: 'Mistral AI Vision (Pixtral Large / Medium / 12B)', role: 'Compilador & Validador Cruzado', badgeClass: 'bg-amber-950/80 text-amber-300 border-amber-500/40' }
    ];
    grid.innerHTML = providers.map(p => {
      const t = tel[p.key] || { configured: false, status: 'unconfigured', statusText: 'No configurada' };
      const st = t.status;
      const badgeCls = st === 'active'
        ? 'border-emerald-700/50 bg-emerald-950/35 text-emerald-300'
        : ((st === 'quota_429' || st === 'billing_402' || st === 'cooldown')
          ? 'border-amber-700/50 bg-amber-950/35 text-amber-300'
          : 'border-slate-800 bg-slate-900/70 text-slate-400');
      const icon = st === 'active' ? '✅' : ((st === 'quota_429' || st === 'billing_402' || st === 'cooldown') ? '⚠️' : '⚪');
      const codeMap = { active: 'active', quota_429: 'quota_429', billing_402: 'billing_402', cooldown: 'cooldown', unconfigured: 'unconfigured', degraded: 'degraded' };
      const code = codeMap[st] || st;
      const latTxt = t.latencyMs ? ` · ${t.latencyMs}ms` : '';
      const voteTxt = (t.rightVotes || t.wrongVotes) ? ` · ${t.rightVotes}✓/${t.wrongVotes}✕` : '';
      const modTxt = t.preferredModel ? `<div class="text-[9px] text-cyan-300/90 font-mono truncate">${t.preferredModel}${latTxt}${voteTxt}</div>` : '';
      const keyMask = t.keyMask ? `<span class="font-mono text-[9px] px-1 rounded bg-slate-950/80 text-slate-300">${t.keyMask}</span>` : '';
      return `
        <div class="rounded-lg border ${badgeCls} p-2.5 space-y-1">
          <div class="flex items-center justify-between gap-1.5 flex-wrap">
            <div class="flex items-center gap-1.5 flex-wrap">
              <span class="font-bold text-white">${p.name}</span>
              <span class="text-[10px] font-bold px-2 py-0.5 rounded ${p.badgeClass}">${p.role}</span>
            </div>
            ${keyMask ? keyMask : ''}
          </div>
          <div class="text-[9px] opacity-90 truncate">${icon} ${t.statusText || ''}</div>
          ${modTxt}
          <div class="text-[9px] text-slate-400 font-mono">Código: <strong class="text-${code === 'active' ? 'emerald' : code === 'unconfigured' ? 'slate' : code === 'quota_429' || code === 'billing_402' ? 'rose' : 'amber'}-300">${code}</strong></div>
        </div>
      `;
    }).join('');
  },

  renderFreeSourcesStatus(tel) {
    const grid = document.getElementById('freeSourcesStatus');
    if (!grid) return;
    const sources = [
      { key: 'usgs_lidar', name: 'USGS 3DEP LiDAR 3D', role: 'Elevación 3D Techos', model: 'USGS 3DEP EPT 0.4m' },
      { key: 'njogis_mod4', name: 'NJ Catastro MOD-IV (ArcGIS)', role: 'Límites Prediales & Dueños', model: 'ArcGIS REST Official' },
      { key: 'mapillary', name: 'Mapillary Street View HD', role: 'Fotos Fachada Calle', model: 'KartaView / Mapillary' }
    ];
    grid.innerHTML = sources.map(s => {
      const t = tel[s.key] || { configured: false, status: 'unconfigured', statusText: 'No configurada' };
      const st = t.status;
      const badgeCls = st === 'active'
        ? 'border-emerald-700/50 bg-emerald-950/35 text-emerald-300'
        : ((st === 'degraded')
          ? 'border-amber-700/50 bg-amber-950/35 text-amber-300'
          : 'border-slate-800 bg-slate-900/70 text-slate-400');
      const icon = st === 'active' ? '✅' : (st === 'degraded' ? '⚠️' : '⚪');
      const codeMap = { active: 'active', degraded: 'degraded', unconfigured: 'unconfigured' };
      const code = codeMap[st] || st;
      const latTxt = t.latencyMs ? ` · ${t.latencyMs}ms` : '';
      const modTxt = t.preferredModel ? `<div class="text-[9px] text-cyan-300/90 font-mono truncate">${t.preferredModel}${latTxt}</div>` : '';
      const schemaTxt = t.schemaValid !== undefined ? `<div class="text-[9px] text-${t.schemaValid ? 'emerald' : 'rose'}-300">Esquema: ${t.schemaValid ? 'válido' : 'inválido'}</div>` : '';
      const missingTxt = t.missingFields && t.missingFields.length ? `<div class="text-[9px] text-amber-300">Campos faltantes: ${t.missingFields.slice(0,3).join(', ')}${t.missingFields.length > 3 ? '...' : ''}</div>` : '';
      return `
        <div class="rounded-lg border ${badgeCls} p-2.5 space-y-1">
          <div class="flex items-center justify-between gap-1.5 flex-wrap">
            <span class="font-bold text-emerald-300">${s.name}</span>
            <span class="text-[10px] px-1.5 py-0.5 rounded bg-emerald-900/70 text-emerald-200 font-semibold">$0 Gratis</span>
          </div>
          <div class="text-[9px] opacity-90">${icon} ${t.statusText || ''}</div>
          ${modTxt}
          ${schemaTxt}
          ${missingTxt}
          <div class="text-[9px] text-slate-400 font-mono">Código: <strong class="text-${code === 'active' ? 'emerald' : code === 'degraded' ? 'amber' : 'slate'}-300">${code}</strong></div>
        </div>
      `;
    }).join('');
  },

  renderSupportProvidersStatus(tel) {
    const grid = document.getElementById('supportProvidersStatus');
    if (!grid) return;
    const providers = [
      { key: 'moondream', name: 'Moondream Cloud (moondream3.1)', role: '/detect + /query ($5/mes gratis)', badgeClass: 'bg-emerald-950 text-emerald-300 border-emerald-900/50' },
      { key: 'roboflow', name: 'Roboflow Inference (Visión CV)', role: 'Detección BBox HVAC (10 cr/mes gratis)', badgeClass: 'bg-teal-950 text-teal-300 border-teal-900/50' }
    ];
    grid.innerHTML = providers.map(p => {
      const t = tel[p.key] || { configured: false, status: 'unconfigured', statusText: 'No configurada' };
      const st = t.status;
      const badgeCls = st === 'active'
        ? 'border-emerald-700/50 bg-emerald-950/35 text-emerald-300'
        : ((st === 'quota_429' || st === 'billing_402' || st === 'cooldown')
          ? 'border-amber-700/50 bg-amber-950/35 text-amber-300'
          : 'border-slate-800 bg-slate-900/70 text-slate-400');
      const icon = st === 'active' ? '✅' : ((st === 'quota_429' || st === 'billing_402' || st === 'cooldown') ? '⚠️' : '⚪');
      const codeMap = { active: 'active', quota_429: 'quota_429', billing_402: 'billing_402', cooldown: 'cooldown', unconfigured: 'unconfigured' };
      const code = codeMap[st] || st;
      const latTxt = t.latencyMs ? ` · ${t.latencyMs}ms` : '';
      const modTxt = t.preferredModel ? `<div class="text-[9px] text-cyan-300/90 font-mono truncate">${t.preferredModel}${latTxt}</div>` : '';
      const keyMask = t.keyMask ? `<span class="font-mono text-[9px] px-1 rounded bg-slate-950/80 text-slate-300">${t.keyMask}</span>` : '';
      return `
        <div class="rounded-lg border ${badgeCls} p-2.5 space-y-1">
          <div class="flex items-center justify-between gap-1.5 flex-wrap">
            <div class="flex items-center gap-1.5 flex-wrap">
              <span class="font-bold text-${p.key === 'moondream' ? 'emerald' : 'teal'}-200">${p.name}</span>
              <span class="text-[10px] px-1.5 py-0.5 rounded ${p.badgeClass}">${p.role}</span>
            </div>
            ${keyMask ? keyMask : ''}
          </div>
          <div class="text-[9px] opacity-90">${icon} ${t.statusText || ''}</div>
          ${modTxt}
          <div class="text-[9px] text-slate-400 font-mono">Código: <strong class="text-${code === 'active' ? 'emerald' : code === 'unconfigured' ? 'slate' : 'rose'}-300">${code}</strong></div>
        </div>
      `;
    }).join('');
  },

  async verifyLiveApisNow() {
    const grid = document.getElementById('liveApiTelemetryGrid');
    if (grid) grid.innerHTML = `<div class="col-span-full text-cyan-300 font-semibold">⏳ Leyendo el estado real del servidor (sin recalibrar ni reiniciar pausas)...</div>`;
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
        if (best.streetViewUrl) cur.streetViewUrl = best.streetViewUrl;
        if (best.streetViewRoad) cur.streetViewRoad = best.streetViewRoad;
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

    const byId = new Map();
    const byOsm = new Map();
    this.allBuildings.forEach(b => {
      if (b.id) byId.set(b.id, b);
      if (b.osm_id != null) byOsm.set(String(b.osm_id), b);
    });
    const isGenericPreident = (nm, addr) => {
      const s = String(nm || '').trim();
      if (!s || s.startsWith('Edificio') || s.startsWith('Inmueble') || s.startsWith('Área') || /#\d{4,}/.test(s)) return true;
      const aNorm = String(addr || '').trim().toLowerCase().replace(/[^a-z0-9]/g, '');
      const nNorm = s.toLowerCase().replace(/[^a-z0-9]/g, '');
      return Boolean(aNorm && nNorm === aNorm);
    };

    // Incorporar TODOS los edificios reales de Somerset y actualizar nombres/direcciones pre-identificados en existentes
    osmList.forEach(ob => {
      const osmIdStr = String(ob.osm_id);
      const targetId = `osm-${ob.osm_id}`;
      const existing = byOsm.get(osmIdStr) || byId.get(targetId);
      if (existing) {
        if (ob.address && (!existing.address || existing.address.startsWith('Somerset Corridor') || existing.address.startsWith('Coordenadas'))) {
          existing.address = ob.address;
        }
        if (ob.name && (isGenericPreident(existing.name, existing.address) && !isGenericPreident(ob.name, '') || (existing.name && existing.name.startsWith('Edificio') && !ob.name.startsWith('Edificio')))) {
          existing.name = ob.name;
          existing.preIdentified = !!ob.preIdentified;
          existing.preIdentSource = ob.preIdentSource || '';
        }
        if (ob.resolvedBusinessName) existing.resolvedBusinessName = ob.resolvedBusinessName;
        if (ob.pamsPin) existing.parcelInfo = { ...(existing.parcelInfo || {}), pamsPin: ob.pamsPin };
        if (ob.ownerName && existing.contact && (!existing.contact.propertyManager || existing.contact.propertyManager.includes('Administrador de Planta'))) {
          existing.contact.ownerName = ob.ownerName;
          existing.contact.propertyManager = ob.ownerName;
        }
        if (ob.operator && existing.contact && (!existing.contact.leasingCompany || existing.contact.leasingCompany.includes('Propietario Comercial'))) {
          existing.contact.operator = ob.operator;
          existing.contact.leasingCompany = ob.operator;
        }
        if (ob.streetViewUrl) existing.streetViewUrl = ob.streetViewUrl;
        if (ob.streetViewRoad) existing.streetViewRoad = ob.streetViewRoad;
        return;
      }
      if (usedOsmIds.has(osmIdStr)) return;
      const newB = {
        id: targetId,
        osm_id: ob.osm_id,
        name: ob.name,
        resolvedBusinessName: ob.resolvedBusinessName || '',
        streetViewUrl: ob.streetViewUrl || '',
        streetViewRoad: ob.streetViewRoad || '',
        preIdentified: !!ob.preIdentified,
        preIdentSource: ob.preIdentSource || '',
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
        parcelInfo: ob.pamsPin ? { pamsPin: ob.pamsPin } : null,
        auditStatus: 'unreviewed',
        rejectedSpots: [],
        contact: {
          phone: ob.phone || "Pendiente de escaneo completo",
          altPhone: "N/D",
          email: ob.email || "Pendiente de escaneo completo",
          website: ob.website || "",
          ownerName: ob.ownerName || "",
          propertyManager: ob.ownerName || "Administrador de Planta / Facilities",
          decisionMakerTitle: "Director de Operaciones & Mantenimiento",
          operator: ob.operator || "",
          leasingCompany: ob.operator || (badgeMap[ob.category] || "Propietario Comercial"),
          sources: ob.phone || ob.website || ob.email ? ["OSM"] : (ob.preIdentSource ? [ob.preIdentSource] : [])
        },
        buildingMetrics: {
          yearBuilt: 2002,
          totalSqFt: Math.round((ob.area_sqft || 0) * 1.15),
          roofSqFt: ob.area_sqft || 0,
          roofMembrane: "Cubierta Comercial Identificada",
          stories: 1
        },
        hvacSummary: {
          totalUnits: null,
          totalTonnage: null,
          tonnageRange: null,
          capacityText: "Sin medir (proxy)",
          estimatedPipelineValue: null,
          annualMaintenanceContractEst: null,
          pendingCVScan: true,
          capacityMethod: "N3",
          capacityStatus: "suggested"
        },
        preAuditRTUs: []
      };
      this.allBuildings.push(newB);
      byId.set(targetId, newB);
      byOsm.set(osmIdStr, newB);
    });
    console.log(`Capa arquitectónica cargada: ${this.allBuildings.length} edificios revisables en Somerset, NJ.`);
  },

  async loadArchitecturalLayer() {
    const osmList = await this._fetchArchitecturalData();
    if (!osmList) return;
    this._mergeArchitecturalBuildings(osmList);
    this.applyFilters();
    this.renderGlobalStats();
    if (this.currentBuilding) {
      this.renderProspectDrawer(this.currentBuilding);
    }
  },

  async _refreshPreidentBadge() {
    const btn = document.getElementById('btnPreidentifyCatalog');
    if (!btn) return;
    try {
      const r = await fetch('/api/preidentify-status');
      if (!r.ok) return;
      const st = await r.json();
      if (st.running) {
        btn.textContent = '⏳ Identificando...';
        btn.title = 'Identificando edificios genéricos # en segundo plano antes de trabajarlos';
      } else if ((st.remainingGenericCount || 0) > 0) {
        btn.textContent = `🏷️ Identificar (${st.remainingGenericCount} #)`;
        btn.title = `${st.identifiedCount || 0} identificados (${st.businessNamedCount || 0} empresas, ${st.addressNamedCount || 0} direcciones) · Clic para actualizar`;
      } else {
        btn.textContent = `🏷️ ${st.identifiedCount || this.allBuildings.length} listos`;
        btn.title = `${st.businessNamedCount || 0} empresas + ${st.addressNamedCount || 0} direcciones identificadas antes de trabajar`;
      }
    } catch (_) {}
  },

  _schedulePreidentBackgroundRefresh() {
    let tries = 0;
    const poll = async () => {
      tries++;
      try {
        const r = await fetch('/api/preidentify-status');
        if (!r.ok) return;
        const st = await r.json();
        await this._refreshPreidentBadge();
        if (st.running && tries < 10) {
          setTimeout(poll, 3500);
        } else if (!st.running && tries > 1 && (st.identifiedCount || 0) > 0) {
          await this.loadArchitecturalLayer();
        }
      } catch (_) {}
    };
    setTimeout(poll, 2800);
  },

  async preidentifyCatalogBuildings() {
    const btn = document.getElementById('btnPreidentifyCatalog');
    if (btn) {
      btn.disabled = true;
      btn.textContent = '⏳ Identificando...';
    }
    HVACMapManager._showToast('🏷️ Identificando edificios con # en lote (Catastro MOD-IV + NPPES + cachés)...');
    try {
      const resp = await fetch('/api/preidentify-buildings', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ force: false })
      });
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok || data.status === 'error') {
        throw new Error(data.message || `HTTP ${resp.status}`);
      }
      await this.loadArchitecturalLayer();
      await this._refreshPreidentBadge();
      HVACMapManager._showToast(
        `✅ Catálogo actualizado antes de trabajar: ${data.identifiedCount || 0} identificados (${data.businessNamedCount || 0} empresas, ${data.addressNamedCount || 0} direcciones)`
      );
    } catch (e) {
      HVACMapManager._showToast(`⚠️ Error identificando catálogo: ${e.message}`);
    } finally {
      if (btn) btn.disabled = false;
      this._refreshPreidentBadge();
    }
  },

  /**
   * Escalera de evidencia de capacidad N0..N4 (solo N0/N1 habilita dinero; nunca inventa TR)
   */
  getUnitCapacityInfo(u) {
    if (!u || typeof u !== 'object') {
      return { method: 'N4', status: 'unknown', confidence: 0, minTons: null, maxTons: null, allowMoney: false, text: 'Sin medir' };
    }
    const cr = (typeof u.capacityRange === 'object' && u.capacityRange) ? u.capacityRange : (u.capacityRangeObj || null);
    const dims = u.dimensions || {};
    const hasDims = Number(dims.lengthFt || u.lengthFt || 0) > 0 && Number(dims.widthFt || u.widthFt || 0) > 0;
    const method = u.capacityMethod || (cr && cr.method) || (u.nameplateVerified ? 'N0' : (hasDims ? 'N2' : 'N4'));
    const status = u.capacityStatus || (cr && cr.status) || (method === 'N0' ? 'verified' : (method === 'N1' ? 'corroborated' : (method === 'N2' ? 'estimated' : (method === 'N3' ? 'suggested' : 'unknown'))));
    const allowMoney = (method === 'N0' || method === 'N1');
    const confidence = Number.isFinite(Number(u.capacityConfidence))
      ? Number(u.capacityConfidence)
      : (cr && Number.isFinite(Number(cr.confidence)) ? Number(cr.confidence) : (allowMoney && Number.isFinite(Number(u.confidence)) ? Number(u.confidence) : 0));

    let minT = (cr && cr.minTons != null) ? Number(cr.minTons) : null;
    let maxT = (cr && cr.maxTons != null) ? Number(cr.maxTons) : null;
    if ((minT === null || maxT === null) && allowMoney && u.estimatedTonnage != null) {
      minT = maxT = Number(u.estimatedTonnage);
    } else if ((minT === null || maxT === null) && hasDims && window.RTUTonnageEngine && window.RTUTonnageEngine.estimateCapacityFromDimensions) {
      const est = window.RTUTonnageEngine.estimateCapacityFromDimensions(dims.lengthFt || u.lengthFt, dims.widthFt || u.widthFt, 'ft', { dimensionsSource: 'saved_footprint' });
      minT = est.minTons;
      maxT = est.maxTons;
    } else if ((minT === null || maxT === null) && typeof u.capacityRange === 'string') {
      const m = u.capacityRange.match(/([\d.]+)(?:\s*[-–]\s*([\d.]+))?/);
      if (m) {
        minT = parseFloat(m[1]);
        maxT = m[2] ? parseFloat(m[2]) : minT;
      }
    }
    const fmt = (v) => (Number.isInteger(v) ? String(v) : String(Math.round(v * 10) / 10));
    const text = (minT != null && maxT != null)
      ? (allowMoney
        ? (minT === maxT ? `${fmt(minT)} TR (${method})` : `${fmt(minT)}–${fmt(maxT)} TR (${method})`)
        : `${minT === maxT ? fmt(minT) : `${fmt(minT)}–${fmt(maxT)}`} TR · por huella · pendiente de placa`)
      : (method === 'N3' ? 'Sin medir (proxy)' : 'Sin medir');
    return { method, status, confidence, minTons: minT, maxTons: maxT, allowMoney, text };
  },

  summarizeBuildingCapacity(b) {
    const units = Array.isArray(b && b.preAuditRTUs) ? b.preAuditRTUs : [];
    if (!units.length) {
      return {
        totalUnits: (b && b.auditStatus === 'scanned') ? 0 : null,
        tonnageRange: null,
        unmeasuredCount: 0,
        n0n1Count: 0,
        allN0N1: false,
        hasVerifiableMoney: false,
        pipelineVal: null,
        pmVal: null,
        bestMethod: 'N3',
        bestStatus: 'suggested',
        avgConfidence: 0,
        headlineText: 'Sin medir (proxy)',
        shortHeadline: 'Sin medir (proxy)'
      };
    }
    let minSum = 0;
    let maxSum = 0;
    let measuredCnt = 0;
    let unmeasuredCount = 0;
    let n0n1Count = 0;
    let pipelineSum = 0;
    let pmSum = 0;
    let moneyCnt = 0;
    let confSum = 0;
    let bestMethod = 'N4';
    let bestStatus = 'unknown';

    units.forEach(u => {
      const uc = this.getUnitCapacityInfo(u);
      confSum += uc.confidence || 0;
      if (uc.method === 'N0') { bestMethod = 'N0'; bestStatus = 'verified'; }
      else if (uc.method === 'N1' && bestMethod !== 'N0') { bestMethod = 'N1'; bestStatus = 'corroborated'; }
      else if (uc.method === 'N2' && !['N0', 'N1'].includes(bestMethod)) { bestMethod = 'N2'; bestStatus = 'estimated'; }
      if (uc.minTons != null && uc.maxTons != null) {
        minSum += uc.minTons;
        maxSum += uc.maxTons;
        measuredCnt++;
      }
      if (uc.allowMoney) {
        n0n1Count++;
        if (u.estReplacementCost != null) {
          pipelineSum += Number(u.estReplacementCost) || 0;
          pmSum += Number(u.annualPmValue) || 0;
          moneyCnt++;
        }
      } else {
        unmeasuredCount++;
      }
    });

    const minR = measuredCnt > 0 ? Math.round(minSum * 10) / 10 : null;
    const maxR = measuredCnt > 0 ? Math.round(maxSum * 10) / 10 : null;
    const allN0N1 = (n0n1Count === units.length && measuredCnt === units.length);
    const fmt = (v) => (Number.isInteger(v) ? String(v) : String(v));
    let headlineText = 'Sin medir · pendiente de placa';
    let shortHeadline = 'Sin medir';
    if (measuredCnt > 0) {
      const rng = minR === maxR ? `${fmt(minR)}` : `${fmt(minR)}–${fmt(maxR)}`;
      if (allN0N1) {
        headlineText = `${rng} TR (${bestMethod})`;
        shortHeadline = `${rng} TR`;
      } else {
        headlineText = `≥${rng} TR (${unmeasuredCount} pendiente${unmeasuredCount === 1 ? '' : 's'} de placa)`;
        shortHeadline = `≥${rng} TR · pend. placa`;
      }
    }
    return {
      totalUnits: units.length,
      tonnageRange: (minR != null && maxR != null) ? { min: minR, max: maxR } : null,
      unmeasuredCount,
      n0n1Count,
      allN0N1,
      hasVerifiableMoney: moneyCnt > 0,
      pipelineVal: moneyCnt > 0 ? Math.round(pipelineSum) : null,
      pmVal: moneyCnt > 0 ? Math.round(pmSum) : null,
      bestMethod,
      bestStatus,
      avgConfidence: Math.round(confSum / units.length),
      headlineText,
      shortHeadline
    };
  },

  /**
   * Renderiza las estadísticas globales en la cabecera. Incluye los antiguos registros demo
   * como leads procesables; el dinero sigue habilitado solo por N0/N1.
   */
  renderGlobalStats() {
    const showNoEq = this._showNoEquipment();
    const list = (this.allBuildings.length > 0 ? this.allBuildings : SOMERSET_BUILDINGS_DATABASE)
      .filter(b => showNoEq || !b.noEquipment);
    let totalRTUs = 0;
    let verifiedTonsMin = 0;
    let verifiedTonsMax = 0;
    let footprintMin = 0;
    let footprintMax = 0;
    let totalPipeline = 0;
    let moneyUnits = 0;
    let countedBuildings = 0;
    let inProgressBuildings = 0;
    let processedBuildings = 0;
    list.forEach(b => {
      if (b.countReady) countedBuildings++;
      if (b.workflowStatus === 'in_progress') inProgressBuildings++;
      if (b.processed) processedBuildings++;
      if (b.preAuditRTUs && b.preAuditRTUs.length > 0) {
        totalRTUs += b.preAuditRTUs.length;
        const s = this.summarizeBuildingCapacity(b);
        if (s.allN0N1 && s.tonnageRange) {
          verifiedTonsMin += s.tonnageRange.min;
          verifiedTonsMax += s.tonnageRange.max;
        } else if (s.tonnageRange) {
          footprintMin += s.tonnageRange.min;
          footprintMax += s.tonnageRange.max;
        }
        if (s.pipelineVal != null) {
          totalPipeline += s.pipelineVal;
          moneyUnits += s.n0n1Count;
        }
      }
    });
    const statsContainer = document.getElementById("headerStatsBar");
    if (!statsContainer) return;
    const noEqCount = (this.allBuildings || []).filter(b => b.noEquipment).length;

    const capHdr = moneyUnits > 0
      ? `${Math.round(verifiedTonsMin)}–${Math.round(verifiedTonsMax)} TR`
      : (footprintMax > 0 ? `≥${Math.round(footprintMin)}–${Math.round(footprintMax)} TR` : 'Pend.');
    const pipeHdr = moneyUnits > 0 ? `$${(totalPipeline / 1000).toFixed(0)}k` : 'Pend.';

    statsContainer.innerHTML = `
      <div class="flex items-center gap-2 text-[11px] whitespace-nowrap">
        <div class="flex items-center gap-1">
          <span class="text-slate-400">Edif:</span>
          <span class="font-bold text-white font-mono bg-slate-800 px-1.5 py-0.5 rounded border border-slate-700">${list.length}</span>
        </div>
        <div class="flex items-center gap-1">
          <span class="text-slate-400">RTUs:</span>
          <span class="font-bold text-emerald-400 font-mono bg-emerald-950/40 px-1.5 py-0.5 rounded border border-emerald-800/40">${totalRTUs}</span>
        </div>
        <div class="flex items-center gap-1 hidden lg:flex">
          <span class="text-slate-400">Conteos:</span>
          <span class="font-bold text-cyan-300 font-mono bg-cyan-950/40 px-1.5 py-0.5 rounded border border-cyan-800/40">${countedBuildings}</span>
        </div>
        <div class="flex items-center gap-1 hidden xl:flex">
          <span class="text-slate-400">Trab:</span>
          <span class="font-bold text-amber-300 font-mono bg-amber-950/40 px-1.5 py-0.5 rounded border border-amber-800/40">${inProgressBuildings}</span>
        </div>
        <div class="flex items-center gap-1 hidden xl:flex">
          <span class="text-slate-400">3/3:</span>
          <span class="font-bold text-emerald-300 font-mono bg-emerald-950/40 px-1.5 py-0.5 rounded border border-emerald-700/40">${processedBuildings}</span>
        </div>
        <div class="flex items-center gap-1 hidden xl:flex">
          <span class="text-slate-400">Sin eq:</span>
          <span class="font-bold text-slate-400 font-mono bg-slate-800/70 px-1.5 py-0.5 rounded border border-slate-700">${noEqCount}</span>
        </div>
        <div class="flex items-center gap-1 hidden xl:flex">
          <span class="text-slate-400">Cap:</span>
          <span class="font-bold text-cyan-400 font-mono bg-cyan-950/40 px-1.5 py-0.5 rounded border border-cyan-800/40">${capHdr}</span>
        </div>
        <div class="flex items-center gap-1 hidden 2xl:flex">
          <span class="text-slate-400">Pipe N0/N1:</span>
          <span class="font-bold text-emerald-400 font-mono">${pipeHdr}</span>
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

    // v1.5.0: una sola cadena HTML + delegación de clics. Antes se creaban
    // 150 elementos con innerHTML individual (~51 ms en móvil).
    const limit = this.showAllBuildings ? this.filteredBuildings.length : 150;
    const visibleSlice = this.filteredBuildings.slice(0, limit);
    const activeId = this.currentBuilding ? this.currentBuilding.id : null;
    this.activeCardId = activeId;

    const cardsHtml = visibleSlice.map((b, idx) => {
      const allRTUs = b.preAuditRTUs || [];
      const confCount = allRTUs.filter(u => !!u.confirmed).length;
      const unitCount = allRTUs.length;
      const isSaved = b.auditStatus === 'saved';
      const isCounted = !!b.countReady;
      const readyCount = b.countReadyCount != null ? b.countReadyCount : confCount;
      const isScanned = isSaved || isCounted || b.auditStatus === 'scanned' || (allRTUs.length > 0 && b.hvacSummary && !b.hvacSummary.pendingCVScan);
      const capSum = this.summarizeBuildingCapacity(b);
      const tonLabel = isCounted ? `Conteo ${readyCount}` : (isScanned ? capSum.shortHeadline : 'Sin medir (proxy)');
      const roofFt = b.buildingMetrics && b.buildingMetrics.roofSqFt ? b.buildingMetrics.roofSqFt.toLocaleString() : 'N/D';
      const approvedN = this._workflowApprovedCount(b);
      const potential = this._potentialUnits(b);

      const stage = this._stageOf(b);
      const statusLabel = stage === 'noequipment' ? '🚫 Sin equipos'
        : stage === 'processed' ? '✅ Procesado (3/3)'
        : stage === 'work' ? `🔧 En trabajo (${approvedN}/3)`
        : '🆕 Sin Procesar';
      const statusCls = stage === 'noequipment' ? 'text-slate-500'
        : stage === 'processed' ? 'text-emerald-300'
        : stage === 'work' ? 'text-amber-300' : 'text-amber-400';

      return `
        <div class="building-card ${activeId === b.id ? 'active' : ''}" id="card-${b.id}" data-idx="${idx}">
          <div class="flex items-start justify-between gap-2">
            <h4 class="font-bold text-sm text-white leading-tight">${this._htmlEsc(b.name || 'Inmueble')}</h4>
            <span class="text-[10px] font-semibold px-2 py-0.5 rounded bg-slate-800 text-slate-300 border border-slate-700 whitespace-nowrap">${this._htmlEsc(b.badge || 'Comercial')}</span>
          </div>
          <p class="text-xs text-slate-400 mt-1">${this._htmlEsc(b.address || 'Somerset Corridor')}, Somerset NJ${b.preIdentified && b.preIdentSource ? ` · <span class="text-emerald-400/90 font-semibold">${this._htmlEsc(b.preIdentSource)}</span>` : ''}</p>
          <div class="text-[10px] text-cyan-300/90 mt-0.5 font-mono">⚡ ${potential.min}–${potential.max} RTUs · ${potential.basis}${potential.basis === 'proxy N3' ? ' (no medido)' : ''}</div>
          
          <div class="grid grid-cols-3 gap-2 mt-3 pt-2.5 border-t border-slate-800/80 text-[11px]">
            <div>
              <span class="text-slate-500 block text-[9px] uppercase">${isCounted ? 'Conteo campo' : (isScanned ? 'Auditadas CV' : 'Techo (sq ft)')}</span>
              <span class="font-mono tabular-nums font-bold text-slate-200">${isCounted ? `${readyCount} RTUs` : (isScanned ? `${unitCount} RTUs` : roofFt)}</span>
            </div>
            <div>
              <span class="text-slate-500 block text-[9px] uppercase">Capacidad</span>
              <span class="font-mono tabular-nums font-bold text-emerald-400">${tonLabel}</span>
            </div>
            <div>
              <span class="text-slate-500 block text-[9px] uppercase">Estado</span>
              <span class="font-mono tabular-nums font-bold ${statusCls}">${statusLabel}</span>
            </div>
          </div>
        </div>`;
    }).join('');

    const moreHtml = (!this.showAllBuildings && this.filteredBuildings.length > limit)
      ? `<button data-show-all="1" class="w-full mt-2 py-2 px-3 rounded-xl bg-slate-800 hover:bg-slate-700 text-cyan-300 text-xs font-bold border border-slate-700 transition-colors">Mostrar todos los edificios (${this.filteredBuildings.length})</button>`
      : '';
    listEl.innerHTML = cardsHtml + moreHtml;
    listEl.onclick = e => {
      if (e.target.closest('[data-show-all]')) {
        this.showAllBuildings = true;
        this.renderBuildingsList();
        return;
      }
      const card = e.target.closest('.building-card[data-idx]');
      if (!card) return;
      const b = this.filteredBuildings[Number(card.dataset.idx)];
      if (b) this.selectBuilding(b.id);
    };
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
      hvacSummary: { totalUnits: null, totalTonnage: null, tonnageRange: null, capacityText: "Sin medir (proxy)", estimatedPipelineValue: null, annualMaintenanceContractEst: null, pendingCVScan: true, capacityMethod: "N3", capacityStatus: "suggested" },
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
      b._intelDashboardReady = true;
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
      const curNameStr = String(b.name || '').trim();
      const addrNormCmp = String(b.address || info.address || '').trim().toLowerCase().replace(/[^a-z0-9]/g, '');
      const nameNormCmp = curNameStr.toLowerCase().replace(/[^a-z0-9]/g, '');
      const isGenericName = !curNameStr
        || curNameStr.startsWith("Edificio")
        || curNameStr.startsWith("Área Seleccionada")
        || curNameStr.startsWith("Inmueble")
        || /#\d{4,}/.test(curNameStr)
        || (addrNormCmp && nameNormCmp === addrNormCmp);
      const badPromoRx = /^(available|for\s+lease|for\s+sale|for\s+rent|now\s+leasing|space\s+available|leasing|lease|rent|parking|exit|entrance|reserved|private\s+property)$/i;
      const cleanPromo = (v) => {
        const s = String(v || '').trim();
        return (s && !/#\d{4,}/.test(s) && !badPromoRx.test(s)) ? s : '';
      };
      const promotedName = cleanPromo(info.resolvedBusinessName)
        || cleanPromo(!info.multiTenantNeedsReview ? info.name : '')
        || cleanPromo(info.primaryTenant)
        || (Array.isArray(info.tenants) && info.tenants.length >= 2 ? cleanPromo(`${info.tenants[0]} (+${info.tenants.length - 1} emp.)`) : cleanPromo(Array.isArray(info.tenants) && info.tenants[0]))
        || cleanPromo(info.operator)
        || cleanPromo(info.name);
      if (isGenericName && promotedName) {
        b.name = promotedName;
      }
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
      if (info.streetViewUrl && !this._isLegacyStreetViewUrl(info.streetViewUrl)) {
        b.streetViewUrl = info.streetViewUrl;
        b.contact.streetViewUrl = info.streetViewUrl;
        if (info.streetViewRoad) b.streetViewRoad = info.streetViewRoad;
      }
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
      this._refreshBuildingIntelModalIfOpen();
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
        if (isoBtn) { isoBtn.classList.add("scanning"); isoBtn.disabled = true; isoBtn.setAttribute('aria-busy', 'true'); }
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
                b._intelDashboardReady = true;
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
                b.doubtfulUnits = Array.isArray(scanRes.doubtfulUnits) ? scanRes.doubtfulUnits : [];
            }

            if (b && this.currentBuilding === b) {
                this.renderProspectDrawer(b);
            }
            this.renderBuildingsList();

            // Sin Captcha obligatorio tras el escaneo: las dudas quedan accesibles desde el botón de cerebro robótico arriba
            if (b && b.doubtfulUnits && b.doubtfulUnits.length > 0 && scanSeq === this._scanSeq && window.HVACMapManager) {
                HVACMapManager._showToast(`ℹ️ ${b.doubtfulUnits.length} duda(s) opcional(es) disponible(s) en el ícono 🧠 arriba.`);
            }
        } finally {
            if (scanSeq === this._scanSeq) {
                this.isFullScanning = false;
                if (this._fullScanAbortController === controller) {
                    this._fullScanAbortController = null;
                }
                if (isoBtn) { isoBtn.classList.remove("scanning"); isoBtn.disabled = false; isoBtn.removeAttribute('aria-busy'); }
                if (isoLbl) isoLbl.textContent = "ESCANEAR EDIFICIO";
                if (b && this.currentBuilding === b) {
                    this.renderProspectDrawer(b);
                }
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
        const hasDims = Number.isFinite(Number(it.lengthFt)) && Number(it.lengthFt) > 0 && Number.isFinite(Number(it.widthFt)) && Number(it.widthFt) > 0;
        const lFt = hasDims ? Number(it.lengthFt) : null;
        const wFt = hasDims ? Number(it.widthFt) : null;
        const capEst = (window.RTUTonnageEngine && window.RTUTonnageEngine.estimateCapacityFromDimensions)
          ? window.RTUTonnageEngine.estimateCapacityFromDimensions(lFt, wFt, 'ft', { dimensionsSource: hasDims ? 'Z21_footprint' : 'sin_medida' })
          : null;
        const capMethod = hasDims ? 'N2' : 'N4';
        const capStatus = hasDims ? 'estimated' : 'unknown';
        const capConf = capEst ? capEst.confidence : 0;
        const fmtT = (t) => (Number.isInteger(t) ? String(t) : String(t));
        const rngTxt = (capEst && capEst.minTons != null)
          ? `${capEst.minTons === capEst.maxTons ? fmtT(capEst.minTons) : `${fmtT(capEst.minTons)}–${fmtT(capEst.maxTons)}`} TR · por huella · pendiente de placa`
          : 'Sin medir · pendiente de placa';
        building.preAuditRTUs.push({
          id: idLbl,
          equipmentClass: "rtu_package",
          confirmed: true,
          label: `${idLbl} (Confirmada vía Captcha del Edificio)`,
          brand: "No requerido (solo rango)",
          modelSeries: "Sin marca inferida",
          topBrandMatches: [],
          capacityMethod: capMethod,
          capacityStatus: capStatus,
          capacityConfidence: capConf,
          capacityRangeObj: capEst ? { minTons: capEst.minTons, maxTons: capEst.maxTons, method: capMethod, status: capStatus, confidence: capConf, source: hasDims ? 'Z21_footprint' : 'sin_medida' } : null,
          estimatedTonnage: null,
          capacityRange: rngTxt,
          dimensions: { lengthFt: lFt, widthFt: wFt, heightFt: null, areaSqFt: hasDims ? Math.round(lFt * wFt) : null },
          heightSource: "Por medir",
          circleRadiusFt: hasDims ? Math.max(4.5, Math.min(13.0, Math.hypot(lFt, wFt) * 0.55)) : 6.0,
          fanCount: it.z21Fans || null,
          fansDetectedVisually: it.z21Fans || 0,
          fanCountSource: it.z21Fans ? "Detectados en Z21" : "Pendiente",
          fanLayout: it.z21Fans ? `${it.z21Fans} ventilador(es) detectados en Z21` : "Pendiente de inspección",
          refrigerant: "Por confirmar en placa",
          ageRangeEst: "Por confirmar en placa",
          ageYears: null,
          conditionTier: "Confirmada Visualmente (Captcha + IA)",
          replacementUrgency: "Media",
          visualDefects: ["Validada por usuario ante duda en azotea"],
          coordinates: { lat: it.lat, lon: it.lon },
          _trainedCoords: { lat: it.lat, lon: it.lon },
          estReplacementCost: null,
          annualPmValue: null,
          aiConsensus: "Captcha Edificio ✓",
          confidence: capConf
        });
      }
    });

    rejectedItems.forEach(it => {
      building.rejectedSpots.push({
        lat: it.lat, lon: it.lon,
        lengthFt: it.lengthFt || null, widthFt: it.widthFt || null,
        equipmentClass: it.negativeClass || "false_positive"
      });
    });

    const allUnits = building.preAuditRTUs;
    const dubSum = this.summarizeBuildingCapacity(building);
    building.hvacSummary = {
      ...building.hvacSummary,
      pendingCVScan: false,
      totalUnits: allUnits.length,
      totalTonnage: (dubSum.allN0N1 && dubSum.tonnageRange) ? dubSum.tonnageRange.min : null,
      tonnageRange: dubSum.tonnageRange,
      capacityText: dubSum.headlineText,
      estimatedPipelineValue: dubSum.pipelineVal,
      annualMaintenanceContractEst: dubSum.pmVal,
      capacityMethod: dubSum.bestMethod,
      capacityStatus: dubSum.bestStatus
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
          evidenceSnapshot: (b.evidenceSnapshot && !b.evidenceSnapshot.backfilled) ? b.evidenceSnapshot : null,
          isHoldout: !!b.isHoldout,
          confirmedUnits,
          pendingUnits,
          trainingMarkers: b.trainingMarkers || HVACMapManager.trainingMarkers || [],
          rejectedSpots: b.rejectedSpots || []
        })
      });
      if (!resp.ok) {
        let serverMsg = "";
        try {
          const errJson = await resp.json();
          serverMsg = errJson.message || errJson.error || "";
        } catch (_) {
          try { serverMsg = (await resp.text()).slice(0, 200); } catch (_) {}
        }
        throw new Error(`HTTP ${resp.status}${serverMsg ? ": " + serverMsg : ""}`);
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
   * Cuenta los círculos verdes de RTU dibujados en la azotea.
   * Incluye confirmados y pendientes; excluye rechazados y marcadores auxiliares.
   */
  countRooftopCircles(building) {
    const units = Array.isArray(building && building.preAuditRTUs) ? building.preAuditRTUs : [];
    return units.filter(u => {
      if (!u || !u.coordinates) return false;
      const lat = Number(u.coordinates.lat);
      const lon = Number(u.coordinates.lon);
      return Number.isFinite(lat) && Number.isFinite(lon);
    }).length;
  },

  /**
   * Confirma el conteo automáticamente desde los círculos de la azotea.
   * Registro ligero: NO entrena IA, NO toca contacto, NO calcula dinero.
   */
  async confirmBuildingCount(options = {}) {
    const b = this.currentBuilding;
    if (!b) {
      HVACMapManager._showToast("ℹ️ Selecciona un edificio antes de confirmar el conteo.");
      return;
    }
    if (this._isConfirmingCount) return;

    const targetBuilding = b;
    const remove = options.remove !== undefined ? !!options.remove : !!b.countConfirmed;
    const circleCount = this.countRooftopCircles(b);
    let confirmedCount = null;
    if (!remove) {
      confirmedCount = options.confirmedCount !== undefined ? options.confirmedCount : circleCount;
      if (!Number.isInteger(confirmedCount) || confirmedCount < 0 || confirmedCount > 500) {
        HVACMapManager._showToast("⚠️ Conteo automático fuera de rango (0–500). Escanea la azotea primero.");
        return;
      }
    }

    const evidenceCount = Number.isInteger(confirmedCount) ? confirmedCount : circleCount;
    const note = options.note !== undefined
      ? options.note
      : (remove
        ? (b.countNote || '')
        : `Conteo automático: ${evidenceCount} círculo(s) de RTU visibles en azotea (confirmados + pendientes)${evidenceCount === 0 ? ' · sin unidades detectadas' : ''}.`);
    const countEvidence = options.countEvidence || 'auto_circle_count';

    this._isConfirmingCount = true;
    const btn = document.getElementById('btnConfirmCount');
    if (btn) {
      btn.disabled = true;
      btn.innerHTML = `<span>⏳</span><span>Contando círculos...</span>`;
    }

    try {
      const resp = await fetch('/api/confirm-building-count', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          buildingId: b.id,
          osm_id: b.osm_id || null,
          name: b.name,
          address: b.address,
          coordinates: b.coordinates,
          confirmedCount: remove ? null : confirmedCount,
          countEvidence: countEvidence,
          note: String(note || '').slice(0, 400)
        })
      });
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok || data.status !== 'success') {
        throw new Error(data.message || data.error || `HTTP ${resp.status}`);
      }

      b.countConfirmed = data.action === 'confirmed';
      b.confirmedCount = data.confirmedCount;
      b.countConfirmedAt = data.countConfirmedAt || null;
      b.countEvidence = b.countConfirmed ? (data.countEvidence || countEvidence) : null;
      b.countNote = String(note || '');
      b.countReady = !!b.countConfirmed;
      b.countReadyCount = b.countConfirmed && Number.isInteger(data.confirmedCount) ? data.confirmedCount : null;
      if (b.countConfirmed && (!b.auditStatus || b.auditStatus === 'unreviewed')) b.auditStatus = 'count_confirmed';
      if (!b.countConfirmed && b.auditStatus === 'count_confirmed') b.auditStatus = 'unreviewed';

      this.applyFilters();
      this.renderGlobalStats();
      if (this.currentBuilding === b) this.renderProspectDrawer(b);
      HVACMapManager._showToast(
        data.action === 'confirmed'
          ? `✅ ${data.confirmedCount} círculo(s) contados automáticamente en ${b.name || 'este edificio'}. Sin entrenar IA.`
          : '✔ Conteo retirado para este edificio.'
      );
    } catch (e) {
      console.error("Error confirmando conteo:", e);
      HVACMapManager._showToast(`⚠️ No se pudo guardar el conteo (${e.message || 'conexión'}).`);
    } finally {
      this._isConfirmingCount = false;
      const latestBtn = document.getElementById('btnConfirmCount');
      if (latestBtn && this.currentBuilding === targetBuilding) {
        const circles = this.countRooftopCircles(targetBuilding);
        latestBtn.disabled = false;
        latestBtn.innerHTML = `<span>${targetBuilding.countConfirmed ? '✔' : '✅'}</span><span>${targetBuilding.countConfirmed ? `Conteo confirmado · ${targetBuilding.confirmedCount} (tocar para quitar)` : `Confirmar conteo automático (${circles})`}</span>`;
      }
    }
  },

  _htmlEsc(v) {
    return String(v == null ? '' : v)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  },

  /** Tarjetas agrupadas por tipo: contactos detectados + contactos añadidos a mano. */
  renderOutreachProfileHTML(b) {
    const list = this.buildOutreachContacts(b);
    const esc = s => this._htmlEsc(s);
    const manualList = this._normalizeOutreachContacts((b.contact || {}).outreachContacts);
    const groups = [];
    list.forEach(entry => {
      let g = groups.find(x => x.name === (entry.category || 'Otro'));
      if (!g) { g = { name: entry.category || 'Otro', items: [] }; groups.push(g); }
      g.items.push(entry);
    });
    const cards = groups.map(g => `
      <div class="pt-1.5">
        <div class="text-[10px] font-bold text-indigo-300 mb-1">${esc(g.name)} (${g.items.length})</div>
        <div class="space-y-1.5">
          ${g.items.map(entry => {
            const idx = manualList.findIndex(m => this._outreachKey(m) === this._outreachKey(entry));
            const manual = !!entry.manual;
            const value = entry.email || entry.phone || entry.website || entry.name || 'Sin dato';
            const link = entry.email ? `mailto:${entry.email}` : (entry.phone ? `tel:${String(entry.phone).replace(/[^0-9+]/g, '')}` : (/^https?:\/\//i.test(entry.website || '') ? entry.website : ''));
            return `<div class="rounded-lg border ${manual ? 'border-amber-700/50 bg-amber-950/20' : 'border-slate-800 bg-slate-950/60'} px-2 py-1.5 text-[10px] text-slate-300">
              <div class="flex items-start justify-between gap-2 flex-wrap">
                <div class="min-w-0 flex-1">
                  <div class="font-semibold ${entry.email ? 'text-emerald-300' : (entry.phone ? 'text-cyan-300' : 'text-slate-200')} truncate">
                    ${link ? `<a href="${esc(link)}" ${entry.website ? 'target="_blank" rel="noopener noreferrer"' : ''} class="hover:underline">${esc(value)}</a>` : esc(value)}
                  </div>
                  <div class="text-[9px] text-slate-400">${[entry.name, entry.role].filter(Boolean).map(esc).join(' · ') || 'Dato de contacto'}</div>
                  <div class="text-[9px] text-slate-500 truncate">Fuente: ${esc(entry.source || 'No registrada')}${entry.verified ? ' · ✅ verificado' : ''}${entry.needsReview ? ' · 👁️ pendiente de placa' : ''}${entry.note ? ' · ' + esc(entry.note) : ''}</div>
                </div>
                ${manual ? `<div class="flex gap-1 shrink-0">
                  <button type="button" onclick="HVACApp.editManualOutreachContact(${idx})" class="px-1.5 py-0.5 rounded border border-slate-700 text-slate-300 hover:bg-slate-700">✏️</button>
                  <button type="button" onclick="HVACApp.removeManualOutreachContact(${idx})" class="px-1.5 py-0.5 rounded border border-rose-800/50 text-rose-300 hover:bg-rose-950/40">🗑️</button>
                </div>` : ''}
              </div>
              ${entry.profileUrl ? `<div class="pt-1"><a href="${esc(entry.profileUrl)}" target="_blank" rel="noopener noreferrer" class="text-cyan-400 hover:underline">💼 Perfil público →</a></div>` : ''}
            </div>`;
          }).join('')}
        </div>
      </div>`).join('');
    const catOpts = ['Personas', 'Organizaciones', 'Correos electrónicos', 'Teléfonos', 'Web y enlaces', 'Otro'];
    return `<div class="rounded-xl border border-indigo-800/40 bg-indigo-950/20 p-2.5 space-y-1.5">
      <div class="flex items-center justify-between gap-2 flex-wrap">
        <div class="text-[11px] font-bold text-indigo-200">👥 Contactos posibles para acercamiento (${list.length})</div>
        <button type="button" onclick="HVACApp.refreshContactInfo()" class="px-2 py-1 rounded-md bg-slate-800 hover:bg-slate-700 text-[10px] font-bold text-cyan-300 border border-slate-700" title="Repite la búsqueda pública de contacto sin tocar el conteo ni la IA">🔄 Actualizar contacto</button>
      </div>
      <div class="text-[9px] text-slate-400 leading-snug">Agrupados por tipo y fuente. Son contactos posibles para acercamiento, no clientes confirmados; ninguno habilita dinero ni reemplaza los 3 checks.</div>
      ${cards || '<div class="text-[10px] text-amber-300">Sin contactos detectados todavía. Pulsa «Actualizar contacto» o añade uno a mano.</div>'}
      <details id="outreachAddDetails" class="pt-1.5 border-t border-indigo-900/60">
        <summary class="text-[10.5px] font-bold text-emerald-300 cursor-pointer select-none hover:text-emerald-200">➕ Añadir contacto a mano</summary>
        <div class="space-y-1.5 pt-2">
          <input id="outreachName" type="text" placeholder="Nombre o empresa" class="w-full bg-slate-950 border border-slate-700 rounded px-2 py-1 text-[10px] text-slate-200">
          <div class="grid grid-cols-2 gap-1.5">
            <select id="outreachCategory" class="bg-slate-950 border border-slate-700 rounded px-2 py-1 text-[10px] text-slate-200">${catOpts.map(x => `<option value="${esc(x)}">${esc(x)}</option>`).join('')}</select>
            <input id="outreachRole" type="text" placeholder="Rol / cargo" class="bg-slate-950 border border-slate-700 rounded px-2 py-1 text-[10px] text-slate-200">
          </div>
          <div class="grid grid-cols-2 gap-1.5">
            <input id="outreachEmail" type="email" placeholder="correo@empresa.com" class="bg-slate-950 border border-slate-700 rounded px-2 py-1 text-[10px] text-slate-200">
            <input id="outreachPhone" type="tel" placeholder="Teléfono" class="bg-slate-950 border border-slate-700 rounded px-2 py-1 text-[10px] text-slate-200">
          </div>
          <input id="outreachWebsite" type="url" placeholder="https://..." class="w-full bg-slate-950 border border-slate-700 rounded px-2 py-1 text-[10px] text-slate-200">
          <input id="outreachNote" type="text" placeholder="Nota / fuente (ej. placa en sitio)" class="w-full bg-slate-950 border border-slate-700 rounded px-2 py-1 text-[10px] text-slate-200">
          <input id="outreachEditIndex" type="hidden" value="-1">
          <button type="button" onclick="HVACApp.saveManualOutreachContact()" class="w-full px-2 py-1.5 rounded-md bg-emerald-700/70 hover:bg-emerald-600 text-[10px] font-bold text-white">💾 Guardar contacto</button>
        </div>
      </details>
    </div>`;
  },

  async refreshContactInfo() {
    const b = this.currentBuilding;
    if (!b) return;
    if (!b.coordinates || b.coordinates.lat == null || b.coordinates.lon == null) {
      HVACMapManager._showToast('⚠️ El edificio no tiene coordenadas para repetir la búsqueda.');
      return;
    }
    HVACMapManager._showToast('🔄 Repitiendo búsqueda pública de contacto...');
    try {
      const osm = b.osm_id ? `&osm_id=${encodeURIComponent(b.osm_id)}` : '';
      const nm = b.name ? `&name=${encodeURIComponent(b.name)}` : '';
      const r = await fetch(`/api/lookup-business?lat=${b.coordinates.lat}&lon=${b.coordinates.lon}${osm}${nm}`);
      const res = r.ok ? await r.json() : null;
      this._applyLookupInfoToBuilding(b, res);
      HVACMapManager._showToast(res && res.status === 'success' ? '✅ Contacto actualizado desde fuentes públicas.' : '⚠️ No se obtuvo nueva información pública.');
    } catch (_) {
      HVACMapManager._showToast('⚠️ No se pudo repetir la búsqueda de contacto.');
    }
  },

  async saveManualOutreachContact() {
    const b = this.currentBuilding;
    if (!b) return;
    const val = id => {
      const el = document.getElementById(id);
      return el ? String(el.value || '').trim() : '';
    };
    const rec = {
      id: `manual-${Date.now()}`,
      category: val('outreachCategory') || 'Otro',
      name: val('outreachName'), role: val('outreachRole'),
      email: val('outreachEmail'), phone: val('outreachPhone'), website: val('outreachWebsite'),
      note: val('outreachNote'), source: 'Añadido manualmente',
      createdAt: Math.floor(Date.now() / 1000)
    };
    if (!rec.name && !rec.email && !rec.phone && !rec.website) {
      HVACMapManager._showToast('⚠️ Escribe al menos un nombre, correo, teléfono o web.');
      return;
    }
    b.contact = b.contact || {};
    const list = this._normalizeOutreachContacts(b.contact.outreachContacts);
    const editIdx = parseInt(val('outreachEditIndex'), 10);
    if (Number.isInteger(editIdx) && editIdx >= 0 && editIdx < list.length) {
      list[editIdx] = { ...rec, id: list[editIdx].id, createdAt: list[editIdx].createdAt };
    } else {
      list.push(rec);
    }
    b.contact.outreachContacts = this._normalizeOutreachContacts(list);
    const ok = await this._persistOutreachContacts(b);
    HVACMapManager._showToast(ok ? `✅ Contacto guardado (${b.contact.outreachContacts.length}).` : '⚠️ Guardado en pantalla; el servidor no respondió.');
    this.renderProspectDrawer(b);
    this._refreshBuildingIntelModalIfOpen();
  },

  editManualOutreachContact(index) {
    const b = this.currentBuilding;
    if (!b) return;
    const m = this._normalizeOutreachContacts((b.contact || {}).outreachContacts)[index];
    if (!m) return;
    const set = (id, v) => { const el = document.getElementById(id); if (el) el.value = v || ''; };
    set('outreachName', m.name); set('outreachCategory', m.category); set('outreachRole', m.role);
    set('outreachEmail', m.email); set('outreachPhone', m.phone); set('outreachWebsite', m.website);
    set('outreachNote', m.note); set('outreachEditIndex', String(index));
    const first = document.getElementById('outreachName');
    const det = first && first.closest('details');
    if (det) det.open = true;
    if (first) first.scrollIntoView({ behavior: 'smooth', block: 'center' });
  },

  async removeManualOutreachContact(index) {
    const b = this.currentBuilding;
    if (!b) return;
    b.contact = b.contact || {};
    const list = this._normalizeOutreachContacts(b.contact.outreachContacts);
    if (index < 0 || index >= list.length) return;
    list.splice(index, 1);
    b.contact.outreachContacts = list;
    const ok = await this._persistOutreachContacts(b);
    HVACMapManager._showToast(ok ? '🗑️ Contacto retirado.' : '⚠️ Retirado en pantalla; el servidor no respondió.');
    this.renderProspectDrawer(b);
    this._refreshBuildingIntelModalIfOpen();
  },

  async _persistOutreachContacts(b) {
    try {
      const r = await fetch('/api/set-outreach-contacts', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          buildingId: b.id, name: b.name, osm_id: b.osm_id || null,
          coordinates: b.coordinates || null,
          contacts: this._normalizeOutreachContacts((b.contact || {}).outreachContacts)
        })
      });
      return r.ok;
    } catch (_) {
      return false;
    }
  },

  _isIntelDashboardUnlocked(b) {
    if (!b) return false;
    if (b._intelDashboardReady) return true;
    if (b.auditStatus === 'saved') return true;
    if (b.hvacSummary && b.hvacSummary.pendingCVScan === false) return true;
    return false;
  },

  _formatDecisionMakersInput(raw) {
    if (!raw) return '';
    if (Array.isArray(raw)) {
      return raw.map(d => {
        if (!d) return '';
        if (typeof d === 'string') return d.trim();
        const nm = String(d.name || '').trim();
        const tt = String(d.title || '').trim();
        return nm ? (tt ? `${nm} (${tt})` : nm) : tt;
      }).filter(Boolean).join('; ');
    }
    const s = String(raw).trim();
    return s === '[object Object]' ? '' : s;
  },

  _refreshBuildingIntelModalIfOpen() {
    const modal = document.getElementById("buildingIntelModal");
    if (modal && modal.classList.contains("open")) {
      this.renderBuildingIntelModalBody();
    }
  },

  openBuildingIntelModal() {
    const b = this.currentBuilding;
    if (!b) return;
    if (!this._isIntelDashboardUnlocked(b)) {
      HVACMapManager._showToast("🔒 Escanea primero el edificio para extraer los datos y desbloquear este Dashboard.");
      return;
    }
    const modal = document.getElementById("buildingIntelModal");
    if (!modal) return;
    this._intelActiveTab = 'all';
    this.renderBuildingIntelModalBody();
    modal.classList.add("open");
    if (!this._intelModalEscHandler) {
      this._intelModalEscHandler = (e) => {
        if (e.key === "Escape") this.closeBuildingIntelModal();
      };
      document.addEventListener("keydown", this._intelModalEscHandler);
    }
  },

  closeBuildingIntelModal() {
    const modal = document.getElementById("buildingIntelModal");
    if (modal) modal.classList.remove("open");
    if (this._intelModalEscHandler) {
      document.removeEventListener("keydown", this._intelModalEscHandler);
      this._intelModalEscHandler = null;
    }
  },

  renderBuildingIntelModalBody() {
    const body = document.getElementById("buildingIntelModalBody");
    const titleEl = document.getElementById("buildingIntelModalTitle");
    const b = this.currentBuilding;
    if (!body || !b) return;
    if (titleEl) titleEl.textContent = `Dashboard de Inteligencia — ${b.name || 'Inmueble'}`;

    const esc = s => this._htmlEsc(s);
    const c = b.contact || {};
    const p = c.parcel || b.parcelInfo || null;
    const cvf = c.contactVerification || null;
    const fp = c.fieldProvenance || {};
    const evSnap = b.evidenceSnapshot || null;
    const isRealVal = (v, badTokens = []) => {
      if (v === null || v === undefined) return false;
      const s = String(v).trim();
      if (!s || s === 'N/D') return false;
      return !badTokens.some(tok => s.includes(tok));
    };

    const hasRealPhone = isRealVal(c.phone, ['No listado', 'No encontrado', 'Pendiente', 'Buscando', 'Consultar', 'Directorio']);
    const hasAltPhone = isRealVal(c.altPhone, ['N/D', 'No listado', 'Pendiente']);
    const hasRealEmail = isRealVal(c.email, ['No listado', 'No encontrado', 'Pendiente', 'Buscando']) && String(c.email || '').includes('@') && !String(c.email || '').includes('audit-prospect');
    const hasRealWeb = Boolean(c.website && /^https?:\/\//i.test(String(c.website)) && !String(c.website).includes('franklintwpnj.org'));
    const hasRealOwner = isRealVal(c.propertyManager, ['Administrador de Planta', 'Pendiente', 'No listado']);
    const hasRealCompany = isRealVal(c.leasingCompany, ['Propietario Comercial', 'Pendiente']);
    const dmList = Array.isArray(c.decisionMakers) ? c.decisionMakers.filter(d => d && (d.name || d.title)) : [];
    const tenants = Array.isArray(c.tenants) ? c.tenants.filter(Boolean) : [];
    const signage = Array.isArray(c.streetSignage) ? c.streetSignage.filter(Boolean) : [];
    const conflicts = Array.isArray(c.conflictSources) ? c.conflictSources : [];
    const sources = Array.isArray(c.sources) ? c.sources : [];
    const secCorp = c.secCorporate && c.secCorporate.corporateLegalName ? c.secCorporate : null;
    const gleifEnt = c.gleifEntity && c.gleifEntity.legalName ? c.gleifEntity : null;
    const nonprofitRec = c.nonprofitRecord && c.nonprofitRecord.legalName ? c.nonprofitRecord : null;
    const nppesRecs = Array.isArray(c.nppesRecords) ? c.nppesRecords.filter(x => x && x.organizationName) : [];
    const curated = c.curatedDossier && c.curatedDossier.curatedAtIso ? c.curatedDossier : null;
    const curStages = Array.isArray(b._lastCurationStages) ? b._lastCurationStages : [];

    const autoPhotos = (Array.isArray(c.buildingPhotos) ? c.buildingPhotos : [])
      .filter(ph => ph && /^https?:\/\//i.test(String(ph.url || '')))
      .map(ph => ({ url: ph.url, source: ph.source || ph.title || 'Web' }));
    const manualPhotos = this._normalizePhotoEvidence(b.photoEvidence).photos.map(url => ({ url, source: 'Evidencia de campo' }));
    const photos = [...autoPhotos, ...manualPhotos].slice(0, 24);
    const streetUrl = this._normalizePhotoEvidence(b.photoEvidence).streetViewUrl || this._defaultStreetViewUrl(b);

    const lightPill = (state, label) => {
      const cfg = state === 'green'
        ? { dot: 'bg-emerald-400', cls: 'bg-emerald-950/60 text-emerald-300 border-emerald-600/50', icon: '🟢' }
        : state === 'amber'
          ? { dot: 'bg-amber-400', cls: 'bg-amber-950/55 text-amber-200 border-amber-600/50', icon: '🟡' }
          : { dot: 'bg-red-400', cls: 'bg-red-950/45 text-red-300 border-red-700/50', icon: '🔴' };
      return `<span class="inline-flex items-center gap-1 px-2 py-0.5 rounded-full border text-[10px] font-bold ${cfg.cls}"><span>${cfg.icon}</span><span>${esc(label)}</span></span>`;
    };
    const lockedZone = (title, hint) => `
      <div class="rounded-lg border border-dashed border-slate-700/90 bg-slate-950/65 px-2.5 py-2 flex items-center gap-2 text-[10.5px]">
        <span class="text-slate-500 shrink-0">🔒</span>
        <div class="min-w-0">
          <div class="font-semibold text-slate-400">${esc(title)}</div>
          <div class="text-[9.5px] text-slate-500 leading-tight">${esc(hint)}</div>
        </div>
      </div>`;

    const stCatastro = (p && (p.pamsPin || p.netValue || p.block)) ? 'green' : (p ? 'amber' : 'red');
    const stOwner = (hasRealOwner || hasRealCompany || dmList.length > 0)
      ? ((hasRealOwner && hasRealCompany) || dmList.length > 0 ? 'green' : 'amber')
      : 'red';
    const chanCnt = [hasRealPhone, hasRealEmail, hasRealWeb].filter(Boolean).length;
    const stChannels = chanCnt >= 2 ? 'green' : (chanCnt === 1 ? 'amber' : 'red');
    const stTenants = (c.primaryTenant || signage.length > 0)
      ? (c.multiTenantNeedsReview ? 'amber' : 'green')
      : (tenants.length > 0 ? 'amber' : 'red');
    const stPhotos = photos.length >= 2 ? 'green' : ((photos.length === 1 || streetUrl) ? 'amber' : 'red');
    const stCorp = (secCorp || (cvf && cvf.emailDomainMatch && cvf.mxVerified))
      ? 'green'
      : ((c.emailProvider || (cvf && (cvf.emailDomainMatch || cvf.mxVerified))) ? 'amber' : 'red');

    const masterScore = cvf && cvf.scorePct != null ? `${cvf.scorePct}/100` : null;
    const masterState = (cvf && cvf.tier === 'verified')
      ? 'green'
      : ((chanCnt >= 1 || stCatastro === 'green' || stOwner !== 'red') ? 'amber' : 'red');
    const cleanBadgeTxt = (cvf && cvf.badgeLabel) ? String(cvf.badgeLabel).replace(/^[🟢🟡🔴⚪]\s*/, '').trim() : '';
    const masterLabel = cleanBadgeTxt || (masterState === 'amber' ? 'Cobertura Parcial' : 'Sin Cobertura Pública');

    const provTag = (fk) => (fp[fk] && fp[fk].source) ? `<span class="text-[9px] text-slate-500 font-normal">(${esc(fp[fk].source)})</span>` : '';
    const activeTab = this._intelActiveTab || 'all';
    const isTab = (t) => activeTab === 'all' || activeTab === t;
    const pillarBtn = (tabKey, title, st) => {
      const active = activeTab === tabKey;
      const dot = st === 'green' ? '🟢' : st === 'amber' ? '🟡' : '🔴';
      return `<button type="button" onclick="HVACApp.setIntelTab('${tabKey}')" class="px-2 py-1.5 rounded-lg border flex items-center justify-between gap-1 text-[10px] font-semibold transition ${active ? 'bg-cyan-950/80 border-cyan-400/70 text-white shadow-sm' : 'bg-slate-950/90 border-slate-800 text-slate-300 hover:border-slate-700'}"><span class="truncate">${title}</span><span>${dot}</span></button>`;
    };
    const pe = this._normalizePhotoEvidence(b.photoEvidence);
    const photoCheckOk = !!(pe.streetViewReviewed && streetUrl);
    const wfInput = (id, label, value, placeholder = '') => `<label class="block text-[10px] text-slate-400 font-semibold">${label}<input id="${id}" type="text" value="${esc(value)}" placeholder="${esc(placeholder)}" class="w-full mt-0.5 bg-slate-950 border border-slate-700 rounded px-2 py-1 text-[11px] text-slate-200 outline-none focus:border-cyan-600"></label>`;
    const wfArea = (id, label, value, rows = 2, placeholder = '') => `<label class="block text-[10px] text-slate-400 font-semibold">${label}<textarea id="${id}" rows="${rows}" placeholder="${esc(placeholder)}" class="w-full mt-0.5 bg-slate-950 border border-slate-700 rounded px-2 py-1 text-[11px] text-slate-200 outline-none focus:border-cyan-600">${esc(value)}</textarea></label>`;

    const intelHtml = (isTab('all') || isTab('outreach')) ? `
      <div class="rounded-xl bg-slate-900/90 border border-slate-800 p-3 space-y-2.5">
        <div class="flex items-center justify-between gap-2 pb-1.5 border-b border-slate-800 flex-wrap">
          <span class="font-bold text-white text-xs">✏️ Edición con Fuentes Propias · Checks 2 y 3</span>
          <button type="button" onclick="HVACApp.saveWorkflowState()" class="px-3 py-1 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white font-bold text-[10.5px] transition">💾 Guardar fuentes propias</button>
        </div>
        <div class="grid grid-cols-1 lg:grid-cols-2 gap-3">
          <div class="rounded-lg bg-slate-950/75 border border-slate-800 p-2.5 space-y-1.5">
            <div class="text-[10.5px] font-bold text-cyan-300">2 · Contactos posibles para acercamiento (editable)</div>
            <div class="grid grid-cols-2 gap-1.5">
              ${wfInput('wfPhone', 'Teléfono', c.phone || '', 'Teléfono o «no listado»')}
              ${wfInput('wfEmail', 'Email', c.email || '', 'name@company.com')}
              ${wfInput('wfWebsite', 'Sitio web', c.website || '', 'https://...')}
              ${wfInput('wfOwner', 'Propietario', c.ownerName || '', 'Owner / dueño')}
              ${wfInput('wfOperator', 'Operador', c.operator || '', 'Operador')}
              ${wfInput('wfDecision', 'Personas / cargos', this._formatDecisionMakersInput(c.decisionMakers), 'Facilities / manager')}
            </div>
            ${wfArea('wfContactNotes', 'Fuente / nota de contacto', c.notes || '', 2, 'Ej.: teléfono de API; owner confirmado')}
          </div>
          <div class="rounded-lg bg-slate-950/75 border border-slate-800 p-2.5 space-y-1.5">
            <div class="flex items-center justify-between gap-2 flex-wrap">
              <span class="text-[10.5px] font-bold text-cyan-300">3 · Dirección, Street View y Fotos</span>
              <span class="text-[10px] font-mono ${photoCheckOk ? 'text-emerald-300' : 'text-amber-300'}">${pe.streetViewReviewed ? '👁️ Street View revisado ✓' : '⏳ Requisito Check 3: revisar SV'}</span>
            </div>
            ${wfInput('wfAddress', 'Dirección', b.address || '', 'Dirección completa')}
            <div class="flex items-end gap-1.5">
              <div class="flex-1 min-w-0">
                ${wfInput('wfStreet', `Enlace Google Street View${b.streetViewRoad ? ` (${esc(b.streetViewRoad)})` : ''}`, streetUrl || '', 'https://www.google.com/maps/@?api=1&map_action=pano&...')}
              </div>
              <button type="button" onclick="HVACApp.openGoogleStreetView(event)" class="shrink-0 px-2.5 py-1.5 rounded bg-cyan-600/30 hover:bg-cyan-600/50 text-cyan-200 border border-cyan-500/50 text-[10.5px] font-bold transition">${pe.streetViewReviewed ? '🌐 Reabrir SV' : '🌐 Revisar SV'}</button>
            </div>
            ${wfArea('wfPhotos', 'Fotos adicionales (opcional · 1 URL http(s) por línea)', pe.photos.join('\n'), 3, 'https://.../foto1.jpg')}
          </div>
        </div>
      </div>` : '';

    const cleanBusy = !!this._intelCurating;
    const chCheckOk = this._normalizeWorkflowChecks(b.workflowChecks).contact.approved;
    const curCats = (curated && curated.categoryLights) || {};
    const catPill = (lbl, val, st) => {
      const icon = st === 'green' ? '🟢' : st === 'amber' ? '🟡' : '🔴';
      return `<div class="rounded-lg bg-slate-950/85 border border-slate-800 px-2.5 py-1.5 flex items-center justify-between gap-2 text-[10px]">
        <div class="min-w-0">
          <div class="text-slate-400 font-semibold truncate">${esc(lbl)}</div>
          <div class="text-white font-bold truncate">${esc(val)}</div>
        </div>
        <span class="shrink-0">${icon}</span>
      </div>`;
    };
    const curationBannerHtml = (cleanBusy || curated || curStages.length > 0) ? `
      <div id="intelCuratedSummary" class="rounded-xl bg-gradient-to-br from-slate-900 via-slate-900 to-cyan-950/35 border ${curated ? 'border-emerald-500/45' : 'border-cyan-500/45'} p-3 space-y-2.5">
        <div class="flex items-center justify-between gap-2 flex-wrap">
          <div class="flex items-center gap-2 flex-wrap">
            <span class="text-xs font-bold text-white">${cleanBusy ? '⚙️ Ejecutando Pipeline de Curación (6 etapas)...' : (chCheckOk ? '✅ Datos Depurados y Catalogados · Check 2 Activado' : '📦 Catálogo Preparado')}</span>
            ${curated ? `<span class="px-2 py-0.5 rounded-full text-[10px] font-bold bg-emerald-950/70 text-emerald-300 border border-emerald-600/45">${curated.totalCatalogedItems || 0} ítems · ${curated.readinessPct || 0}% listo · ${curated.noiseRemoved || 0} ruido filtrado</span>` : ''}
          </div>
          ${curated && !cleanBusy ? `<button type="button" onclick="HVACLeadExporter.exportFullPdfReport(HVACApp.currentBuilding)" class="px-2.5 py-1 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-white text-[10.5px] font-bold transition">📑 Descargar PDF Ordenado</button>` : ''}
        </div>
        ${curStages.length > 0 ? `
          <div class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-1.5">
            ${curStages.map(st => `
              <div class="rounded-lg bg-slate-950/85 border ${st.status === 'done' ? 'border-emerald-700/45' : st.status === 'running' ? 'border-cyan-500/60' : 'border-slate-800'} px-2.5 py-1.5 text-[10px]">
                <div class="flex items-center justify-between gap-1 font-bold ${st.status === 'done' ? 'text-emerald-300' : st.status === 'running' ? 'text-cyan-300 animate-pulse' : 'text-slate-400'}">
                  <span class="truncate">${esc(st.label)}</span>
                  <span>${st.status === 'done' ? '✓' : st.status === 'running' ? '⏳' : '•'}</span>
                </div>
                <div class="text-[9.5px] text-slate-400 truncate mt-0.5">${esc(st.detail || '')}</div>
              </div>
            `).join('')}
          </div>` : ''}
        ${curated && !cleanBusy ? `
          <div class="grid grid-cols-2 sm:grid-cols-5 gap-1.5">
            ${catPill('I. Catastro / Reg.', `${(curated.cadastralCorp && curated.cadastralCorp.pamsPin) ? 'PIN OK' : 'Sin PIN'} · ${((curated.cadastralCorp && curated.cadastralCorp.corporateRegistries) || []).length} reg.`, curCats.cadastralCorp || 'amber')}
            ${catPill('II. Propietario/Dir.', `${(curated.peopleCatalog || []).length} perfil(es)`, curCats.peopleDirectory || 'amber')}
            ${catPill('III. Canales MX', `${[curated.channels && curated.channels.phone, curated.channels && curated.channels.email, curated.channels && curated.channels.website].filter(Boolean).length}/3 activos`, curCats.channels || 'amber')}
            ${catPill('IV. Ocupación', `${((curated.occupancyMedia && curated.occupancyMedia.tenants) || []).length} emp. · ${((curated.occupancyMedia && curated.occupancyMedia.streetSignage) || []).length} rót.`, curCats.occupancy || 'amber')}
            ${catPill('V. Evidencia Visual', `${(curated.occupancyMedia && curated.occupancyMedia.photosCount) || 0} foto(s)`, curCats.visual || 'amber')}
          </div>` : ''}
      </div>` : '';

    body.innerHTML = `
      <!-- Barra Maestra + Filtro Dinámico de Pilares / Fuentes -->
      <div class="rounded-xl bg-slate-900/95 border border-slate-700/80 p-3 space-y-2.5">
        <div class="flex items-start justify-between gap-3 flex-wrap">
          <div class="min-w-0">
            <div class="flex items-center gap-2 flex-wrap">
              ${lightPill(masterState, masterScore ? `${masterLabel} · ${masterScore}` : masterLabel)}
              ${b._isLookingUpContact ? '<span class="text-[10px] text-cyan-300 font-semibold animate-pulse">⏳ Consultando fuentes públicas...</span>' : ''}
              ${(sources.length > 0) ? `<span class="text-[10px] text-slate-400 font-mono">${sources.length} fuente(s) activas</span>` : ''}
            </div>
            <div class="text-[11px] text-slate-300 mt-1">${esc(c.canonicalAddress || b.address || 'Somerset Corridor')}, ${esc(b.city || 'Somerset')}, ${esc(b.state || 'NJ')} ${esc(b.zip || '08873')}</div>
          </div>
          <div class="flex items-center gap-1.5 shrink-0 flex-wrap">
            <button id="btnCleanOrganizeIntel" type="button" onclick="HVACApp.runCleanAndOrganizeIntel()" ${cleanBusy ? 'disabled' : ''} class="px-3 py-1.5 rounded-lg bg-gradient-to-r from-emerald-600 to-cyan-600 hover:from-emerald-500 hover:to-cyan-500 text-white border border-emerald-400/50 text-[11px] font-bold shadow-sm transition ${cleanBusy ? 'opacity-70 cursor-wait' : ''}">${cleanBusy ? '⏳ Catalogando...' : (curated && chCheckOk ? '✨ Re-catalogar Dossier (Check 2 ✓)' : '✨ Limpiar y Catalogar (Check 2)')}</button>
            <button type="button" onclick="HVACApp.refreshContactInfo()" class="px-2.5 py-1.5 rounded-lg bg-cyan-600/25 hover:bg-cyan-600/40 text-cyan-200 border border-cyan-500/45 text-[11px] font-bold transition">🔄 Re-extraer</button>
            ${(c.googleMapsUrl || b.coordinates) ? `<a href="${esc(c.googleMapsUrl || `https://www.google.com/maps/search/?api=1&query=${b.coordinates.lat},${b.coordinates.lon}`)}" target="_blank" rel="noopener noreferrer" class="px-2.5 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-200 border border-slate-700 text-[11px] font-semibold">📍 Maps</a>` : ''}
            ${streetUrl ? `<a href="${esc(streetUrl)}" onclick="return HVACApp.openGoogleStreetView(event)" target="_blank" rel="noopener noreferrer" class="px-2.5 py-1.5 rounded-lg ${pe.streetViewReviewed ? 'bg-emerald-950/70 text-emerald-300 border-emerald-500/50' : 'bg-slate-800 hover:bg-slate-700 text-cyan-300 border-slate-700'} border text-[11px] font-semibold">🌐 Street View${pe.streetViewReviewed ? ' ✓' : ''}</a>` : ''}
          </div>
        </div>

        <div class="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-7 gap-1.5">
          ${pillarBtn('all', '📋 Todo', masterState)}
          ${pillarBtn('catastro', '🏛️ Catastro', stCatastro)}
          ${pillarBtn('owner', '👔 Dueños/RE', stOwner)}
          ${pillarBtn('channels', '📞 Canales', stChannels)}
          ${pillarBtn('tenants', '🏬 Rótulos', stTenants)}
          ${pillarBtn('photos', '📸 Fotos', stPhotos)}
          ${pillarBtn('outreach', '✏️ Contactos', stChannels)}
        </div>
      </div>

      ${curationBannerHtml}

      ${(isTab('all') || isTab('owner') || isTab('channels') || isTab('tenants') || isTab('catastro')) ? `
      <div class="grid grid-cols-1 lg:grid-cols-2 gap-3">
        ${(isTab('all') || isTab('owner')) ? `
        <div class="rounded-xl bg-slate-900/90 border border-slate-800 p-3 space-y-2">
          <div class="flex items-center justify-between gap-2 pb-1.5 border-b border-slate-800">
            <span class="font-bold text-white text-xs">👔 Propietario, Real Estate &amp; Encargados</span>
            ${lightPill(stOwner, stOwner === 'green' ? 'Identificado' : stOwner === 'amber' ? 'Parcial' : 'Bloqueado')}
          </div>
          <div class="space-y-1.5 text-[11px]">
            ${(hasRealOwner || hasRealCompany) ? `
              <div class="rounded-lg bg-slate-950/80 border border-slate-800/90 px-2.5 py-2 space-y-1">
                <div class="flex items-center justify-between gap-2">
                  <span class="text-slate-400">Responsable / Dueño:</span>
                  <strong class="${hasRealOwner ? 'text-white' : 'text-slate-500 italic'}">${hasRealOwner ? esc(c.propertyManager) : 'No identificado'} ${provTag('ownerName')}</strong>
                </div>
                <div class="flex items-center justify-between gap-2">
                  <span class="text-slate-400">Cargo / Rol:</span>
                  <span class="text-emerald-300">${esc(c.decisionMakerTitle || 'Operaciones & Mantenimiento')}</span>
                </div>
                <div class="flex items-center justify-between gap-2">
                  <span class="text-slate-400">Empresa / Real Estate:</span>
                  <strong class="${hasRealCompany ? 'text-cyan-300' : 'text-slate-500 italic'}">${hasRealCompany ? esc(c.leasingCompany) : 'No listada'} ${provTag('operator')}</strong>
                </div>
              </div>` : lockedZone('Sin propietario ni empresa operadora', 'Catastro MOD-IV / OSM / Web sin titular concreto.')}
            ${secCorp
              ? `<div class="rounded-lg bg-cyan-950/25 border border-cyan-700/40 px-2.5 py-1.5 text-[10.5px] text-cyan-200">🏢 <strong>SEC EDGAR:</strong> ${esc(secCorp.corporateLegalName)}${secCorp.cik ? ` · CIK ${esc(secCorp.cik)}` : ''}</div>`
              : lockedZone('Registro SEC EDGAR bloqueado', 'Sin coincidencia corporativa pública en SEC EDGAR.')}
            ${gleifEnt
              ? `<div class="rounded-lg bg-emerald-950/25 border border-emerald-700/40 px-2.5 py-1.5 text-[10.5px] text-emerald-200">🌐 <strong>GLEIF LEI:</strong> ${esc(gleifEnt.legalName)}${gleifEnt.lei ? ` · ${esc(gleifEnt.lei)}` : ''}</div>`
              : ''}
            ${nonprofitRec
              ? `<div class="rounded-lg bg-indigo-950/25 border border-indigo-700/40 px-2.5 py-1.5 text-[10.5px] text-indigo-200">🏛️ <strong>IRS 990 (ProPublica):</strong> ${esc(nonprofitRec.legalName)}${nonprofitRec.ein ? ` · EIN ${esc(nonprofitRec.ein)}` : ''}${nonprofitRec.careOfName ? ` · C/O ${esc(nonprofitRec.careOfName)}` : ''}</div>`
              : ''}
            ${nppesRecs.length > 0
              ? `<div class="rounded-lg bg-sky-950/25 border border-sky-700/40 px-2.5 py-1.5 text-[10.5px] text-sky-200">🏥 <strong>CMS NPPES (US Gov):</strong> ${nppesRecs.slice(0, 2).map(np => esc(`${np.organizationName} (NPI ${np.npi})`)).join(' • ')}</div>`
              : ''}
            ${dmList.length > 0
              ? `<div class="space-y-1 pt-0.5">
                  <div class="text-[10px] font-bold text-indigo-300">Tomadores de decisión (${dmList.length})</div>
                  ${dmList.slice(0, 5).map(dm => `<div class="px-2 py-1 rounded bg-slate-950/80 border border-slate-800 flex items-center justify-between gap-2 text-[10px]">
                    <span class="text-white font-semibold truncate">${esc(dm.name || dm.role || 'Contacto')}</span>
                    <span class="text-slate-400 truncate">${esc(dm.title || dm.source || '')}</span>
                  </div>`).join('')}
                </div>`
              : lockedZone('Sin encargados / facilities nominados', 'Sin nombres de managers en JSON-LD/Web pública.')}
          </div>
          <div class="pt-1 flex items-center gap-2 flex-wrap text-[10px]">
            ${c.linkedinCompanyUrl ? `<a href="${esc(c.linkedinCompanyUrl)}" target="_blank" rel="noopener noreferrer" class="px-2 py-1 rounded bg-slate-800 hover:bg-slate-700 text-sky-300 border border-slate-700">💼 LinkedIn Empresa</a>` : ''}
            ${c.linkedinSearchUrl ? `<a href="${esc(c.linkedinSearchUrl)}" target="_blank" rel="noopener noreferrer" class="px-2 py-1 rounded bg-slate-800 hover:bg-slate-700 text-indigo-300 border border-slate-700">👔 Buscar Dueño / Facilities</a>` : ''}
          </div>
        </div>` : ''}

        ${(isTab('all') || isTab('channels')) ? `
        <div class="rounded-xl bg-slate-900/90 border border-slate-800 p-3 space-y-2">
          <div class="flex items-center justify-between gap-2 pb-1.5 border-b border-slate-800">
            <span class="font-bold text-white text-xs">📞 Canales Directos &amp; Validación MX</span>
            ${lightPill(stChannels, `${chanCnt}/3 canales`)}
          </div>
          <div class="space-y-1.5 text-[11px]">
            ${hasRealPhone
              ? `<div class="px-2.5 py-1.5 rounded-lg bg-slate-950/80 border border-slate-800 flex items-center justify-between gap-2">
                  <span class="text-slate-400">Teléfono Directo ${provTag('phone')}:</span>
                  <a href="tel:${esc(String(c.phone).replace(/[^0-9+]/g, ''))}" class="text-cyan-300 font-mono font-bold hover:underline">${esc(c.phone)}</a>
                </div>`
              : lockedZone('Teléfono directo no disponible', String(c.phone || 'Ninguna fuente pública expuso teléfono.'))}
            ${hasAltPhone
              ? `<div class="px-2.5 py-1.5 rounded-lg bg-slate-950/80 border border-slate-800 flex items-center justify-between gap-2">
                  <span class="text-slate-400">Línea Alterna:</span>
                  <span class="text-slate-200 font-mono">${esc(c.altPhone)}</span>
                </div>` : ''}
            ${hasRealEmail
              ? `<div class="px-2.5 py-1.5 rounded-lg bg-slate-950/80 border border-slate-800 flex items-center justify-between gap-2">
                  <span class="text-slate-400">Correo Electrónico ${provTag('email')}:</span>
                  <a href="mailto:${esc(c.email)}" class="text-emerald-300 font-mono hover:underline truncate">${esc(c.email)}</a>
                </div>`
              : lockedZone('Correo electrónico bloqueado', String(c.email || 'Sin correo público listado en fuentes.'))}
            ${hasRealWeb
              ? (() => {
                  const wp = fp.website;
                  const suspW = Boolean(c.multiTenantNeedsReview || (cvf && cvf.websiteSuspiciousDomain) || (wp && wp.status === 'needs_review'));
                  const brandW = Boolean(!suspW && (c.websiteScope === 'brand' || (cvf && cvf.websiteScope === 'brand') || (wp && wp.websiteScope === 'brand')));
                  return `<div class="px-2.5 py-1.5 rounded-lg bg-slate-950/80 border border-slate-800 flex items-center justify-between gap-2">
                    <span class="text-slate-400">Sitio Web ${provTag('website')}:</span>
                    <span class="flex items-center gap-1 min-w-0">
                      <a href="${esc(c.website)}" target="_blank" rel="noopener noreferrer" class="${(suspW || brandW) ? 'text-amber-300' : 'text-blue-400'} hover:underline truncate max-w-[200px]">${esc(String(c.website).replace(/^https?:\/\//, ''))}</a>
                      ${suspW ? '<span class="text-[9px] px-1 py-0.5 rounded bg-amber-950/70 text-amber-200 border border-amber-500/40 shrink-0">Revisar</span>' : (brandW ? '<span class="text-[9px] px-1 py-0.5 rounded bg-amber-950/70 text-amber-200 border border-amber-500/40 shrink-0">Marca</span>' : '')}
                    </span>
                  </div>`;
                })()
              : lockedZone('Sitio web no listado', String((fp.website && fp.website.lastReason) || 'Sin dominio corporativo asociado.'))}
          </div>
          ${(c.emailProvider || (cvf && (cvf.emailDomainMatch || cvf.mxVerified || (cvf.warnings && cvf.warnings.length))))
            ? `<div class="pt-1.5 border-t border-slate-800/80 text-[10px] space-y-1">
                <div class="flex items-center gap-1.5 flex-wrap">
                  ${c.emailProvider ? `<span class="px-1.5 py-0.5 rounded bg-slate-950 text-emerald-300 border border-slate-700">📧 MX: ${esc(c.emailProvider)}</span>` : ''}
                  ${(cvf && cvf.emailDomainMatch) ? '<span class="px-1.5 py-0.5 rounded bg-emerald-950/60 text-emerald-300 border border-emerald-700/40">✓ Dominio Web = Email</span>' : ''}
                  ${(cvf && cvf.independentSourcesCount) ? `<span class="text-slate-400 font-mono">${cvf.independentSourcesCount} fuente(s) indep.</span>` : ''}
                </div>
                ${(cvf && cvf.warnings && cvf.warnings.length) ? cvf.warnings.map(w => `<div class="text-amber-300">⚠️ ${esc(w)}</div>`).join('') : ''}
              </div>` : ''}
        </div>` : ''}

        ${(isTab('all') || isTab('tenants')) ? `
        <div class="rounded-xl bg-slate-900/90 border border-slate-800 p-3 space-y-2">
          <div class="flex items-center justify-between gap-2 pb-1.5 border-b border-slate-800">
            <span class="font-bold text-white text-xs">🏬 Empresa en Sitio, Inquilinos &amp; Rótulos Calle</span>
            ${lightPill(stTenants, c.multiTenantNeedsReview ? 'Multi-inquilino' : stTenants === 'green' ? 'Identificado' : stTenants === 'amber' ? 'Revisar / Parcial' : 'Bloqueado')}
          </div>
          <div class="space-y-1.5 text-[11px]">
            ${tenants.length > 0
              ? `<div class="rounded-lg bg-slate-950/80 border border-slate-800 px-2.5 py-2 space-y-1">
                  ${(c.multiTenantNeedsReview || (tenants.length >= 2 && !c.primaryTenant))
                    ? `<div class="text-amber-300 text-[10.5px] font-semibold">🟡 Múltiples empresas/inquilinos detectados (revisar):</div>`
                    : `<div class="text-emerald-300 text-[10.5px] font-semibold">🟢 Empresa principal: <span class="text-white">${esc(c.primaryTenant || tenants[0])}</span></div>`}
                  <div class="flex flex-wrap gap-1 pt-0.5">${tenants.map(t => `<span class="px-2 py-0.5 rounded bg-slate-900 border border-slate-700 text-slate-200 text-[10px]">${esc(t)}</span>`).join('')}</div>
                </div>`
              : lockedZone('Sin inquilino o POI comercial', 'OSM / Directorios sin comercios registrados en la huella.')}
            ${signage.length > 0
              ? `<div class="rounded-lg bg-cyan-950/25 border border-cyan-700/40 px-2.5 py-2 text-[10.5px] text-cyan-200">
                  <div class="font-bold text-emerald-300 mb-0.5">🪧 Rótulos leídos en calle (${c.streetPhotosCount || 0} vistas):</div>
                  <div>${esc(signage.join(' • '))}</div>
                </div>`
              : (Number(c.streetPhotosCount || 0) > 0
                  ? `<div class="rounded-lg bg-slate-950/75 border border-slate-800 px-2.5 py-1.5 text-[10px] text-slate-400">📷 ${c.streetPhotosCount} vista(s) analizadas sin letrero legible.</div>`
                  : lockedZone('Sin rótulos en calle', 'Street Vision no detectó letreros frontales legibles.'))}
            ${c.openingHours ? `<div class="text-[10px] text-slate-400">🕒 Horario: <span class="text-slate-200">${esc(c.openingHours)}</span></div>` : ''}
          </div>
        </div>` : ''}

        ${(isTab('all') || isTab('catastro')) ? `
        <div class="rounded-xl bg-slate-900/90 border border-slate-800 p-3 space-y-2">
          <div class="flex items-center justify-between gap-2 pb-1.5 border-b border-slate-800">
            <span class="font-bold text-white text-xs">🏛️ Catastro NJ (MOD-IV) &amp; Fuentes</span>
            ${lightPill(stCatastro, stCatastro === 'green' ? 'Registro oficial' : stCatastro === 'amber' ? 'Parcial' : 'Bloqueado')}
          </div>
          ${p ? `
            <div class="grid grid-cols-2 gap-1.5 text-[10.5px]">
              <div class="px-2 py-1.5 rounded bg-slate-950/80 border border-slate-800"><span class="text-slate-500 block text-[9px]">PIN / Bloque-Lote</span><span class="font-mono text-slate-200">${esc(p.pamsPin || 'N/D')}${(p.block || p.lot) ? ` · B${p.block || '?'}/L${p.lot || '?'}` : ''}</span></div>
              <div class="px-2 py-1.5 rounded bg-slate-950/80 border border-slate-800"><span class="text-slate-500 block text-[9px]">Clase / Zona / Acres</span><span class="text-amber-200">${esc(p.propClassLabel || p.propClass || 'Comercial')}${p.zoning ? ` · Z.${esc(p.zoning)}` : ''}${p.calcAcre ? ` · ${Number(p.calcAcre).toFixed(2)}ac` : ''}</span></div>
              <div class="px-2 py-1.5 rounded bg-slate-950/80 border border-slate-800"><span class="text-slate-500 block text-[9px]">Avalúo &amp; Mejoras</span><span class="font-mono text-emerald-300">${p.netValue ? `$${Math.round(Number(p.netValue) / 1000).toLocaleString()}k` : 'N/D'}${p.impValue ? ` (Mej. $${Math.round(Number(p.impValue) / 1000).toLocaleString()}k)` : ''}</span></div>
              <div class="px-2 py-1.5 rounded bg-slate-950/80 border border-slate-800"><span class="text-slate-500 block text-[9px]">Impuesto / Últ. Venta</span><span class="font-mono text-cyan-300">${(p.annualTax || p.lastYrTax) ? `$${Math.round(Number(p.annualTax || p.lastYrTax)).toLocaleString()}/año` : 'N/D'}${p.lastSale ? ` · ${esc(p.lastSale)}` : ''}</span></div>
            </div>
            ${p.mailAddress ? `<div class="text-[10px] text-slate-300 bg-slate-950/75 border border-slate-800 rounded px-2.5 py-1.5"><span class="text-slate-500">Dirección Fiscal Titular:</span> ${esc(p.mailAddress)}</div>` : ''}
            ${(p.deedRef || p.utilityProvider) ? `<div class="text-[10px] text-cyan-200/90">${p.deedRef ? `📜 ${esc(p.deedRef)}` : ''}${p.utilityProvider ? ` · ⚡ ${esc(p.utilityProvider)}` : ''}</div>` : ''}
          ` : lockedZone('Sin registro catastral NJ MOD-IV', 'Esta huella no devolvió PIN catastral del condado Somerset.')}
          ${conflicts.length > 0
            ? `<div class="rounded-lg border border-amber-700/50 bg-amber-950/30 px-2.5 py-1.5 text-[10px] text-amber-200 space-y-0.5">
                <div class="font-bold">🟡 Discrepancias entre fuentes (${conflicts.length}):</div>
                ${conflicts.slice(0, 3).map(cf => `<div>• <strong>${esc(cf.field)}:</strong> <span class="text-emerald-300">${esc(cf.winner.value)}</span> (${esc(cf.winner.source)}) vs <span class="text-slate-400">${esc(cf.alternative.value)}</span> (${esc(cf.alternative.source)})</div>`).join('')}
              </div>` : ''}
          ${sources.length > 0
            ? `<div class="text-[9.5px] text-slate-400 leading-snug pt-0.5">Fuentes: ${esc(sources.join(' • '))}${((c.licenseMatrix || (evSnap && evSnap.licenseMatrix) || []).length) ? ` • ⚖️ ${esc((c.licenseMatrix || evSnap.licenseMatrix).filter(l => l.requiresAttribution).map(l => l.attribution).filter((v, i, a) => a.indexOf(v) === i).slice(0, 3).join(', ') || 'Public Domain / ODbL')}` : ''}</div>` : ''}
        </div>` : ''}
      </div>` : ''}

      ${(isTab('all') || isTab('photos') || isTab('outreach')) ? `
      <div class="grid grid-cols-1 lg:grid-cols-12 gap-3">
        ${(isTab('all') || isTab('photos')) ? `
        <div class="${isTab('photos') ? 'lg:col-span-12' : 'lg:col-span-5'} rounded-xl bg-slate-900/90 border border-slate-800 p-3 space-y-2">
          <div class="flex items-center justify-between gap-2 pb-1.5 border-b border-slate-800">
            <span class="font-bold text-white text-xs">📸 Fotos del Lugar (${photos.length})</span>
            ${lightPill(stPhotos, photos.length > 0 ? `${photos.length} imagen(es)` : streetUrl ? 'Solo Street View' : 'Bloqueado')}
          </div>
          ${photos.length > 0
            ? `<div class="grid grid-cols-3 gap-1.5">
                ${photos.slice(0, 9).map(ph => `
                  <a href="${esc(ph.url)}" target="_blank" rel="noopener noreferrer" class="block rounded-lg overflow-hidden border border-slate-700 bg-slate-950 hover:border-cyan-400 transition" title="${esc(ph.source)}">
                    <img src="${esc(ph.url)}" class="w-full h-16 object-cover" loading="lazy" alt="${esc(ph.source)}">
                    <div class="text-[8.5px] text-slate-400 px-1 py-0.5 truncate">${esc(ph.source)}</div>
                  </a>
                `).join('')}
              </div>`
            : lockedZone('Sin fotografías encontradas del edificio', 'Verifica la fachada en Street View o pega URLs abajo.')}
        </div>` : ''}
        ${(isTab('all') || isTab('outreach')) ? `
        <div class="${isTab('outreach') ? 'lg:col-span-12' : 'lg:col-span-7'}">
          ${this.renderOutreachProfileHTML(b)}
        </div>` : ''}
      </div>` : ''}

      ${intelHtml}
    `;
  },

  setIntelTab(tab) {
    this._intelActiveTab = tab || 'all';
    this.renderBuildingIntelModalBody();
  },

  async runCleanAndOrganizeIntel() {
    const b = this.currentBuilding;
    if (!b) return;
    if (!this._isIntelDashboardUnlocked(b)) {
      HVACMapManager._showToast("🔒 Escanea primero el edificio para catalogar sus datos y activar el Check 2.");
      return;
    }
    if (this._intelCurating) return;

    const draft = this._collectWorkflowPayload({}) || {};
    const stepLabels = [
      ['sanitize', '1. Depuración y normalización', 'Eliminando placeholders y normalizando E.164/URLs...'],
      ['cadastral_corp', '2. Catastro & Registros Corp.', 'Consolidando MOD-IV, SEC, GLEIF, NPPES e IRS 990...'],
      ['ownership_people', '3. Directivos y Propietarios', 'Deduplicando titulares, managers y contactos propios...'],
      ['channels', '4. Canales Directos y MX', 'Clasificando teléfono, email MX, web oficial y RDAP...'],
      ['occupancy_media', '5. Ocupación, Rótulos y Fotos', 'Indexando inquilinos, rótulos calle y fotos...'],
      ['check2_ready', '6. Catalogado para Informe + Check 2', 'Preparando estructura para PDF y activando Check 2...']
    ];
    this._intelCurating = true;
    b._lastCurationStages = stepLabels.map(([id, label, detail], idx) => ({
      id, label, detail, status: idx === 0 ? 'running' : 'pending'
    }));
    this._refreshBuildingIntelModalIfOpen();

    let animIdx = 0;
    const animTimer = setInterval(() => {
      if (!this._intelCurating || !b._lastCurationStages) return;
      if (animIdx < b._lastCurationStages.length - 1) {
        b._lastCurationStages[animIdx].status = 'done';
        animIdx++;
        b._lastCurationStages[animIdx].status = 'running';
        this._refreshBuildingIntelModalIfOpen();
      }
    }, 140);

    try {
      const mergedContact = { ...(b.contact || {}), ...(draft.contact || {}) };
      const reqPayload = {
        buildingId: b.id,
        osm_id: b.osm_id || null,
        name: b.name || '',
        address: draft.address || b.address || '',
        city: b.city || 'Somerset',
        state: b.state || 'NJ',
        zip: b.zip || '08873',
        industry: b.industry || '',
        coordinates: b.coordinates || {},
        buildingMetrics: b.buildingMetrics || {},
        contact: mergedContact,
        photoEvidence: draft.photoEvidence || b.photoEvidence || {},
        workflowChecks: b.workflowChecks || {},
        units: b.preAuditRTUs || []
      };
      const resp = await fetch('/api/clean-organize-intel', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(reqPayload)
      });
      const data = await resp.json().catch(() => ({}));
      clearInterval(animTimer);
      if (!resp.ok || data.status !== 'success') {
        throw new Error(data.message || `HTTP ${resp.status}`);
      }
      b.contact = data.cleanedContact || b.contact;
      if (data.resolvedName) b.name = data.resolvedName;
      if (data.normalizedAddress) b.address = data.normalizedAddress;
      if (data.normalizedPhotoEvidence) b.photoEvidence = data.normalizedPhotoEvidence;
      if (data.checks) b.workflowChecks = data.checks;
      if (data.workflowStatus) {
        b.workflowStatus = data.workflowStatus;
        b.processed = data.workflowStatus === 'processed';
      }
      b.updatedAt = Math.floor(Date.now() / 1000);
      b._lastCurationStages = data.stages || [];
      this._intelCurating = false;

      this.renderProspectDrawer(b);
      this._refreshBuildingIntelModalIfOpen();
      this.applyFilters();
      this.renderGlobalStats();
      HVACMapManager._showToast(`✨ Datos depurados y catalogados (${data.catalogedCount || 0} ítems) · Check 2 activado (${data.approvedChecks || 0}/3)`);
    } catch (e) {
      clearInterval(animTimer);
      this._intelCurating = false;
      b._lastCurationStages = [];
      this._refreshBuildingIntelModalIfOpen();
      HVACMapManager._showToast(`⚠️ Error al limpiar/catalogar datos: ${e.message}`);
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
    // Preserva campos editables si el drawer se repinta por escaneo/acciones de unidades.
    let preservedDraft = null;
    if (isSameBuilding) {
      const hasDraft = document.getElementById('wfOwnResearch') || document.getElementById('wfManualContactName');
      if (hasDraft) {
        try { preservedDraft = this._collectWorkflowPayload({}); } catch (_) { preservedDraft = null; }
      }
    }
    this._lastDrawerBuildingId = b.id;

    const units = Array.isArray(b.preAuditRTUs) ? b.preAuditRTUs : [];
    const tel = b.imageTelemetry;
    const imgBadge = tel
      ? `<span class="text-[10px] px-2 py-0.5 rounded border font-semibold ${tel.correctionApplied ? 'bg-amber-950/50 text-amber-300 border-amber-600/40' : 'bg-emerald-950/40 text-emerald-300 border-emerald-700/40'}" title="Sobreexposición: ${tel.overexpPct || 0}% | Nitidez Laplacian: ${tel.blurScore || 0}">📷 ${tel.condition}</span>`
      : '';
    const drawerStage = this._stageOf(b);
    const auditBadge = drawerStage === 'processed'
      ? `<span class="text-[10px] px-2 py-0.5 rounded bg-emerald-600/20 text-emerald-300 border border-emerald-500/40 font-bold">✅ Procesado (3/3)</span>`
      : drawerStage === 'work'
        ? `<span class="text-[10px] px-2 py-0.5 rounded bg-amber-950/40 text-amber-300 border border-amber-700/40 font-bold">🔧 En trabajo (${this._workflowApprovedCount(b)}/3)</span>`
        : drawerStage === 'noequipment'
          ? `<span class="text-[10px] px-2 py-0.5 rounded bg-slate-800 text-slate-400 border border-slate-700 font-semibold">🚫 Sin equipos</span>`
          : `<span class="text-[10px] px-2 py-0.5 rounded bg-slate-800 text-amber-300 border border-slate-700 font-semibold">🆕 Sin Procesar</span>`;
    const countBadge = b.countConfirmed
      ? `<span class="text-[10px] px-2 py-0.5 rounded bg-cyan-600/20 text-cyan-200 border border-cyan-500/40 font-bold" title="Conteo automático de círculos en azotea${b.countConfirmedAt ? ' guardado el ' + new Date(b.countConfirmedAt * 1000).toLocaleString() : ''}">✅ Conteo ${b.confirmedCount}</span>`
      : '';
    const drawerCircleCount = this.countRooftopCircles(b);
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
    const noEquipBadge = b.noEquipment
      ? `<span class="text-[10px] px-2 py-0.5 rounded bg-slate-700/70 text-slate-300 border border-slate-500/50 font-bold" title="Marcado sin equipos: no aparece en cola, trabajo ni estadísticas">🚫 Sin equipos</span>`
      : '';
    const holdoutIdsList = ((this.activeStats && this.activeStats.recognitionMetrics && this.activeStats.recognitionMetrics.holdout && this.activeStats.recognitionMetrics.holdout.buildingIds) || []);
    const isHoldoutB = !!b.isHoldout || holdoutIdsList.includes(b.id);
    const holdoutBtnCls = isHoldoutB
      ? 'bg-indigo-600/35 text-indigo-200 border-indigo-400/60'
      : 'bg-slate-800/80 hover:bg-slate-700 text-slate-300 border-slate-700';

    if (preservedDraft) {
      b.address = preservedDraft.address || b.address;
      b.commercialDossier = { ...(b.commercialDossier || {}), ...(preservedDraft.commercialDossier || {}) };
      b.contact = { ...(b.contact || {}), ...(preservedDraft.contact || {}) };
      b.photoEvidence = preservedDraft.photoEvidence || b.photoEvidence;
    }

    const intelUnlocked = this._isIntelDashboardUnlocked(b);
    const intelExtracting = Boolean(b._isLookingUpContact || this.isFullScanning);
    const intelBtnCls = intelExtracting
      ? 'bg-cyan-950/60 border-cyan-400/70 text-cyan-300 animate-pulse cursor-wait'
      : (intelUnlocked
          ? 'bg-cyan-950/70 hover:bg-cyan-900/80 border-cyan-500/60 hover:border-cyan-400 text-cyan-300 shadow-[0_0_12px_rgba(90,209,193,0.25)] cursor-pointer'
          : 'bg-slate-900 border-slate-700/80 text-slate-500 opacity-55 cursor-not-allowed grayscale');
    const intelTitle = intelExtracting
      ? 'Extrayendo datos de fuentes públicas para el Dashboard...'
      : (intelUnlocked
          ? 'Abrir Dashboard de Inteligencia del Inmueble (Fuentes, Contactos, Fotos & Catastro)'
          : 'Bloqueado: escanea este edificio primero para extraer datos de las fuentes');

    drawerEl.innerHTML = `
      <!-- Cabecera del Inmueble -->
      <div class="drawer-header">
        <div class="flex items-center justify-between gap-2 flex-wrap">
          <div class="flex items-center gap-1.5 flex-wrap">
            <span class="brand-badge">${this._htmlEsc(b.badge || 'COMERCIAL')}</span>
            ${auditBadge}
            ${countBadge}
            ${multiPartBadge}
            ${dsmBadge}
            ${imgBadge}
            ${snapBadge}
            ${noEquipBadge}
          </div>
          <button onclick="HVACMapManager.openGoogle3DView()" class="text-xs bg-slate-800 hover:bg-slate-700 text-cyan-400 font-semibold px-2.5 py-1 rounded border border-slate-700 flex items-center gap-1 transition-colors">
            <span>🛰️</span>
            <span>Vista 3D</span>
          </button>
        </div>
        <div class="flex items-start justify-between gap-2 mt-1.5">
          <h2 class="text-lg font-extrabold text-white leading-snug min-w-0 flex-1">${this._htmlEsc(b.name || 'Inmueble')}</h2>
          <button id="btnBuildingIntelHub" type="button" onclick="HVACApp.openBuildingIntelModal()" ${(!intelUnlocked || intelExtracting) ? 'disabled' : ''}
            class="relative shrink-0 inline-flex items-center justify-center w-9 h-9 rounded-xl border transition-all ${intelBtnCls}"
            title="${intelTitle}" aria-label="${intelTitle}">
            <svg viewBox="0 0 24 24" class="w-5 h-5" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
              <path d="M7 5.5A2.5 2.5 0 0 1 9.5 3H18v15H9.5A2.5 2.5 0 0 0 7 20.5V5.5Z"/>
              <path d="M7 18V5.5"/>
              <path d="M10.5 7.5h4.5M10.5 11h4.5M10.5 14.5h3"/>
              <path d="M2 7h5M2 12h5M2 17h5M18 8h4M18 14h4"/>
              <circle cx="2" cy="7" r="1" fill="currentColor"/><circle cx="2" cy="12" r="1" fill="currentColor"/><circle cx="2" cy="17" r="1" fill="currentColor"/>
              <circle cx="22" cy="8" r="1" fill="currentColor"/><circle cx="22" cy="14" r="1" fill="currentColor"/>
            </svg>
            ${!intelUnlocked ? '<span class="absolute -bottom-1 -right-1 text-[9px] leading-none bg-slate-950 rounded-full p-0.5 border border-slate-700">🔒</span>' : '<span class="absolute -top-0.5 -right-0.5 w-2.5 h-2.5 rounded-full bg-emerald-400 border border-slate-950"></span>'}
          </button>
        </div>
        <p class="text-xs text-slate-400 mt-0.5">${this._htmlEsc(b.address || 'Somerset Corridor')}, ${this._htmlEsc(b.city || 'Somerset')}, ${this._htmlEsc(b.state || 'NJ')} ${this._htmlEsc(b.zip || '08873')}</p>
        <div class="grid grid-cols-3 gap-1.5 mt-2">
          <button onclick="HVACApp.runFullBuildingScan()" ${this.isFullScanning ? 'disabled aria-busy="true"' : ''} class="min-h-[38px] py-1 px-2 rounded-lg text-[11.5px] font-bold ${this.isFullScanning ? 'bg-amber-600/30 text-amber-200 border-amber-500/40 opacity-80 cursor-wait' : 'bg-cyan-600/25 hover:bg-cyan-600/40 text-cyan-300 border-cyan-500/40'} border flex items-center justify-center gap-1 transition-colors">
            <span>🔍</span>
            <span>${this.isFullScanning ? 'Escaneando...' : 'Escanear'}</span>
          </button>
          <button id="btnDrawerSaveAudit" onclick="HVACApp.saveCurrentBuildingAudit()" title="Guarda la auditoría y entrena la IA. NO marca los 3 checks: para cerrar el estudio usa «Completar estudio»." class="min-h-[38px] py-1 px-2 rounded-lg text-[11.5px] font-bold bg-cyan-600 hover:bg-cyan-500 text-white shadow flex items-center justify-center gap-1 transition-colors">
            <span>💾</span>
            <span>${isHoldoutB ? 'Guardar Patrón' : 'Auditoría + IA'}</span>
          </button>
          <button onclick="HVACApp.toggleCurrentBuildingHoldout()" class="min-h-[38px] py-1 px-2 rounded-lg text-[11.5px] font-bold border ${holdoutBtnCls} flex items-center justify-center gap-1 transition-colors" title="Congelar como edificio patrón Holdout para medir Recall real sin entrenar sobre él">
            <span>${isHoldoutB ? '🔒' : '🎯'}</span>
            <span>${isHoldoutB ? 'Holdout ✓' : 'Holdout'}</span>
          </button>
        </div>
        <div class="grid grid-cols-2 gap-1.5 mt-1.5">
          <button id="btnConfirmCount" onclick="HVACApp.confirmBuildingCount()" class="min-h-[36px] py-1 px-2 rounded-lg text-[11px] font-bold border flex items-center justify-center gap-1 transition-colors ${b.countConfirmed ? 'bg-emerald-600/20 hover:bg-emerald-600/35 text-emerald-300 border-emerald-500/40' : 'bg-cyan-950/50 hover:bg-cyan-900/60 text-cyan-300 border-cyan-700/50'}" title="Cuenta automáticamente los círculos verdes de RTU visibles en la azotea (confirmados + pendientes). No entrena IA ni calcula dinero.">
            <span>${b.countConfirmed ? '✔' : '✅'}</span>
            <span id="btnConfirmCountLabel" class="truncate">${b.countConfirmed ? `Conteo: ${b.confirmedCount} ✓` : `Confirmar conteo (${drawerCircleCount})`}</span>
          </button>
          <button id="btnNoEquipment" onclick="HVACApp.toggleNoEquipmentFlag()" class="min-h-[36px] py-1 px-2 rounded-lg text-[11px] font-bold border flex items-center justify-center gap-1 transition-colors ${b.noEquipment ? 'bg-slate-700/70 hover:bg-slate-600/70 text-slate-200 border-slate-500/50' : 'bg-slate-900/70 hover:bg-slate-800 text-slate-300 border-slate-700'}" title="${b.noEquipment ? 'Volver a la cola' : 'Marcar sin equipos: oculta de trabajo y estadísticas'}">
            <span>${b.noEquipment ? '↩️' : '🚫'}</span>
            <span id="btnNoEquipmentLabel" class="truncate">${b.noEquipment ? 'Volver a la cola' : `Sin equipos${drawerCircleCount ? ` (${drawerCircleCount})` : ''}`}</span>
          </button>
        </div>
        <div class="mt-1.5 grid grid-cols-3 gap-1 select-none" title="Ir directo a una sección del edificio">
          <button type="button" onclick="HVACApp.scrollDrawerSection('drawerSectionWorkflow')" class="min-h-[34px] px-1.5 rounded-md bg-slate-800/80 hover:bg-slate-700 text-[10.5px] font-bold text-amber-200 border border-slate-700 truncate">🧾 Flujo</button>
          <button type="button" onclick="HVACApp.scrollDrawerSection('drawerSectionUnits')" class="min-h-[34px] px-1.5 rounded-md bg-slate-800/80 hover:bg-slate-700 text-[10.5px] font-bold text-emerald-200 border border-slate-700 truncate">❄️ Equipos</button>
          <button type="button" onclick="HVACApp.scrollDrawerSection('drawerSectionExport')" class="min-h-[34px] px-1.5 rounded-md bg-slate-800/80 hover:bg-slate-700 text-[10.5px] font-bold text-slate-200 border border-slate-700 truncate">📑 Exportar</button>
        </div>
      </div>

      <!-- v1.5.0: el flujo de trabajo va primero, con progreso y siguiente paso -->
      ${this._renderWorkflowSectionHTML(b)}

      <!-- Inventario Unificado en Renglones de Unidades RTU en Techo -->
      ${(() => {
        const allUnits = units;
        const confirmedUnits = allUnits.filter(u => !!u.confirmed);
        const pendingUnits = allUnits.filter(u => !u.confirmed);
        let verifiedTons = 0;
        let estMinTons = 0;
        let estMaxTons = 0;
        let hasEstRange = false;
        confirmedUnits.forEach(u => {
          const ci = this.getUnitCapacityInfo(u);
          if (ci.allowMoney && ci.minTons != null) {
            verifiedTons += (ci.maxTons != null ? (ci.minTons + ci.maxTons) / 2 : ci.minTons);
          } else if (ci.minTons != null && ci.maxTons != null) {
            estMinTons += ci.minTons;
            estMaxTons += ci.maxTons;
            hasEstRange = true;
          }
        });
        const fmtTr = v => v.toFixed(1).replace(/\.0$/, '');
        let confirmedLabel = `${confirmedUnits.length} conf.`;
        if (verifiedTons > 0 && hasEstRange) {
          confirmedLabel = `${fmtTr(verifiedTons)} TR verif. + ~${Math.round(estMinTons)}–${Math.round(estMaxTons)} TR`;
        } else if (verifiedTons > 0) {
          confirmedLabel = `${fmtTr(verifiedTons)} TR verif.`;
        } else if (hasEstRange) {
          confirmedLabel = `~${Math.round(estMinTons)}–${Math.round(estMaxTons)} TR est.`;
        }
        const auxMarkers = (b.trainingMarkers || HVACMapManager.trainingMarkers || []);
        return `
      <div id="drawerSectionUnits" class="drawer-section">
        <div class="section-title flex-wrap gap-1.5">
          <div class="flex items-center gap-1.5 flex-wrap">
            <span class="text-emerald-400">❄️ Equipos en Azotea (${allUnits.length})</span>
            <span class="text-[10px] font-mono px-1.5 py-0.5 rounded bg-slate-900 border border-slate-700 text-slate-300">
              <strong class="text-emerald-300">${confirmedUnits.length}✓</strong> · <strong class="text-amber-300">${pendingUnits.length} pend</strong> · ${confirmedLabel}
            </span>
          </div>
          <div class="flex items-center gap-2 text-[10px]">
            ${pendingUnits.length > 0 ? `<button onclick="HVACApp.zoomNextPendingUnit()" class="text-amber-300 hover:underline font-bold" title="Hacer Zoom 21 automático sobre el siguiente equipo pendiente">🎯 Sig. Z21</button>` : ''}
            <button onclick="HVACMapManager.togglePinningMode()" class="text-cyan-400 hover:underline font-bold">⭕ Agregar</button>
            <button onclick="HVACMapManager.runDetectionScan()" class="text-emerald-400 hover:underline">Barrido Z21</button>
          </div>
        </div>

        ${allUnits.length > 0
          ? `<div class="rounded-xl border border-slate-800 bg-slate-950/60 divide-y divide-slate-800/80 overflow-hidden">
              ${allUnits.map(u => this._renderRTUCardHTML(u)).join('')}
            </div>`
          : `<div class="text-[11px] text-slate-400 bg-slate-900/60 border border-slate-800 rounded-lg p-2.5">Sin equipos detectados en azotea. Usa <strong>🔍 Escanear</strong> o <strong>⭕ Agregar</strong>.</div>`
        }
        ${auxMarkers.length > 0 ? `
          <div class="mt-2 bg-slate-900/70 border border-slate-800 rounded-lg p-2 space-y-1">
            <div class="text-[10px] text-slate-300 font-semibold">🧠 Marcadores auxiliares (${auxMarkers.length}):</div>
            <div class="flex flex-wrap gap-1">
              ${auxMarkers.map((m, idx) => {
                const icon = m.equipmentClass === 'exhaust_fan' ? '🌀 Fan' : (m.equipmentClass === 'condenser' ? '⚙️ Cond' : '🪟 FP');
                return `<span class="inline-flex items-center gap-1 text-[10px] px-2 py-0.5 rounded-full bg-slate-800 border border-slate-700 text-slate-200">
                  <span>${icon}</span>
                  <button onclick="HVACApp.deleteLearningMarker(${idx}, null, '${HVACMapManager.markerLocator(m)}')" class="text-red-400 hover:text-red-300 font-bold ml-0.5" title="Eliminar marcador de aprendizaje">✕</button>
                </span>`;
              }).join('')}
            </div>
          </div>` : ''}
      </div>
        `;
      })()}

      <!-- El flujo de trabajo se renderiza justo después de la cabecera (v1.5.0) -->

      <!-- Acciones y Exportaciones -->
      <div id="drawerSectionExport" class="drawer-section">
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
    this._refreshAiDiagnosticHub();
  },

  _renderRTUCardHTML(u) {
    const loc = HVACMapManager.unitLocator(u);
    const dims = u.dimensions || {};
    const uc = this.getUnitCapacityInfo(u);
    const capTxt = uc.text;
    const htTxt = dims.heightFt != null ? `×${dims.heightFt}'` : '';
    const dimTxt = (dims.lengthFt != null && dims.widthFt != null)
      ? `${dims.lengthFt}'×${dims.widthFt}'${htTxt}`
      : 'Sin medir';
    const fanCnt = Number.isFinite(Number(u.fanCount)) && Number(u.fanCount) > 0 ? `${u.fanCount}F` : '';
    const dsmFt = u.lidarVerified ? u.lidarHeightFt : u.solarDsmHeightFt;
    const visFinishTxt = u.surfaceFinish || 'Apariencia estándar comercial';
    const visFeatures = u.visualFeatures || {};
    const rustNote = (visFeatures.rustPct != null && visFeatures.rustPct >= 2.5) ? ` • Óxido ${visFeatures.rustPct}%` : '';
    const ageBadgeTxt = u.ageRangeEst || (u.ageYears != null ? `~${u.ageYears} años` : 'Confirmar placa');
    const rowTooltip = `${this._htmlEsc(u.label || u.id)} • ${dimTxt} • ${uc.method} (${uc.confidence}%) • ${ageBadgeTxt} • ${this._htmlEsc(visFinishTxt + rustNote)}${u.aiConsensus ? ` • ${this._htmlEsc(u.aiConsensus)}` : ''}`;
    const rowAccent = u.confirmed
      ? 'border-l-2 border-l-emerald-500 bg-emerald-950/10 hover:bg-emerald-950/20'
      : 'border-l-2 border-l-amber-400/80 hover:bg-slate-900/80';

    return `
      <div class="px-2.5 py-1.5 flex items-center justify-between gap-2 transition-colors ${rowAccent}" title="${rowTooltip}">
        <div class="min-w-0 flex-1 space-y-0.5">
          <div class="flex items-center gap-1.5 flex-wrap">
            <span class="text-[10px] font-bold px-1 py-0.5 rounded ${u.confirmed ? 'bg-emerald-500/20 text-emerald-300' : 'bg-amber-500/15 text-amber-300'}">${u.confirmed ? '✓' : '○'}</span>
            <button type="button" onclick="HVACMapManager.focusUnitById('${u.id}', '${loc}')" class="font-mono font-bold text-white text-xs hover:text-cyan-300 transition-colors">${this._htmlEsc(u.id)}</button>
            <span class="font-mono tabular-nums text-[10px] text-slate-300">${dimTxt}${fanCnt ? ` · ${fanCnt}` : ''}</span>
            <span class="font-mono tabular-nums text-[10px] font-bold px-1.5 py-0.5 rounded bg-emerald-950/70 text-emerald-300 border border-emerald-700/40">${this._htmlEsc(capTxt)}</span>
          </div>
          <div class="flex items-center gap-1 flex-wrap text-[9px] leading-none">
            ${u.lidarVerified
              ? `<span class="px-1 py-0.5 rounded bg-emerald-950/70 text-emerald-300 border border-emerald-700/40 font-semibold">📐 ${u.lidarHeightFt}ft N0</span>`
              : (dsmFt != null ? `<span class="px-1 py-0.5 rounded bg-emerald-950/60 text-emerald-300 border border-emerald-700/35">📐 ${dsmFt}ft</span>` : '')}
            ${u.multiDateScore != null ? `<span class="px-1 py-0.5 rounded bg-sky-950/70 text-sky-300 border border-sky-700/40">MF ${Math.round(u.multiDateScore * 100)}%</span>` : ''}
            ${u.rowCollinear ? `<span class="px-1 py-0.5 rounded bg-amber-950/70 text-amber-300 border border-amber-700/40">Fila</span>` : ''}
            ${u.aiConsensus ? `<span class="px-1 py-0.5 rounded bg-indigo-950/70 text-indigo-300 border border-indigo-700/40 truncate max-w-[175px]">${this._htmlEsc(u.aiConsensus)}</span>` : ''}
          </div>
        </div>
        <div class="shrink-0 flex items-center gap-1">
          <button type="button" onclick="HVACMapManager.focusUnitById('${u.id}', '${loc}')" class="px-1.5 py-1 rounded bg-slate-800/90 hover:bg-slate-700 text-cyan-300 border border-slate-700 text-[10px] font-bold" title="Acercar en Zoom 21">Z21</button>
          ${!u.confirmed ? `<button type="button" onclick="HVACApp.confirmRTUUnit('${u.id}', null, '${loc}')" class="px-1.5 py-1 rounded bg-emerald-950/70 hover:bg-emerald-800/70 text-emerald-300 border border-emerald-700/40 text-[10px] font-bold" title="Confirmar unidad real y entrenar IA">✓</button>` : ''}
          <button type="button" onclick="HVACApp.rejectFalsePositiveRTU('${u.id}', null, '${loc}')" class="px-1.5 py-1 rounded bg-red-950/70 hover:bg-red-800/70 text-red-300 border border-red-700/40 text-[10px] font-bold" title="Descartar falso positivo y entrenar IA">✕</button>
          <button type="button" onclick="HVACApp.deleteMistakenRTU('${u.id}', null, '${loc}')" class="px-1.5 py-1 rounded bg-slate-800/90 hover:bg-slate-700 text-slate-300 border border-slate-700 text-[10px] font-bold" title="Borrar círculo colocado por error">🗑️</button>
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
    HVACMapManager.focusUnitById(pending.id, HVACMapManager.unitLocator(pending));
    const pCap = this.getUnitCapacityInfo(pending);
    HVACMapManager._showToast(`🔍 Inspeccionando ${pending.id} (${pCap.text}) en Zoom 21.`);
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

  /**
   * Localiza un círculo de forma exacta aunque el auditorio tenga ids repetidos.
   * El localizador es "lat,lon" (6 decimales) y viaja en los botones del mapa/drawer.
   */
  _findUnitIndex(b, unitId, locator = null) {
    const list = (b && Array.isArray(b.preAuditRTUs)) ? b.preAuditRTUs : null;
    if (!list) return -1;
    if (locator) {
      const loc = String(locator);
      const idx = list.findIndex(u => String(u.id) === String(unitId) && HVACMapManager.unitLocator(u) === loc);
      if (idx >= 0) return idx;
    }
    return list.findIndex(u => String(u.id) === String(unitId));
  },

  _unitLockKey(b, unitId, locator = null) {
    return `${b ? b.id : '?'}::${unitId}::${locator || ''}`;
  },

  /** Repinta el drawer + lista + stats una sola vez, en el siguiente frame. */
  _scheduleUnitUiRefresh(b, delayMs = 60) {
    clearTimeout(this._unitUiTimer);
    this._unitUiTimer = setTimeout(() => {
      requestAnimationFrame(() => {
        if (b && this.currentBuilding === b) this.renderProspectDrawer(b);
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
        dims.lengthFt || 0,
        dims.widthFt || 0,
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

  async confirmRTUUnit(unitId, targetBuilding = null, locator = null) {
    const b = targetBuilding || this.currentBuilding;
    if (!b || !Array.isArray(b.preAuditRTUs)) return;
    const lockKey = this._unitLockKey(b, unitId, locator);
    if (this._unitActionLocks.has(lockKey)) return;

    const idx = this._findUnitIndex(b, unitId, locator);
    const u = idx >= 0 ? b.preAuditRTUs[idx] : null;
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
      this._scheduleUnitUiRefresh(b);
      HVACMapManager._showToast(`✅ ${u.id} confirmada — entrenando IA...`);

      const dims = u.dimensions || {};
      const ok = await this.sendActiveLearningSample(
        u.coordinates.lat,
        u.coordinates.lon,
        dims.lengthFt || 0,
        dims.widthFt || 0,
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

  async rejectFalsePositiveRTU(unitId, targetBuilding = null, locator = null) {
    const b = targetBuilding || this.currentBuilding;
    if (!b || !Array.isArray(b.preAuditRTUs)) return;
    const lockKey = this._unitLockKey(b, unitId, locator);
    if (this._unitActionLocks.has(lockKey)) return;

    const idx = this._findUnitIndex(b, unitId, locator);
    const u = idx >= 0 ? b.preAuditRTUs[idx] : null;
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
          lengthFt: dims.lengthFt || 0,
          widthFt: dims.widthFt || 0,
          equipmentClass: 'false_positive'
        });
      }
      // Remover del mapa y resumen al instante sin esperar al servidor ni redibujar 1,636 edificios
      this.deleteRTUUnit(unitId, b, locator);
      HVACMapManager._showToast(`✕ ${unitId} descartada — IA aprendió.`);

      if (lat !== null && lon !== null) {
        this.sendActiveLearningSample(
          lat, lon,
          dims.lengthFt || 0,
          dims.widthFt || 0,
          'false_positive',
          'false_positive',
          { aiProviders: aiProvs, deferStatsRefresh: true }
        ).catch(() => {});
      }
    } finally {
      this._unitActionLocks.delete(lockKey);
    }
  },

  deleteRTUUnit(unitId, targetBuilding = null, locator = null) {
    const b = targetBuilding || this.currentBuilding;
    if (!b || !Array.isArray(b.preAuditRTUs)) return null;
    const idx = this._findUnitIndex(b, unitId, locator);
    if (idx < 0) return null;
    const removed = b.preAuditRTUs.splice(idx, 1)[0];
    const delSum = this.summarizeBuildingCapacity(b);
    b.hvacSummary = {
      ...b.hvacSummary,
      totalUnits: b.preAuditRTUs.length,
      totalTonnage: (delSum.allN0N1 && delSum.tonnageRange) ? delSum.tonnageRange.min : null,
      tonnageRange: delSum.tonnageRange,
      capacityText: delSum.headlineText,
      estimatedPipelineValue: delSum.pipelineVal,
      annualMaintenanceContractEst: delSum.pmVal,
      capacityMethod: delSum.bestMethod,
      capacityStatus: delSum.bestStatus
    };
    if (HVACMapManager.activeBuilding === b) {
      if (!HVACMapManager.removeUnitLayerInPlace(unitId, locator || HVACMapManager.unitLocator(removed))) {
        HVACMapManager._drawUnitCirclesOnMap();
      }
    }
    this._scheduleUnitUiRefresh(b);
    return removed;
  },

  async deleteMistakenRTU(unitId, targetBuilding = null, locator = null) {
    const b = targetBuilding || this.currentBuilding;
    if (!b || !Array.isArray(b.preAuditRTUs)) return;
    const lockKey = this._unitLockKey(b, unitId, locator);
    if (this._unitActionLocks.has(lockKey)) return;

    const idx = this._findUnitIndex(b, unitId, locator);
    const u = idx >= 0 ? b.preAuditRTUs[idx] : null;
    if (!u) return;

    this._unitActionLocks.add(lockKey);
    try {
      const coords = u.coordinates ? { lat: u.coordinates.lat, lon: u.coordinates.lon } : null;
      const loc = locator || HVACMapManager.unitLocator(u);
      // Borrado visual instantáneo (<5ms)
      this.deleteRTUUnit(unitId, b, loc);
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

  async deleteLearningMarker(idx, targetBuilding = null, locator = null) {
    const b = targetBuilding || this.currentBuilding;
    const list = (b && b.trainingMarkers) ? b.trainingMarkers : (HVACMapManager.trainingMarkers || []);
    const target = list[idx];
    if (!target) return;
    const loc = locator || HVACMapManager.markerLocator(target);
    const lockKey = `aux::${b ? b.id : 'global'}::${loc}`;
    if (this._unitActionLocks.has(lockKey)) return;

    this._unitActionLocks.add(lockKey);
    try {
      if (b && Array.isArray(b.trainingMarkers)) {
        b.trainingMarkers = b.trainingMarkers.filter(m => HVACMapManager.markerLocator(m) !== loc);
      }
      if (Array.isArray(HVACMapManager.trainingMarkers)) {
        HVACMapManager.trainingMarkers = HVACMapManager.trainingMarkers.filter(
          m => HVACMapManager.markerLocator(m) !== loc
        );
      }
      if (!b || HVACMapManager.activeBuilding === b) {
        if (!HVACMapManager.removeAuxMarkerInPlace(loc)) {
          HVACMapManager._drawUnitCirclesOnMap();
        }
      }
      this._scheduleUnitUiRefresh(b);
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

  setSortMode(mode) {
    this.activeSort = mode || 'potential';
    this.applyFilters(null, { skipOverlay: true });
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
    // Los marcados «sin equipos» no estorban: quedan fuera de Todos/etapas y del mapa,
    // salvo que se abra su categoría o se active el interruptor «Ver sin equipos».
    const showNoEq = this._showNoEquipment() || cat === "noequipment";

    this.filteredBuildings = this.allBuildings.filter(b => {
      if (b.noEquipment && !showNoEq) return false;
      const stage = this._stageOf(b);
      let catOk = (cat === "all");
      if (!catOk) {
        if (cat === "noequipment") {
          catOk = stage === 'noequipment';
        } else if (cat === "unreviewed") {
          // «Sin Procesar» excluye a quien ya tiene 1 o más checks aprobados.
          catOk = stage === 'unprocessed';
        } else if (cat === "saved") {
          catOk = b.auditStatus === 'saved';
        } else if (cat === "counted") {
          catOk = !!b.countReady;
        } else if (cat === "work") {
          catOk = stage === 'work';
        } else if (cat === "processed") {
          catOk = stage === 'processed';
        } else if (cat === "queue") {
          // Cola general: sigue mostrando todo lo pendiente, pero las etapas son excluyentes.
          catOk = stage === 'unprocessed' || stage === 'work';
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

    // Orden descendente real antes del slice(0,150) de la lista izquierda.
    const sortSel = document.getElementById("buildingSortSelect");
    const sortMode = (sortSel && sortSel.value) || this.activeSort || 'potential';
    this.activeSort = sortMode;
    // v1.5.0: calcular el potencial una sola vez por edificio. Antes el comparador
    // lo recomputaba ~18 veces por edificio (~29k llamadas en 1.654 inmuebles).
    const potCache = new Map();
    const potOf = b => {
      let p = potCache.get(b);
      if (!p) { p = this._potentialUnits(b); potCache.set(b, p); }
      return p;
    };
    this.filteredBuildings.forEach(potOf);
    this.filteredBuildings.sort((a, b) => {
      if (sortMode === 'recent') {
        const ta = Number(a.processedAt || a.updatedAt || a.countConfirmedAt || 0);
        const tb = Number(b.processedAt || b.updatedAt || b.countConfirmedAt || 0);
        if (tb !== ta) return tb - ta;
      } else if (sortMode === 'name') {
        const cmp = String(a.name || '').localeCompare(String(b.name || ''));
        if (cmp !== 0) return cmp;
      } else {
        const pa = potOf(a);
        const pb = potOf(b);
        if (pb.mid !== pa.mid) return pb.mid - pa.mid;
        if (pb.max !== pa.max) return pb.max - pa.max;
      }
      return String(a.name || '').localeCompare(String(b.name || ''));
    });

    this.renderBuildingsList();
    if (!options.skipOverlay) {
      HVACMapManager.renderBuildingsOverlay(this.filteredBuildings);
    }
    // Macro: el verde de procesados se pinta siempre, aunque el filtro esté en otra categoría.
    if (typeof HVACMapManager.renderProcessedOverlay === 'function') {
      HVACMapManager.renderProcessedOverlay(this.allBuildings.filter(x => x.processed));
    }
  },

  _renderWorkflowCheckButtonsHTML(b) {
    const checks = this._normalizeWorkflowChecks(b && b.workflowChecks);
    return [
      ['count', '1 Conteo', '✅'],
      ['contact', '2 Contacto', '📇'],
      ['photos', '3 Street View', '🌐']
    ].map(([key, label, icon]) => {
      const on = checks[key].approved;
      return `<button onclick="HVACApp.toggleWorkflowCheck('${key}')" title="Aprobación manual: ${label}. ${key === 'photos' ? 'Requisito: abrir y revisar Google Street View.' : 'No bloquea ningún dato y no entrena IA.'}" class="workflow-check-btn min-h-[44px] px-2 py-1.5 rounded-lg border text-[12px] font-bold transition-colors ${on
        ? 'bg-emerald-600/25 text-emerald-300 border-emerald-500/50'
        : 'bg-slate-800/70 text-slate-300 border-slate-700 hover:text-white'}">${on ? '☑' : '☐'} ${icon} ${label}</button>`;
    }).join('');
  },

  /* v1.5.0 · Siguiente paso visible: progreso numérico 01/03 + acción sugerida.
     Es solo guía: no bloquea campos, no aprueba checks y no entrena IA. */
  _renderWorkflowProgressHTML(b) {
    const checks = this._normalizeWorkflowChecks(b && b.workflowChecks);
    const n = ['count', 'contact', 'photos'].filter(k => checks[k].approved).length;
    const pe = this._normalizePhotoEvidence(b && b.photoEvidence);
    const streetUrl = pe.streetViewUrl || this._defaultStreetViewUrl(b);
    const circles = this.countRooftopCircles(b);
    let step;
    if (n === 3) {
      step = { label: '3/3 aprobados. Guarda el expediente para cerrar el estudio; la IA sigue sin entrenarse.', action: 'HVACApp.completeStudy()', text: '✅ Completar estudio' };
    } else if (!checks.count.approved) {
      step = b.countConfirmed
        ? { label: `Conteo listo (${b.confirmedCount != null ? b.confirmedCount : circles}). Verifica y aprueba el check 1.`, action: "HVACApp.toggleWorkflowCheck('count')", text: '☑ Aprobar 1 Conteo' }
        : { label: `Confirma el conteo de ${circles} círculos verdes y después aprueba el check 1.`, action: 'HVACApp.confirmBuildingCount()', text: '✅ Confirmar conteo' };
    } else if (!checks.contact.approved) {
      if (this._isIntelDashboardUnlocked(b)) {
        step = { label: 'Limpia y cataloga los datos del edificio para el informe y activa Check 2.', action: 'HVACApp.runCleanAndOrganizeIntel()', text: '✨ Catalogar (Ch.2)' };
      } else {
        step = { label: 'Completa teléfono/email o la fuente del edificio y aprueba el check 2.', action: "HVACApp.toggleWorkflowCheck('contact')", text: '☑ Aprobar 2 Contacto' };
      }
    } else if (!pe.streetViewReviewed || !streetUrl) {
      step = { label: 'Requisito 3: abre y revisa Google Street View para verificar la fachada del inmueble.', action: 'HVACApp.openGoogleStreetView(event)', text: '🌐 Revisar Street View' };
    } else {
      const roadTag = b && b.streetViewRoad ? ` (${b.streetViewRoad})` : '';
      step = { label: `Google Street View revisado ✓${roadTag}. Ya puedes aprobar el Check 3.`, action: "HVACApp.toggleWorkflowCheck('photos')", text: '☑ Aprobar 3 Street View' };
    }
    const labels = ['1 Conteo', '2 Contacto', '3 Street View'];
    const keys = ['count', 'contact', 'photos'];
    const segs = keys.map((k, i) => {
      const cls = checks[k].approved ? 'done' : (i === n ? 'current' : '');
      return `<div class="wf-progress-segment ${cls}"><span>${checks[k].approved ? '✓' : String(i + 1).padStart(2, '0')}</span><span>${labels[i]}</span></div>`;
    }).join('');
    return `
      <div class="wf-progress-card">
        <div class="wf-progress-head">
          <span>🧭 Siguiente paso · ${b.processed ? '✅ Procesado' : '🔧 En trabajo'}</span>
          <span class="wf-progress-count">${n}/3 · ${Math.round(n / 3 * 100)}%</span>
        </div>
        <div class="wf-progress-segments">${segs}</div>
        <div class="wf-next-step">
          <span class="wf-next-step-label">${step.label}</span>
          <button onclick="${step.action}" class="wf-next-step-btn">${step.text}</button>
        </div>
      </div>
    `;
  },

  openGoogleStreetView(evt = null, targetBuilding = null) {
    if (evt && typeof evt.preventDefault === 'function') evt.preventDefault();
    const b = targetBuilding || this.currentBuilding;
    if (!b) return false;
    const pe = this._normalizePhotoEvidence(b.photoEvidence);
    const streetUrl = (pe.streetViewUrl && !this._isLegacyStreetViewUrl(pe.streetViewUrl))
      ? pe.streetViewUrl
      : this._defaultStreetViewUrl(b);
    if (!streetUrl) {
      HVACMapManager._showToast("⚠️ Este edificio no tiene coordenadas válidas para Google Street View.");
      return false;
    }

    try {
      window.open(streetUrl, '_blank', 'noopener,noreferrer');
    } catch (_) {}

    const nowTs = Math.floor(Date.now() / 1000);
    b.streetViewUrl = streetUrl;
    b.photoEvidence = {
      ...pe,
      streetViewUrl: streetUrl,
      streetViewReviewed: true,
      streetViewReviewedAt: nowTs
    };
    const wfStreetEl = document.getElementById('wfStreet');
    if (wfStreetEl) wfStreetEl.value = streetUrl;

    if (this.currentBuilding === b) {
      this.renderProspectDrawer(b);
      this._refreshBuildingIntelModalIfOpen();
    }
    const roadMsg = b.streetViewRoad ? ` (${b.streetViewRoad})` : '';
    HVACMapManager._showToast(`🌐 Google Street View abierto${roadMsg} · Marcado como revisado ✓ — ya puedes dar Check 3.`);

    const c = b.coordinates || {};
    if (c.lat != null && c.lon != null) {
      fetch('/api/street-view-link', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          buildingId: b.id,
          osm_id: b.osm_id || null,
          name: b.name || '',
          address: b.address || '',
          lat: c.lat,
          lon: c.lon,
          markReviewed: true
        })
      })
        .then(r => r.json().catch(() => ({})))
        .then(data => {
          if (data && data.status === 'success' && data.url) {
            b.streetViewUrl = data.url;
            if (data.roadName) b.streetViewRoad = data.roadName;
            b.photoEvidence = this._normalizePhotoEvidence({
              ...(b.photoEvidence || {}),
              ...(data.photoEvidence || {}),
              streetViewUrl: data.url,
              streetViewReviewed: true,
              streetViewReviewedAt: (data.photoEvidence && data.photoEvidence.streetViewReviewedAt) || nowTs
            });
            const el = document.getElementById('wfStreet');
            if (el && this.currentBuilding === b) el.value = data.url;
            if (this.currentBuilding === b) {
              this.renderProspectDrawer(b);
              this._refreshBuildingIntelModalIfOpen();
            }
          }
        })
        .catch(() => {});
    }
    return false;
  },

  _collectWorkflowPayload(checkOverrides) {
    const b = this.currentBuilding;
    if (!b) return null;
    const pe = this._normalizePhotoEvidence(b.photoEvidence);
    const c = b.contact || {};
    const d = b.commercialDossier || {};
    const valOr = (id, fallback) => {
      const el = document.getElementById(id);
      return el ? el.value : (fallback != null ? fallback : '');
    };
    const checks = this._normalizeWorkflowChecks(b.workflowChecks);
    Object.entries(checkOverrides || {}).forEach(([key, value]) => {
      if (checks[key]) checks[key].approved = !!value.approved;
    });
    const wfPhotosEl = document.getElementById("wfPhotos");
    const photos = wfPhotosEl
      ? wfPhotosEl.value.split(/\r?\n/).map(s => s.trim()).filter(Boolean)
      : pe.photos;
    const fallbackSv = pe.streetViewUrl || this._defaultStreetViewUrl(b);
    const rawSv = valOr("wfStreet", fallbackSv);
    const effectiveSv = (rawSv && !this._isLegacyStreetViewUrl(rawSv)) ? rawSv : fallbackSv;
    const decisionEl = document.getElementById("wfDecision");
    const formattedDm = this._formatDecisionMakersInput(c.decisionMakers);
    const decisionVal = decisionEl
      ? (decisionEl.value.trim() === formattedDm.trim() && Array.isArray(c.decisionMakers) ? c.decisionMakers : decisionEl.value)
      : (Array.isArray(c.decisionMakers) ? c.decisionMakers : formattedDm);
    const address = valOr("wfAddress", b.address || '');
    return {
      buildingId: b.id,
      osm_id: b.osm_id || null,
      name: b.name || '',
      address,
      coordinates: b.coordinates || {},
      workflowChecks: checks,
      photoEvidence: {
        photos,
        streetViewUrl: effectiveSv,
        streetViewReviewed: !!pe.streetViewReviewed,
        streetViewReviewedAt: pe.streetViewReviewedAt || null
      },
      contact: {
        phone: valOr("wfPhone", c.phone || ''),
        email: valOr("wfEmail", c.email || ''),
        website: valOr("wfWebsite", c.website || ''),
        ownerName: valOr("wfOwner", c.ownerName || ''),
        operator: valOr("wfOperator", c.operator || ''),
        decisionMakers: decisionVal,
        address,
        notes: valOr("wfContactNotes", c.notes || '')
      },
      commercialDossier: {
        dataOrigin: valOr("wfDataOrigin", d.dataOrigin || 'app'),
        appNotes: valOr("wfAppNotes", d.appNotes || ''),
        ownResearch: valOr("wfOwnResearch", d.ownResearch || ''),
        clientSummary: valOr("wfClientSummary", d.clientSummary || '')
      }
    };
  },

  async _postWorkflowState(payload) {
    if (!payload) return null;
    const resp = await fetch('/api/building-workflow', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    });
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok || data.status !== 'success') {
      throw new Error(data.message || `HTTP ${resp.status}`);
    }
    const b = this.currentBuilding;
    if (b) {
      b.workflowChecks = data.checks;
      b.workflowStatus = data.workflowStatus;
      b.processed = data.workflowStatus === 'processed';
      const times = Object.values(data.checks || {}).map(x => x.approvedAt || 0);
      b.processedAt = times.length ? (Math.max(...times, b.updatedAt || 0) || null) : null;
      b.photoEvidence = this._normalizePhotoEvidence(data.photoEvidence || payload.photoEvidence);
      if (b.photoEvidence.streetViewUrl) b.streetViewUrl = b.photoEvidence.streetViewUrl;
      b.commercialDossier = payload.commercialDossier;
      b.contact = { ...(b.contact || {}), ...payload.contact };
      b.address = payload.address;
      b.updatedAt = Math.floor(Date.now() / 1000);
      this.renderProspectDrawer(b);
      this._refreshBuildingIntelModalIfOpen();
      this.applyFilters();
      this.renderGlobalStats();
    }
    return data;
  },

  async saveWorkflowState() {
    try {
      const data = await this._postWorkflowState(this._collectWorkflowPayload({}));
      if (data) HVACMapManager._showToast(`💾 Flujo guardado · ${data.approvedChecks}/3 checks${data.workflowStatus === 'processed' ? ' · ✅ Procesado' : ''} · IA sin entrenar`);
    } catch (e) {
      HVACMapManager._showToast(`⚠️ No se pudo guardar el flujo: ${e.message}`);
    }
  },

  /* v1.5.0 · Cierre único del estudio: guarda el expediente de los 3 checks.
     Nunca entrena IA, nunca toca holdout/contacto automático ni calcula dinero. */
  async completeStudy() {
    if (!this.currentBuilding) return;
    try {
      const data = await this._postWorkflowState(this._collectWorkflowPayload({}));
      if (!data) return;
      const checks = this._normalizeWorkflowChecks(data.checks);
      if (data.approvedChecks === 3) {
        HVACMapManager._showToast('✅ Estudio completado · 3/3 checks · IA sin entrenar');
      } else {
        const nombres = { count: '1 Conteo', contact: '2 Contacto', photos: '3 Street View' };
        const faltan = ['count', 'contact', 'photos'].filter(k => !checks[k].approved).map(k => nombres[k]);
        HVACMapManager._showToast(`💾 Estudio guardado · ${data.approvedChecks}/3. Faltan: ${faltan.join(', ')} · IA sin entrenar`);
      }
    } catch (e) {
      HVACMapManager._showToast(`⚠️ No se pudo completar el estudio: ${e.message}`);
    }
  },

  async toggleWorkflowCheck(key) {
    const b = this.currentBuilding;
    if (!b || !['count', 'contact', 'photos'].includes(key)) return;
    const next = !this._normalizeWorkflowChecks(b.workflowChecks)[key].approved;
    if (key === 'photos' && next) {
      const pe = this._normalizePhotoEvidence(b.photoEvidence);
      const svUrl = pe.streetViewUrl || this._defaultStreetViewUrl(b);
      if (!svUrl) {
        HVACMapManager._showToast("⚠️ No hay enlace de Google Street View para este inmueble.");
        return;
      }
      if (!pe.streetViewReviewed) {
        HVACMapManager._showToast("👁️ Requisito Check 3: primero pulsa «🌐 Street View» para revisar la fachada y luego da Check 3.");
        const svBtn = document.getElementById("btnOpenStreetView");
        if (svBtn) {
          svBtn.classList.add("ring-2", "ring-amber-400");
          setTimeout(() => svBtn.classList.remove("ring-2", "ring-amber-400"), 2200);
        }
        return;
      }
    }
    try {
      const data = await this._postWorkflowState(this._collectWorkflowPayload({ [key]: { approved: next } }));
      if (data) HVACMapManager._showToast(`${next ? '☑' : '☐'} Check ${key === 'photos' ? '3 Street View' : key} ${next ? 'aprobado' : 'retirado'} · ${data.approvedChecks}/3 · IA sin entrenar`);
    } catch (e) {
      HVACMapManager._showToast(`⚠️ ${e.message}`);
    }
  },

  copyCommercialDossier() {
    const b = this.currentBuilding;
    if (!b) return;
    const wf = this._normalizeWorkflowChecks(b.workflowChecks);
    const pe = this._normalizePhotoEvidence(b.photoEvidence);
    const d = b.commercialDossier || {};
    const c = b.contact || {};
    const snap = b.evidenceSnapshot || {};
    const text = [
      `EDIFICIO: ${b.name || ''}`,
      `DIRECCIÓN: ${b.address || ''}, ${b.city || 'Somerset'}, ${b.state || 'NJ'}`,
      `ESTADO: ${b.processed ? 'Procesado (3/3)' : `En trabajo (${this._workflowApprovedCount(b)}/3)`}`,
      `CONTEO APP: ${this.countRooftopCircles(b)} círculos RTU visibles${b.countReady ? ` · conteo listo ${b.countReadyCount}` : ' · sin conteo confirmado'}`,
      `EVIDENCIA APP: ${snap.tileSource || 'sin snapshot'} · ${snap.scannedAtIso || 'sin fecha'}`,
      `CHECKS: conteo=${wf.count.approved ? 'aprobado' : 'pendiente'} · contacto=${wf.contact.approved ? 'aprobado' : 'pendiente'} · fotos=${wf.photos.approved ? 'aprobado' : 'pendiente'}`,
      `CONTACTO: ${[c.phone, c.email, c.website, c.ownerName, c.operator, c.decisionMakers].filter(Boolean).join(' | ') || 'sin datos'}`,
      `ORIGEN CONTACTO: ${c.notes || 'sin nota de origen'}`,
      `FOTOS: ${pe.photos.length} URL(s) distintas · Street View: ${pe.streetViewUrl || this._defaultStreetViewUrl(b) || 'sin coordenadas'}`,
      ...pe.photos.map((u, i) => `  ${i + 1}. ${u}`),
      `ORIGEN DE DATOS: ${d.dataOrigin || 'app'}`,
      `INVESTIGACIÓN PROPIA: ${d.ownResearch || 'sin notas'}`,
      `RESUMEN PARA CLIENTE: ${d.clientSummary || 'sin redactar'}`,
      'AVISO: la app no calcula precios, PM, tonelaje ni precisión; los valores proxy son orientativos.'
    ].join('\n');
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text)
        .then(() => HVACMapManager._showToast('📋 Expediente copiado sin precios calculados.'))
        .catch(() => HVACMapManager._showToast(`⚠️ Copia manual: ${text.slice(0, 180)}`));
    } else {
      HVACMapManager._showToast(`⚠️ Copia manual: ${text.slice(0, 180)}`);
    }
  },

  _renderWorkflowSectionHTML(b) {
    const n = this._workflowApprovedCount(b);
    const intelUnlocked = this._isIntelDashboardUnlocked(b);
    const pe = this._normalizePhotoEvidence(b && b.photoEvidence);
    const svRev = !!pe.streetViewReviewed;
    return `
      <div id="drawerSectionWorkflow" class="drawer-section wf-section">
        <div class="section-title">
          <span>🧾 Flujo de trabajo · 3 aprobaciones manuales</span>
          <span class="text-[11px] font-bold ${b.processed ? 'text-emerald-300' : 'text-amber-300'}">${b.processed ? '✅ Procesado (3/3)' : `🔧 En trabajo (${n}/3)`}</span>
        </div>
        ${this._renderWorkflowProgressHTML(b)}
        <div class="wf-checks-row">${this._renderWorkflowCheckButtonsHTML(b)}</div>
        <div class="grid grid-cols-2 gap-1.5 mt-2">
          <button id="btnOpenStreetView" type="button" onclick="HVACApp.openGoogleStreetView(event)" title="Requisito Check 3: abre Google Street View sobre la vía pública frontal y lo marca como revisado" class="min-h-[38px] px-2.5 rounded-lg text-[11px] font-bold border transition flex items-center justify-center gap-1 ${svRev ? 'bg-emerald-950/60 hover:bg-emerald-900/60 text-emerald-300 border-emerald-500/50' : 'bg-cyan-600/25 hover:bg-cyan-600/40 text-cyan-200 border-cyan-500/50'}"><span>🌐</span><span class="truncate">${svRev ? 'Street View Revisado ✓' : 'Revisar Street View'}</span></button>
          <button onclick="HVACApp.completeStudy()" title="Guarda los 3 checks para completar el estudio. No entrena IA." class="min-h-[38px] px-2.5 rounded-lg bg-cyan-600 hover:bg-cyan-500 text-white text-[11px] font-bold transition truncate">✅ Completar estudio</button>
          <button type="button" onclick="HVACApp.runCleanAndOrganizeIntel()" ${!intelUnlocked ? 'disabled' : ''} class="px-2.5 min-h-[36px] rounded-lg text-[11px] font-bold border transition ${intelUnlocked ? 'bg-emerald-700/35 hover:bg-emerald-600/45 text-emerald-200 border-emerald-500/50' : 'bg-slate-900 text-slate-500 border-slate-800 opacity-60 cursor-not-allowed'}" title="Depura y cataloga los datos del inmueble para el informe y activa Check 2">✨ Catalogar (Ch.2)</button>
          <button type="button" onclick="HVACApp.openBuildingIntelModal(); if (HVACApp._isIntelDashboardUnlocked(HVACApp.currentBuilding)) HVACApp.setIntelTab('outreach');" ${!intelUnlocked ? 'disabled' : ''} class="px-2.5 min-h-[36px] rounded-lg text-[11px] font-bold border transition ${intelUnlocked ? 'bg-slate-800 hover:bg-slate-700 text-cyan-300 border-slate-700' : 'bg-slate-900 text-slate-500 border-slate-800 opacity-60 cursor-not-allowed'}" title="Editar contactos propios, dirección, fotos y Street View dentro del Dashboard">📚 Fuentes y Fotos</button>
        </div>
      </div>
    `;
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

    const sortSel = document.getElementById("buildingSortSelect");
    if (sortSel) {
      sortSel.addEventListener("change", () => {
        this.activeSort = sortSel.value;
        this.applyFilters();
      });
    }

    const noEqToggle = document.getElementById("showNoEquipmentToggle");
    if (noEqToggle) {
      noEqToggle.addEventListener("change", () => {
        this.applyFilters();
        this.renderGlobalStats();
      });
    }

    const activateChip = cat => {
      document.querySelectorAll(".filter-chip").forEach(c => c.classList.toggle("active", c.getAttribute("data-category") === cat));
      this.activeFilter = cat;
    };

    // (mapLayerSelect y mapFilterSelect ya están vinculados en HVACMapManager.initMap para evitar listeners duplicados)

    // Cerrar el menú del mapa al elegir herramientas de acción directa (sin cerrar mientras se usa el comparador temporal).
    const mapToolsPopover = document.getElementById("mapToolsPopover");
    if (mapToolsPopover) {
      mapToolsPopover.querySelectorAll("button").forEach(btn => {
        if (btn.id === 'toolBtnTimeCompare' || (btn.closest('#timeCompareSection') && btn.id !== 'btnCloseTimeCompare')) {
          return;
        }
        btn.addEventListener("click", () => this.toggleMapToolsPopover(false));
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
    if (!document.querySelector(".modal-overlay.open")) document.body.classList.remove("modal-open");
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
        const real = this.activeStats?.apiTelemetry?.[prov];
        const limited = real && ['quota_429', 'billing_402', 'cooldown', 'degraded', 'error'].includes(real.status);
        stEl.className = `text-[10px] ${limited ? 'text-amber-300' : 'text-emerald-400'} font-semibold`;
        stEl.textContent = real
          ? `${limited ? '⚠️' : '✅'} ${real.statusText} (bóveda del servidor)`
          : "✅ Activa en Bóveda del Servidor (lista para móvil)";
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
    if (!document.querySelector('.modal-overlay.open')) document.body.classList.remove('modal-open');
  },

  async saveAllAiKeys() {
    if (this._isSavingKeys) return;
    const { primary: keys, moondream, roboflow, roboflowModel, mapillaryKey, mapsKey } = this._collectModalAiPayload();
    const activeCount = Object.values(keys).filter(Boolean).length;
    const supportCount = (moondream ? 1 : 0) + (roboflow ? 1 : 0);
    // v1.5.1: los campos van vacíos por seguridad cuando la llave vive en el
    // servidor. No bloquear la Activación solo por eso (replace:false la conserva).
    const srvConfigured = Object.values((this.activeStats && this.activeStats.apiTelemetry) || {})
      .some(v => v && v.configured);
    if (activeCount === 0 && supportCount === 0 && !mapsKey && !mapillaryKey && !srvConfigured) {
      alert("No hay llaves en el servidor ni en este dispositivo. Puedes seguir con la Visión CV Local o pegar una API Key gratuita (opcional).");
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

      const usingServer = activeCount === 0 && supportCount === 0;
      // Solo proveedores con llave: USGS LiDAR y catastro NJ son fuentes públicas $0, no llaves.
      const keyProviders = ['gemini', 'groq', 'openrouter', 'mistral', 'moondream', 'roboflow', 'mapillary'];
      const srvCount = keyProviders.filter(p => this.activeStats?.apiTelemetry?.[p]?.configured).length;
      const sumEl = document.getElementById("multiAiSummaryBadge");
      if (sumEl) {
        sumEl.textContent = usingServer
          ? `${srvCount} llaves configuradas en servidor`
          : `${activeCount} Roles IA${supportCount > 0 ? ` + ${supportCount} Soporte` : ''}`;
      }
      this.updateGeminiButtonLabel();
      HVACMapManager._showToast(usingServer
        ? "⚡ Usando llaves activas de la bóveda del servidor (móvil incluido)."
        : `⚡ Sincronizando ${activeCount} Roles + ${supportCount} API(s) Soporte Dudas...`);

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
    if (!pop.classList.contains("hidden")) {
      pop.style.left = "";
      pop.style.right = "";
      const vp = pop.closest(".map-viewport-container");
      if (vp && pop.parentElement) {
        const vpR = vp.getBoundingClientRect();
        const pR = pop.getBoundingClientRect();
        if (pR.left < vpR.left + 8) {
          pop.style.right = "auto";
          pop.style.left = `${Math.max(0, (vpR.left + 8) - pop.parentElement.getBoundingClientRect().left)}px`;
        } else if (pR.right > vpR.right - 8) {
          pop.style.left = "auto";
          pop.style.right = "0px";
        }
      }
    }
  },

  wizardStep: 1,

  openWizardModal() {
    this.wizardStep = 1;
    const chk = document.getElementById("wizardDontShowCheck");
    if (chk) chk.checked = localStorage.getItem('hvac_wizard_done') === '1';
    this.renderWizardStep();
    const modal = document.getElementById("startupWizardModal");
    if (modal) { modal.classList.add("open"); document.body.classList.add("modal-open"); }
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
    if (!document.querySelector(".modal-overlay.open")) document.body.classList.remove("modal-open");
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

  /* v1.5.1 · Estado real leído de /api/active-learn/stats. Nunca se inventan
     llaves ni se pide pegar las que ya están en la bóveda del servidor. */
  _renderWizardApiStatusHTML() {
    const tel = (this.activeStats && this.activeStats.apiTelemetry) || {};
    const labels = {
      gemini: 'Gemini', groq: 'Groq', openrouter: 'OpenRouter', mistral: 'Mistral',
      moondream: 'Moondream', roboflow: 'Roboflow', mapillary: 'Mapillary'
    };
    const names = Object.keys(labels);
    if (!names.some(k => tel[k])) {
      return `<div class="mt-2 text-[11px] text-slate-400">⏳ Consultando el estado real de las APIs del servidor…</div>`;
    }
    const active = names.filter(k => tel[k] && tel[k].status === 'active');
    const limited = names.filter(k => tel[k] && ['quota_429', 'billing_402', 'cooldown', 'degraded', 'error'].includes(tel[k].status));
    const optional = names.filter(k => tel[k] && (tel[k].status === 'unconfigured' || !tel[k].configured));
    const shortStatus = k => ({
      quota_429: 'límite temporal 429', billing_402: 'sin plan activo', cooldown: 'en pausa',
      degraded: 'degradada', error: 'error'
    })[tel[k] && tel[k].status] || 'sin estado';
    const row = (icon, cls, title, detail) =>
      `<div class="text-[11px] leading-snug ${cls}">${icon} <strong>${title}</strong> ${detail}</div>`;
    const parts = [
      row('✅', 'text-emerald-300', 'Operativas ahora:',
        active.length ? active.map(k => labels[k]).join(', ') : 'ninguna en este instante'),
    ];
    if (limited.length) {
      parts.push(row('⚠️', 'text-amber-300', 'Con límite o plan:',
        limited.map(k => `${labels[k]} (${shortStatus(k)})`).join(', ') + '. La app sigue con fallback local.'));
    }
    if (optional.length) {
      parts.push(row('⚪', 'text-slate-400', 'Opcional sin token:',
        optional.map(k => labels[k]).join(', ') + '. KartaView continúa gratis.'));
    }
    const free = ['usgs_lidar', 'njogis_mod4'].filter(k => tel[k] && tel[k].status === 'active');
    if (free.length) {
      parts.push(row('📐', 'text-cyan-300', 'Públicas $0 activas:',
        free.map(k => k === 'usgs_lidar' ? 'USGS LiDAR 3D' : 'Catastro NJ MOD-IV').join(', ')));
    }
    return `<div class="mt-2 space-y-1 rounded-lg border border-slate-800 bg-slate-950/70 p-2">${parts.join('')}</div>`;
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
        text: "Explora los más de 1,600 edificios de Somerset NJ en la lista izquierda (con filtros Sin Procesar / En trabajo), haz clic sobre cualquier techo en el mapa o desplaza el visor hacia cualquier propiedad."
      },
      2: {
        badge: "PASO 2 DE 4 • ESTADO REAL DE LA IA",
        title: "2. La IA ya está configurada en el servidor — no pegues claves",
        text: "La detección local (Z20→Z21, LiDAR USGS y catastro NJ) funciona siempre. Los motores externos se suman según su estado real en vivo; las llaves están en la bóveda del servidor y se usan igual en el móvil. Solo si quieres rotar o aportar tus propias llaves <strong>gratuitas</strong>, abre <strong>✨ IA Activa</strong>.",
        extraBtn: `${this._renderWizardApiStatusHTML()}
          <button onclick="HVACApp.closeWizardModal(); HVACApp.openGeminiModal();" class="mt-2 px-3 py-1.5 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-white font-bold text-[11px] transition">✨ Ver detalle / rotar mis llaves (opcional) →</button>`
      },
      3: {
        badge: "PASO 3 DE 4 • AUDITORÍA EN ZOOM 21",
        title: "3. Escanea, confirma el conteo y valida con ✓ / ✕",
        text: "Pulsa <strong>🔍 Escanear</strong> para obtener contacto y detectar unidades tipo paquete. Haz clic en cada círculo verde para acercarte en Zoom 21: <strong>✓</strong> confirma, <strong>✕</strong> enseña a la IA qué ignorar, <strong>⭕ + Círculo</strong> agrega equipos. Después pulsa <strong>Confirmar conteo automático</strong>."
      },
      4: {
        badge: "PASO 4 DE 4 • CERRAR EL ESTUDIO",
        title: "4. Aprueba los 3 checks y pulsa ✅ Completar estudio",
        text: "El panel del edificio abre primero con <strong>🧭 Siguiente paso</strong>: aprueba a mano <strong>1 Conteo · 2 Contacto · 3 Fotos</strong> (5 URLs + Street View) y pulsa <strong>✅ Completar estudio</strong>. <strong>💾 Auditoría + IA</strong> es una acción independiente que entrena el modelo; no marca checks ni calcula dinero."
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
    const view = section === 'map' ? 'map' : (section === 'drawer' ? 'drawer' : 'buildings');
    if (this._isMobileViewport()) {
      this._mobileView = view;
      this._syncMobileView();
      window.scrollTo({ top: 0, behavior: 'instant' });
      if (view === 'map' && HVACMapManager && HVACMapManager.map && typeof HVACMapManager.map.invalidateSize === 'function') {
        setTimeout(() => HVACMapManager.map.invalidateSize(), 80);
      }
      return;
    }
    const el = document.querySelector(mapSel);
    if (!el) return;
    if (section === 'map') { window.scrollTo({ top: 0, behavior: 'smooth' }); return; }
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
