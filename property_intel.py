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
_PARCEL_BY_PIN = OrderedDict()
_FOOTPRINT_CACHE = OrderedDict()
_LOOKUP_DEEP_CACHE = OrderedDict()
_GROUNDING_CACHE = OrderedDict()

# Single-flight: varias consultas idénticas en paralelo comparten una sola llamada de red.
_PARCEL_DL_LOCKS_GUARD = threading.Lock()
_PARCEL_DL_LOCKS = {}
_FOOTPRINT_DL_LOCKS_GUARD = threading.Lock()
_FOOTPRINT_DL_LOCKS = {}


def _get_keyed_lock(guard, store, key):
    with guard:
        lock = store.get(key)
        if lock is None:
            lock = threading.Lock()
            store[key] = lock
        return lock

# [Bloque A - Punto 6] TTLs diferenciados por tipo + versionado de esquema + Negative Caching
_SCHEMA_VER_PARCEL = "v2_outfields_star"
_SCHEMA_VER_FP = "v2_cad_ttl"
_SCHEMA_VER_LOOKUP = "v7_f2_wd_brand"
_SCHEMA_VER_GROUND = "v3_d2_ground_neg7"

_TTL_PARCEL_SEC = 30 * 86400        # 30 días: catastro oficial / huellas CAD
_TTL_CONTACTS_SEC = 86400           # 24 horas: directorio / web / contactos
_TTL_LLM_GROUND_SEC = 7 * 86400     # 7 días: resultados Gemini Google Search Grounding
_TTL_NEGATIVE_SEC = 6 * 3600        # 6 horas: caché negativa rápida (parcelas)
_TTL_NEG_LOOKUP_SEC = 7 * 86400     # 7 días: caché negativa para lookups vacíos y Gemini grounding

# [Bloque A - Punto 6] Circuit breaker, cuota diaria y métricas de llamadas/coste por servicio
_CB_STATE = {}  # service -> {"fails": int, "openUntil": float, "lastErr": str}
_DAILY_QUOTA_STATE = {"date": "", "counts": {}}
_DAILY_QUOTA_LIMITS = {
    "njogis": 1500,
    "somerset_cad": 1500,
    "njparcels": 600,
    "census": 1200,
    "overpass": 800,
    "wikidata": 1000,
    "gemini_ground": 250,
}
_INTEL_METRICS = {
    "parcelCacheHits": 0,
    "parcelNegativeHits": 0,
    "footprintCacheHits": 0,
    "lookupCacheHits": 0,
    "lookupNegativeHits": 0,
    "groundCacheHits": 0,
    "groundNegativeHits": 0,
    "wikidataCacheHits": 0,
    "circuitSkips": 0,
    "quotaSkips": 0,
    "conflictsDetected": 0,
    "callsByService": {},
    "errorsByService": {},
    "estimatedCostUsd": 0.0,
}

# [Bloque A - Punto 1] Lista blanca de campos reales verificados en NJOGIS Composite & NJ Cadastral
_NJ_PARCEL_WHITELIST = (
    "PAMS_PIN", "GIS_PIN", "PCL_MUN", "MUN_NAME", "PCLBLOCK", "PCLLOT", "PCLQCODE",
    "PROP_LOC", "PROP_CLASS", "BLDG_DESC", "LAND_DESC", "YR_CONSTR",
    "IMPRVT_VAL", "LAND_VAL", "NET_VALUE", "LAST_YR_TX", "CALC_ACRE",
    "OWNER_NAME", "ST_ADDRESS", "CITY_STATE", "ZIP_CODE", "ZIP5", "ZIP_PLUS4",
    "DEED_BOOK", "DEED_PAGE", "DEED_DATE", "SALE_PRICE", "FAC_NAME", "PROP_USE",
    "BLDG_CLASS", "PCLLASTUPD",
)
_NJ_REQUIRED_SCHEMA_FIELDS = {"PAMS_PIN", "PCL_MUN", "IMPRVT_VAL", "LAND_VAL", "YR_CONSTR", "PROP_LOC"}
_CADASTRAL_HEALTH_CACHE = {"ts": 0.0, "data": None}


def _today_str():
    return time.strftime("%Y-%m-%d", time.localtime())


def _intel_record_call(service, ok=True, cost_usd=0.0, err_msg=""):
    with _INTEL_LOCK:
        today = _today_str()
        if _DAILY_QUOTA_STATE["date"] != today:
            _DAILY_QUOTA_STATE["date"] = today
            _DAILY_QUOTA_STATE["counts"] = {}
        _DAILY_QUOTA_STATE["counts"][service] = int(_DAILY_QUOTA_STATE["counts"].get(service, 0)) + 1
        _INTEL_METRICS["callsByService"][service] = int(_INTEL_METRICS["callsByService"].get(service, 0)) + 1
        if cost_usd > 0:
            _INTEL_METRICS["estimatedCostUsd"] = round(float(_INTEL_METRICS["estimatedCostUsd"]) + float(cost_usd), 6)
        st = _CB_STATE.setdefault(service, {"fails": 0, "openUntil": 0.0, "lastErr": ""})
        if ok:
            st["fails"] = 0
            st["openUntil"] = 0.0
            st["lastErr"] = ""
        else:
            _INTEL_METRICS["errorsByService"][service] = int(_INTEL_METRICS["errorsByService"].get(service, 0)) + 1
            st["fails"] = int(st.get("fails", 0)) + 1
            st["lastErr"] = str(err_msg or "")[:120]
            if st["fails"] >= 3:
                st["openUntil"] = time.time() + 180.0


def _quota_and_cb_allow(service):
    now = time.time()
    with _INTEL_LOCK:
        today = _today_str()
        if _DAILY_QUOTA_STATE["date"] != today:
            _DAILY_QUOTA_STATE["date"] = today
            _DAILY_QUOTA_STATE["counts"] = {}
        used = int(_DAILY_QUOTA_STATE["counts"].get(service, 0))
        limit = int(_DAILY_QUOTA_LIMITS.get(service, 1000))
        if used >= limit:
            _INTEL_METRICS["quotaSkips"] += 1
            return False, f"Cuota diaria ({used}/{limit})"
        st = _CB_STATE.get(service) or {}
        if float(st.get("openUntil") or 0.0) > now:
            _INTEL_METRICS["circuitSkips"] += 1
            return False, "Circuit breaker activo"
        return True, ""


def record_lookup_cache_hit(is_neg=False):
    with _INTEL_LOCK:
        _INTEL_METRICS["lookupCacheHits"] += 1
        if is_neg:
            _INTEL_METRICS["lookupNegativeHits"] += 1


def get_intel_perf_snapshot():
    with _INTEL_LOCK:
        today = _today_str()
        counts = dict(_DAILY_QUOTA_STATE["counts"]) if _DAILY_QUOTA_STATE["date"] == today else {}
        now = time.time()
        cb_open = {
            k: round(float(v["openUntil"]) - now, 1)
            for k, v in _CB_STATE.items()
            if float(v.get("openUntil") or 0.0) > now
        }
        snap = dict(_INTEL_METRICS)
        snap["dailyQuota"] = {
            "date": today,
            "used": counts,
            "limits": dict(_DAILY_QUOTA_LIMITS),
        }
        snap["openCircuits"] = cb_open
        return snap


def get_cadastral_health(force=False):
    """Valida esquema real de NJOGIS MOD-IV en vivo (con caché de 15 min) para telemetría honesta active/degraded."""
    now = time.time()
    with _INTEL_LOCK:
        if not force and _CADASTRAL_HEALTH_CACHE["data"] and (now - _CADASTRAL_HEALTH_CACHE["ts"]) < 900.0:
            return dict(_CADASTRAL_HEALTH_CACHE["data"])

    best = None
    for idx, ep in enumerate(_NJ_PARCEL_ENDPOINTS, 1):
        meta_url = ep.rsplit("/query", 1)[0] + "?f=json"
        t0 = time.time()
        try:
            d = _http_get_json(meta_url, timeout=4.5)
            lat_ms = int(round((time.time() - t0) * 1000.0))
            fields = {str(f.get("name") or "").upper() for f in (d.get("fields") or []) if isinstance(f, dict)}
            if not fields:
                continue
            missing = sorted(_NJ_REQUIRED_SCHEMA_FIELDS - fields)
            cb_open = float((_CB_STATE.get("njogis") or {}).get("openUntil") or 0.0) > time.time()
            if cb_open:
                st = "degraded"
                txt = f"Degradada (Circuit breaker temporal • Endpoint #{idx})"
            elif missing:
                st = "degraded"
                txt = f"Degradada: faltan campos {', '.join(missing[:4])}"
            else:
                st = "active"
                txt = f"Activa ({len(fields)} campos reales verificados • EP{idx} + CAD Somerset)"
            best = {
                "status": st,
                "statusText": txt,
                "latencyMs": lat_ms,
                "calibratedAt": int(time.time()),
                "schemaValid": len(missing) == 0,
                "missingFields": missing,
                "matchedEndpoint": idx,
                "fieldCount": len(fields),
            }
            break
        except Exception as exc:
            best = {
                "status": "degraded",
                "statusText": f"Degradada ({str(exc)[:60]})",
                "latencyMs": None,
                "calibratedAt": int(time.time()),
                "schemaValid": False,
                "missingFields": sorted(_NJ_REQUIRED_SCHEMA_FIELDS),
                "matchedEndpoint": idx,
                "fieldCount": 0,
            }
    if not best:
        best = {
            "status": "degraded",
            "statusText": "Degradada (Sin respuesta de NJOGIS)",
            "latencyMs": None,
            "calibratedAt": int(time.time()),
            "schemaValid": False,
            "missingFields": sorted(_NJ_REQUIRED_SCHEMA_FIELDS),
            "matchedEndpoint": 0,
            "fieldCount": 0,
        }
    with _INTEL_LOCK:
        _CADASTRAL_HEALTH_CACHE["ts"] = time.time()
        _CADASTRAL_HEALTH_CACHE["data"] = dict(best)
    return dict(best)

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
    try:
        req = urllib.request.Request(url, headers={"User-Agent": ua})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            ctype = (resp.headers.get("Content-Type") or "").lower()
            if ctype and ("text/html" not in ctype and "text/plain" not in ctype and "json" not in ctype):
                return ""
            return resp.read(limit_bytes).decode("utf-8", errors="ignore")
    except Exception:
        return ""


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


def _read_disk_cache(path, expected_ver, max_ttl_sec, neg_ttl_sec=_TTL_NEGATIVE_SEC):
    if not path or not os.path.exists(path):
        return False, None, False
    try:
        cached = json.loads(open(path, "r", encoding="utf-8").read())
        if not isinstance(cached, dict) or cached.get("_ver") != expected_ver:
            return False, None, False
        age = time.time() - float(cached.get("_ts") or 0.0)
        if cached.get("_neg"):
            if age < neg_ttl_sec:
                return True, None, True
            return False, None, False
        if age < max_ttl_sec:
            return True, cached.get("payload"), False
    except Exception:
        pass
    return False, None, False


def _write_disk_cache(path, ver, payload, is_neg=False):
    if not path:
        return
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"_ver": ver, "_ts": int(time.time()), "_neg": bool(is_neg), "payload": payload}, f)
    except Exception:
        pass


