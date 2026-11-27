/**
 * RTU Master Technical Catalog - Aerial & Overhead Photogrammetry Identification
 * Commercial Rooftop Units (RTUs) in the United States (3 to 50+ Nominal Tons)
 * 
 * Target Brands: Carrier, Trane, Lennox, York / Johnson Controls, Daikin / McQuay, AAON
 * Application: Computer Vision, Satellite / Aerial Detection, HVAC Sales Auditing, Curb Retrofits
 * Standards: EPA AIM Act 2025-2026, ASHRAE 90.1, Title 24, AHRI 340/360
 */

const RTU_MASTER_CATALOG = {
  metadata: {
    version: "2.4.0",
    lastUpdated: "2026-01-15",
    author: "Senior Commercial HVAC & Aerial Photogrammetry Specialist",
    coordinateSystems: ["Imperial (ft/in)", "Metric (m/mm)"],
    supportedBrands: ["Carrier", "Trane", "Lennox", "York", "Daikin", "AAON"],
    tonnageRange: { minTon: 3, maxTon: 50 },
    regulatoryContext: "EPA AIM Act HFC Phase-Down (A2L Transition: R-454B / R-32)"
  },

  // =========================================================================
  // 1. TONNAGE TIERS & GEOMETRIC MATRICES
  // =========================================================================
  tonnageTiers: [
    {
      tierId: "T03_05",
      nominalTonnageRange: "3 - 5 Tons",
      tonnageList: [3.0, 4.0, 5.0],
      btuPerHour: "36,000 - 60,000 BTU/h",
      coolingCircuits: 1,
      typicalCondenserFanCount: 1,
      fanLayoutPattern: "SINGLE_CENTERED_OR_OFFSET",
      aerialFootprintMetrics: {
        lengthRangeFt: [6.0, 7.3],
        widthRangeFt: [3.6, 4.5],
        areaRangeSqFt: [22.0, 32.5],
        lengthRangeM: [1.83, 2.23],
        widthRangeM: [1.10, 1.37],
        areaRangeM2: [2.04, 3.02],
        aspectRatioRange: [1.45, 1.95]
      },
      weightLbs: [450, 780],
      weightKg: [204, 354],
      application: "Small retail, standalone quick-service restaurants, strip mall units, small bank branches."
    },
    {
      tierId: "T06_07",
      nominalTonnageRange: "6 - 7.5 Tons",
      tonnageList: [6.0, 7.5],
      btuPerHour: "72,000 - 90,000 BTU/h",
      coolingCircuits: "1 or 2",
      typicalCondenserFanCount: [1, 2],
      fanLayoutPattern: "1_LARGE_FAN_OR_2_INLINE",
      aerialFootprintMetrics: {
        lengthRangeFt: [7.0, 8.2],
        widthRangeFt: [4.4, 5.2],
        areaRangeSqFt: [32.0, 42.0],
        lengthRangeM: [2.13, 2.50],
        widthRangeM: [1.34, 1.58],
        areaRangeM2: [2.97, 3.90],
        aspectRatioRange: [1.45, 1.75]
      },
      weightLbs: [750, 1150],
      weightKg: [340, 522],
      application: "Mid-size retail, dental/medical offices, dining dining rooms, small grocery sections."
    },
    {
      tierId: "T08_10",
      nominalTonnageRange: "8.5 - 10 Tons",
      tonnageList: [8.5, 10.0],
      btuPerHour: "102,000 - 120,000 BTU/h",
      coolingCircuits: 2,
      typicalCondenserFanCount: 2,
      fanLayoutPattern: "2_FANS_INLINE",
      aerialFootprintMetrics: {
        lengthRangeFt: [7.3, 8.8],
        widthRangeFt: [4.9, 5.8],
        areaRangeSqFt: [36.0, 51.0],
        lengthRangeM: [2.23, 2.68],
        widthRangeM: [1.49, 1.77],
        areaRangeM2: [3.34, 4.74],
        aspectRatioRange: [1.40, 1.65]
      },
      weightLbs: [950, 1400],
      weightKg: [431, 635],
      application: "Pharmacies, casual dining restaurants, open-plan office zones, branch libraries."
    },
    {
      tierId: "T12_15",
      nominalTonnageRange: "12.5 - 15 Tons",
      tonnageList: [12.5, 15.0],
      btuPerHour: "150,000 - 180,000 BTU/h",
      coolingCircuits: 2,
      typicalCondenserFanCount: [2, 3],
      fanLayoutPattern: "2_OR_3_FANS_INLINE_LONGITUDINAL",
      aerialFootprintMetrics: {
        lengthRangeFt: [9.5, 11.5],
        widthRangeFt: [5.0, 6.5],
        areaRangeSqFt: [52.0, 72.0],
        lengthRangeM: [2.90, 3.51],
        widthRangeM: [1.52, 1.98],
        areaRangeM2: [4.83, 6.69],
        aspectRatioRange: [1.60, 2.10]
      },
      weightLbs: [1400, 2100],
      weightKg: [635, 953],
      application: "Supermarket perimeter, gymnasiums, school classrooms/clusters, corporate conference centers."
    },
    {
      tierId: "T17_25",
      nominalTonnageRange: "17.5 - 25 Tons",
      tonnageList: [17.5, 20.0, 25.0],
      btuPerHour: "210,000 - 300,000 BTU/h",
      coolingCircuits: "2 or 3",
      typicalCondenserFanCount: [3, 4],
      fanLayoutPattern: "3_INLINE_OR_4_IN_2X2_GRID",
      aerialFootprintMetrics: {
        lengthRangeFt: [11.5, 14.2],
        widthRangeFt: [6.0, 7.2],
        areaRangeSqFt: [70.0, 98.0],
        lengthRangeM: [3.51, 4.33],
        widthRangeM: [1.83, 2.19],
        areaRangeM2: [6.50, 9.10],
        aspectRatioRange: [1.70, 2.15]
      },
      weightLbs: [2100, 2900],
      weightKg: [953, 1315],
      application: "Big-box retail (Target, Kohl's), mid-size grocery (Trader Joe's, ALDI), light manufacturing."
    },
    {
      tierId: "T27_35",
      nominalTonnageRange: "27.5 - 35 Tons",
      tonnageList: [27.5, 30.0, 35.0],
      btuPerHour: "330,000 - 420,000 BTU/h",
      coolingCircuits: "2, 3 or 4",
      typicalCondenserFanCount: 4,
      fanLayoutPattern: "4_FANS_2X2_GRID",
      aerialFootprintMetrics: {
        lengthRangeFt: [14.0, 17.5],
        widthRangeFt: [7.0, 8.0],
        areaRangeSqFt: [100.0, 135.0],
        lengthRangeM: [4.27, 5.33],
        widthRangeM: [2.13, 2.44],
        areaRangeM2: [9.29, 12.54],
        aspectRatioRange: [1.90, 2.30]
      },
      weightLbs: [2900, 4200],
      weightKg: [1315, 1905],
      application: "Department stores, movie theaters, warehouse distribution offices, large multi-tenant buildings."
    },
    {
      tierId: "T40_50P",
      nominalTonnageRange: "40 - 50+ Tons",
      tonnageList: [40.0, 50.0, 55.0],
      btuPerHour: "480,000 - 660,000 BTU/h",
      coolingCircuits: "4 to 6",
      typicalCondenserFanCount: [4, 6],
      fanLayoutPattern: "4_OR_6_FANS_2X2_OR_2X3_GRID_WITH_V_BANK_COILS",
      aerialFootprintMetrics: {
        lengthRangeFt: [16.5, 22.5],
        widthRangeFt: [7.3, 8.5],
        areaRangeSqFt: [125.0, 185.0],
        lengthRangeM: [5.03, 6.86],
        widthRangeM: [2.23, 2.59],
        areaRangeM2: [11.61, 17.19],
        aspectRatioRange: [2.10, 2.70]
      },
      weightLbs: [4200, 7200],
      weightKg: [1905, 3266],
      application: "Industrial facilities, hospital annexes, institutional buildings, university facilities, convention spaces."
    }
  ],

  // =========================================================================
  // 2. BRAND-SPECIFIC MODELS & PHYSICAL SPECIFICATION CATALOG
  // =========================================================================
  brands: {
    carrier: {
      brandName: "Carrier",
      parentGroup: "Carrier Global Corporation",
      primaryColors: {
        factoryFinish: "Carrier Warm Neutral Gray / Putty (Pantone Warm Gray 1C / RAL 7032)",
        reflectanceProfile: "Semi-gloss baked enamel, fades to chalky beige-white after 10+ years"
      },
      productFamilies: [
        {
          series: "WeatherMaster 48/50HC",
          efficiencyTier: "High Efficiency (IEER up to 14.5+)",
          models: [
            {
              tonnage: 3.0,
              modelCode: "48HC*D04 / 50HC*D04",
              lengthInches: 74.4,
              widthInches: 46.5,
              heightInches: 38.9,
              lengthFt: 6.20,
              widthFt: 3.88,
              footprintSqFt: 24.03,
              lengthM: 1.89,
              widthM: 1.18,
              footprintM2: 2.23,
              fanCount: 1,
              fanDiameterIn: 22,
              fanPattern: "Single top-discharge fan, offset corner opposite economizer hood",
              coilStyle: "Wrap-around C-shape copper/aluminum or Novation microchannel",
              curbCode: "CRCURB001A00"
            },
            {
              tonnage: 5.0,
              modelCode: "48HC*D06 / 50HC*D06",
              lengthInches: 74.4,
              widthInches: 46.5,
              heightInches: 42.9,
              lengthFt: 6.20,
              widthFt: 3.88,
              footprintSqFt: 24.03,
              lengthM: 1.89,
              widthM: 1.18,
              footprintM2: 2.23,
              fanCount: 1,
              fanDiameterIn: 24,
              fanPattern: "Single top-discharge fan",
              coilStyle: "Wrap-around C-shape microchannel (smooth reflective finish)",
              curbCode: "CRCURB001A00"
            },
            {
              tonnage: 7.5,
              modelCode: "48HC*D08 / 50HC*D08",
              lengthInches: 88.1,
              widthInches: 59.5,
              heightInches: 49.4,
              lengthFt: 7.34,
              widthFt: 4.96,
              footprintSqFt: 36.41,
              lengthM: 2.24,
              widthM: 1.51,
              footprintM2: 3.38,
              fanCount: 2,
              fanDiameterIn: 22,
              fanPattern: "2 fans in-line along condenser edge",
              coilStyle: "L-shape wrap-around condensing coil",
              curbCode: "CRCURB002A00"
            },
            {
              tonnage: 10.0,
              modelCode: "48HC*D11 / 50HC*D11",
              lengthInches: 88.1,
              widthInches: 59.5,
              heightInches: 49.4,
              lengthFt: 7.34,
              widthFt: 4.96,
              footprintSqFt: 36.41,
              lengthM: 2.24,
              widthM: 1.51,
              footprintM2: 3.38,
              fanCount: 2,
              fanDiameterIn: 24,
              fanPattern: "2 fans in-line along length axis",
              coilStyle: "Wrap-around condensing coil",
              curbCode: "CRCURB002A00"
            },
            {
              tonnage: 12.5,
              modelCode: "48HC*D14 / 50HC*D14",
              lengthInches: 115.1,
              widthInches: 59.5,
              heightInches: 49.4,
              lengthFt: 9.59,
              widthFt: 4.96,
              footprintSqFt: 47.57,
              lengthM: 2.92,
              widthM: 1.51,
              footprintM2: 4.42,
              fanCount: 2,
              fanDiameterIn: 26,
              fanPattern: "2 fans in-line with extended compressor compartment",
              coilStyle: "Wrap-around rectangular bank",
              curbCode: "CRCURB003A00"
            },
            {
              tonnage: 15.0,
              modelCode: "48HC*D17 / 50HC*D17",
              lengthInches: 127.8,
              widthInches: 58.7,
              heightInches: 52.3,
              lengthFt: 10.65,
              widthFt: 4.89,
              footprintSqFt: 52.08,
              lengthM: 3.25,
              widthM: 1.49,
              footprintM2: 4.84,
              fanCount: 2,
              fanDiameterIn: 26,
              fanPattern: "2 large axial fans centered along condenser chamber",
              coilStyle: "Dual-row wrap-around Novation microchannel",
              curbCode: "CRCURB004A00"
            },
            {
              tonnage: 20.0,
              modelCode: "48HC*D24 / 50HC*D24",
              lengthInches: 141.5,
              widthInches: 71.5,
              heightInches: 60.3,
              lengthFt: 11.79,
              widthFt: 5.96,
              footprintSqFt: 70.27,
              lengthM: 3.59,
              widthM: 1.82,
              footprintM2: 6.53,
              fanCount: 3,
              fanDiameterIn: 26,
              fanPattern: "3 fans in-line along condenser bank",
              coilStyle: "Wrap-around heavy duty MCHX",
              curbCode: "CRCURB005A00"
            },
            {
              tonnage: 25.0,
              modelCode: "48HC*D28 / 50HC*D28",
              lengthInches: 157.8,
              widthInches: 80.3,
              heightInches: 60.3,
              lengthFt: 13.15,
              widthFt: 6.69,
              footprintSqFt: 87.97,
              lengthM: 4.01,
              widthM: 2.04,
              footprintM2: 8.17,
              fanCount: 4,
              fanDiameterIn: 26,
              fanPattern: "4 fans in 2x2 grid in condenser deck",
              coilStyle: "Large multi-tier wrap-around coil",
              curbCode: "CRCURB006A00"
            }
          ]
        },
        {
          series: "WeatherSeries Commercial 48/50A-PG",
          efficiencyTier: "Large Commercial / Industrial (30 to 50 Tons)",
          models: [
            {
              tonnage: 35.0,
              modelCode: "48/50PG-035",
              lengthInches: 195.0,
              widthInches: 88.0,
              heightInches: 85.0,
              lengthFt: 16.25,
              widthFt: 7.33,
              footprintSqFt: 119.11,
              lengthM: 4.95,
              widthM: 2.24,
              footprintM2: 11.07,
              fanCount: 4,
              fanDiameterIn: 28,
              fanPattern: "4 fans in 2x2 grid over dual condenser bays",
              coilStyle: "V-bank coil design with center discharge",
              curbCode: "CRCURB008A00"
            },
            {
              tonnage: 50.0,
              modelCode: "48/50PG-050",
              lengthInches: 228.0,
              widthInches: 88.0,
              heightInches: 96.0,
              lengthFt: 19.00,
              widthFt: 7.33,
              footprintSqFt: 139.27,
              lengthM: 5.79,
              widthM: 2.24,
              footprintM2: 12.94,
              fanCount: 6,
              fanDiameterIn: 28,
              fanPattern: "6 fans arranged in 2x3 grid",
              coilStyle: "Dual V-bank condenser coils flanking center exhaust plenum",
              curbCode: "CRCURB010A00"
            }
          ]
        }
      ],
      aerialDiagnosticFingerprint: {
        topViewGeometry: "Elongated rectangle with distinctive split-roof panel design: solid flat compressor cover vs open-mesh condenser deck.",
        fanRecess: "Fan orifices feature deep stamped bell-mouth venturis casting circular drop-shadows even under direct noon sun.",
        economizerHood: "Horizontal fresh air hood projects 14-22 inches from return end, with angled hood overhang easily detected via shadow analysis.",
        flueVentLocation: "Gas heat models (48-series) feature a small square metal exhaust cap located near the middle perimeter service panel."
      }
    },

    trane: {
      brandName: "Trane",
      parentGroup: "Trane Technologies",
      primaryColors: {
        factoryFinish: "Trane Slate Gray / Forest Slate Green-Gray (RAL 7005 / Cool Charcoal Gray)",
        reflectanceProfile: "Low-to-medium specular gloss; retains distinctive greenish-slate dark hue under RGB aerial imaging"
      },
      productFamilies: [
        {
          series: "Precedent (YC* / TC*)",
          efficiencyTier: "Light-to-Mid Commercial (3 to 10 Tons)",
          models: [
            {
              tonnage: 3.0,
              modelCode: "YSC036 / TSC036",
              lengthInches: 88.0,
              widthInches: 45.0,
              heightInches: 36.0,
              lengthFt: 7.33,
              widthFt: 3.75,
              footprintSqFt: 27.49,
              lengthM: 2.24,
              widthM: 1.14,
              footprintM2: 2.55,
              fanCount: 1,
              fanDiameterIn: 24,
              fanPattern: "1 fan placed at condenser end",
              coilStyle: "Wrap-around microchannel with rounded cabinet corners",
              curbCode: "BAYCURB042"
            },
            {
              tonnage: 5.0,
              modelCode: "YSC060 / TSC060",
              lengthInches: 88.0,
              widthInches: 52.8,
              heightInches: 41.0,
              lengthFt: 7.33,
              widthFt: 4.40,
              footprintSqFt: 32.25,
              lengthM: 2.24,
              widthM: 1.34,
              footprintM2: 3.00,
              fanCount: 1,
              fanDiameterIn: 26,
              fanPattern: "1 large propeller fan",
              coilStyle: "U-shaped condenser coil enclosing end",
              curbCode: "BAYCURB043"
            },
            {
              tonnage: 8.5,
              modelCode: "YSC102 / TSC102",
              lengthInches: 88.0,
              widthInches: 65.0,
              heightInches: 45.0,
              lengthFt: 7.33,
              widthFt: 5.42,
              footprintSqFt: 39.73,
              lengthM: 2.24,
              widthM: 1.65,
              footprintM2: 3.69,
              fanCount: 2,
              fanDiameterIn: 24,
              fanPattern: "2 fans in-line along condenser section",
              coilStyle: "Dual-circuit wrap-around coil",
              curbCode: "BAYCURB045"
            },
            {
              tonnage: 10.0,
              modelCode: "YSC120 / TSC120",
              lengthInches: 99.5,
              widthInches: 65.0,
              heightInches: 49.0,
              lengthFt: 8.29,
              widthFt: 5.42,
              footprintSqFt: 44.93,
              lengthM: 2.53,
              widthM: 1.65,
              footprintM2: 4.17,
              fanCount: 2,
              fanDiameterIn: 26,
              fanPattern: "2 fans in-line",
              coilStyle: "U-shaped coil with corner radiused casing",
              curbCode: "BAYCURB046"
            }
          ]
        },
        {
          series: "Voyager (YC* / TC* / TE*)",
          efficiencyTier: "Commercial Workhorse (12.5 to 25 Tons)",
          models: [
            {
              tonnage: 12.5,
              modelCode: "YCD150 / TCD150",
              lengthInches: 125.0,
              widthInches: 88.0,
              heightInches: 54.0,
              lengthFt: 10.42,
              widthFt: 7.33,
              footprintSqFt: 76.38,
              lengthM: 3.18,
              widthM: 2.24,
              footprintM2: 7.10,
              fanCount: 2,
              fanDiameterIn: 28,
              fanPattern: "2 large axial fans centered on condenser half",
              coilStyle: "Heavy wrap-around coil with hail-guard louvers",
              curbCode: "BAYCURB025"
            },
            {
              tonnage: 17.5,
              modelCode: "YCD210 / TCD210",
              lengthInches: 135.0,
              widthInches: 88.0,
              heightInches: 62.0,
              lengthFt: 11.25,
              widthFt: 7.33,
              footprintSqFt: 82.46,
              lengthM: 3.43,
              widthM: 2.24,
              footprintM2: 7.66,
              fanCount: 3,
              fanDiameterIn: 26,
              fanPattern: "3 fans in-line or staggered along length",
              coilStyle: "Wrap-around multi-bank coil",
              curbCode: "BAYCURB026"
            },
            {
              tonnage: 25.0,
              modelCode: "YCD300 / TCD300",
              lengthInches: 144.0,
              widthInches: 88.0,
              heightInches: 68.0,
              lengthFt: 12.00,
              widthFt: 7.33,
              footprintSqFt: 87.96,
              lengthM: 3.66,
              widthM: 2.24,
              footprintM2: 8.17,
              fanCount: 4,
              fanDiameterIn: 28,
              fanPattern: "4 fans in 2x2 grid pattern",
              coilStyle: "Full end-cap dual-circuit wrap-around coil",
              curbCode: "BAYCURB027"
            }
          ]
        },
        {
          series: "IntelliPak (SAHF / SEHF)",
          efficiencyTier: "Heavy Commercial / Applied (30 to 50+ Tons)",
          models: [
            {
              tonnage: 30.0,
              modelCode: "SEHF-030",
              lengthInches: 182.0,
              widthInches: 90.0,
              heightInches: 82.0,
              lengthFt: 15.17,
              widthFt: 7.50,
              footprintSqFt: 113.78,
              lengthM: 4.62,
              widthM: 2.29,
              footprintM2: 10.58,
              fanCount: 4,
              fanDiameterIn: 30,
              fanPattern: "4 fans in 2x2 grid flanked by V-bank coils",
              coilStyle: "Dual V-bank condenser coils angled upward",
              curbCode: "BAYCURB050"
            },
            {
              tonnage: 50.0,
              modelCode: "SEHF-050",
              lengthInches: 236.0,
              widthInches: 90.0,
              heightInches: 94.0,
              lengthFt: 19.67,
              widthFt: 7.50,
              footprintSqFt: 147.53,
              lengthM: 6.00,
              widthM: 2.29,
              footprintM2: 13.74,
              fanCount: 6,
              fanDiameterIn: 30,
              fanPattern: "6 fans arranged in 2x3 matrix along central top spine",
              coilStyle: "Longitudinal V-bank microchannel condenser coils",
              curbCode: "BAYCURB055"
            }
          ]
        }
      ],
      aerialDiagnosticFingerprint: {
        topViewGeometry: "Solid monolithic cabinet profile with rounded corner posts on Precedent series; square-corner structural base rails on Voyager.",
        colorSignature: "Distinct cool greenish-gray cast (low green/blue ratio against white roofing membrane).",
        fanGuards: "Heavy concentric circular wire grills with prominent center motor hub disk casting a dark 'bullseye' shadow pattern.",
        curbFootprintStability: "Trane is notorious for curb longevity (Precedent lines designed to drop onto 1989-era Voyager curbs using BAYCURB adapter frames)."
      }
    },

    lennox: {
      brandName: "Lennox",
      parentGroup: "Lennox International",
      primaryColors: {
        factoryFinish: "Warm Almond Beige (legacy 1990-2015) to Cool Platinum Light Gray (Model L / current)",
        reflectanceProfile: "Older units show high yellow-beige hue with brown oxidation spots; modern units show very bright specular top finish"
      },
      productFamilies: [
        {
          series: "Landmark (KGA / KCA) & Raider",
          efficiencyTier: "Standard Commercial Replacement (3 to 25 Tons)",
          models: [
            {
              tonnage: 4.0,
              modelCode: "KGA048 / KCA048",
              lengthInches: 77.0,
              widthInches: 47.0,
              heightInches: 38.0,
              lengthFt: 6.42,
              widthFt: 3.92,
              footprintSqFt: 25.17,
              lengthM: 1.96,
              widthM: 1.19,
              footprintM2: 2.33,
              fanCount: 1,
              fanDiameterIn: 24,
              fanPattern: "1 single fan top discharge",
              coilStyle: "L-shaped condenser coil",
              curbCode: "LAR048"
            },
            {
              tonnage: 7.5,
              modelCode: "KGA090 / KCA090",
              lengthInches: 90.0,
              widthInches: 60.0,
              heightInches: 44.0,
              lengthFt: 7.50,
              widthFt: 5.00,
              footprintSqFt: 37.50,
              lengthM: 2.29,
              widthM: 1.52,
              footprintM2: 3.48,
              fanCount: 2,
              fanDiameterIn: 24,
              fanPattern: "2 fans in-line",
              coilStyle: "Wrap-around fin/tube or Enviro-Coil",
              curbCode: "LAR090"
            },
            {
              tonnage: 10.0,
              modelCode: "KGA120 / KCA120",
              lengthInches: 99.0,
              widthInches: 60.0,
              heightInches: 44.0,
              lengthFt: 8.25,
              widthFt: 5.00,
              footprintSqFt: 41.25,
              lengthM: 2.51,
              widthM: 1.52,
              footprintM2: 3.83,
              fanCount: 2,
              fanDiameterIn: 26,
              fanPattern: "2 fans in-line along outer casing",
              coilStyle: "Wrap-around aluminum fin/copper tube",
              curbCode: "LAR120"
            },
            {
              tonnage: 15.0,
              modelCode: "KGA180 / KCA180",
              lengthInches: 132.0,
              widthInches: 68.0,
              heightInches: 52.0,
              lengthFt: 11.00,
              widthFt: 5.67,
              footprintSqFt: 62.37,
              lengthM: 3.35,
              widthM: 1.73,
              footprintM2: 5.79,
              fanCount: 2,
              fanDiameterIn: 28,
              fanPattern: "2 large diameter fans",
              coilStyle: "Enviro-Coil flat face condenser",
              curbCode: "LAR180"
            },
            {
              tonnage: 25.0,
              modelCode: "KGA300 / KCA300",
              lengthInches: 145.0,
              widthInches: 82.0,
              heightInches: 60.0,
              lengthFt: 12.08,
              widthFt: 6.83,
              footprintSqFt: 82.51,
              lengthM: 3.68,
              widthM: 2.08,
              footprintM2: 7.66,
              fanCount: 4,
              fanDiameterIn: 28,
              fanPattern: "4 fans in 2x2 rectangular formation",
              coilStyle: "Dual wrap-around condenser coil banks",
              curbCode: "LAR300"
            }
          ]
        },
        {
          series: "Energence (LGH / LCH) & Model L",
          efficiencyTier: "Premium Ultra-High Efficiency (IEER up to 19.3)",
          models: [
            {
              tonnage: 12.5,
              modelCode: "LGH150 / LCH150",
              lengthInches: 110.0,
              widthInches: 60.0,
              heightInches: 47.0,
              lengthFt: 9.17,
              widthFt: 5.00,
              footprintSqFt: 45.85,
              lengthM: 2.80,
              widthM: 1.52,
              footprintM2: 4.26,
              fanCount: 2,
              fanDiameterIn: 26,
              fanPattern: "2 fans in-line with aerodynamic discharge cowls",
              coilStyle: "Lennox Enviro-Coil all-aluminum microchannel",
              curbCode: "LER150"
            },
            {
              tonnage: 20.0,
              modelCode: "LGH240 / LCH240",
              lengthInches: 140.0,
              widthInches: 75.0,
              heightInches: 56.0,
              lengthFt: 11.67,
              widthFt: 6.25,
              footprintSqFt: 72.94,
              lengthM: 3.56,
              widthM: 1.91,
              footprintM2: 6.80,
              fanCount: 3,
              fanDiameterIn: 26,
              fanPattern: "3 fans in-line longitudinal layout",
              coilStyle: "Multi-circuit Enviro-Coil",
              curbCode: "LER240"
            },
            {
              tonnage: 30.0,
              modelCode: "LGH360 / LCH360",
              lengthInches: 188.0,
              widthInches: 88.0,
              heightInches: 74.0,
              lengthFt: 15.67,
              widthFt: 7.33,
              footprintSqFt: 114.86,
              lengthM: 4.78,
              widthM: 2.24,
              footprintM2: 10.71,
              fanCount: 4,
              fanDiameterIn: 28,
              fanPattern: "4 fans in 2x2 grid with center acoustic partition",
              coilStyle: "V-arranged Enviro-Coil banks",
              curbCode: "LER360"
            },
            {
              tonnage: 50.0,
              modelCode: "LGH600 / LCH600",
              lengthInches: 242.0,
              widthInches: 88.0,
              heightInches: 88.0,
              lengthFt: 20.17,
              widthFt: 7.33,
              footprintSqFt: 147.85,
              lengthM: 6.15,
              widthM: 2.24,
              footprintM2: 13.78,
              fanCount: 6,
              fanDiameterIn: 30,
              fanPattern: "6 fans arranged in 2x3 grid",
              coilStyle: "Dual V-bank condenser array",
              curbCode: "LER600"
            }
          ]
        }
      ],
      aerialDiagnosticFingerprint: {
        topViewGeometry: "Clean stamped panels with cross-break drainage folds pressed into sheet metal tops to prevent standing water.",
        colorSignature: "Older Lennox units (10-25 yrs) display pronounced warm yellow/tan/almond color tones, very distinct from Carrier or Trane gray.",
        coilSignature: "Enviro-Coil microchannel arrays reflect bright diffuse silver without dark gaps between fin rows.",
        cornerDetails: "Rigid corner lifting lugs painted yellow or bare galvalume clearly visible at top corners."
      }
    },

    york: {
      brandName: "York / Johnson Controls",
      parentGroup: "Johnson Controls International (JCI)",
      primaryColors: {
        factoryFinish: "Desert Sandstone / Warm Buff (legacy) to Storm Gray (RAL 7035 / modern)",
        reflectanceProfile: "Embossed roof panels cause distinct diagonal 'X' reflection pattern under satellite lighting"
      },
      productFamilies: [
        {
          series: "Predator (ZF / ZR / ZH)",
          efficiencyTier: "Mid-Efficiency Light Commercial (3 to 12.5 Tons)",
          models: [
            {
              tonnage: 4.0,
              modelCode: "ZF048 / ZR048",
              lengthInches: 78.0,
              widthInches: 44.5,
              heightInches: 38.0,
              lengthFt: 6.50,
              widthFt: 3.71,
              footprintSqFt: 24.11,
              lengthM: 1.98,
              widthM: 1.13,
              footprintM2: 2.24,
              fanCount: 1,
              fanDiameterIn: 22,
              fanPattern: "1 top discharge fan offset toward coil side",
              coilStyle: "L-shaped wrap-around coil",
              curbCode: "1RC0451"
            },
            {
              tonnage: 7.5,
              modelCode: "ZF090 / ZR090",
              lengthInches: 89.0,
              widthInches: 59.0,
              heightInches: 44.0,
              lengthFt: 7.42,
              widthFt: 4.92,
              footprintSqFt: 36.51,
              lengthM: 2.26,
              widthM: 1.50,
              footprintM2: 3.39,
              fanCount: 2,
              fanDiameterIn: 24,
              fanPattern: "2 fans in-line along condenser length",
              coilStyle: "C-shaped wrap-around coil with stamped coil guard",
              curbCode: "1RC0452"
            },
            {
              tonnage: 10.0,
              modelCode: "ZF120 / ZR120",
              lengthInches: 89.0,
              widthInches: 59.0,
              heightInches: 49.0,
              lengthFt: 7.42,
              widthFt: 4.92,
              footprintSqFt: 36.51,
              lengthM: 2.26,
              widthM: 1.50,
              footprintM2: 3.39,
              fanCount: 2,
              fanDiameterIn: 24,
              fanPattern: "2 fans in-line",
              coilStyle: "Wrap-around microchannel or round-tube plate-fin",
              curbCode: "1RC0452"
            },
            {
              tonnage: 12.5,
              modelCode: "ZF150 / ZR150",
              lengthInches: 105.0,
              widthInches: 59.0,
              heightInches: 49.0,
              lengthFt: 8.75,
              widthFt: 4.92,
              footprintSqFt: 43.05,
              lengthM: 2.67,
              widthM: 1.50,
              footprintM2: 4.00,
              fanCount: 2,
              fanDiameterIn: 26,
              fanPattern: "2 fans in-line with extended blower cabinet",
              coilStyle: "Wrap-around coil",
              curbCode: "1RC0453"
            }
          ]
        },
        {
          series: "Sunline / Sun Choice / Sun Premier",
          efficiencyTier: "Standard to High Commercial (15 to 50 Tons)",
          models: [
            {
              tonnage: 17.5,
              modelCode: "ZJ210 / ZR210",
              lengthInches: 138.0,
              widthInches: 78.0,
              heightInches: 58.0,
              lengthFt: 11.50,
              widthFt: 6.50,
              footprintSqFt: 74.75,
              lengthM: 3.51,
              widthM: 1.98,
              footprintM2: 6.95,
              fanCount: 3,
              fanDiameterIn: 26,
              fanPattern: "3 fans longitudinal or 2x2 offset",
              coilStyle: "Microchannel coil banks with louvered sheet guards",
              curbCode: "1RC0456"
            },
            {
              tonnage: 25.0,
              modelCode: "ZJ300 / ZR300",
              lengthInches: 148.0,
              widthInches: 84.0,
              heightInches: 62.0,
              lengthFt: 12.33,
              widthFt: 7.00,
              footprintSqFt: 86.31,
              lengthM: 3.76,
              widthM: 2.13,
              footprintM2: 8.02,
              fanCount: 4,
              fanDiameterIn: 28,
              fanPattern: "4 fans in 2x2 rectangular matrix",
              coilStyle: "Dual-bank wrap-around coil array",
              curbCode: "1RC0458"
            },
            {
              tonnage: 35.0,
              modelCode: "Premier 035",
              lengthInches: 192.0,
              widthInches: 88.0,
              heightInches: 84.0,
              lengthFt: 16.00,
              widthFt: 7.33,
              footprintSqFt: 117.28,
              lengthM: 4.88,
              widthM: 2.24,
              footprintM2: 10.93,
              fanCount: 4,
              fanDiameterIn: 30,
              fanPattern: "4 fans in 2x2 matrix flanking central service spine",
              coilStyle: "V-bank condenser coils angled at 45 degrees",
              curbCode: "1RC0462"
            },
            {
              tonnage: 50.0,
              modelCode: "Premier 050",
              lengthInches: 232.0,
              widthInches: 88.0,
              heightInches: 92.0,
              lengthFt: 19.33,
              widthFt: 7.33,
              footprintSqFt: 141.69,
              lengthM: 5.89,
              widthM: 2.24,
              footprintM2: 13.19,
              fanCount: 6,
              fanDiameterIn: 30,
              fanPattern: "6 fans arranged in 2x3 matrix",
              coilStyle: "Dual V-bank condenser arrays with top discharge",
              curbCode: "1RC0465"
            }
          ]
        }
      ],
      aerialDiagnosticFingerprint: {
        topViewGeometry: "Prominent embossed roof cross-breaks (large embossed diagonal creases visible in each section panel) creating structural rigidity.",
        fanStyle: "Direct-drive propeller fans under radial-spoke spider guards. Deep venturi ring casts dark shadow rings.",
        serviceDoors: "Single-point latch handles along longitudinal edge; compressor compartment solid top panel with zero perforations.",
        curbFootprintStability: "Legacy Sunline curbs (dating back to 1990s) directly accept newer Predator and Sun Choice units without transition curbs in 6.5-12.5T ranges."
      }
    },

    daikin: {
      brandName: "Daikin / McQuay",
      parentGroup: "Daikin Applied Americas",
      primaryColors: {
        factoryFinish: "Platinum Light Gray / Off-White (RAL 9002 / Crisp Light Industrial Gray)",
        reflectanceProfile: "High albedo (>0.60 solar reflectance), very bright white-gray appearance from aerial satellite imagery"
      },
      productFamilies: [
        {
          series: "Rebel (DPS)",
          efficiencyTier: "Commercial Inverter Variable Speed (IEER up to 20.6)",
          models: [
            {
              tonnage: 5.0,
              modelCode: "DPS005",
              lengthInches: 85.0,
              widthInches: 48.0,
              heightInches: 42.0,
              lengthFt: 7.08,
              widthFt: 4.00,
              footprintSqFt: 28.32,
              lengthM: 2.16,
              widthM: 1.22,
              footprintM2: 2.64,
              fanCount: 1,
              fanDiameterIn: 26,
              fanPattern: "1 large ECM swept-wing condenser fan",
              coilStyle: "Curved microchannel condenser coil",
              curbCode: "DKCURB05"
            },
            {
              tonnage: 10.0,
              modelCode: "DPS010",
              lengthInches: 102.0,
              widthInches: 62.0,
              heightInches: 48.0,
              lengthFt: 8.50,
              widthFt: 5.17,
              footprintSqFt: 43.95,
              lengthM: 2.59,
              widthM: 1.57,
              footprintM2: 4.07,
              fanCount: 2,
              fanDiameterIn: 26,
              fanPattern: "2 fans in-line ECM modulation",
              coilStyle: "Wrap-around microchannel coil bank",
              curbCode: "DKCURB10"
            },
            {
              tonnage: 15.0,
              modelCode: "DPS015",
              lengthInches: 122.0,
              widthInches: 70.0,
              heightInches: 54.0,
              lengthFt: 10.17,
              widthFt: 5.83,
              footprintSqFt: 59.29,
              lengthM: 3.10,
              widthM: 1.78,
              footprintM2: 5.52,
              fanCount: 2,
              fanDiameterIn: 28,
              fanPattern: "2 large swept-wing fans",
              coilStyle: "L-shaped microchannel coil",
              curbCode: "DKCURB15"
            },
            {
              tonnage: 25.0,
              modelCode: "DPS025",
              lengthInches: 162.0,
              widthInches: 84.0,
              heightInches: 62.0,
              lengthFt: 13.50,
              widthFt: 7.00,
              footprintSqFt: 94.50,
              lengthM: 4.11,
              widthM: 2.13,
              footprintM2: 8.76,
              fanCount: 4,
              fanDiameterIn: 28,
              fanPattern: "4 fans in 2x2 grid",
              coilStyle: "Dual V-bank microchannel condenser",
              curbCode: "DKCURB25"
            }
          ]
        },
        {
          series: "Maverick II / Applied RoofPak",
          efficiencyTier: "Heavy Applied Rooftop (20 to 50+ Tons)",
          models: [
            {
              tonnage: 30.0,
              modelCode: "MPS030",
              lengthInches: 198.0,
              widthInches: 88.0,
              heightInches: 86.0,
              lengthFt: 16.50,
              widthFt: 7.33,
              footprintSqFt: 120.95,
              lengthM: 5.03,
              widthM: 2.24,
              footprintM2: 11.27,
              fanCount: 4,
              fanDiameterIn: 30,
              fanPattern: "4 fans in 2x2 grid with center coil intake",
              coilStyle: "V-bank condenser coil module",
              curbCode: "DKCURB30"
            },
            {
              tonnage: 50.0,
              modelCode: "MPS050",
              lengthInches: 246.0,
              widthInches: 96.0,
              heightInches: 94.0,
              lengthFt: 20.50,
              widthFt: 8.00,
              footprintSqFt: 164.00,
              lengthM: 6.25,
              widthM: 2.44,
              footprintM2: 15.25,
              fanCount: 6,
              fanDiameterIn: 30,
              fanPattern: "6 fans arranged in 2x3 matrix",
              coilStyle: "Dual longitudinal V-bank condenser arrays",
              curbCode: "DKCURB50"
            }
          ]
        }
      ],
      aerialDiagnosticFingerprint: {
        topViewGeometry: "Ultra-clean geometric silhouette with crisp bright white finish and zero external plumbing/conduit on top deck.",
        fanDetails: "Black aerodynamic composite fan blades visible through wide-spaced wire finger guards; dark center contrast against light cabinet.",
        refrigerantInnovation: "Primary pioneer in R-32 adoption in commercial package equipment across the US.",
        economizerHousing: "Fully integrated internal economizer dampers; minimal external hood protrusion compared to legacy Carrier or Trane."
      }
    },

    aaon: {
      brandName: "AAON",
      parentGroup: "AAON Inc. (Tulsa, OK)",
      primaryColors: {
        factoryFinish: "Mill-Finish Stucco Embossed Galvalume / Natural Aluminum (or Polyurethane Light Slate Gray)",
        reflectanceProfile: "Extreme metallic sheen and specular glare on unpainted aluminum panels; rigid double-wall structural framework"
      },
      productFamilies: [
        {
          series: "RQ Series",
          efficiencyTier: "Compact High-End Packaged (2 to 6 Tons)",
          models: [
            {
              tonnage: 3.0,
              modelCode: "RQ-003",
              lengthInches: 74.0,
              widthInches: 48.0,
              heightInches: 38.0,
              lengthFt: 6.17,
              widthFt: 4.00,
              footprintSqFt: 24.68,
              lengthM: 1.88,
              widthM: 1.22,
              footprintM2: 2.29,
              fanCount: 1,
              fanDiameterIn: 24,
              fanPattern: "1 top discharge fan",
              coilStyle: "Flat panel copper/aluminum with heavy louver guards",
              curbCode: "RQ-CURB-03"
            },
            {
              tonnage: 5.0,
              modelCode: "RQ-005",
              lengthInches: 86.0,
              widthInches: 52.0,
              heightInches: 44.0,
              lengthFt: 7.17,
              widthFt: 4.33,
              footprintSqFt: 31.05,
              lengthM: 2.18,
              widthM: 1.32,
              footprintM2: 2.88,
              fanCount: 1,
              fanDiameterIn: 26,
              fanPattern: "1 heavy-duty axial fan",
              coilStyle: "Wrap-around heavy industrial copper tube/aluminum fin",
              curbCode: "RQ-CURB-05"
            }
          ]
        },
        {
          series: "RN Series",
          efficiencyTier: "Heavy Commercial Custom / Double-Wall Polyurethane (6 to 50+ Tons)",
          models: [
            {
              tonnage: 10.0,
              modelCode: "RN-010",
              lengthInches: 111.0,
              widthInches: 80.0,
              heightInches: 56.0,
              lengthFt: 9.25,
              widthFt: 6.67,
              footprintSqFt: 61.70,
              lengthM: 2.82,
              widthM: 2.03,
              footprintM2: 5.72,
              fanCount: 2,
              fanDiameterIn: 26,
              fanPattern: "2 fans in-line or angled V-mount",
              coilStyle: "Heavy copper tube/aluminum fin with mechanical louvered protection",
              curbCode: "RN-CURB-10"
            },
            {
              tonnage: 15.0,
              modelCode: "RN-015",
              lengthInches: 135.0,
              widthInches: 82.0,
              heightInches: 62.0,
              lengthFt: 11.25,
              widthFt: 6.83,
              footprintSqFt: 76.84,
              lengthM: 3.43,
              widthM: 2.08,
              footprintM2: 7.14,
              fanCount: 2,
              fanDiameterIn: 28,
              fanPattern: "2 large high-efficiency fans",
              coilStyle: "V-bank condenser coil module",
              curbCode: "RN-CURB-15"
            },
            {
              tonnage: 25.0,
              modelCode: "RN-025",
              lengthInches: 165.0,
              widthInches: 86.0,
              heightInches: 72.0,
              lengthFt: 13.75,
              widthFt: 7.17,
              footprintSqFt: 98.59,
              lengthM: 4.19,
              widthM: 2.18,
              footprintM2: 9.13,
              fanCount: 4,
              fanDiameterIn: 28,
              fanPattern: "4 fans in 2x2 grid over dual V-bank condenser",
              coilStyle: "Deep dual V-bank copper tube coils",
              curbCode: "RN-CURB-25"
            },
            {
              tonnage: 40.0,
              modelCode: "RN-040",
              lengthInches: 218.0,
              widthInches: 96.0,
              heightInches: 88.0,
              lengthFt: 18.17,
              widthFt: 8.00,
              footprintSqFt: 145.36,
              lengthM: 5.54,
              widthM: 2.44,
              footprintM2: 13.52,
              fanCount: 6,
              fanDiameterIn: 30,
              fanPattern: "6 fans in 2x3 grid with walk-in service compartment",
              coilStyle: "Quad V-bank condenser coil section",
              curbCode: "RN-CURB-40"
            },
            {
              tonnage: 50.0,
              modelCode: "RN-050",
              lengthInches: 258.0,
              widthInches: 100.0,
              heightInches: 96.0,
              lengthFt: 21.50,
              widthFt: 8.33,
              footprintSqFt: 179.10,
              lengthM: 6.55,
              widthM: 2.54,
              footprintM2: 16.64,
              fanCount: 6,
              fanDiameterIn: 30,
              fanPattern: "6 heavy-duty fans in 2x3 grid",
              coilStyle: "Full longitudinal multi-tier V-bank coils",
              curbCode: "RN-CURB-50"
            }
          ]
        }
      ],
      aerialDiagnosticFingerprint: {
        topViewGeometry: "Wider aspect ratio than commodity RTUs (typically 80-100 inches wide even at lower tonnage). Rigid double-wall thermal break construction.",
        metallicReflectance: "Unpainted stucco-embossed aluminum or Galvalume roof skin reflects sun intensely, standing out dramatically against dark EPDM or gravel roofs.",
        hingedDoorsAndLatches: "Visible external stainless steel door hinges and quarter-turn latch lines along the entire maintenance side.",
        condenserGeometry: "Prominent open-air V-bank condenser cavity with visible central drain trough running down the center.",
        energyRecoveryWheel: "RN units frequently feature an extended blower section housing an AAONAIRE total energy recovery wheel, creating a 3-4 ft elongation of the cabinet."
      }
    }
  },

  // =========================================================================
  // 3. CONDENSER FAN RECOGNITION & AERIAL PHOTOGRAMMETRY RULES
  // =========================================================================
  fanRecognitionRules: {
    resolutionRequirements: {
      minimumGSD: "7.5 cm/pixel (satellite super-resolution or high-res aerial orthophoto)",
      optimalGSD: "3.0 - 5.0 cm/pixel (drone mapping or low-altitude aerial survey)",
      measurableFeatures: [
        "Outer venturi cowl rim diameter",
        "Inter-fan center-to-center pitch distance",
        "Condenser compartment area vs total unit footprint area",
        "Number of discrete shadow voids inside top discharge orifices"
      ]
    },

    layoutClassifications: [
      {
        patternId: "PATTERN_1_FAN",
        label: "Single Condenser Fan (Center or Corner Offset)",
        fanCount: 1,
        typicalTonnage: "3 to 6 Tons (Light Commercial)",
        tonnageConfidenceScore: 0.92,
        shadowCharacteristics: "Single deep circular shadow void (22-26 inches diameter) positioned on one side of unit.",
        brandVariations: {
          carrier: "Mounted on the right side of the unit; economizer hood on opposite corner.",
          trane: "Corner-mounted or centered in condenser cavity with distinctive rounded corner cap.",
          lennox: "Flush-mount wire grille; fan hub sits slightly below the cabinet top edge.",
          york: "Located above L-shaped coil on left/front quadrant.",
          aaon: "Centered over open coil chamber; cast aluminum or swept-blade fan."
        }
      },
      {
        patternId: "PATTERN_2_FANS_INLINE",
        label: "Dual Condenser Fans In-Line (Longitudinal Axis)",
        fanCount: 2,
        typicalTonnage: "7.5 to 15 Tons (Standard Commercial Workhorse)",
        tonnageConfidenceScore: 0.88,
        shadowCharacteristics: "Two identical circular shadow orifices spaced 28-36 inches center-to-center along length axis.",
        stagingSignatures: "In part-load satellite captures (cool weather), one fan blade may be static while the other spins (producing motion blur on one fan only).",
        brandVariations: {
          carrier: "Spaced along length of 88-inch or 115-inch cabinet; C-shape wrap coil.",
          trane: "Precedent 8.5-10T and Voyager 12.5T; prominent concentric wire rings.",
          lennox: "Landmark 7.5-12.5T; fans located adjacent to electrical service partition.",
          york: "Predator 7.5-12.5T; dual 24-inch cowls recessed into embossed roof deck.",
          aaon: "RN-010/015; separated by heavy structural center post."
        }
      },
      {
        patternId: "PATTERN_3_FANS_INLINE",
        label: "Triple Condenser Fans In-Line or Staggered",
        fanCount: 3,
        typicalTonnage: "15 to 20 Tons (High-Capacity Single Package)",
        tonnageConfidenceScore: 0.85,
        shadowCharacteristics: "Three circular shadow discs in a straight longitudinal row or slight zigzag arrangement.",
        brandVariations: {
          carrier: "WeatherMaster 48HC*20 (20 Ton) elongated condenser deck.",
          trane: "Voyager 17.5 Ton cabinet with 3 staged propeller fans.",
          lennox: "Energence 20 Ton; 3 direct-drive ECM fans with variable speed staging."
        }
      },
      {
        patternId: "PATTERN_4_FANS_2X2_GRID",
        label: "Quad Condenser Fans (2x2 Rectangular / Square Grid)",
        fanCount: 4,
        typicalTonnage: "20 to 35 Tons (Large Commercial)",
        tonnageConfidenceScore: 0.94,
        shadowCharacteristics: "Square or rectangular 2x2 matrix of four circular fan orifices occupying 35-50% of total roof footprint.",
        coilArchitecture: "Almost universally paired with dual condensing circuits or V-bank coil arrangements.",
        brandVariations: {
          carrier: "48HC*28 (25 Ton) and 48/50PG (35 Ton); dual independent refrigerant circuits.",
          trane: "Voyager 25T and IntelliPak 30T; robust dual-circuit condensing bank.",
          lennox: "Model L 25-30T; ultra-high efficiency dual V-bank.",
          york: "Premier 25-35T; 2x2 fan grid flanked by 45-degree angled coils.",
          aaon: "RN-025/030; deep central V-bank with wide catwalk space."
        }
      },
      {
        patternId: "PATTERN_6_FANS_2X3_GRID",
        label: "Sextuple Condenser Fans (2x3 Dual-Row Matrix)",
        fanCount: 6,
        typicalTonnage: "40 to 50+ Tons (Heavy Commercial / Applied)",
        tonnageConfidenceScore: 0.96,
        shadowCharacteristics: "Two parallel rows of three circular fans (6 total) spanning a length of 16 to 22 feet.",
        curbFootprintArea: ">130 sq ft (>12 m2)",
        brandVariations: {
          carrier: "WeatherSeries 50PG-050; 6 fans flanking center discharge.",
          trane: "IntelliPak 40-50T; 6 large 30-inch fans with individual motor mounts.",
          lennox: "Energence 50T; dual 3-fan banks with isolated compressor module.",
          york: "Sun Premier 50T; heavy structural base frame with 6 high-static fans.",
          aaon: "RN-040/050; massive double-wall unit with 6 direct-drive ECM fans."
        }
      }
    ]
  },

  // =========================================================================
  // 4. SATELLITE-BASED HEALTH, AGE & DEGRADATION TRIAGE CRITERIA
  // =========================================================================
  healthAndDegradationRules: {
    spectralIndices: {
      rustDetectionHue: "HSV Hue 10°-30° (Reddish-Orange/Brown) with Saturation > 0.40 against neutral paint",
      paintChalkingIndex: "Increase in diffuse brightness (+25% albedo) combined with loss of RGB saturation in factory pigment band",
      masticTarPondingIndex: "Near-black low reflectance (<0.08) perimeter ribbon around roof curb indicating asphalt patching / leak sealer"
    },

    healthTiers: [
      {
        tier: "TIER_1_PRISTINE",
        label: "Pristine / Recent Installation",
        estimatedAgeYears: "0 - 4 Years",
        refrigerantExpectation: "R-410A (late production) or R-454B / R-32 (2025+ compliant)",
        visualCues: [
          "Uniform OEM paint finish without chalking, streaks, or surface rust.",
          "High-contrast factory labels and serial tags visible on inspection hatch.",
          "Condenser coil fins show clean metallic specular reflection with zero fin roll.",
          "Roof curb perimeter flashing is clean, white/silver, with no black asphalt mastic smears.",
          "Zero debris, standing water, or staining around the base rails."
        ],
        actionRecommendation: "Maintain standard quarterly PM (filter changes, belt tensioning, electrical torque checks). No replacement action."
      },
      {
        tier: "TIER_2_MODERATE_WEAR",
        label: "Operational / Mid-Life",
        estimatedAgeYears: "5 - 11 Years",
        refrigerantExpectation: "R-410A (standard commercial baseline)",
        visualCues: [
          "Mild paint chalking on top deck panels due to UV exposure; slight loss of gloss.",
          "Minor dust/pollen accumulation along condenser coil intake face.",
          "Small localized surface rust around screw fasteners or hinge points.",
          "Curb sealant shows minor UV crazing but remains intact; no gross leak interventions.",
          "Fan cowls show minor weathering but zero structural degradation."
        ],
        actionRecommendation: "Ideal candidate for coil chemical cleaning, ECM condenser fan upgrades, economizer damper recalibration, and leak monitoring."
      },
      {
        tier: "TIER_3_AGING_DEGRADED",
        label: "Aging / Near End of Useful Life (High Opportunity)",
        estimatedAgeYears: "12 - 17 Years",
        refrigerantExpectation: "R-410A (early generation) or R-22 (legacy retrofit)",
        visualCues: [
          "Pronounced paint degradation; primer layer or bare galvanized metal exposed on top panels.",
          "Noticeable reddish-brown rust stains running down service doors and around fan deck seams.",
          "Condenser coils display dark patches (flattened fins from hail, acid rain pitting, or corrosion).",
          "Black mastic / liquid asphalt patches clearly visible around the roof curb base (evidence of water intrusion).",
          "Mismatched service door panels or improvised wire ties/screws visible from above."
        ],
        actionRecommendation: "Prime candidate for proactive equipment replacement proposal. Energy savings of 25-35% with new VAV/inverter units will justify CapEx before catastrophic compressor failure."
      },
      {
        tier: "TIER_4_CRITICAL_FAILURE_RISK",
        label: "Critical Condition / Obsolete / Severe Degradation",
        estimatedAgeYears: "18+ Years",
        refrigerantExpectation: "R-22 (strictly banned from virgin production) or discontinued early R-410A",
        visualCues: [
          "Severe surface oxidation, deep rust bubbling, rusted-through top cabinet panels.",
          "Condenser fan cowls heavily rusted, missing fan guards, or fan motors visibly seized/decentered.",
          "Extensive roof curb flashing failure; heavy black tar/torch-down patches surrounding entire curb perimeter.",
          "Severe hail destruction (crushed fins across >40% of coil area) or coil disintegrating from galvanic corrosion.",
          "Duct tape, makeshift sheet metal plates, or disconnected economizer hoods visible."
        ],
        actionRecommendation: "Immediate replacement required. Unit is an operational liability, energy sink (EER < 8.5), and subject to catastrophic shutdown. R-22 recharge costs exceed equipment value."
      }
    ],

    aerialCurbDiagnosticSignatures: [
      {
        signatureId: "TAR_MASTIC_RING",
        anomaly: "Black Asphaltic Mastic Perimeter Smear",
        interpretation: "Chronic roof curb flashing leak. Roofer has repeatedly applied asphalt emulsion or fibered aluminum mastic to stop building envelope leaks.",
        salesImpact: "High - curb replacement or curb adapter is mandatory; unit replacement solves both HVAC and structural leak liability simultaneously."
      },
      {
        signatureId: "ROOF_SAGGING_POND",
        anomaly: "Concentric Water Staining / Ponding Ring around RTU",
        interpretation: "Structural roof deck deflection or clogged roof scupper adjacent to heavy RTU load.",
        salesImpact: "Critical - requires structural engineer review or curb height extension during replacement."
      },
      {
        signatureId: "HAIL_STRIPING",
        anomaly: "Mottled Dark Bands on Condenser Coil Deck",
        interpretation: "Severe hailstorm damage crushing aluminum fins flat, blocking condensing airflow and driving high head pressures.",
        salesImpact: "Immediate insurance claim / equipment replacement trigger."
      }
    ]
  },

  // =========================================================================
  // 5. 2025-2026 HVAC SALES PLAYBOOK & REGULATORY ECONOMIC ARGUMENTARY
  // =========================================================================
  salesPlaybook2025_2026: {
    regulatoryMandate: {
      name: "EPA AIM Act (American Innovation and Manufacturing Act)",
      legislation: "40 CFR Part 84 - Phasedown of Hydrofluorocarbons (HFCs)",
      milestones: [
        {
          date: "January 1, 2024",
          impact: "HFC production and consumption quota reduced to 60% of historic baseline (a 40% reduction nationwide)."
        },
        {
          date: "January 1, 2025",
          impact: "Manufacture ban on residential and light commercial equipment (<65,000 BTU/h) using refrigerants with GWP > 700 (banning new R-410A units under 5.4 tons)."
        },
        {
          date: "January 1, 2026",
          impact: "Total installation and manufacturing cutoff for commercial rooftop packages (>65,000 BTU/h) with GWP > 700. All new commercial RTUs must utilize low-GWP A2L refrigerants."
        },
        {
          date: "January 1, 2029",
          impact: "HFC production slashed to 30% of baseline (70% cut). Virgin R-410A availability severely restricted; market prices projected at $250 - $400/lb."
        }
      ],
      refrigerantTransitionMap: {
        legacyBanned: [
          { name: "R-22", gwp: 1810, status: "Banned from virgin production since 2020; reclaimed supply scarce ($200-$350/lb field cost)" },
          { name: "R-410A", gwp: 2088, status: "Phased out for new equipment in 2025-2026; price increasing 300%+ due to AIM Act supply cuts" }
        ],
        newA2LStandards: [
          { name: "R-454B (Opteon XL41 / Puron Advance)", gwp: 466, safetyClass: "A2L (Mildly Flammable)", adoptedBy: ["Carrier", "Trane", "York / JCI", "Lennox"] },
          { name: "R-32", gwp: 675, safetyClass: "A2L (Mildly Flammable)", adoptedBy: ["Daikin Applied Americas"] }
        ]
      }
    },

    economicMetricsByTonnage: [
      {
        tonnageTier: "3 - 5 Tons",
        turnkeyReplacementCapEx: { minCost: 9500, maxCost: 14500, avgCostPerTon: 2600 },
        majorRepairCostCompressorCoil: { minCost: 3200, maxCost: 5800, avgCostPerTon: 950 },
        annualPreventiveMaintenanceCost: { minCost: 280, maxCost: 450, avgCostPerTon: 80 },
        refrigerantLeakRechargeCostR410A: { lbsPerCircuit: "8 - 14 lbs", typicalRechargeEventCost: "1,200 - 2,200 USD" },
        annualEnergySavingsNewVsAged: { kwhSavingsPerYear: "3,800 - 6,200 kWh", annualDollarSavings: "550 - 950 USD/yr" },
        paybackPeriodYears: "3.5 - 5.5 Years (with utility rebate & Section 179)"
      },
      {
        tonnageTier: "7.5 - 10 Tons",
        turnkeyReplacementCapEx: { minCost: 16500, maxCost: 24000, avgCostPerTon: 2200 },
        majorRepairCostCompressorCoil: { minCost: 4800, maxCost: 8500, avgCostPerTon: 750 },
        annualPreventiveMaintenanceCost: { minCost: 450, maxCost: 750, avgCostPerTon: 65 },
        refrigerantLeakRechargeCostR410A: { lbsPerCircuit: "14 - 24 lbs", typicalRechargeEventCost: "2,200 - 3,800 USD" },
        annualEnergySavingsNewVsAged: { kwhSavingsPerYear: "8,500 - 14,000 kWh", annualDollarSavings: "1,250 - 2,100 USD/yr" },
        paybackPeriodYears: "3.2 - 4.8 Years"
      },
      {
        tonnageTier: "12.5 - 15 Tons",
        turnkeyReplacementCapEx: { minCost: 24000, maxCost: 36000, avgCostPerTon: 2000 },
        majorRepairCostCompressorCoil: { minCost: 6500, maxCost: 12000, avgCostPerTon: 680 },
        annualPreventiveMaintenanceCost: { minCost: 650, maxCost: 1100, avgCostPerTon: 60 },
        refrigerantLeakRechargeCostR410A: { lbsPerCircuit: "22 - 36 lbs", typicalRechargeEventCost: "3,500 - 5,800 USD" },
        annualEnergySavingsNewVsAged: { kwhSavingsPerYear: "14,000 - 22,000 kWh", annualDollarSavings: "2,100 - 3,300 USD/yr" },
        paybackPeriodYears: "3.0 - 4.2 Years"
      },
      {
        tonnageTier: "20 - 25 Tons",
        turnkeyReplacementCapEx: { minCost: 38000, maxCost: 58000, avgCostPerTon: 1850 },
        majorRepairCostCompressorCoil: { minCost: 9500, maxCost: 18000, avgCostPerTon: 620 },
        annualPreventiveMaintenanceCost: { minCost: 950, maxCost: 1600, avgCostPerTon: 55 },
        refrigerantLeakRechargeCostR410A: { lbsPerCircuit: "32 - 52 lbs", typicalRechargeEventCost: "5,200 - 8,500 USD" },
        annualEnergySavingsNewVsAged: { kwhSavingsPerYear: "24,000 - 38,000 kWh", annualDollarSavings: "3,600 - 5,700 USD/yr" },
        paybackPeriodYears: "2.8 - 4.0 Years"
      },
      {
        tonnageTier: "30 - 50 Tons",
        turnkeyReplacementCapEx: { minCost: 68000, maxCost: 125000, avgCostPerTon: 1750 },
        majorRepairCostCompressorCoil: { minCost: 16000, maxCost: 32000, avgCostPerTon: 540 },
        annualPreventiveMaintenanceCost: { minCost: 1600, maxCost: 2800, avgCostPerTon: 48 },
        refrigerantLeakRechargeCostR410A: { lbsPerCircuit: "50 - 90 lbs", typicalRechargeEventCost: "8,000 - 15,000 USD" },
        annualEnergySavingsNewVsAged: { kwhSavingsPerYear: "42,000 - 75,000 kWh", annualDollarSavings: "6,300 - 11,250 USD/yr" },
        paybackPeriodYears: "2.5 - 3.8 Years"
      }
    ],

    salesPitchesByAudience: [
      {
        targetPersona: "Chief Financial Officer (CFO) / Real Estate Asset Manager",
        pitchTheme: "CapEx vs OpEx Risk Mitigation & 100% Tax Deductibility",
        keyArguments: [
          "IRS Section 179 & Bonus Depreciation: 100% of commercial rooftop HVAC replacement costs qualify for immediate first-year tax write-off under the Tax Cuts and Jobs Act.",
          "Preventing Sunk Repair Costs: Putting $6,000 into a compressor replacement on an 18-year-old R-22/R-410A unit represents 40% of the cost of a new system with zero efficiency gain and zero warranty protection on remaining components.",
          "Refrigerant Liability Inflation: Because the AIM Act slashed R-410A production by 40% in 2024 and 70% in 2029, a single future refrigerant leak will cost $3,000 to $8,000 in service gas alone.",
          "Asset Value Enhancement: Replacing end-of-life RTUs increases property appraisal value, lowers commercial triple-net (NNN) operating expenses, and improves tenant retention."
        ]
      },
      {
        targetPersona: "Facility Director / Property Operations Manager",
        pitchTheme: "Unscheduled Downtime Prevention, Warranty & Direct Curb Fit",
        keyArguments: [
          "Zero Duct Disruption (Direct Drop-in Replacement): Carrier, Trane, and York manufacture replacement lines specifically matching 1989-2020 curbs. A swap requires only 4 hours of crane time on a weekend with zero interior ceiling demolition.",
          "Symbio / ComfortLink / Prodigy Intelligent Controls: Modern units integrate native BACnet MSTP/IP, allowing remote zone diagnostics and proactive fault detection before tenant comfort complaints occur.",
          "Eliminating Refrigerant Scramble: No longer chasing dwindling R-22 or scarce R-410A jugs during heatwaves when suppliers are stocked out.",
          "5-Year Full Compressor & 1-Year Unit Warranty: Eliminates midnight emergency repair calls and expensive overtime contractor invoices."
        ]
      },
      {
        targetPersona: "Sustainability & ESG Director",
        pitchTheme: "Decarbonization, Scope 1 & Scope 2 Emissions Reductions",
        keyArguments: [
          "GWP Slash of 75%: Switching from R-410A (GWP 2,088) to R-454B (GWP 466) reduces refrigerant fugitive greenhouse gas emissions by 78%.",
          "Scope 2 Energy Decarbonization: Moving from 9.0 EER to 14.5+ IEER reduces facility electricity consumption by up to 35%, cutting metric tons of CO2e per building annually.",
          "Compliance with ASHRAE 90.1-2022 & IECC 2024 Energy Codes: Meets municipal building performance benchmarking standards (such as NYC Local Law 97, Boston BERDO, Denver Energize)."
        ]
      }
    ]
  }
};

// Export for CommonJS and ES Module compatibility
if (typeof module !== "undefined" && module.exports) {
  module.exports = { RTU_MASTER_CATALOG };
}
if (typeof window !== "undefined") {
  window.RTU_MASTER_CATALOG = RTU_MASTER_CATALOG;
}
