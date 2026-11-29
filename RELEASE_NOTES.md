# RELEASE_NOTES — HVAC Rooftop Locator DELUXE

**Última actualización:** 2026-11-28 (`v1.5.1-api-status`, estado real de APIs — ya configuradas en servidor)<br>
**Versión:** `1.5.1-api-status` (Edición DELUXE — **BETA orientativa · 100% trazable / 0 invenciones**)<br>
**Documentación técnica viva:** ver [`PROJECT_CONTEXT.md`](./PROJECT_CONTEXT.md) para arquitectura, jerarquía de fuentes, contratos de API y reglas de no ruptura.

---

## Historial Cronológico de Cambios

### [Fix v1.5.1] El wizard deja de pedir APIs ya activas y muestra su estado real (2026-11-28)
- **Duda del usuario**: el «Paso 2 de 4» decía «Conecta tus APIs gratuitas» y el modal decía «Agrega una o varias APIs». Sin embargo `GET /api/active-learn/stats` confirma que la bóveda del servidor ya tiene **6/7 proveedores configurados** y compartidos con el móvil: `gemini`, `moondream`, `roboflow` activos; `groq` y `openrouter` con `HTTP 429` temporal; `mistral` con `HTTP 402` (sin plan). `mapillary` es opcional y sigue sin token; `usgs_lidar` y `njogis_mod4` son públicos `$0` y están activos.
- **Corrección de texto**: el Paso 2 pasa a «La IA ya está configurada en el servidor — no pegues claves» y muestra un panel derivado de `apiTelemetry` en vivo: `✅ Operativas ahora`, `⚠️ Con límite o plan` (con fallback local), `⚪ Opcional sin token` y `📐 Públicas $0 activas`. El botón ahora dice «✨ Ver detalle / rotar mis llaves (opcional) →».
- **Corrección funcional**: `saveAllAiKeys()` ya no muestra el `alert` «Ingrese al menos una API Key…» cuando los campos están vacíos pero la bóveda del servidor tiene llaves (`replace:false` las conserva). El toast pasa a «⚡ Usando llaves activas de la bóveda del servidor (móvil incluido)» y el badge deja de mostrar `0 Roles IA`. El modal indica que los inputs vacíos son por seguridad y que el placeholder `🔒 Activa en servidor` es el estado real.
- **Guía rápida**: la sección 2 deja de recomendar claves “gratuitas o de pago” ni Google Maps con facturación; ahora explica que no hay que configurar nada para escanear y que solo se pueden rotar llaves **gratuitas** de forma opcional.
- **Honestidad del estado**: cada proveedor de la bóveda muestra su `statusText` real con `✅` o `⚠️` (429/402), no un genérico «activa»; el badge tras «Usar servidor» cuenta solo **6 llaves** de proveedores, no 8 (USGS LiDAR y catastro NJ son fuentes públicas `$0`, no llaves). El botón de la barra superior pasa a «Ver estado real de las APIs…».
- **Sin cambios de pipeline**: no se tocan claves, bóveda, detección Z20→Z21, LiDAR, holdout ni flujo de 3 checks. Cache-buster `js/app.js?v=3.21`; versión `1.5.1-api-status` en `/api/health`.
- **Verificación `TEST: PASS` (2026-11-28)**: en Pixel 9 Pro XL por CDP y en Chrome headless 1440×900, el Paso 2 muestra el panel vivo, los estados `429/402` se marcan con `⚠️`, los campos de llave muestran `🔒 Activa en servidor`, «Usar servidor» no lanza `alert`, el toast es «⚡ Usando llaves activas de la bóveda…» y el badge dice `6 llaves configuradas en servidor`. `0` errores de consola y `0` alertas; los POST (`/api/sync-ai-keys`, `/api/optimize-ai-configs`) se interceptaron en el navegador para no alterar la bóveda. Sintaxis `node --check js/app.js` y `py_compile server.py` correctos.

