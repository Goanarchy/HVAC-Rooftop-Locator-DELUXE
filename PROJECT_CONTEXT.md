# PROJECT_CONTEXT — HVAC Rooftop Locator DELUXE

> **Protocolo Obligatorio para Cualquier IA / Desarrollador Futuro**
> Cada vez que se modifique código, lógica, endpoints, UI o reglas de negocio en este repositorio, **ES OBLIGATORIO actualizar este archivo (`PROJECT_CONTEXT.md`) y el registro cronológico en [`RELEASE_NOTES.md`](./RELEASE_NOTES.md)** antes del commit final, reflejando: (1) estado actual verificado, (2) cambios de arquitectura/lógica, (3) métricas observadas y (4) nuevos invariantes o riesgos.

---

## 1. Estado Actual de la Aplicación (Snapshot v1.5.4 — borrado exacto de círculos — 2026-11-28)
- **Nombre y versión**: `HVAC Rooftop Locator DELUXE v1.5.4-circle-delete` (etiquetada explícitamente como **BETA orientativa** · 100% trazable, 0 invenciones). `APP_VERSION` en [`server.py`](./server.py), `VERSION`, cabecera de [`index.html`](./index.html), README y guía rápida permanecen sincronizados; `/api/health` debe devolver `"version": "1.5.4-circle-delete"`.
- **Base anterior**: commits `7010ec9` (Etapa 1), `f17e79e` (Etapa 2) y `e43014c` (Etapa 3), cerrados con tag `v1.1.0-base`. La Etapa 4 (website y `decisionMakers` con evidencia explícita) sigue pendiente; las mejoras de campo `v1.2.x` y la auditoría visual `v1.3.x` se añadieron como módulos aislados sin tocar esa base. Los tags `v1.2.0-field-readiness`, `v1.2.1-field-readiness`, `v1.3.0-visual-audit` y `v1.3.1-visual-audit` quedan intactos; `v1.4.0-workflow` añade el flujo comercial sin tocar esa base; `v1.4.1-workflow-fix` corrige el repintado tras aprobar checks; `v1.5.0-instrument-panel` reordena la interfaz y optimiza el filtrado sin tocar esa base; `v1.5.1-api-status` corrige el wizard para que no pida llaves ya configuradas y muestra su estado real; `v1.5.2-internal-tuning` añade cachés de orquestación, hace visible la autocalibración interna y separa «ver estado» de «calibrar»; `v1.5.3-api-resilience` conecta y calibra en vivo las 7 APIs desde la bóveda del servidor y respeta `Retry-After` en 429; `v1.5.4-circle-delete` corrige el borrado de círculos con IDs repetidos y evita repintados completos innecesarios.
- **Zona activa principal**: Somerset County, NJ (`1,650` edificios cargados vía `GET /api/buildings` desde `data/somerset_osm_buildings.json` / `data/somerset_buildings.js`, más análisis por coordenadas arbitrarias).
- **Coste operacional de APIs**: **`$0.00` (`estimatedCostUsd: 0.0`)**. Stack 100% gratuito; prohibido integrar APIs de pago (Google Places, Clearbit, Apollo, Hunter, ZoomInfo, Smarty, Geocodio de pago, o scraping de LinkedIn/Facebook).
- **Estado verificado en vivo tras Etapas 1–3**:
  - Banco de Aprendizaje Activo (`ACTIVE_BANK` / `/api/active-learn/stats`) al cerrar `v1.1.0-base`: `532` positivas, `600` negativas, `653` edificios cubiertos de `1,650`, generación `273`, `mlAccuracyPct: 90.6%`, `overallAccuracyPct: 82%`, `38` auditorías guardadas. En `v1.2.x` estos contadores siguen cambiando con el uso real en campo; son estado observado, **no una métrica de precisión**.
  - Prospección por radio `GET /api/opportunity-radius`: `rankingBasis: "proxy_BETA"`, `estimatedCostUsd: 0`, `capacityPenalty` en `N2`/`N3`/`N4`.
  - **Radar de Zonas (`GET /api/opportunity-zones`)**: agrupa edificios OSM en celdas de `0.1 / 0.25 / 0.5 mi`, con rango de RTUs potenciales por huella (`techo/4,000` a `techo/2,500`, tope 40), frescura, señal de contacto y ratios de conteo confirmado. `rankingBasis: "proxy_BETA"`, `estimatedCostUsd: 0`, `capacityMethod: "N3"`, sin tonelaje firme. UI aislada en `js/opportunity_zones.js?v=1.1` (capa creada de forma diferida cuando el mapa ya existe); no modifica `map.js` ni los radios de parcela.
  - **Conteo automático por edificio**: `POST /api/confirm-building-count` escribe solo `countConfirmed`, `countConfirmedAt`, `confirmedCount`, `countEvidence` y `countNote` dentro de un registro de `SAVED_AUDITS`; si el edificio aún no tenía auditoría, crea un registro mínimo con `_countOnly: true` (sin archivos nuevos). El frontend ya no pide el número: `HVACApp.countRooftopCircles()` cuenta los círculos verdes de `preAuditRTUs` con coordenadas válidas (confirmados + pendientes; excluye `rejectedSpots` y `trainingMarkers`) y envía `countEvidence: "auto_circle_count"` con nota trazable. Un segundo clic en el mismo botón envía `confirmedCount: null` y retira la confirmación. No entrena IA, no escribe holdout, no calcula dinero. `/api/save-building-audit` preserva estos campos y no reenvía `evidenceSnapshot` marcado como `backfilled`. Filtro lateral `✅ Conteos confirmados`.
  - **Auditoría Visual (`v1.3.1`)**: módulo aislado en `js/visual_holdout.js?v=1.1` y `data/visual_holdout.json` (copia en vault). `GET /api/visual-qa/status`, `GET /api/visual-qa/benchmark`, `GET /api/visual-qa/export` y los `POST /api/visual-qa/{lock,snapshot,hard-negative,promote,canary}` administrativos (token `X-Holdout-Admin-Token` o loopback sin proxy). Captura **instantáneas** con vista (`viewZoom`/`tileSource`), fecha, estación, `confidence`, `detectorStage` y `classifierStage`, porque `preAuditRTUs` no guarda vista por círculo. Exige doble revisión con personas distintas y excluye edificios ya vistos por el banco (`_visual_bank_contamination`). Calcula TP/FP/FN y matriz de confusión por clase, detección vs clasificación, IC 95% Wilson, calibración por vista y canary de regresión por generación. `isValid` solo con ≥10 azoteas limpias, doble revisión y ≥2 fuentes/estaciones; si no, reporta **Sin medir / pendiente de holdout visual**. Se expone como `visualHoldoutMetrics` separado de `recognitionMetrics`; no mezcla `mlAccuracyPct`/`overallAccuracyPct`, no calcula dinero, PM ni tonelaje. Los holdout visuales se bloquean para entrenamiento vía `_is_holdout_coord()`; «Promover» solo exporta negativos duros de azoteas limpias **no bloqueadas como holdout** al banco (`promote_golden: False`, revalidación vía `_is_holdout_building`). El botón **🔓 Desbloquear** retira el registro del edificio abierto vía `POST /api/visual-qa/lock` con `remove:true`; el tooltip de **🔒 Bloquear holdout** indica qué hacer si se pulsó por error, sin editar el JSON a mano.
   - Holdout CV (`HOLDOUT_CENSUS`): `count: 0` edificios patrón activos (benchmark QA marcado `isValid: false` / `"prueba interna QA, no válida"`). El holdout de contacto sí está completo y es válido.
  - **Holdout Contacto (`contactHoldout`)**: **`10/10`** edificios reales verificados de Somerset y **8 campos** (`pamsPin`, `address`, `phone`, `email`, `website`, `ownerName`, `operator`, `decisionMakers`). `evaluatedFieldsTotal: 80`, `hitsTotal: 71`, `isValid: true`, **`precisionRangeText`: `"precisión estimada 80.0–94.0% (n=10, IC 95%)"`**. Ausentes confirmados (`null`) cuentan en el denominador. Por campo: `address`/`pamsPin`/`decisionMakers` `10/10`; `phone` `8/10`; `email` `9/10`; `website` `7/10` con 3 FP; `ownerName` `9/10`; `operator` `8/10`.
  - Auditorías guardadas: `38/38` al cerrar `v1.1.0-base` con los 5 campos de evidencia; en vivo el número crece con el uso real y esos archivos quedan fuera de los commits de código. Deuda histórica conocida: `32/38` conservan `totalTonnage`/`estimatedPipelineValue` numéricos en JSON crudo sin `capacityMethod`; la app los recalcula al cargar y bloquea dinero para `N2/N3/N4`, por lo que no se muestra dinero falso en UI/PDF/CSV. No editar esos archivos a mano.
  - **Flujo comercial (`v1.4.0`)**: tres checks **manuales** por edificio (1 conteo, 2 contacto, 3 dirección + 5 fotos URL + Street View) persistidos por `POST /api/building-workflow` en el registro existente de `SAVED_AUDITS` (o uno mínimo `_workflowOnly: true`). `workflowStatus` es `in_progress` hasta 3/3 y `processed` solo con las tres aprobaciones; nadie queda bloqueado y no se toca `countConfirmed`. Las 41 auditorías legadas se migran en lectura (`_lazy_backfill_audit_record`) a `in_progress` sin escribir JSON. Check de fotos exige 5 URLs http(s) distintas y enlace Street View (sugerido por coordenadas si falta); se guardan solo URLs, nunca binarios. Campos de contacto editables con nota de origen, y `commercialDossier` con `dataOrigin`, `appNotes`, `ownResearch` y `clientSummary`; exportación en texto sin precios. `renderProcessedOverlay()` pinta esos edificios en verde transparente en una capa propia e interactiva:false. La lista izquierda ordena por potencial real de círculos o rango por huella (`techo/4000..2500`, tope 40, `proxy N3`) **antes** del corte de 150 tarjetas; panel «📁 Mis estudios» separa Procesados / En trabajo / Cola y marca duplicados y QA. `countReady` deriva el conteo listo de `countConfirmed` **o** de `confirmedUnits.length` sin reescribir datos. **No entrena IA** (`trainedSamplesAdded: 0`), no escribe holdout, no calcula dinero (`estimatedCostUsd: 0`). En `v1.5.0` el flujo es la **primera sección** del drawer (antes sexta), con un único juego de 3 checks (se eliminaron los duplicados), tarjeta «🧭 Siguiente paso» con `n/3 · %` y CTA `✅ Completar estudio`; el guardado sigue sin bloquear y sin entrenar IA, y `💾 Auditoría + IA` queda como acción explícita y separada.
  - Frontend servido: `js/tonnage_engine.js?v=3.9`, `js/lead_exporter.js?v=3.8`, `js/map.js?v=3.13`, `js/opportunity_zones.js?v=1.1`, `js/visual_holdout.js?v=1.1`, `js/app.js?v=3.22`, `css/styles.css?v=1.5`. `OPTIONS` CORS responde `204` con `X-Mapillary-Key` y `X-Holdout-Admin-Token` permitidos. El wizard lee `apiTelemetry` de `GET /api/active-learn/stats` (llaves enmascaradas, nunca secretos) para mostrar proveedores operativos, limitados u opcionales; `saveAllAiKeys()` con campos vacíos usa la bóveda del servidor (`replace:false`) en vez de bloquear con un `alert`. El filtrado cachea el potencial por edificio en el orden, omite reconstruir la capa de polígonos si conjunto/geometría no cambian y renderiza la lista con una sola cadena HTML + delegación de clics; no toca `categoryColors`, círculos de RTU, radios ni pipeline.
  - Higiene de `/api/health` y `/api/captcha/stats`: `vaultDir`/`vaultPath` sanitizados a `"HVAC_Somerset_AI_Memory"`, sin `atlasPreviewB64` (~48 KB eliminado; reemplazado por `hasAtlas: true` + `GET /api/captcha/atlas.jpg`). `saveAuditFix: "finite_or-null-dims-v1"`.
  - **Cachés de solo orquestación (`v1.5.2`)**: `_Z21_CROP_CACHE` (LRU 128, copia por lectura) reutiliza recortes idénticos; `_SOLAR_DSM_MISS_CACHE` (TTL 1 h, máx. 512) evita repetir el barrido USGS en azoteas sin cobertura; `_DSM_HEIGHT_CACHE` (máx. 4096) memoiza `query_dsm_height_at()` por bundle + coordenada + dimensiones; `fetch_nj_parcel()` y `fetch_somerset_footprints_for_bbox()` usan *single-flight* por clave. Ninguna cambia umbrales, clasificación, filtros físicos, LiDAR, holdout ni archivos de `data/`. «Ver estado real» es solo `GET /api/active-learn/stats`; la recalibración explícita sigue en «Calibrar & Optimizar APIs».
  - **Conexión y calibración viva (`v1.5.3`)**: `POST /api/test-ai-keys` y `/api/optimize-ai-configs` se ejecutan contra `127.0.0.1:8089` con llaves de la bóveda; el navegador solo ve máscaras. Roles activos: Gemini `gemini-3.5-flash-lite` (Rol A), Groq `qwen/qwen3.8-27b` (Rol B), OpenRouter `nvidia/nemotron-3.5-super-vl:free` (Rol C), Mistral `mistral-medium-latest` (Rol D, sin plan/cuota → fallback local), Moondream `moondream3.1-9B-A2B` y Roboflow `rooftop-hvac-mvp/1` como soporte; Mapillary opcional sin token. `_retry_after_seconds()` aplica el `Retry-After` del proveedor (10–300 s) en 429 de Gemini y OpenAI-compatible; Roboflow lee `confidenceThreshold`/`overlapThreshold` desde `ai_provider_configs` (25/45) en vez de constantes. No se cambian modelos por preferencia: los alternativos gratuitos de OpenRouter fallaron o empataron en latencia.
  - **Borrado exacto de círculos (`v1.5.4`)**: los auditorios guardados pueden traer `RTU-xx` repetidos (18 de 43 en el banco actual). Cada círculo se identifica ahora por `id@lat,lon` (6 decimales) en `_unitLayers`, y los botones del mapa/drawer envían ese localizador a `confirmRTUUnit`, `rejectFalsePositiveRTU`, `deleteMistakenRTU` y `deleteLearningMarker`. `deleteRTUUnit()` quita **una sola** unidad (antes `filter` borraba todas las que compartían id) y `removeUnitLayerInPlace()` quita las capas de ese círculo sin repintar la azotea; los círculos auxiliares también se eliminan in-place. El bloqueo por acción usa `id::localizador`, así dos círculos con el mismo id ya no se bloquean entre sí. `renderProspectDrawer`, lista y stats se agrupan en un solo `_scheduleUnitUiRefresh()` en el siguiente frame. Sin tocar detección, umbrales, holdout, dinero ni `data/`.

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
- **`js/map.js`**, **`js/opportunity_zones.js`**, **`js/captcha_trainer.js`**, **`js/rtu_visual_guide.js`**, **`js/tonnage_engine.js`**: Mapa satelital/polígonos, radar de zonas de campo (solo lectura), entrenador captcha Golden Atlas, guía visual OEM y cálculo de tonelaje/catálogo.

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
   - Versionado de esquema (`_SCHEMA_VER_LOOKUP = "v7_f2_wd_brand"`, `_SCHEMA_VER_WIKIDATA = "v2_wd_brand"`) para invalidación limpia.
   - **Fallback Wikidata de marca (`_wikidata_brand_core`, Fase 2)**: Para cadenas/almacenes sin sitio local en OSM (ej. `Best Buy Piscataway Warehouse`, `osm_id=241402498`), consulta la marca corporativa en Wikidata (`Q533415 -> https://www.bestbuy.com/`), rechaza entidades foráneas (`Q17216261`) y marca el sitio con `status: "suggested"`, `websiteScope: "brand"`, `needsHumanReview: true`, `badgeLabel: "🏢 Sitio de Marca (Sucursal sin confirmar)"`, warning `"Sitio de marca; sucursal no confirmada en esta dirección"` y ledger `"wikidata_brand_p856"`, sin propagar teléfonos corporativos genéricos como si fueran locales.
   - Circuit breaker tras 3 fallos consecutivos (`180 s` cooldown), cuotas diarias (`dailyQuota` por servicio) y telemetría de caché (`lookupCacheHits`, `lookupNegativeHits`, `wikidataCacheHits`, `groundCacheHits`, `parcelCacheHits`).
   - `_SOURCE_LICENSE_MATRIX` + `build_license_matrix` registra `{source, license, attribution, commercialOk, requiresAttribution, fetchedAt}` por fuente.

