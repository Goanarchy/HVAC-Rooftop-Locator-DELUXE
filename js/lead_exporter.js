/**
 * Generador y Exportador de Hojas de Prospección Comercial HVAC (Lead Sheets & CRM Data)
 * Permite a los contratistas y representantes comerciales generar propuestas ejecutivas,
 * exportar CSVs para CRM (ServiceTitan, HubSpot, Salesforce) e imprimir dossiers técnicos.
 */

const HVACLeadExporter = {
  /**
   * Genera y descarga el Informe Técnico Profesional completo en formato PDF real
   * con imagen satelital anotada, equipos marcados, contacto, dirección y fotos de internet.
   */
  async exportFullPdfReport(building) {
    if (!building) return;
    if (window.HVACMapManager) {
      window.HVACMapManager._showToast(`📑 Esperando datos de contacto y generando Informe PDF de ${building.name}...`);
    }
    if (window.HVACApp && typeof window.HVACApp.awaitPendingLookup === 'function') {
      await window.HVACApp.awaitPendingLookup(building, 9000);
    }
    try {
      const payload = {
        buildingId: building.id,
        osm_id: building.osm_id || null,
        name: building.name,
        badge: building.badge,
        industry: building.industry,
        address: building.address,
        city: building.city || "Somerset",
        state: building.state || "NJ",
        zip: building.zip || "08873",
        coordinates: building.coordinates,
        roofPolygon: building.roofPolygon || null,
        innerPolygons: building.innerPolygons || [],
        contact: building.contact || {},
        buildingMetrics: building.buildingMetrics || {},
        units: building.preAuditRTUs || [],
        evidenceSnapshot: building.evidenceSnapshot || null,
        workflowStatus: building.workflowStatus || null,
        workflowChecks: building.workflowChecks || null,
        photoEvidence: building.photoEvidence || null
      };
      const resp = await fetch("/api/generate-building-pdf", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload)
      });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const blob = await resp.blob();
      const safeName = (building.name || "Edificio").replace(/[^a-zA-Z0-9_\-]+/g, "_").replace(/^_+|_+$/g, "").slice(0, 48) || "Edificio";
      const fileName = `Informe_HVAC_${safeName}.pdf`;
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = fileName;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      setTimeout(() => URL.revokeObjectURL(url), 15000);
      if (window.HVACMapManager) {
        window.HVACMapManager._showToast(`✅ PDF descargado: ${fileName}`);
      }
      return true;
    } catch (e) {
      if (window.HVACMapManager) {
        window.HVACMapManager._showToast("⚠️ Error generando PDF en el servidor. Intente la vista de impresión.");
      }
      return false;
    }
  },

  /**
   * Genera y abre en una ventana imprimible la Hoja Ejecutiva de Prospección del Inmueble
   */
  exportPrintableLeadSheet(building) {
    if (!building) return;

    const b = building;
    const stats = this._calculateBuildingSummary(b);
    const dateStr = new Date().toLocaleDateString('es-ES', { year: 'numeric', month: 'long', day: 'numeric' });

    const printWindow = window.open('', '_blank');
    if (!printWindow) {
      alert("Por favor habilite las ventanas emergentes (pop-ups) para generar la Hoja Ejecutiva.");
      return;
    }

    const htmlContent = `
      <!DOCTYPE html>
      <html lang="es">
      <head>
        <meta charset="UTF-8">
        <title>Auditoría HVAC & Hoja de Prospección - ${b.name}</title>
        <style>
          @page { size: letter; margin: 18mm; }
          body {
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif;
            color: #1e293b;
            line-height: 1.5;
            font-size: 13px;
            background: #fff;
            margin: 0;
            padding: 20px;
          }
          .header {
            display: flex;
            justify-content: space-between;
            align-items: flex-start;
            border-bottom: 2px solid #0f172a;
            padding-bottom: 14px;
            margin-bottom: 20px;
          }
          .brand-title {
            font-size: 20px;
            font-weight: 800;
            color: #0f172a;
            letter-spacing: -0.5px;
          }
          .brand-sub {
            font-size: 11px;
            color: #059669;
            font-weight: 700;
            text-transform: uppercase;
            letter-spacing: 0.5px;
          }
          .report-meta {
            text-align: right;
            font-size: 11px;
            color: #64748b;
          }
          .grid-2 {
            display: grid;
            grid-template-columns: 1fr 1fr;
            gap: 20px;
            margin-bottom: 20px;
          }
          .card {
            background: #f8fafc;
            border: 1px solid #e2e8f0;
            border-radius: 8px;
            padding: 14px;
          }
          .card-title {
            font-size: 11px;
            font-weight: 700;
            color: #475569;
            text-transform: uppercase;
            margin-bottom: 10px;
            border-bottom: 1px solid #e2e8f0;
            padding-bottom: 4px;
          }
          .section-head {
            display: flex;
            align-items: center;
            gap: 9px;
            margin: 22px 0 10px;
            padding-bottom: 6px;
            border-bottom: 2px solid #e2e8f0;
            break-after: avoid;
          }
          .section-num {
            display: inline-flex;
            align-items: center;
            justify-content: center;
            width: 25px;
            height: 25px;
            border-radius: 6px;
            background: #2563eb;
            color: #fff;
            font-size: 10px;
            font-weight: 800;
          }
          .section-title {
            font-size: 12px;
            font-weight: 800;
            color: #0f172a;
            text-transform: uppercase;
            letter-spacing: 0.4px;
          }
          .section-sub {
            margin-left: auto;
            font-size: 9px;
            color: #64748b;
          }
          .info-row {
            display: flex;
            justify-content: space-between;
            margin-bottom: 6px;
            font-size: 12px;
          }
          .info-label { color: #64748b; }
          .info-val { font-weight: 600; color: #0f172a; }
          .stat-banner {
            display: grid;
            grid-template-columns: repeat(4, 1fr);
            gap: 12px;
            margin-bottom: 24px;
          }
          .stat-item {
            background: #f1f5f9;
            border: 1px solid #cbd5e1;
            padding: 12px;
            border-radius: 8px;
            text-align: center;
          }
          .stat-num {
            font-size: 22px;
            font-weight: 800;
            color: #0f172a;
            margin-bottom: 2px;
          }
          .stat-desc {
            font-size: 10px;
            font-weight: 600;
            color: #475569;
            text-transform: uppercase;
          }
          table {
            width: 100%;
            border-collapse: collapse;
            margin-bottom: 24px;
            font-size: 11px;
          }
          th {
            background: #0f172a;
            color: #fff;
            text-align: left;
            padding: 8px 10px;
            font-size: 10px;
            text-transform: uppercase;
          }
          td {
            padding: 8px 10px;
            border-bottom: 1px solid #e2e8f0;
          }
          tr:nth-child(even) { background: #f8fafc; }
          .badge {
            display: inline-block;
            padding: 2px 6px;
            border-radius: 4px;
            font-size: 9px;
            font-weight: 700;
            text-transform: uppercase;
          }
          .badge-critical { background: #fee2e2; color: #991b1b; }
          .badge-aged { background: #fef3c7; color: #92400e; }
          .badge-ok { background: #d1fae5; color: #065f46; }
          .alert-box {
            background: #fffbeb;
            border-left: 4px solid #f59e0b;
            padding: 12px 16px;
            border-radius: 4px;
            margin-bottom: 20px;
            font-size: 12px;
          }
          .pitch-box {
            background: #f0fdf4;
            border: 1px solid #bbf7d0;
            padding: 14px;
            border-radius: 8px;
            margin-bottom: 20px;
          }
          .footer {
            margin-top: 30px;
            border-top: 1px solid #e2e8f0;
            padding-top: 10px;
            font-size: 10px;
            color: #94a3b8;
            display: flex;
            justify-content: space-between;
          }
          .btn-print {
            background: #059669;
            color: #fff;
            border: none;
            padding: 10px 18px;
            border-radius: 6px;
            font-weight: 700;
            cursor: pointer;
            font-size: 13px;
          }
          @media print {
            .no-print { display: none !important; }
            body { padding: 0; }
          }
        </style>
      </head>
      <body>
        <div class="no-print" style="margin-bottom: 20px; display: flex; justify-content: flex-end; gap: 10px;">
          <button class="btn-print" onclick="window.print()">🖨️ Imprimir / Guardar como PDF</button>
        </div>

        <div class="header">
          <div>
            <div class="brand-sub">Dossier de Prospección Comercial B2B</div>
            <div class="brand-title">Auditoría Aérea de Climatización Rooftop</div>
            <div style="font-size: 12px; color: #475569; margin-top: 2px;">Somerset County • Franklin Township, NJ 08873</div>
          </div>
          <div class="report-meta">
            <div><strong>Fecha:</strong> ${dateStr}</div>
            <div><strong>Inmueble ID:</strong> ${b.id}</div>
            <div><strong>Inspección:</strong> Fotogrametría Satelital de Alta Resolución</div>
          </div>
        </div>

        <!-- Métricas Clave de Negocio -->
        <div class="section-head">
          <span class="section-num">01</span>
          <span class="section-title">Lectura ejecutiva</span>
          <span class="section-sub">Conteo, capacidad y valor N0/N1</span>
        </div>
        <div class="stat-banner">
          <div class="stat-item">
            <div class="stat-num">${stats.totalUnits !== null ? stats.totalUnits : 'Pendiente'}</div>
            <div class="stat-desc">RTUs en Azotea</div>
          </div>
          <div class="stat-item">
            <div class="stat-num">${stats.tonnageHeadline}</div>
            <div class="stat-desc">Capacidad (${stats.capacityMethod} · ${stats.capacityStatus})</div>
          </div>
          <div class="stat-item">
            <div class="stat-num" style="color: #059669;">${stats.pipelineValueFormatted}</div>
            <div class="stat-desc">Valor Reemplazo (Solo N0/N1)</div>
          </div>
          <div class="stat-item">
            <div class="stat-num" style="color: #2563eb;">${stats.annualPmFormatted}</div>
            <div class="stat-desc">Contrato PM (Solo N0/N1)</div>
          </div>
        </div>

        <!-- Datos del Cliente y Ficha de Contacto -->
        <div class="section-head">
          <span class="section-num">02</span>
          <span class="section-title">Ficha del inmueble y contactos posibles</span>
          <span class="section-sub">Mismo perfil · información pública y verificable</span>
        </div>
        <div class="grid-2">
          <div class="card">
            <div class="card-title">Datos del Inmueble & Propietario</div>
            <div class="info-row"><span class="info-label">Edificio:</span><span class="info-val">${b.name}</span></div>
            <div class="info-row"><span class="info-label">Dirección:</span><span class="info-val">${b.address}, ${b.city}, ${b.state} ${b.zip}</span></div>
            <div class="info-row"><span class="info-label">Giro / Actividad:</span><span class="info-val">${b.industry}</span></div>
            <div class="info-row"><span class="info-label">Superficie Total:</span><span class="info-val">${b.buildingMetrics.totalSqFt != null ? Number(b.buildingMetrics.totalSqFt).toLocaleString() + " sq ft" : "Sin medir"}</span></div>
            <div class="info-row"><span class="info-label">Superficie Techo:</span><span class="info-val">${b.buildingMetrics.roofSqFt != null ? Number(b.buildingMetrics.roofSqFt).toLocaleString() + " sq ft" : "Sin medir"}</span></div>
            <div class="info-row"><span class="info-label">Membrana Cubierta:</span><span class="info-val">${b.buildingMetrics.roofMembrane || "Sin medir"}</span></div>
          </div>

          <div class="card">
            <div class="card-title">Contactos posibles para acercamiento</div>
            <div class="info-row"><span class="info-label">Responsable:</span><span class="info-val">${b.contact.propertyManager}</span></div>
            <div class="info-row"><span class="info-label">Rol / cargo:</span><span class="info-val">${b.contact.decisionMakerTitle}</span></div>
            <div class="info-row"><span class="info-label">Teléfono Directo:</span><span class="info-val">${b.contact.phone}</span></div>
            <div class="info-row"><span class="info-label">Línea Secundaria:</span><span class="info-val">${b.contact.altPhone}</span></div>
            <div class="info-row"><span class="info-label">Correo Electrónico:</span><span class="info-val">${b.contact.email}</span></div>
            <div class="info-row"><span class="info-label">Sitio Web:</span><span class="info-val">${b.contact.website}</span></div>
            ${(() => {
              const extra = Array.isArray(b.contact.outreachContacts) ? b.contact.outreachContacts.slice(0, 8) : [];
              if (!extra.length) return '';
              return `<div class="info-row"><span class="info-label">Contactos del perfil (${extra.length}):</span><span class="info-val">${extra.map(x => [x.name, x.role, x.email, x.phone, x.source].filter(Boolean).join(' · ')).join(' | ')}</span></div>`;
            })()}
          </div>
        </div>

        <!-- Alerta Regulatoria EPA AIM Act -->
        <div class="section-head">
          <span class="section-num">03</span>
          <span class="section-title">Alerta regulatoria y estado del expediente</span>
          <span class="section-sub">EPA AIM Act · 3 checks manuales</span>
        </div>
        <div class="alert-box">
          <strong>⚠️ Alerta de Transición Regulatoria EPA AIM Act (2025-2026):</strong><br>
          Este inmueble posee <strong>${stats.r22Count} unidades con gas R-22</strong> (producción virgen prohibida) y 
          <strong>${stats.r410aCount} unidades con gas R-410A</strong> que entran en la reducción obligatoria del 70% de producción para 2029. 
          Cualquier fuga en serpentines o compresores implicará sobrecostos severos de reparación, haciendo urgente la sustitución proactiva a refrigerantes A2L (R-454B / R-32).
        </div>

        <!-- Inventario de RTUs Detectadas -->
        <div class="section-head">
          <span class="section-num">04</span>
          <span class="section-title">Inventario fotogramétrico de unidades en techo</span>
          <span class="section-sub">${stats.totalUnits !== null ? stats.totalUnits : 'Pendiente'} RTUs · capacidad aproximada hasta placa/modelo</span>
        </div>
        <table>
          <thead>
            <tr>
              <th>ID</th>
              <th>Zona / Servicio</th>
              <th>Capacidad / Rango TR</th>
              <th>Método / Estado</th>
              <th>Refrigerante (placa)</th>
              <th>Edad / Estado</th>
              <th>Costo Reemplazo</th>
            </tr>
          </thead>
          <tbody>
            ${b.preAuditRTUs.map(u => {
              const uc = this._unitCapInfo(u);
              return `
              <tr>
                <td><strong>${u.id}</strong></td>
                <td>${u.label}</td>
                <td><strong>${uc.rango}</strong></td>
                <td>${uc.method} • ${uc.status} (${uc.confidence}%)</td>
                <td>${u.refrigerant}</td>
                <td>
                  <span class="badge ${(u.conditionTier || '').includes('Tier 4') ? 'badge-critical' : ((u.conditionTier || '').includes('Tier 3') ? 'badge-aged' : 'badge-ok')}">
                    ${u.ageRangeEst || (u.ageYears != null ? `${u.ageYears} años` : 'Est. pendiente')} • ${(u.conditionTier || '').split(':')[0]}
                  </span>
                </td>
                <td>${(uc.allowMoney && u.estReplacementCost != null) ? `$${Number(u.estReplacementCost).toLocaleString()}` : 'Pendiente de placa'}</td>
              </tr>
            `;
            }).join('')}
          </tbody>
        </table>

        <!-- Nota Técnica y Condiciones -->
        <div class="section-head">
          <span class="section-num">05</span>
          <span class="section-title">Resumen de inspección</span>
          <span class="section-sub">BETA · verificación en campo pendiente</span>
        </div>
        <div class="pitch-box">
          <div style="font-weight: 700; color: #166534; font-size: 12px; margin-bottom: 6px;">💡 Resumen de Inspección (BETA) para ${b.contact.propertyManager}:</div>
          <p style="margin: 0; color: #14532d; font-size: 11.5px;">
            Esta inspección aérea BETA identifica ${stats.totalUnits} unidad(es) en azotea (${stats.tonnageHeadline}; ${stats.criticalCount} marcadas como prioridad de inspección). Las capacidades por huella requieren confirmación física de placa modelo/serie para emitir cotización definitiva.
          </p>
        </div>

        <div class="section-head">
          <span class="section-num">06</span>
          <span class="section-title">Cierre y trazabilidad</span>
          <span class="section-sub">Mismo perfil del inmueble · 100% trazable / 0 invenciones</span>
        </div>
        <div class="footer">
          <div>Reporte generado con HVAC Rooftop Units & Packages Locator • Somerset, NJ Edition</div>
          <div>Fuentes: ${(b.contact && b.contact.sources && b.contact.sources.length) ? b.contact.sources.join(' + ') : 'OSM (ODbL 1.0) / NJOGIS MOD-IV / USGS LiDAR'}</div>
        </div>
      </body>
      </html>
    `;

    printWindow.document.write(htmlContent);
    printWindow.document.close();
  },

  /**
   * Exporta la base de datos de prospectos en formato CSV descargable
   */
  _safeCsvCell(val) {
    let s = String(val === null || val === undefined ? '' : val);
    if (/^[\s]*[=+\-@\t\r]/.test(s)) {
      s = "'" + s;
    }
    return `"${s.replace(/"/g, '""')}"`;
  },

  exportBuildingsToCSV(buildingsList) {
    if (!buildingsList || buildingsList.length === 0) return;

    let csv = "\uFEFF" + "ID,Nombre Edificio,Categoria,Direccion,Ciudad,Estado,Codigo Postal,Telefono,Email,Sitio Web,Tomador de Decision,Cargo,Superficie Edificio (sqft),Superficie Techo (sqft),Total RTUs,Total Toneladas,Unidades Criticas,Valor Pipeline Estimado ($),Contrato PM Estimado ($),PAMS_PIN,Verificacion_Contacto,Fuentes_Licencias,Verificacion_Tier,Fuente_Telefono,Fecha_Fuente,Conflicto,Estado_Evidencia,Metodo_Capacidad,Rango_TR,Confianza_Capacidad,Estado_Capacidad,Contactos_Acercamiento\n";

    buildingsList.forEach(b => {
      const stats = this._calculateBuildingSummary(b);
      const c = b.contact || {};
      const pin = (c.parcel && c.parcel.pamsPin) || (b.parcelInfo && b.parcelInfo.pamsPin) || '';
      const cv = c.contactVerification || {};
      const fp = c.fieldProvenance || {};
      const verif = cv.badgeLabel || '';
      const licMatrix = Array.isArray(c.licenseMatrix) && c.licenseMatrix.length
        ? c.licenseMatrix.map(x => `${x.source || ''} (${x.license || ''})`).join(' | ')
        : ((c.sources && c.sources.length) ? c.sources.join(' | ') : '');
      const phoneProv = fp.phone || {};
      const webProv = fp.website || {};
      const srcPhone = phoneProv.source || (c.phone ? 'Legacy' : 'Sin fuente');
      const fechaFuente = phoneProv.fetchedAtIso || webProv.fetchedAtIso || ((c.licenseMatrix && c.licenseMatrix[0] && c.licenseMatrix[0].fetchedAtIso) || '');
      const conflictsArr = Array.isArray(c.conflictSources) ? c.conflictSources : [];
      const conflictoStr = conflictsArr.length
        ? conflictsArr.slice(0, 2).map(cf => `${cf.field}: ${cf.winner && cf.winner.value || ''} (${cf.winner && cf.winner.source || ''}) vs ${cf.alternative && cf.alternative.value || ''}`).join(' | ')
        : '';
      const statusParts = [];
      if (phoneProv.status) statusParts.push(`tel:${phoneProv.status}`);
      if (fp.email && fp.email.status) statusParts.push(`email:${fp.email.status}`);
      if (webProv.status) statusParts.push(`web:${webProv.status}`);
      const estadoEvidencia = `${statusParts.join(' · ') || cv.tier || 'unverified'} | BETA (rango estimado · verificacion en campo pendiente)`;
      const row = [
        this._safeCsvCell(b.id),
        this._safeCsvCell(b.name),
        this._safeCsvCell(b.badge),
        this._safeCsvCell(b.address),
        this._safeCsvCell(b.city),
        this._safeCsvCell(b.state),
        this._safeCsvCell(b.zip),
        this._safeCsvCell(c.phone),
        this._safeCsvCell(c.email),
        this._safeCsvCell(c.website),
        this._safeCsvCell(c.propertyManager),
        this._safeCsvCell(c.decisionMakerTitle),
        b.buildingMetrics ? b.buildingMetrics.totalSqFt : 0,
        b.buildingMetrics ? b.buildingMetrics.roofSqFt : 0,
        stats.totalUnits !== null ? stats.totalUnits : '',
        this._safeCsvCell(stats.totalTonnageExact !== null ? stats.totalTonnageExact : stats.tonnageHeadline),
        stats.criticalCount,
        this._safeCsvCell(stats.pipelineValue !== null ? stats.pipelineValue : 'Pendiente de placa'),
        this._safeCsvCell(stats.annualPm !== null ? stats.annualPm : 'Pendiente de placa'),
        this._safeCsvCell(pin),
        this._safeCsvCell(verif),
        this._safeCsvCell(licMatrix),
        this._safeCsvCell(cv.tier || 'unverified'),
        this._safeCsvCell(srcPhone),
        this._safeCsvCell(fechaFuente),
        this._safeCsvCell(conflictoStr),
        this._safeCsvCell(estadoEvidencia),
        this._safeCsvCell(stats.capacityMethod),
        this._safeCsvCell(stats.tonnageHeadline),
        stats.capacityConfidence,
        this._safeCsvCell(stats.capacityStatus),
        this._safeCsvCell((Array.isArray(c.outreachContacts) ? c.outreachContacts : []).slice(0, 12).map(x => [x.name, x.role, x.email, x.phone, x.source].filter(Boolean).join(' · ')).join(' | '))
      ];
      csv += row.join(",") + "\n";
    });

    const blob = new Blob([csv], { type: 'text/csv;charset=utf-8;' });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.setAttribute("href", url);
    link.setAttribute("download", `Somerset_HVAC_Prospects_Pipeline_${new Date().toISOString().slice(0, 10)}.csv`);
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
  },

  _unitCapInfo(u) {
    const cr = (typeof u.capacityRange === 'object' && u.capacityRange) ? u.capacityRange : (u.capacityRangeObj || null);
    const method = u.capacityMethod || (cr && cr.method) || (u.nameplateVerified ? 'N0' : ((u.dimensions && u.dimensions.lengthFt > 0 && u.dimensions.widthFt > 0) ? 'N2' : 'N4'));
    const status = u.capacityStatus || (cr && cr.status) || (method === 'N0' ? 'verified' : (method === 'N1' ? 'corroborated' : (method === 'N2' ? 'estimated' : (method === 'N3' ? 'suggested' : 'unknown'))));
    const allowMoney = (method === 'N0' || method === 'N1');
    const confidence = Number.isFinite(Number(u.capacityConfidence)) ? Number(u.capacityConfidence) : (cr && Number.isFinite(Number(cr.confidence)) ? Number(cr.confidence) : (Number.isFinite(Number(u.confidence)) && allowMoney ? Number(u.confidence) : 0));
    let minT = cr && cr.minTons != null ? Number(cr.minTons) : null;
    let maxT = cr && cr.maxTons != null ? Number(cr.maxTons) : null;
    if ((minT === null || maxT === null) && allowMoney && u.estimatedTonnage != null) {
      minT = maxT = Number(u.estimatedTonnage);
    } else if ((minT === null || maxT === null) && typeof u.capacityRange === 'string') {
      const m = u.capacityRange.match(/([\d.]+)(?:\s*[-–]\s*([\d.]+))?/);
      if (m) {
        minT = parseFloat(m[1]);
        maxT = m[2] ? parseFloat(m[2]) : minT;
      }
    }
    const rango = (minT != null && maxT != null)
      ? (minT === maxT ? `${minT} TR (${method})` : `${minT}–${maxT} TR (${method} · pend. placa)`)
      : (method === 'N3' ? 'Sin medir (proxy)' : 'Sin medir');
    return { method, status, allowMoney, confidence, minTons: minT, maxTons: maxT, rango };
  },

  /**
   * Helper de resumen estadístico trazable (solo dinero para N0/N1)
   */
  _calculateBuildingSummary(b) {
    const units = Array.isArray(b.preAuditRTUs) ? b.preAuditRTUs : [];
    if (!units.length) {
      return {
        totalUnits: null,
        totalTonnageExact: null,
        totalTonnage: 'Sin medir (proxy)',
        tonnageHeadline: 'Sin medir (proxy)',
        capacityMethod: 'N3',
        capacityStatus: 'suggested',
        capacityConfidence: 0,
        pipelineValue: null,
        pipelineValueFormatted: 'Pendiente de placa',
        annualPm: null,
        annualPmFormatted: 'Pendiente de placa',
        criticalCount: 0,
        r22Count: 0,
        r410aCount: 0
      };
    }
    let minSum = 0;
    let maxSum = 0;
    let measuredCnt = 0;
    let unmeasuredCnt = 0;
    let pipelineValue = 0;
    let annualPm = 0;
    let moneyCnt = 0;
    let criticalCount = 0;
    let r22Count = 0;
    let r410aCount = 0;
    let bestMethod = 'N4';
    let bestStatus = 'unknown';
    let confSum = 0;

    units.forEach(u => {
      const uc = this._unitCapInfo(u);
      confSum += uc.confidence || 0;
      if (uc.method === 'N0') { bestMethod = 'N0'; bestStatus = 'verified'; }
      else if (uc.method === 'N1' && bestMethod !== 'N0') { bestMethod = 'N1'; bestStatus = 'corroborated'; }
      else if (uc.method === 'N2' && !['N0', 'N1'].includes(bestMethod)) { bestMethod = 'N2'; bestStatus = 'estimated'; }
      if (uc.minTons != null && uc.maxTons != null) {
        minSum += uc.minTons;
        maxSum += uc.maxTons;
        measuredCnt++;
      }
      if (!uc.allowMoney) unmeasuredCnt++;
      if (uc.allowMoney && u.estReplacementCost != null) {
        pipelineValue += Number(u.estReplacementCost) || 0;
        annualPm += Number(u.annualPmValue) || 0;
        moneyCnt++;
      }
      const tier = String(u.conditionTier || "");
      const refg = String(u.refrigerant || "");
      if (tier.includes("Tier 4") || u.replacementUrgency === "Inmediata") criticalCount++;
      if (refg.includes("R-22")) r22Count++;
      if (refg.includes("R-410A")) r410aCount++;
    });

    const allN0N1 = unmeasuredCnt === 0 && measuredCnt === units.length;
    const tonnageHeadline = measuredCnt === 0
      ? 'Sin medir · pendiente de placa'
      : (allN0N1
        ? (minSum === maxSum ? `${Math.round(minSum * 10) / 10} TR` : `${Math.round(minSum * 10) / 10}–${Math.round(maxSum * 10) / 10} TR`)
        : `≥${Math.round(minSum * 10) / 10}–${Math.round(maxSum * 10) / 10} TR (${unmeasuredCnt} pend. placa)`);

    return {
      totalUnits: units.length,
      totalTonnageExact: allN0N1 ? Math.round(minSum * 10) / 10 : null,
      totalTonnage: tonnageHeadline,
      tonnageHeadline,
      capacityMethod: bestMethod,
      capacityStatus: bestStatus,
      capacityConfidence: Math.round(confSum / units.length),
      pipelineValue: moneyCnt > 0 ? Math.round(pipelineValue) : null,
      pipelineValueFormatted: moneyCnt > 0 ? `$${Math.round(pipelineValue).toLocaleString()}` : 'Pendiente de placa',
      annualPm: moneyCnt > 0 ? Math.round(annualPm) : null,
      annualPmFormatted: moneyCnt > 0 ? `$${Math.round(annualPm).toLocaleString()}/año` : 'Pendiente de placa',
      criticalCount,
      r22Count,
      r410aCount
    };
  }
};

// Exportar globalmente
if (typeof window !== "undefined") {
  window.HVACLeadExporter = HVACLeadExporter;
}