### [Interfaz v1.5.0] Instrument Panel, flujo primero y filtrado fluido (2026-11-28)
- **Estilo elegido A — *Instrument Panel***: grafito + cobalto. Fondo `#0B0E13`, superficie `#11151C`, tarjeta `#171C24`, acento `#6E9BF5`, secundario `#5AD1C1`, texto `#E6E8EB` / `#9AA3AE`, success `#4CC38A`, warning `#E8B35C`, danger `#F07A7A` (contraste AA holgado). El cobalto no compite con verde/ámbar/coral, que siguen siendo **estado** de auditoría. Se mantienen Plus Jakarta Sans + JetBrains Mono con `tabular-nums`, y se suben los textos críticos de 8–10 px a 11–12 px.
- **Objetivos táctiles**: chips, botones de herramientas, módulos de sidebar, checks del flujo y CTA pasan a **44 px** en móvil (`pointer: coarse`). Se conservan intactos pills móviles, radios `0/25/100/250 m` y controles de círculo.
- **Flujo primero**: la sección «🧾 Flujo de trabajo · 3 aprobaciones manuales» se renderiza justo después de la cabecera; antes estaba en sexto lugar, a ~2.420 px en móvil. Se eliminan los **dos juegos duplicados de checks** (cabecera y sección) y queda uno solo. Nueva tarjeta «🧭 Siguiente paso» con progreso `n/3 · %`, segmentos `01/02/03` y acción sugerida (confirmar conteo → aprobar 1 → aprobar 2 → 5 URLs + Street View → aprobar 3). Nada se bloquea ni se aprueba automáticamente.
- **Guardado unificado**: `💾 Guardar flujo` pasa a ser **✅ Completar estudio**, que guarda el expediente y avisa de los checks que faltan sin bloquear. `💾 Auditoría + IA` queda explícitamente separada y con tooltip: entrena IA, **no marca checks**. La versión del badge (`v1.0`) se sincroniza con `v1.5` y el wizard deja de numerar botones inexistentes.
- **Rendimiento (sin tocar pipeline, filtros físicos, LiDAR ni detección)**: `applyFilters()` dejó de reconstruir 1.654 polígonos de Leaflet cuando el conjunto y la geometría no cambian (firma `_lastBuildingsOverlaySignature`), el orden cachea `_potentialUnits` por edificio (29.468 → 6.922 llamadas) y la lista izquierda se genera con una sola cadena HTML + delegación de clics. `categoryColors`, círculos de RTU, capa verde y radios quedan intactos.
- **Mediciones reales**: Pixel 9 Pro XL (448×771 CSS px, DPR 2.25): `load 461 ms`, `applyFilters 53,6 ms` (antes `147 ms`), `renderBuildingsOverlay 1,6 ms` (antes `51,5 ms`), long task `67 ms` (antes `162 ms`), scroll mediana `16,7 ms` (60 fps), 0 errores de consola. PC headless 1440×900: `DCL 749 ms`, sin long tasks, `applyFilters 38,2 ms`, scroll mediana `16,8 ms`.
- **Verificación `TEST: PASS` en Android real**: clic en tarjeta por delegación cambia el edificio; ciclo `0/3 → 1/3 → 2/3 → 3/3 → Procesado`, capa verde con 1 capa, toast «✅ Estudio completado · 3/3 checks · IA sin entrenar», 4 POST de `building-workflow` interceptados en el navegador para no contaminar las auditorías reales. Cache-busters: `styles.css?v=1.5`, `app.js?v=3.19`, `map.js?v=3.13`; `/api/health` en `1.5.0-instrument-panel`.

### [Hotfix v1.4.1] Repintado real del drawer al aprobar checks (2026-11-28)
- **Bug detectado en prueba móvil real**: `_postWorkflowState()` llamaba a `this.renderDrawer()`, método que no existe. El `POST /api/building-workflow` sí persistía, pero la excepción cortaba `applyFilters()` y `renderGlobalStats()`: el drawer no se actualizaba, el contador `n/3` quedaba viejo y la capa verde no se repintaba al llegar a 3/3.
- **Corrección**: llamar a `this.renderProspectDrawer(b)` con el edificio vigente. Frontend servido como `js/app.js?v=3.16`; versión y documentación sincronizadas a `1.4.1-workflow-fix`. Backend, banco de entrenamiento, holdout y contrato de la API quedan intactos.
- **Verificación en Android real** (Pixel 9 Pro XL, Chrome, 448×771 CSS px, DPR 2.25) mediante ADB Wi‑Fi + CDP: panel «Mis estudios», botón «Cola de trabajo», sort `potential`, drawer con los 3 checks, ciclo `0/3 → 1/3 → 2/3 → 3/3 → Procesado`, capa verde con `fillColor #22c55e` y reversión a `0/3`, sin errores de consola. Para no contaminar las 41 auditorías reales se interceptó la respuesta del endpoint en el navegador; el backend ya había sido validado con POST solo en `127.0.0.1`.
- **Batería aleatoria posterior**: 4 edificios distintos repitieron el ciclo completo (24 respuestas interceptadas) sin errores; filtros verificados (`work` 39, `processed` 0, `queue` 1.654 ordenados por potencial, `all` 1.654 con 150 tarjetas visibles). El marcador «Ventilador» se dibujó en `boundingBoxLayerGroup` como círculo ámbar discontinuo `#f59e0b` con popup «🌀 Fan (Aprendizaje IA)», no entró en `preAuditRTUs`, no cambió el conteo y se borró correctamente; su muestra negativa y borrado también se interceptaron. Datos reales intactos al cierre: 41 auditorías, 532 positivas / 600 negativas / 1.452 sesiones.