def _fetch_nj_parcel_uncached(lat, lon, cache_dir=None):
    """Consulta polígono predial y atributos MOD-IV con outFields=* y whitelist de campos reales (PAMS_PIN como clave primaria)."""
    key = f"{round(float(lat), 4)}_{round(float(lon), 4)}"
    now = time.time()
    with _INTEL_LOCK:
        if key in _PARCEL_CACHE:
            entry = _PARCEL_CACHE[key]
            ttl_lim = _TTL_NEGATIVE_SEC if entry.get("_neg") else _TTL_PARCEL_SEC
            if (now - float(entry.get("_ts") or 0.0)) < ttl_lim:
                _PARCEL_CACHE.move_to_end(key)
                if entry.get("_neg"):
                    _INTEL_METRICS["parcelNegativeHits"] += 1
                    return None
                _INTEL_METRICS["parcelCacheHits"] += 1
                return dict(entry["payload"])

    disk_p = os.path.join(cache_dir, f"parcel_{key}.json") if cache_dir else None
    hit, payload, is_neg = _read_disk_cache(disk_p, _SCHEMA_VER_PARCEL, _TTL_PARCEL_SEC)
    if hit:
        with _INTEL_LOCK:
            _PARCEL_CACHE[key] = {"_ts": now, "_neg": is_neg, "payload": payload}
            if is_neg:
                _INTEL_METRICS["parcelNegativeHits"] += 1
                return None
            _INTEL_METRICS["parcelCacheHits"] += 1
            if isinstance(payload, dict) and payload.get("pamsPin"):
                _PARCEL_BY_PIN[payload["pamsPin"]] = dict(payload)
        return dict(payload) if payload else None

    allow, _ = _quota_and_cb_allow("njogis")
    if not allow:
        return None

    for idx, ep in enumerate(_NJ_PARCEL_ENDPOINTS, 1):
        try:
            q_url = (
                f"{ep}?geometry={float(lon):.6f},{float(lat):.6f}"
                "&geometryType=esriGeometryPoint&inSR=4326"
                "&spatialRel=esriSpatialRelIntersects&outFields=*"
                "&returnGeometry=true&geometryPrecision=6&maxAllowableOffset=0.000015&outSR=4326&f=geojson"
            )
            data = _http_get_json(q_url, timeout=5.5)
            _intel_record_call("njogis", ok=True)
            feats = data.get("features") or []
            if not feats:
                continue
            feat = feats[0]
            raw_props = feat.get("properties") or {}
            # Whitelist explícita sobre los campos reales del esquema NJOGIS (con soporte alias)
            props = {k: raw_props[k] for k in _NJ_PARCEL_WHITELIST if k in raw_props}
            for alt_k in ("OWNERS_NAME", "OWNER", "YR_BUILT", "IMP_VALUE", "SQ_FT"):
                if alt_k in raw_props and alt_k not in props:
                    props[alt_k] = raw_props[alt_k]

            ring = _extract_outer_ring_latlon(feat.get("geometry"))
            if len(ring) < 3:
                continue

            lats = [p[0] for p in ring]
            lons = [p[1] for p in ring]
            pclass = str(props.get("PROP_CLASS") or "").strip().upper()
            owner_raw = str(props.get("OWNER_NAME") or props.get("OWNERS_NAME") or props.get("OWNER") or "").strip()
            pams_pin = str(props.get("PAMS_PIN") or props.get("GIS_PIN") or "").strip()
            pcl_mun = str(props.get("PCL_MUN") or (pams_pin.split("_")[0] if "_" in pams_pin else "")).strip()
            yr_raw = props.get("YR_CONSTR") if props.get("YR_CONSTR") is not None else props.get("YR_BUILT")
            try:
                yr_val = int(yr_raw) if yr_raw not in (None, "", 0, "0") and int(yr_raw) >= 1700 else None
            except Exception:
                yr_val = None
            imp_raw = props.get("IMPRVT_VAL") if props.get("IMPRVT_VAL") is not None else props.get("IMP_VALUE")
            land_raw = props.get("LAND_VAL")
            deed_book = str(props.get("DEED_BOOK") or "").strip()
            deed_page = str(props.get("DEED_PAGE") or "").strip()
            deed_date = str(props.get("DEED_DATE") or "").strip()
            sale_price = props.get("SALE_PRICE")
            last_sale = ""
            try:
                if sale_price and float(sale_price) > 1000:
                    last_sale = f"${int(round(float(sale_price))):,}" + (f" ({deed_date[:10]})" if deed_date else "")
            except Exception:
                pass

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
                "facName": str(props.get("FAC_NAME") or "").strip(),
                "propUse": str(props.get("PROP_USE") or "").strip(),
                "yrBuilt": yr_val,
                "sqFt": props.get("SQ_FT"),
                "impValue": imp_raw,
                "landValue": land_raw,
                "netValue": props.get("NET_VALUE"),
                "lastYrTax": props.get("LAST_YR_TX"),
                "calcAcre": props.get("CALC_ACRE"),
                "deedRef": f"Book {deed_book} / Pág {deed_page}" if (deed_book and deed_page) else "",
                "lastSale": last_sale,
                "ownerName": owner_raw,
                "mailStreet": str(props.get("ST_ADDRESS") or "").strip(),
                "mailCityState": str(props.get("CITY_STATE") or "").strip(),
                "mailZip": str(props.get("ZIP_CODE") or props.get("ZIP5") or "").strip(),
                "polygon": ring,
                "bbox": [min(lats), min(lons), max(lats), max(lons)],
                "source": f"NJOGIS MOD-IV Parcelas (EP{idx})",
            }
            _write_disk_cache(disk_p, _SCHEMA_VER_PARCEL, parcel_info, is_neg=False)
            if cache_dir and pams_pin:
                safe_pin = re.sub(r"[^A-Za-z0-9_.\-]", "_", pams_pin)
                _write_disk_cache(os.path.join(cache_dir, f"parcel_pin_{safe_pin}.json"), _SCHEMA_VER_PARCEL, parcel_info, is_neg=False)
            with _INTEL_LOCK:
                _PARCEL_CACHE[key] = {"_ts": time.time(), "_neg": False, "payload": parcel_info}
                if len(_PARCEL_CACHE) > 256:
                    _PARCEL_CACHE.popitem(last=False)
                if pams_pin:
                    _PARCEL_BY_PIN[pams_pin] = dict(parcel_info)
                    if len(_PARCEL_BY_PIN) > 256:
                        _PARCEL_BY_PIN.popitem(last=False)
            return dict(parcel_info)
        except Exception as exc:
            _intel_record_call("njogis", ok=False, err_msg=str(exc))
            continue

    _write_disk_cache(disk_p, _SCHEMA_VER_PARCEL, None, is_neg=True)
    with _INTEL_LOCK:
        _PARCEL_CACHE[key] = {"_ts": time.time(), "_neg": True, "payload": None}
    return None


def fetch_nj_parcel(lat, lon, cache_dir=None):
    """Single-flight por coordenada: un solo request en red aunque varios workers pidan el mismo predio."""
    key = f"{round(float(lat), 4)}_{round(float(lon), 4)}"
    now = time.time()
    with _INTEL_LOCK:
        entry = _PARCEL_CACHE.get(key)
        if entry is not None:
            ttl_lim = _TTL_NEGATIVE_SEC if entry.get("_neg") else _TTL_PARCEL_SEC
            if (now - float(entry.get("_ts") or 0.0)) < ttl_lim:
                _PARCEL_CACHE.move_to_end(key)
                if entry.get("_neg"):
                    _INTEL_METRICS["parcelNegativeHits"] += 1
                    return None
                _INTEL_METRICS["parcelCacheHits"] += 1
                return dict(entry["payload"])

    with _get_keyed_lock(_PARCEL_DL_LOCKS_GUARD, _PARCEL_DL_LOCKS, key):
        with _INTEL_LOCK:
            entry = _PARCEL_CACHE.get(key)
            if entry is not None:
                ttl_lim = _TTL_NEGATIVE_SEC if entry.get("_neg") else _TTL_PARCEL_SEC
                if (time.time() - float(entry.get("_ts") or 0.0)) < ttl_lim:
                    _PARCEL_CACHE.move_to_end(key)
                    if entry.get("_neg"):
                        _INTEL_METRICS["parcelNegativeHits"] += 1
                        return None
                    _INTEL_METRICS["parcelCacheHits"] += 1
                    return dict(entry["payload"])
        return _fetch_nj_parcel_uncached(lat, lon, cache_dir=cache_dir)


def _fetch_somerset_footprints_for_bbox_uncached(min_lat, min_lon, max_lat, max_lon, cache_dir=None):
    """Consulta siluetas oficiales CAD de edificios del Condado de Somerset (TTL 30 días + caché negativa)."""
    bk = f"{round(min_lat, 4)}_{round(min_lon, 4)}_{round(max_lat, 4)}_{round(max_lon, 4)}"
    now = time.time()
    with _INTEL_LOCK:
        if bk in _FOOTPRINT_CACHE:
            entry = _FOOTPRINT_CACHE[bk]
            ttl_lim = _TTL_NEGATIVE_SEC if entry.get("_neg") else _TTL_PARCEL_SEC
            if (now - float(entry.get("_ts") or 0.0)) < ttl_lim:
                _FOOTPRINT_CACHE.move_to_end(bk)
                _INTEL_METRICS["footprintCacheHits"] += 1
                return list(entry.get("payload") or [])

    disk_f = os.path.join(cache_dir, f"somerset_fp_{hashlib.md5(bk.encode()).hexdigest()[:12]}.json") if cache_dir else None
    hit, payload, is_neg = _read_disk_cache(disk_f, _SCHEMA_VER_FP, _TTL_PARCEL_SEC)
    if hit:
        items = list(payload or []) if not is_neg else []
        with _INTEL_LOCK:
            _FOOTPRINT_CACHE[bk] = {"_ts": now, "_neg": is_neg, "payload": items}
            _INTEL_METRICS["footprintCacheHits"] += 1
        return items

    allow, _ = _quota_and_cb_allow("somerset_cad")
    if not allow:
        return []

    try:
        q_url = (
            f"{_SOMERSET_FOOTPRINTS_URL}"
            f"?geometry={min_lon:.6f},{min_lat:.6f},{max_lon:.6f},{max_lat:.6f}"
            "&geometryType=esriGeometryEnvelope&inSR=4326"
            "&spatialRel=esriSpatialRelIntersects&outFields=OBJECTID,ADDRESS&returnGeometry=true&geometryPrecision=6&maxAllowableOffset=0.000012&outSR=4326&f=geojson"
        )
        data = _http_get_json(q_url, timeout=5.5)
        _intel_record_call("somerset_cad", ok=True)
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
                "cadObjectId": props.get("OBJECTID"),
                "address": str(props.get("ADDRESS") or "").strip(),
                "polygon": ring,
                "center": [round(c_lat, 6), round(c_lon, 6)],
                "area_sqft": round(area_sq),
            })
        _write_disk_cache(disk_f, _SCHEMA_VER_FP, out, is_neg=(len(out) == 0))
        with _INTEL_LOCK:
            _FOOTPRINT_CACHE[bk] = {"_ts": time.time(), "_neg": (len(out) == 0), "payload": out}
            if len(_FOOTPRINT_CACHE) > 192:
                _FOOTPRINT_CACHE.popitem(last=False)
        return list(out)
    except Exception as exc:
        _intel_record_call("somerset_cad", ok=False, err_msg=str(exc))
        return []


def fetch_somerset_footprints_for_bbox(min_lat, min_lon, max_lat, max_lon, cache_dir=None):
    """Single-flight por bbox: un solo request CAD aunque varios workers pidan la misma ventana."""
    bk = f"{round(min_lat, 4)}_{round(min_lon, 4)}_{round(max_lat, 4)}_{round(max_lon, 4)}"
    now = time.time()
    with _INTEL_LOCK:
        entry = _FOOTPRINT_CACHE.get(bk)
        if entry is not None:
            ttl_lim = _TTL_NEGATIVE_SEC if entry.get("_neg") else _TTL_PARCEL_SEC
            if (now - float(entry.get("_ts") or 0.0)) < ttl_lim:
                _FOOTPRINT_CACHE.move_to_end(bk)
                _INTEL_METRICS["footprintCacheHits"] += 1
                return list(entry.get("payload") or [])

    with _get_keyed_lock(_FOOTPRINT_DL_LOCKS_GUARD, _FOOTPRINT_DL_LOCKS, bk):
        with _INTEL_LOCK:
            entry = _FOOTPRINT_CACHE.get(bk)
            if entry is not None:
                ttl_lim = _TTL_NEGATIVE_SEC if entry.get("_neg") else _TTL_PARCEL_SEC
                if (time.time() - float(entry.get("_ts") or 0.0)) < ttl_lim:
                    _FOOTPRINT_CACHE.move_to_end(bk)
                    _INTEL_METRICS["footprintCacheHits"] += 1
                    return list(entry.get("payload") or [])
        return _fetch_somerset_footprints_for_bbox_uncached(min_lat, min_lon, max_lat, max_lon, cache_dir=cache_dir)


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

    # Deduplicar edificios duplicados por CAD OBJECTID -> osm_id -> cercanía <=12 m / solapamiento, priorizando CAD limpio
    dedup = []
    seen_ids = set()
    for item in candidates:
        uid = ""
        if item.get("cadObjectId"):
            uid = f"cad:{item['cadObjectId']}"
        elif item.get("osm_id"):
            uid = f"osm:{item['osm_id']}"
        if uid and uid in seen_ids:
            continue
        c1 = item["center"]
        merged = False
        for idx, ex in enumerate(dedup):
            c2 = ex["center"]
            d_m = math.hypot((c1[0] - c2[0]) * 111132.0, (c1[1] - c2[1]) * 84600.0)
            same_id = bool(uid and ((ex.get("cadObjectId") and f"cad:{ex['cadObjectId']}" == uid) or (ex.get("osm_id") and f"osm:{ex['osm_id']}" == uid)))
            if same_id or d_m <= 12.0 or (point_in_ring(c1[0], c1[1], ex["polygon"]) or point_in_ring(c2[0], c2[1], item["polygon"])):
                merged = True
                ex_inners = list(ex.get("inner_polygons") or []) + list(item.get("inner_polygons") or [])
                prefer_new = (
                    (item["source"].startswith("Somerset") and not ex["source"].startswith("Somerset"))
                    or (len(item["polygon"]) > len(ex["polygon"]) + 2 and item["area_sqft"] >= ex["area_sqft"] * 0.8)
                )
                if prefer_new:
                    item_copy = dict(item)
                    item_copy["inner_polygons"] = ex_inners
                    item_copy["name"] = item.get("name") or ex.get("name") or ""
                    item_copy["osm_id"] = item.get("osm_id") or ex.get("osm_id")
                    dedup[idx] = item_copy
                else:
                    ex["inner_polygons"] = ex_inners
                    ex["name"] = ex.get("name") or item.get("name") or ""
                    ex["osm_id"] = ex.get("osm_id") or item.get("osm_id")
                break
        if uid:
            seen_ids.add(uid)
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


