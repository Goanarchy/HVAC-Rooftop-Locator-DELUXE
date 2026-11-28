# PROJECT_CONTEXT — HVAC Rooftop Locator DELUXE

> **Protocolo Obligatorio para Cualquier IA / Desarrollador Futuro**
> Cada vez que se modifique código, lógica, endpoints, UI o reglas de negocio en este repositorio, **ES OBLIGATORIO actualizar este archivo (`PROJECT_CONTEXT.md`) y el registro cronológico en [`RELEASE_NOTES.md`](./RELEASE_NOTES.md)** antes del commit final, reflejando: (1) estado actual verificado, (2) cambios de arquitectura/lógica, (3) métricas observadas y (4) nuevos invariantes o riesgos.

---

## 1. Estado Actual de la Aplicación (Snapshot `c0a7147` — 2026-11-28)
- **Nombre y versión**: `HVAC Rooftop Locator DELUXE v1.0.0` (etiquetada explícitamente como **BETA orientativa** para estimación visual y prospección B2B, sujeta a verificación en campo).
- **Zona activa principal**: Somerset County, NJ (`1,650` edificios cargados vía `GET /api/buildings` desde `data/somerset_osm_buildings.json` / `data/somerset_buildings.js`, más análisis por coordenadas arbitrarias).
- **Coste operacional de APIs**: **`$0.00` (`estimatedCostUsd: 0.0`)**. Stack 100% gratuito; prohibido integrar APIs de pago (Google Places, Clearbit, Apollo, Hunter, ZoomInfo, Smarty, Geocodio de pago, o scraping de LinkedIn/Facebook).
- **Estado de métricas observadas tras Bloque D3 (`c0a7147`)**:
  - Muestra controlada de 30 edificios variados en Somerset: Dirección `30/30`, PAMS PIN `30/30`, Teléfono `12/30`, Email `5/30`, Website `13/30`, Propietario `3/30`, Operador `8/30`, Decision Makers `1/30`, `fieldProvenance` promedio `9.0` campos/edificio, `attempts` totales `2,161` (`0` campos `verified` sin `attempts`), `conflictSources` en `17/30`, Tiers: `9 verified`, `6 partial`, `4 needs_review`, `11 unverified`.
  - Auditorías guardadas: `33/33` con los 5 objetos de evidencia completos (`contactVerification`, `fieldProvenance`, `conflictSources`, `licenseMatrix`, `evidenceSnapshot`) servidos mediante *lazy backfill* en memoria sin alterar el archivo en disco.
  - Cobertura acumulada en `GET /api/intel/coverage`: `164` registros evaluados, `4,450` intentos totales, coste `$0`.
  - Banco de Aprendizaje Activo (`ACTIVE_BANK`): `532` muestras positivas, `mlAccuracyPct: 90.1%`, `overallAccuracyPct: 82.2%`.
  - Holdout CV (`HOLDOUT_CENSUS`): `count: 0` edificios patrón activos (el último benchmark QA de 1 edificio está marcado explícitamente `isValid: false` / `"prueba interna QA, no válida"`).
  - Holdout Contacto (`contactHoldout`): `0/10` edificios verificados manualmente (`recallPct: null`, `precisionPct: null` hasta alcanzar el mínimo de `10`).

---

## 2. Arquitectura General (Backend + Frontend + Datos)

### Backend Python (`server.py` + `property_intel.py`)
- **`server.py`**: Servidor HTTP concurrente (`ThreadingHTTPServer`, puerto por defecto `8089` o `PORT` en nube). Contiene:
  1. Pipeline de detección aérea RTU (`Z20 -> Z21`), filtros físicos, LiDAR USGS 3DEP, clasificador ML híbrido `sig_v2` (MobileNetV2 ONNX vía `cv2.dnn` + HOG + HSV + textura con Nyström-RBF + Platt Scaling), clasificación OEM top-down (6 marcas), consenso multimodal 4 roles con `provider_tag`, generación de PDF técnico (`reportlab`), persistencia atómica y endpoints HTTP (`do_GET`, `do_POST`, `do_OPTIONS`).
  2. Orquestador de búsqueda comercial/OSM (`lookup_business_complete`) con gate estricto de asociación POI-edificio (`_evaluate_poi_building_match`).
- **`property_intel.py`**: Módulo especializado e independiente de **inteligencia predial, triangulación gratuita de contactos, caché TTL, cuotas, circuit breakers y matriz de licencias**.