### [Flujo comercial v1.4.0] Tres checks manuales, cola ordenada, verde macro y expediente (2026-11-28)
- **Regla de procesado**: un edificio solo pasa a **Procesado** cuando el usuario aprueba manualmente 1) conteo de equipos, 2) información de contacto y 3) dirección + 5 fotos URL distintas + enlace de Street View. Hasta entonces queda en **En trabajo**. Ningún dato se bloquea: los campos siguen siendo editables y usables.
- **`POST /api/building-workflow`**: persiste `workflowChecks`, `workflowStatus`, `photoEvidence`, `contact` y `commercialDossier` dentro de `SAVED_AUDITS`, con rollback en memoria si falla la escritura atómica. Las `41` auditorías legadas se migran en lectura a `in_progress` sin tocar JSON. La aprobación de fotos exige 5 URLs http(s) distintas y Street View (sugerido por coordenadas cuando no hay enlace guardado); no se guardan binarios. La respuesta declara `trainedSamplesAdded: 0` y `estimatedCostUsd: 0`: **no entrena IA, no escribe holdout y no calcula dinero**.
- **Mapa**: `renderProcessedOverlay()` en `js/map.js?v=3.12` dibuja los edificios 3/3 en verde transparente (`#22c55e`, `fillOpacity 0.09`) en una capa propia, `interactive: false`, sin tocar `categoryColors`, los círculos verdes de conteo ni los radios `0/25/100/250 m`.
- **Lista izquierda**: selector de orden (`potential` por defecto) aplicado **antes** del corte de 150 tarjetas; potencial = número real de círculos si existe, si no rango por huella `techo/4000..2500` (tope 40, marcado `proxy N3 / no medido`). Botón **📋 Cola de trabajo** muestra los no procesados por mayor potencial. `countReady` deriva el conteo listo de `countConfirmed` **o** de `confirmedUnits.length`, sin reescribir los 41 registros reales.
- **Organizador**: panel **📁 Mis estudios** separa Procesados / En trabajo / Cola (top 12), con fecha, progreso de checks y avisos `⚠️QA` / `⚠️dup` para nombres repetidos o registros de prueba.
- **Expediente comercial**: ficha con contacto editable y nota de origen, fotos por URL, `dataOrigin`, investigación propia y resumen para el cliente; **📋 Copiar expediente** genera texto trazable sin precios, PM, tonelaje ni precisión total.
- **Verificación**: `node --check` en JS (9/9), `py_compile`, POST solo en `127.0.0.1` con banco inmutable durante la prueba (`530` positivas / `600` negativas / `1,442` sesiones antes y después), validación 400 al aprobar fotos con menos de 5 URLs, ciclo `3/3 → 2/3`, y limpieza con restauración byte-a-byte de `saved_audits.json` en `data/` y vault. El registro de prueba quedó eliminado también de la rama `training-state` mediante un commit normal (sin force push), porque el arranque fusiona ese estado remoto; verificación final en local y en público: `41` auditorías, `0` mal migradas, `0` registros QA, `GET/OPTIONS` correctos y CORS case-insensitive. Recargar la app para cargar `map.js?v=3.12` y `app.js?v=3.16` (el `3.15` fue reemplazado por el hotfix v1.4.1).

### [Parche v1.3.1] Desbloqueo visible del holdout y ayuda por hover (2026-11-28)
- Nuevo botón **🔓 Desbloquear** dentro del panel de Auditoría Visual: retira el registro del edificio abierto mediante `POST /api/visual-qa/lock` con `remove:true`, sin editar `data/visual_holdout.json` a mano.
- El botón **🔒 Bloquear holdout** ahora tiene tooltip: explica que si se pulsó por error se debe usar **🔓 Desbloquear**. El desbloqueo también muestra ayuda al dejar el mouse y hay una nota visible para móvil.
- Versiones live: `visual_holdout 1.1`, app `1.3.1-visual-audit`. Sin cambios en el pipeline, las métricas ni el banco de entrenamiento.