_WEB_SCRAPE_CACHE = OrderedDict()
_SCHEMA_VER_WEBSCRAPE = "v2_d2_scrape"
_SCHEMA_VER_WIKIDATA = "v2_wd_brand"


def _http_get_text_meta(url, timeout=4.5, limit_bytes=160_000, ua="Mozilla/5.0 (compatible; HVAC-Locator/6.0)", etag="", last_modified=""):
    headers = {"User-Agent": ua}
    if etag:
        headers["If-None-Match"] = etag
    if last_modified:
        headers["If-Modified-Since"] = last_modified
    try:
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            ctype = (resp.headers.get("Content-Type") or "").lower()
            if ctype and ("text/html" not in ctype and "text/plain" not in ctype and "json" not in ctype and "xml" not in ctype):
                return 200, "", "", ""
            return (
                int(getattr(resp, "status", 200) or 200),
                resp.read(limit_bytes).decode("utf-8", errors="ignore"),
                str(resp.headers.get("ETag") or "").strip(),
                str(resp.headers.get("Last-Modified") or "").strip(),
            )
    except urllib.error.HTTPError as he:
        if he.code == 304:
            return 304, "", etag, last_modified
        return int(he.code), "", "", ""
    except Exception:
        return 0, "", "", ""


def _parse_robots_disallow(robots_txt):
    disallow = []
    active = False
    for raw_ln in (robots_txt or "").splitlines():
        ln = raw_ln.split("#", 1)[0].strip()
        if not ln:
            continue
        low = ln.lower()
        if low.startswith("user-agent:"):
            ua = ln.split(":", 1)[1].strip().lower()
            active = (ua == "*" or "hvac" in ua)
        elif active and low.startswith("disallow:"):
            p = ln.split(":", 1)[1].strip()
            if p:
                disallow.append(p)
    return disallow


def _is_path_allowed_robots(url, disallow_rules):
    if not disallow_rules:
        return True
    p = urllib.parse.urlparse(url).path or "/"
    for rule in disallow_rules:
        if rule == "/" or p.startswith(rule):
            return False
    return True


def _scrape_website_deep(website_url, cache_dir=None):
    """Analiza hasta 3 páginas/dominio con robots.txt, sitemap, ETag/Last-Modified y TTL 30d; JSON-LD primero."""
    out = {
        "email": "", "phone": "", "title": "", "owner": "", "company": "",
        "linkedinCompanyUrl": "", "decisionMakers": [], "logoUrl": "", "ogImage": "",
    }
    if not website_url or not website_url.startswith(("http://", "https://")):
        return out

    parsed = urllib.parse.urlparse(website_url)
    host = parsed.netloc.lower()
    if not host:
        return out
    origin = f"{parsed.scheme}://{parsed.netloc}"
    wkey = hashlib.md5(website_url.lower().rstrip("/").encode()).hexdigest()[:14]
    now = time.time()

    with _INTEL_LOCK:
        if wkey in _WEB_SCRAPE_CACHE:
            ent = _WEB_SCRAPE_CACHE[wkey]
            lim = _TTL_NEG_LOOKUP_SEC if ent.get("_neg") else _TTL_PARCEL_SEC
            if (now - float(ent.get("_ts") or 0.0)) < lim:
                _WEB_SCRAPE_CACHE.move_to_end(wkey)
                return dict(ent.get("payload") or out)

    disk_w = os.path.join(cache_dir, f"scrape_{wkey}.json") if cache_dir else None
    prev_etag = ""
    prev_lm = ""
    prev_payload = None
    if disk_w and os.path.exists(disk_w):
        try:
            raw_c = json.loads(open(disk_w, "r", encoding="utf-8").read())
            if isinstance(raw_c, dict) and raw_c.get("_ver") == _SCHEMA_VER_WEBSCRAPE:
                age = now - float(raw_c.get("_ts") or 0.0)
                lim = _TTL_NEG_LOOKUP_SEC if raw_c.get("_neg") else _TTL_PARCEL_SEC
                prev_etag = str(raw_c.get("_etag") or "")
                prev_lm = str(raw_c.get("_lm") or "")
                prev_payload = raw_c.get("payload")
                if age < lim and isinstance(prev_payload, dict):
                    with _INTEL_LOCK:
                        _WEB_SCRAPE_CACHE[wkey] = {"_ts": now, "_neg": bool(raw_c.get("_neg")), "payload": prev_payload}
                    return dict(prev_payload)
        except Exception:
            pass

    # Respeto de cortesía: robots.txt (max 2.0s) + detección de Sitemap
    _, robots_txt, _, _ = _http_get_text_meta(f"{origin}/robots.txt", timeout=2.0, limit_bytes=24_000)
    disallow_rules = _parse_robots_disallow(robots_txt)
    sitemap_urls = []
    if disallow_rules != ["/"]:
        sm_cand = []
        for m_sm in re.findall(r"(?im)^Sitemap:\s*(\S+)", robots_txt or ""):
            if urllib.parse.urlparse(m_sm).netloc.lower() == host:
                sm_cand.append(m_sm.strip())
        if not sm_cand:
            sm_cand.append(f"{origin}/sitemap.xml")
        _, sm_xml, _, _ = _http_get_text_meta(sm_cand[0], timeout=2.2, limit_bytes=80_000)
        for loc_u in re.findall(r"<loc>\s*(https?://[^<\s]+)\s*</loc>", sm_xml or "", re.I):
            if urllib.parse.urlparse(loc_u).netloc.lower() == host:
                low_u = loc_u.lower()
                if any(k in low_u for k in ("contact", "location", "store", "about", "team", "leadership")):
                    if _is_path_allowed_robots(loc_u, disallow_rules):
                        sitemap_urls.append(loc_u)
            if len(sitemap_urls) >= 3:
                break

    base_u = website_url.rstrip("/")
    fallback_paths = [
        base_u + "/contact", base_u + "/contact-us",
        base_u + "/locations", base_u + "/stores",
        base_u + "/about", base_u + "/team",
    ]
    candidates = []
    if _is_path_allowed_robots(website_url, disallow_rules):
        candidates.append(website_url)
    for u in sitemap_urls + fallback_paths:
        if u not in candidates and urllib.parse.urlparse(u).netloc.lower() == host and _is_path_allowed_robots(u, disallow_rules):
            candidates.append(u)
        if len(candidates) >= 3:
            break

    if not candidates:
        return out

    # Validar homepage con ETag/Last-Modified si hubo caché expirada
    st0, raw0, new_etag, new_lm = _http_get_text_meta(candidates[0], timeout=4.0, etag=prev_etag, last_modified=prev_lm)
    if st0 == 304 and isinstance(prev_payload, dict):
        if disk_w:
            try:
                with open(disk_w, "w", encoding="utf-8") as f:
                    json.dump({"_ver": _SCHEMA_VER_WEBSCRAPE, "_ts": int(now), "_neg": False, "_etag": new_etag, "_lm": new_lm, "payload": prev_payload}, f)
            except Exception:
                pass
        with _INTEL_LOCK:
            _WEB_SCRAPE_CACHE[wkey] = {"_ts": now, "_neg": False, "payload": prev_payload}
        return dict(prev_payload)

    pages = [raw0] if raw0 else []
    if len(candidates) > 1:
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            for _, rtxt, _, _ in pool.map(lambda u: _http_get_text_meta(u, timeout=3.8), candidates[1:3]):
                if rtxt:
                    pages.append(rtxt)

    seen_dm = set()
    title_kw = (
        r"(?:President|CEO|Owner|Founder|Managing Partner|Director of Facilities|"
        r"Facilities Manager|Maintenance Manager|Building Engineer|Property Manager|"
        r"VP Operations|Operations Manager|General Manager|Director of Operations)"
    )

    # 1) Primero extraer JSON-LD (LocalBusiness / Place / Organization / @graph) en todas las páginas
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
                raw_objs = ld_obj if isinstance(ld_obj, list) else [ld_obj]
                objs = []
                for o in raw_objs:
                    if isinstance(o, dict):
                        objs.append(o)
                        if isinstance(o.get("@graph"), list):
                            objs.extend([g for g in o["@graph"] if isinstance(g, dict)])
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

    # 2) Fallback regex HTML limpio después de JSON-LD
    for raw in pages:
        if not raw:
            continue
        plain = re.sub(r"<[^>]+>", " | ", raw[:90_000])
        plain = re.sub(r"\s+", " ", plain)
        if len(out["decisionMakers"]) < 4:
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

    is_neg = not (out["email"] or out["phone"] or out["owner"] or out["company"] or out["decisionMakers"])
    if disk_w:
        try:
            os.makedirs(os.path.dirname(disk_w), exist_ok=True)
            with open(disk_w, "w", encoding="utf-8") as f:
                json.dump({"_ver": _SCHEMA_VER_WEBSCRAPE, "_ts": int(now), "_neg": is_neg, "_etag": new_etag, "_lm": new_lm, "payload": out}, f)
        except Exception:
            pass
    with _INTEL_LOCK:
        _WEB_SCRAPE_CACHE[wkey] = {"_ts": now, "_neg": is_neg, "payload": out}
        if len(_WEB_SCRAPE_CACHE) > 256:
            _WEB_SCRAPE_CACHE.popitem(last=False)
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


def _wikidata_brand_core(name):
    """Extrae núcleo de marca limpiando ciudad, municipio y palabras de inmueble (p.ej. 'Best Buy Piscataway Warehouse' -> 'Best Buy')."""
    s = re.sub(r"\(\+\s*\d+\s*loc\.?\)", " ", str(name or ""))
    s = re.sub(r"\([^)]*\)", " ", s)
    s = re.sub(r"#\s*\d+", " ", s)
    drop_rx = (
        r"\b(?:piscataway|somerset|franklin|edison|new\s+brunswick|bound\s+brook|township|twp|boro|borough|nj|"
        r"warehouse|distribution|dist|center|centre|plaza|mall|building|bldg|store|branch|facility|campus|"
        r"depot|hub|logistics|park|office|offices|location|locations|unit|suite|complex|industrial|commercial)\b"
    )
    s = re.sub(drop_rx, " ", s, flags=re.I)
    s = re.sub(r"\b\d{2,}\b", " ", s)
    return " ".join(s.split()).strip(" -–|,")[:60]


