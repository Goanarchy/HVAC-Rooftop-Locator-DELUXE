# Guía Rápida de Uso — HVAC Rooftop Locator DELUXE v1.5.8-advanced-menu

## 1. Arrancar la Herramienta
- **En Windows (local):** haz doble clic en `start.bat` o ejecuta `python server.py`. Se abrirá `http://127.0.0.1:8089`.
- **En vivo por HTTPS (LIVE desde tu equipo):** ejecuta `start-online.bat`. La URL pública aparecerá en consola, en tu navegador y en `URL_Online.txt`.
- **En nube (Render / Docker):** despliega el repositorio con `render.yaml` o `Dockerfile`.

## 2. Estado de las APIs (No hay que configurar nada para escanear)
1. El servidor ya trae llaves compartidas con el móvil en su bóveda. En el **Paso 2 del Wizard** verás el estado real en vivo: `✅ Operativas ahora`, `⚠️ Con límite o plan` (la app usa fallback local) y `⚪ Opcional sin token`. Los campos de llave aparecen vacíos por seguridad: el placeholder `🔒 Activa en servidor` es el estado verdadero.
2. Fuentes públicas `$0` activas: **USGS LiDAR 3D** (altura real de azotea) y **Catastro NJ MOD-IV** (límites y dueños). La visión local Z20→Z21 funciona aunque algún proveedor externo esté limitado.
3. Solo si quieres **rotar o aportar tus propias llaves gratuitas**, abre **✨ IA Activa** y pégalas; no se borran las del servidor. Pulsa **⚡ Usar servidor / guardar mis llaves** con los campos vacíos para trabajar solo con la bóveda. **🔄 Ver estado real** solo consulta el servidor sin reiniciar pausas; **⚡ Calibrar & Optimizar APIs** sí ejecuta la calibración explícita y muestra latencia/modelos en vivo.
4. No se recomiendan claves de pago ni Google Maps con facturación: el stack es 100% gratuito y KartaView/Roboflow/Moondream cubren la evidencia externa.

## 3. Cómo Entrenar y Mejorar el Sistema Continuamente
Cada acción de entrenamiento **se guarda automáticamente** en disco/bóveda (y en GitHub `training-state` si está configurado):
- **Confirmar unidad real (`✓`)** o **Rechazar falso positivo (`✕`)** en el panel derecho de un edificio.
- **Captcha de Entrenamiento Activo**: abre rondas rápidas sobre distintos techos de Somerset o sobre las dudas del edificio actual.
- **Guardar Auditoría**: conserva el edificio en `💾 Guardados` y cosecha todas sus unidades para re-entrenar el clasificador **MobileNetV2 + Nyström-RBF**.

## 4. Salir a Verificar en Campo (v1.2)
1. Abre **🔥 Radar de Zonas** en la barra lateral (o en el menú del mapa). Ajusta radio, celda, categoría y la casilla **Solo sin conteo**. Pulsa **Buscar zonas**.
2. Cada zona muestra un rango de RTUs potenciales por huella, cuántos edificios la forman y cuántos ya tienen conteo confirmado. Es `proxy_BETA`: **Sin medir / pendiente de placa**, sin pipeline ni dólares.
3. Pulsa **Ver en mapa** para centrar la celda y abrir el mejor edificio de muestra, o **📍 Por GPS** para ordenar desde tu ubicación.
4. En la ficha del edificio, escanea la azotea y pulsa **✅ Confirmar conteo automático (N)**: la app cuenta sola los círculos verdes visibles (confirmados + pendientes) y guarda N sin que escribas nada. Los rechazados y los marcadores auxiliares no se cuentan. Ese edificio pasa al filtro **✅ Conteos confirmados** y la zona lo refleja como verificado; volver a pulsar el botón quita la confirmación.
5. Para corregir o quitar la confirmación, vuelve a tocar el botón. Confirmar un conteo **no entrena IA ni cambia el pipeline**; para entrenar sigue usando **Guardar & IA**.

## 5. Auditoría Visual (v1.3)
1. Abre **🔬 Auditoría Visual** en la barra lateral (o en el menú del mapa). Verás `Sin medir / pendiente de holdout visual` hasta que haya suficientes azoteas limpias; eso es correcto, no es un fallo.
2. Abre un edificio, escanea la azotea y elige la fuente de tile, la fecha y la estación de la vista. Pulsa **📸 Instantánea** para guardar los candidatos con su vista exacta.
3. Para bloquear el holdout, escribe **dos nombres de revisores distintos** y pulsa **🔒 Bloquear holdout**. El servidor marca como contaminado el edificio si ya fue visto por el captcha/banco o si es QA; no cuenta para métricas.
4. Usa **🚫 Negativos duros** para guardar rechazos etiquetados; **📊 Medir** muestra TP/FP/FN, rangos con IC 95% y calibración por vista; **🧪 Canario** detecta regresiones por generación; **⬇ Exportar** copia el informe.
5. En público, los botones de escritura piden el token `HVAC_ADMIN_TOKEN` en el campo **Token admin**. Métricas externas van en `visualHoldoutMetrics`, separadas de las internas; no producen dinero, PM ni tonelaje y no sustituyen la verificación en campo.
6. Si pulsaste **🔒 Bloquear holdout** por error, deja el mouse sobre ese botón: el tooltip indica que debes usar **🔓 Desbloquear**. Pulsa **🔓 Desbloquear** con el mismo edificio abierto para retirar el registro. Tras actualizar, recarga la app para cargar `visual_holdout.js?v=1.1`.

## 6. Categoría «Sin equipos» (v1.5.7)
1. Abre un edificio y, si tras escanear la azotea confirmas que **no hay RTUs**, pulsa **🚫 Marcar sin equipos**. Si hay círculos verdes, la app te pedirá borrarlos antes: evita esconder un lead con equipos detectados.
2. El edificio sale de la cola, de «🔧 En trabajo», de «✅ Procesados 3/3» y del contador de edificios. Aparece solo en el filtro izquierdo **🚫 Sin equipos** y en la sección **🚫 Sin equipos** de «📁 Mis estudios», desde donde puedes volver a abrirlo.
3. Para verlos sin cambiar nada, marca la casilla **Ver sin equipos** junto a «Ordenar»: vuelven a «Todos», al mapa y a las estadísticas mientras la casilla esté activa.
4. Para reintegrarlo de forma permanente, abre el edificio y pulsa **↩️ Quitar marca · volver a la cola**. La marca se guarda en el servidor local; no entrena IA, no toca holdout ni genera dinero, PM o tonelaje.

## 7. Herramientas poco usadas (v1.5.8)
1. En la barra lateral pulsa **⚙️ Avanzado · herramientas poco usadas ▾**. Ahí quedan, plegadas, **🔥 Radar de Zonas**, **🔬 Auditoría Visual**, **🔥 Desgaste**, **🗺️ Límite Somerset** y **🎯 Ver Toda Zona**.
2. Ya no están en el menú **🛠️ Herramientas** del mapa: ahí solo quedan las capas y filtros de imagen, edificios/parqueos, lupa 4x, calibrador y Vista 3D. Ese menú se cierra automáticamente al elegir una herramienta para evitar clics accidentales.
3. Pulsa de nuevo **⚙️ Avanzado · ocultar ▴** para cerrar el panel. Ninguna de estas herramientas cambia el conteo ni aprueba los 3 checks.