### [Auditoría Visual v1.3.0] Holdout externo, métricas por clase y canary (2026-11-28)
- **Módulo aislado**: `js/visual_holdout.js?v=1.0` + `data/visual_holdout.json` (con copia en la bóveda); no modifica el pipeline `Z20→Z21`, filtros físicos, LiDAR, captcha/golden atlas, `singleShotMode`, pills móviles ni radios `0/25/100/250 m`.
- **Instantáneas con vista real**: `POST /api/visual-qa/snapshot` guarda `viewZoom`, `tileSource`, `captureDate`, `season`, `threshold`, `confidence`, `detectorStage` y `classifierStage` desde el edificio abierto, porque `preAuditRTUs` no conserva vista por círculo. `POST /api/visual-qa/lock` exige doble revisión con dos personas distintas y excluye QA, buildings ya vistos por el banco y edificios sin etiquetas; soporta `remove:true` para desbloquear.
- **Métricas externas honestas**: `GET /api/visual-qa/benchmark` calcula TP/FP/FN y matriz de confusión por clase, separa detección de clasificación, aplica IC 95% Wilson, calibración por vista y `isValid` solo con ≥10 azoteas limpias, doble revisión y ≥2 fuentes/estaciones; si no, reporta **Sin medir / pendiente de holdout visual**. Nunca afirma precisión total ni infalibilidad.
- **Aislamiento**: `_is_holdout_coord()` y `_is_holdout_building()` incluyen el censo visual; `POST /api/visual-qa/hard-negative` marca elegibilidad y `POST /api/visual-qa/promote` revalida antes de exportar negativos al banco (`promote_golden: False`). `POST /api/visual-qa/canary` bloquea la promoción de generaciones con regresión.
- **Separación de métricas**: `GET /api/active-learn/stats` añade `visualHoldoutMetrics` con `external: true`, `rankingBasis: "external_holdout_V1"`, `estimatedCostUsd: 0` y `capacityMethod: null`, sin mezclar `mlAccuracyPct`/`overallAccuracyPct` internos. `GET /api/visual-qa/status`, `/benchmark` son solo lectura; `/export` y los `POST` requieren `X-Holdout-Admin-Token` o loopback directo; CORS expone el header en los 3 handlers.
- **Verificación**: 7/7 JS con `node --check`, `py_compile` OK, `/api/health` en `1.3.0-visual-audit`, endpoints locales y público solo `GET`/`OPTIONS` con CORS 204. Sin dinero, sin PM, sin tonelaje. Recargar la app para cargar el nuevo script con cache-buster `v=1.0`.

### [Parche v1.2.1] Undo real, capa del Radar y trazabilidad (2026-11-28)
- Segundo clic en **✅ Confirmar conteo automático** envía ahora `confirmedCount: null` y retira el conteo desde la UI; antes solo existía en el endpoint.
- La capa del Radar se crea de forma diferida (`_ensureLayer()`): el `DOMContentLoaded` de `opportunity_zones.js` corre antes de que `HVACApp` exista, por lo que los círculos del mapa ahora aparecen al abrir el panel. **📍 Por GPS** recalcula `distanceMiles` y el meta muestra `N de M` zonas.
- `GET /api/opportunity-zones` usa `round(minRoofSqFt, 2)` en la clave de caché; `POST /api/confirm-building-count` revierte el cambio en memoria si falla la persistencia. Los nombres OSM se escapan antes de `innerHTML`.
- `Guardar & IA` no reenvía `evidenceSnapshot` con `backfilled: true`. Documentación actualizada: los contadores vivos del banco no son métrica de precisión y los registros de conteo pueden ser mínimos (`_countOnly: true`).
- Versiones live: `opportunity_zones 1.1`, `app 3.13`.