def _wikidata_enrich(company_name, city="Somerset", state="NJ", cache_dir=None):
    """Consulta gratuita Wikidata (CC0) con fallback a núcleo de marca para obtener sitio oficial P856 y validar entidad."""
    raw_q = re.sub(r"\(\+\s*\d+\s*loc\.?\)", " ", str(company_name or "")).strip()
    if len(raw_q) < 3 or _is_placeholder_val(raw_q):
        return {}
    clean_q = re.sub(r"\([^)]*\)", " ", raw_q).strip()[:70]
    brand_core = _wikidata_brand_core(clean_q)
    wkey = hashlib.md5(f"{clean_q.lower()}|{brand_core.lower()}|{city.lower()}|{state.lower()}".encode()).hexdigest()[:14]
    disk_wd = os.path.join(cache_dir, f"wikidata_{wkey}.json") if cache_dir else None
    hit, payload, is_neg = _read_disk_cache(disk_wd, _SCHEMA_VER_WIKIDATA, _TTL_PARCEL_SEC, neg_ttl_sec=_TTL_NEG_LOOKUP_SEC)
    if hit:
        with _INTEL_LOCK:
            _INTEL_METRICS["wikidataCacheHits"] += 1
        return dict(payload or {}) if not is_neg else {}

    allow, _ = _quota_and_cb_allow("wikidata")
    if not allow:
        return {}

    queries_try = [(clean_q, "exact")]
    if len(brand_core) >= 3 and brand_core.lower() != clean_q.lower():
        queries_try.append((brand_core, "brand"))

    try:
        best_qid = ""
        best_lbl = ""
        best_desc = ""
        best_claims = {}
        best_website = ""
        best_scope = "exact"
        best_q_used = clean_q

        bad_desc_kw = (
            "disambiguation", "wikimedia", "taxon", "asteroid", "album", "song", "film",
            "episode", "surname", "given name", "video game", "television", "novel",
        )
        foreign_desc_kw = ("japanese", "korean", "chinese", "british", "german", "french", "italian", "spanish", "australian", "indian", "russian", "uk ")
        org_desc_kw = (
            "company", "corporation", "bank", "retail", "retailer", "chain", "supermarket",
            "school", "church", "university", "college", "hospital", "hotel", "inc",
            "business", "enterprise", "new jersey", "american", "multinational", "organization", "store",
        )

        for q_text, q_scope in queries_try:
            s_url = (
                "https://www.wikidata.org/w/api.php?action=wbsearchentities"
                f"&search={urllib.parse.quote(q_text)}&language=en&format=json&limit=6"
            )
            sd = _http_get_json(s_url, timeout=4.0, ua="HVACLocatorApp/6.0 (contact@somerset-hvac.org)")
            _intel_record_call("wikidata", ok=True)
            hits = sd.get("search") or []
            cmp_q = _normalize_company_cmp(q_text)
            q_toks = set(cmp_q.split())
            cand_hits = []
            for h in hits:
                desc = str(h.get("description") or "").lower()
                lbl = str(h.get("label") or "").strip()
                if any(bad in desc for bad in bad_desc_kw):
                    continue
                if any(fk in desc for fk in foreign_desc_kw) and "american" not in desc and "multinational" not in desc:
                    continue
                cmp_l = _normalize_company_cmp(lbl)
                if not cmp_l:
                    continue
                l_toks = set(cmp_l.split())
                overlap = len(q_toks & l_toks)
                is_org_desc = any(k in desc for k in org_desc_kw)
                if not is_org_desc and q_scope == "brand":
                    continue
                exact_lbl_bonus = 2 if cmp_l == cmp_q else (1 if (cmp_q in cmp_l or cmp_l in cmp_q) else 0)
                if overlap >= 1 and (exact_lbl_bonus >= 1 or (overlap >= min(2, len(q_toks)) and is_org_desc)):
                    us_bonus = 2 if ("american" in desc or "new jersey" in desc or "united states" in desc or "multinational" in desc) else 0
                    cand_hits.append((exact_lbl_bonus * 10 + us_bonus * 5 + overlap, str(h.get("id") or ""), lbl, str(h.get("description") or "")))

            if not cand_hits:
                continue
            cand_hits.sort(key=lambda x: x[0], reverse=True)
            c_qids = [ch[1] for ch in cand_hits[:4] if ch[1]]
            e_url = f"https://www.wikidata.org/w/api.php?action=wbgetentities&ids={'|'.join(c_qids)}&props=claims|labels&languages=en&format=json"
            ed = _http_get_json(e_url, timeout=4.0, ua="HVACLocatorApp/6.0 (contact@somerset-hvac.org)")
            ents_map = ed.get("entities") or {}
            for _, c_qid, c_lbl, c_desc in cand_hits[:4]:
                ent = ents_map.get(c_qid) or {}
                clms = ent.get("claims") or {}
                w_p856 = ""
                for st in (clms.get("P856") or []):
                    v = ((st.get("mainsnak") or {}).get("datavalue") or {}).get("value")
                    if isinstance(v, str) and v.strip():
                        w_p856 = v.strip()
                        break
                if w_p856 and not w_p856.startswith(("http://", "https://")):
                    w_p856 = "https://" + w_p856.lstrip("/")
                if q_scope == "brand" and not w_p856:
                    continue
                if w_p856 or q_scope == "exact":
                    best_qid = c_qid
                    best_lbl = c_lbl
                    best_desc = c_desc
                    best_claims = clms
                    best_website = w_p856
                    best_scope = q_scope
                    best_q_used = q_text
                    break
            if best_qid:
                break

        if not best_qid:
            _write_disk_cache(disk_wd, _SCHEMA_VER_WIKIDATA, {}, is_neg=True)
            return {}

        def _claim_qid(prop):
            for st in (best_claims.get(prop) or []):
                dv = ((st.get("mainsnak") or {}).get("datavalue") or {})
                v = dv.get("value")
                if isinstance(v, dict) and v.get("id"):
                    return str(v["id"])
            return ""

        website = best_website
        owner_qid = _claim_qid("P127")
        hq_qid = _claim_qid("P159")
        admin_qid = _claim_qid("P131")
        inst_qid = _claim_qid("P31")
        owner_label = ""
        ref_qids = [q for q in (owner_qid, hq_qid, admin_qid) if q]
        hq_label = ""
        admin_label = ""
        if ref_qids:
            try:
                ld = _http_get_json(
                    f"https://www.wikidata.org/w/api.php?action=wbgetentities&ids={'|'.join(ref_qids)}&props=labels&languages=en&format=json",
                    timeout=3.0,
                    ua="HVACLocatorApp/6.0 (contact@somerset-hvac.org)",
                )
                ents_r = ld.get("entities") or {}
                if owner_qid:
                    owner_label = (((ents_r.get(owner_qid) or {}).get("labels") or {}).get("en") or {}).get("value") or ""
                if hq_qid:
                    hq_label = (((ents_r.get(hq_qid) or {}).get("labels") or {}).get("en") or {}).get("value") or ""
                if admin_qid:
                    admin_label = (((ents_r.get(admin_qid) or {}).get("labels") or {}).get("en") or {}).get("value") or ""
            except Exception:
                pass

        out = {
            "qid": best_qid,
            "label": best_lbl,
            "description": best_desc,
            "website": website,
            "owner": owner_label,
            "hq": hq_label,
            "admin": admin_label,
            "instanceOf": inst_qid,
            "scope": best_scope,
            "matchedQuery": best_q_used,
        }
        _write_disk_cache(disk_wd, _SCHEMA_VER_WIKIDATA, out, is_neg=not bool(website or owner_label))
        return out
    except Exception as exc:
        _intel_record_call("wikidata", ok=False, err_msg=str(exc))
        return {}


def fetch_njparcels_enrichment(mun, block, lot, cache_dir=None):
    """Extrae zonificación, escritura (Book/Page), última venta, impuestos y eléctrica/gas desde NJParcels.com con caché TTL."""
    out = {}
    if not (mun and block and lot):
        return out
    safe_k = re.sub(r"[^A-Za-z0-9_.\-]", "_", f"{mun}_{block}_{lot}")
    disk_nj = os.path.join(cache_dir, f"njparcels_{safe_k}.json") if cache_dir else None
    hit, payload, is_neg = _read_disk_cache(disk_nj, "v1_njp", _TTL_PARCEL_SEC)
    if hit:
        return dict(payload or {}) if not is_neg else {}

    allow, _ = _quota_and_cb_allow("njparcels")
    if not allow:
        return {}

    try:
        u = f"https://njparcels.com/property/{urllib.parse.quote(str(mun))}/{urllib.parse.quote(str(block))}/{urllib.parse.quote(str(lot))}"
        html = _http_get_text(u, timeout=4.8, ua="Mozilla/5.0 (Windows NT 10.0; Win64; x64)")
        _intel_record_call("njparcels", ok=True)
        if not html or len(html) < 500:
            _write_disk_cache(disk_nj, "v1_njp", {}, is_neg=True)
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
        _write_disk_cache(disk_nj, "v1_njp", out, is_neg=(len(out) == 0))
    except Exception as exc:
        _intel_record_call("njparcels", ok=False, err_msg=str(exc))
    return out


_GEMINI_GROUND_COOLDOWN_UNTIL = 0.0

# [Bloque A - Puntos 2 y 4] Jerarquía explícita de autoridad + normalización E.164/dirección/nombres + conflictSources
_AUTHORITY_RANK = {
    "NJOGIS Catastro MOD-IV": 100,
    "NJParcels Clerk/Tax": 95,
    "SEC EDGAR": 92,
    "US Census": 86,
    "Somerset County CAD": 85,
    "Web Oficial JSON-LD": 76,
    "Web Oficial": 72,
    "RDAP Dominio": 70,
    "Wikidata": 68,
    "OSM Building": 62,
    "Overpass POIs": 60,
    "Nominatim": 58,
    "Photon": 50,
    "Visión Rótulos Calle": 40,
    "Gemini Google Search": 25,
}
_PLACEHOLDER_PREFIXES = ("edificio", "inmueble", "área", "somerset corridor", "coordenadas", "pendiente", "no listado", "administrador de planta", "propietario comercial")


def normalize_phone_e164(raw):
    """Normaliza teléfonos US/internacionales a formato canónico E.164 (+1XXXXXXXXXX)."""
    s = str(raw or "").strip()
    if not s or any(p in s.lower() for p in ("pendiente", "no listado", "buscando", "consultar")):
        return ""
    s_no_ext = re.split(r"\b(?:ext|x|#)\b", s, flags=re.I)[0]
    digits = re.sub(r"\D", "", s_no_ext)
    if len(digits) == 10 and digits[0] in "23456789":
        e164 = "+1" + digits
    elif len(digits) == 11 and digits.startswith("1") and digits[1] in "23456789":
        e164 = "+" + digits
    elif 10 <= len(digits) <= 15 and s.strip().startswith("+"):
        e164 = "+" + digits
    else:
        return ""
    if e164.startswith("+1") and (e164[5:8] == "555" or e164[2:] == "0000000000"):
        return ""
    return e164


def _is_placeholder_val(val):
    s = str(val or "").strip().lower()
    if not s:
        return True
    if any(s.startswith(p) for p in _PLACEHOLDER_PREFIXES):
        return True
    return any(p in s for p in ("pendiente", "no listado", "administrador de planta", "propietario comercial"))


def _normalize_addr_cmp(addr):
    s = re.sub(r"[^a-z0-9\s]", " ", str(addr or "").lower())
    rep = {"street": "st", "avenue": "ave", "road": "rd", "drive": "dr", "boulevard": "blvd", "lane": "ln", "court": "ct", "parkway": "pkwy", "highway": "hwy", "north": "n", "south": "s", "east": "e", "west": "w"}
    toks = [rep.get(t, t) for t in s.split()]
    return " ".join(toks)


def _normalize_company_cmp(val):
    s = re.sub(r"[^a-z0-9\s]", " ", str(val or "").lower())
    stop = {"llc", "inc", "corp", "corporation", "ltd", "lp", "llp", "co", "company", "holdings", "properties", "realty", "the", "and"}
    toks = [t for t in s.split() if t not in stop]
    return " ".join(toks)


def _normalize_field_cmp(field, val):
    s = str(val or "").strip()
    if field in ("phone", "altPhone"):
        return normalize_phone_e164(s)
    if field == "website":
        u = s.lower().rstrip("/")
        u = re.sub(r"^https?://(www\.)?", "", u)
        return u.split("/")[0] if "/" in u and len(u.split("/")[0]) > 4 else u
    if field == "email":
        return s.lower()
    if field == "address":
        return _normalize_addr_cmp(s)
    return _normalize_company_cmp(s)


_SOURCE_URLS = {
    "NJOGIS Catastro MOD-IV": "https://services2.arcgis.com/XVOqAjTOJ5P6ngMu/arcgis/rest/services/Parcels_Composite_NJ_WM/MapServer/0",
    "NJParcels Clerk/Tax": "https://njparcels.com/property/",
    "SEC EDGAR": "https://efts.sec.gov/LATEST/search-index",
    "US Census": "https://geocoding.geo.census.gov/geocoder/geographies/coordinates",
    "Somerset County CAD": "https://maps.co.somerset.nj.us/arcgis/rest/services/",
    "Web Oficial JSON-LD": "https://schema.org/LocalBusiness",
    "Web Oficial": "https://schema.org/WebSite",
    "RDAP Dominio": "https://rdap.org/",
    "OSM Building": "https://www.openstreetmap.org/",
    "Overpass POIs": "https://overpass-api.de/api/interpreter",
    "Nominatim": "https://nominatim.openstreetmap.org/reverse",
    "Photon": "https://photon.komoot.io/reverse",
    "Visión Rótulos Calle": "https://api.kartaview.org/",
    "Gemini Google Search": "https://generativelanguage.googleapis.com/",
    "Wikidata": "https://www.wikidata.org/w/api.php",
}

def _source_license_for(source_name):
    m = _SOURCE_LICENSE_MATRIX.get(source_name)
    return (m or {}).get("license") or "Fuente Pública / Web Ref."

