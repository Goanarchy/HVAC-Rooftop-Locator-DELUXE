# NEXT_VERSION_ROADMAP — HVAC Rooftop Locator DELUXE

## v1.3.1 (Entregado: desbloqueo visible del holdout · pendiente la población del holdout)
- **Parche**: botón **🔓 Desbloquear** visible en el panel, tooltip en **🔒 Bloquear holdout** que indica usar desbloqueo si se pulsó por error y nota visible para móvil. Sin cambios en métricas ni en el banco.
- **Entregado**: censo visual app-managed, instantáneas con vista/fecha/estación, doble revisión, TP/FP/FN por clase con IC 95% Wilson, separación detección/clasificación, calibración por vista, canary por generación y `visualHoldoutMetrics` separado de `recognitionMetrics`. `external_holdout_V1`, `estimatedCostUsd: 0`, **Sin medir / pendiente de holdout visual** hasta ≥10 azoteas limpias y dos fuentes/estaciones.
- Poblar ≥10 azoteas reales nunca entrenadas con dos revisores distintos, al menos dos fechas/fuentes de tile y una instantánea por azotea; ejecutar canary antes de aceptar cada generación nueva.
- Publicar el informe externo con rangos Wilson y matriz de confusión; mantener la advertencia de que ninguna medición hace al sistema infalible ni genera dinero/PM.

## v1.1.0 (Planeado)
- Panel visual dentro de la UI mostrando estado de sincronización remota en tiempo real (`Last Saved` / `Cloud Sync OK` consultando `/api/health`).
- Exportación directa de paquetes YOLO/COCO ZIP descargables desde el navegador además de Roboflow Upload.
- Soporte multi-municipio extendible más allá de Somerset, NJ cargando polígonos Overpass dinámicos con caché regional.

## v1.2.0 (Entregado: preparación para campo · pendiente el resto)
- **Entregado**: `GET /api/opportunity-zones` (radar de zonas por densidad de RTUs potenciales) y `POST /api/confirm-building-count` (conteo automático desde los círculos visibles en azotea, sin entrenar IA ni calcular dinero).
- Detección térmica/infrarroja auxiliar y estimación de estado de corrosión superficial en gabinetes envejecidos (>15 años).
- Integración OAuth opcional con CRM (HubSpot / ServiceTitan / Jobber) para enviar auditorías confirmadas en 1 clic.
