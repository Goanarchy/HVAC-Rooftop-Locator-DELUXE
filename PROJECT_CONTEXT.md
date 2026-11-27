# PROJECT_CONTEXT — HVAC Rooftop Locator DELUXE v1.0.0

## Resumen Técnico
- **Aplicación**: HVAC Rooftop Locator DELUXE (`v1.0.0`).
- **Dominio**: Detección automática de unidades RTU comerciales y prospección técnica/comercial B2B en Somerset, NJ (`1,636` edificios OSM, `190` parqueos, `180` patios/jardines).
- **Stack**:
  - Backend: Python 3.12+ (`server.py`, `ThreadingHTTPServer`, `opencv-python-headless`, `numpy`, `pillow`, `requests`, `urllib3`). Sin dependencias pesadas de PyTorch ni ONNX Runtime gracias a `cv2.dnn.readNetFromONNX` con `data/models/mobilenetv2-7.onnx`.
  - Frontend: HTML5 + Tailwind CDN + Leaflet + JS modular (`js/app.js`, `js/map.js`, `js/captcha_trainer.js`, `js/tonnage_engine.js`, `js/rtu_visual_guide.js`, `js/lead_exporter.js`).

## Flujo de Decisión (Combos 1 + 2 + 3)
1. **Pasada 1 (Z20 Aislado + SAHI + WBF)**: extrae contornos de azotea limpiando patios/parqueos/paneles solares, agrega propuestas Gemini/Roboflow y SAHI en techos grandes, y fusiona cajas rotadas con `_rotated_wbf_merge`.
2. **Pasada 2 (Z21 0.185 ft/px + Filtros Físicos + ML Híbrido)**:
   - Evaluador `active_learning_score`: bloquea `negative_spots`, filtra relieve plano (`flat_zero_relief`), combina similitud multi-ángulo `576-d` + híbrido `sig_v2` `192-d` (`MobileNetV2-ONNX + HOG + HSV + textura`) con cabeza **Nyström-RBF + L2 + Platt Scaling**.
   - Verificación física en `verify_candidate_z21`: descarta tragaluces especulares (`specular_skylight`), cuadros en `X` (`x_skylight`), parches idénticos a membrana Lab (`membrane_patch_seam`), manchas simétricas (`symmetric_flat_stain`), artefactos diagonales (`diagonal_shadow_or_clutter`) y huellas sin altura 3D en Google Solar DSM (`flat_zero_dsm_height`).
   - `_apply_roof_row_prior`: refuerza unidades colineales en vigas de azotea (`+4.5`).
3. **Persistencia Multi-Fecha (`[B2]`) y Elevación 3D (`[B1]`)**:
   - Sub-registro `(dx, dy)` por `cv2.matchTemplate` entre Google Z19, Esri World Imagery, NJGIN 2020 Leaf-Off y Esri Wayback.
   - Lectura directa de GeoTIFF float32 `0.1 m/px` de Google Solar DSM usando tags TIFF `33550`/`33922` y transformación geodésica WGS84 -> UTM en Python puro.
4. **Super Consenso 4 Roles + Soporte Dudas**:
   - Rol A (Gemini: Sombras 3D/DSM), Rol B (Groq: Similitud ONNX/RBF), Rol C (OpenRouter: Referencia Web + Multi-Fecha), Rol D (Compilador independiente anti-auto-sesgo) y Soporte Dudas (Moondream 3.1 + Roboflow Serverless + `/api/roboflow/upload-and-train`).

## Garantía de Persistencia Continua
- `save_active_bank()` y `save_saved_audits()` escriben con `flush` + `os.fsync` + `os.replace` tanto en `data/` como en `PERSISTENT_VAULT_DIR` (`HVAC_PERSISTENT_DIR` o `LOCALAPPDATA/HVAC_Somerset_AI_Memory`).
- `_continuous_persistence_loop` (60s) + `atexit` vacían cambios pendientes; si `HVAC_GITHUB_SYNC_TOKEN` está presente, sincronizan hacia la rama remota `training-state` y la re-fusionan al arrancar.