def _apply_authoritative_field(out, field_prov, conflicts, field, raw_val, source_name, attempts=None):
    """Aplica regla explícita de jerarquía con contrato completo fieldProvenance y registro de conflictSources."""
    val = str(raw_val or "").strip()
    now_iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    src_url = _SOURCE_URLS.get(source_name, "")
    lic = _source_license_for(source_name)
    if field == "website" and val.startswith("http"):
        src_url = val
    att_list = list(attempts or [])

    if not val or _is_placeholder_val(val):
        return False
    if field in ("phone", "altPhone"):
        e164 = normalize_phone_e164(val)
        if not e164:
            return False
        val = e164
    elif field == "website":
        val = val.split()[0].strip().rstrip(".,;)")
        if not val.startswith(("http://", "https://")):
            val = "https://" + val.lstrip("/")
        if not re.match(r'^https?://[A-Za-z0-9.\-]+\.[A-Za-z]{2,}(?:/[^\s"\'<>()]*)?$', val):
            return False
        if any(bad in val.lower() for bad in ("franklintwpnj.org", "example.com")):
            return False
        src_url = val
    elif field == "email":
        low = val.lower()
        if "@" not in low or any(b in low for b in ("somerset-commercial.org", "audit-prospect", "example.com")):
            return False
        val = low

    rank = _AUTHORITY_RANK.get(source_name, 30)
    cur_val = str(out.get(field) or "").strip()
    cur_info = field_prov.get(field) or {}
    cur_rank = int(cur_info.get("authorityRank") or cur_info.get("rank") or (0 if _is_placeholder_val(cur_val) else 50))
    cur_src = cur_info.get("source") or "Base"
    prev_atts = list(cur_info.get("attempts") or [])
    for a in att_list:
        if a not in prev_atts:
            prev_atts.append(a)
    if not prev_atts:
        prev_atts.append({"source": source_name, "url": src_url, "reason": "ok", "at": now_iso})

    def _mk_prov(v_str, s_str, r_num, all_s, status_str="suggested"):
        u_str = v_str if (field == "website" and str(v_str).startswith("http")) else _SOURCE_URLS.get(s_str, src_url)
        return {
            "value": v_str,
            "source": s_str,
            "url": u_str,
            "fetchedAtIso": now_iso,
            "license": _source_license_for(s_str),
            "authorityRank": r_num,
            "rank": r_num,
            "status": status_str,
            "allSources": all_s,
            "attempts": prev_atts[-12:],
        }

    if not cur_val or _is_placeholder_val(cur_val):
        out[field] = val
        st_init = "review_llm" if "Gemini" in source_name else "suggested"
        field_prov[field] = _mk_prov(val, source_name, rank, [source_name], st_init)
        return True

    norm_new = _normalize_field_cmp(field, val)
    norm_cur = _normalize_field_cmp(field, cur_val)
    if norm_new == norm_cur or (norm_new and norm_cur and (norm_new in norm_cur or norm_cur in norm_new)):
        all_srcs = list(cur_info.get("allSources") or [cur_src])
        if source_name not in all_srcs:
            all_srcs.append(source_name)
        fams = {_SOURCE_FAMILY_MAP.get(s, s) for s in all_srcs}
        st_corr = "corroborated" if len(fams) >= 2 else ("review_llm" if "Gemini" in source_name else "suggested")
        if rank > cur_rank:
            out[field] = val
            field_prov[field] = _mk_prov(val, source_name, rank, all_srcs, st_corr)
        else:
            cur_info["allSources"] = all_srcs
            cur_info["attempts"] = prev_atts[-12:]
            cur_info["status"] = st_corr
            cur_info.setdefault("value", cur_val)
            cur_info.setdefault("url", _SOURCE_URLS.get(cur_src, ""))
            cur_info.setdefault("fetchedAtIso", now_iso)
            cur_info.setdefault("license", _source_license_for(cur_src))
            cur_info.setdefault("authorityRank", cur_rank)
            field_prov[field] = cur_info
        return False

    # Discrepancia real entre dos fuentes distintas
    if field == "phone" and not out.get("altPhone") and val != cur_val:
        out["altPhone"] = val

    if rank > cur_rank:
        conflicts.append({
            "field": field,
            "winner": {"value": val, "source": source_name, "rank": rank},
            "alternative": {"value": cur_val, "source": cur_src, "rank": cur_rank},
        })
        out[field] = val
        all_s2 = [source_name]
        st_win = "review_llm" if "Gemini" in source_name else "suggested"
        field_prov[field] = _mk_prov(val, source_name, rank, all_s2, st_win)
        with _INTEL_LOCK:
            _INTEL_METRICS["conflictsDetected"] += 1
        return True

    if source_name != cur_src:
        conflicts.append({
            "field": field,
            "winner": {"value": cur_val, "source": cur_src, "rank": cur_rank},
            "alternative": {"value": val, "source": source_name, "rank": rank},
        })
        cur_info["attempts"] = prev_atts[-12:]
        field_prov[field] = cur_info
        with _INTEL_LOCK:
            _INTEL_METRICS["conflictsDetected"] += 1
    return False


def _split_api_keys(raw_val):
    return [k.strip() for k in str(raw_val or "").replace("\n", ",").split(",") if k.strip()]


def gemini_google_search_grounding(name, address, city="Somerset", state="NJ", parcel_info=None, gemini_key="", cache_dir=None):
    """Usa Google Search Grounding nativo de Gemini con caché TTL 7 días, negative cache 6h y circuit breaker."""
    global _GEMINI_GROUND_COOLDOWN_UNTIL
    keys = _split_api_keys(gemini_key)
    if not keys or time.time() < _GEMINI_GROUND_COOLDOWN_UNTIL:
        return {}

    gkey_hash = hashlib.md5(f"{(name or '').lower()}|{(address or '').lower()}|{(parcel_info or {}).get('pamsPin', '')}".encode()).hexdigest()[:14]
    now = time.time()
    with _INTEL_LOCK:
        if gkey_hash in _GROUNDING_CACHE:
            entry = _GROUNDING_CACHE[gkey_hash]
            if (now - float(entry.get("_ts") or 0.0)) < (_TTL_NEG_LOOKUP_SEC if entry.get("_neg") else _TTL_LLM_GROUND_SEC):
                _GROUNDING_CACHE.move_to_end(gkey_hash)
                if entry.get("_neg"):
                    _INTEL_METRICS["groundNegativeHits"] += 1
                    return {}
                _INTEL_METRICS["groundCacheHits"] += 1
                return dict(entry.get("payload") or {})

    disk_g = os.path.join(cache_dir, f"gemini_ground_{gkey_hash}.json") if cache_dir else None
    hit, payload, is_neg = _read_disk_cache(disk_g, _SCHEMA_VER_GROUND, _TTL_LLM_GROUND_SEC, neg_ttl_sec=_TTL_NEG_LOOKUP_SEC)
    if hit:
        with _INTEL_LOCK:
            _GROUNDING_CACHE[gkey_hash] = {"_ts": now, "_neg": is_neg, "payload": payload}
            if is_neg:
                _INTEL_METRICS["groundNegativeHits"] += 1
                return {}
            _INTEL_METRICS["groundCacheHits"] += 1
        return dict(payload or {})

    allow, _ = _quota_and_cb_allow("gemini_ground")
    if not allow:
        return {}

    p_desc = ""
    if parcel_info:
        p_desc = f" | PIN {parcel_info.get('pamsPin', '')} Block {parcel_info.get('block', '')} Lot {parcel_info.get('lot', '')} ({parcel_info.get('munName', city)} NJ) Loc: {parcel_info.get('propLoc', '')}"
    prompt = (
        f'Commercial real estate property research in New Jersey:\n'
        f'Target building: "{name or ""}" | Address: "{address or ""}", {city}, {state}{p_desc}.\n'
        'Using Google Search results, identify the current building owner / landlord / REIT, property management company, '
        'primary tenant or facility operator, direct business phone, official website URL, contact email, and any named Facilities Manager / Property Manager.\n'
        'Return ONLY a compact JSON object with keys: '
        '{"ownerOrLandlord":"","propertyManager":"","company":"","phone":"","email":"","website":"","linkedinCompanyUrl":"","decisionMakers":[{"name":"","title":"","profileUrl":""}]}. '
        'Leave unknown fields as empty string "".'
    )
    models = ("gemini-3.5-flash-lite", "gemini-flash-latest", "gemini-3-flash-preview", "gemini-3.1-flash-lite-preview")
    saw_429 = False
    last_err = ""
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
                _intel_record_call("gemini_ground", ok=True)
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
                    _write_disk_cache(disk_g, _SCHEMA_VER_GROUND, out, is_neg=False)
                    with _INTEL_LOCK:
                        _GROUNDING_CACHE[gkey_hash] = {"_ts": time.time(), "_neg": False, "payload": out}
                        if len(_GROUNDING_CACHE) > 256:
                            _GROUNDING_CACHE.popitem(last=False)
                    return out
            except urllib.error.HTTPError as he:
                last_err = f"HTTP {he.code}"
                if he.code == 429:
                    saw_429 = True
                    break
                if he.code in (400, 404):
                    continue
                break
            except Exception as exc:
                last_err = str(exc)
                continue
    _intel_record_call("gemini_ground", ok=False, err_msg=last_err or "Sin coincidencias")
    if saw_429:
        _GEMINI_GROUND_COOLDOWN_UNTIL = time.time() + 180.0
    else:
        _write_disk_cache(disk_g, _SCHEMA_VER_GROUND, {}, is_neg=True)
        with _INTEL_LOCK:
            _GROUNDING_CACHE[gkey_hash] = {"_ts": time.time(), "_neg": True, "payload": {}}
    return {}


def _ddg_triangulate_owner_and_contacts(company, address, city="Somerset", state="NJ"):
    """Desactivado HTTP DDG HTML directo por desafío anti-bot HTTP 202; mantiene interfaz rápida sin esperas."""
    return {"website": "", "phone": "", "title": "", "landlordClue": "", "linkedinCompanyUrl": "", "decisionMakers": []}


_FREE_PERSONAL_EMAIL_DOMAINS = frozenset({
    "gmail.com", "yahoo.com", "hotmail.com", "outlook.com", "live.com",
    "aol.com", "icloud.com", "me.com", "msn.com", "comcast.net", "verizon.net", "proton.me", "protonmail.com",
})
_ROLE_BASED_EMAIL_PREFIXES = frozenset({
    "info", "sales", "support", "contact", "admin", "office", "hello", "help",
    "service", "marketing", "team", "billing", "inquiries", "general", "hr",
    "careers", "jobs", "reception", "desk", "mail", "webmaster", "noreply",
})
_SOURCE_FAMILY_MAP = {
    "NJOGIS Catastro MOD-IV": "NJOGIS",
    "NJParcels Clerk/Tax": "NJOGIS",
    "SEC EDGAR": "SEC_EDGAR",
    "US Census": "US_CENSUS",
    "Somerset County CAD": "SOMERSET_CAD",
    "Web Oficial JSON-LD": "WEB_OFICIAL",
    "Web Oficial": "WEB_OFICIAL",
    "RDAP Dominio": "RDAP",
    "Wikidata": "WIKIDATA",
    "OSM Building": "OSM",
    "Overpass POIs": "OSM",
    "Nominatim": "OSM",
    "Photon": "PHOTON",
    "Visión Rótulos Calle": "STREET_OCR",
    "Gemini Google Search": "GEMINI_LLM",
}


def _extract_host_clean(url_or_email):
    s = str(url_or_email or "").strip().lower()
    if "@" in s and not s.startswith("http"):
        host = s.split("@", 1)[1].strip()
    else:
        host = urllib.parse.urlparse(s if "://" in s else ("https://" + s)).netloc.lower().split(":")[0]
    if host.startswith("www."):
        host = host[4:]
    return host