### [Preparación para Campo v1.2] Radar de Zonas + Conteo Confirmado (2026-11-28)
- **`GET /api/opportunity-zones`** (solo lectura + caché): agrupa los `1,650` edificios OSM en celdas de `0.1 / 0.25 / 0.5 mi`, estima un rango de RTUs potenciales por huella (`techo/4,000` a `techo/2,500`, tope 40) y ordena zonas por densidad, frescura, señal de contacto y conteos confirmados. Siempre `rankingBasis: "proxy_BETA"`, `estimatedCostUsd: 0`, `capacityMethod: "N3"` y `Sin medir / pendiente de placa`. UI aislada en `js/opportunity_zones.js` (v1.0 en el corte original, `v1.1` en el parche), accesible desde la barra lateral y el menú del mapa; no modifica `map.js` ni los radios de parcela.
- **`POST /api/confirm-building-count`**: registra `countConfirmed`, `countConfirmedAt`, `confirmedCount`, `countEvidence` y `countNote` dentro del registro ya existente de `SAVED_AUDITS` (sin archivos nuevos; hereda el sync a `training-state`). El conteo se calcula solo en el frontend desde los círculos verdes de la azotea y se marca `countEvidence: "auto_circle_count"`; acepta `confirmedCount: null` para retirar la confirmación. **No entrena IA, no escribe holdout, no calcula dinero**. `/api/save-building-audit` preserva estos campos si después se guarda una auditoría completa.
- Botón **✅ Confirmar conteo automático (N)** en la ficha del edificio: cuenta los círculos verdes visibles (confirmados + pendientes; excluye rechazados y marcadores auxiliares) sin pedir que escribas el número. Insignia en tarjetas/drawer, contador **Conteos listos** en la cabecera y filtro lateral **✅ Conteos confirmados**. Versiones live: `tonnage_engine 3.9`, `lead_exporter 3.8`, `map 3.11`, `opportunity_zones 1.0`, `app 3.12` (actualizados a `1.1` y `3.13` en v1.2.1).

### [Base de Trabajo — Etapas 1 a 3] Holdout 8 campos, capacidad sin marcas y rango N2 honesto (`7010ec9`..`e43014c` — 2026-11-28)
- **Etapa 1 (`7010ec9`) — Contact Holdout mide los 8 campos**:
  - `POST /api/holdout/contact-mark` exige ahora `pamsPin`, `address`, `phone`, `email`, `website`, `ownerName`, `operator` y `decisionMakers`; `null` cuenta como ausente confirmado.
  - Los 10 edificios del censo incorporan `pamsPin` real de NJOGIS MOD-IV y `decisionMakers: null` sin persona nominal verificable en fuentes gratuitas. Benchmark vigente: **`80.0–94.0% (n=10, IC 95%)`**, `80` campos evaluados, `71` aciertos, `isValid: true`.
  - `data/holdout_census.json` pasa a estar versionado; generado vía endpoint administrativo local, nunca editado a mano.
- **Etapa 2 (`f17e79e`) — Capacidad sin marcas ni valores puntuales**:
  - `RTUTonnageEngine.estimateCapacityFromDimensions` deja de inferir marcas y devuelve `btuRating: null`, `probableFans: null`, `candidateBrands: []`, `catalogCostRef: null`, `annualPmCatalogRef: null`, `estimatedCostRange: null` y `annualPmEstimate: null`.
  - Eliminado `_inferCandidateBrands`; la UI, popup y PDF/CSV ya no muestran `Compatible: ...`, `Similitud 6 OEM`, `Chasis / Serie Ref.`, `~BTU est.` ni columna `Marca y Serie`. La guía OEM queda solo como material educativo, no como dato por unidad.
  - Versiones live: `tonnage_engine 3.8`, `lead_exporter 3.8`, `map 3.10`, `app 3.10` (posteriormente `3.9`/`3.11` en Etapa 3).
- **Etapa 3 (`e43014c`) — Rango N2 solo con dos medidas y dentro del catálogo**:
  - Fuera de `18–200 ft²` el motor devuelve `N4`, `minTons/maxTons: null`, `rangeText: "Sin medir (fuera de catálogo)"`, `reason: "footprint_outside_catalog"` y `catalogBoundsSqFt: [18, 200]`; eliminado el fallback de “corchete más cercano”.
  - El calibrador deja de inferir `ancho = longitud / 1.75`: con una sola medida muestra `N4 · Sin medir (ancho pendiente)` y pide medir también el ancho. Versiones live: `tonnage_engine 3.9`, `map 3.11`.
  - Se conservan la unión de corchetes solapados, `rankingBasis: proxy_BETA`, el gate multi-inquilino, Best Buy `suggested + websiteScope: brand`, radios `0/25/100/250 m`, captcha/golden atlas, LiDAR USGS y `singleShotMode`.
- **Verificación de la base**: 6/6 JS con `node --check`; pruebas Node de motor, `getUnitCapacityInfo`, `summarizeBuildingCapacity` y `_calculateBuildingSummary` OK; APIs live en HTTP 200; `estimatedCostUsd: 0`; CORS `OPTIONS` 204 con `X-Mapillary-Key`; deuda histórica identificada: 32/38 auditorías antiguas conservan valores monetarios en JSON crudo sin `capacityMethod`, pero la app los recalcula y bloquea dinero al cargar.

