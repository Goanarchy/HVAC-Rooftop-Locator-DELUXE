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
        evidenceSnapshot: building.evidenceSnapshot || null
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
        <div class="stat-banner">
          <div class="stat-item">
            <div class="stat-num">${stats.totalUnits}</div>
            <div class="stat-desc">RTUs en Azotea</div>
          </div>
          <div class="stat-item">
            <div class="stat-num">${stats.totalTonnage} TR</div>
            <div class="stat-desc">Capacidad Total</div>
          </div>
          <div class="stat-item">
            <div class="stat-num" style="color: #059669;">$${stats.pipelineValueFormatted}</div>
            <div class="stat-desc">Valor Reemplazo Llave en Mano</div>
          </div>
          <div class="stat-item">
            <div class="stat-num" style="color: #2563eb;">$${stats.annualPmFormatted}/año</div>
            <div class="stat-desc">Contrato Mantenimiento PM</div>
          </div>
        </div>

        <!-- Datos del Cliente y Ficha de Contacto -->
        <div class="grid-2">
          <div class="card">
            <div class="card-title">Datos del Inmueble & Propietario</div>
            <div class="info-row"><span class="info-label">Edificio:</span><span class="info-val">${b.name}</span></div>
            <div class="info-row"><span class="info-label">Dirección:</span><span class="info-val">${b.address}, ${b.city}, ${b.state} ${b.zip}</span></div>
            <div class="info-row"><span class="info-label">Giro / Actividad:</span><span class="info-val">${b.industry}</span></div>
            <div class="info-row"><span class="info-label">Superficie Total:</span><span class="info-val">${b.buildingMetrics.totalSqFt.toLocaleString()} sq ft</span></div>
            <div class="info-row"><span class="info-label">Superficie Techo:</span><span class="info-val">${b.buildingMetrics.roofSqFt.toLocaleString()} sq ft</span></div>
            <div class="info-row"><span class="info-label">Membrana Cubierta:</span><span class="info-val">${b.buildingMetrics.roofMembrane}</span></div>
          </div>

          <div class="card">
            <div class="card-title">Contacto de Decisión Comercial</div>
            <div class="info-row"><span class="info-label">Tomador de Decisión:</span><span class="info-val">${b.contact.propertyManager}</span></div>
            <div class="info-row"><span class="info-label">Cargo:</span><span class="info-val">${b.contact.decisionMakerTitle}</span></div>
            <div class="info-row"><span class="info-label">Teléfono Directo:</span><span class="info-val">${b.contact.phone}</span></div>
            <div class="info-row"><span class="info-label">Línea Secundaria:</span><span class="info-val">${b.contact.altPhone}</span></div>
            <div class="info-row"><span class="info-label">Correo Electrónico:</span><span class="info-val">${b.contact.email}</span></div>
            <div class="info-row"><span class="info-label">Sitio Web:</span><span class="info-val">${b.contact.website}</span></div>
          </div>
        </div>

        <!-- Alerta Regulatoria EPA AIM Act -->
        <div class="alert-box">
          <strong>⚠️ Alerta de Transición Regulatoria EPA AIM Act (2025-2026):</strong><br>
          Este inmueble posee <strong>${stats.r22Count} unidades con gas R-22</strong> (producción virgen prohibida) y 
          <strong>${stats.r410aCount} unidades con gas R-410A</strong> que entran en la reducción obligatoria del 70% de producción para 2029. 
          Cualquier fuga en serpentines o compresores implicará sobrecostos severos de reparación, haciendo urgente la sustitución proactiva a refrigerantes A2L (R-454B / R-32).
        </div>

        <!-- Inventario de RTUs Detectadas -->
        <div style="font-weight: 700; font-size: 13px; color: #0f172a; margin-bottom: 8px;">Inventario Fotogramétrico de Unidades en Techo</div>
        <table>
          <thead>
            <tr>
              <th>ID</th>
              <th>Zona / Servicio</th>
              <th>Marca y Serie</th>
              <th>Capacidad</th>
              <th>Ventiladores</th>
              <th>Refrigerante</th>
              <th>Edad / Estado</th>
              <th>Costo Reemplazo</th>
            </tr>
          </thead>
          <tbody>
            ${b.preAuditRTUs.map(u => `
              <tr>
                <td><strong>${u.id}</strong></td>
                <td>${u.label}</td>
                <td>${u.brand} ${u.modelSeries}</td>
                <td><strong>${u.capacityRange || `${u.estimatedTonnage} TR`}</strong></td>
                <td>${u.fanCount} (${u.fanLayout})</td>
                <td>${u.refrigerant}</td>
                <td>
                  <span class="badge ${(u.conditionTier || '').includes('Tier 4') ? 'badge-critical' : ((u.conditionTier || '').includes('Tier 3') ? 'badge-aged' : 'badge-ok')}">
                    ${u.ageRangeEst || (u.ageYears != null ? `${u.ageYears} años` : 'Est. pendiente')} • ${(u.conditionTier || '').split(':')[0]}
                  </span>
                </td>
                <td>$${(u.estReplacementCost || 0).toLocaleString()}</td>
              </tr>
            `).join('')}
          </tbody>
        </table>

        <!-- Argumentario de Venta Ganador -->
        <div class="pitch-box">
          <div style="font-weight: 700; color: #166534; font-size: 12px; margin-bottom: 6px;">💡 Argumentario Estratégico de Oferta para ${b.contact.propertyManager}:</div>
          <p style="margin: 0; color: #14532d; font-size: 11.5px;">
            "Estimado ${b.contact.propertyManager}, a través de nuestra auditoría fotogramétrica de azoteas hemos identificado que ${stats.criticalCount} de sus unidades han superado los 15 años de servicio con signos visibles de corrosión y parches asfálticos en los bordillos. 
            Nuestra propuesta de sustitución modular llave en mano permite instalar unidades de alta eficiencia estacional directamente sobre sus bordillos existentes en fin de semana (sin interrumpir operaciones), permitiendo un <strong>ahorro energético estimado de más de $18,000 USD anuales</strong> y una <strong>deducción fiscal inmediata del 100% bajo la Sección 179 del IRS</strong> en el año en curso."
          </p>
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

    let csv = "\uFEFF" + "ID,Nombre Edificio,Categoria,Direccion,Ciudad,Estado,Codigo Postal,Telefono,Email,Sitio Web,Tomador de Decision,Cargo,Superficie Edificio (sqft),Superficie Techo (sqft),Total RTUs,Total Toneladas,Unidades Criticas,Valor Pipeline Estimado ($),Contrato PM Estimado ($),PAMS_PIN,Verificacion_Contacto,Fuentes_Licencias,Verificacion_Tier,Fuente_Telefono,Fecha_Fuente,Conflicto,Estado_Evidencia\n";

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
        stats.totalUnits,
        stats.totalTonnage,
        stats.criticalCount,
        stats.pipelineValue,
        stats.annualPm,
        this._safeCsvCell(pin),
        this._safeCsvCell(verif),
        this._safeCsvCell(licMatrix),
        this._safeCsvCell(cv.tier || 'unverified'),
        this._safeCsvCell(srcPhone),
        this._safeCsvCell(fechaFuente),
        this._safeCsvCell(conflictoStr),
        this._safeCsvCell(estadoEvidencia)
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

  /**
   * Helper de resumen estadístico de un inmueble
   */
  _calculateBuildingSummary(b) {
    let totalUnits = b.preAuditRTUs.length;
    let totalTonnage = 0;
    let pipelineValue = 0;
    let annualPm = 0;
    let criticalCount = 0;
    let r22Count = 0;
    let r410aCount = 0;

    b.preAuditRTUs.forEach(u => {
      totalTonnage += (u.estimatedTonnage || 0);
      pipelineValue += (u.estReplacementCost || 0);
      annualPm += (u.annualPmValue || 0);
      const tier = String(u.conditionTier || "");
      const refg = String(u.refrigerant || "");
      if (tier.includes("Tier 4") || u.replacementUrgency === "Inmediata") criticalCount++;
      if (refg.includes("R-22")) r22Count++;
      if (refg.includes("R-410A")) r410aCount++;
    });

    return {
      totalUnits,
      totalTonnage: Math.round(totalTonnage),
      pipelineValue: Math.round(pipelineValue),
      pipelineValueFormatted: Math.round(pipelineValue).toLocaleString(),
      annualPm: Math.round(annualPm),
      annualPmFormatted: Math.round(annualPm).toLocaleString(),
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