def verify_contact_evidence(out, field_prov):
    """[Bloque B - Punto 5] Calcula semáforo de verificación (2+ fuentes / Dominio vs Web / MX / rol DM / revisión humana Gemini)."""
    prov = field_prov or {}
    site_host = _extract_host_clean(out.get("website"))
    email_str = str(out.get("email") or "").strip().lower()
    email_local = email_str.split("@", 1)[0].split("+", 1)[0].strip() if "@" in email_str else ""
    email_host = _extract_host_clean(email_str) if "@" in email_str else ""
    email_is_personal = bool(email_host and email_host in _FREE_PERSONAL_EMAIL_DOMAINS)
    email_is_role_based = bool(email_local and (email_local in _ROLE_BASED_EMAIL_PREFIXES))
    email_domain_match = bool(
        site_host and email_host and not email_is_personal
        and (email_host == site_host or email_host.endswith("." + site_host) or site_host.endswith("." + email_host))
    )
    mx_verified = bool(out.get("emailProvider"))

    def _fams(fk):
        info = prov.get(fk) or {}
        srcs = info.get("allSources") or ([info["source"]] if info.get("source") else [])
        return sorted({_SOURCE_FAMILY_MAP.get(s, s) for s in srcs if s})

    phone_fams = _fams("phone")
    email_fams = _fams("email")
    owner_fams = _fams("ownerName")
    op_fams = _fams("operator")
    web_fams = _fams("website")

    warnings = []
    needs_human_review = False
    llm_only_fields = []
    for fk in ("ownerName", "operator", "phone", "email", "website"):
        fams = _fams(fk)
        if fams == ["GEMINI_LLM"] and out.get(fk):
            llm_only_fields.append(fk)
    if llm_only_fields:
        needs_human_review = True
        warnings.append(f"Revisar datos de Gemini LLM sin 2ª fuente ({', '.join(llm_only_fields)})")

    if email_is_personal:
        warnings.append(f"Correo personal ({email_host}): no validado como rol directivo corporativo")
    elif email_is_role_based:
        warnings.append(f"Correo genérico de buzón ({email_local}@): marcado como suggested, sin verificación nominal")
    elif email_str and site_host and not email_domain_match:
        warnings.append(f"Dominio de correo ({email_host}) difiere de web ({site_host})")

    clean_dms = []
    for dm in (out.get("decisionMakers") or []):
        if not isinstance(dm, dict):
            continue
        nm = str(dm.get("name") or "").strip()
        tt = str(dm.get("title") or "").strip()
        src = str(dm.get("source") or "").strip()
        dm_email = str(dm.get("email") or "").strip().lower()
        if not nm:
            continue
        dm_email_host = _extract_host_clean(dm_email) if "@" in dm_email else ""
        dm_email_local = dm_email.split("@", 1)[0].split("+", 1)[0].strip() if "@" in dm_email else ""
        if dm_email and dm_email_host in _FREE_PERSONAL_EMAIL_DOMAINS:
            dm_email = ""
            dm_email_host = ""
        is_llm = "gemini" in src.lower()
        has_role = bool(tt and tt.lower() not in ("contacto", "unknown", ""))
        dm_has_verified_official_email = bool(
            dm_email and site_host and mx_verified
            and (dm_email_local not in _ROLE_BASED_EMAIL_PREFIXES)
            and (dm_email_host == site_host or dm_email_host.endswith("." + site_host) or site_host.endswith("." + dm_email_host))
        )
        dm_verified = (not is_llm) and has_role and dm_has_verified_official_email
        if is_llm:
            needs_human_review = True
        dm_copy = dict(dm)
        dm_copy.pop("email", None)
        if dm_email:
            dm_copy["email"] = dm_email
        dm_copy["verified"] = dm_verified
        dm_copy["needsHumanReview"] = not dm_has_verified_official_email
        if dm_copy["needsHumanReview"]:
            dm_copy["reviewNote"] = "Pendiente de confirmar en placa/sitio"
        clean_dms.append(dm_copy)
    if clean_dms:
        out["decisionMakers"] = clean_dms

    all_indep = sorted({
        _SOURCE_FAMILY_MAP.get(s, s)
        for s in (out.get("sources") or [])
        if _SOURCE_FAMILY_MAP.get(s, s) not in ("PHOTON", "GEMINI_LLM")
    })

    corroborated = (
        len(phone_fams) >= 2
        or len(owner_fams) >= 2
        or len(web_fams) >= 2
        or (email_domain_match and mx_verified)
        or (len(all_indep) >= 2 and bool(out.get("phone") or out.get("ownerName")) and not needs_human_review)
    )
    has_any_contact = bool(out.get("phone") or out.get("email") or out.get("ownerName") or out.get("operator") or out.get("website"))

    score = 0
    if len(phone_fams) >= 2:
        score += 30
    elif phone_fams:
        score += 15
    if len(owner_fams) >= 2 or len(op_fams) >= 2:
        score += 25
    elif owner_fams or op_fams:
        score += 12
    if email_domain_match and mx_verified:
        score += 25
    elif mx_verified and site_host:
        score += 15
    elif out.get("email") and not email_is_personal:
        score += 10
    if any(d.get("verified") for d in clean_dms):
        score += 20
    if needs_human_review:
        score = max(10, score - 15)
    score = min(100, score)

    tenants_list = [str(t).strip() for t in (out.get("tenants") or []) if str(t).strip()]
    multi_tenant_review = bool(out.get("multiTenantNeedsReview") or (len(tenants_list) >= 2 and not out.get("primaryTenant")))
    if multi_tenant_review:
        needs_human_review = True
        warnings.append(f"2+ inquilinos plausibles ({', '.join(tenants_list[:4])}): sin selección automática de primaryTenant")

    # Verificar coherencia de dominio website frente al nombre esperado del edificio
    website_suspicious = False
    if site_host and out.get("name"):
        exp_clean = _normalize_company_cmp(re.sub(r"\(\+\s*\d+\s*loc\.?\)", " ", str(out.get("name") or "")))
        exp_toks = [t for t in exp_clean.split() if len(t) >= 4]
        host_base = site_host.split(".")[0]
        if exp_toks and not any(t in site_host or (len(host_base) >= 4 and host_base in t) for t in exp_toks):
            website_suspicious = True
            warnings.append(f"Dominio web sospechoso ({site_host}) frente a nombre '{out.get('name')}'")
            wp_info = prov.get("website") or {}
            w_src_label = wp_info.get("source") or "OSM Building"
            c_list = out.get("conflictSources") if isinstance(out.get("conflictSources"), list) else None
            if c_list is not None and not any(c.get("field") == "website" for c in c_list):
                c_list.append({
                    "field": "website",
                    "winner": {"value": out.get("website"), "source": f"{w_src_label} (Revisar inquilino)", "rank": int(wp_info.get("authorityRank") or 40)},
                    "alternative": {"value": f"No coincide con '{out.get('name')}'", "source": "Gate Nombre/Dominio", "rank": 75},
                })

    website_scope = str(out.get("websiteScope") or "").strip().lower()
    is_brand_website = (website_scope == "brand")
    if is_brand_website:
        needs_human_review = True
        warnings.append("Sitio de marca; sucursal no confirmada en esta dirección")

    if multi_tenant_review:
        tier = "needs_review"
        badge = f"⚠️ Revisar Inquilinos ({len(tenants_list)} POIs)"
    elif corroborated and not email_is_personal and not needs_human_review and not website_suspicious and not is_brand_website:
        tier = "verified"
        badge = "✅ Verificado (2+ fuentes / Dominio+MX)" if (email_domain_match and mx_verified) else "✅ Verificado (2+ fuentes)"
    elif corroborated or (has_any_contact and score >= 35 and not is_brand_website):
        tier = "partial"
        badge = "👁️ Revisar datos Gemini (1 fuente LLM)" if needs_human_review else "🟡 1-2 Fuentes (Verificar)"
    elif has_any_contact:
        tier = "partial" if (is_brand_website or not needs_human_review) else "review_llm"
        badge = "🏢 Sitio de Marca (Sucursal sin confirmar)" if is_brand_website else ("👁️ Revisión Humana (LLM)" if needs_human_review else "🟡 1 Fuente (Verificar)")
    else:
        tier = "unverified"
        badge = "⚪ Sin datos de contacto"

    # Actualizar status final coherente de cada campo en fieldProvenance (D1b)
    osm_poi_srcs = {"OSM Building", "Overpass POIs", "Nominatim", "Photon", "Visión Rótulos Calle"}
    for fk in ("address", "pamsPin", "phone", "email", "website", "ownerName", "operator", "decisionMakers"):
        fp = prov.get(fk)
        if not fp or not fp.get("value"):
            continue
        f_src_s = str(fp.get("source") or "")
        fams_k = _fams(fk)
        is_llm_k = (fams_k == ["GEMINI_LLM"])
        is_osm_k = (f_src_s in osm_poi_srcs)
        if fk == "website" and is_brand_website:
            fp["status"] = "suggested"
            fp["websiteScope"] = "brand"
            fp["needsHumanReview"] = True
        elif fk == "website" and (website_suspicious or (multi_tenant_review and is_osm_k)):
            fp["status"] = "needs_review"
        elif multi_tenant_review and fk in ("phone", "email", "website", "ownerName", "operator") and is_osm_k:
            fp["status"] = "needs_review"
        elif is_llm_k:
            fp["status"] = "review_llm"
        elif fk == "email":
            if email_is_personal or email_is_role_based or not email_domain_match or not mx_verified:
                fp["status"] = "suggested"
            else:
                fp["status"] = "verified"
        elif len(fams_k) >= 2 and not is_osm_k:
            fp["status"] = "verified" if tier == "verified" else "corroborated"
        elif len(fams_k) >= 2:
            fp["status"] = "corroborated"
        elif int(fp.get("authorityRank") or fp.get("rank") or 0) >= 90:
            fp["status"] = "verified"
        else:
            fp["status"] = fp.get("status") or "suggested"
        if not fp.get("attempts"):
            fp["attempts"] = [{"source": f_src_s or "Local", "url": fp.get("url") or _SOURCE_URLS.get(f_src_s, ""), "reason": "resolved", "at": fp.get("fetchedAtIso") or time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}]

    return {
        "tier": tier,
        "scorePct": score,
        "badgeLabel": badge,
        "multiTenantNeedsReview": multi_tenant_review,
        "websiteSuspiciousDomain": website_suspicious,
        "websiteScope": website_scope or ("exact" if out.get("website") else ""),
        "primaryTenant": out.get("primaryTenant"),
        "tenants": tenants_list,
        "independentSourcesCount": len(all_indep),
        "independentFamilies": all_indep,
        "phoneSources": phone_fams,
        "emailSources": email_fams,
        "ownerSources": owner_fams,
        "websiteSources": web_fams,
        "emailDomainMatch": email_domain_match,
        "emailIsPersonal": email_is_personal,
        "emailIsRoleBased": email_is_role_based,
        "mxVerified": mx_verified,
        "needsHumanReview": needs_human_review,
        "llmOnlyFields": llm_only_fields,
        "warnings": warnings[:4],
    }


_SOURCE_LICENSE_MATRIX = {
    "NJOGIS Catastro MOD-IV": {"license": "NJ Open Public Data / Domain", "attribution": "NJ Office of GIS (MOD-IV)", "commercialOk": True, "requiresAttribution": False},
    "NJOGIS MOD-IV Parcelas": {"license": "NJ Open Public Data / Domain", "attribution": "NJ Office of GIS (MOD-IV)", "commercialOk": True, "requiresAttribution": False},
    "Somerset County CAD Footprints": {"license": "County Public GIS Data", "attribution": "Somerset County GIS", "commercialOk": True, "requiresAttribution": False},
    "USGS 3DEP LiDAR 3D": {"license": "U.S. Public Domain", "attribution": "USGS 3DEP", "commercialOk": True, "requiresAttribution": False},
    "US Census": {"license": "U.S. Public Domain", "attribution": "U.S. Census Bureau", "commercialOk": True, "requiresAttribution": False},
    "SEC EDGAR": {"license": "U.S. Public Domain", "attribution": "U.S. SEC EDGAR", "commercialOk": True, "requiresAttribution": False},
    "Wikidata": {"license": "CC0 1.0 Public Domain", "attribution": "Wikidata", "commercialOk": True, "requiresAttribution": False},
    "OSM Building": {"license": "ODbL 1.0 (Share-Alike)", "attribution": "© OpenStreetMap contributors", "commercialOk": True, "requiresAttribution": True},
    "Overpass POIs": {"license": "ODbL 1.0 (Share-Alike)", "attribution": "© OpenStreetMap / Overpass", "commercialOk": True, "requiresAttribution": True},
    "Nominatim": {"license": "ODbL 1.0", "attribution": "© OpenStreetMap Nominatim", "commercialOk": True, "requiresAttribution": True},
    "Photon": {"license": "ODbL 1.0 / Komoot", "attribution": "Photon / © OpenStreetMap", "commercialOk": True, "requiresAttribution": True},
    "KartaView Calle": {"license": "CC BY-SA 4.0", "attribution": "KartaView Contributors", "commercialOk": True, "requiresAttribution": True},
    "Mapillary HD": {"license": "CC BY-SA 4.0", "attribution": "Mapillary Contributors", "commercialOk": True, "requiresAttribution": True},
    "Wikimedia / Web Fotos": {"license": "CC BY-SA / Public Ref", "attribution": "Wikimedia Commons", "commercialOk": True, "requiresAttribution": True},
    "Web Oficial JSON-LD": {"license": "Public Web B2B Facts", "attribution": "Sitio Web Corporativo", "commercialOk": True, "requiresAttribution": False},
    "Web Oficial": {"license": "Public Web B2B Facts", "attribution": "Sitio Web Corporativo", "commercialOk": True, "requiresAttribution": False},
    "RDAP Dominio": {"license": "ICANN Public RDAP", "attribution": "RDAP / DNS Público", "commercialOk": True, "requiresAttribution": False},
    "NJParcels Clerk/Tax": {"license": "NJ Tax Public Index", "attribution": "NJParcels Public Index", "commercialOk": True, "requiresAttribution": False},
    "Google Satellite Z20/Z21": {"license": "Google Maps Visual Terms (Sin redistribución cruda)", "attribution": "© Google Satellite", "commercialOk": False, "requiresAttribution": True},
    "Esri Wayback": {"license": "Esri Imagery Terms (Ref. Visual)", "attribution": "Esri / NJGIN 2020", "commercialOk": False, "requiresAttribution": True},
    "Gemini Google Search": {"license": "AI Search Grounding (Corroborar)", "attribution": "Google Gemini Search", "commercialOk": True, "requiresAttribution": False},
}


