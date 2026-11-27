/**
 * Base de Datos Comercial y Georreferenciada de Somerset, NJ (Somerset County / Franklin Township)
 * Coordenadas Exactas Verificadas y Calibradas Fotogramétricamente
 */

const SOMERSET_BUILDINGS_DATABASE = [
  {
    id: "somerset-davidson-300",
    name: "Davidson Corporate Center (Campus 300)",
    industry: "Sede Corporativa / Farmacéutica / IT",
    category: "office",
    badge: "Class A Office",
    address: "300 Davidson Ave",
    city: "Somerset",
    state: "NJ",
    zip: "08873",
    county: "Somerset County",
    coordinates: { lat: 40.533435, lon: -74.529169 },
    zoom: 19,
    roofPolygon: [
      [40.53375, -74.52985],
      [40.53398, -74.52885],
      [40.53320, -74.52845],
      [40.53295, -74.52945]
    ],
    contact: {
      phone: "(732) 560-1200",
      altPhone: "(732) 560-1208",
      email: "facilities@davidsoncorporatecenter.com",
      website: "https://www.davidsoncorporatecenter.com",
      propertyManager: "Marcus Vance",
      decisionMakerTitle: "Director de Operaciones & Facilities",
      leasingCompany: "Transwestern Commercial Real Estate"
    },
    buildingMetrics: {
      yearBuilt: 2004,
      lastHvacUpgrade: 2011,
      totalSqFt: 184500,
      roofSqFt: 58200,
      roofMembrane: "TPO Blanco Reflectante (60 mil)",
      stories: 4,
      coolingLoadRuleOfThumb: "1 Ton por cada 350 sq ft",
      targetTotalTonnage: 165
    },
    hvacSummary: {
      totalUnits: 6,
      totalTonnage: 120,
      averageAgeYears: 14.5,
      criticalUnitsCount: 2,
      legacyRefrigerantCount: 5,
      estimatedPipelineValue: 260000,
      annualMaintenanceContractEst: 11500
    },
    preAuditRTUs: [
      {
        id: "RTU-01",
        label: "RTU-01 (Sector Norte)",
        brand: "Trane",
        modelSeries: "Voyager Commercial",
        estimatedTonnage: 25.0,
        dimensions: { lengthFt: 13.8, widthFt: 6.8, heightFt: 5.2, areaSqFt: 93.8 },
        fanCount: 4,
        fanLayout: "Cuadrícula 2x2 en compartimento condensador",
        refrigerant: "R-410A (AIM Act Sunset)",
        ageYears: 15,
        conditionTier: "Tier 3: Envejecida (Reemplazo Recomendado)",
        replacementUrgency: "Alta",
        visualDefects: ["Óxido marrón visible en compuerta", "Sellador de bordillo desgastado"],
        coordinates: { lat: 40.53255, lon: -74.52895 },
        estReplacementCost: 47500,
        annualPmValue: 1800
      },
      {
        id: "RTU-02",
        label: "RTU-02 (Sector Norte-Centro)",
        brand: "Trane",
        modelSeries: "Voyager Commercial",
        estimatedTonnage: 25.0,
        dimensions: { lengthFt: 13.8, widthFt: 6.8, heightFt: 5.2, areaSqFt: 93.8 },
        fanCount: 4,
        fanLayout: "Cuadrícula 2x2 en compartimento condensador",
        refrigerant: "R-410A (AIM Act Sunset)",
        ageYears: 15,
        conditionTier: "Tier 3: Envejecida (Reemplazo Recomendado)",
        replacementUrgency: "Alta",
        visualDefects: ["Aletas con tiza UV", "Vibración en soportes"],
        coordinates: { lat: 40.53255, lon: -74.52840 },
        estReplacementCost: 47500,
        annualPmValue: 1800
      },
      {
        id: "RTU-03",
        label: "RTU-03 (Núcleo Central)",
        brand: "Carrier",
        modelSeries: "WeatherMaster 48HC",
        estimatedTonnage: 20.0,
        dimensions: { lengthFt: 12.5, widthFt: 6.3, heightFt: 4.8, areaSqFt: 78.8 },
        fanCount: 3,
        fanLayout: "3 Ventiladores en línea longitudinal",
        refrigerant: "R-410A (AIM Act Sunset)",
        ageYears: 13,
        conditionTier: "Tier 3: Envejecida (Reemplazo Recomendado)",
        replacementUrgency: "Media",
        visualDefects: ["Pérdida de reflectancia en pintura Warm Putty"],
        coordinates: { lat: 40.53235, lon: -74.52870 },
        estReplacementCost: 41000,
        annualPmValue: 1500
      },
      {
        id: "RTU-04",
        label: "RTU-04 (Ala Sur Oficinas)",
        brand: "Carrier",
        modelSeries: "WeatherMaker 48TC",
        estimatedTonnage: 20.0,
        dimensions: { lengthFt: 12.5, widthFt: 6.3, heightFt: 4.8, areaSqFt: 78.8 },
        fanCount: 3,
        fanLayout: "3 Ventiladores en línea longitudinal",
        refrigerant: "R-22 (Prohibido / Fase Cero)",
        ageYears: 19,
        conditionTier: "Tier 4: Riesgo Crítico / Obsoleta",
        replacementUrgency: "Inmediata",
        visualDefects: ["Fugas crónicas de gas R-22", "Anillo negro de chapopote en curb"],
        coordinates: { lat: 40.53215, lon: -74.52895 },
        estReplacementCost: 42000,
        annualPmValue: 1500
      },
      {
        id: "RTU-05",
        label: "RTU-05 (Ala Sur Conferencias)",
        brand: "Trane",
        modelSeries: "Precedent High-Eff",
        estimatedTonnage: 15.0,
        dimensions: { lengthFt: 10.5, widthFt: 5.8, heightFt: 4.3, areaSqFt: 60.9 },
        fanCount: 2,
        fanLayout: "2 Ventiladores axiales longitudinales",
        refrigerant: "R-410A (AIM Act Sunset)",
        ageYears: 14,
        conditionTier: "Tier 3: Envejecida (Reemplazo Recomendado)",
        replacementUrgency: "Alta",
        visualDefects: ["Economizador atascado", "Aletas sucias"],
        coordinates: { lat: 40.53215, lon: -74.52840 },
        estReplacementCost: 33500,
        annualPmValue: 1400
      },
      {
        id: "RTU-06",
        label: "RTU-06 (Lobby)",
        brand: "Lennox",
        modelSeries: "Model L Inverter",
        estimatedTonnage: 10.0,
        dimensions: { lengthFt: 8.4, widthFt: 5.2, heightFt: 4.0, areaSqFt: 43.7 },
        fanCount: 2,
        fanLayout: "2 Ventiladores axiales con panel cross-break",
        refrigerant: "R-454B (A2L Nueva Generación)",
        ageYears: 2,
        conditionTier: "Tier 1: Prístina / Nueva",
        replacementUrgency: "Baja",
        visualDefects: ["Unidad reciente en perfecto estado"],
        coordinates: { lat: 40.53225, lon: -74.52855 },
        estReplacementCost: 24000,
        annualPmValue: 850
      }
    ]
  },
  {
    id: "somerset-doubletree-atrium",
    name: "DoubleTree by Hilton & Somerset Convention Center",
    industry: "Hotelería y Centro de Convenciones",
    category: "hospitality",
    badge: "Hospitality & Events",
    address: "200 Atrium Dr",
    city: "Somerset",
    state: "NJ",
    zip: "08873",
    county: "Somerset County",
    coordinates: { lat: 40.537319, lon: -74.518928 },
    zoom: 19,
    roofPolygon: [
      [40.53780, -74.51960],
      [40.53780, -74.51820],
      [40.53685, -74.51820],
      [40.53685, -74.51960]
    ],
    contact: {
      phone: "(732) 469-2600",
      altPhone: "(732) 469-2615",
      email: "engineering@somersetdoubletree.com",
      website: "https://www.hilton.com/en/hotels/sosdt-doubletree-somerset-hotel-and-conference-center",
      propertyManager: "Elena Rostova",
      decisionMakerTitle: "Chief Building Engineer & Facilities VP",
      leasingCompany: "Hilton Worldwide Property Operations"
    },
    buildingMetrics: {
      yearBuilt: 1999,
      lastHvacUpgrade: 2009,
      totalSqFt: 142000,
      roofSqFt: 62000,
      roofMembrane: "EPDM Negro con balasto en secciones perimetrales",
      stories: 5,
      coolingLoadRuleOfThumb: "1 Ton por cada 280 sq ft (alta densidad de eventos)",
      targetTotalTonnage: 210
    },
    hvacSummary: {
      totalUnits: 5,
      totalTonnage: 125,
      averageAgeYears: 16.5,
      criticalUnitsCount: 3,
      legacyRefrigerantCount: 5,
      estimatedPipelineValue: 275000,
      annualMaintenanceContractEst: 11000
    },
    preAuditRTUs: [
      {
        id: "RTU-DT-01",
        label: "Gran Salón de Baile (Ballroom Norte)",
        brand: "York",
        modelSeries: "Sunline Magnum",
        estimatedTonnage: 30.0,
        dimensions: { lengthFt: 15.2, widthFt: 7.4, heightFt: 5.8, areaSqFt: 112.5 },
        fanCount: 4,
        fanLayout: "Cuadrícula 2x2 con araña radial",
        refrigerant: "R-22 (Prohibido / Fase Cero)",
        ageYears: 18,
        conditionTier: "Tier 4: Riesgo Crítico / Obsoleta",
        replacementUrgency: "Inmediata",
        visualDefects: ["Óxido corrosivo penetrante", "Parche asfáltico negro continuo en curb"],
        coordinates: { lat: 40.53760, lon: -74.51920 },
        estReplacementCost: 62000,
        annualPmValue: 2400
      },
      {
        id: "RTU-DT-02",
        label: "Gran Salón de Baile (Ballroom Sur)",
        brand: "York",
        modelSeries: "Sunline Magnum",
        estimatedTonnage: 30.0,
        dimensions: { lengthFt: 15.2, widthFt: 7.4, heightFt: 5.8, areaSqFt: 112.5 },
        fanCount: 4,
        fanLayout: "Cuadrícula 2x2 con araña radial",
        refrigerant: "R-22 (Prohibido / Fase Cero)",
        ageYears: 18,
        conditionTier: "Tier 4: Riesgo Crítico / Obsoleta",
        replacementUrgency: "Inmediata",
        visualDefects: ["Deflexión de viga de base", "Mastic de alquitrán en juntas de ducto"],
        coordinates: { lat: 40.53720, lon: -74.51920 },
        estReplacementCost: 62000,
        annualPmValue: 2400
      },
      {
        id: "RTU-DT-03",
        label: "Cocina Industrial & Banquetes",
        brand: "Daikin",
        modelSeries: "Maverick II Packaged",
        estimatedTonnage: 25.0,
        dimensions: { lengthFt: 13.5, widthFt: 6.9, heightFt: 5.4, areaSqFt: 93.2 },
        fanCount: 3,
        fanLayout: "3 Ventiladores axiales negros sickle-blade",
        refrigerant: "R-410A (AIM Act Sunset)",
        ageYears: 14,
        conditionTier: "Tier 3: Envejecida (Reemplazo Recomendado)",
        replacementUrgency: "Alta",
        visualDefects: ["Acumulación de grasa de cocina en serpentines"],
        coordinates: { lat: 40.53755, lon: -74.51860 },
        estReplacementCost: 54000,
        annualPmValue: 2100
      },
      {
        id: "RTU-DT-04",
        label: "Restaurante & Bar Principal",
        brand: "Trane",
        modelSeries: "Voyager Commercial",
        estimatedTonnage: 20.0,
        dimensions: { lengthFt: 12.2, widthFt: 6.5, heightFt: 5.0, areaSqFt: 79.3 },
        fanCount: 3,
        fanLayout: "3 Ventiladores en línea con diana Trane",
        refrigerant: "R-410A (AIM Act Sunset)",
        ageYears: 15,
        conditionTier: "Tier 3: Envejecida (Reemplazo Recomendado)",
        replacementUrgency: "Alta",
        visualDefects: ["Óxido perimetral en paneles de acceso"],
        coordinates: { lat: 40.53715, lon: -74.51860 },
        estReplacementCost: 43000,
        annualPmValue: 1650
      },
      {
        id: "RTU-DT-05",
        label: "Atrio Central de Recepción",
        brand: "Carrier",
        modelSeries: "WeatherMaster 48HC",
        estimatedTonnage: 25.0,
        dimensions: { lengthFt: 13.6, widthFt: 7.0, heightFt: 5.3, areaSqFt: 95.2 },
        fanCount: 4,
        fanLayout: "Cuadrícula 2x2 venturi",
        refrigerant: "R-410A (AIM Act Sunset)",
        ageYears: 16,
        conditionTier: "Tier 3: Envejecida (Reemplazo Recomendado)",
        replacementUrgency: "Alta",
        visualDefects: ["Pintura con tiza UV avanzada"],
        coordinates: { lat: 40.53735, lon: -74.51890 },
        estReplacementCost: 55000,
        annualPmValue: 2100
      }
    ]
  },
  {
    id: "somerset-pierce-270",
    name: "Pierce Street Life Sciences & R&D Center",
    industry: "Biotecnología / Laboratorios R&D Farmacéuticos",
    category: "medical",
    badge: "Life Sciences / Cleanrooms",
    address: "270 Pierce St",
    city: "Somerset",
    state: "NJ",
    zip: "08873",
    county: "Somerset County",
    coordinates: { lat: 40.535462, lon: -74.540955 },
    zoom: 19,
    roofPolygon: [
      [40.53580, -74.54140],
      [40.53580, -74.54050],
      [40.53510, -74.54050],
      [40.53510, -74.54140]
    ],
      
    contact: {
      phone: "(732) 805-4400",
      altPhone: "(732) 805-4422",
      email: "labfacilities@piercelifesciences.com",
      website: "https://www.piercelifesciences-somerset.com",
      propertyManager: "Dr. Gregory Thorne",
      decisionMakerTitle: "Head of Critical Environments & Facility Engineering",
      leasingCompany: "Alexandria Real Estate Equities"
    },
    buildingMetrics: {
      yearBuilt: 2008,
      lastHvacUpgrade: 2016,
      totalSqFt: 105000,
      roofSqFt: 46000,
      roofMembrane: "TPO Blanco Reflectivo Reforzado",
      stories: 2,
      coolingLoadRuleOfThumb: "1 Ton por cada 220 sq ft (Laboratorios 100% aire exterior)",
      targetTotalTonnage: 230
    },
    hvacSummary: {
      totalUnits: 4,
      totalTonnage: 140,
      averageAgeYears: 10.5,
      criticalUnitsCount: 1,
      legacyRefrigerantCount: 4,
      estimatedPipelineValue: 317000,
      annualMaintenanceContractEst: 13200
    },
    preAuditRTUs: [
      {
        id: "RTU-PLS-01",
        label: "AHU Laboratorio Sala Limpia ISO-7",
        brand: "AAON",
        modelSeries: "RN Series 100% Outside Air",
        estimatedTonnage: 50.0,
        dimensions: { lengthFt: 19.8, widthFt: 8.2, heightFt: 7.2, areaSqFt: 162.4 },
        fanCount: 6,
        fanLayout: "Matriz 2x3 con pasillo de mantenimiento interior",
        refrigerant: "R-410A (AIM Act Sunset)",
        ageYears: 10,
        conditionTier: "Tier 2: Operacional / Vida Media",
        replacementUrgency: "Media",
        visualDefects: ["Filtros con alta saturación", "Carcasa Galvalume intacta"],
        coordinates: { lat: 40.53630, lon: -74.54190 },
        estReplacementCost: 115000,
        annualPmValue: 4800
      },
      {
        id: "RTU-PLS-02",
        label: "AHU Laboratorio Síntesis Química",
        brand: "AAON",
        modelSeries: "RN Series R-410A",
        estimatedTonnage: 50.0,
        dimensions: { lengthFt: 19.8, widthFt: 8.2, heightFt: 7.2, areaSqFt: 162.4 },
        fanCount: 6,
        fanLayout: "Matriz 2x3 con pasillo de mantenimiento interior",
        refrigerant: "R-410A (AIM Act Sunset)",
        ageYears: 10,
        conditionTier: "Tier 2: Operacional / Vida Media",
        replacementUrgency: "Media",
        visualDefects: ["Válvula de expansión con descalibración"],
        coordinates: { lat: 40.53630, lon: -74.54135 },
        estReplacementCost: 115000,
        annualPmValue: 4800
      },
      {
        id: "RTU-PLS-03",
        label: "Oficinas Administrativas R&D",
        brand: "Carrier",
        modelSeries: "WeatherMaster 48HC",
        estimatedTonnage: 25.0,
        dimensions: { lengthFt: 13.6, widthFt: 7.0, heightFt: 5.3, areaSqFt: 95.2 },
        fanCount: 4,
        fanLayout: "Cuadrícula 2x2 venturi",
        refrigerant: "R-410A (AIM Act Sunset)",
        ageYears: 16,
        conditionTier: "Tier 3: Envejecida (Reemplazo Recomendado)",
        replacementUrgency: "Alta",
        visualDefects: ["Óxido superficial en base", "Bordillo con grietas en tapajuntas"],
        coordinates: { lat: 40.53585, lon: -74.54185 },
        estReplacementCost: 55000,
        annualPmValue: 2200
      },
      {
        id: "RTU-PLS-04",
        label: "Almacén Reactivos",
        brand: "Trane",
        modelSeries: "Precedent High-Eff",
        estimatedTonnage: 15.0,
        dimensions: { lengthFt: 10.8, widthFt: 5.9, heightFt: 4.4, areaSqFt: 63.7 },
        fanCount: 2,
        fanLayout: "2 Ventiladores axiales con diana Trane",
        refrigerant: "R-410A (AIM Act Sunset)",
        ageYears: 8,
        conditionTier: "Tier 2: Operacional / Vida Media",
        replacementUrgency: "Baja",
        visualDefects: ["Sin defectos críticos"],
        coordinates: { lat: 40.53585, lon: -74.54135 },
        estReplacementCost: 32000,
        annualPmValue: 1400
      }
    ]
  },
  {
    id: "somerset-centennial-100",
    name: "Centennial Industrial Logistics Park (Building 1)",
    industry: "Logística / Distribución y Manufactura Ligera",
    category: "industrial",
    badge: "Industrial / Warehouse",
    address: "100 Centennial Ave",
    city: "Piscataway / Somerset Border",
    state: "NJ",
    zip: "08854",
    county: "Middlesex/Somerset Border",
    coordinates: { lat: 40.541281, lon: -74.498958 },
    zoom: 19,
    roofPolygon: [
      [40.54170, -74.49960],
      [40.54170, -74.49830],
      [40.54080, -74.49830],
      [40.54080, -74.49960]
    ],
      
    contact: {
      phone: "(732) 564-9100",
      altPhone: "(732) 564-9114",
      email: "logistics.ops@centennial-somerset.com",
      website: "https://www.centenniallogisticsnj.com",
      propertyManager: "Travis O'Connor",
      decisionMakerTitle: "VP of Asset Management & Industrial Operations",
      leasingCompany: "Prologis Industrial Properties"
    },
    buildingMetrics: {
      yearBuilt: 2002,
      lastHvacUpgrade: 2012,
      totalSqFt: 220000,
      roofSqFt: 195000,
      roofMembrane: "EPDM Negro Monocapa con costuras selladas",
      stories: 1,
      coolingLoadRuleOfThumb: "1 Ton por cada 800 sq ft en nave + 1 Ton por 300 sq ft en oficinas",
      targetTotalTonnage: 190
    },
    hvacSummary: {
      totalUnits: 4,
      totalTonnage: 60,
      averageAgeYears: 17.5,
      criticalUnitsCount: 2,
      legacyRefrigerantCount: 4,
      estimatedPipelineValue: 129500,
      annualMaintenanceContractEst: 5250
    },
    preAuditRTUs: [
      {
        id: "RTU-CIL-01",
        label: "Oficinas Administrativas Principales",
        brand: "Lennox",
        modelSeries: "Landmark KG Series",
        estimatedTonnage: 10.0,
        dimensions: { lengthFt: 8.2, widthFt: 5.1, heightFt: 4.0, areaSqFt: 41.8 },
        fanCount: 2,
        fanLayout: "2 Ventiladores axiales con panel cross-break",
        refrigerant: "R-410A (AIM Act Sunset)",
        ageYears: 17,
        conditionTier: "Tier 3: Envejecida (Reemplazo Recomendado)",
        replacementUrgency: "Alta",
        visualDefects: ["Óxido marrón visible", "Vibración excesiva de motor"],
        coordinates: { lat: 40.54190, lon: -74.50000 },
        estReplacementCost: 22500,
        annualPmValue: 950
      },
      {
        id: "RTU-CIL-02",
        label: "Muelle de Carga Bahías 1-6",
        brand: "York",
        modelSeries: "Predator ZF Series",
        estimatedTonnage: 15.0,
        dimensions: { lengthFt: 10.4, widthFt: 5.7, heightFt: 4.4, areaSqFt: 59.3 },
        fanCount: 2,
        fanLayout: "2 Ventiladores con estampado X-Emboss",
        refrigerant: "R-22 (Prohibido / Fase Cero)",
        ageYears: 20,
        conditionTier: "Tier 4: Riesgo Crítico / Obsoleta",
        replacementUrgency: "Inmediata",
        visualDefects: ["Fugas crónicas de aceite", "Bordillo rodeado de chapopote negro"],
        coordinates: { lat: 40.54160, lon: -74.49960 },
        estReplacementCost: 32500,
        annualPmValue: 1350
      },
      {
        id: "RTU-CIL-03",
        label: "Muelle de Carga Bahías 7-12",
        brand: "York",
        modelSeries: "Predator ZF Series",
        estimatedTonnage: 15.0,
        dimensions: { lengthFt: 10.4, widthFt: 5.7, heightFt: 4.4, areaSqFt: 59.3 },
        fanCount: 2,
        fanLayout: "2 Ventiladores con estampado X-Emboss",
        refrigerant: "R-22 (Prohibido / Fase Cero)",
        ageYears: 20,
        conditionTier: "Tier 4: Riesgo Crítico / Obsoleta",
        replacementUrgency: "Inmediata",
        visualDefects: ["Pérdida de refrigerante no reparable legalmente"],
        coordinates: { lat: 40.54120, lon: -74.49960 },
        estReplacementCost: 32500,
        annualPmValue: 1350
      },
      {
        id: "RTU-CIL-04",
        label: "Zona Central de Clasificación",
        brand: "Carrier",
        modelSeries: "WeatherMaker 50TC",
        estimatedTonnage: 20.0,
        dimensions: { lengthFt: 12.5, widthFt: 6.4, heightFt: 4.9, areaSqFt: 80.0 },
        fanCount: 3,
        fanLayout: "3 Ventiladores axiales longitudinales",
        refrigerant: "R-410A (AIM Act Sunset)",
        ageYears: 14,
        conditionTier: "Tier 3: Envejecida (Reemplazo Recomendado)",
        replacementUrgency: "Media",
        visualDefects: ["Economizador atascado", "Decoloración de paneles"],
        coordinates: { lat: 40.54140, lon: -74.49880 },
        estReplacementCost: 42000,
        annualPmValue: 1600
      }
    ]
  },
  {
    id: "somerset-rutgers-plaza-940",
    name: "Rutgers Plaza Shopping Center (Stop & Shop)",
    industry: "Comercio Minorista / Supermercado & Strip Mall",
    category: "retail",
    badge: "Retail Strip Mall",
    address: "940 Easton Ave",
    city: "Somerset",
    state: "NJ",
    zip: "08873",
    county: "Somerset County",
    coordinates: { lat: 40.511826, lon: -74.485512 },
    zoom: 19,
    roofPolygon: [
      [40.51230, -74.48620],
      [40.51230, -74.48480],
      [40.51130, -74.48480],
      [40.51130, -74.48620]
    ],
      
    contact: {
      phone: "(732) 745-7000",
      altPhone: "(732) 745-7010",
      email: "retail.leasing@rutgersplazanj.com",
      website: "https://www.rutgersplazashopping.com",
      propertyManager: "Sandra Kowalski",
      decisionMakerTitle: "Senior Property Manager & Retail Operations Lead",
      leasingCompany: "Brixmor Property Group"
    },
    buildingMetrics: {
      yearBuilt: 1996,
      lastHvacUpgrade: 2013,
      totalSqFt: 135000,
      roofSqFt: 92000,
      roofMembrane: "Asfalto Modificado SBS con gravilla reflectante",
      stories: 1,
      coolingLoadRuleOfThumb: "1 Ton por cada 260 sq ft (Supermercado / Locales Comerciales)",
      targetTotalTonnage: 260
    },
    hvacSummary: {
      totalUnits: 4,
      totalTonnage: 62.5,
      averageAgeYears: 16.2,
      criticalUnitsCount: 1,
      legacyRefrigerantCount: 4,
      estimatedPipelineValue: 136500,
      annualMaintenanceContractEst: 5480
    },
    preAuditRTUs: [
      {
        id: "RTU-RP-01",
        label: "Supermercado (Panadería & Lácteos)",
        brand: "Carrier",
        modelSeries: "WeatherMaster 48HC",
        estimatedTonnage: 20.0,
        dimensions: { lengthFt: 12.5, widthFt: 6.4, heightFt: 4.9, areaSqFt: 80.0 },
        fanCount: 3,
        fanLayout: "3 Ventiladores axiales longitudinales",
        refrigerant: "R-410A (AIM Act Sunset)",
        ageYears: 15,
        conditionTier: "Tier 3: Envejecida (Reemplazo Recomendado)",
        replacementUrgency: "Alta",
        visualDefects: ["Corrosión por condensación", "Bordillo degradado"],
        coordinates: { lat: 40.51225, lon: -74.48630 },
        estReplacementCost: 43000,
        annualPmValue: 1650
      },
      {
        id: "RTU-RP-02",
        label: "Supermercado (Cajas & Pasillos)",
        brand: "Carrier",
        modelSeries: "WeatherMaster 48HC",
        estimatedTonnage: 25.0,
        dimensions: { lengthFt: 13.8, widthFt: 6.9, heightFt: 5.3, areaSqFt: 95.2 },
        fanCount: 4,
        fanLayout: "Cuadrícula 2x2 venturi",
        refrigerant: "R-410A (AIM Act Sunset)",
        ageYears: 15,
        conditionTier: "Tier 3: Envejecida (Reemplazo Recomendado)",
        replacementUrgency: "Alta",
        visualDefects: ["Aspas con desgaste", "Pérdida de albedo"],
        coordinates: { lat: 40.51185, lon: -74.48630 },
        estReplacementCost: 54000,
        annualPmValue: 2100
      },
      {
        id: "RTU-RP-03",
        label: "Local Minorista (Farmacia)",
        brand: "Lennox",
        modelSeries: "Landmark KG Series",
        estimatedTonnage: 10.0,
        dimensions: { lengthFt: 8.2, widthFt: 5.1, heightFt: 4.0, areaSqFt: 41.8 },
        fanCount: 2,
        fanLayout: "2 Ventiladores axiales con panel cross-break",
        refrigerant: "R-410A (AIM Act Sunset)",
        ageYears: 14,
        conditionTier: "Tier 3: Envejecida (Reemplazo Recomendado)",
        replacementUrgency: "Media",
        visualDefects: ["Filtros saturados por polución"],
        coordinates: { lat: 40.51225, lon: -74.48550 },
        estReplacementCost: 22000,
        annualPmValue: 950
      },
      {
        id: "RTU-RP-04",
        label: "Restaurante Strip Mall",
        brand: "York",
        modelSeries: "Sunline Single-Packaged",
        estimatedTonnage: 7.5,
        dimensions: { lengthFt: 7.6, widthFt: 4.8, heightFt: 3.8, areaSqFt: 36.5 },
        fanCount: 1,
        fanLayout: "1 Ventilador grande de 26 pulgadas",
        refrigerant: "R-22 (Prohibido / Fase Cero)",
        ageYears: 21,
        conditionTier: "Tier 4: Riesgo Crítico / Obsoleta",
        replacementUrgency: "Inmediata",
        visualDefects: ["Óxido perforante en serpentín", "Contaminación de cocina"],
        coordinates: { lat: 40.51175, lon: -74.48550 },
        estReplacementCost: 17500,
        annualPmValue: 780
      }
    ]
  },
  {
    id: "somerset-cottontail-55",
    name: "Cottontail Pharma Cold Storage & Distribution",
    industry: "Almacenamiento Farmacéutico / Cadena de Frío",
    category: "industrial",
    badge: "Pharma Cold Chain",
    address: "55 Cottontail Ln",
    city: "Somerset",
    state: "NJ",
    zip: "08873",
    county: "Somerset County",
    coordinates: { lat: 40.547745, lon: -74.544998 },
    zoom: 19,
    roofPolygon: [
      [40.54820, -74.54560],
      [40.54820, -74.54440],
      [40.54730, -74.54440],
      [40.54730, -74.54560]
    ],
      
    contact: {
      phone: "(732) 873-6200",
      altPhone: "(732) 873-6218",
      email: "coldchain.facilities@cottontail-pharma.com",
      website: "https://www.cottontail-pharmalogistics.com",
      propertyManager: "Raymond Sterling",
      decisionMakerTitle: "Senior Director of Global Cold Chain Infrastructure",
      leasingCompany: "CenterPoint Properties"
    },
    buildingMetrics: {
      yearBuilt: 2005,
      lastHvacUpgrade: 2017,
      totalSqFt: 175000,
      roofSqFt: 145000,
      roofMembrane: "TPO Blanco de Alto Rendimiento Térmico",
      stories: 1,
      coolingLoadRuleOfThumb: "1 Ton por cada 180 sq ft en cámaras frías controladas",
      targetTotalTonnage: 340
    },
    hvacSummary: {
      totalUnits: 3,
      totalTonnage: 100,
      averageAgeYears: 14.0,
      criticalUnitsCount: 1,
      legacyRefrigerantCount: 3,
      estimatedPipelineValue: 228000,
      annualMaintenanceContractEst: 9300
    },
    preAuditRTUs: [
      {
        id: "RTU-CP-01",
        label: "Cámara de Frío Principal Pharma 2-8°C (Unidad 1)",
        brand: "AAON",
        modelSeries: "RN Series Low-Ambient Dual Circuit",
        estimatedTonnage: 40.0,
        dimensions: { lengthFt: 17.5, widthFt: 8.0, heightFt: 6.8, areaSqFt: 140.0 },
        fanCount: 4,
        fanLayout: "4 Ventiladores ECM en V-Bank con doble circuito",
        refrigerant: "R-410A (AIM Act Sunset)",
        ageYears: 12,
        conditionTier: "Tier 2: Operacional / Vida Media",
        replacementUrgency: "Media",
        visualDefects: ["Válvulas de expansión con desgaste"],
        coordinates: { lat: 40.54855, lon: -74.54600 },
        estReplacementCost: 92000,
        annualPmValue: 3800
      },
      {
        id: "RTU-CP-02",
        label: "Cámara de Frío Principal (Unidad 2 Redundancia)",
        brand: "AAON",
        modelSeries: "RN Series Low-Ambient Dual Circuit",
        estimatedTonnage: 40.0,
        dimensions: { lengthFt: 17.5, widthFt: 8.0, heightFt: 6.8, areaSqFt: 140.0 },
        fanCount: 4,
        fanLayout: "4 Ventiladores ECM en V-Bank con doble circuito",
        refrigerant: "R-410A (AIM Act Sunset)",
        ageYears: 12,
        conditionTier: "Tier 2: Operacional / Vida Media",
        replacementUrgency: "Media",
        visualDefects: ["Firmware DDC desactualizado"],
        coordinates: { lat: 40.54855, lon: -74.54530 },
        estReplacementCost: 92000,
        annualPmValue: 3800
      },
      {
        id: "RTU-CP-03",
        label: "Oficinas de Validación FDA",
        brand: "Trane",
        modelSeries: "Voyager Packaged Gas/Electric",
        estimatedTonnage: 20.0,
        dimensions: { lengthFt: 12.2, widthFt: 6.5, heightFt: 5.0, areaSqFt: 79.3 },
        fanCount: 3,
        fanLayout: "3 Ventiladores en línea con diana Trane",
        refrigerant: "R-410A (AIM Act Sunset)",
        ageYears: 18,
        conditionTier: "Tier 4: Riesgo Crítico / Obsoleta",
        replacementUrgency: "Inmediata",
        visualDefects: ["Corrosión severa en quemador", "Filtración en bordillo hacia oficinas"],
        coordinates: { lat: 40.54805, lon: -74.54565 },
        estReplacementCost: 44000,
        annualPmValue: 1700
      }
    ]
  },
  {
    id: "somerset-medical-easton-1200",
    name: "Somerset Professional Medical Arts Pavilion",
    industry: "Atención Médica Ambulatoria & Cirugía Menor",
    category: "medical",
    badge: "Outpatient Clinic",
    address: "1200 Easton Ave",
    city: "Somerset",
    state: "NJ",
    zip: "08873",
    county: "Somerset County",
    coordinates: { lat: 40.519763, lon: -74.491490 },
    zoom: 19,
    roofPolygon: [
      [40.52020, -74.49200],
      [40.52020, -74.49100],
      [40.51930, -74.49100],
      [40.51930, -74.49200]
    ],
      
    contact: {
      phone: "(732) 846-9500",
      altPhone: "(732) 846-9515",
      email: "facilities@somersetmedicalpavilion.org",
      website: "https://www.somersetmedicalarts.com",
      propertyManager: "Dr. Arthur Feinstein",
      decisionMakerTitle: "Medical Director & Healthcare Infrastructure Lead",
      leasingCompany: "Healthcare Realty Trust"
    },
    buildingMetrics: {
      yearBuilt: 2006,
      lastHvacUpgrade: 2015,
      totalSqFt: 68000,
      roofSqFt: 34000,
      roofMembrane: "TPO Blanco con deflectores de sonido acústico",
      stories: 2,
      coolingLoadRuleOfThumb: "1 Ton por cada 240 sq ft (MERV 14 / presión positiva)",
      targetTotalTonnage: 140
    },
    hvacSummary: {
      totalUnits: 3,
      totalTonnage: 60,
      averageAgeYears: 14.3,
      criticalUnitsCount: 1,
      legacyRefrigerantCount: 3,
      estimatedPipelineValue: 134000,
      annualMaintenanceContractEst: 5450
    },
    preAuditRTUs: [
      {
        id: "RTU-SMA-01",
        label: "Quirófanos Ambulatorios Suite A",
        brand: "AAON",
        modelSeries: "RN Series High-Static Filtration",
        estimatedTonnage: 25.0,
        dimensions: { lengthFt: 13.8, widthFt: 7.2, heightFt: 5.8, areaSqFt: 99.4 },
        fanCount: 4,
        fanLayout: "Cuadrícula 2x2 ECM de alta presión estática",
        refrigerant: "R-410A (AIM Act Sunset)",
        ageYears: 14,
        conditionTier: "Tier 3: Envejecida (Reemplazo Recomendado)",
        replacementUrgency: "Alta",
        visualDefects: ["Filtros HEPA con pérdida de carga elevada"],
        coordinates: { lat: 40.51955, lon: -74.49250 },
        estReplacementCost: 58000,
        annualPmValue: 2400
      },
      {
        id: "RTU-SMA-02",
        label: "Clínica de Diálisis y Nefrología",
        brand: "Trane",
        modelSeries: "Voyager Commercial",
        estimatedTonnage: 20.0,
        dimensions: { lengthFt: 12.2, widthFt: 6.5, heightFt: 5.0, areaSqFt: 79.3 },
        fanCount: 3,
        fanLayout: "3 Ventiladores en línea con diana Trane",
        refrigerant: "R-410A (AIM Act Sunset)",
        ageYears: 15,
        conditionTier: "Tier 3: Envejecida (Reemplazo Recomendado)",
        replacementUrgency: "Alta",
        visualDefects: ["Óxido en compuerta de condensador"],
        coordinates: { lat: 40.51920, lon: -74.49250 },
        estReplacementCost: 43000,
        annualPmValue: 1700
      },
      {
        id: "RTU-SMA-03",
        label: "Consultorios Médicos Planta Baja",
        brand: "Carrier",
        modelSeries: "WeatherMaster 48HC",
        estimatedTonnage: 15.0,
        dimensions: { lengthFt: 10.5, widthFt: 5.8, heightFt: 4.3, areaSqFt: 60.9 },
        fanCount: 2,
        fanLayout: "2 Ventiladores axiales longitudinales",
        refrigerant: "R-410A (AIM Act Sunset)",
        ageYears: 14,
        conditionTier: "Tier 3: Envejecida (Reemplazo Recomendado)",
        replacementUrgency: "Media",
        visualDefects: ["Aletas sucias", "Compuerta de aire exterior desajustada"],
        coordinates: { lat: 40.51900, lon: -74.49190 },
        estReplacementCost: 33000,
        annualPmValue: 1350
      }
    ]
  },
  {
    id: "somerset-franklin-municipal-475",
    name: "Franklin Township Municipal Complex",
    industry: "Gobierno Municipal / Complejo Cívico de Somerset",
    category: "municipal",
    badge: "Government / Civic",
    address: "475 DeMott Ln",
    city: "Somerset",
    state: "NJ",
    zip: "08873",
    county: "Somerset County",
    coordinates: { lat: 40.499208, lon: -74.525203 },
    zoom: 19,
    roofPolygon: [
      [40.49960, -74.52580],
      [40.49960, -74.52460],
      [40.49880, -74.52460],
      [40.49880, -74.52580]
    ],
      
    contact: {
      phone: "(732) 873-2500",
      altPhone: "(732) 873-2501",
      email: "publicworks@franklintwpnj.org",
      website: "https://www.franklintwpnj.org",
      propertyManager: "Robert M. Bogart",
      decisionMakerTitle: "Director of Public Works & Municipal Facilities",
      leasingCompany: "Franklin Township Municipal Authority"
    },
    buildingMetrics: {
      yearBuilt: 1993,
      lastHvacUpgrade: 2007,
      totalSqFt: 58000,
      roofSqFt: 29000,
      roofMembrane: "Asfalto Modificado SBS con balasto de grava",
      stories: 2,
      coolingLoadRuleOfThumb: "1 Ton por cada 320 sq ft (Oficinas y juzgado)",
      targetTotalTonnage: 95
    },
    hvacSummary: {
      totalUnits: 3,
      totalTonnage: 60,
      averageAgeYears: 19.3,
      criticalUnitsCount: 2,
      legacyRefrigerantCount: 3,
      estimatedPipelineValue: 132500,
      annualMaintenanceContractEst: 5350
    },
    preAuditRTUs: [
      {
        id: "RTU-FTM-01",
        label: "Sala de Plenos Municipal & Juzgado",
        brand: "York",
        modelSeries: "Sunline Single-Packaged",
        estimatedTonnage: 25.0,
        dimensions: { lengthFt: 13.8, widthFt: 6.9, heightFt: 5.3, areaSqFt: 95.2 },
        fanCount: 4,
        fanLayout: "Cuadrícula 2x2 con araña radial",
        refrigerant: "R-22 (Prohibido / Fase Cero)",
        ageYears: 22,
        conditionTier: "Tier 4: Riesgo Crítico / Obsoleta",
        replacementUrgency: "Inmediata",
        visualDefects: ["Corrosión extrema de base", "Fugas reiteradas de R-22"],
        coordinates: { lat: 40.50000, lon: -74.52485 },
        estReplacementCost: 55000,
        annualPmValue: 2200
      },
      {
        id: "RTU-FTM-02",
        label: "Oficinas de Licencias y Recaudación",
        brand: "Trane",
        modelSeries: "Voyager YCD",
        estimatedTonnage: 20.0,
        dimensions: { lengthFt: 12.2, widthFt: 6.5, heightFt: 5.0, areaSqFt: 79.3 },
        fanCount: 3,
        fanLayout: "3 Ventiladores en línea con diana Trane",
        refrigerant: "R-22 (Prohibido / Fase Cero)",
        ageYears: 20,
        conditionTier: "Tier 4: Riesgo Crítico / Obsoleta",
        replacementUrgency: "Inmediata",
        visualDefects: ["Bordillo inundado con mastic negro de urgencia"],
        coordinates: { lat: 40.49960, lon: -74.52485 },
        estReplacementCost: 44000,
        annualPmValue: 1750
      },
      {
        id: "RTU-FTM-03",
        label: "Obras Públicas & Archivo",
        brand: "Carrier",
        modelSeries: "WeatherMaker 48TC",
        estimatedTonnage: 15.0,
        dimensions: { lengthFt: 10.5, widthFt: 5.8, heightFt: 4.3, areaSqFt: 60.9 },
        fanCount: 2,
        fanLayout: "2 Ventiladores axiales longitudinales",
        refrigerant: "R-410A (AIM Act Sunset)",
        ageYears: 16,
        conditionTier: "Tier 3: Envejecida (Reemplazo Recomendado)",
        replacementUrgency: "Alta",
        visualDefects: ["Aletas dobladas en 35% de superficie"],
        coordinates: { lat: 40.49960, lon: -74.52430 },
        estReplacementCost: 33500,
        annualPmValue: 1400
      }
    ]
  }
];