### C. Escalera Trazable de Capacidad `N0–N4` y Dinero Solo con `N0/N1` (Bloque Final Fase 1 + Etapas 2–3)
1. **Jerarquía estricta de capacidad térmica (`js/tonnage_engine.js`, `js/app.js`, `js/map.js`, `js/lead_exporter.js`, `server.py`)**:
   - **`N0` (verified)**: Placa OEM fotografiada o leída explícitamente en campo. Único nivel junto con `N1` que desbloquea valores monetarios (`Valor Reemplazo`, `Contrato PM`).
   - **`N1` (verified)**: Modelo OEM exacto identificado + hoja técnica verificada.
   - **`N2` (estimated)**: Requiere **dos medidas reales** (`lengthFt > 0` y `widthFt > 0`). El motor une todos los corchetes solapados de la huella (`capacityRangeObj`: `{minTons, maxTons, method: "footprint_bracket"|"N2", status: "estimated", confidence <= 60 si abarca >=2 escalones}`), `estimatedTonnage: null`, dinero = `null` (`"Pendiente de placa"`). Fuera del catálogo (`18–200 ft²`) ya **no** existe fallback de “corchete más cercano”: devuelve `N4`, `rangeText: "Sin medir (fuera de catálogo)"`, `reason: "footprint_outside_catalog"` y `catalogBoundsSqFt: [18, 200]`.
   - **`N3` (suggested)**: Proxy exclusivamente por superficie de edificio (`areaSqFt` sin unidades medidas) -> `"Sin medir (proxy)"`, confianza `0`, dinero = `null` (`"Pendiente de placa"`).
   - **`N4` (unknown)**: Sin dos medidas válidas, con una sola medida o fuera de catálogo -> `"Sin medir · pendiente de placa"` / `"Sin medir (fuera de catálogo)"`, `estimatedTonnage: null`, `confidence: 0`, dinero = `null`. El calibrador con una sola longitud muestra `N4 · Sin medir (ancho pendiente)`; **nunca** infiere `ancho = longitud / 1.75`.
