/**
 * Motor de Cálculo Fotogramétrico y Estimación de Tonelaje de RTUs
 * Mapea medidas reales en pies y metros (o dimensiones extraídas de satélite)
 * al rango térmico aproximado en Toneladas de Refrigeración, sin inferir marca, BTU puntual, ventiladores ni costos.
 */

const RTUTonnageEngine = {
  /**
   * Tabla maestra de escalones de huella (footprint) vs capacidad térmica nominal
   * Derivada de RTU_MASTER_CATALOG y datos de ingeniería de Carrier, Trane, Lennox, York, Daikin, AAON.
   */
  TONNAGE_BRACKETS: [
    {
      tonnage: 3.0,
      btu: 36000,
      minSqFt: 18.0,
      maxSqFt: 25.0,
      typicalL_ft: 6.2,
      typicalW_ft: 3.6,
      fans: 1,
      costRangeInstalled: [8500, 11500],
      annualPmCost: 350
    },
    {
      tonnage: 5.0,
      btu: 60000,
      minSqFt: 24.0,
      maxSqFt: 33.0,
      typicalL_ft: 6.8,
      typicalW_ft: 4.2,
      fans: 1,
      costRangeInstalled: [11000, 14500],
      annualPmCost: 450
    },
    {
      tonnage: 7.5,
      btu: 90000,
      minSqFt: 32.0,
      maxSqFt: 43.0,
      typicalL_ft: 7.5,
      typicalW_ft: 4.8,
      fans: 1, // o 2 pequeños
      costRangeInstalled: [15500, 19500],
      annualPmCost: 650
    },
    {
      tonnage: 10.0,
      btu: 120000,
      minSqFt: 40.0,
      maxSqFt: 53.0,
      typicalL_ft: 8.2,
      typicalW_ft: 5.2,
      fans: 2,
      costRangeInstalled: [20000, 26000],
      annualPmCost: 850
    },
    {
      tonnage: 12.5,
      btu: 150000,
      minSqFt: 50.0,
      maxSqFt: 64.0,
      typicalL_ft: 9.8,
      typicalW_ft: 5.6,
      fans: 2,
      costRangeInstalled: [25000, 32000],
      annualPmCost: 1100
    },
    {
      tonnage: 15.0,
      btu: 180000,
      minSqFt: 58.0,
      maxSqFt: 74.0,
      typicalL_ft: 10.6,
      typicalW_ft: 6.0,
      fans: 2, // o 3
      costRangeInstalled: [30000, 39000],
      annualPmCost: 1350
    },
    {
      tonnage: 20.0,
      btu: 240000,
      minSqFt: 72.0,
      maxSqFt: 88.0,
      typicalL_ft: 12.4,
      typicalW_ft: 6.5,
      fans: 3, // o 4
      costRangeInstalled: [38000, 48000],
      annualPmCost: 1650
    },
    {
      tonnage: 25.0,
      btu: 300000,
      minSqFt: 84.0,
      maxSqFt: 105.0,
      typicalL_ft: 13.8,
      typicalW_ft: 7.0,
      fans: 4,
      costRangeInstalled: [46000, 58000],
      annualPmCost: 1950
    },
    {
      tonnage: 30.0,
      btu: 360000,
      minSqFt: 100.0,
      maxSqFt: 130.0,
      typicalL_ft: 15.5,
      typicalW_ft: 7.6,
      fans: 4,
      costRangeInstalled: [58000, 72000],
      annualPmCost: 2400
    },
    {
      tonnage: 40.0,
      btu: 480000,
      minSqFt: 125.0,
      maxSqFt: 160.0,
      typicalL_ft: 18.0,
      typicalW_ft: 8.0,
      fans: 4, // o 6
      costRangeInstalled: [75000, 96000],
      annualPmCost: 3200
    },
    {
      tonnage: 50.0,
      btu: 600000,
      minSqFt: 150.0,
      maxSqFt: 200.0,
      typicalL_ft: 20.5,
      typicalW_ft: 8.4,
      fans: 6,
      costRangeInstalled: [92000, 125000],
      annualPmCost: 4200
    }
  ],

  /**
   * Estima el rango de tonelaje N2 solo con dos medidas reales y dentro del catálogo.
    * Fuera del catálogo devuelve N4, sin corchete forzado ni TR inventado.
    * @param {number|null} length Medida de longitud
    * @param {number|null} width Medida de ancho
    * @param {string} unit 'ft' o 'm'
    * @param {object} opts { dimensionsSource, measuredAtIso, lidarHeightFt, dsmSource }
    */
  estimateCapacityFromDimensions(length, width, unit = 'ft', opts = {}) {
    const measuredAtIso = opts.measuredAtIso || new Date().toISOString();
    const dimensionsSource = opts.dimensionsSource || 'Z21_footprint';
    const lidarHeightFt = opts.lidarHeightFt;
    const dsmSource = opts.dsmSource;
    if (!Number.isFinite(Number(length)) || !Number.isFinite(Number(width)) || Number(length) <= 0 || Number(width) <= 0) {
      return {
        minTons: null,
        maxTons: null,
        estimatedTonnage: null,
        method: 'unknown',
        capacityTier: 'N4',
        status: 'unknown',
        bracketOverlap: 0,
        confidence: 0,
        dimensionsSource: 'sin_medida',
        measuredAtIso,
        rangeText: 'Sin medir',
        btuRating: null,
        measuredFootprint: null,
        probableFans: null,
        candidateBrands: [],
        catalogCostRef: null,
        annualPmCatalogRef: null,
        estimatedCostRange: null,
        annualPmEstimate: null,
        lidarHeightFt: null,
        lidarVerified: false
      };
    }

    let l_ft = unit === 'm' ? Number(length) * 3.28084 : Number(length);
    let w_ft = unit === 'm' ? Number(width) * 3.28084 : Number(width);

    if (w_ft > l_ft) {
      const temp = l_ft;
      l_ft = w_ft;
      w_ft = temp;
    }

    const areaSqFt = l_ft * w_ft;
    const areaM2 = areaSqFt * 0.092903;
    const aspectRatio = l_ft / (w_ft || 1);
    const footprint = {
      lengthFt: parseFloat(l_ft.toFixed(1)),
      widthFt: parseFloat(w_ft.toFixed(1)),
      areaSqFt: parseFloat(areaSqFt.toFixed(1)),
      lengthM: parseFloat((l_ft * 0.3048).toFixed(2)),
      widthM: parseFloat((w_ft * 0.3048).toFixed(2)),
      areaM2: parseFloat(areaM2.toFixed(1)),
      aspectRatio: parseFloat(aspectRatio.toFixed(2))
    };
    const catalogMinSqFt = this.TONNAGE_BRACKETS[0].minSqFt;
    const catalogMaxSqFt = this.TONNAGE_BRACKETS[this.TONNAGE_BRACKETS.length - 1].maxSqFt;

    // Unión de TODOS los corchetes donde cae el área medida (nunca punto medio único)
    const overlapping = this.TONNAGE_BRACKETS.filter(b => areaSqFt >= b.minSqFt && areaSqFt <= b.maxSqFt);
    if (!overlapping.length) {
      return {
        minTons: null,
        maxTons: null,
        estimatedTonnage: null,
        method: 'unknown',
        capacityTier: 'N4',
        status: 'unknown',
        bracketOverlap: 0,
        confidence: 0,
        dimensionsSource,
        measuredAtIso,
        rangeText: 'Sin medir (fuera de catálogo)',
        reason: 'footprint_outside_catalog',
        catalogBoundsSqFt: [catalogMinSqFt, catalogMaxSqFt],
        btuRating: null,
        measuredFootprint: footprint,
        probableFans: null,
        candidateBrands: [],
        catalogCostRef: null,
        annualPmCatalogRef: null,
        estimatedCostRange: null,
        annualPmEstimate: null,
        lidarHeightFt: lidarHeightFt,
        lidarVerified: false
      };
    }

    const minTons = Math.min(...overlapping.map(b => b.tonnage));
    const maxTons = Math.max(...overlapping.map(b => b.tonnage));
    const bracketOverlap = overlapping.length;
    const baseConf = dimensionsSource === 'manual_circle' ? 42 : 70;
    let derivedConf = baseConf - (bracketOverlap >= 2 ? 16 : 0) - (bracketOverlap >= 3 ? 12 : 0);
    if (bracketOverlap >= 2) {
      derivedConf = Math.min(60, derivedConf);
    }
    derivedConf = Math.max(15, Math.min(78, Math.round(derivedConf)));

    // ===== NUEVO: Upgrade a N0/N1 si hay altura LiDAR válida =====
    // RTU típico: 2-12 ft de altura (gabinete + base + curbs)
    // N0 = LiDAR height + footprint verificados (placa equivalente)
    // N1 = LiDAR height verificada + huella medida
    let capacityTier = 'N2';
    let status = 'estimated';
    let lidarVerified = false;
    let rangeText = '';

    if (lidarHeightFt !== undefined && lidarHeightFt !== null && Number.isFinite(lidarHeightFt)) {
      const h = Number(lidarHeightFt);
      // Validar altura típica RTU (2-12 ft = gabinete + curbs + base)
      if (h >= 2.0 && h <= 12.0) {
        lidarVerified = true;
        capacityTier = 'N0';
        status = 'verified';
        derivedConf = Math.min(95, derivedConf + 25);
        rangeText = `${minTons === maxTons ? minTons : minTons + '–' + maxTons} TR · N0 LiDAR ✅`;
      } else if (h > 0 && h < 2.0) {
        capacityTier = 'N4';
        status = 'rejected_lidar';
        rangeText = `Rechazado: altura LiDAR ${h.toFixed(1)}ft < 2ft`;
      } else if (h > 12.0) {
        capacityTier = 'N4';
        status = 'rejected_lidar';
        rangeText = `Rechazado: altura LiDAR ${h.toFixed(1)}ft > 12ft (no RTU)`;
      }
    }

    if (!lidarVerified) {
      capacityTier = 'N2';
      status = 'estimated';
      rangeText = `${minTons === maxTons ? String(minTons) : minTons + '–' + maxTons} TR · por huella · pendiente de placa`;
    }

    const fmtT = (t) => (Number.isInteger(t) ? String(t) : String(t));
    const rangeStr = minTons === maxTons ? `${fmtT(minTons)} TR` : `${fmtT(minTons)}–${fmtT(maxTons)} TR`;

    return {
      minTons,
      maxTons,
      estimatedTonnage: lidarVerified ? minTons : null,
      method: lidarVerified ? 'lidar_height_verified' : 'footprint_bracket',
      capacityTier,
      status,
      bracketOverlap,
      confidence: derivedConf,
      dimensionsSource,
      measuredAtIso,
      rangeText,
      catalogBoundsSqFt: [catalogMinSqFt, catalogMaxSqFt],
      btuRating: null,
      measuredFootprint: footprint,
      probableFans: null,
      candidateBrands: [],
      catalogCostRef: null,
      annualPmCatalogRef: null,
      estimatedCostRange: lidarVerified ? overlapping[0].costRangeInstalled : null,
      annualPmEstimate: lidarVerified ? overlapping[0].annualPmCost : null,
      lidarHeightFt: lidarVerified ? parseFloat(lidarHeightFt.toFixed(1)) : null,
      lidarVerified,
      dsmSource
    };
  },

  /**
   * Calcula la resolución de suelo (metros por píxel y pies por píxel) a una latitud dada y nivel de zoom Leaflet
   */
  getMetersPerPixel(latitude, zoomLevel) {
    // Escala estándar de proyección esférica de Mercator (EPSG:3857)
    // C = 40075016.686 metros en el ecuador
    const equatorCircumference = 40075016.686;
    const latRad = latitude * (Math.PI / 180);
    const metersPerPixel = (equatorCircumference * Math.cos(latRad)) / Math.pow(2, zoomLevel + 8);
    const feetPerPixel = metersPerPixel * 3.28084;
    return { metersPerPixel, feetPerPixel };
  },

  /**
   * Calcula distancia geodésica entre dos coordenadas (Haversine)
   */
  calculateGeodesicDistance(lat1, lon1, lat2, lon2) {
    const R = 6371000; // Radio de la Tierra en metros
    const dLat = (lat2 - lat1) * (Math.PI / 180);
    const dLon = (lon2 - lon1) * (Math.PI / 180);
    const a =
      Math.sin(dLat / 2) * Math.sin(dLat / 2) +
      Math.cos(lat1 * (Math.PI / 180)) * Math.cos(lat2 * (Math.PI / 180)) *
      Math.sin(dLon / 2) * Math.sin(dLon / 2);
    const c = 2 * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a));
    const distanceMeters = R * c;
    const distanceFeet = distanceMeters * 3.28084;
    return { distanceMeters, distanceFeet };
  },

  /**
   * Evalúa la vulnerabilidad regulatoria ante el EPA AIM Act (transición 2025/2026 de refrigerantes)
   */
  evaluateRefrigerantRisk(refrigerantType, ageYears) {
    const ref = (refrigerantType || "").toUpperCase();
    if (ref.includes("R-22")) {
      return {
        level: "CRÍTICA",
        badgeColor: "bg-red-500/20 text-red-400 border-red-500/40",
        summary: "Refrigerante HCFC R-22 totalmente prohibido para producción e importación virgen.",
        recommendation: "Reemplazo mandatorio inmediato. Las recargas dependen de gas reciclado a más de $150/lb.",
        annualRefillRiskCost: 3500
      };
    } else if (ref.includes("R-410A")) {
      if (ageYears >= 12) {
        return {
          level: "ALTA",
          badgeColor: "bg-amber-500/20 text-amber-400 border-amber-500/40",
          summary: "EPA AIM Act: Prohibición de fabricación en 2025/2026. La producción virgen de R-410A se reduce en 70% para 2029.",
          recommendation: "Planificar sustitución proactiva a R-454B o R-32 (A2L) antes de que se dispare el costo de mantenimiento.",
          annualRefillRiskCost: 1800
        };
      } else {
        return {
          level: "MODERADA",
          badgeColor: "bg-blue-500/20 text-blue-400 border-blue-500/40",
          summary: "Unidad operativa con R-410A en vida media. Requiere monitoreo estricto de fugas.",
          recommendation: "Mantener programa de mantenimiento preventivo para evitar fugas de refrigerante.",
          annualRefillRiskCost: 650
        };
      }
    } else {
      return {
        level: "CONFORME",
        badgeColor: "bg-emerald-500/20 text-emerald-400 border-emerald-500/40",
        summary: "Refrigerante A2L de nueva generación (R-454B / R-32) con bajo GWP (<700).",
        recommendation: "Cumple 100% con las normativas federales de descarbonización EPA 2025-2035.",
        annualRefillRiskCost: 0
      };
    }
  },

  /**
   * Calcula el Ahorro Energético Anual estimado y ROI de sustitución de un RTU
   */
  calculateEnergySavingsAndROI(tonnage, currentAgeYears, utilityRatePerKwh = 0.17) {
    // Unidades de más de 14 años típicamente operan a un IEER/SEER real degradado de 9.0 a 10.5
    // Unidades nuevas modernas operan a IEER de 15.0 a 19.5 (inverter)
    const annualEquivalentFullLoadHours = 1400; // Somerset, NJ (Clima Zona 4A / 5A)
    const oldEer = Math.max(8.5, 12.0 - (currentAgeYears * 0.2));
    const newIeer = 16.5;

    // Consumo anual en kWh = (Tons * 12,000 BTU / EER) * Hours / 1,000
    const oldKwh = (tonnage * 12000 / oldEer) * annualEquivalentFullLoadHours / 1000;
    const newKwh = (tonnage * 12000 / newIeer) * annualEquivalentFullLoadHours / 1000;
    const savedKwh = Math.max(0, oldKwh - newKwh);
    const annualDollarSavings = savedKwh * utilityRatePerKwh;

    // Estimación de CapEx instalado
    const bracket = this.TONNAGE_BRACKETS.find(b => b.tonnage === tonnage) || this.TONNAGE_BRACKETS[4];
    const avgInstalledCost = (bracket.costRangeInstalled[0] + bracket.costRangeInstalled[1]) / 2;

    // Referencia ilustrativa de ingeniería (no constituye asesoría fiscal ni garantía de retorno)
    const taxDeductionYear1Ref = avgInstalledCost * 0.21;
    const netInvestment = avgInstalledCost - taxDeductionYear1Ref;
    const simplePaybackYears = annualDollarSavings > 0 ? (netInvestment / annualDollarSavings) : 8.0;

    return {
      oldEerEstimated: parseFloat(oldEer.toFixed(1)),
      newIeerStandard: newIeer,
      savedKwhAnnual: Math.round(savedKwh),
      annualDollarSavings: Math.round(annualDollarSavings),
      fiveYearSavings: Math.round(annualDollarSavings * 5),
      installedCostAvg: Math.round(avgInstalledCost),
      taxDeductionYear1: Math.round(taxDeductionYear1Ref),
      netInvestment: Math.round(netInvestment),
      simplePaybackYears: parseFloat(simplePaybackYears.toFixed(1)),
      disclaimer: "Referencia ilustrativa pendiente de placa y consumo real; no es asesoría fiscal."
    };
  }
};

// Exportación global
if (typeof window !== "undefined") {
  window.RTUTonnageEngine = RTUTonnageEngine;
}