### Frontend Modular (`index.html` + `js/*.js`)
- **`index.html`**: Interfaz principal Tailwind + Leaflet desktop/móvil (incluye barra inferior móvil de 5 botones, modal Multi-IA BETA y guía rápida).
- **`js/app.js`**: Estado global `HVACApp`, flujo de escaneo (`runFullBuildingScan`), selección de edificio, espera no bloqueante de enriquecimiento (`awaitPendingLookup(b, 9000)` antes de guardar/PDF), render de tarjetas/drawer (badges multi-inquilino, `"Revisar inquilino"`, discrepancias, Holdout UI, notas `"Pendiente de confirmar en placa/sitio"`, encuadre `BETA · rango estimado`).
- **`js/lead_exporter.js`**: `HVACLeadExporter` — espera `awaitPendingLookup` antes de `exportFullPdfReport` y exporta CSV CRM con UTF-8 BOM (`\uFEFF`), protección anti-inyección de fórmulas (`'`), licencias desde `licenseMatrix` y columnas de verificación/conflicto/estado.
- **`js/map.js`**, **`js/captcha_trainer.js`**, **`js/rtu_visual_guide.js`**, **`js/tonnage_engine.js`**: Mapa satelital/polígonos, entrenador captcha Golden Atlas, guía visual OEM y cálculo de tonelaje/catálogo.

---

## 3. Lógica Detallada de Negocio

### A. Pipeline de Detección Aérea RTU (NO ROMPER)
1. **Pasada 1 (Z20 aislado + SAHI + WBF)**: Segmenta azoteas limpiando parques/patios/paneles, agrupa propuestas y fusiona cajas rotadas (`_rotated_wbf_merge`).
2. **Pasada 2 (Z21 `0.185 ft/px` + Filtros Físicos + ML Híbrido)**: `active_learning_score` bloquea `negative_spots`, filtra relieve plano, combina similitud multi-ángulo `576-d` + `sig_v2` `192-d` con Nyström-RBF + Platt Scaling; `verify_candidate_z21` descarta tragaluces especulares/en X, parches de membrana Lab y huellas sin altura 3D (`USGS 3DEP LiDAR`). `_apply_roof_row_prior` refuerza filas estructurales.
3. **Clasificador OEM-v3**: Clasifica unidades detectadas por similitud geométrica y top-down contra 6 fabricantes comerciales (Daikin, Carrier, Lennox, AAON, YORK, Trane).
4. **Super Consenso Multi-IA**: `_dispatch_ai_providers_concurrent` consulta en paralelo Gemini, Groq, OpenRouter y Mistral etiquetando cada ítem con `provider_tag` para trazabilidad de votación.

### B. Inteligencia Predial, Gate Multi-Inquilino y Triangulación (`property_intel.py` + `server.py`)
1. **Resolución Predial y Huellas Dentro de Parcela (`resolve_complex_roofs`)**:
   - Consulta catastro oficial NJ (`NJOGIS Parcels_Composite_NJ_WM` y fallback `Cadastral`) usando `outFields=*` filtrado contra `_NJ_PARCEL_WHITELIST` (usando `PAMS_PIN` como clave primaria).
   - `get_cadastral_health()` valida en vivo el esquema requerido (`_NJ_REQUIRED_SCHEMA_FIELDS`) y marca el servicio como `active` o `degraded`.
   - Agrupa partes de techo multi-cuerpo dentro del polígono de la parcela usando huellas CAD de Somerset County + polígonos OSM dedup (`CAD OBJECTID -> osm_id -> cercanía <=12m`), usando radios jerárquicos `0/25/100/250 m` **exclusivamente dentro de la parcela predial**.

2. **Gate Estricto de POIs y Protección Multi-Inquilino (`server.py` & `property_intel.py`)**:
   - `_evaluate_poi_building_match` exige obligatoriamente coincidencia de número de puerta/calle **O** similitud de nombre `>= 0.7` entre el edificio y el POI cercano de Overpass/Nominatim antes de asociarlo.
   - Si coexisten **2+ inquilinos plausibles** (`tenants.length >= 2`), **no se selecciona automáticamente**:
     - Devuelve `primaryTenant: null`, lista `tenants: [...]`, `multiTenantNeedsReview: true` y `contactVerification.tier = "needs_review"`.
     - **Regla D1b**: Todos los datos de contacto heredados de OSM/POI (`phone`, `email`, `website`, `ownerName`, `operator`) reciben `status: "needs_review"`, nunca `"verified"`.
     - Si el dominio de `website` no coincide con el nombre esperado del edificio (`websiteSuspiciousDomain: true`), se añade un conflicto explícito en `conflictSources` (`source: "... (Revisar inquilino)"` vs `"Gate Nombre/Dominio"`) y la UI muestra el badge `"Revisar inquilino"`.

