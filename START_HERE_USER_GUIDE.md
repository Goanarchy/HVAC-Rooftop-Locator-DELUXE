# Guía Rápida de Uso — HVAC Rooftop Locator DELUXE v1.2.1-field-readiness

## 1. Arrancar la Herramienta
- **En Windows (local):** haz doble clic en `start.bat` o ejecuta `python server.py`. Se abrirá `http://127.0.0.1:8089`.
- **En vivo por HTTPS (LIVE desde tu equipo):** ejecuta `start-online.bat`. La URL pública aparecerá en consola, en tu navegador y en `URL_Online.txt`.
- **En nube (Render / Docker):** despliega el repositorio con `render.yaml` o `Dockerfile`.

## 2. Configurar APIs (Opcional pero Recomendado)
1. Haz clic en **✨ Configurador Multi-IA** en la barra superior.
2. Agrega tus claves gratuitas o de pago:
   - **Primarias:** Gemini (Rol A Sombras/3D), Groq (Rol B Similitud Local ONNX), OpenRouter (Rol C Internet + Multi-Fecha), Mistral (Rol D Compilador).
   - **Mapas / 3D:** Google Maps API Key (habilita altura real `0.1 m` con Google Solar DSM y lectura de rótulos Street View).
   - **Soporte Dudas:** Moondream y Roboflow (y botón **🚀 Subir Dataset & Entrenar** para crear tu propio detector).
3. Pulsa **⚡ Calibrar & Optimizar APIs** para verificar latencia y modelos disponibles.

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