### [Hotfix Frontend Mapa] Corrección `roofSqFt`, Pills `N2` y Calibrador (`js/map.js?v=3.9` — 2026-11-28)
- **Fix `"Error conectando con detector de azotea"`**: Corregido `ReferenceError: roofSqFt is not defined` dentro de `_renderCVDetections` en [`js/map.js`](./js/map.js) usando `safeRoofSqFt` (`roofAreaSqFt` o métrica del edificio) al invocar `summarizeBuildingCapacity`.
- **Pills `N2` y Calibrador**: Actualizado `_createCtrlIcon` para renderizar rangos estimados reales (`~25T`, `5–10T`, `?T`) en lugar de `0T` cuando `estimatedTonnage` es `null`; actualizado popup y estado del calibrador para mostrar rango `N2` sin depender de `estimatedTonnage` ni `estimatedCostRange` puntual; eliminados placeholders de contacto en escaneos de coordenadas arbitrarias.

### [Bloque Final — Fases 0 a 5] Capacidad Trazable, Wikidata Marca, Contact Holdout 10/10 e Higiene (`4ecfbab`..`86f1604` — 2026-11-28)
- **Fase 1 (`4ecfbab`) — Capacidad trazable `N0–N4` y 0 constantes inventadas**:
  - Escalera estricta `N0` (placa) -> `N1` (modelo OEM) -> `N2` (rango de escalones por huella `Z21`) -> `N3` (proxy de área) -> `N4` (`Sin medir · pendiente de placa`).
  - Dinero (`Valor Reemplazo`, `Contrato PM`) restringido exclusivamente a `N0`/`N1`; `N2`/`N3`/`N4` devuelven `null` / `"Pendiente de placa"`.
  - Eliminadas constantes arbitrarias (`estUnits * 15`, `* 2100`, `* 75`, `10x6`, `confidence: 99`, `"$18,000"`, `"Sección 179"`) en [`js/tonnage_engine.js`](./js/tonnage_engine.js), [`js/app.js`](./js/app.js), [`js/map.js`](./js/map.js), [`js/lead_exporter.js`](./js/lead_exporter.js) y [`server.py`](./server.py).
  - Marcados 8/8 registros demo en [`data/somerset_buildings.js`](./data/somerset_buildings.js) (`demo: true`) y excluidos de métricas globales; `capacityPenalty` añadido a `GET /api/opportunity-radius`; columnas CSV `Metodo_Capacidad,Rango_TR,Confianza_Capacidad,Estado_Capacidad`.
- **Fase 2 (`c89f18d`) — Wikidata de marca sugerida (`v2_wd_brand` / `v7_f2_wd_brand`)**:
  - [`property_intel.py`](./property_intel.py) incorpora `_wikidata_brand_core` para recuperar `P856` corporativo cuando falta sitio local (`Best Buy Piscataway Warehouse`, `osm_id=241402498` -> `Q533415 -> https://www.bestbuy.com/`), rechazando entidades foráneas (`Q17216261`) y marcando `websiteScope: "brand"`, `status: "suggested"`, `needsHumanReview: true`, `badgeLabel: "🏢 Sitio de Marca (Sucursal sin confirmar)"`, warning explícito y ledger `"wikidata_brand_p856"`.
- **Fase 3 (`65cf3f4`) — Contact Holdout medible `10/10`**:
  - `POST /api/holdout/contact-mark` restringido por IP loopback/sin proxy o token admin (`HTTP 403` fuera de entorno local) y aislado del `ACTIVE_BANK` vía `_is_holdout_building`.
  - `GET /api/holdout/contact-benchmark` evalúa los 10 edificios en paralelo (`ThreadPoolExecutor`) con caché en memoria (180 s), contabilizando `null` confirmados en denominador y calculando Wilson IC 95% (rango original Fase 3: `78.9–95.1%`; tras la Etapa 1, rango vigente **`80.0–94.0% (n=10, IC 95%)`** sobre 10 edificios reales y 8 campos).
  - UI móvil/desktop en [`js/app.js`](./js/app.js) con indicador `Contacto Holdout: 10/10` y botón `"🧪 Medir contacto"`.
- **Fase 4 (`86f1604`) — Higiene de `/api/captcha/stats`**:
  - `vaultPath` reducido a basename `"HVAC_Somerset_AI_Memory"` (sin rutas absolutas del SO).
  - Eliminado `atlasPreviewB64` (~48 KB) de `/api/captcha/stats`, reemplazado por `hasAtlas: true` + `atlasUrl: "/api/captcha/atlas.jpg"` servido por `GET /api/captcha/atlas.jpg` y consumido por [`js/captcha_trainer.js`](./js/captcha_trainer.js).

