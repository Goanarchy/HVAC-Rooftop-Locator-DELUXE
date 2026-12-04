# HVAC Rooftop Locator DELUXE v1.5.14-repair

[![Version](https://img.shields.io/badge/Version-1.5.14--repair%20DELUXE-10B981?style=for-the-badge)](./VERSION)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg?style=for-the-badge)](./LICENSE)
[![Python 3.12+](https://img.shields.io/badge/Backend-Python%203.12%2B%20%2B%20OpenCV-3776AB?style=for-the-badge)](./server.py)
[![ONNX Embedded](https://img.shields.io/badge/Deep%20Learning-MobileNetV2%20ONNX%20%2B%20RBF-7C3AED?style=for-the-badge)](./data/models/mobilenetv2-7.onnx)
[![Health Check](https://img.shields.io/badge/Persistent%20Learning-Auto--Save%20%2B%20Cloud%20Sync-059669?style=for-the-badge)](#-persistencia-continua-del-entrenamiento)

> **Plataforma SOTA de detección fotogramétrica aérea de equipos HVAC tipo paquete (RTUs) y prospección comercial B2B para Somerset, NJ (`1,650` edificios OSM georreferenciados).** Combina visión híbrida `Z20 -> Z21`, embeddings **MobileNetV2 ONNX + HOG/HSV + Nyström RBF**, filtros físicos solares/espectrales, **Google Solar `0.1 m` DSM**, persistencia multi-fecha (**Esri + NJGIN 2020 Leaf-Off + Esri Wayback**) y consenso paginado Multi-IA de 4 roles especializados + soporte ante dudas.

---

## Arquitectura SOTA v1.5.14-repair DELUXE

### Estabilización y reparación integral (`v1.5.14-repair`)
- **Backend (`server.py`)**: bloqueo seguro `_MEMORY_LOCK` sin mantener el lock durante inferencia ONNX en `active_learning_score()`, protección de cooldowns/caches multi-hilo (`_PROVIDER_COOLDOWN_LOCK`), fusión real ponderada en `_run_consensus_batch()` Multi-API, cálculo de `solar_dsm` + candidatos `DSM_grid` antes del WBF, endurecimiento `tpo_bypass_ml` contra techos planos sin relieve, exclusión estricta de `holdout` al entrenar YOLO/Roboflow, límites en `Content-Length` (`16 MB`) y preservación de `workflowChecks`/`photoEvidence`/`noEquipment` en `/api/save-building-audit` y `/api/building-workflow`.
- **Frontend (`index.html`, `js/map.js`, `js/app.js`, `js/lead_exporter.js`)**: eliminación de scripts `<script>` ES-module rotos (`SyntaxError`), ocultación por defecto del Comparador Temporal NJ y `maxZoom: 22` en capas `njOrtho*` para evitar lienzo gris a Z20+, corrección de capa inexistente `njOrtho2025` en caché offline + liberación de `Blob URL`, escape XSS en drawer/tooltips/exportador HTML, capacidad `N2` honesta sin mostrar `0 TR confirmadas` falsos, y sincronización en vivo de badges Multi-IA.

### Flujo comercial y categoría «sin equipos»
- **🚫 Sin equipos (v1.5.7)**: desde la ficha del inmueble puedes marcar los edificios donde no hay RTUs. Pasan a su propia categoría en el filtro izquierdo y en «📁 Mis estudios», y dejan de ocupar la cola, las etapas y las estadísticas. Si hay círculos verdes en la azotea, la app pide borrarlos antes de marcar. El interruptor **Ver sin equipos** los devuelve temporalmente a la vista y el botón **↩️ Quitar marca** los reintegra de forma permanente. `POST /api/set-no-equipment` persiste solo esa marca; no entrena IA, no toca holdout ni calcula dinero.
- **⚙️ Avanzado (v1.5.8)**: Radar de Zonas, Auditoría Visual, Desgaste, Límite Somerset y Ver Toda Zona se agrupan en un submenú plegado de la barra lateral, fuera del menú flotante del mapa. El menú del mapa conserva solo capas/filtros, lupa 4x, calibrador y Vista 3D, y se cierra solo al elegir una herramienta.
- **👥 Contactos posibles para acercamiento (v1.5.9)**: un solo perfil del inmueble reúne los contactos detectados (personas, organizaciones, correos, teléfonos y web, con fuente) y los añadidos a mano, agrupados por tipo, más la galería de fotos y el enlace de Street View. «Actualizar contacto» repite la búsqueda pública; `POST /api/set-outreach-contacts` persiste solo la lista de contactos en `SAVED_AUDITS`. No entrena IA, no toca holdout ni calcula dinero. Los contactos también aparecen en PDF, HTML y CSV. Se corrigió además un sombreado de la variable `re` que impedía generar el PDF.
- **🆕 Sin Procesar (v1.5.10)**: «Sin Revisar» pasa a llamarse **Sin Procesar**. Las etapas son ahora excluyentes: 0 checks → Sin Procesar, 1 o 2 → En trabajo, 3 → Procesados, y Sin equipos va aparte. Guardar una auditoría sin aprobar checks **no** mueve el edificio a En trabajo; aprobar el check 1 de conteo lo saca de Sin Procesar y lo coloca en En trabajo en la lista, en «Mis estudios» y en las estadísticas. Al retirar el check vuelve a Sin Procesar. No cambia conteo, IA, holdout ni dinero.

### Pipeline de Visión & Aprendizaje Real
1. **Aislamiento Exacto de Azotea (`Z20 -> Z21`)**: excluye patios, estacionamientos (`190` zonas de parqueo y `180` patios/jardines) y arreglos solares fotovoltaicos.
2. **Filtros Físicos de Precisión (`[A1]+[A2]+[A3]`)**:
   - Vector solar global $\hat{s}$ de toda la azotea + asimetría direccional para eliminar manchas planas simétricas (`symmetric_flat_stain`).
   - Ejes dominantes del edificio $\pmod{90^\circ}$ para rechazar sombras o artefactos diagonales (`diagonal_shadow_or_clutter`).
   - Detección de glare acrílico en BGR crudo (`specular_skylight`) + segmentación CIE $L^*a^*b^*$ ($K=3$) de la membrana (`TPO_WHITE`, `EPDM_DARK`, `GRAVEL_TEXTURED`, `BITUMEN_GRAY`).
3. **SAHI + Rotated WBF + Colinealidad (`[A4]+[A5]`)**: barrido SAHI enmascarado para techos grandes/heterogéneos, fusión de cajas rotadas (`_rotated_wbf_merge`) y prior estructural de filas sobre vigas (`_apply_roof_row_prior`).
4. **Clasificador Neural + Físico (`[C1]+[C2]` — `82.5%` OOF Espacial / `90.7%` rechazo FP)**:
   - Vector híbrido **`sig_v2` (`192-d`)**: **MobileNetV2 ONNX (`128-d`) + Sobel HOG (`32-d`) + HSV material (`24-d`) + textura/LBP (`8-d`)**.
   - Validación cruzada **5-Fold espacial agrupada por edificio**, **Nyström-RBF + Regresión Logística L2** y **Platt Scaling**, entrenado sobre el banco acumulado (`532` positivos y `600` negativos reales verificados en vivo).
5. **Elevación 3D Real + Persistencia Multi-Fecha (`[B1]+[B2]`)**:
   - **Google Solar `0.1 m/px` DSM GeoTIFF**: mide altura real $\Delta Z$ sobre el plano inmediato del techo (rechaza manchas sin relieve `flat_zero_dsm_height`).
   - **Registro Multi-Fecha (`matchTemplate`)**: verifica persistencia estructural en paralelo sobre **Esri World Imagery + NJGIN 2020 Leaf-Off (`1 ft`) + Esri Wayback histórico**.
6. **Junta Multi-IA Especializada en 4 Roles + Soporte Dudas (`[C3]`)**:
   - **Rol A (`Gemini`)**: Sombras 3D, Solar DSM y alineación estructural.
   - **Rol B (`Groq`)**: Similitud morfológica local ONNX/RBF vs Atlas Dorado.
   - **Rol C (`OpenRouter`)**: Comparación HVAC internet + persistencia multi-fecha.
   - **Rol D (`Mistral` / anti-auto-sesgo)**: Compilador jefe con pesos por precisión histórica.
   - **Soporte Dudas (`Moondream 3.1` + `Roboflow`)**: arbitraje automático + carga de dataset YOLO/VOC (`POST /api/roboflow/upload-and-train`).

---

## Persistencia Continua del Entrenamiento

Todo entrenamiento realizado mediante el **Captcha de Entrenamiento**, botones **✓ Confirmar / ✕ Falso Positivo**, **Guardar Auditoría** y **Auto-Consenso IA** se guarda de forma continua y atómica (`fsync` + reemplazo atómico):

1. **Doble Escritura Local/Volumen (`data/` + `HVAC_PERSISTENT_DIR`)**: escribe simultáneamente en `data/active_learning_bank.json`, `data/saved_audits.json`, `data/captcha_golden_atlas.jpg` y en la bóveda persistente externa (`LOCALAPPDATA/HVAC_Somerset_AI_Memory` en Windows o el disco persistente configurado en `HVAC_PERSISTENT_DIR` en Docker/Render).
2. **Guardado Periódico + Al Apagar (`atexit`)**: hilo de checkpoint cada `60 s` y vaciado automático antes del cierre.
3. **Respaldo Remoto Automático en GitHub (`training-state`)**: al configurar `HVAC_GITHUB_SYNC_TOKEN`, cada entrenamiento se sincroniza en segundo plano a la rama `training-state` del repositorio y se re-fusiona al arrancar en cualquier servidor nuevo sin perder jamás ninguna muestra aprendida.
4. **Endpoints de Salud y Checkpoint**:
   - `GET /api/health` — estado del servidor, conteo de muestras, auditorías y estado de sincronización.
   - `POST /api/active-learn/checkpoint` — fuerza re-calibración, guardado atómico y sincronización inmediata.

---

## Estructura del Repositorio

```
HVAC-Rooftop-Locator-DELUXE/
├── .github/workflows/verify.yml   # CI: validación de sintaxis Python/JS y estructura
├── css/styles.css                 # Interfaz Executive Dark + Glassmorphism + PDF print
├── data/
│   ├── active_learning_bank.json  # Banco entrenado v1.1-base (532 pos, 600 neg, sig_v2)
│   ├── saved_audits.json          # Auditorías verificadas de Somerset, NJ
│   ├── models/mobilenetv2-7.onnx  # Backbone CNN embebido para cv2.dnn
│   ├── somerset_osm_buildings.json
│   └── somerset_zones.json
├── js/                            # Controladores UI, Mapa Leaflet, Captcha, Guía SVG y PDF/CSV
├── server.py                      # Servidor HTTP multihilo + Motor SOTA CV + Multi-IA
├── index.html                     # Aplicación web principal (v1.5.10-unprocessed-stage DELUXE)
├── Dockerfile / render.yaml       # Despliegue directo en nube (Docker / Render / Railway)
├── start.bat                      # Arranque local rápido en Windows (http://127.0.0.1:8089)
├── start-online.bat / .ps1        # Publicador LIVE HTTPS inmediato vía Cloudflare Tunnel
├── requirements.txt / VERSION / LICENSE
└── README.md / PROJECT_CONTEXT.md / RELEASE_NOTES.md / START_HERE_USER_GUIDE.md
```

---

## Inicio Rápido (Local, Tunnel HTTPS y Nube)

### 1. Local en Windows
```powershell
pip install -r requirements.txt
.\start.bat
```
O manualmente:
```powershell
python server.py
# Abrir http://127.0.0.1:8089
```

### 2. Poner LIVE al instante por HTTPS (desde tu PC con `cloudflared`)
```powershell
.\start-online.bat
```
Genera una URL HTTPS pública en vivo y la guarda en `URL_Online.txt`.

### 3. Despliegue Permanente en la Nube (Render / Railway / Docker)
1. Conecta el repositorio `Goanarchy/HVAC-Rooftop-Locator-DELUXE` en Render (usa `render.yaml` automáticamente) o cualquier host Docker (`Dockerfile`).
2. Configura `HVAC_GITHUB_SYNC_TOKEN` (PAT de GitHub) en las variables de entorno para que cada entrenamiento nuevo en producción quede guardado permanentemente en la rama `training-state` aun en planes gratuitos sin disco fijo.

### 4. Preparación para Campo (v1.2)
- **🔥 Radar de Zonas**: `GET /api/opportunity-zones` agrupa los `1,650` edificios en celdas de barrio (`0.1 / 0.25 / 0.5 mi`) y ordena las zonas por densidad de RTUs potenciales. Se abre desde **🔥 Radar de Zonas** en la barra lateral o desde el menú del mapa. Todo está marcado `proxy_BETA`, `Sin medir / pendiente de placa`, `estimatedCostUsd: 0` y sin PM.
- **✅ Confirmar conteo automático por edificio**: al pulsar el botón en la ficha, la app cuenta los círculos verdes de RTU visibles en la azotea (confirmados + pendientes; excluye rechazados y marcadores auxiliares) y registra `countConfirmed`, `confirmedCount`, `countConfirmedAt`, `countEvidence: "auto_circle_count"` y `countNote` dentro del registro existente en `data/saved_audits.json` (sin archivos nuevos y con el sync automático a `training-state`). **No pide escribir el número, no entrena IA, no toca holdout, no calcula dinero**. El filtro **✅ Conteos confirmados** muestra los edificios listos; volver a pulsar quita la confirmación.

### 5. Auditoría Visual (v1.3.0) — medición externa, no infalibilidad
- **🔬 Auditoría Visual** en la barra lateral o en el menú del mapa guarda una **instantánea** de la azotea abierta con vista (`viewZoom`/`tileSource`), fecha, estación, confianza y etapas `detectorStage`/`classifierStage` (porque `preAuditRTUs` no conserva la vista por círculo).
- **Doble revisión obligatoria** con dos personas distintas para bloquear una azotea como holdout. El servidor descarta edificios ya vistos por el captcha/banco, QA/prueba o sin dos revisiones coincidentes (`eligibility.clean`).
- **Métricas honestas**: TP/FP/FN y matriz de confusión por clase (`rtu_package`, `false_positive`, `exhaust_fan`, `condenser`, `skylight`, `roof_seam`, `shadow`, `doubtful`), detección vs clasificación, IC 95% Wilson, calibración por vista y canary por generación. Con menos de 10 azoteas limpias, sin doble revisión o con una sola fuente/estación reporta **Sin medir / pendiente de holdout visual**; nunca afirma precisión total ni infalibilidad.
- Se expone en `visualHoldoutMetrics` de `GET /api/active-learn/stats`, separado de `recognitionMetrics`; `external: true`, `rankingBasis: "external_holdout_V1"`, `estimatedCostUsd: 0`, sin tonelaje, sin PM, sin dólares. Endpoints de solo lectura: `GET /api/visual-qa/status`, `/benchmark`; exportación y mutaciones (`/export`, `/lock`, `/snapshot`, `/hard-negative`, `/promote`, `/canary`) requieren token `X-Holdout-Admin-Token` o ejecución local directa.
- Persistencia app-managed en `data/visual_holdout.json` (+ bóveda); no se edita a mano. Los holdout visuales quedan excluidos de entrenamiento; «Promover» niega cualquier negativo perteneciente a un edificio bloqueado. Si se bloqueó por error, el panel muestra **🔓 Desbloquear** y el tooltip de **🔒 Bloquear holdout** lo indica; el desbloqueo usa `remove:true` sin tocar el JSON manualmente.

---
*HVAC Rooftop Locator DELUXE v1.5.10-unprocessed-stage — Estándares ASHRAE 90.1 · EPA AIM Act · Fotogrametría Z21.*
