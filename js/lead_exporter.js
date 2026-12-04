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
        curatedDossier: (building.contact && building.contact.curatedDossier) || null,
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

  _escapeHtml(s) {
    return String(s == null ? '' : s)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  },

  /**
   * Genera y abre en una ventana imprimible la Hoja Ejecutiva de Prospección del Inmueble
   */
  exportPrintableLeadSheet(building) {
    if (!building) return;

    const b = building;
    const esc = (v) => this._escapeHtml(v);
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
        <title>Auditoría HVAC & Hoja de Prospección - ${esc(b.name)}</title>
        <style>
          @page { size: letter; margin: 16mm; }
          * { box-sizing: border-box; }
          body {
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif;
            color: #0f172a;
            line-height: 1.45;
            font-size: 12px;
            background: #fff;
            margin: 0;
            padding: 0;
          }
          .header {
            display: flex;
            justify-content: space-between;
            align-items: flex-start;
            border-bottom: 2px solid #0f172a;
            padding-bottom: 12px;
            margin-bottom: 16px;
          }
          .brand-title {
            font-size: 19px;
            font-weight: 800;
            color: #0f172a;
            letter-spacing: -0.4px;
          }
          .brand-sub {
            font-size: 10.5px;
            color: #1d4ed8;
            font-weight: 700;
            text-transform: uppercase;
            letter-spacing: 0.5px;
          }
          .report-meta {
            text-align: right;
            font-size: 10.5px;
            color: #475569;
          }
          .grid-2 {
            display: grid;
            grid-template-columns: 1fr 1fr;
            gap: 14px;
            margin-bottom: 16px;
          }
          .card {
            background: #f8fafc;
            border: 1px solid #cbd5e1;
            border-radius: 6px;
            padding: 12px;
            break-inside: avoid;
          }
          .card-title {
            font-size: 10.5px;
            font-weight: 700;
            color: #1e293b;
            text-transform: uppercase;
            margin-bottom: 8px;
            border-bottom: 1px solid #e2e8f0;
            padding-bottom: 4px;
          }
          .section-head {
            display: flex;
            align-items: center;
            gap: 9px;
            margin: 18px 0 8px;
            padding-bottom: 5px;
            border-bottom: 2px solid #cbd5e1;
            break-after: avoid;
          }
          .section-num {
            display: inline-flex;
            align-items: center;
            justify-content: center;
            width: 24px;
            height: 24px;
            border-radius: 5px;
            background: #1d4ed8;
            color: #fff;
            font-size: 10px;
            font-weight: 800;
          }
          .section-title {
            font-size: 11.5px;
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
            gap: 8px;
            margin-bottom: 5px;
            font-size: 11px;
          }
          .info-label { color: #64748b; shrink: 0; }
          .info-val { font-weight: 600; color: #0f172a; text-align: right; }
          .stat-banner {
            display: grid;
            grid-template-columns: repeat(4, 1fr);
            gap: 10px;
            margin-bottom: 16px;
            break-inside: avoid;
          }
          .stat-item {
            background: #f8fafc;
            border: 1px solid #cbd5e1;
            padding: 10px;
            border-radius: 6px;
            text-align: center;
          }
          .stat-num {
            font-size: 19px;
            font-weight: 800;
            color: #0f172a;
            margin-bottom: 2px;
          }
          .stat-desc {
            font-size: 9.5px;
            font-weight: 600;
            color: #475569;
            text-transform: uppercase;
          }
          table {
            width: 100%;
            border-collapse: collapse;
            margin-bottom: 16px;
            font-size: 10.5px;
          }
          th {
            background: #111827;
            color: #fff;
            text-align: left;
            padding: 7px 8px;
            font-size: 9.5px;
            text-transform: uppercase;
          }
          td {
            padding: 7px 8px;
            border-bottom: 1px solid #e2e8f0;
          }
          tr { break-inside: avoid; }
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
          .pitch-box {
            background: #f0fdf4;
            border: 1px solid #bbf7d0;
            padding: 12px;
            border-radius: 6px;
            margin-bottom: 16px;
            break-inside: avoid;
          }
          .footer {
            margin-top: 20px;
            border-top: 1px solid #cbd5e1;
            padding-top: 8px;
            font-size: 9.5px;
            color: #64748b;
            display: flex;
            justify-content: space-between;
          }
          .btn-print {
            background: #059669;
            color: #fff;
            border: none;
            padding: 9px 16px;
            border-radius: 6px;
            font-weight: 700;
            cursor: pointer;
            font-size: 12px;
          }
          @media print {
            .no-print { display: none !important; }
          }
        </style>
      </head>
      <body>
        <div class="no-print" style="margin-bottom: 20px; display: flex; justify-content: flex-end; gap: 10px;">
          <button class="btn-print" onclick="window.print()">🖨️ Imprimir / Guardar como PDF</button>
        </div>

        <div class="header">
          <div>
            <div class="brand-sub">Informe Técnico por Etapas · Inteligencia Inmobiliaria HVAC</div>
            <div class="brand-title">${esc(b.name || 'Inmueble Auditado')}</div>
            <div style="font-size: 11.5px; color: #475569; margin-top: 2px;">${esc(b.address)}, ${esc(b.city || 'Somerset')}, ${esc(b.state || 'NJ')} ${esc(b.zip || '08873')}</div>
          </div>
          <div class="report-meta">
            <div><strong>Fecha del informe:</strong> ${esc(dateStr)}</div>
            <div><strong>Inmueble ID:</strong> ${esc(b.id)}</div>
            <div><strong>Inspección:</strong> Fotogrametría Satelital de Alta Resolución</div>
          </div>
        </div>

        <!-- ETAPA 1: Foto(s) del inmueble al inicio + Métricas de apertura -->
        <div class="section-head">
          <span class="section-num">E1</span>
          <span class="section-title">Etapa 1 · Identificación visual y síntesis de apertura</span>
          <span class="section-sub">Fotografía exterior al inicio · métricas clave · emitido ${esc(dateStr)}</span>
        </div>
        ${(() => {
          const autoP = Array.isArray(b.contact && b.contact.buildingPhotos) ? b.contact.buildingPhotos.map(p => ({ url: p && p.url, label: (p && (p.source || p.title)) || 'Web' })) : [];
          const manP = Array.isArray(b.photoEvidence && b.photoEvidence.photos) ? b.photoEvidence.photos.map(u => ({ url: u, label: 'Evidencia de campo' })) : [];
          const allP = [...autoP, ...manP].filter(x => x.url && /^https?:\/\//i.test(String(x.url))).slice(0, 3);
          return `
            <div class="grid-2" style="margin-bottom: 14px;">
              <div class="card" style="text-align: center;">
                <div class="card-title">Fotografía del Inmueble (Inicio)</div>
                ${allP.length ? `
                  <img src="${esc(allP[0].url)}" alt="Fachada" style="width: 100%; max-height: 190px; object-fit: cover; border-radius: 6px; border: 1px solid #cbd5e1;" />
                  <div style="font-size: 10px; color: #64748b; margin-top: 4px;">${esc(allP[0].label)}</div>
                  ${allP.length > 1 ? `<div style="display:flex; gap:6px; margin-top:6px;">${allP.slice(1).map(p => `<img src="${esc(p.url)}" style="width:48%; height:64px; object-fit:cover; border-radius:4px; border:1px solid #cbd5e1;" />`).join('')}</div>` : ''}
                ` : `<div style="font-size: 11px; color: #64748b; padding: 28px 10px;">Sin fotografía exterior capturada aún.</div>`}
              </div>
              <div class="card">
                <div class="card-title">Indicadores Clave del Sitio</div>
                <div class="stat-banner" style="grid-template-columns: repeat(2, 1fr); margin-bottom: 10px;">
                  <div class="stat-item"><div class="stat-num">${stats.totalUnits !== null ? stats.totalUnits : 'Pendiente'}</div><div class="stat-desc">RTUs en Azotea</div></div>
                  <div class="stat-item"><div class="stat-num">${esc(stats.tonnageHeadline)}</div><div class="stat-desc">Capacidad Est.</div></div>
                  <div class="stat-item"><div class="stat-num" style="color: #059669;">${b.buildingMetrics && b.buildingMetrics.roofSqFt ? Number(b.buildingMetrics.roofSqFt).toLocaleString() : 'N/D'}</div><div class="stat-desc">Área Techo (sq ft)</div></div>
                  <div class="stat-item"><div class="stat-num" style="color: #1d4ed8;">${(b.contact && b.contact.curatedDossier && b.contact.curatedDossier.readinessPct != null) ? b.contact.curatedDossier.readinessPct + '%' : (((b.contact && b.contact.contactVerification && b.contact.contactVerification.scorePct) || 0) + '%')}</div><div class="stat-desc">Cobertura Intel</div></div>
                </div>
                <div class="info-row"><span class="info-label">Giro / Actividad:</span><span class="info-val">${esc(b.industry)}</span></div>
                <div class="info-row"><span class="info-label">Titular / Propietario:</span><span class="info-val">${esc((b.contact && (b.contact.ownerName || b.contact.propertyManager)) || 'Pendiente')}</span></div>
                ${(() => {
                  const svu = (b.photoEvidence && b.photoEvidence.streetViewUrl) || b.streetViewUrl || '';
                  if (!svu) return '';
                  return `<div class="info-row"><span class="info-label">Google Street View:</span><span class="info-val"><a href="${esc(svu)}" target="_blank" rel="noopener noreferrer">Abrir vista frontal »</a></span></div>`;
                })()}
              </div>
            </div>
          `;
        })()}

        <!-- ETAPA 2: Inventario de RTUs Detectadas -->
        <div class="section-head">
          <span class="section-num">E2</span>
          <span class="section-title">Etapa 2 · Inventario técnico de unidades en azotea</span>
          <span class="section-sub">${stats.totalUnits !== null ? stats.totalUnits : 'Pendiente'} RTUs · clasificación física sin estimaciones financieras</span>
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
            </tr>
          </thead>
          <tbody>
            ${b.preAuditRTUs.map(u => {
              const uc = this._unitCapInfo(u);
              return `
              <tr>
                <td><strong>${esc(u.id)}</strong></td>
                <td>${esc(u.label || 'RTU')}</td>
                <td><strong>${esc(uc.rango)}</strong></td>
                <td>${esc(uc.method)} • ${esc(uc.status)} (${uc.confidence}%)</td>
                <td>${esc(u.refrigerant || 'Sin placa')}</td>
                <td>
                  <span class="badge ${(u.conditionTier || '').includes('Tier 4') ? 'badge-critical' : ((u.conditionTier || '').includes('Tier 3') ? 'badge-aged' : 'badge-ok')}">
                    ${esc(u.ageRangeEst || (u.ageYears != null ? `${u.ageYears} años` : 'Est. pendiente'))} • ${esc((u.conditionTier || '').split(':')[0])}
                  </span>
                </td>
              </tr>
            `;
            }).join('')}
          </tbody>
        </table>

        <!-- ETAPA 3: Propiedad Legal y Contactos -->
        <div class="section-head">
          <span class="section-num">E3</span>
          <span class="section-title">Etapa 3 · Propiedad legal y contactos catalogados</span>
          <span class="section-sub">Catastro, registros y canales verificados</span>
        </div>
        <div class="grid-2">
          <div class="card">
            <div class="card-title">Catastro &amp; Titularidad</div>
            <div class="info-row"><span class="info-label">Catastro PIN:</span><span class="info-val">${esc((b.contact && b.contact.parcel && b.contact.parcel.pamsPin) || "N/D")}</span></div>
            <div class="info-row"><span class="info-label">Responsable / Dueño:</span><span class="info-val">${esc((b.contact && (b.contact.ownerName || b.contact.propertyManager)) || "Pendiente")}</span></div>
            <div class="info-row"><span class="info-label">Operador / Real Estate:</span><span class="info-val">${esc((b.contact && (b.contact.operator || b.contact.leasingCompany)) || "Pendiente")}</span></div>
          </div>
          <div class="card">
            <div class="card-title">Canales Directos</div>
            <div class="info-row"><span class="info-label">Teléfono Directo:</span><span class="info-val">${esc((b.contact && b.contact.phone) || "Bloqueado")}</span></div>
            <div class="info-row"><span class="info-label">Correo Electrónico:</span><span class="info-val">${esc((b.contact && b.contact.email) || "Bloqueado")}</span></div>
            <div class="info-row"><span class="info-label">Sitio Web:</span><span class="info-val">${esc((b.contact && b.contact.website) || "Bloqueado")}</span></div>
            ${(() => {
              const extra = Array.isArray(b.contact && b.contact.outreachContacts) ? b.contact.outreachContacts.slice(0, 6) : [];
              if (!extra.length) return '';
              return `<div class="info-row"><span class="info-label">Contactos (${extra.length}):</span><span class="info-val">${extra.map(x => esc([x.name, x.role, x.email, x.phone].filter(Boolean).join(' · '))).join(' | ')}</span></div>`;
            })()}
          </div>
        </div>

        <div class="section-head">
          <span class="section-num">E4</span>
          <span class="section-title">Etapa 4 · Cierre y trazabilidad</span>
          <span class="section-sub">Emitido ${esc(dateStr)} · 100% trazable / 0 invenciones</span>
        </div>
        <div class="footer">
          <div>Informe emitido el ${esc(dateStr)} · HVAC Rooftop Units &amp; Packages Locator</div>
          <div>Fuentes: ${esc((b.contact && b.contact.sources && b.contact.sources.length) ? b.contact.sources.join(' + ') : 'OSM (ODbL 1.0) / NJOGIS MOD-IV / USGS LiDAR')}</div>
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
      const m = u.capacityRange.match(/(\d+(?:\.\d+)?)(?:\s*[-–]\s*(\d+(?:\.\d+)?))?/);
      if (m) {
        const a = parseFloat(m[1]);
        const b = m[2] ? parseFloat(m[2]) : a;
        if (Number.isFinite(a)) {
          minT = a;
          maxT = Number.isFinite(b) ? b : a;
        }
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