### [Bloque D3] Producto, Ranking de Oportunidad e Higiene (`c0a7147` — 2026-11-28)
- **Encuadre honesto BETA**: Eliminado `"la precisión roza el 100%"` en [`index.html`](./index.html); incorporado etiquetado `BETA · rango estimado · verificación en campo pendiente` en modal Multi-IA, drawer ([`js/app.js`](./js/app.js)), encabezado PDF ([`server.py`](./server.py)) y CSV CRM ([`js/lead_exporter.js`](./js/lead_exporter.js)).
- **Prospección por radio (`GET /api/opportunity-radius`)**: Nuevo endpoint de solo lectura (`lat`, `lon`, `miles`, `class`) que rankea candidatos desde `OSM_BUILDINGS` + `SAVED_AUDITS` devolviendo `rtuRange`, `confidenceScore`, `freshnessScore`, `conflictPenalty`, `opportunityScore` y `estimatedCostUsd: 0`.
- **Contact Holdout y validez QA**: Inicialización por código de `HOLDOUT_CENSUS["contactHoldout"]` (`minRequiredForMetrics: 10`; `recallPct`/`precisionPct` en `null` mientras `count < 10`) y marcado automático `isValid: false` / `"prueba interna QA, no válida"` en benchmarks QA sin editar JSONs a mano.
- **Higiene y seguridad operativa**:
  - `provider_tag` agregado en respuestas de `_dispatch_ai_providers_concurrent`.
  - `vaultDir`/`vaultPath` en `/api/health`, `/api/memory/export` y `/api/active-learn/stats` expuestos solo como basename de carpeta (`HVAC_Somerset_AI_Memory`).
  - `GET /api/active-learn/download-yolo.zip` convertido a estricto solo lectura (ya no dispara `build_local_yolo_dataset_and_retrain()` en peticiones `GET`).

### [Bloque D2] Recuperación Gratuita de Contactos y CSV CRM (`75a0120` — 2026-11-28)
- **Wikidata CC0 (`P856` / `P127` / `P159` / `P131`)**: Nueva fuente gratuita `_wikidata_enrich` (rango `68`, licencia `CC0 1.0 Public Domain`, caché 30 días).
- **Cascada automática de Website**: `OSM -> Wikidata P856 -> Gemini Grounding (review_llm) -> RDAP/MX -> Scraper Web`.
- **Scraper profundo cortés (`_scrape_website_deep`)**: Verifica `/robots.txt` y `sitemap.xml`, explora `/contact`, `/locations`, `/stores`, `/about` (máximo 3 páginas/dominio), soporta `ETag`/`Last-Modified`, caché 30 días y extrae JSON-LD (`LocalBusiness`/`Place`/`Organization`/`@graph`) antes que regex HTML.
- **Reglas estrictas de email y Decision Makers**:
  - Correos de rol/buzón genérico (`info@`, `office@`, `sales@`, `contact@`, etc.) y gratuitos quedan en `status: "suggested"` (nunca `"verified"`); `"verified"` exige email nominal corporativo + coincidencia dominio/web + MX activo.
  - Todo `decisionMaker` lleva `needsHumanReview: true` y nota `"Pendiente de confirmar en placa/sitio"` salvo email nominal verificado en dominio oficial.
- **Negative caching 7 días y telemetría de caché**: Métricas `lookupCacheHits` y `lookupNegativeHits` conectadas tanto a `property_intel.py` como a `_LOOKUP_CACHE` en `server.py`.
- **CORS y CSV CRM**: `X-Mapillary-Key` agregado en los 3 handlers CORS/`OPTIONS` de `server.py`; CSV exportado en [`js/lead_exporter.js`](./js/lead_exporter.js) incluye BOM UTF-8 (`\uFEFF`), protección anti-fórmulas (`= + - @ \t \r`), `Fuentes_Licencias` real desde `licenseMatrix` y 5 nuevas columnas (`Verificacion_Tier`, `Fuente_Telefono`, `Fecha_Fuente`, `Conflicto`, `Estado_Evidencia`).

