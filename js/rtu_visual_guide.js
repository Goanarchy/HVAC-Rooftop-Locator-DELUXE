/**
 * Generador de Diagramas Cenitales SVG y Guía Interactiva de Reconocimiento Visual RTU
 * Provee representaciones vectoriales a escala fotogramétrica de unidades rooftop
 * Carrier, Trane, Lennox, York, Daikin y AAON para la interfaz de usuario.
 */

const RTUVisualGuide = {
  /**
   * Genera SVG top-down parametrizado según la marca, tonelaje y estado de degradación
   */
  generateTopDownSVG(brandKey, tonnage, conditionTier = "Tier 2", widthPx = 280, heightPx = 180) {
    const brand = (brandKey || "Carrier").toLowerCase();
    
    // Paleta de colores según fabricante y envejecimiento
    let cabinetColor = "#cbd5e1"; // Slate default
    let strokeColor = "#475569";
    let coilColor = "#94a3b8";
    let fanBladeColor = "#334155";
    let accentDetail = "#64748b";

    // Modificadores según marca
    if (brand.includes("carrier")) {
      cabinetColor = conditionTier.includes("Tier 3") || conditionTier.includes("Tier 4") ? "#d4c8b8" : "#e2ded9"; // Warm Putty
      strokeColor = "#78716c";
      coilColor = "#a8a29e";
    } else if (brand.includes("trane")) {
      cabinetColor = conditionTier.includes("Tier 3") || conditionTier.includes("Tier 4") ? "#64748b" : "#475569"; // Slate Green-Gray
      strokeColor = "#1e293b";
      coilColor = "#94a3b8";
    } else if (brand.includes("lennox")) {
      cabinetColor = conditionTier.includes("Tier 3") || conditionTier.includes("Tier 4") ? "#e5e0d4" : "#f1f5f9"; // Almond/Platinum
      strokeColor = "#64748b";
      coilColor = "#cbd5e1";
    } else if (brand.includes("york")) {
      cabinetColor = conditionTier.includes("Tier 3") || conditionTier.includes("Tier 4") ? "#dcd7cc" : "#e2e8f0"; // Sandstone / Storm Gray
      strokeColor = "#475569";
      coilColor = "#94a3b8";
    } else if (brand.includes("daikin")) {
      cabinetColor = "#f8fafc"; // High albedo Off-White
      strokeColor = "#94a3b8";
      fanBladeColor = "#0f172a"; // Alto contraste sickle-blade negro
      coilColor = "#e2e8f0";
    } else if (brand.includes("aaon")) {
      cabinetColor = "#94a3b8"; // Stucco-embossed Galvalume
      strokeColor = "#334155";
      coilColor = "#64748b";
      accentDetail = "#f59e0b"; // Manijas y cerrojos
    }

    // Degradación visual (óxido, mastic)
    let rustOverlay = "";
    let tarMasticRing = "";
    if (conditionTier.includes("Tier 3") || conditionTier.includes("Tier 4")) {
      rustOverlay = `
        <ellipse cx="${widthPx * 0.45}" cy="${heightPx * 0.4}" rx="18" ry="12" fill="#b45309" opacity="0.45" filter="blur(2px)" />
        <ellipse cx="${widthPx * 0.65}" cy="${heightPx * 0.6}" rx="12" ry="8" fill="#78350f" opacity="0.5" filter="blur(1px)" />
      `;
    }
    if (conditionTier.includes("Tier 4")) {
      tarMasticRing = `
        <rect x="12" y="12" width="${widthPx - 24}" height="${heightPx - 24}" rx="6" fill="none" stroke="#09090b" stroke-width="8" opacity="0.8" filter="blur(3px)" />
        <rect x="10" y="10" width="${widthPx - 20}" height="${heightPx - 20}" rx="6" fill="none" stroke="#18181b" stroke-width="4" opacity="0.9" />
      `;
    }

    // Determinación de cantidad de ventiladores según tonelaje
    let fanElements = "";
    if (tonnage <= 6) {
      // 1 Ventilador Grande
      fanElements = this._renderFanCircle(widthPx * 0.68, heightPx * 0.5, 32, brand, fanBladeColor);
    } else if (tonnage <= 15) {
      // 2 Ventiladores en Línea
      fanElements = `
        ${this._renderFanCircle(widthPx * 0.60, heightPx * 0.5, 26, brand, fanBladeColor)}
        ${this._renderFanCircle(widthPx * 0.80, heightPx * 0.5, 26, brand, fanBladeColor)}
      `;
    } else if (tonnage <= 25) {
      // 3 ó 4 Ventiladores
      fanElements = `
        ${this._renderFanCircle(widthPx * 0.58, heightPx * 0.35, 22, brand, fanBladeColor)}
        ${this._renderFanCircle(widthPx * 0.80, heightPx * 0.35, 22, brand, fanBladeColor)}
        ${this._renderFanCircle(widthPx * 0.58, heightPx * 0.65, 22, brand, fanBladeColor)}
        ${this._renderFanCircle(widthPx * 0.80, heightPx * 0.65, 22, brand, fanBladeColor)}
      `;
    } else {
      // 6 Ventiladores (Matriz 2x3 o V-Bank grande)
      fanElements = `
        ${this._renderFanCircle(widthPx * 0.48, heightPx * 0.32, 20, brand, fanBladeColor)}
        ${this._renderFanCircle(widthPx * 0.68, heightPx * 0.32, 20, brand, fanBladeColor)}
        ${this._renderFanCircle(widthPx * 0.85, heightPx * 0.32, 20, brand, fanBladeColor)}
        ${this._renderFanCircle(widthPx * 0.48, heightPx * 0.68, 20, brand, fanBladeColor)}
        ${this._renderFanCircle(widthPx * 0.68, heightPx * 0.68, 20, brand, fanBladeColor)}
        ${this._renderFanCircle(widthPx * 0.85, heightPx * 0.68, 20, brand, fanBladeColor)}
      `;
    }

    // Diseños característicos de techo por marca
    let brandSpecificOverlays = "";
    if (brand.includes("york")) {
      // Pliegue en X (X-Emboss)
      brandSpecificOverlays = `
        <line x1="28" y1="28" x2="${widthPx * 0.4}" y2="${heightPx - 28}" stroke="${strokeColor}" stroke-width="1.2" stroke-dasharray="2,2" opacity="0.6"/>
        <line x1="28" y1="${heightPx - 28}" x2="${widthPx * 0.4}" y2="28" stroke="${strokeColor}" stroke-width="1.2" stroke-dasharray="2,2" opacity="0.6"/>
      `;
    } else if (brand.includes("lennox")) {
      // Pliegues diagonales de evacuación de agua (Cross-Break)
      brandSpecificOverlays = `
        <line x1="26" y1="26" x2="${widthPx * 0.22}" y2="${heightPx * 0.5}" stroke="${strokeColor}" stroke-width="1" opacity="0.5"/>
        <line x1="26" y1="${heightPx - 26}" x2="${widthPx * 0.22}" y2="${heightPx * 0.5}" stroke="${strokeColor}" stroke-width="1" opacity="0.5"/>
        <line x1="${widthPx * 0.42}" y1="26" x2="${widthPx * 0.22}" y2="${heightPx * 0.5}" stroke="${strokeColor}" stroke-width="1" opacity="0.5"/>
        <line x1="${widthPx * 0.42}" y1="${heightPx - 26}" x2="${widthPx * 0.22}" y2="${heightPx * 0.5}" stroke="${strokeColor}" stroke-width="1" opacity="0.5"/>
      `;
    } else if (brand.includes("aaon")) {
      // V-Bank central y manijas
      brandSpecificOverlays = `
        <line x1="${widthPx * 0.42}" y1="26" x2="${widthPx - 26}" y2="26" stroke="#f59e0b" stroke-width="2.5" />
        <line x1="${widthPx * 0.42}" y1="${heightPx - 26}" x2="${widthPx - 26}" y2="${heightPx - 26}" stroke="#f59e0b" stroke-width="2.5" />
        <rect x="26" y="26" width="${widthPx * 0.16}" height="${heightPx - 52}" fill="#64748b" opacity="0.3"/>
        <text x="32" y="${heightPx * 0.52}" font-family="monospace" font-size="9" fill="#0f172a" font-weight="bold">WALK-IN</text>
      `;
    }

    // Retorno de campana de economizador
    const economizerHood = `
      <rect x="20" y="${heightPx * 0.3}" width="16" height="${heightPx * 0.4}" rx="2" fill="#334155" opacity="0.85" />
      <rect x="16" y="${heightPx * 0.34}" width="6" height="${heightPx * 0.32}" rx="1" fill="#0f172a" />
    `;

    return `
      <svg viewBox="0 0 ${widthPx} ${heightPx}" width="100%" height="100%" class="rtu-topdown-svg" xmlns="http://www.w3.org/2000/svg">
        <defs>
          <filter id="rtu-shadow" x="-5%" y="-5%" width="120%" height="120%">
            <feDropShadow dx="3" dy="4" stdDeviation="3" flood-opacity="0.35"/>
          </filter>
        </defs>

        <!-- Sello de alquitrán de bordillo si está degradado -->
        ${tarMasticRing}

        <!-- Gabinete Principal con Sombra de Altura Cenital -->
        <g filter="url(#rtu-shadow)">
          <rect x="24" y="24" width="${widthPx - 48}" height="${heightPx - 48}" rx="4" 
                fill="${cabinetColor}" stroke="${strokeColor}" stroke-width="2" />
        </g>

        <!-- Orejetas de izado en 4 esquinas -->
        <circle cx="28" cy="28" r="3" fill="#eab308" stroke="#713f12" stroke-width="0.8"/>
        <circle cx="${widthPx - 28}" cy="28" r="3" fill="#eab308" stroke="#713f12" stroke-width="0.8"/>
        <circle cx="28" cy="${heightPx - 28}" r="3" fill="#eab308" stroke="#713f12" stroke-width="0.8"/>
        <circle cx="${widthPx - 28}" cy="${heightPx - 28}" r="3" fill="#eab308" stroke="#713f12" stroke-width="0.8"/>

        <!-- Línea divisoria compartimento de aire vs condensador -->
        <line x1="${widthPx * 0.44}" y1="24" x2="${widthPx * 0.44}" y2="${heightPx - 24}" stroke="${strokeColor}" stroke-width="2" />

        <!-- Saliente de Economizador con Sombra -->
        ${economizerHood}

        <!-- Características específicas de marca -->
        ${brandSpecificOverlays}

        <!-- Ventiladores de Condensador -->
        ${fanElements}

        <!-- Óxido e intemperie -->
        ${rustOverlay}

        <!-- Etiqueta técnica centrada -->
        <g opacity="0.75">
          <rect x="${widthPx * 0.08}" y="30" width="80" height="18" rx="3" fill="#0f172a" opacity="0.6"/>
          <text x="${widthPx * 0.08 + 6}" y="43" font-family="sans-serif" font-size="10" fill="#f8fafc" font-weight="600">${tonnage}T ${brand.toUpperCase()}</text>
        </g>
      </svg>
    `;
  },

  /**
   * Helper para renderizar orificios de ventiladores según estilo de marca
   */
  _renderFanCircle(cx, cy, radius, brand, fanBladeColor) {
    let grillePattern = "";
    if (brand.includes("trane")) {
      // Rejilla Diana / Bullseye
      grillePattern = `
        <circle cx="${cx}" cy="${cy}" r="${radius * 0.7}" fill="none" stroke="#94a3b8" stroke-width="1.2"/>
        <circle cx="${cx}" cy="${cy}" r="${radius * 0.4}" fill="none" stroke="#94a3b8" stroke-width="1.2"/>
        <circle cx="${cx}" cy="${cy}" r="4" fill="#0f172a"/>
      `;
    } else if (brand.includes("york")) {
      // Rejilla Araña Radial
      grillePattern = `
        <line x1="${cx - radius + 2}" y1="${cy}" x2="${cx + radius - 2}" y2="${cy}" stroke="#64748b" stroke-width="1.2"/>
        <line x1="${cx}" y1="${cy - radius + 2}" x2="${cx}" y2="${cy + radius - 2}" stroke="#64748b" stroke-width="1.2"/>
        <line x1="${cx - radius * 0.7}" y1="${cy - radius * 0.7}" x2="${cx + radius * 0.7}" y2="${cy + radius * 0.7}" stroke="#64748b" stroke-width="1"/>
        <line x1="${cx - radius * 0.7}" y1="${cy + radius * 0.7}" x2="${cx + radius * 0.7}" y2="${cy - radius * 0.7}" stroke="#64748b" stroke-width="1"/>
        <circle cx="${cx}" cy="${cy}" r="4" fill="#1e293b"/>
      `;
    } else {
      // Venturi convencional con cubo central
      grillePattern = `
        <circle cx="${cx}" cy="${cy}" r="${radius * 0.5}" fill="none" stroke="#cbd5e1" stroke-width="1" stroke-dasharray="3,3"/>
        <circle cx="${cx}" cy="${cy}" r="5" fill="#334155"/>
      `;
    }

    return `
      <!-- Cono Venturi -->
      <circle cx="${cx}" cy="${cy}" r="${radius}" fill="#09090b" opacity="0.88" />
      <circle cx="${cx}" cy="${cy}" r="${radius - 2}" fill="#18181b" />
      
      <!-- Aspas de Ventilador Rotatorias -->
      <g transform="rotate(25, ${cx}, ${cy})">
        <ellipse cx="${cx}" cy="${cy - radius * 0.45}" rx="5" ry="${radius * 0.38}" fill="${fanBladeColor}" opacity="0.85"/>
        <ellipse cx="${cx}" cy="${cy + radius * 0.45}" rx="5" ry="${radius * 0.38}" fill="${fanBladeColor}" opacity="0.85"/>
        <ellipse cx="${cx - radius * 0.45}" cy="${cy}" rx="${radius * 0.38}" ry="5" fill="${fanBladeColor}" opacity="0.85"/>
        <ellipse cx="${cx + radius * 0.45}" cy="${cy}" rx="${radius * 0.38}" ry="5" fill="${fanBladeColor}" opacity="0.85"/>
      </g>

      <!-- Rejilla y Núcleo -->
      ${grillePattern}
    `;
  },

  /**
   * Genera el contenido HTML del modal de Guía Visual Aérea
   */
  getBrandGuideHTML() {
    return `
      <div class="space-y-6 text-slate-200">
        <div class="bg-slate-800/80 p-4 rounded-xl border border-slate-700/60 flex items-start gap-3">
          <div class="p-2 bg-emerald-500/10 text-emerald-400 rounded-lg text-xl">🛰️</div>
          <div>
            <h4 class="font-bold text-white text-base">Claves de Fotogrametría Aérea para RTUs</h4>
            <p class="text-xs text-slate-300 mt-1">
              Las unidades rooftop (RTU) en techos comerciales siguen estrictas proporciones dimensionales de huella (<code class="bg-slate-900 px-1 py-0.5 rounded text-emerald-300">sq ft</code>) 
              y configuraciones de ventiladores cenitales estandarizadas por fabricantes en EE.UU.
            </p>
          </div>
        </div>

        <!-- Selector de Marcas -->
        <div class="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-2" id="brandGuideFilterBar">
          <button onclick="RTUVisualGuide.showBrandDetail('carrier')" class="brand-tab active px-3 py-2 rounded-lg text-xs font-semibold bg-slate-800 hover:bg-slate-700 border border-slate-700 text-left transition flex items-center justify-between">
            <span>Carrier</span>
            <span class="w-2 h-2 rounded-full bg-blue-500"></span>
          </button>
          <button onclick="RTUVisualGuide.showBrandDetail('trane')" class="brand-tab px-3 py-2 rounded-lg text-xs font-semibold bg-slate-800 hover:bg-slate-700 border border-slate-700 text-left transition flex items-center justify-between">
            <span>Trane</span>
            <span class="w-2 h-2 rounded-full bg-teal-500"></span>
          </button>
          <button onclick="RTUVisualGuide.showBrandDetail('lennox')" class="brand-tab px-3 py-2 rounded-lg text-xs font-semibold bg-slate-800 hover:bg-slate-700 border border-slate-700 text-left transition flex items-center justify-between">
            <span>Lennox</span>
            <span class="w-2 h-2 rounded-full bg-red-500"></span>
          </button>
          <button onclick="RTUVisualGuide.showBrandDetail('york')" class="brand-tab px-3 py-2 rounded-lg text-xs font-semibold bg-slate-800 hover:bg-slate-700 border border-slate-700 text-left transition flex items-center justify-between">
            <span>York (JCI)</span>
            <span class="w-2 h-2 rounded-full bg-amber-500"></span>
          </button>
          <button onclick="RTUVisualGuide.showBrandDetail('daikin')" class="brand-tab px-3 py-2 rounded-lg text-xs font-semibold bg-slate-800 hover:bg-slate-700 border border-slate-700 text-left transition flex items-center justify-between">
            <span>Daikin</span>
            <span class="w-2 h-2 rounded-full bg-cyan-400"></span>
          </button>
          <button onclick="RTUVisualGuide.showBrandDetail('aaon')" class="brand-tab px-3 py-2 rounded-lg text-xs font-semibold bg-slate-800 hover:bg-slate-700 border border-slate-700 text-left transition flex items-center justify-between">
            <span>AAON</span>
            <span class="w-2 h-2 rounded-full bg-purple-500"></span>
          </button>
        </div>

        <!-- Contenedor dinámico de marca seleccionada -->
        <div id="brandDetailContainer" class="bg-slate-900/90 rounded-2xl p-5 border border-slate-800 shadow-xl">
          <!-- Se inyecta dinámicamente -->
        </div>

        <!-- Comparativa de Layouts de Ventiladores Cenitales -->
        <div class="mt-6">
          <h4 class="text-sm font-bold text-white uppercase tracking-wider mb-3">Matriz Fotogramétrica de Ventiladores Cenitales</h4>
          <div class="grid grid-cols-1 md:grid-cols-4 gap-3">
            <div class="bg-slate-950 p-3 rounded-xl border border-slate-800 text-center">
              <div class="h-28 flex items-center justify-center">
                ${this.generateTopDownSVG("carrier", 5, "Tier 1", 160, 95)}
              </div>
              <h5 class="text-xs font-bold text-emerald-400 mt-2">1 Ventilador</h5>
              <p class="text-[11px] text-slate-400 mt-0.5">3.0 a 6.0 Toneladas</p>
              <p class="text-[10px] text-slate-500 mt-1">Huella: 22 - 32 sq ft</p>
            </div>

            <div class="bg-slate-950 p-3 rounded-xl border border-slate-800 text-center">
              <div class="h-28 flex items-center justify-center">
                ${this.generateTopDownSVG("trane", 10, "Tier 2", 180, 95)}
              </div>
              <h5 class="text-xs font-bold text-emerald-400 mt-2">2 Ventiladores en Línea</h5>
              <p class="text-[11px] text-slate-400 mt-0.5">7.5 a 15.0 Toneladas</p>
              <p class="text-[10px] text-slate-500 mt-1">Huella: 36 - 65 sq ft</p>
            </div>

            <div class="bg-slate-950 p-3 rounded-xl border border-slate-800 text-center">
              <div class="h-28 flex items-center justify-center">
                ${this.generateTopDownSVG("carrier", 25, "Tier 3", 190, 95)}
              </div>
              <h5 class="text-xs font-bold text-amber-400 mt-2">4 Ventiladores (2x2)</h5>
              <p class="text-[11px] text-slate-400 mt-0.5">20.0 a 35.0 Toneladas</p>
              <p class="text-[10px] text-slate-500 mt-1">Huella: 75 - 125 sq ft</p>
            </div>

            <div class="bg-slate-950 p-3 rounded-xl border border-slate-800 text-center">
              <div class="h-28 flex items-center justify-center">
                ${this.generateTopDownSVG("aaon", 50, "Tier 2", 210, 95)}
              </div>
              <h5 class="text-xs font-bold text-cyan-400 mt-2">6 Ventiladores (2x3)</h5>
              <p class="text-[11px] text-slate-400 mt-0.5">40.0 a 50+ Toneladas</p>
              <p class="text-[10px] text-slate-500 mt-1">Huella: 130 - 185 sq ft</p>
            </div>
          </div>
        </div>

        <!-- Matriz de Envejecimiento e Intemperie -->
        <div class="mt-6 bg-slate-900/60 p-4 rounded-xl border border-slate-800">
          <h4 class="text-sm font-bold text-white mb-2">Señales Aéreas de Diagnóstico y Oportunidad de Reemplazo</h4>
          <div class="grid grid-cols-1 md:grid-cols-3 gap-4 text-xs mt-3">
            <div class="p-3 bg-red-950/20 border border-red-900/40 rounded-lg">
              <div class="flex items-center gap-2 text-red-400 font-bold mb-1">
                <span class="w-2.5 h-2.5 rounded-full bg-red-500"></span>
                <span>Anillo Negro en Bordillo (Mastic)</span>
              </div>
              <p class="text-slate-300">
                Aparece como un halo oscuro de alta absorción (<0.08 reflectancia). Revela filtraciones crónicas de agua hacia el interior del edificio parchadas con emulsión asfáltica.
              </p>
            </div>
            <div class="p-3 bg-amber-950/20 border border-amber-900/40 rounded-lg">
              <div class="flex items-center gap-2 text-amber-400 font-bold mb-1">
                <span class="w-2.5 h-2.5 rounded-full bg-amber-500"></span>
                <span>Óxido Marrón (Hue 10°-30°)</span>
              </div>
              <p class="text-slate-300">
                Pérdida de esmalte de fábrica y corrosión en compuertas de servicio y soportes de motor. Indica típicamente una edad superior a 14 años.
              </p>
            </div>
            <div class="p-3 bg-blue-950/20 border border-blue-900/40 rounded-lg">
              <div class="flex items-center gap-2 text-blue-400 font-bold mb-1">
                <span class="w-2.5 h-2.5 rounded-full bg-blue-500"></span>
                <span>Tiza UV y Decoloración Mate</span>
              </div>
              <p class="text-slate-300">
                Degradación de la resina epoxi de la pintura por exposición solar continua. Unidad candidata para auditoría de rendimiento y fuga de refrigerante.
              </p>
            </div>
          </div>
        </div>
      </div>
    `;
  },

  /**
   * Muestra el detalle específico de la marca seleccionada en el modal
   */
  showBrandDetail(brandKey) {
    const container = document.getElementById("brandDetailContainer");
    if (!container) return;

    // Actualizar estados visuales de botones
    const tabs = document.querySelectorAll(".brand-tab");
    tabs.forEach(t => t.classList.remove("border-emerald-500", "bg-slate-700"));

    const data = {
      carrier: {
        name: "Carrier (WeatherMaster 48HC / WeatherMaker 48TC)",
        colorName: "Carrier Warm Putty (Gris cálido beige)",
        curb: "Compatible con bordillos Carrier desde 1989",
        coilType: "Microcanal Novation (MCHX) perimetral",
        fans: "1 a 4 ventiladores venturi embutidos",
        keys: [
          "Campana saliente de economizador con sombra rectangular marcada",
          "Separación limpia de 2 compartimentos: ventilador/descarga y compresores lisos",
          "Acabado uniforme con vira a tiza mate después de 10 años"
        ],
        svg: this.generateTopDownSVG("carrier", 20, "Tier 3", 320, 160)
      },
      trane: {
        name: "Trane (Precedent 3-10T / Voyager 12.5-25T)",
        colorName: "Trane Slate Green-Gray (RAL 7005 Verde Pizarra)",
        curb: "Bordillo universal Voyager/Precedent con kits BAYCURB",
        coilType: "Serpentín de tubo de cobre / aleta de aluminio o microcanal Spine-Fin",
        fans: "Rejilla con patrón de 'Diana' (Bullseye concéntrico)",
        keys: [
          "Fuerte contraste verde-gris sobre techos blancos TPO",
          "Postes de esquina redondeados y orificios de izado en las 4 esquinas",
          "Alta compatibilidad de retrofit directo sin cambiar ductos"
        ],
        svg: this.generateTopDownSVG("trane", 25, "Tier 2", 320, 160)
      },
      lennox: {
        name: "Lennox (Landmark KG / Energence LG / Model L)",
        colorName: "Warm Almond Beige en legacy / Gris Platino en modernos",
        curb: "Riel perimetral integral con slots para montacargas en 3 lados",
        coilType: "Enviro-Coil microcanal de aluminio",
        fans: "Ventiladores axiales de descarga vertical de alta eficiencia",
        keys: [
          "Troquelado estampado en forma de diamante / pliegues cruzados en paneles del techo",
          "Orejetas de izado superiores color amarillo de seguridad",
          "Muy ligera y compacta en relación al tonelaje"
        ],
        svg: this.generateTopDownSVG("lennox", 15, "Tier 2", 320, 160)
      },
      york: {
        name: "York / Johnson Controls (Predator / Sunline / Premier)",
        colorName: "Desert Sandstone (Legacy) / Storm Gray RAL 7035 (Actuales)",
        curb: "Mismo bordillo exacto para líneas de alta eficiencia (Retrofit fácil)",
        coilType: "Serpentines de condensador con aletas protegidas",
        fans: "Rejilla tipo araña con rayos radiales desde el eje central",
        keys: [
          "Gran relieve estampado en 'X' (X-Emboss) en cada panel superior del techo",
          "Gabinete muy robusto de chapa galvanizada calibre pesado",
          "Fácil acceso de servicio para compresores Scroll dobles"
        ],
        svg: this.generateTopDownSVG("york", 20, "Tier 3", 320, 160)
      },
      daikin: {
        name: "Daikin / McQuay (Rebel DPS / Maverick II MPS)",
        colorName: "Off-White / Blanco Platino RAL 9002 (Albedo ultra-alto)",
        curb: "Bordillo con deflectores acústicos de baja vibración",
        coilType: "Condensador de alta eficiencia con revestimiento anticorrosivo",
        fans: "Aspas sickle-blade compuestas de color negro de gran contraste",
        keys: [
          "Son visualmente las unidades más reflectivas y claras de todo el techo",
          "Dampers de economizador y compuertas completamente internas sin viseras externas",
          "Pioneros en transición a refrigerante R-32 de bajo GWP"
        ],
        svg: this.generateTopDownSVG("daikin", 25, "Tier 1", 320, 160)
      },
      aaon: {
        name: "AAON (RQ Series 2-6T / RN Series 6-50+T)",
        colorName: "Stucco-Embossed Galvalume (Aluminio texturizado metálico)",
        curb: "Bordillo sobredimensionado para unidades de doble pared",
        coilType: "Bancos de serpentines en V (V-Bank) expuestos con drenaje central",
        fans: "Ventiladores direct-drive ECM de control modulante",
        keys: [
          "Gabinete inusualmente ancho (80 a 100 pulgadas) con pasillo de mantenimiento interior",
          "Destellos metálicos vivos y cerrojos/bisagras de acero inoxidable alineados",
          "Equipos de grado semi-industrial con vida útil de hasta 25-30 años"
        ],
        svg: this.generateTopDownSVG("aaon", 40, "Tier 2", 320, 160)
      }
    };

    const b = data[brandKey] || data.carrier;

    container.innerHTML = `
      <div class="grid grid-cols-1 lg:grid-cols-12 gap-6 items-center">
        <div class="lg:col-span-5 bg-slate-950 p-4 rounded-xl border border-slate-800 flex flex-col items-center justify-center">
          <div class="w-full flex items-center justify-center h-48">
            ${b.svg}
          </div>
          <span class="text-[10px] text-slate-500 uppercase tracking-widest mt-2">Render Cenital Simulado a Escala Fotogramétrica</span>
        </div>

        <div class="lg:col-span-7 space-y-3">
          <div class="flex items-center justify-between">
            <h3 class="text-base font-bold text-white">${b.name}</h3>
            <span class="text-xs bg-slate-800 text-emerald-400 px-2 py-0.5 rounded border border-slate-700">Firma Reconocida</span>
          </div>

          <div class="grid grid-cols-2 gap-2 text-xs">
            <div class="bg-slate-800/60 p-2 rounded border border-slate-700/50">
              <span class="text-slate-400 block text-[10px]">Tono Cenital:</span>
              <span class="font-medium text-slate-200">${b.colorName}</span>
            </div>
            <div class="bg-slate-800/60 p-2 rounded border border-slate-700/50">
              <span class="text-slate-400 block text-[10px]">Bordillo de Techo (Curb):</span>
              <span class="font-medium text-slate-200">${b.curb}</span>
            </div>
            <div class="bg-slate-800/60 p-2 rounded border border-slate-700/50">
              <span class="text-slate-400 block text-[10px]">Tipo de Serpentín:</span>
              <span class="font-medium text-slate-200">${b.coilType}</span>
            </div>
            <div class="bg-slate-800/60 p-2 rounded border border-slate-700/50">
              <span class="text-slate-400 block text-[10px]">Ventiladores:</span>
              <span class="font-medium text-slate-200">${b.fans}</span>
            </div>
          </div>

          <div>
            <h4 class="text-xs font-semibold text-slate-300 uppercase tracking-wider mb-1.5">Rasgos Visuales Diagnósticos Satelitales:</h4>
            <ul class="text-xs text-slate-300 space-y-1 list-disc list-inside">
              ${b.keys.map(k => `<li>${k}</li>`).join("")}
            </ul>
          </div>
        </div>
      </div>
    `;
  }
};

// Exportar globalmente
if (typeof window !== "undefined") {
  window.RTUVisualGuide = RTUVisualGuide;
}