def build_license_matrix(sources, fetched_at=None):
    """[Bloque C - Punto 9] Construye matriz formal {source, license, attribution, commercialOk, fetchedAt}."""
    ts = int(fetched_at or time.time())
    iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ts))
    rows = []
    seen = set()
    for raw_s in (sources or []):
        s = str(raw_s or "").strip()
        if not s or s in seen:
            continue
        seen.add(s)
        meta = _SOURCE_LICENSE_MATRIX.get(s)
        if not meta and "KartaView" in s:
            meta = _SOURCE_LICENSE_MATRIX["KartaView Calle"]
        elif not meta and "Google" in s:
            meta = _SOURCE_LICENSE_MATRIX["Google Satellite Z20/Z21"]
        elif not meta and "LiDAR" in s:
            meta = _SOURCE_LICENSE_MATRIX["USGS 3DEP LiDAR 3D"]
        if not meta:
            meta = {"license": "Fuente Pública / Web Ref.", "attribution": s, "commercialOk": True, "requiresAttribution": False}
        rows.append({
            "source": s,
            "license": meta["license"],
            "attribution": meta["attribution"],
            "commercialOk": bool(meta.get("commercialOk", True)),
            "requiresAttribution": bool(meta.get("requiresAttribution", False)),
            "fetchedAt": ts,
            "fetchedAtIso": iso,
        })
    return rows


