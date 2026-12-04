/**
 * Módulo de Entrenamiento Visual Tipo Captcha ("Entrena el Ojo de Todas las IAs")
 * Muestra cuadrículas reales 3x3 en Zoom 21 (0.185 ft/px) de azoteas en Somerset, NJ
 * para recalibrar simultáneamente el banco activo local y el Atlas Visual Few-Shot
 * usado por Gemini, Groq, OpenRouter y Mistral en Super Consenso.
 */

const HVACCaptchaTrainer = {
  isOpen: false,
  isLoading: false,
  isSubmitting: false,
  hasSubmittedCurrentRound: false,
  roundSeq: 0,
  _roundAbortController: null,
  currentItems: [],
  selectedIds: new Set(),
  negativeTags: {},
  showRadiometric: false,
  lastRoundReport: null,
  activeBuildingContext: null,
  expandedTagIdx: new Set(),

  _syncSubmitButtonState() {
    const subBtn = document.getElementById("captchaSubmitBtn");
    if (!subBtn) return;
    const pending = this._unclassifiedIdx().length;
    const locked = this.hasSubmittedCurrentRound || this.isSubmitting || this.isLoading || !this.currentItems.length || pending > 0;
    subBtn.disabled = locked;
    subBtn.classList.toggle("opacity-50", locked);
    subBtn.classList.toggle("cursor-not-allowed", locked);
    this._syncValidationHint(pending);
  },

  _unclassifiedIdx() {
    if (!Array.isArray(this.currentItems)) return [];
    const out = [];
    this.currentItems.forEach((_, i) => {
      if (!this.selectedIds.has(i) && !this.negativeTags[i]) out.push(i);
    });
    return out;
  },

  _syncValidationHint(pending) {
    const el = document.getElementById("captchaValidationHint");
    if (!el) return;
    const n = (pending === undefined) ? this._unclassifiedIdx().length : pending;
    if (!this.currentItems.length || n <= 0) {
      el.classList.add("hidden");
      el.textContent = "";
      return;
    }
    el.classList.remove("hidden");
    el.textContent = `Faltan ${n} ficha(s): toca cada una para marcarla como RTU o asignarle su tipo (Tragaluz, Sombra, Solar, Chimenea, Fan, Costura, Ventila, Parapeto, Otro equipo o F.P.).`;
  },

  _setPromptMode(building = null, count = 0) {
    const head = document.getElementById("captchaPromptHeadline");
    const sub = document.getElementById("captchaPromptSubtext");
    const subBtn = document.getElementById("captchaSubmitBtn");
    const nxtBtn = document.getElementById("captchaNextBtn");
    if (building) {
      if (head) head.innerHTML = `<span class="font-extrabold text-amber-300 text-sm">🎯 Dudas detectadas en ${building.name} (${count} zona(s)): </span><span class="font-extrabold text-white text-sm">Marca solo los equipos RTU reales</span>`;
      if (sub) sub.textContent = "Los equipos que selecciones se añadirán de inmediato como Confirmados; el resto necesita su tipo exacto para reforzar el rechazo futuro.";
      if (subBtn) subBtn.textContent = "✅ Aplicar al Edificio & Entrenar";
      if (nxtBtn) nxtBtn.textContent = "🔄 Pasar a Entrenamiento General";
    } else {
      if (head) head.innerHTML = `<span class="font-extrabold text-white text-sm">Selecciona todas las casillas con </span><span class="font-extrabold text-emerald-300 text-sm">Unidades Tipo Paquete HVAC (Rooftop)</span>`;
      if (sub) sub.textContent = "Marca cada ficha: RTU real o su tipo exacto (Tragaluz, Sombra, Solar, Chimenea, Fan, Costura, Ventila, Parapeto, Otro equipo o F.P.). Sin tipo no se entrena.";
      if (subBtn) subBtn.textContent = "✅ Validar & Entrenar";
      if (nxtBtn) nxtBtn.textContent = "⏭️ Siguiente";
    }
  },

  _abortPendingRound() {
    this.roundSeq += 1;
    if (this._roundAbortController) {
      try { this._roundAbortController.abort(); } catch (e) {}
      this._roundAbortController = null;
    }
    this.isLoading = false;
  },

  openBuildingDoubtModal(building, doubtfulItems) {
    if (!building || !Array.isArray(doubtfulItems) || doubtfulItems.length === 0) return;
    const modal = document.getElementById("captchaTrainerModal");
    if (!modal) return;
    this._abortPendingRound();
    this.activeBuildingContext = building;
    this.lastRoundReport = null;
    this.hasSubmittedCurrentRound = false;
    this.isSubmitting = false;
    this.selectedIds = new Set();
    this.negativeTags = {};
    this.expandedTagIdx = new Set();
    this.currentItems = doubtfulItems.slice(0, 12);
    const fbEl = document.getElementById("captchaFeedbackBanner");
    if (fbEl) fbEl.classList.add("hidden");
    const zoomBox = document.getElementById("captchaZoomPreviewBox");
    if (zoomBox) zoomBox.classList.add("hidden");
    this.isOpen = true;
    modal.classList.add("open");
    this._setPromptMode(building, this.currentItems.length);
    this.refreshStats();
    this.renderGrid();
    this._syncSubmitButtonState();
  },

  openModal() {
    const modal = document.getElementById("captchaTrainerModal");
    if (!modal) return;
    this.activeBuildingContext = null;
    this.isOpen = true;
    modal.classList.add("open");
    document.body.classList.add('modal-open');
    this._setPromptMode(null);
    this.refreshStats();
    this._syncSubmitButtonState();
    if (this.currentItems.length === 0 && !this.isLoading) {
      this.loadNextRound();
    }
  },

  closeModal() {
    this._abortPendingRound();
    const modal = document.getElementById("captchaTrainerModal");
    if (modal) modal.classList.remove("open");
    if (!document.querySelector('.modal-overlay.open')) document.body.classList.remove('modal-open');
    this.isOpen = false;
  },

  toggleRadiometricView() {
    this.showRadiometric = !this.showRadiometric;
    const btn = document.getElementById("captchaBtnRadioToggle");
    if (btn) {
      btn.classList.toggle("bg-amber-600/40", this.showRadiometric);
      btn.classList.toggle("border-amber-400", this.showRadiometric);
      btn.textContent = this.showRadiometric ? "☀️ Vista Radiométrica ON" : "📷 Vista Natural / Radiométrica";
    }
    const imgs = document.querySelectorAll("#captchaGridContainer .captcha-tile-img");
    if (imgs.length === this.currentItems.length && this.currentItems.length > 0) {
      imgs.forEach((imgEl, idx) => {
        const item = this.currentItems[idx];
        if (!item) return;
        const b64 = this.showRadiometric ? item.radiometricB64 : item.rawB64;
        if (b64) imgEl.src = `data:image/jpeg;base64,${b64}`;
      });
    } else {
      this.renderGrid();
    }
  },

  async refreshStats() {
    try {
      const resp = await fetch("/api/captcha/stats");
      if (!resp.ok) return;
      const data = await resp.json();
      if (data.status !== "success") return;

      const el = document.getElementById("captchaStatsSummary");
      if (el) {
        const cs = data.captchaStats || {};
        const ev = data.selfEvolution || {};
        const trainCount = data.trainingSessionsCount || cs.rounds || 0;
        const covB = data.coveredBuildings || 0;
        const totB = data.totalBuildings || 1636;
        el.innerHTML = `
          <span class="px-2 py-0.5 rounded bg-emerald-950/80 text-emerald-300 border border-emerald-500/50 font-mono font-bold tabular-nums" title="Guardado permanentemente fuera de la app">🧠 Veces Entrenado: ${trainCount}</span>
          <span class="px-2 py-0.5 rounded bg-cyan-950/70 text-cyan-300 border border-cyan-700/40 font-mono tabular-nums">Gen v${ev.generation || 1} • Precisión: ${ev.estimatedAccuracyPct || 74}%</span>
          <span class="px-2 py-0.5 rounded bg-slate-800 text-slate-200 border border-slate-700 font-mono tabular-nums">Edificios Somerset: ${covB}/${totB}</span>
          <span class="px-2 py-0.5 rounded bg-indigo-950/70 text-indigo-300 border border-indigo-700/40 font-mono tabular-nums">Atlas Dorado: ${data.goldenPosCount || 0}✅ / ${data.goldenNegCount || 0}❌</span>
          <span class="px-2 py-0.5 rounded bg-amber-950/70 text-amber-300 border border-amber-700/40 font-mono tabular-nums">Rondas: ${cs.rounds || 0} • Correcciones: ${cs.hardCorrections || 0}</span>
        `;
      }

      const atlasWrap = document.getElementById("captchaGoldenAtlasPreview");
      if (atlasWrap) {
        const atlasSrc = data.atlasUrl ? `${data.atlasUrl}?t=${Date.now()}` : (data.atlasPreviewB64 ? `data:image/jpeg;base64,${data.atlasPreviewB64}` : "");
        if (atlasSrc) {
          atlasWrap.innerHTML = `
            <div class="text-[10px] text-slate-400 mb-1">Referencias reales inyectadas en tiempo real a Gemini, Groq, OpenRouter y Mistral:</div>
            <img src="${atlasSrc}" class="w-full rounded-lg border border-slate-700" alt="Atlas Visual Dorado Multi-IA">
          `;
        } else {
          atlasWrap.innerHTML = `<div class="text-[11px] text-slate-400">Completa tu primera ronda Captcha para generar el Atlas Visual Dorado compartido con las IAs.</div>`;
        }
      }
    } catch (e) {}
  },

  _buildAiHeaders() {
    const keys = (window.HVACApp && typeof window.HVACApp.getStoredAiKeys === "function")
      ? window.HVACApp.getStoredAiKeys()
      : {};
    const h = { "Content-Type": "application/json" };
    if (keys.gemini) h["X-Gemini-Key"] = keys.gemini;
    if (keys.groq) h["X-Groq-Key"] = keys.groq;
    if (keys.openrouter) h["X-OpenRouter-Key"] = keys.openrouter;
    if (keys.mistral) h["X-Mistral-Key"] = keys.mistral;
    return h;
  },

  async loadNextRound() {
    this._abortPendingRound();
    const seq = ++this.roundSeq;
    const controller = new AbortController();
    this._roundAbortController = controller;

    this.activeBuildingContext = null;
    this._setPromptMode(null);
    this.isLoading = true;
    this.isSubmitting = false;
    this.hasSubmittedCurrentRound = false;
    this.lastRoundReport = null;
    this.selectedIds = new Set();
    this.negativeTags = {};
    this.expandedTagIdx = new Set();
    this._syncSubmitButtonState();

    const modeSel = document.getElementById("captchaFocusSelect");
    const focusMode = modeSel ? modeSel.value : "rtu_vs_all";
    const usePrecheck = !!document.getElementById("captchaUseAiPrecheck")?.checked;

    const gridEl = document.getElementById("captchaGridContainer");
    const fbEl = document.getElementById("captchaFeedbackBanner");
    if (fbEl) fbEl.classList.add("hidden");
    if (gridEl) {
      gridEl.innerHTML = `
        <div class="col-span-full py-16 text-center text-slate-300 space-y-2">
          <div class="text-2xl animate-pulse">🛰️</div>
          <div class="text-xs font-bold">Extrayendo 9 recortes reales Zoom-21 de azoteas en Somerset NJ...</div>
          <div class="text-[11px] text-slate-400">${usePrecheck ? "Consultando pre-diagnóstico paralelo de tus IAs conectadas..." : "Preparando casos difíciles y variantes de cubierta..."}</div>
        </div>
      `;
    }

    try {
      const resp = await fetch("/api/captcha/generate-round", {
        method: "POST",
        headers: this._buildAiHeaders(),
        body: JSON.stringify({ focusMode, roundSize: 9, useAiPrecheck: usePrecheck }),
        signal: controller.signal
      });
      if (!resp.ok) {
        throw new Error(`HTTP ${resp.status}`);
      }
      const data = await resp.json();
      if (seq !== this.roundSeq || controller.signal.aborted) return;

      if (data.status === "success" && Array.isArray(data.items)) {
        this.currentItems = data.items;
        this.renderGrid();
      } else if (gridEl) {
        this.currentItems = [];
        gridEl.innerHTML = `<div class="col-span-full text-center text-red-400 text-xs py-10">No se pudo generar la ronda Captcha${data.message ? `: ${data.message}` : '. Intente nuevamente.'}</div>`;
      }
    } catch (e) {
      if (e && e.name === "AbortError") return;
      if (seq !== this.roundSeq) return;
      if (gridEl) {
        this.currentItems = [];
        gridEl.innerHTML = `<div class="col-span-full text-center text-red-400 text-xs py-10">Error conectando con /api/captcha/generate-round (${e.message || 'red'}).</div>`;
      }
    } finally {
      if (seq === this.roundSeq) {
        this.isLoading = false;
        this._roundAbortController = null;
        this._syncSubmitButtonState();
      }
    }
  },

  _getNegativeLabel(tag) {
    const negLabels = {
      false_positive: "F.P. / Otro",
      skylight: "Tragaluz",
      shadow: "Sombra",
      exhaust_fan: "Fan",
      roof_seam: "Costura",
      solar: "Solar",
      chimney: "Chimenea",
      vent: "Ventila",
      parapet: "Parapeto",
      equipment_other: "Otro equipo"
    };
    return tag ? (negLabels[tag] || "No-RTU") : "Elige tipo";
  },

  _updateTileUI(idx) {
    const tileEl = document.getElementById(`captcha-tile-${idx}`);
    if (!tileEl) {
      this.renderGrid();
      return;
    }

    const isPos = this.selectedIds.has(idx);
    const negTag = this.negativeTags[idx] || null;

    tileEl.classList.toggle("border-emerald-400", isPos);
    tileEl.classList.toggle("ring-2", isPos);
    tileEl.classList.toggle("ring-emerald-400/50", isPos);
    tileEl.classList.toggle("border-slate-700", !isPos);
    tileEl.classList.toggle("hover:border-slate-500", !isPos);

    const posOverlay = tileEl.querySelector(".captcha-pos-banner");
    const posFooter = tileEl.querySelector(".captcha-pos-footer");
    const negFooter = tileEl.querySelector(".captcha-neg-footer");
    if (posOverlay) posOverlay.classList.toggle("hidden", !isPos);
    if (posFooter) posFooter.classList.toggle("hidden", !isPos);
    if (negFooter) negFooter.classList.toggle("hidden", isPos);

    const negLabelEl = tileEl.querySelector(".captcha-neg-label");
    if (negLabelEl) {
      negLabelEl.textContent = this._getNegativeLabel(negTag);
    }

    this._syncTagButtons(tileEl, isPos, negTag);
  },

  toggleTile(idx) {
    if (this.selectedIds.has(idx)) {
      this.selectedIds.delete(idx);
    } else {
      this.selectedIds.add(idx);
    }
    this._updateTileUI(idx);
  },

  _syncTagButtons(tileEl, isPos, negTag) {
    tileEl.querySelectorAll(".captcha-neg-tag-btn").forEach(btn => {
      const btnTag = btn.getAttribute("data-tag");
      const active = !isPos && btnTag === negTag;
      const isFan = btnTag === "exhaust_fan";
      btn.classList.toggle(isFan ? "bg-amber-700" : "bg-red-700", active);
      btn.classList.toggle("text-white", active);
      btn.classList.toggle("bg-slate-800", !active);
      btn.classList.toggle("text-slate-300", !active);
      btn.classList.toggle("hover:bg-slate-700", !active);
    });
    const labelEl = tileEl.querySelector(".captcha-neg-label");
    if (labelEl) {
      labelEl.textContent = this._getNegativeLabel(negTag);
      labelEl.classList.toggle("text-amber-300", !isPos && !negTag);
      labelEl.classList.toggle("text-slate-300", isPos || !!negTag);
    }
    const moreBtn = tileEl.querySelector(".captcha-neg-more");
    if (moreBtn) {
      moreBtn.textContent = this.expandedTagIdx.has(Number(moreBtn.getAttribute("data-idx"))) ? "Menos" : "M\u00e1s tipos";
    }
    tileEl.querySelectorAll(".captcha-neg-extra").forEach(el => {
      el.classList.toggle("hidden", !this.expandedTagIdx.has(Number(el.getAttribute("data-idx"))));
    });
  },

  toggleExtraTags(idx, ev) {
    if (ev) ev.stopPropagation();
    if (this.expandedTagIdx.has(idx)) this.expandedTagIdx.delete(idx);
    else this.expandedTagIdx.add(idx);
    this._updateTileUI(idx);
  },

  setNegativeTag(idx, tag, ev) {
    if (ev) ev.stopPropagation();
    this.selectedIds.delete(idx);
    this.negativeTags[idx] = tag;
    this._updateTileUI(idx);
  },

  inspectTileZoom(idx, ev) {
    if (ev) ev.stopPropagation();
    const item = this.currentItems[idx];
    const box = document.getElementById("captchaZoomPreviewBox");
    if (!item || !box) return;
    box.classList.remove("hidden");
    box.innerHTML = `
      <div class="flex items-center justify-between mb-2">
        <span class="text-xs font-bold text-white">🔎 Inspección Zoom 21+ — #${idx + 1} (${item.buildingName || 'Azotea'})</span>
        <button onclick="document.getElementById('captchaZoomPreviewBox').classList.add('hidden')" class="text-slate-400 hover:text-white text-xs px-2">Cerrar ✕</button>
      </div>
      <div class="grid grid-cols-2 gap-3">
        <div>
          <div class="text-[10px] text-slate-400 mb-1">RGB Natural (Sombras y Metal reales)</div>
          <img src="data:image/jpeg;base64,${item.rawB64}" class="w-full rounded-lg border border-slate-700">
        </div>
        <div>
          <div class="text-[10px] text-amber-300 mb-1">Capa Radiométrica (${item.roofCondition || 'HD'})</div>
          <img src="data:image/jpeg;base64,${item.radiometricB64}" class="w-full rounded-lg border border-amber-600/50">
        </div>
        ${item.contextB64 ? `
        <div class="col-span-2">
          <div class="text-[10px] text-cyan-300 mb-1">Contexto de azotea (~140 ft) — confirma si es unidad aislada, racimo o accesorio</div>
          <img src="data:image/jpeg;base64,${item.contextB64}" class="w-full rounded-lg border border-cyan-600/50">
        </div>` : ""}
      </div>
      <div class="text-[10px] text-slate-300 mt-2 font-mono">
        Coords: ${item.lat}, ${item.lon} • Huella aprox: ${item.lengthFt}' × ${item.widthFt}' • Anillos CV: ${item.z21Fans} • Sombra Solar: ${Math.round(item.sunShadowDrop || 0)}
      </div>
    `;
  },

  renderGrid() {
    const gridEl = document.getElementById("captchaGridContainer");
    if (!gridEl) return;

    if (!this.currentItems.length) {
      gridEl.innerHTML = `<div class="col-span-full text-center text-slate-400 py-8 text-xs">Sin elementos activos. Pulse Siguiente Ronda.</div>`;
      this._syncSubmitButtonState();
      return;
    }

    gridEl.innerHTML = this.currentItems.map((item, idx) => {
      const isPos = this.selectedIds.has(idx);
      const imgSrc = this.showRadiometric ? item.radiometricB64 : item.rawB64;
      const negTag = this.negativeTags[idx] || null;
      const aiHint = (item.aiPreSummary || item.doubtReason)
        ? `<span class="text-[9px] px-1.5 py-0.5 rounded bg-indigo-950/90 text-indigo-200 border border-indigo-600/40 font-mono truncate max-w-[110px]" title="${item.aiPreSummary || item.doubtReason}">${item.aiPreSummary || item.doubtReason}</span>`
        : `<span class="text-[9px] px-1.5 py-0.5 rounded bg-slate-950/85 text-slate-300 border border-slate-700/60 font-mono truncate">CV: ${item.cvGuess ? 'RTU?' : 'No-RTU'}</span>`;

      let reportOverlay = "";
      if (this.lastRoundReport && this.lastRoundReport.details && this.lastRoundReport.details[idx]) {
        const d = this.lastRoundReport.details[idx];
        reportOverlay = `<div class="mt-1 text-[9px] font-bold px-1.5 py-0.5 rounded ${d.hardCorrection ? 'bg-amber-950/90 text-amber-300 border border-amber-500/40' : 'bg-slate-900/90 text-emerald-300'}">${d.message}</div>`;
      }

      const tagBtnCls = (tag) => {
        const active = !isPos && negTag === tag;
        if (!active) return "bg-slate-800 text-slate-300 hover:bg-slate-700";
        return tag === "exhaust_fan" ? "bg-amber-700 text-white" : "bg-red-700 text-white";
      };

      const negBtn = (tag, txt) => `<button type="button" data-tag="${tag}" onclick="HVACCaptchaTrainer.setNegativeTag(${idx}, '${tag}', event)" class="captcha-neg-tag-btn min-h-[28px] sm:min-h-0 px-2 py-1 sm:px-1.5 sm:py-0.5 rounded text-[10px] sm:text-[9px] ${tagBtnCls(tag)}">${txt}</button>`;
      const extraOpen = this.expandedTagIdx.has(idx);

      return `
        <div id="captcha-tile-${idx}" onclick="HVACCaptchaTrainer.toggleTile(${idx})"
             class="captcha-tile relative rounded-xl overflow-hidden cursor-pointer border-2 transition-colors bg-slate-950 ${isPos ? 'border-emerald-400 ring-2 ring-emerald-400/50' : 'border-slate-700 hover:border-slate-500'}">
          <div class="relative">
            <img src="data:image/jpeg;base64,${imgSrc}" class="captcha-tile-img w-full aspect-square object-cover block" alt="Techo #${idx + 1}">
            <div class="absolute top-1.5 left-1.5 right-9 flex items-center gap-1 min-w-0">
              <span class="shrink-0 text-[10px] font-extrabold px-1.5 py-0.5 rounded bg-slate-950/90 text-white border border-slate-700">#${idx + 1}</span>
              ${aiHint}
            </div>
            <button type="button" onclick="HVACCaptchaTrainer.inspectTileZoom(${idx}, event)"
                    class="absolute top-1.5 right-1.5 w-7 h-7 sm:w-6 sm:h-6 rounded-full bg-slate-950/90 hover:bg-cyan-700 text-cyan-300 text-xs sm:text-[11px] flex items-center justify-center border border-slate-700"
                    title="Ver Zoom 21 + Capa Radiométrica lado a lado">🔍</button>
            <div class="captcha-pos-banner ${isPos ? '' : 'hidden'} absolute bottom-1.5 left-1.5 right-1.5 bg-emerald-600/95 text-white text-[10px] font-extrabold px-2 py-1 rounded-lg flex items-center justify-between shadow-lg pointer-events-none">
              <span>✓ UNIDAD PAQUETE</span>
              <span>RTU</span>
            </div>
          </div>

          <div class="captcha-tile-footer p-2 sm:p-1.5 bg-slate-950/95 border-t border-slate-800">
            <div class="captcha-pos-footer ${isPos ? '' : 'hidden'} space-y-1">
              <div class="flex items-center justify-between text-[10px] sm:text-[9px] text-emerald-300 font-semibold">
                <span class="truncate max-w-[115px]">${item.buildingName || 'Azotea'}</span>
                <span>✓ Marcada RTU</span>
              </div>
              <div class="text-[9px] text-slate-400">Toca nuevamente para desmarcar</div>
              ${reportOverlay}
            </div>
            <div class="captcha-neg-footer ${isPos ? 'hidden' : ''} space-y-1.5 sm:space-y-1">
              <div class="flex items-center justify-between gap-1 text-[10px] sm:text-[9px] text-slate-400">
                <span class="truncate min-w-0">${item.buildingName || 'Azotea'}</span>
                <span class="captcha-neg-label shrink-0 text-slate-300 font-semibold">${this._getNegativeLabel(negTag)}</span>
              </div>
              <div class="flex gap-1.5 sm:gap-1 flex-wrap" onclick="event.stopPropagation()">
                ${negBtn('skylight', 'Tragaluz')}
                ${negBtn('shadow', 'Sombra')}
                ${negBtn('exhaust_fan', 'Fan')}
                ${negBtn('roof_seam', 'Costura')}
                <button type="button" data-idx="${idx}" onclick="HVACCaptchaTrainer.toggleExtraTags(${idx}, event)"
                        class="captcha-neg-more min-h-[28px] sm:min-h-0 px-2 py-1 sm:px-1.5 sm:py-0.5 rounded text-[10px] sm:text-[9px] bg-slate-900 text-cyan-300 border border-slate-700">${extraOpen ? 'Menos' : 'M&aacute;s tipos'}</button>
              </div>
              <div class="captcha-neg-extra ${extraOpen ? '' : 'hidden'} flex gap-1.5 sm:gap-1 flex-wrap" data-idx="${idx}" onclick="event.stopPropagation()">
                ${negBtn('solar', 'Solar')}
                ${negBtn('chimney', 'Chimenea')}
                ${negBtn('vent', 'Ventila')}
                ${negBtn('parapet', 'Parapeto')}
                ${negBtn('equipment_other', 'Otro equipo')}
                ${negBtn('false_positive', 'F.P.')}
              </div>
              ${reportOverlay}
            </div>
          </div>
        </div>
      `;
    }).join("");
    this._syncSubmitButtonState();
  },

  async submitCurrentRound() {
    if (!this.currentItems.length || this.isLoading || this.isSubmitting || this.hasSubmittedCurrentRound) return;
    if (this._unclassifiedIdx().length > 0) {
      this._syncSubmitButtonState();
      this._syncValidationHint();
      return;
    }
    this.isSubmitting = true;
    this._syncSubmitButtonState();
    const submittedSeq = this.roundSeq;

    const payloadItems = this.currentItems.map((item, idx) => ({
      lat: item.lat,
      lon: item.lon,
      lengthFt: item.lengthFt,
      widthFt: item.widthFt,
      cvGuess: !!item.cvGuess,
      aiPreGuess: item.aiPreGuess,
      aiPreVotes: item.aiPreVotes || {},
      userSelectedRtu: this.selectedIds.has(idx),
      negativeClass: this.selectedIds.has(idx) ? "rtu_package" : (this.negativeTags[idx] || "false_positive")
    }));

    try {
      const resp = await fetch("/api/captcha/submit-round", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ items: payloadItems })
      });
      if (!resp.ok) {
        throw new Error(`HTTP ${resp.status}`);
      }
      const data = await resp.json();
      if (submittedSeq !== this.roundSeq) return;

      if (data.status === "success") {
        this.hasSubmittedCurrentRound = true;
        this.lastRoundReport = data;
        const ev = data.selfEvolution || {};
        const fbEl = document.getElementById("captchaFeedbackBanner");
        if (fbEl) {
          fbEl.classList.remove("hidden");
          fbEl.innerHTML = `
            <div class="font-bold text-emerald-300">✅ Entrenamiento #${data.trainingSessionsCount || 1} guardado permanentemente (${data.trainedPos} RTUs • ${data.trainedNeg} negativas/sombras)</div>
            <div class="text-[11px] text-slate-300 mt-0.5">
              Modelo auto-calibrado a <strong>Gen v${ev.generation || 1} (Madurez ${ev.maturityPct || 0}% • Precisión ${ev.estimatedAccuracyPct || 75}%)</strong> • Cobertura: <strong>${data.coveredBuildings || 0}/${data.totalBuildings || 1636}</strong> edificios • Atlas: ${data.goldenPosCount}✅ / ${data.goldenNegCount}❌
            </div>
          `;
        }
        if (this.activeBuildingContext && window.HVACApp) {
          const approvedItems = [];
          const rejectedItems = [];
          this.currentItems.forEach((it, idx) => {
            if (this.selectedIds.has(idx)) {
              approvedItems.push(it);
            } else {
              rejectedItems.push({ ...it, negativeClass: this.negativeTags[idx] || "false_positive" });
            }
          });
          window.HVACApp.applyCaptchaDoubtResolutionToBuilding(this.activeBuildingContext, approvedItems, rejectedItems);
        }
        this.renderGrid();
        await this.refreshStats();
        if (window.HVACApp) await window.HVACApp.refreshActiveLearningStats();
      } else if (window.HVACMapManager) {
        window.HVACMapManager._showToast(`⚠️ No se pudo guardar la ronda Captcha: ${data.message || 'error'}`);
      }
    } catch (e) {
      if (window.HVACMapManager) window.HVACMapManager._showToast(`⚠️ Error guardando ronda Captcha (${e.message || 'conexión'}).`);
    } finally {
      this.isSubmitting = false;
      this._syncSubmitButtonState();
    }
  }
};

window.HVACCaptchaTrainer = HVACCaptchaTrainer;
