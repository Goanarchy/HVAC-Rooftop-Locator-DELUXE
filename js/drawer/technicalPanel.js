/**
 * Technical Panel - Technical/Engineering section of the Commercial Drawer
 * Contains: HVAC Capacity, Unit Details, RTU Analysis, Image Telemetry, Consensus Info
 */

class TechnicalPanel {
  constructor(app) {
    this.app = app;
  }

  render(b) {
    if (!b) return '';

    const units = Array.isArray(b.preAuditRTUs) ? b.preAuditRTUs : [];
    const capSummary = this.app.summarizeBuildingCapacity(b);
    let criticalCount = 0;
    let r22Count = 0;
    let r410aCount = 0;

    units.forEach(u => {
      const tierStr = u.conditionTier || '';
      const refStr = u.refrigerant || '';
      if (tierStr.includes("Tier 4") || u.replacementUrgency === "Inmediata") criticalCount++;
      if (refStr.includes("R-22")) r22Count++;
      if (refStr.includes("R-410A")) r410aCount++;
    });

    const totalSqFt = (b.buildingMetrics && b.buildingMetrics.totalSqFt) || 0;
    const coolingDensity = (capSummary.allN0N1 && capSummary.tonnageRange && capSummary.tonnageRange.min > 0 && totalSqFt > 0)
      ? Math.round(totalSqFt / capSummary.tonnageRange.min)
      : null;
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
    const drawerStage = this.app._stageOf(b);
    const auditBadge = drawerStage === 'processed'
      ? `<span class="text-[10px] px-2 py-0.5 rounded bg-emerald-600/20 text-emerald-300 border border-emerald-500/40 font-bold">✅ Procesado (3/3)</span>`
      : drawerStage === 'work'
        ? `<span class="text-[10px] px-2 py-0.5 rounded bg-amber-950/40 text-amber-300 border border-amber-700/40 font-bold">🔧 En trabajo (${this.app._workflowApprovedCount(b)}/3)</span>`
        : drawerStage === 'noequipment'
          ? `<span class="text-[10px] px-2 py-0.5 rounded bg-slate-800 text-slate-400 border border-slate-700 font-semibold">🚫 Sin equipos</span>`
          : `<span class="text-[10px] px-2 py-0.5 rounded bg-slate-800 text-amber-300 border border-slate-700 font-semibold">🆕 Sin Procesar</span>`;
    const countBadge = b.countConfirmed
      ? `<span class="text-[10px] px-2 py-0.5 rounded bg-cyan-600/20 text-cyan-200 border border-cyan-500/40 font-bold" title="Conteo automático de círculos en azotea${b.countConfirmedAt ? ' guardado el ' + new Date(b.countConfirmedAt * 1000).toLocaleString() : ''}">✅ Conteo ${b.confirmedCount}</span>`
      : '';
    const drawerCircleCount = this.app.countRooftopCircles(b);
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

    return `
      <!-- Cabecera del Inmueble -->
      <div class="drawer-header">
        <div class="flex items-center justify-between gap-2 flex-wrap">
          <div class="flex items-center gap-1.5 flex-wrap">
            <span class="brand-badge">${b.badge || 'COMERCIAL'}</span>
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
        <h2 class="text-lg font-extrabold text-white mt-1.5 leading-snug">${b.name || 'Inmueble'}</h2>
        <p class="text-xs text-slate-400 mt-0.5">${b.address || 'Somerset Corridor'}, ${b.city || 'Somerset'}, ${b.state || 'NJ'} ${b.zip || '08873'}</p>
        <div class="grid grid-cols-3 gap-1.5 mt-2.5">
          <button onclick="HVACApp.runFullBuildingScan()" ${this.app.isFullScanning ? 'disabled aria-busy="true"' : ''} class="min-h-[44px] py-1.5 px-2 rounded-lg text-[12px] font-bold ${this.app.isFullScanning ? 'bg-amber-600/30 text-amber-200 border-amber-500/40 opacity-80 cursor-wait' : 'bg-cyan-600/25 hover:bg-cyan-600/40 text-cyan-300 border-cyan-500/40'} border flex items-center justify-center gap-1 transition-colors">
            <span>🔍</span>
            <span>${this.app.isFullScanning ? 'Escaneando...' : 'Escanear'}</span>
          </button>
          <button id="btnDrawerSaveAudit" onclick="HVACApp.saveCurrentBuildingAudit()" title="Guarda la auditoría y entrena la IA. NO marca los 3 checks: para cerrar el estudio usa «Completar estudio»." class="min-h-[44px] py-1.5 px-2 rounded-lg text-[12px] font-bold bg-cyan-600 hover:bg-cyan-500 text-white shadow flex items-center justify-center gap-1 transition-colors">
            <span>💾</span>
            <span>${isHoldoutB ? 'Guardar Patrón' : 'Auditoría + IA'}</span>
          </button>
          <button onclick="HVACApp.toggleCurrentBuildingHoldout()" class="min-h-[44px] py-1.5 px-2 rounded-lg text-[12px] font-bold border ${holdoutBtnCls} flex items-center justify-center gap-1 transition-colors" title="Congelar como edificio patrón Holdout para medir Recall real sin entrenar sobre él">
            <span>${isHoldoutB ? '🔒' : '🎯'}</span>
            <span>${isHoldoutB ? 'Holdout ✓' : 'Holdout'}</span>
          </button>
        </div>
        <button id="btnConfirmCount" onclick="HVACApp.confirmBuildingCount()" class="w-full mt-1.5 min-h-[44px] py-1.5 px-2 rounded-lg text-[12px] font-bold border flex items-center justify-center gap-1 transition-colors ${b.countConfirmed ? 'bg-emerald-600/20 hover:bg-emerald-600/35 text-emerald-300 border-emerald-500/40' : 'bg-cyan-950/50 hover:bg-cyan-900/60 text-cyan-300 border-cyan-700/50'}" title="Cuenta automáticamente los círculos verdes de RTU visibles en la azotea (confirmados + pendientes). No entrena IA ni calcula dinero.">
          <span>${b.countConfirmed ? '✔' : '✅'}</span>
          <span id="btnConfirmCountLabel">${b.countConfirmed ? `Conteo confirmado · ${b.confirmedCount} (tocar para quitar)` : `Confirmar conteo automático (${drawerCircleCount})`}</span>
        </button>
        <button id="btnNoEquipment" onclick="HVACApp.toggleNoEquipmentFlag()" class="w-full mt-1.5 min-h-[44px] py-1.5 px-2 rounded-lg text-[12px] font-bold border flex items-center justify-center gap-1 transition-colors ${b.noEquipment ? 'bg-slate-700/70 hover:bg-slate-600/70 text-slate-200 border-slate-500/50' : 'bg-slate-900/70 hover:bg-slate-800 text-slate-300 border-slate-700'}" title="Marca este inmueble como sin equipos: sale de la cola, de Mis estudios y de las estadísticas. Se puede deshacer. Si hay círculos verdes en la azotea, bórralos primero.">
          <span>${b.noEquipment ? '↩️' : '🚫'}</span>
          <span id="btnNoEquipmentLabel">${b.noEquipment ? 'Quitar marca · volver a la cola' : `Marcar sin equipos · ocultar del trabajo${drawerCircleCount ? ` (${drawerCircleCount} círculos: bórralos antes)` : ''}`}</span>
        </button>
        ${superConsBanner}
        <div id="continuousHitRateMount">${this.app._renderContinuousHitRateHTML()}</div>
        <div class="mt-1.5 flex gap-1.5 overflow-x-auto pb-0.5 select-none" title="Ir directo a una sección del edificio">
          <button type="button" onclick="HVACApp.scrollDrawerSection('drawerSectionWorkflow')" class="shrink-0 min-h-[40px] px-2.5 rounded-md bg-slate-800/80 hover:bg-slate-700 text-[11px] font-bold text-amber-200 border border-slate-700">🧾 Flujo</button>
          <button type="button" onclick="HVACApp.scrollDrawerSection('drawerSectionPotential')" class="shrink-0 min-h-[40px] px-2.5 rounded-md bg-slate-800/80 hover:bg-slate-700 text-[11px] font-bold text-emerald-200 border border-slate-700">📊 Capacidad</button>
          <button type="button" onclick="HVACApp.scrollDrawerSection('drawerSectionUnits')" class="shrink-0 min-h-[40px] px-2.5 rounded-md bg-slate-800/80 hover:bg-slate-700 text-[11px] font-bold text-emerald-200 border border-slate-700">❄️ Equipos</button>
          <button type="button" onclick="HVACApp.scrollDrawerSection('drawerSectionExport')" class="shrink-0 min-h-[40px] px-2.5 rounded-md bg-slate-800/80 hover:bg-slate-700 text-[11px] font-bold text-slate-200 border border-slate-700">📑 Exportar</button>
        </div>
      </div>

      <!-- v1.5.0: el flujo de trabajo va primero, con progreso y siguiente paso -->
      ${this.app._renderWorkflowSectionHTML(b)}

      <!-- Métricas Clave de Negocio -->
      <div id="drawerSectionPotential" class="drawer-section">
        <div class="section-title">
          <span>Potencial de Servicio HVAC</span>
          <span class="text-emerald-400 text-[11px]">BETA · rango estimado</span>
        </div>
        <div class="stat-grid">
          <div class="stat-box highlight">
            <div class="stat-label">Valor Reemplazo (Solo N0/N1)</div>
            <div class="stat-value text-emerald-400 ${capSummary.hasVerifiableMoney ? '' : 'text-sm'}">${capSummary.hasVerifiableMoney ? `$${Math.round(capSummary.pipelineVal).toLocaleString()}` : 'Pendiente de placa'}</div>
            <div class="stat-sub">${capSummary.hasVerifiableMoney ? 'Capacidad confirmada' : 'Requiere placa o modelo OEM (N0/N1)'}</div>
          </div>
          <div class="stat-box">
            <div class="stat-label">Contrato PM (Solo N0/N1)</div>
            <div class="stat-value text-cyan-400 ${capSummary.hasVerifiableMoney ? '' : 'text-sm'}">${capSummary.hasVerifiableMoney ? `$${Math.round(capSummary.pmVal).toLocaleString()}<span class="text-xs text-slate-400 font-normal">/año</span>` : 'Pendiente de placa'}</div>
            <div class="stat-sub">${capSummary.bestMethod} · ${capSummary.bestStatus}</div>
          </div>
          <div class="stat-box">
            <div class="stat-label">Capacidad en Techo (${capSummary.bestMethod})</div>
            <div class="stat-value text-white">${capSummary.bestTonnage} Tn</div>
            <div class="stat-sub">${capSummary.tonnageRange ? `${capSummary.tonnageRange.min}–${capSummary.tonnageRange.max} Tn` : 'N/D'}</div>
          </div>
          <div class="stat-box">
            <div class="stat-label">Unidades Detectadas</div>
            <div class="stat-value text-cyan-300">${units.length}</div>
            <div class="stat-sub">${criticalCount > 0 ? `${criticalCount} críticas · ` : ''}${r22Count > 0 ? `${r22Count} R-22 · ` : ''}${r410aCount > 0 ? `${r410aCount} R-410A` : 'Sin detalle'}</div>
          </div>
          <div class="stat-box">
            <div class="stat-label">Densidad Frío (N0/N1)</div>
            <div class="stat-value text-amber-300">${coolingDensity ? `${coolingDensity.toLocaleString()} ft²/Tn` : 'N/D'}</div>
            <div class="stat-sub">${coolingDensity && coolingDensity < 800 ? '⚠️ Densa (posible sobredimensionamiento)' : coolingDensity && coolingDensity > 1500 ? '⚠️ Baja (posible infra)' : 'Rango típico 800–1500 ft²/Tn'}</div>
          </div>
          <div class="stat-box">
            <div class="stat-label">TCO 10-años (Estimado)</div>
            <div class="stat-value text-sky-300">${capSummary.hasVerifiableMoney ? `$${Math.round((capSummary.pipelineVal * 1.4) + (capSummary.pmVal * 10)).toLocaleString()}` : 'N/D'}</div>
            <div class="stat-sub">Reemplazo + 10a PM + energía + riesgo R-22</div>
          </div>
        </div>
        ${capSummary.breakdown ? `
        <details class="mt-2 group">
          <summary class="text-xs text-slate-400 cursor-pointer flex items-center gap-1">🔎 Desglose por Método <span class="group-hover:text-cyan-300 transition">(expandir)</span></summary>
          <div class="mt-1.5 text-[10px] text-slate-300 space-y-0.5 font-mono">
            ${Object.entries(capSummary.breakdown).map(([k, v]) => `<div>${k}: ${v.tonnage} Tn · ${v.method} · ${v.status}</div>`).join('')}
          </div>
        </details>
        ` : ''}
      </div>

      <!-- Detalle de Equipos RTU -->
      <div id="drawerSectionUnits" class="drawer-section">
        <div class="section-title">
          <span>Equipos RTU Detectados</span>
          <span class="text-[11px] text-slate-400">${units.length} unidades</span>
        </div>
        ${units.length === 0 ? `
          <div class="text-center py-4 text-slate-500 text-sm">No hay unidades pre-auditoradas. Ejecuta "Escanear" para detectar.</div>
        ` : units.map((u, i) => `
          <div class="unit-card bg-slate-900/50 border border-slate-700/50 rounded-lg p-3 mb-2">
            <div class="flex items-center justify-between gap-2 mb-1">
              <span class="font-bold text-white text-sm">#${i + 1} · ${u.type || 'RTU'}</span>
              <span class="text-[10px] px-2 py-0.5 rounded border ${this._getTierBadgeClass(u.conditionTier)}">${u.conditionTier || 'N/D'}</span>
            </div>
            <div class="grid grid-cols-2 gap-1 text-[11px] text-slate-300 mb-1">
              <div><span class="font-semibold text-white">Marca:</span> ${u.brand || 'Desconocido'}</div>
              <div><span class="font-semibold text-white">Modelo:</span> ${u.model || 'N/D'}</div>
              <div><span class="font-semibold text-white">Capacidad:</span> ${u.capacityTons || 'N/D'} Tn</div>
              <div><span class="font-semibold text-white">Refrigerante:</span> ${u.refrigerant || 'N/D'}</div>
              <div><span class="font-semibold text-white">Año:</span> ${u.year || 'N/D'}</div>
              <div><span class="font-semibold text-white">Urgencia:</span> <span class="${u.replacementUrgency === 'Inmediata' ? 'text-red-400' : u.replacementUrgency === 'Próximos 2 años' ? 'text-amber-400' : 'text-emerald-400'}">${u.replacementUrgency || 'N/D'}</span></div>
            </div>
            ${u.aiConsensus ? `
              <div class="text-[10px] text-slate-400 font-mono border-t border-slate-700/30 pt-1">
                Consenso: ${u.aiConsensus.provider || 'IA'} · ${u.aiConsensus.confidencePct || 0}% conf · ${u.aiConsensus.agreement || 'N/D'}
              </div>
            ` : ''}
            <div class="flex gap-1 mt-2">
              <button onclick="HVACApp.editUnit(${i})" class="flex-1 py-1 px-2 text-[10px] rounded bg-slate-800 hover:bg-slate-700 text-cyan-300 border border-slate-700">✏️ Editar</button>
              <button onclick="HVACApp.deleteUnit(${i})" class="flex-1 py-1 px-2 text-[10px] rounded bg-slate-800 hover:bg-slate-700 text-red-400 border border-slate-700">🗑️ Eliminar</button>
            </div>
          </div>
        `).join('')}
      </div>

      <!-- Telemetría de Imagen y Consenso IA -->
      <div id="drawerSectionTelemetry" class="drawer-section">
        <div class="section-title">
          <span>Telemetría de Imagen & Consenso IA</span>
        </div>
        ${tel ? `
          <div class="grid grid-cols-2 gap-2 text-[11px]">
            <div class="bg-slate-900/50 p-2 rounded border border-slate-700/50">
              <div class="font-semibold text-cyan-300">📷 Condición: ${tel.condition}</div>
              <div class="text-slate-300 mt-1">Sobreexposición: ${tel.overexpPct || 0}%</div>
              <div class="text-slate-300">Nitidez (Laplacian): ${tel.blurScore || 0}</div>
              <div class="text-slate-300">Corrección aplicada: ${tel.correctionApplied ? 'Sí' : 'No'}</div>
            </div>
            <div class="bg-slate-900/50 p-2 rounded border border-slate-700/50">
              <div class="font-semibold text-emerald-300">📐 Elevación: ${tel.dsmSource || 'N/D'}</div>
              <div class="text-slate-300 mt-1">Solar 3D Activo: ${tel.solarDsmActive ? 'Sí' : 'No'}</div>
            </div>
          </div>
        ` : '<div class="text-slate-500 text-sm">No hay telemetría de imagen disponible.</div>'}
        ${cp && cp.enabled ? `
          <div class="mt-3 bg-indigo-950/40 border border-indigo-700/40 rounded-lg p-2">
            <div class="font-semibold text-indigo-200 mb-1">🧠 Arquitectura 4 Roles IA</div>
            <div class="text-[10px] text-slate-300 font-mono leading-tight space-y-0.5">
              <div>Proveedores: ${(cp.providers || []).join(', ')}</div>
              <div>Lotes evaluados: ${cp.batchesEvaluated || 0}</div>
              <div>Fase 1 (Unánime): ${cp.phase1Unanimous || 0}</div>
              <div>Fase 2 (Debatidas): ${cp.phase2Debated || 0} → Resueltas: ${cp.phase2ResolvedYes || 0}</div>
              <div>Fase 3 (Confirmadas): ${cp.phase3Confirmed || 0}</div>
              ${cp.rolesUsed ? `<div>Roles: ${Object.entries(cp.rolesUsed).map(([rk, rv]) => `${rk}: ${rv}`).join(' | ')}</div>` : ''}
            </div>
          </div>
        ` : ''}
        ${ds && ds.enabled ? `
          <div class="mt-3 bg-emerald-950/40 border border-emerald-700/40 rounded-lg p-2">
            <div class="font-semibold text-emerald-200 mb-1">🛡️ Soporte Dudas</div>
            <div class="text-[10px] text-slate-300 font-mono leading-tight space-y-0.5">
              <div>Proveedores: ${(ds.providers || []).join(', ')}</div>
              <div>Revisadas: ${ds.reviewed || 0} · Aprobadas: ${ds.approved || 0} · Descartadas: ${ds.rejected || 0} · Captcha: ${ds.escalatedToCaptcha || 0}</div>
            </div>
          </div>
        ` : ''}
      </div>

      <!-- Exportar -->
      <div id="drawerSectionExport" class="drawer-section">
        <div class="section-title"><span>Exportar Auditoría</span></div>
        <div class="grid grid-cols-2 gap-2 mt-2">
          <button onclick="HVACApp.exportCurrentBuildingPDF()" class="min-h-[44px] py-2 px-3 rounded-lg text-[12px] font-bold bg-emerald-600/20 hover:bg-emerald-600/35 text-emerald-300 border border-emerald-500/40 flex items-center justify-center gap-1">
            <span>📄</span><span>PDF</span>
          </button>
          <button onclick="HVACApp.exportCurrentBuildingJSON()" class="min-h-[44px] py-2 px-3 rounded-lg text-[12px] font-bold bg-cyan-600/20 hover:bg-cyan-600/35 text-cyan-300 border border-cyan-500/40 flex items-center justify-center gap-1">
            <span>💾</span><span>JSON</span>
          </button>
          <button onclick="HVACApp.exportCurrentBuildingCSV()" class="min-h-[44px] py-2 px-3 rounded-lg text-[12px] font-bold bg-amber-600/20 hover:bg-amber-600/35 text-amber-300 border border-amber-500/40 flex items-center justify-center gap-1">
            <span>📊</span><span>CSV</span>
          </button>
          <button onclick="HVACApp.copyBuildingDeepLink()" class="min-h-[44px] py-2 px-3 rounded-lg text-[12px] font-bold bg-slate-800 hover:bg-slate-700 text-slate-300 border border-slate-700 flex items-center justify-center gap-1">
            <span>🔗</span><span>Enlace</span>
          </button>
        </div>
      </div>
    `;
  }

  _getTierBadgeClass(tier) {
    if (!tier) return 'bg-slate-800 text-slate-400 border-slate-700';
    if (tier.includes('Tier 4')) return 'bg-red-950/60 text-red-300 border-red-600/40';
    if (tier.includes('Tier 3')) return 'bg-amber-950/60 text-amber-300 border-amber-600/40';
    if (tier.includes('Tier 2')) return 'bg-sky-950/60 text-sky-300 border-sky-600/40';
    if (tier.includes('Tier 1')) return 'bg-emerald-950/60 text-emerald-300 border-emerald-600/40';
    return 'bg-slate-800 text-slate-400 border-slate-700';
  }
}

// Export for module system
if (typeof module !== 'undefined' && module.exports) {
  module.exports = TechnicalPanel;
} else {
  window.TechnicalPanel = TechnicalPanel;
}