3. **Jerarquía Explícita de Autoridad (`_AUTHORITY_RANK`)**:
   - Nunca se sobrescribe una fuente de mayor autoridad con una inferior; si discrepan, gana el mayor rango y la alternativa se guarda en `conflictSources`:
     1. `NJOGIS Catastro MOD-IV` (`100`)
     2. `NJParcels Clerk/Tax` (`95`)
     3. `SEC EDGAR` (`92`)
     4. `US Census` (`86`)
     5. `Somerset County CAD` (`85`)
     6. `Web Oficial JSON-LD` (`76`) / `Web Oficial` (`72`)
     7. `RDAP Dominio` (`70`)
     8. `Wikidata` (`68`, CC0 1.0 Public Domain)
     9. `OSM Building` (`62`) / `Overpass POIs` (`60`) / `Nominatim` (`58`) / `Photon` (`50`)
     10. `Visión Rótulos Calle` (`40`)
     11. `Gemini Google Search` (`25`, siempre marcado `review_llm` si carece de 2ª fuente).

4. **Cascada Gratuita de Descubrimiento y Scraper Cortés (`Bloque D2`)**:
   - **Cascada Website**: `OSM -> Wikidata P856 -> Gemini Grounding (review_llm) -> RDAP/MX -> Scraper Web`. Cuando Wikidata o Gemini descubren un sitio nuevo, se ejecuta `_scrape_website_deep` y `_dns_and_rdap_enrich` (MX vía `dns.google` + org vía `rdap.org`).
   - **Scraper Web (`_scrape_website_deep`)**: Verifica `/robots.txt`, lee Sitemap si coincide el dominio, prioriza portada + `/contact` + `/locations` + `/stores` + `/about` con límite máximo de **3 páginas/dominio**, soporta `ETag`/`Last-Modified` (`304 Not Modified`), caché en disco de **30 días** (`_TTL_PARCEL_SEC`), y parsea primero **JSON-LD (`LocalBusiness` / `Place` / `Organization` / `@graph`)** antes del fallback HTML regex.

5. **Contrato Completo `fieldProvenance` y Verificación Estricta (`verify_contact_evidence`)**:
   - Cada uno de los 8 campos (`pamsPin`, `address`, `phone`, `email`, `website`, `ownerName`, `operator`, `decisionMakers`) expone:
     `{value, source, url, fetchedAtIso, license, authorityRank, status, attempts: [{source, url, reason, at}]}` (y `lastReason` si quedó `not_found_after_sources`).
   - **Email estricto**: correos gratuitos (`gmail.com`, etc.) y prefijos genéricos de buzón (`_ROLE_BASED_EMAIL_PREFIXES`: `info@`, `sales@`, `support@`, `contact@`, `office@`, etc.) quedan siempre como `status: "suggested"` (nunca `"verified"`). Un email solo alcanza `"verified"` si es nominal en el dominio oficial (`emailDomainMatch`) **y** el dominio tiene MX activo verificado (`mxVerified`).
   - **Decision Makers**: todo directivo lleva `needsHumanReview: true` y `reviewNote: "Pendiente de confirmar en placa/sitio"`, salvo que posea email nominal verificado en el dominio oficial con MX activo.
   - **Normalización**: teléfonos US/internacionales normalizados a E.164 (`normalize_phone_e164`); direcciones normalizadas y canonicalizadas con US Census.

6. **Caché, Cuotas, Circuit Breakers y Licencias**:
   - TTL diferenciados: Catastro/CAD/Wikidata/Scrape `30 días`, Contactos/Lookup `24 h`, Gemini Grounding `7 días`, Negative cache `7 días` (`_TTL_NEG_LOOKUP_SEC` para lookups vacíos y grounding; `6 h` para parcelas).
   - Versionado de esquema (`_SCHEMA_VER_LOOKUP = "v6_d2_wikidata"`, etc.) para invalidación limpia.
   - Circuit breaker tras 3 fallos consecutivos (`180 s` cooldown), cuotas diarias (`dailyQuota` por servicio) y telemetría de caché (`lookupCacheHits`, `lookupNegativeHits`, `wikidataCacheHits`, `groundCacheHits`, `parcelCacheHits`).
   - `_SOURCE_LICENSE_MATRIX` + `build_license_matrix` registra `{source, license, attribution, commercialOk, requiresAttribution, fetchedAt}` por fuente.