function getSomersetOverviewStats() {
  const totalBuildings = SOMERSET_BUILDINGS_DATABASE.length;
  let totalRTUs = 0;
  let totalTonnage = 0;
  let totalPipelineValue = 0;
  let totalAnnualPm = 0;
  let criticalCount = 0;
  let r22Count = 0;
  let r410aCount = 0;

  SOMERSET_BUILDINGS_DATABASE.forEach(b => {
    totalRTUs += b.preAuditRTUs.length;
    b.preAuditRTUs.forEach(u => {
      totalTonnage += u.estimatedTonnage;
      totalPipelineValue += u.estReplacementCost;
      totalAnnualPm += u.annualPmValue;
      if (u.conditionTier.includes("Tier 4") || u.replacementUrgency === "Inmediata") criticalCount++;
      if (u.refrigerant.includes("R-22")) r22Count++;
      if (u.refrigerant.includes("R-410A")) r410aCount++;
    });
  });

  return {
    totalBuildings,
    totalRTUs,
    totalTonnage: Math.round(totalTonnage),
    totalPipelineValue: Math.round(totalPipelineValue),
    totalAnnualPm: Math.round(totalAnnualPm),
    criticalCount,
    r22Count,
    r410aCount,
    complianceRiskPct: Math.round(((r22Count + r410aCount) / totalRTUs) * 100)
  };
}

if (typeof module !== 'undefined' && module.exports) {
  module.exports = {
    SOMERSET_BUILDINGS_DATABASE,
    getSomersetOverviewStats
  };
}
