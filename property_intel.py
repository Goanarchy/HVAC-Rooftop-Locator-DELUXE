"""
property_intel.py — Módulo de Catastro Predial NJ (MOD-IV), Agrupación Multi-Techo
y Triangulación Gratuita de Propietarios, Inquilinos y Contactos Comerciales.
"""

from collections import OrderedDict
import concurrent.futures
import hashlib
import json
import math
import os
import re
import threading
import time
import urllib.parse
import urllib.request

_INTEL_LOCK = threading.Lock()
_PARCEL_CACHE = OrderedDict()
_FOOTPRINT_CACHE = OrderedDict()
_LOOKUP_DEEP_CACHE = OrderedDict()

_NJ_PARCEL_ENDPOINTS = (
    "https://services2.arcgis.com/XVOqAjTOJ5P6ngMu/arcgis/rest/services/Parcels_Composite_NJ_WM/FeatureServer/0/query",
    "https://maps.nj.gov/arcgis/rest/services/Framework/Cadastral/MapServer/0/query",
)
_SOMERSET_FOOTPRINTS_URL = (
    "https://services2.arcgis.com/2g2XvfUywwLJoF2c/arcgis/rest/services/Somerset_County_Building_Footprints/FeatureServer/0/query"
)

_PROP_CLASS_LABELS = {
    "1": "Terreno Baldío",
    "2": "Residencial",
    "3A": "Agrícola Regular",
    "3B": "Agrícola Calificada",
    "4A": "Comercial",
    "4B": "Industrial",
    "4C": "Multifamiliar / Apartamentos",
    "4X": "Comercial / Industrial Mixto",
    "15A": "Exento Público / Escolar",
    "15B": "Exento Otros",
    "15C": "Exento Municipal / Condado",
    "15D": "Exento Religioso / Caridad",
    "15F": "Exento Cementerio / Otros",
}


def _http_get_json(url, timeout=8.0, ua="HVACLocatorApp contact@somerset-hvac.org"):
    req = urllib.request.Request(url, headers={"User-Agent": ua})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="ignore"))


def _http_get_text(url, timeout=6.0, limit_bytes=160_000, ua="Mozilla/5.0 (compatible; HVAC-Locator/6.0)"):
    req = urllib.request.Request(url, headers={"User-Agent": ua})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        ctype = (resp.headers.get("Content-Type") or "").lower()
        if ctype and ("text/html" not in ctype and "text/plain" not in ctype and "json" not in ctype):
            return ""
        return resp.read(limit_bytes).decode("utf-8", errors="ignore")


def point_in_ring(lat, lon, ring):
    """Ray-casting estable sobre lista [[lat, lon], ...]."""
    if not ring or len(ring) < 3:
        return False
    inside = False
    n = len(ring)
    j = n - 1
    for i in range(n):
        yi, xi = ring[i][0], ring[i][1]
        yj, xj = ring[j][0], ring[j][1]
        if ((yi > lat) != (yj > lat)) and (lon < (xj - xi) * (lat - yi) / ((yj - yi) or 1e-12) + xi):
            inside = not inside
        j = i
    return inside


def ring_centroid(ring):
    if not ring:
        return 0.0, 0.0
    return sum(p[0] for p in ring) / len(ring), sum(p[1] for p in ring) / len(ring)


def ring_area_sqft(ring):
    if not ring or len(ring) < 3:
        return 0.0
    lat0 = sum(p[0] for p in ring) / len(ring)
    kx = 111412.0 * math.cos(math.radians(lat0)) * 3.28084
    ky = 111132.0 * 3.28084
    area = 0.0
    n = len(ring)
    for i in range(n):
        j = (i + 1) % n
        area += (ring[i][1] * kx) * (ring[j][0] * ky) - (ring[j][1] * kx) * (ring[i][0] * ky)
    return abs(area) * 0.5


def _extract_outer_ring_latlon(geom):
    if not isinstance(geom, dict):
        return []
    gtype = geom.get("type")
    coords = geom.get("coordinates") or []
    raw_ring = []
    if gtype == "Polygon" and coords:
        raw_ring = coords[0]
    elif gtype == "MultiPolygon" and coords and coords[0]:
        best_r = max((poly[0] for poly in coords if poly and poly[0]), key=len, default=[])
        raw_ring = best_r
    out = []
    for pt in raw_ring:
        if isinstance(pt, (list, tuple)) and len(pt) >= 2:
            out.append([round(float(pt[1]), 6), round(float(pt[0]), 6)])
    return out