def triangulate_property_and_contacts(lat, lon, base_result, parcel_info, fetch_photos_fn=None, cache_dir=None, gemini_key=""):
    """
    Pipeline gratuito con Jerarquía Explícita de Autoridad (Bloque A):
    1) Oficial: MOD-IV Parcel (PAMS_PIN) + NJParcels Clerk/Tax + SEC EDGAR + US Census
    2) Catastro CAD/OSM + Sitio Web Oficial (JSON-LD/HTML/MX/RDAP)
    3) LLM Fallback: Gemini Google Search Grounding solo para huecos reales (sin sobrescribir fuentes oficiales)
    """
    pin_id = (parcel_info or {}).get("pamsPin") or ""
    mt_flag = "mt1" if base_result.get("multiTenantNeedsReview") else "mt0"
    bname_norm = re.sub(r"\W+", "", str(base_result.get("name") or "").lower())[:24]
    ckey = f"{pin_id or f'{round(float(lat), 4)}_{round(float(lon), 4)}'}_{mt_flag}_{bname_norm}_{'g1' if gemini_key else 'g0'}"
    now = time.time()
    with _INTEL_LOCK:
        if ckey in _LOOKUP_DEEP_CACHE:
            entry = _LOOKUP_DEEP_CACHE[ckey]
            if isinstance(entry, dict):
                ts = float(entry.get("_ts") or 0.0)
                is_neg_c = bool(entry.get("_neg"))
                cached_val = entry.get("payload") or {}
            else:
                ts, cached_val = entry
                is_neg_c = False
            lim = _TTL_NEG_LOOKUP_SEC if is_neg_c else _TTL_CONTACTS_SEC
            if (now - ts) < lim and isinstance(cached_val, dict):
                if is_neg_c:
                    _INTEL_METRICS["lookupNegativeHits"] += 1
                _INTEL_METRICS["lookupCacheHits"] += 1
                return dict(cached_val)

    disk_l = os.path.join(cache_dir, f"lookup_deep_{hashlib.md5(ckey.encode()).hexdigest()[:14]}.json") if cache_dir else None
    hit, payload, is_neg = _read_disk_cache(disk_l, _SCHEMA_VER_LOOKUP, _TTL_CONTACTS_SEC, neg_ttl_sec=_TTL_NEG_LOOKUP_SEC)
    if hit and isinstance(payload, dict):
        with _INTEL_LOCK:
            _LOOKUP_DEEP_CACHE[ckey] = {"_ts": now, "_neg": bool(is_neg), "payload": dict(payload)}
            if is_neg:
                _INTEL_METRICS["lookupNegativeHits"] += 1
            _INTEL_METRICS["lookupCacheHits"] += 1
        return dict(payload)

    def _q_census():
        allow, _ = _quota_and_cb_allow("census")
        if not allow:
            return {}
        try:
            u = f"https://geocoding.geo.census.gov/geocoder/geographies/coordinates?x={float(lon):.6f}&y={float(lat):.6f}&benchmark=Public_AR_Current&vintage=Current_Current&format=json"
            d = _http_get_json(u, timeout=4.5)
            _intel_record_call("census", ok=True)
            geos = (d.get("result") or {}).get("geographies") or {}
            tracts = geos.get("Census Tracts") or []
            canonical_addr = ""
            # Canonicalizar dirección oficial si hay dirección base o propLoc
            cand_line = (parcel_info or {}).get("propLoc") or base_result.get("address") or ""
            if cand_line and not _is_placeholder_val(cand_line):
                try:
                    one_line = f"{cand_line}, Somerset, NJ"
                    au = f"https://geocoding.geo.census.gov/geocoder/locations/onelineaddress?address={urllib.parse.quote(one_line)}&benchmark=Public_AR_Current&format=json"
                    ad = _http_get_json(au, timeout=3.8)
                    matches = ((ad.get("result") or {}).get("addressMatches")) or []
                    if matches:
                        canonical_addr = str(matches[0].get("matchedAddress") or "").split(",")[0].strip().title()
                except Exception:
                    pass
            return {"tract": tracts[0].get("NAME") if tracts else "", "canonicalAddress": canonical_addr}
        except Exception as exc:
            _intel_record_call("census", ok=False, err_msg=str(exc))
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
        cen = f_cen.result(timeout=5.5)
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
        "canonicalAddress": cen.get("canonicalAddress", ""),
        "address": "",
        "name": "",
        "zip": base_result.get("zip") or pho.get("postcode") or "08873",
        "ownerName": "",
        "operator": "",
        "primaryTenant": base_result.get("primaryTenant"),
        "multiTenantNeedsReview": bool(base_result.get("multiTenantNeedsReview")),
        "tenants": list(base_result.get("tenants") or []),
        "phone": "",
        "altPhone": "",
        "email": "",
        "website": "",
        "linkedinCompanyUrl": "",
        "decisionMakers": [],
        "emailProvider": "",
        "registrantOrg": "",
        "secCorporate": {},
        "buildingPhotos": kv_photos + clean_extra,
        "sources": [],
        "fieldProvenance": {},
        "conflictSources": [],
    }
    field_prov = out["fieldProvenance"]
    conflicts = out["conflictSources"]

    _now_iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    stage_attempts = []
    if base_result.get("name") or base_result.get("address"):
        stage_attempts.append({"source": "OSM Building", "url": _SOURCE_URLS["OSM Building"], "reason": "tags base", "at": _now_iso})
    stage_attempts.append({"source": "US Census", "url": _SOURCE_URLS["US Census"], "reason": "ok" if cen.get("canonicalAddress") else "sin_direccion_census", "at": _now_iso})
    stage_attempts.append({"source": "Photon", "url": _SOURCE_URLS["Photon"], "reason": "ok" if (pho.get("address") or pho.get("name")) else "sin_datos_photon", "at": _now_iso})

    # Paso 1: Datos base de OSM / Overpass / Nominatim / Signage conservando rango de procedencia
    base_fs = base_result.get("fieldSources") or {}
    for fk in ("address", "name", "phone", "email", "website", "operator", "ownerName"):
        bval = base_result.get(fk)
        if bval:
            bsrc = base_fs.get(fk) or "Overpass POIs"
            _apply_authoritative_field(out, field_prov, conflicts, fk, bval, bsrc, attempts=[{"source": bsrc, "url": _SOURCE_URLS.get(bsrc, ""), "reason": "valor_base", "at": _now_iso}])

    # Paso 2: Oficial MOD-IV + US Census (Máxima autoridad territorial)
    if parcel_info:
        stage_attempts.append({"source": "NJOGIS Catastro MOD-IV", "url": _SOURCE_URLS["NJOGIS Catastro MOD-IV"], "reason": "parcela_resuelta", "at": _now_iso})
        out["parcel"] = {
            "pamsPin": parcel_info.get("pamsPin", ""),
            "pclMun": parcel_info.get("pclMun", ""),
            "block": parcel_info.get("block", ""),
            "lot": parcel_info.get("lot", ""),
            "munName": parcel_info.get("munName", ""),
            "propLoc": parcel_info.get("propLoc", ""),
            "propClass": parcel_info.get("propClass", ""),
            "propClassLabel": parcel_info.get("propClassLabel", ""),
            "bldgDesc": parcel_info.get("bldgDesc", ""),
            "facName": parcel_info.get("facName", ""),
            "netValue": parcel_info.get("netValue"),
            "impValue": parcel_info.get("impValue"),
            "landValue": parcel_info.get("landValue"),
            "lastYrTax": parcel_info.get("lastYrTax"),
            "calcAcre": parcel_info.get("calcAcre"),
            "yrBuilt": parcel_info.get("yrBuilt"),
            "sqFt": parcel_info.get("sqFt"),
            "deedRef": parcel_info.get("deedRef", ""),
            "lastSale": parcel_info.get("lastSale", ""),
            "mailAddress": " ".join(x for x in [parcel_info.get("mailStreet"), parcel_info.get("mailCityState"), parcel_info.get("mailZip")] if x).strip(),
        }
        out["sources"].append("NJOGIS Catastro MOD-IV")
        if parcel_info.get("pamsPin"):
            _apply_authoritative_field(out, field_prov, conflicts, "pamsPin", parcel_info["pamsPin"], "NJOGIS Catastro MOD-IV", attempts=stage_attempts[-1:])
        if parcel_info.get("propLoc"):
            _apply_authoritative_field(out, field_prov, conflicts, "address", parcel_info["propLoc"].title(), "NJOGIS Catastro MOD-IV", attempts=stage_attempts[-1:])
        if parcel_info.get("ownerName"):
            _apply_authoritative_field(out, field_prov, conflicts, "ownerName", parcel_info["ownerName"], "NJOGIS Catastro MOD-IV", attempts=stage_attempts[-1:])
        if parcel_info.get("facName"):
            _apply_authoritative_field(out, field_prov, conflicts, "name", parcel_info["facName"].title(), "NJOGIS Catastro MOD-IV", attempts=stage_attempts[-1:])
    else:
        stage_attempts.append({"source": "NJOGIS Catastro MOD-IV", "url": _SOURCE_URLS["NJOGIS Catastro MOD-IV"], "reason": "sin_parcela_en_coordenada", "at": _now_iso})

    if cen.get("canonicalAddress"):
        _apply_authoritative_field(out, field_prov, conflicts, "address", cen["canonicalAddress"], "US Census")
        out["sources"].append("US Census")
    if pho.get("address"):
        _apply_authoritative_field(out, field_prov, conflicts, "address", pho["address"], "Photon")
    if pho.get("name"):
        _apply_authoritative_field(out, field_prov, conflicts, "name", pho["name"], "Photon")
    if extra_photos:
        out["sources"].append("Wikimedia / Web Fotos")

    # Paso 3A: Cascada gratuita Website (OSM -> Wikidata P856) + Deterministas (NJParcels + SEC EDGAR + Web Scrape + RDAP)
    nj_mun = ""
    nj_blk = ""
    nj_lot = ""
    if parcel_info:
        nj_mun = parcel_info.get("pclMun") or (parcel_info.get("pamsPin", "").split("_")[0] if "_" in parcel_info.get("pamsPin", "") else "")
        nj_blk = parcel_info.get("block") or ""
        nj_lot = parcel_info.get("lot") or ""

    wd_r = {}
    wd_brand_website_only = False
    if not out["multiTenantNeedsReview"]:
        wd_r = _wikidata_enrich(
            out["operator"] or out["name"] or base_result.get("name", ""),
            city=base_result.get("city", "Somerset"),
            state=base_result.get("state", "NJ"),
            cache_dir=cache_dir,
        )
        if wd_r:
            out["sources"].append("Wikidata")
            wd_url = f"https://www.wikidata.org/wiki/{wd_r.get('qid','')}" if wd_r.get("qid") else _SOURCE_URLS["Wikidata"]
            wd_is_brand = (wd_r.get("scope") == "brand")
            wd_reason = "wikidata_brand_p856" if wd_is_brand else "wikidata_exact_p856"
            if wd_r.get("website") and not out["website"]:
                _apply_authoritative_field(out, field_prov, conflicts, "website", wd_r["website"], "Wikidata", attempts=[{"source": "Wikidata", "url": wd_url, "reason": wd_reason, "at": _now_iso}])
                if wd_is_brand:
                    out["websiteScope"] = "brand"
                    wd_brand_website_only = True
            if wd_r.get("owner") and not wd_is_brand:
                _apply_authoritative_field(out, field_prov, conflicts, "ownerName", wd_r["owner"], "Wikidata", attempts=[{"source": "Wikidata", "url": wd_url, "reason": "p127_owner", "at": _now_iso}])
    wd_att_reason = ("wikidata_brand_p856" if wd_r.get("scope") == "brand" else "wikidata_exact_p856") if (wd_r.get("website") or wd_r.get("qid")) else ("multi_inquilino_omitido" if out["multiTenantNeedsReview"] else "sin_match_wikidata")
    stage_attempts.append({"source": "Wikidata", "url": f"https://www.wikidata.org/wiki/{wd_r.get('qid','')}" if wd_r.get("qid") else _SOURCE_URLS["Wikidata"], "reason": wd_att_reason, "at": _now_iso})

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        f_w = pool.submit(_scrape_website_deep, out["website"], cache_dir) if out["website"] else None
        f_d = pool.submit(_dns_and_rdap_enrich, out["website"]) if out["website"] else None
        f_s = pool.submit(_sec_edgar_lookup, out["ownerName"] or out["operator"] or out["name"])
        f_nj = pool.submit(fetch_njparcels_enrichment, nj_mun, nj_blk, nj_lot, cache_dir) if (nj_mun and nj_blk and nj_lot) else None
        try:
            web = f_w.result(timeout=9.0) if f_w else {}
        except Exception:
            web = {}
        try:
            dns_r = f_d.result(timeout=5.0) if f_d else {}
        except Exception:
            dns_r = {}
        try:
            sec_r = f_s.result(timeout=5.5)
        except Exception:
            sec_r = {}
        try:
            nj_ext = f_nj.result(timeout=5.5) if f_nj else {}
        except Exception:
            nj_ext = {}

    if nj_ext and out.get("parcel") is not None:
        for k, v in nj_ext.items():
            if v and not out["parcel"].get(k):
                out["parcel"][k] = v
        out["sources"].append("NJParcels Clerk/Tax")

    if web:
        # Si website provino solo de marca Wikidata, no promover teléfono/empresa corporativa genérica como sucursal verificada
        if not wd_brand_website_only:
            w_src = "Web Oficial JSON-LD" if (web.get("company") or any(d.get("source") == "Web JSON-LD" for d in (web.get("decisionMakers") or []))) else "Web Oficial"
            if web.get("email"):
                _apply_authoritative_field(out, field_prov, conflicts, "email", web["email"], w_src)
            if web.get("phone"):
                _apply_authoritative_field(out, field_prov, conflicts, "phone", web["phone"], w_src)
            if web.get("owner"):
                _apply_authoritative_field(out, field_prov, conflicts, "ownerName", web["owner"], w_src)
            if web.get("company"):
                _apply_authoritative_field(out, field_prov, conflicts, "operator", web["company"], w_src)
            if web.get("linkedinCompanyUrl") and not out["linkedinCompanyUrl"]:
                out["linkedinCompanyUrl"] = web["linkedinCompanyUrl"]
            for dm in web.get("decisionMakers") or []:
                if not any(d.get("name", "").lower() == dm["name"].lower() for d in out["decisionMakers"]):
                    out["decisionMakers"].append(dm)
            for img_k in ("ogImage", "logoUrl"):
                iu = web.get(img_k)
                if iu and not any(p.get("url") == iu for p in out["buildingPhotos"]):
                    out["buildingPhotos"].append({"url": iu, "source": "Web Oficial", "title": out["name"] or "Fachada / Logo"})
            out["sources"].append(w_src)
        else:
            stage_attempts.append({"source": "Web Oficial", "url": out.get("website") or _SOURCE_URLS["Web Oficial"], "reason": "sitio_marca_sin_sucursal_confirmada", "at": _now_iso})

    if dns_r:
        out["emailProvider"] = dns_r.get("emailProvider", "")
        out["registrantOrg"] = dns_r.get("registrantOrg", "")
        if out["registrantOrg"]:
            _apply_authoritative_field(out, field_prov, conflicts, "ownerName", out["registrantOrg"], "RDAP Dominio")
            out["sources"].append("RDAP Dominio")

    if sec_r:
        out["secCorporate"] = sec_r
        if sec_r.get("corporateLegalName"):
            _apply_authoritative_field(out, field_prov, conflicts, "ownerName", sec_r["corporateLegalName"], "SEC EDGAR")
        if sec_r.get("corporatePhone"):
            _apply_authoritative_field(out, field_prov, conflicts, "phone", sec_r["corporatePhone"], "SEC EDGAR")
        out["sources"].append("SEC EDGAR")

    # Paso 3B: Gemini Google Search Grounding (SOLO para huecos restantes, nunca sobrescribe fuentes oficiales)
    need_grounding = bool(_split_api_keys(gemini_key)) and not (out["website"] and out["ownerName"] and out["phone"])
    if need_grounding:
        prev_web = out["website"]
        g_res = gemini_google_search_grounding(
            out["name"] or base_result.get("name", ""),
            out["address"] or base_result.get("address", ""),
            base_result.get("city", "Somerset"),
            base_result.get("state", "NJ"),
            parcel_info=out.get("parcel") or parcel_info,
            gemini_key=gemini_key,
            cache_dir=cache_dir,
        )
        if g_res:
            if g_res.get("owner"):
                _apply_authoritative_field(out, field_prov, conflicts, "ownerName", g_res["owner"], "Gemini Google Search")
            if g_res.get("operator"):
                _apply_authoritative_field(out, field_prov, conflicts, "operator", g_res["operator"], "Gemini Google Search")
            if g_res.get("phone"):
                _apply_authoritative_field(out, field_prov, conflicts, "phone", g_res["phone"], "Gemini Google Search")
            if g_res.get("email"):
                _apply_authoritative_field(out, field_prov, conflicts, "email", g_res["email"], "Gemini Google Search")
            if g_res.get("website"):
                _apply_authoritative_field(out, field_prov, conflicts, "website", g_res["website"], "Gemini Google Search")
            if g_res.get("linkedinCompanyUrl") and not out["linkedinCompanyUrl"]:
                out["linkedinCompanyUrl"] = g_res["linkedinCompanyUrl"]
            for dm in g_res.get("decisionMakers") or []:
                if not any(d.get("name", "").lower() == dm["name"].lower() for d in out["decisionMakers"]):
                    out["decisionMakers"].append(dm)
            out["sources"].append("Gemini Google Search")

            # Si Gemini descubrió un website oficial que no teníamos en Etapa 3A, validarlo directo en vivo
            if not prev_web and out["website"]:
                try:
                    w2 = _scrape_website_deep(out["website"], cache_dir)
                    d2 = _dns_and_rdap_enrich(out["website"])
                    if w2.get("email"):
                        _apply_authoritative_field(out, field_prov, conflicts, "email", w2["email"], "Web Oficial")
                    if w2.get("phone"):
                        _apply_authoritative_field(out, field_prov, conflicts, "phone", w2["phone"], "Web Oficial")
                    if w2.get("company"):
                        _apply_authoritative_field(out, field_prov, conflicts, "operator", w2["company"], "Web Oficial")
                    for dm in w2.get("decisionMakers") or []:
                        if not any(d.get("name", "").lower() == dm["name"].lower() for d in out["decisionMakers"]):
                            out["decisionMakers"].append(dm)
                    if d2.get("emailProvider") and not out["emailProvider"]:
                        out["emailProvider"] = d2["emailProvider"]
                    if d2.get("registrantOrg"):
                        _apply_authoritative_field(out, field_prov, conflicts, "ownerName", d2["registrantOrg"], "RDAP Dominio")
                except Exception:
                    pass

    stage_attempts.append({"source": "Web Oficial", "url": out.get("website") or _SOURCE_URLS["Web Oficial"], "reason": "ok" if web else ("sin_website_para_scrape" if not out.get("website") else "sin_datos_scrape"), "at": _now_iso})
    stage_attempts.append({"source": "RDAP Dominio", "url": _SOURCE_URLS["RDAP Dominio"], "reason": "ok" if dns_r else ("sin_website" if not out.get("website") else "sin_rdap"), "at": _now_iso})
    stage_attempts.append({"source": "SEC EDGAR", "url": _SOURCE_URLS["SEC EDGAR"], "reason": "ok" if sec_r else "sin_match_edgar", "at": _now_iso})
    stage_attempts.append({"source": "NJParcels Clerk/Tax", "url": _SOURCE_URLS["NJParcels Clerk/Tax"], "reason": "ok" if nj_ext else "sin_datos_njparcels", "at": _now_iso})
    if need_grounding:
        stage_attempts.append({"source": "Gemini Google Search", "url": _SOURCE_URLS["Gemini Google Search"], "reason": "ok" if (locals().get("g_res")) else "sin_resultado_o_cooldown", "at": _now_iso})
    else:
        stage_attempts.append({"source": "Gemini Google Search", "url": _SOURCE_URLS["Gemini Google Search"], "reason": "no_requerido_o_sin_key", "at": _now_iso})

    # Garantizar contrato completo de fieldProvenance para TODOS los campos (incluyendo no encontrados tras N fuentes)
    for req_f in ("pamsPin", "address", "phone", "email", "website", "ownerName", "operator", "decisionMakers"):
        if req_f == "pamsPin" and not out.get("pamsPin") and (out.get("parcel") or {}).get("pamsPin"):
            p_pin_v = (out.get("parcel") or {}).get("pamsPin", "")
            field_prov["pamsPin"] = {
                "value": p_pin_v,
                "source": "NJOGIS Catastro MOD-IV",
                "url": _SOURCE_URLS["NJOGIS Catastro MOD-IV"],
                "fetchedAtIso": _now_iso,
                "license": _source_license_for("NJOGIS Catastro MOD-IV"),
                "authorityRank": 100,
                "rank": 100,
                "status": "verified",
                "allSources": ["NJOGIS Catastro MOD-IV"],
                "attempts": [a for a in stage_attempts if "NJOGIS" in a["source"]] or list(stage_attempts[-2:]),
            }
        elif req_f == "decisionMakers" and out.get("decisionMakers"):
            dm0 = out["decisionMakers"][0]
            dm_src = dm0.get("source") or "Web Oficial JSON-LD"
            field_prov["decisionMakers"] = {
                "value": f"{len(out['decisionMakers'])} contacto(s): {dm0.get('name', '')}",
                "source": dm_src,
                "url": out.get("website") or _SOURCE_URLS.get(dm_src, ""),
                "fetchedAtIso": _now_iso,
                "license": _source_license_for(dm_src),
                "authorityRank": _AUTHORITY_RANK.get(dm_src, 55),
                "rank": _AUTHORITY_RANK.get(dm_src, 55),
                "status": "review_llm" if "gemini" in str(dm_src).lower() else "suggested",
                "allSources": [dm_src],
                "attempts": list(stage_attempts[-8:]),
            }
        elif req_f not in field_prov or not str(field_prov[req_f].get("value") or "").strip():
            # Campo no resuelto tras N fuentes: registrar último motivo y lista completa de attempts
            atts_for_field = list(stage_attempts[-8:])
            last_reason = atts_for_field[-1]["reason"] if atts_for_field else "sin_fuentes"
            field_prov[req_f] = {
                "value": "",
                "source": "",
                "url": "",
                "fetchedAtIso": _now_iso,
                "license": "",
                "authorityRank": 0,
                "rank": 0,
                "status": "not_found_after_sources",
                "lastReason": f"No encontrado tras {len(atts_for_field)} fuentes ({last_reason})",
                "allSources": [],
                "attempts": atts_for_field,
            }
        else:
            fp_cur = field_prov[req_f]
            cur_atts = list(fp_cur.get("attempts") or [])
            for sa in stage_attempts:
                if not any(ca.get("source") == sa.get("source") for ca in cur_atts):
                    cur_atts.append(sa)
            fp_cur["attempts"] = cur_atts[-10:]
            fp_cur.setdefault("fetchedAtIso", _now_iso)
            fp_cur.setdefault("authorityRank", int(fp_cur.get("rank") or 30))
            fp_cur.setdefault("license", _source_license_for(fp_cur.get("source")))
            fp_cur.setdefault("url", _SOURCE_URLS.get(fp_cur.get("source"), ""))

    out["decisionMakers"] = out["decisionMakers"][:6]
    out["buildingPhotos"] = out["buildingPhotos"][:6]
    out["conflictSources"] = conflicts[:8]
    out["sources"] = list(dict.fromkeys(out["sources"]))
    out["contactVerification"] = verify_contact_evidence(out, field_prov)
    out["licenseMatrix"] = build_license_matrix(out["sources"], fetched_at=int(time.time()))
    out["decisionMakers"] = out["decisionMakers"][:6]

    is_empty_contact = not (out.get("phone") or out.get("email") or out.get("website") or out.get("ownerName") or out.get("operator"))
    _write_disk_cache(disk_l, _SCHEMA_VER_LOOKUP, out, is_neg=is_empty_contact)
    with _INTEL_LOCK:
        _LOOKUP_DEEP_CACHE[ckey] = {"_ts": time.time(), "_neg": is_empty_contact, "payload": dict(out)}
        if len(_LOOKUP_DEEP_CACHE) > 256:
            _LOOKUP_DEEP_CACHE.pop(next(iter(_LOOKUP_DEEP_CACHE)), None)
    return out