2. **Sin marcas ni valores puntuales (Etapa 2)**: `btuRating`, `probableFans`, `candidateBrands`, `catalogCostRef`, `annualPmCatalogRef`, `estimatedCostRange` y `annualPmEstimate` salen neutralizados (`null`/`[]`). Eliminado `_inferCandidateBrands`. La ficha, el popup y el PDF/CSV no muestran `Compatible: ...`, `Similitud 6 OEM`, `Chasis / Serie Ref.` ni `~BTU est.`; el clasificador OEM y la guía visual quedan como contexto educativo, nunca como dato por unidad.
3. **Holdout de contacto con 8 campos (Etapa 1)**: `/api/holdout/contact-mark` exige `pamsPin`, `address`, `phone`, `email`, `website`, `ownerName`, `operator` y `decisionMakers`. `null` confirmado cuenta en el denominador y nunca se reporta `100%` con `count < 10` ni con menos de 8 campos evaluados por edificio.
4. **Constantes arbitrarias eliminadas**: Retiradas de UI, backend, PDF y CSV fórmulas/constantes inventadas (`estUnits * 15`, `* 2100`, `* 75`, `10.0 x 6.0` por defecto en círculos manuales, `confidence: 99`, `"$18,000"`, `"Sección 179"`).
5. **Exclusión Demo y Ranking**: Los 8 edificios de demostración en `data/somerset_buildings.js` llevan `demo: true` con tonelaje/pipeline/PM en `null` y quedan excluidos de `getSomersetOverviewStats()` y `renderGlobalStats()`. `/api/opportunity-radius` aplica `capacityPenalty` a candidatos `N2/N3/N4` y conserva `rankingBasis: "proxy_BETA"`.