def fetch_nj_parcel(lat, lon, cache_dir=None):
    """Consulta polígono predial y atributos MOD-IV (Block/Lot/Clase/Dirección/Valor) de NJOGIS sin API key."""
    key = f"{round(float(lat), 4)}_{round(float(lon), 4)}"
    with _INTEL_LOCK:
        if key in _PARCEL_CACHE:
            _PARCEL_CACHE.move_to_end(key)
            return dict(_PARCEL_CACHE[key])

    disk_p = os.path.join(cache_dir, f"parcel_{key}.json") if cache_dir else None
    if disk_p and os.path.exists(disk_p):
        try:
            cached = json.loads(open(disk_p, "r", encoding="utf-8").read())
            if isinstance(cached, dict) and cached.get("polygon"):
                with _INTEL_LOCK:
                    _PARCEL_CACHE[key] = cached
                return dict(cached)
        except Exception:
            pass

    for ep in _NJ_PARCEL_ENDPOINTS:
        try:
            q_url = (
                f"{ep}?geometry={float(lon):.6f},{float(lat):.6f}"
                "&geometryType=esriGeometryPoint&inSR=4326"
                "&spatialRel=esriSpatialRelIntersects&outFields=PAMS_PIN,MUN_NAME,PCLBLOCK,PCLLOT,PROP_LOC,PROP_CLASS,BLDG_DESC,YR_BUILT,SQ_FT,IMP_VALUE,NET_VALUE,CALC_ACRE,OWNER_NAME,OWNERS_NAME,OWNER,ST_ADDRESS,CITY_STATE,ZIP_CODE"
                "&returnGeometry=true&geometryPrecision=6&maxAllowableOffset=0.000015&outSR=4326&f=geojson"
            )
            data = _http_get_json(q_url, timeout=5.5)
            feats = data.get("features") or []
            if not feats:
                continue
            feat = feats[0]
            props = feat.get("properties") or {}
            ring = _extract_outer_ring_latlon(feat.get("geometry"))
            if len(ring) < 3:
                continue

            lats = [p[0] for p in ring]
            lons = [p[1] for p in ring]
            pclass = str(props.get("PROP_CLASS") or "").strip().upper()
            owner_raw = str(props.get("OWNER_NAME") or props.get("OWNERS_NAME") or props.get("OWNER") or "").strip()
            pams_pin = str(props.get("PAMS_PIN") or props.get("GIS_PIN") or "").strip()
            pcl_mun = pams_pin.split("_")[0].strip() if "_" in pams_pin else str(props.get("PCL_MUN") or "").strip()
            parcel_info = {
                "pamsPin": pams_pin,
                "pclMun": pcl_mun,
                "munName": str(props.get("MUN_NAME") or "").strip().title(),
                "block": str(props.get("PCLBLOCK") or "").strip(),
                "lot": str(props.get("PCLLOT") or "").strip(),
                "propLoc": str(props.get("PROP_LOC") or "").strip(),
                "propClass": pclass,
                "propClassLabel": _PROP_CLASS_LABELS.get(pclass, pclass or "Comercial"),
                "bldgDesc": str(props.get("BLDG_DESC") or "").strip(),
                "yrBuilt": props.get("YR_BUILT"),
                "sqFt": props.get("SQ_FT"),
                "impValue": props.get("IMP_VALUE"),
                "netValue": props.get("NET_VALUE"),
                "calcAcre": props.get("CALC_ACRE"),
                "ownerName": owner_raw,
                "mailStreet": str(props.get("ST_ADDRESS") or "").strip(),
                "mailCityState": str(props.get("CITY_STATE") or "").strip(),
                "mailZip": str(props.get("ZIP_CODE") or "").strip(),
                "polygon": ring,
                "bbox": [min(lats), min(lons), max(lats), max(lons)],
                "source": "NJOGIS MOD-IV Parcelas",
            }
            if disk_p:
                try:
                    os.makedirs(cache_dir, exist_ok=True)
                    with open(disk_p, "w", encoding="utf-8") as f:
                        json.dump(parcel_info, f)
                except Exception:
                    pass
            with _INTEL_LOCK:
                _PARCEL_CACHE[key] = parcel_info
                if len(_PARCEL_CACHE) > 256:
                    _PARCEL_CACHE.popitem(last=False)
            return dict(parcel_info)
        except Exception:
            continue
    return None


def fetch_somerset_footprints_for_bbox(min_lat, min_lon, max_lat, max_lon, cache_dir=None):
    """Consulta siluetas oficiales CAD de edificios del Condado de Somerset (gratis, sin API key)."""
    bk = f"{round(min_lat, 4)}_{round(min_lon, 4)}_{round(max_lat, 4)}_{round(max_lon, 4)}"
    with _INTEL_LOCK:
        if bk in _FOOTPRINT_CACHE:
            _FOOTPRINT_CACHE.move_to_end(bk)
            return list(_FOOTPRINT_CACHE[bk])

    disk_f = os.path.join(cache_dir, f"somerset_fp_{hashlib.md5(bk.encode()).hexdigest()[:12]}.json") if cache_dir else None
    if disk_f and os.path.exists(disk_f):
        try:
            cached = json.loads(open(disk_f, "r", encoding="utf-8").read())
            if isinstance(cached, list):
                with _INTEL_LOCK:
                    _FOOTPRINT_CACHE[bk] = cached
                return list(cached)
        except Exception:
            pass

    try:
        q_url = (
            f"{_SOMERSET_FOOTPRINTS_URL}"
            f"?geometry={min_lon:.6f},{min_lat:.6f},{max_lon:.6f},{max_lat:.6f}"
            "&geometryType=esriGeometryEnvelope&inSR=4326"
            "&spatialRel=esriSpatialRelIntersects&outFields=OBJECTID,ADDRESS&returnGeometry=true&geometryPrecision=6&maxAllowableOffset=0.000012&outSR=4326&f=geojson"
        )
        data = _http_get_json(q_url, timeout=5.5)
        out = []
        for feat in data.get("features") or []:
            ring = _extract_outer_ring_latlon(feat.get("geometry"))
            if len(ring) < 3:
                continue
            c_lat, c_lon = ring_centroid(ring)
            area_sq = ring_area_sqft(ring)
            if area_sq < 400.0:
                continue
            props = feat.get("properties") or {}
            out.append({
                "source": "Somerset County CAD Footprints",
                "address": str(props.get("ADDRESS") or "").strip(),
                "polygon": ring,
                "center": [round(c_lat, 6), round(c_lon, 6)],
                "area_sqft": round(area_sq),
            })
        if disk_f:
            try:
                os.makedirs(cache_dir, exist_ok=True)
                with open(disk_f, "w", encoding="utf-8") as f:
                    json.dump(out, f)
            except Exception:
                pass
        with _INTEL_LOCK:
            _FOOTPRINT_CACHE[bk] = out
            if len(_FOOTPRINT_CACHE) > 192:
                _FOOTPRINT_CACHE.popitem(last=False)
        return list(out)
    except Exception:
        return []