---

## 4. Endpoints Principales de la API (`server.py`)

| Método | Ruta | Función | Notas de Seguridad / Higiene |
| --- | --- | --- | --- |
| `GET` | `/api/health` | Estado servidor + persistencia | Expone solo basename de carpeta (`vaultDir`), sin rutas del SO |
| `GET` | `/api/buildings` | Catálogo OSM Somerset | Respuesta pre-serializada gzip |
| `GET` | `/api/saved-audits` | Auditorías guardadas | Aplica `_lazy_backfill_audit_record` en lectura (5 campos evidencia) |
| `GET` | `/api/lookup-business` | Enriquecimiento completo edificio | Registra hits en `_LOOKUP_CACHE` vía `record_lookup_cache_hit` |
| `GET` | `/api/intel/coverage` | Cobertura por campo, intentos, cuotas y coste | Solo lectura |
| `GET` | `/api/opportunity-radius` | Ranking de prospección por radio (`lat,lon,miles,class`) | Solo lectura; `rtuRange`, confianza × frescura − conflictos, coste \$0 |
| `GET` | `/api/holdout/status` | Estado Holdout CV + `contactHoldout` | Solo lectura; QA `isValid: false`; `contactHoldout` exige `>= 10` |
| `GET` | `/api/active-learn/stats` | Métricas AL, telemetría APIs y `intelPerfMetrics` | Solo lectura; `vaultPath` sanitizado a basename |
| `GET` | `/api/active-learn/download-yolo.zip` | Descarga ZIP YOLO existente | **Estricto solo lectura** (404 si no existe; usar `POST /api/active-learn/export-yolo`) |
| `POST` | `/api/detect-rtus` | Detección CV/LiDAR/OEM/Multi-IA Z20->Z21 | Escribe caché tiles; no usar en túnel público durante QA |
| `POST` | `/api/save-building-audit` | Guarda auditoría con los 5 campos de evidencia | Persistencia atómica en `SAVED_AUDITS` + vault |
| `POST` | `/api/generate-building-pdf` | Genera PDF técnico (`reportlab`) | Usa `Sin verificar` por defecto, encuadre BETA y nota de directivos |
| `POST` | `/api/holdout/toggle`, `/api/holdout/benchmark` | Gestión/evaluación Holdout | Marca benchmarks QA con `isValid: false` |
| `OPTIONS` | `*` | Preflight CORS | Incluye `X-Mapillary-Key` en `Access-Control-Allow-Headers` |

---

## 5. Reglas Críticas de No Ruptura y Persistencia
1. **Archivos protegidos (NUNCA editar manualmente cuando hay procesos de captura/entrenamiento corriendo)**:
   - `data/active_learning_bank.json`
   - `data/captcha_golden_atlas.jpg`
   - `data/saved_audits.json`
   - `data/holdout_census.json`
   - `data/rtu_reference_atlas.json`
   - Cualquier migración o esquema nuevo (`lastBenchmark.isValid`, `contactHoldout`, 5 campos de auditoría) debe hacerse mediante **lazy-migration en código al leer/servir** (`_lazy_backfill_audit_record`, `_ensure_holdout_schema`).
2. **Componentes intocables salvo orden explícita**: Pipeline `Z20 -> Z21`, filtros físicos, LiDAR USGS, Golden Atlas, `singleShotMode`, pills móviles, radios `0/25/100/250 m` dentro de parcela y `js/tonnage_engine.js`.
3. **Verificación pública**: Contra el túnel público (`trycloudflare.com`), ejecutar **únicamente `GET` y `OPTIONS`**; pruebas con `POST` o mutaciones se validan contra `http://127.0.0.1:8089`.
4. **Persistencia Continua**: `save_active_bank()`, `save_saved_audits()` y `save_holdout_census()` escriben de forma atómica (`flush` + `os.fsync` + `os.replace`) en `data/` y en `PERSISTENT_VAULT_DIR`, con bucle de respaldo cada 60 s y sincronización opcional a la rama remota `training-state`.