---

## 4. Endpoints Principales de la API (`server.py`)

| Método | Ruta | Función | Notas de Seguridad / Higiene |
| --- | --- | --- | --- |
| `GET` | `/api/health` | Estado servidor + persistencia | Expone solo basename de carpeta (`vaultDir`), sin rutas del SO |
| `GET` | `/api/buildings` | Catálogo OSM Somerset | Respuesta pre-serializada gzip |
| `GET` | `/api/saved-audits` | Auditorías guardadas | Aplica `_lazy_backfill_audit_record` en lectura (5 campos evidencia) |
| `GET` | `/api/lookup-business` | Enriquecimiento completo edificio | Registra hits en `_LOOKUP_CACHE`, expone `websiteScope` |
| `GET` | `/api/intel/coverage` | Cobertura por campo, intentos, cuotas y coste | Solo lectura |
| `GET` | `/api/opportunity-radius` | Ranking de prospección por radio (`lat,lon,miles,class`) | Solo lectura; `rtuRange`, `capacityPenalty`, coste \$0 |
| `GET` | `/api/opportunity-zones` | Radar de zonas por celdas (`lat,lon,miles,cellMiles,category,onlyUnconfirmed`) | Solo lectura + caché; `rankingBasis: proxy_BETA`, `estimatedCostUsd: 0`, `capacityMethod: N3` |
| `GET` | `/api/holdout/status` | Estado Holdout CV + `contactHoldout` | Solo lectura; QA `isValid: false`; `contactHoldout` exige `>= 10` |
| `GET` | `/api/holdout/contact-benchmark` | Evalúa lookup en paralelo frente al Contact Holdout (`n>=10`) | Solo lectura + caché 180 s; calcula Wilson IC 95% contando `null` confirmados en denominador |
| `GET` | `/api/visual-qa/status`, `/api/visual-qa/benchmark` | Estado y métricas del holdout visual | Solo lectura; `external: true`, `proxy_BETA`→`external_holdout_V1`, `$0`, **Sin medir** hasta `isValid` |
| `GET` | `/api/visual-qa/export` | Exporta etiquetas/revisiones/negativos duros del censo visual | Requiere token admin o loopback directo |
| `GET` | `/api/active-learn/stats` | Métricas AL, telemetría APIs y `intelPerfMetrics` | Solo lectura; `vaultPath` sanitizado; añade `visualHoldoutMetrics` separado de `recognitionMetrics` |
| `GET` | `/api/captcha/stats` | Métricas Captcha Trainer y Atlas Dorado | `vaultPath` basename `"HVAC_Somerset_AI_Memory"`, sin `atlasPreviewB64`, expone `hasAtlas` + `atlasUrl` |
| `GET` | `/api/captcha/atlas.jpg` | Imagen JPEG del Atlas Visual Dorado | Solo lectura (`Cache-Control: no-store`) |
| `GET` | `/api/active-learn/download-yolo.zip` | Descarga ZIP YOLO existente | **Estricto solo lectura** (404 si no existe; usar `POST /api/active-learn/export-yolo`) |
| `POST` | `/api/detect-rtus` | Detección CV/LiDAR/OEM/Multi-IA Z20->Z21 | Devuelve `N2` con `capacityRangeObj`, `estimatedTonnage: None`, `replacementCost: None` |
| `POST` | `/api/confirm-building-count` | Confirma el conteo automático desde círculos de azotea o lo retira | Parchea solo 5 campos en `SAVED_AUDITS`; `countEvidence: auto_circle_count`; **no entrena IA, no toca holdout, no calcula dinero**; `confirmedCount: null` retira |
| `POST` | `/api/save-building-audit` | Guarda auditoría con los 5 campos de evidencia | Persistencia atómica en `SAVED_AUDITS` + vault; preserva campos de conteo confirmado |
| `POST` | `/api/generate-building-pdf` | Genera PDF técnico (`reportlab`) | `Sin verificar` por defecto, BETA, dinero solo `N0/N1` |
| `POST` | `/api/holdout/contact-mark` | Registra/actualiza ground truth manual de Contact Holdout | Restringido con `HTTP 403` fuera de loopback directo sin headers proxy o token admin; exige los 8 campos y aísla coord/ID de `ACTIVE_BANK` |
| `POST` | `/api/holdout/toggle`, `/api/holdout/benchmark` | Gestión/evaluación Holdout CV | Marca benchmarks QA con `isValid: false` |
| `POST` | `/api/visual-qa/lock`, `/api/visual-qa/snapshot`, `/api/visual-qa/hard-negative`, `/api/visual-qa/promote`, `/api/visual-qa/canary` | Gestión del holdout visual y canary | Admin por token/loopback; `lock` con `remove:true` desbloquea; `promote` exporta negativos limpios y no bloqueados al banco sin golden; los holdout visuales quedan aislados de entrenamiento |
| `OPTIONS` | `*` | Preflight CORS | Incluye `X-Mapillary-Key` y `X-Holdout-Admin-Token` en `Access-Control-Allow-Headers` |