def resolve_complex_roofs(lat, lon, primary_b, osm_buildings, cache_dir=None):
    """
    Combina Parcela Oficial NJOGIS + Huellas CAD Somerset + OSM para identificar TODOS los techos
    que pertenecen al mismo predio/complejo comercial (incluidos techos separados o faltantes en OSM).
    """
    parcel = fetch_nj_parcel(lat, lon, cache_dir=cache_dir)
    p_ring = parcel["polygon"] if parcel and parcel.get("polygon") else None

    if parcel and parcel.get("bbox"):
        min_lat, min_lon, max_lat, max_lon = parcel["bbox"]
    elif primary_b and primary_b.get("polygon"):
        pts = primary_b["polygon"]
        lats = [p[0] for p in pts]
        lons = [p[1] for p in pts]
        min_lat, max_lat = min(lats) - 0.0005, max(lats) + 0.0005
        min_lon, max_lon = min(lons) - 0.0006, max(lons) + 0.0006
    else:
        min_lat, max_lat = float(lat) - 0.0008, float(lat) + 0.0008
        min_lon, max_lon = float(lon) - 0.0010, float(lon) + 0.0010

    # Limitar la ventana espacial alrededor del complejo clicado (~240m) para respuesta instantánea < 1s
    min_lat = max(min_lat, float(lat) - 0.0020)
    max_lat = min(max_lat, float(lat) + 0.0020)
    min_lon = max(min_lon, float(lon) - 0.0024)
    max_lon = min(max_lon, float(lon) + 0.0024)

    cad_fps = fetch_somerset_footprints_for_bbox(min_lat, min_lon, max_lat, max_lon, cache_dir=cache_dir)

    candidates = []
    # 1. Huellas CAD Somerset filtradas estrictamente dentro de la parcela (o tocando el click si no hay parcela)
    for fp in cad_fps:
        clat, clon = fp["center"]
        in_parcel = point_in_ring(clat, clon, p_ring) if p_ring else point_in_ring(float(lat), float(lon), fp["polygon"])
        if in_parcel or point_in_ring(float(lat), float(lon), fp["polygon"]):
            candidates.append(fp)

    # 2. Siluetas OSM ya cargadas dentro de la misma parcela predial
    for ob in (osm_buildings or []):
        if not ob.get("polygon"):
            continue
        clat, clon = ob["center"]
        if clat < min_lat or clat > max_lat or clon < min_lon or clon > max_lon:
            continue
        if p_ring and not point_in_ring(clat, clon, p_ring):
            continue
        if not p_ring and ob is not primary_b:
            continue
        candidates.append({
            "source": "OSM Building",
            "address": ob.get("address") or "",
            "name": ob.get("name") or "",
            "polygon": ob["polygon"],
            "center": [clat, clon],
            "area_sqft": float(ob.get("area_sqft") or ring_area_sqft(ob["polygon"])),
            "inner_polygons": ob.get("inner_polygons") or [],
        })

    # Deduplicar edificios duplicados CAD + OSM (< 12 m entre centros), priorizando CAD limpio o mayor área
    dedup = []
    for item in candidates:
        c1 = item["center"]
        merged = False
        for idx, ex in enumerate(dedup):
            c2 = ex["center"]
            d_m = math.hypot((c1[0] - c2[0]) * 111132.0, (c1[1] - c2[1]) * 84600.0)
            if d_m <= 12.0 or (point_in_ring(c1[0], c1[1], ex["polygon"]) or point_in_ring(c2[0], c2[1], item["polygon"])):
                merged = True
                # Conservar el polígono con mejor detalle CAD o mayor área real, preservando inner_polygons de OSM
                ex_inners = list(ex.get("inner_polygons") or []) + list(item.get("inner_polygons") or [])
                prefer_new = (
                    (item["source"].startswith("Somerset") and not ex["source"].startswith("Somerset"))
                    or (len(item["polygon"]) > len(ex["polygon"]) + 2 and item["area_sqft"] >= ex["area_sqft"] * 0.8)
                )
                if prefer_new:
                    item_copy = dict(item)
                    item_copy["inner_polygons"] = ex_inners
                    item_copy["name"] = item.get("name") or ex.get("name") or ""
                    dedup[idx] = item_copy
                else:
                    ex["inner_polygons"] = ex_inners
                    ex["name"] = ex.get("name") or item.get("name") or ""
                break
        if not merged:
            dedup.append(dict(item))

    if not dedup and primary_b and primary_b.get("polygon"):
        dedup.append({
            "source": "OSM Building",
            "polygon": primary_b["polygon"],
            "center": primary_b["center"],
            "area_sqft": float(primary_b.get("area_sqft") or 0),
            "inner_polygons": primary_b.get("inner_polygons") or [],
        })

    if not dedup:
        return None

    # Elegir primero el techo que contiene exactamente el clic (lat, lon)
    def _pick_key(it):
        contains = point_in_ring(float(lat), float(lon), it["polygon"])
        d_m = math.hypot((it["center"][0] - float(lat)) * 111132.0, (it["center"][1] - float(lon)) * 84600.0)
        return (0 if contains else 1, d_m, -it["area_sqft"])

    dedup.sort(key=_pick_key)
    dedup = dedup[:8]
    polys = [it["polygon"] for it in dedup]
    inners = []
    for it in dedup:
        inners.extend(it.get("inner_polygons") or [])
    total_area = sum(it["area_sqft"] for it in dedup)
    c_lat = sum(it["center"][0] for it in dedup) / len(dedup)
    c_lon = sum(it["center"][1] for it in dedup) / len(dedup)
    return {
        "partsPolygons": polys,
        "innerPolygons": inners,
        "totalAreaSqFt": round(total_area),
        "center": [round(c_lat, 6), round(c_lon, 6)],
        "parcel": parcel,
        "complexCount": len(polys),
        "primarySource": dedup[0]["source"],
    }