### [Bloque D1b] Verdad de Evidencia, Multi-Inquilino y Persistencia (`e4bf9c0` — 2026-11-28)
- **Propagación multi-inquilino a todo el contacto**: En inmuebles multi-inquilino (`multiTenantNeedsReview: true`), teléfono/email/website/owner/operador heredados de OSM o POI quedan con `status: "needs_review"`, añadiendo `conflictSources` cuando el dominio web no coincide con el nombre esperado del inmueble y badge `"Revisar inquilino"` en UI.
- **Contrato completo de `fieldProvenance`**: Todos los campos exponen `value`, `source`, `url`, `fetchedAtIso`, `license`, `authorityRank`, `status` y `attempts` (con `lastReason` cuando queda `not_found_after_sources`).
- **Persistencia y espera sin frenar mapa**: `saveCurrentBuildingAudit` y `exportFullPdfReport` esperan hasta `9 s` a `awaitPendingLookup` antes de persistir/generar PDF; `SAVED_AUDITS` guarda los 5 objetos de evidencia y aplica `_lazy_backfill_audit_record` en lectura sobre las auditorías existentes.
- **PDF, Holdout UI y Cobertura**: Corregido fallback de PDF de `'Verificado'` a `'Sin verificar'`; UI Holdout exige `count > 0` y benchmark no QA; creado `GET /api/intel/coverage`.

### [Bloque D1] Gate Estricto POI-Edificio (`c3be717` — 2026-11-28)
- Implementado `_evaluate_poi_building_match` en `server.py`: exige coincidencia de número de puerta/calle o similitud de nombre `>= 0.7` antes de asignar POIs cercanos.
- Cuando hay `2+` inquilinos plausibles: `primaryTenant: null`, `tenants: [...]`, `tier: "needs_review"`. Schema de lookup subido a `v4_poi_tenant_gate`.

### [Estabilidad y Móvil] Diagnóstico HTTP 500, Consenso Pinch-Zoom y Clasificación OEM (`9356b91`, `480de56`, `946cfd6`)
- Clasificador OEM top-down **OEM-v3** entrenado sobre referencias visuales e ingeniería de 6 fabricantes comerciales (Daikin, Carrier, Lennox, AAON, YORK, Trane).
- Solucionado HTTP 500 en `/api/detect-rtus` (carrera de caché AL, crash por mediana NaN, `singleShotMode` con `ndarray` y zoom fraccional en gestos pinch móviles).

### [Bloque C] Overpass Bbox con Procedencia y Matriz de Licencias (`2a9c645`)
- Refresh por bbox vía Overpass almacenando `osmTimestamp`, `changeset` y `generatedAt`, recalibración de categorías desde tags OSM y generación formal de `licenseMatrix` en JSON, UI, PDF y CSV.

### [Bloque B] Verificación de Contactos, Snapshots de Evidencia y Holdout (`496ab88`)
- Semáforo de verificación (`verified` / `partial` / `review_llm` / `needs_review` / `unverified`) con exigencia de 2 fuentes independientes / dominio + MX y revisión humana para Gemini.
- `evidenceSnapshot` por edificio (mosaico, fecha, polígono hash, LiDAR, proveedores votantes) y aislamiento total del Censo Holdout (`HOLDOUT_CENSUS`) respecto al banco de entrenamiento.

### [Bloque A] Catastro MOD-IV, Jerarquía de Autoridad y Caché/Cuotas (`b28f3e7`)
- Adaptador NJOGIS con `outFields=*` y whitelist real (`PAMS_PIN`, `IMPRVT_VAL`, `LAND_VAL`, `YR_CONSTR`, `PCL_MUN`), validación de esquema en vivo (`active`/`degraded`), jerarquía explícita `_AUTHORITY_RANK`, normalización E.164, canonicalización US Census, `conflictSources`, TTL/negative cache, circuit breakers y enriquecimiento en radios `0/25/100/250 m` dentro de parcela.

### [Base v1.0.0] Combos 1 + 2 + 3 e Infraestructura LIVE (`2026-11-27`)
- Combo 1: Vector solar `[A1]`, alineación estructural `[A2]`, glare Lab `[A3]`, CV espacial 5-Fold + Platt Scaling `[C1]`.
- Combo 2: Descriptor `sig_v2` `192-d` (`MobileNetV2-ONNX + HOG + HSV + textura`) + Nyström-RBF, SAHI + Rotated WBF `[A4]`, colinealidad `[A5]` y dataset Roboflow/YOLO.
- Combo 3: GeoTIFF Google Solar DSM `[B1]`, persistencia multi-fecha `matchTemplate` `[B2]` (Esri + NJGIN 2020 + Wayback) y persistencia continua hacia `PERSISTENT_VAULT_DIR` + rama `training-state`.