---

## 5. Reglas Críticas de No Ruptura y Persistencia
1. **Archivos protegidos (NUNCA editar manualmente cuando hay procesos de captura/entrenamiento corriendo)**:
   - `data/active_learning_bank.json`
   - `data/captcha_golden_atlas.jpg`
   - `data/saved_audits.json`
   - `data/holdout_census.json`
   - `data/visual_holdout.json`
   - `data/rtu_reference_atlas.json`
   - Cualquier migración o esquema nuevo (`lastBenchmark.isValid`, `contactHoldout`, 5 campos de auditoría, censo visual) debe hacerse mediante **lazy-migration en código al leer/servir** (`_lazy_backfill_audit_record`, `_ensure_holdout_schema`, `_ensure_visual_schema`).
2. **Componentes intocables salvo orden explícita**: Pipeline `Z20 -> Z21`, filtros físicos, LiDAR USGS, Golden Atlas, `singleShotMode`, pills móviles y radios `0/25/100/250 m` dentro de parcela.
3. **Verificación pública**: Contra el túnel público (`trycloudflare.com`), ejecutar **únicamente `GET` y `OPTIONS`**; pruebas con `POST` o mutaciones se validan contra `http://127.0.0.1:8089`.
4. **Persistencia Continua**: `save_active_bank()`, `save_saved_audits()`, `save_holdout_census()` y `save_visual_holdout()` escriben de forma atómica (`flush` + `os.fsync` + `os.replace`) en `data/` y en `PERSISTENT_VAULT_DIR`, con bucle de respaldo cada 60 s y sincronización opcional a la rama remota `training-state`.
5. **Preparación para campo (v1.2)**: El conteo confirmado se guarda **dentro del registro existente** de `SAVED_AUDITS`; no se crea `data/count_confirmations.json` ni otro archivo. El radar de zonas es solo `GET` y deriva TODO del catálogo OSM + auditorías; nunca escribe `data/`. Ninguno de los dos módulos genera pipeline, PM ni dólares: `N2/N3/N4` siguen bloqueados para dinero.
 6. **Flujo comercial (v1.4)**: `POST /api/building-workflow` parchea solo `workflowChecks`, `workflowStatus`, `photoEvidence`, `contact`, `commercialDossier` y `address`; devuelve `trainedSamplesAdded: 0` y `estimatedCostUsd: 0`. Aprobar checks **nunca** debe llamar a `record_active_learning_sample`, tocar holdout, borrar `countConfirmed/confirmedCount` ni reescribir datos a mano. El check de fotos solo acepta URLs http(s) distintas (mínimo 5) y Street View; no se guardan imágenes binarias. La capa verde es no interactiva y vive fuera de `activeLayerGroup`/`boundingBoxLayerGroup` para no alterar selección ni círculos de conteo. El expediente para el cliente es texto redactado por el usuario: la app no inventa precios, PM, tonelaje ni precisión.