def _scrape_website_deep(website_url):
    """Analiza portada + contacto + equipo/liderazgo para extraer correos, teléfonos, redes, fotos y directivos."""
    out = {
        "email": "", "phone": "", "title": "", "owner": "", "company": "",
        "linkedinCompanyUrl": "", "decisionMakers": [], "logoUrl": "", "ogImage": "",
    }
    if not website_url or not website_url.startswith(("http://", "https://")):
        return out
    base_u = website_url.rstrip("/")
    try_urls = [
        website_url,
        base_u + "/contact", base_u + "/contact-us",
        base_u + "/about", base_u + "/about-us",
        base_u + "/team", base_u + "/leadership", base_u + "/management",
    ]
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        pages = list(pool.map(lambda u: _http_get_text(u, timeout=4.0), try_urls))

    seen_dm = set()
    title_kw = (
        r"(?:President|CEO|Owner|Founder|Managing Partner|Director of Facilities|"
        r"Facilities Manager|Maintenance Manager|Building Engineer|Property Manager|"
        r"VP Operations|Operations Manager|General Manager|Director of Operations)"
    )

    for raw in pages:
        if not raw:
            continue
        if not out["title"]:
            tm = re.search(r"<title[^>]*>(.*?)</title>", raw, re.I | re.S)
            if tm:
                out["title"] = re.sub(r"\s+", " ", tm.group(1)).strip()[:90]
        if not out["ogImage"]:
            ogm = re.search(r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)["\']', raw, re.I)
            if ogm and ogm.group(1).startswith(("http://", "https://")):
                out["ogImage"] = ogm.group(1).strip()
        if not out["linkedinCompanyUrl"]:
            lim = re.search(r'(https?://(?:www\.)?linkedin\.com/company/[A-Za-z0-9._\-/%]+)', raw, re.I)
            if lim:
                out["linkedinCompanyUrl"] = lim.group(1).split('"')[0].split("'")[0].rstrip("/")

        for ld_m in re.findall(r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', raw, re.I | re.S):
            try:
                ld_obj = json.loads(ld_m.strip())
                objs = ld_obj if isinstance(ld_obj, list) else [ld_obj]
                for obj in objs:
                    if not isinstance(obj, dict):
                        continue
                    if not out["company"] and isinstance(obj.get("name"), str):
                        out["company"] = obj["name"].strip()[:80]
                    if not out["phone"] and isinstance(obj.get("telephone"), str):
                        out["phone"] = obj["telephone"].strip()[:25]
                    if not out["email"] and isinstance(obj.get("email"), str):
                        out["email"] = obj["email"].strip()[:80]
                    same_as = obj.get("sameAs") or []
                    if isinstance(same_as, str):
                        same_as = [same_as]
                    for su in same_as:
                        if isinstance(su, str) and "linkedin.com/company/" in su.lower() and not out["linkedinCompanyUrl"]:
                            out["linkedinCompanyUrl"] = su.strip()
                    logo = obj.get("logo")
                    if not out["logoUrl"]:
                        if isinstance(logo, str) and logo.startswith("http"):
                            out["logoUrl"] = logo
                        elif isinstance(logo, dict) and isinstance(logo.get("url"), str):
                            out["logoUrl"] = logo["url"]
                    for pk in ("founder", "employee", "director", "contactPoint"):
                        pv = obj.get(pk)
                        p_list = pv if isinstance(pv, list) else ([pv] if isinstance(pv, dict) else [])
                        for pitem in p_list:
                            if not isinstance(pitem, dict):
                                continue
                            pname = str(pitem.get("name") or "").strip()[:65]
                            ptitle = str(pitem.get("jobTitle") or pk).strip()[:65]
                            if pname and pname.lower() not in seen_dm:
                                seen_dm.add(pname.lower())
                                out["decisionMakers"].append({"name": pname, "title": ptitle, "source": "Web JSON-LD"})
                                if not out["owner"]:
                                    out["owner"] = pname
            except Exception:
                pass

        # Extraer menciones "Nombre, Cargo Directivo/Facilities" de texto limpio
        plain = re.sub(r"<[^>]+>", " | ", raw[:90_000])
        plain = re.sub(r"\s+", " ", plain)
        for dm_m in re.finditer(rf"([A-Z][a-z]+(?:\s+[A-Z]\.?)?\s+[A-Z][a-z]{{2,}})\s*[,\-–|]\s*({title_kw})", plain):
            nm = dm_m.group(1).strip()
            tt = dm_m.group(2).strip()
            if nm.lower() not in seen_dm and len(nm) <= 42:
                seen_dm.add(nm.lower())
                out["decisionMakers"].append({"name": nm, "title": tt, "source": "Web Oficial"})
                if not out["owner"]:
                    out["owner"] = f"{nm} ({tt})"
            if len(out["decisionMakers"]) >= 4:
                break

        if not out["email"]:
            for cand in re.findall(r"(?:mailto:)?([A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,})", raw, re.I):
                low = cand.lower()
                if any(s in low for s in ("example.com", "sentry.", "wixpress", "noreply", ".png", ".jpg", ".svg", "domain.com", "schema.org", "wordpress")):
                    continue
                out["email"] = cand
                break
        if not out["phone"]:
            tel_m = re.findall(r"href=[\"']tel:([+\d().\-\s]{7,20})[\"']", raw, re.I)
            if tel_m:
                out["phone"] = tel_m[0].strip()
            else:
                us_m = re.findall(r"(\(?\b[2-9]\d{2}\)?[-.\s]\d{3}[-.\s]\d{4}\b)", raw)
                if us_m:
                    out["phone"] = us_m[0].strip()
    return out


def _dns_and_rdap_enrich(website_url):
    """Detecta proveedor de correo (MX) y entidad registrante RDAP sin API key."""
    out = {"emailProvider": "", "registrantOrg": ""}
    try:
        host = urllib.parse.urlparse(website_url).netloc.lower().split(":")[0]
        if host.startswith("www."):
            host = host[4:]
        if not host or "." not in host:
            return out
        dns = _http_get_json(f"https://dns.google/resolve?name={urllib.parse.quote(host)}&type=MX", timeout=3.5)
        mx_vals = " ".join(str(a.get("data") or "").lower() for a in (dns.get("Answer") or []))
        if "google.com" in mx_vals or "googlemail.com" in mx_vals:
            out["emailProvider"] = "Google Workspace"
        elif "outlook.com" in mx_vals or "protection.outlook" in mx_vals:
            out["emailProvider"] = "Microsoft 365"
        elif "mimecast" in mx_vals:
            out["emailProvider"] = "Mimecast Enterprise"
        elif "pphosted" in mx_vals or "proofpoint" in mx_vals:
            out["emailProvider"] = "Proofpoint Enterprise"
        elif mx_vals:
            out["emailProvider"] = "Servidor Propio / MX"

        rd = _http_get_json(f"https://rdap.org/domain/{urllib.parse.quote(host)}", timeout=4.0)
        for ent in rd.get("entities") or []:
            roles = [str(r).lower() for r in (ent.get("roles") or [])]
            if "registrant" in roles:
                vc = (ent.get("vcardArray") or [None, []])[1]
                for row in vc:
                    if isinstance(row, list) and len(row) >= 4 and row[0] in ("fn", "org"):
                        val = str(row[3] or "").strip()
                        if val and "privacy" not in val.lower() and "redact" not in val.lower() and "proxy" not in val.lower():
                            out["registrantOrg"] = val[:80]
                            break
    except Exception:
        pass
    return out


def _sec_edgar_lookup(company_or_owner):
    """Consulta SEC EDGAR pública gratuita cuando el propietario/inquilino es corporativo o REIT."""
    q = (company_or_owner or "").strip()
    if len(q) < 4 or not any(tok in q.lower() for tok in ("inc", "corp", "reit", "realty", "holdings", "partners", "pharmaceutical", "biosciences", "logistics", "properties", "alexandria", "prologis")):
        return {}
    try:
        clean_q = re.sub(r"[^A-Za-z0-9 &\-]", " ", q).strip()[:60]
        url = f"https://efts.sec.gov/LATEST/search-index?q={urllib.parse.quote('\"' + clean_q + '\"')}&forms=10-K,DEF%2014A"
        data = _http_get_json(url, timeout=4.5, ua="HVACLocatorApp contact@somerset-hvac.org")
        hits = ((data.get("hits") or {}).get("hits")) or []
        if not hits:
            return {}
        src = hits[0].get("_source") or {}
        ciks = src.get("ciks") or []
        disp = (src.get("display_names") or [""])[0]
        if not ciks:
            return {}
        cik10 = str(ciks[0]).zfill(10)
        sub = _http_get_json(f"https://data.sec.gov/submissions/CIK{cik10}.json", timeout=4.5, ua="HVACLocatorApp contact@somerset-hvac.org")
        addr_b = ((sub.get("addresses") or {}).get("business")) or {}
        return {
            "secCik": cik10,
            "corporateLegalName": sub.get("name") or disp,
            "sicDescription": sub.get("sicDescription") or "",
            "corporatePhone": sub.get("phone") or "",
            "corporateAddress": " ".join(x for x in [addr_b.get("street1"), addr_b.get("city"), addr_b.get("stateOrCountry"), addr_b.get("zipCode")] if x),
        }
    except Exception:
        return {}


def fetch_njparcels_enrichment(mun, block, lot):
    """Extrae zonificación, escritura (Book/Page), última venta, impuestos y eléctrica/gas gratis desde NJParcels.com."""
    out = {}
    if not (mun and block and lot):
        return out
    try:
        u = f"https://njparcels.com/property/{urllib.parse.quote(str(mun))}/{urllib.parse.quote(str(block))}/{urllib.parse.quote(str(lot))}"
        html = _http_get_text(u, timeout=4.8, ua="Mozilla/5.0 (Windows NT 10.0; Win64; x64)")
        if not html or len(html) < 500:
            return out
        plain = re.sub(r"<[^>]+>", " ", html)
        plain = re.sub(r"\s+", " ", plain)
        zm = re.search(r"within\s+the\s+([A-Z0-9\-/]+)\s+zone\b", plain, re.I)
        if zm:
            out["zoning"] = zm.group(1).strip().upper()
        sm = re.search(r'last\s+sold\s+for.*?writeCurrency\(["\']?(\d+(?:\.\d+)?)["\']?.*?\).*?on.*?writeDate\(["\']?([\d\-]+)["\']?\)', html, re.I | re.S)
        if sm:
            price = int(float(sm.group(1)))
            if price > 0:
                out["lastSale"] = f"${price:,} ({sm.group(2)})"
        dm = re.search(r"County\s+Clerk\s+in\s+Book\s+([A-Za-z0-9]+)\s+on\s+Page\s+([A-Za-z0-9]+)", plain, re.I)
        if dm:
            out["deedRef"] = f"Book {dm.group(1)} / Pág {dm.group(2)}"
        lm = re.search(r"land\s+was\s+assessed\s+at.*?writeCurrency\([\"']?(\d+(?:\.\d+)?)[\"']?\)", html, re.I | re.S)
        if lm:
            out["landValue"] = int(float(lm.group(1)))
        im = re.search(r"improvements\s+to\s+the\s+property\s+were\s+assessed\s+at.*?writeCurrency\([\"']?(\d+(?:\.\d+)?)[\"']?\)", html, re.I | re.S)
        if im:
            out["impValue"] = int(float(im.group(1)))
        tm = re.search(r"costs\s+the\s+property(?:'|&#39;)s\s+owners.*?writeCurrency\([\"']?(\d+(?:\.\d+)?)[\"']?\)", html, re.I | re.S)
        if tm:
            out["annualTax"] = int(round(float(tm.group(1))))
        em = re.search(r"Electricity\s+service\s+is\s+provided\s+by\s+([^.\n]+)", plain, re.I)
        gm = re.search(r"Natural\s+gas\s+service\s+is\s+provided\s+by\s+([^.\n]+)", plain, re.I)
        util_parts = []
        if em:
            util_parts.append("Elec: " + em.group(1).strip()[:42])
        if gm:
            g_str = gm.group(1).strip()[:42]
            if not util_parts or g_str not in util_parts[0]:
                util_parts.append("Gas: " + g_str)
            elif util_parts:
                util_parts[0] = util_parts[0].replace("Elec:", "Elec/Gas:")
        if util_parts:
            out["utilityProvider"] = " · ".join(util_parts)
    except Exception:
        pass
    return out


_GEMINI_GROUND_COOLDOWN_UNTIL = 0.0


def _split_api_keys(raw_val):
    return [k.strip() for k in str(raw_val or "").replace("\n", ",").split(",") if k.strip()]


def gemini_google_search_grounding(name, address, city="Somerset", state="NJ", parcel_info=None, gemini_key=""):
    """[Propuesta #1] Usa Google Search Grounding nativo de Gemini para destapar dueño, Property Manager, teléfono y web cuando faltan."""
    global _GEMINI_GROUND_COOLDOWN_UNTIL
    keys = _split_api_keys(gemini_key)
    if not keys or time.time() < _GEMINI_GROUND_COOLDOWN_UNTIL:
        return {}
    p_desc = ""
    if parcel_info:
        p_desc = f" | Block {parcel_info.get('block', '')} Lot {parcel_info.get('lot', '')} ({parcel_info.get('munName', city)} NJ) Loc: {parcel_info.get('propLoc', '')}"
    prompt = (
        f'Commercial real estate property research in New Jersey:\n'
        f'Target building: "{name or ""}" | Address: "{address or ""}", {city}, {state}{p_desc}.\n'
        'Using Google Search results, identify the current building owner / landlord / REIT, property management company, '
        'primary tenant or facility operator, direct business phone, official website URL, contact email, and any named Facilities Manager / Property Manager.\n'
        'Return ONLY a compact JSON object with keys: '
        '{"ownerOrLandlord":"","propertyManager":"","company":"","phone":"","email":"","website":"","linkedinCompanyUrl":"","decisionMakers":[{"name":"","title":"","profileUrl":""}]}. '
        'Leave unknown fields as empty string "".'
    )
    models = ("gemini-3-flash-preview", "gemini-3.5-flash-lite", "gemini-3.1-flash-lite-preview", "gemini-flash-latest")
    saw_429 = False
    for gk in keys[:3]:
        for gm in models:
            try:
                url = f"https://generativelanguage.googleapis.com/v1beta/models/{gm}:generateContent?key={urllib.parse.quote(gk)}"
                payload = {
                    "contents": [{"parts": [{"text": prompt}]}],
                    "tools": [{"google_search": {}}],
                    "generationConfig": {"temperature": 0.1},
                }
                req = urllib.request.Request(
                    url, data=json.dumps(payload).encode("utf-8"),
                    headers={"Content-Type": "application/json", "User-Agent": "HVAC-Locator/6.0"}
                )
                with urllib.request.urlopen(req, timeout=11.0) as resp:
                    rj = json.loads(resp.read().decode("utf-8"))
                cand = (rj.get("candidates") or [{}])[0]
                txt = "".join(p.get("text", "") for p in ((cand.get("content") or {}).get("parts") or []))
                m_obj = re.search(r"\{.*\}", txt, re.S)
                parsed = json.loads(m_obj.group(0)) if m_obj else {}
                chunks = ((cand.get("groundingMetadata") or {}).get("groundingChunks") or [])
                out = {
                    "owner": str(parsed.get("ownerOrLandlord") or "").strip()[:80],
                    "operator": str(parsed.get("propertyManager") or parsed.get("company") or "").strip()[:80],
                    "phone": str(parsed.get("phone") or "").strip()[:28],
                    "email": str(parsed.get("email") or "").strip()[:80],
                    "website": str(parsed.get("website") or "").strip()[:140],
                    "linkedinCompanyUrl": str(parsed.get("linkedinCompanyUrl") or "").strip()[:160],
                    "decisionMakers": [
                        {
                            "name": str(d.get("name") or "").strip()[:55],
                            "title": str(d.get("title") or "Property / Facilities").strip()[:60],
                            "profileUrl": str(d.get("profileUrl") or "").strip()[:160],
                            "source": "Gemini Search",
                        }
                        for d in (parsed.get("decisionMakers") or [])
                        if isinstance(d, dict) and str(d.get("name") or "").strip()
                    ][:4],
                    "groundedUrls": [
                        str((ch.get("web") or {}).get("uri") or "")
                        for ch in chunks if isinstance(ch, dict) and (ch.get("web") or {}).get("uri")
                    ][:5],
                    "modelUsed": gm,
                }
                if not out["website"]:
                    agg = ("linkedin.com", "loopnet.com", "crexi.com", "yelp.com", "njparcels.com", "google.com")
                    for gu in out["groundedUrls"]:
                        if gu.startswith("http") and not any(a in gu.lower() for a in agg):
                            out["website"] = gu
                            break
                if any(out.get(k) for k in ("owner", "operator", "phone", "email", "website", "decisionMakers")):
                    return out
            except urllib.error.HTTPError as he:
                if he.code == 429:
                    saw_429 = True
                    continue
                if he.code in (400, 404):
                    continue
                break
            except Exception:
                continue
    if saw_429:
        _GEMINI_GROUND_COOLDOWN_UNTIL = time.time() + 180.0
    return {}


def _ddg_triangulate_owner_and_contacts(company, address, city="Somerset", state="NJ"):
    """Desactivado HTTP DDG HTML directo por desafío anti-bot HTTP 202; mantiene interfaz rápida sin esperas."""
    return {"website": "", "phone": "", "title": "", "landlordClue": "", "linkedinCompanyUrl": "", "decisionMakers": []}


def triangulate_property_and_contacts(lat, lon, base_result, parcel_info, fetch_photos_fn=None, cache_dir=None, gemini_key=""):
    """
    Pipeline gratuito de triangulación en 3 etapas:
    MOD-IV Parcel + US Census + Photon + Wikimedia/KartaView + Gemini Google Search Grounding + NJParcels + Web Deep Scrape + DNS/RDAP + SEC EDGAR.
    """
    ckey = f"{round(float(lat), 4)}_{round(float(lon), 4)}_{'g1' if gemini_key else 'g0'}"
    with _INTEL_LOCK:
        if ckey in _LOOKUP_DEEP_CACHE:
            ts, cached_val = _LOOKUP_DEEP_CACHE[ckey]
            if (time.time() - ts) < 86400:
                return dict(cached_val)

    def _q_census():
        try:
            u = f"https://geocoding.geo.census.gov/geocoder/geographies/coordinates?x={float(lon):.6f}&y={float(lat):.6f}&benchmark=Public_AR_Current&vintage=Current_Current&format=json"
            d = _http_get_json(u, timeout=4.5)
            geos = (d.get("result") or {}).get("geographies") or {}
            tracts = geos.get("Census Tracts") or []
            return {"tract": tracts[0].get("NAME") if tracts else ""}
        except Exception:
            return {}

    def _q_photon():
        try:
            d = _http_get_json(f"https://photon.komoot.io/reverse?lat={float(lat):.6f}&lon={float(lon):.6f}", timeout=4.0)
            feats = d.get("features") or []
            if feats:
                p = feats[0].get("properties") or {}
                addr_p = " ".join(x for x in [p.get("housenumber"), p.get("street")] if x).strip()
                return {"name": p.get("name") or "", "address": addr_p, "postcode": p.get("postcode") or ""}
        except Exception:
            pass
        return {}

    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        f_cen = pool.submit(_q_census)
        f_pho = pool.submit(_q_photon)
        f_pho_img = pool.submit(fetch_photos_fn, lat, lon, base_result.get("name", ""), base_result.get("website", "")) if fetch_photos_fn else None
        cen = f_cen.result(timeout=5.0)
        pho = f_pho.result(timeout=4.5)
        extra_photos = f_pho_img.result(timeout=6.0) if f_pho_img else []

    clean_extra = [
        p for p in (extra_photos or [])
        if p and isinstance(p, dict) and ".pdf" not in str(p.get("url", "")).lower() and "catalog_of_copyright" not in str(p.get("url", "")).lower()
    ]
    kv_photos = [
        {"url": su, "source": "KartaView Calle", "title": (base_result.get("name") or "Fachada Calle")}
        for su in (base_result.get("streetPreviewUrls") or [])[:3] if su
    ]

    out = {
        "parcel": None,
        "censusTract": cen.get("tract", ""),
        "address": base_result.get("address") or "",
        "name": base_result.get("name") or "",
        "zip": base_result.get("zip") or pho.get("postcode") or "08873",
        "ownerName": base_result.get("ownerName") or "",
        "operator": base_result.get("operator") or "",
        "phone": base_result.get("phone") or "",
        "email": base_result.get("email") or "",
        "website": base_result.get("website") or "",
        "linkedinCompanyUrl": "",
        "decisionMakers": [],
        "emailProvider": "",
        "registrantOrg": "",
        "secCorporate": {},
        "buildingPhotos": kv_photos + clean_extra,
        "sources": [],
    }

    if parcel_info:
        out["parcel"] = {
            "pamsPin": parcel_info.get("pamsPin", ""),
            "block": parcel_info.get("block", ""),
            "lot": parcel_info.get("lot", ""),
            "munName": parcel_info.get("munName", ""),
            "propLoc": parcel_info.get("propLoc", ""),
            "propClass": parcel_info.get("propClass", ""),
            "propClassLabel": parcel_info.get("propClassLabel", ""),
            "netValue": parcel_info.get("netValue"),
            "impValue": parcel_info.get("impValue"),
            "calcAcre": parcel_info.get("calcAcre"),
            "yrBuilt": parcel_info.get("yrBuilt"),
            "sqFt": parcel_info.get("sqFt"),
            "mailAddress": " ".join(x for x in [parcel_info.get("mailStreet"), parcel_info.get("mailCityState"), parcel_info.get("mailZip")] if x).strip(),
        }
        out["sources"].append("NJOGIS Catastro MOD-IV")
        if parcel_info.get("propLoc") and (not out["address"] or out["address"].startswith(("Somerset Corridor", "Coordenadas"))):
            out["address"] = parcel_info["propLoc"].title()
        if parcel_info.get("ownerName") and not out["ownerName"]:
            out["ownerName"] = parcel_info["ownerName"]

    if pho.get("address") and (not out["address"] or out["address"].startswith(("Somerset Corridor", "Coordenadas"))):
        out["address"] = pho["address"]
    if pho.get("name") and (not out["name"] or out["name"].startswith(("Edificio", "Inmueble", "Área"))):
        out["name"] = pho["name"]
    if extra_photos:
        out["sources"].append("Wikimedia / Web Fotos")

    # Etapa 3A: Gemini Google Search Grounding (solo si falta web, dueño o teléfono y hay key configurada)
    need_grounding = bool(_split_api_keys(gemini_key)) and not (out["website"] and out["ownerName"] and out["phone"])
    if need_grounding:
        g_res = gemini_google_search_grounding(
            out["name"] or base_result.get("name", ""),
            out["address"] or base_result.get("address", ""),
            base_result.get("city", "Somerset"),
            base_result.get("state", "NJ"),
            parcel_info=out.get("parcel") or parcel_info,
            gemini_key=gemini_key,
        )
        if g_res:
            if g_res.get("owner") and not out["ownerName"]:
                out["ownerName"] = g_res["owner"]
            if g_res.get("operator") and not out["operator"]:
                out["operator"] = g_res["operator"]
            if g_res.get("phone") and not out["phone"]:
                out["phone"] = g_res["phone"]
            if g_res.get("email") and not out["email"]:
                out["email"] = g_res["email"]
            if g_res.get("website") and not out["website"]:
                out["website"] = g_res["website"]
            if g_res.get("linkedinCompanyUrl") and not out["linkedinCompanyUrl"]:
                out["linkedinCompanyUrl"] = g_res["linkedinCompanyUrl"]
            for dm in g_res.get("decisionMakers") or []:
                if not any(d.get("name", "").lower() == dm["name"].lower() for d in out["decisionMakers"]):
                    out["decisionMakers"].append(dm)
            out["sources"].append("Gemini Google Search")

    # Etapa 3B: NJParcels (Zonificación/Escritura/Impuestos/Utility) + Web Deep Scrape + DNS/RDAP + SEC EDGAR en paralelo
    nj_mun = ""
    nj_blk = ""
    nj_lot = ""
    if parcel_info:
        nj_mun = parcel_info.get("pclMun") or (parcel_info.get("pamsPin", "").split("_")[0] if "_" in parcel_info.get("pamsPin", "") else "")
        nj_blk = parcel_info.get("block") or ""
        nj_lot = parcel_info.get("lot") or ""

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        f_w = pool.submit(_scrape_website_deep, out["website"]) if out["website"] else None
        f_d = pool.submit(_dns_and_rdap_enrich, out["website"]) if out["website"] else None
        f_s = pool.submit(_sec_edgar_lookup, out["ownerName"] or out["operator"] or out["name"])
        f_nj = pool.submit(fetch_njparcels_enrichment, nj_mun, nj_blk, nj_lot) if (nj_mun and nj_blk and nj_lot) else None
        web = f_w.result(timeout=9.0) if f_w else {}
        dns_r = f_d.result(timeout=5.0) if f_d else {}
        sec_r = f_s.result(timeout=5.5)
        nj_ext = f_nj.result(timeout=5.5) if f_nj else {}

    if nj_ext and out.get("parcel") is not None:
        for k, v in nj_ext.items():
            if v and not out["parcel"].get(k):
                out["parcel"][k] = v
        out["sources"].append("NJParcels Clerk/Tax")

    if web:
        if web.get("email") and not out["email"]:
            out["email"] = web["email"]
            out["sources"].append("Web Oficial")
        if web.get("phone") and not out["phone"]:
            out["phone"] = web["phone"]
        if web.get("owner") and not out["ownerName"]:
            out["ownerName"] = web["owner"]
        if web.get("company") and not out["operator"]:
            out["operator"] = web["company"]
        if web.get("linkedinCompanyUrl") and not out["linkedinCompanyUrl"]:
            out["linkedinCompanyUrl"] = web["linkedinCompanyUrl"]
        for dm in web.get("decisionMakers") or []:
            if not any(d.get("name", "").lower() == dm["name"].lower() for d in out["decisionMakers"]):
                out["decisionMakers"].append(dm)
        for img_k in ("ogImage", "logoUrl"):
            iu = web.get(img_k)
            if iu and not any(p.get("url") == iu for p in out["buildingPhotos"]):
                out["buildingPhotos"].append({"url": iu, "source": "Web Oficial", "title": out["name"] or "Fachada / Logo"})

    if dns_r:
        out["emailProvider"] = dns_r.get("emailProvider", "")
        out["registrantOrg"] = dns_r.get("registrantOrg", "")
        if out["registrantOrg"] and not out["ownerName"]:
            out["ownerName"] = out["registrantOrg"]
            out["sources"].append("RDAP Dominio")

    if sec_r:
        out["secCorporate"] = sec_r
        if sec_r.get("corporateLegalName") and not out["ownerName"]:
            out["ownerName"] = sec_r["corporateLegalName"]
        if sec_r.get("corporatePhone") and not out["phone"]:
            out["phone"] = sec_r["corporatePhone"]
        out["sources"].append("SEC EDGAR")

    out["decisionMakers"] = out["decisionMakers"][:6]
    out["buildingPhotos"] = out["buildingPhotos"][:6]
    out["sources"] = list(dict.fromkeys(out["sources"]))

    with _INTEL_LOCK:
        _LOOKUP_DEEP_CACHE[ckey] = (time.time(), dict(out))
        if len(_LOOKUP_DEEP_CACHE) > 256:
            _LOOKUP_DEEP_CACHE.pop(next(iter(_LOOKUP_DEEP_CACHE)), None)
    return out
