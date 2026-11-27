# RELEASE_NOTES — HVAC Rooftop Locator DELUXE v1.0.0

**Fecha de lanzamiento:** 2026-11-27  
**Versión:** `1.0.0` (Edición DELUXE)

## Novedades de la Versión 1.0.0

### Combo 1 — Filtros Físicos de Precisión y Entrenamiento Real Completo
- Vector solar global de azotea (`[A1]`) con verificación direccional de sombras.
- Alineación estructural a ejes dominantes del edificio mod 90° (`[A2]`).
- Detección de glare especular acrílico en BGR crudo + perfil Lab de membrana (`[A3]`).
- Entrenamiento sobre el 100% del banco (`213` positivos, `421` negativos) sin truncamientos, validación cruzada 5-Fold espacial por edificio, Platt Scaling, pesos `2.0x`/`2.2x` en casos difíciles y cosecha automática desde `SAVED_AUDITS` (`[C1]`).

### Combo 2 — Deep Learning Embebido + SAHI/WBF + Roboflow Training
- Descriptor híbrido `sig_v2` (`192-d`): **MobileNetV2 ONNX (`cv2.dnn`) + Sobel HOG + HSV + LBP/textura** + clasificador no lineal **Nyström-RBF** (`82.5%` exactitud balanceada OOF y `90.7%` rechazo de falsos positivos).
- Barrido **SAHI** enmascarado en azoteas grandes + **Rotated WBF** (`[A4]`) y prior de colinealidad en filas (`[A5]`).
- Integración de subida de dataset YOLO/VOC + negativos *Null* y generación de versiones en **Roboflow** (`POST /api/roboflow/upload-and-train`, botón en UI `#7`).

### Combo 3 — Visión 3D Solar DSM + Persistencia Multi-Fecha
- Decodificador Nativo GeoTIFF float32 `0.1 m/px` de **Google Solar API** (`[B1]`) con cálculo geodésico WGS84 -> UTM y medición $\Delta Z$ local.
- Verificación multi-fecha registrada con `matchTemplate` (`[B2]`) cruzando **Esri + NJGIN 2020 Leaf-Off + Esri Wayback histórico**.

### Infraestructura LIVE y Persistencia Continua Obligatoria
- Soporte directo de variables `PORT`, `HOST`, `HVAC_PERSISTENT_DIR` y respaldo continuo en rama `training-state` (`HVAC_GITHUB_SYNC_TOKEN`) con checkpoint cada 60s, `atexit`, `/api/health` y `/api/active-learn/checkpoint`.
- Empaquetado listo para despliegue (`Dockerfile`, `render.yaml`, `Procfile`, `requirements.txt`, `start.bat`, `start-online.bat` + CI `.github/workflows/verify.yml`).
