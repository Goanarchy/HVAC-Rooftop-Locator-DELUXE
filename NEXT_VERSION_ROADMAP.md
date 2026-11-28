# NEXT_VERSION_ROADMAP — HVAC Rooftop Locator DELUXE

## v1.1.0 (Planeado)
- Panel visual dentro de la UI mostrando estado de sincronización remota en tiempo real (`Last Saved` / `Cloud Sync OK` consultando `/api/health`).
- Exportación directa de paquetes YOLO/COCO ZIP descargables desde el navegador además de Roboflow Upload.
- Soporte multi-municipio extendible más allá de Somerset, NJ cargando polígonos Overpass dinámicos con caché regional.

## v1.2.0 (Entregado: preparación para campo · pendiente el resto)
- **Entregado**: `GET /api/opportunity-zones` (radar de zonas por densidad de RTUs potenciales) y `POST /api/confirm-building-count` (conteo automático desde los círculos visibles en azotea, sin entrenar IA ni calcular dinero).
- Detección térmica/infrarroja auxiliar y estimación de estado de corrosión superficial en gabinetes envejecidos (>15 años).
- Integración OAuth opcional con CRM (HubSpot / ServiceTitan / Jobber) para enviar auditorías confirmadas en 1 clic.
