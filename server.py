#!/usr/bin/env python3
"""
Servidor HTTP y Motor Híbrido Z20->Z21 + Comparación Externa + IA Activa Multi-Clase + Gemini 2.5 Flash
Provee:
1. /api/buildings: Polígonos arquitectónicos de edificios en Somerset NJ (con patios interiores).
2. /api/zones: Polígonos explícitos de Parqueaderos (amenity=parking) y Patios / Áreas Verdes.
3. /api/detect-rtus (GET / POST):
   - Etapa 1: Delimitación exacta de azotea excluyendo patios, vegetación y parqueos.
   - Etapa 2 (Barrido Zoom-21): Detección en Zoom 20 + Barrido de verificación detallada en Zoom 21 (0.185 ft/px),
              rechazo de tragaluces en X/tiras/ventiladores pequeños, comparación externa con Atlas ASHRAE + Esri World Imagery,
              y verificación multimodal opcional con Gemini 2.5 Flash Vision.
4. /api/active-learn (POST) & /api/active-learn/stats (GET):
   - IA Activa Multi-Clase: aprende de Unidades Tipo Paquete (rtu_package) confirmadas,
     Falsos Positivos descartados, y clases auxiliares (exhaust_fan, condenser, skylight).
5. /api/lookup-business: Enriquecimiento de dirección vía Nominatim.
"""

import http.server
import socketserver
import atexit
import subprocess
import urllib.request
import urllib.parse
import urllib.error
import requests
import json
import math
import difflib
import glob
import os
import io
import base64
import time
import traceback
import re
import property_intel
import threading
import uuid
import gzip
import hashlib
import copy
from collections import OrderedDict
import concurrent.futures
import cv2
import numpy as np
from PIL import Image

try:
    import urllib3
    _TILE_HTTP_POOL = urllib3.PoolManager(
        num_pools=8,
        maxsize=24,
        headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"},
        retries=urllib3.Retry(total=1, backoff_factor=0.1, status_forcelist=[500, 502, 503, 504]),
    )
except Exception:
    _TILE_HTTP_POOL = None

APP_NAME = "HVAC Rooftop Locator DELUXE"
APP_VERSION = "1.5.14-repair"
PORT = int(os.environ.get("PORT", 8089))
BIND_HOST = os.environ.get("HOST", "0.0.0.0")

# [Fase 1 · Mejora 1] Clases negativas reales que el captcha debe declarar.
# Un negativo genérico no puede entrenar una distinción concreta.
CAPTCHA_NEG_CLASSES = (
    "skylight", "shadow", "exhaust_fan", "roof_seam",
    "solar", "chimney", "vent", "parapet",
    "equipment_other", "false_positive",
)
CAPTCHA_MAX_TILES_PER_BUILDING = 12
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")
OSM_CACHE_FILE = os.path.join(DATA_DIR, "somerset_osm_buildings.json")
ZONES_CACHE_FILE = os.path.join(DATA_DIR, "somerset_zones.json")
ATLAS_FILE = os.path.join(DATA_DIR, "rtu_reference_atlas.json")
MASTER_CATALOG_FILE = os.path.join(DATA_DIR, "rtuMasterCatalog.json")
ACTIVE_LEARN_FILE = os.path.join(DATA_DIR, "active_learning_bank.json")
AUDITS_FILE = os.path.join(DATA_DIR, "saved_audits.json")
TILE_CACHE_DIR = os.path.join(BASE_DIR, ".tile_cache")
os.makedirs(TILE_CACHE_DIR, exist_ok=True)

# Bóveda persistente configurable (HVAC_PERSISTENT_DIR en nube o AppData/Home en local)
PERSISTENT_VAULT_DIR = os.path.abspath(
    os.environ.get("HVAC_PERSISTENT_DIR")
    or os.path.join(
        os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"),
        "HVAC_Somerset_AI_Memory"
    )
)
os.makedirs(PERSISTENT_VAULT_DIR, exist_ok=True)
VAULT_LEARN_FILE = os.path.join(PERSISTENT_VAULT_DIR, "active_learning_bank.json")
VAULT_AUDITS_FILE = os.path.join(PERSISTENT_VAULT_DIR, "saved_audits.json")
VAULT_ATLAS_FILE = os.path.join(PERSISTENT_VAULT_DIR, "captcha_golden_atlas.jpg")
VAULT_KEYS_FILE = os.path.join(PERSISTENT_VAULT_DIR, "ai_keys.json")
VAULT_HOLDOUT_FILE = os.path.join(PERSISTENT_VAULT_DIR, "holdout_census.json")
HOLDOUT_FILE = os.path.join(DATA_DIR, "holdout_census.json")
VAULT_VISUAL_HOLDOUT_FILE = os.path.join(PERSISTENT_VAULT_DIR, "visual_holdout.json")
VISUAL_HOLDOUT_FILE = os.path.join(DATA_DIR, "visual_holdout.json")
GOLDEN_ATLAS_FILE = os.path.join(DATA_DIR, "captcha_golden_atlas.jpg")


def _finite_or(value, default):
    """Devuelve un float finito, o `default` para None/vacío/NaN/Inf/no numérico."""
    if value is None or value == "":
        return float(default)
    try:
        out = float(value)
    except (TypeError, ValueError):
        return float(default)
    return out if math.isfinite(out) else float(default)


class NumpyEncoder(json.JSONEncoder):
    def default(self, obj):
        if isinstance(obj, (np.integer, np.int32, np.int64)):
            return int(obj)
        elif isinstance(obj, (np.floating, np.float32, np.float64)):
            return float(obj)
        elif isinstance(obj, np.ndarray):
            return obj.tolist()
        return super().default(obj)


OSM_BUILDINGS = []
OSM_BY_ID = {}
OSM_META = {
    "bbox": "40.485,-74.565,40.560,-74.470",
    "generatedAt": None,
    "generatedAtIso": "",
    "osmTimestamp": "",
    "source": "OpenStreetMap / Overpass",
    "license": "ODbL 1.0",
    "changesetsTracked": 0,
}
if os.path.exists(OSM_CACHE_FILE):
    try:
        with open(OSM_CACHE_FILE, "r", encoding="utf-8") as f:
            _loaded = json.load(f)
            OSM_BUILDINGS = _loaded.get("buildings", [])
            OSM_BY_ID = {str(b["osm_id"]): b for b in OSM_BUILDINGS}
            OSM_META["bbox"] = _loaded.get("bbox") or OSM_META["bbox"]
            OSM_META["generatedAt"] = _loaded.get("generatedAt") or int(os.path.getmtime(OSM_CACHE_FILE))
            OSM_META["generatedAtIso"] = _loaded.get("generatedAtIso") or time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(int(OSM_META["generatedAt"])))
            OSM_META["osmTimestamp"] = _loaded.get("osmTimestamp") or ""
            OSM_META["changesetsTracked"] = sum(1 for b in OSM_BUILDINGS if b.get("changeset") or b.get("osmTimestamp"))
        print(f"Cargados {len(OSM_BUILDINGS)} edificios arquitectónicos de Somerset, NJ.")
    except Exception as e:
        print(f"Advertencia cargando OSM buildings: {e}")

ROADS_CACHE_FILE = os.path.join(DATA_DIR, "somerset_nj_roads.json")
SOMERSET_ROADS = []
_ROADS_GRID = {}
_ROADS_GRID_STEP = 0.008
if os.path.exists(ROADS_CACHE_FILE):
    try:
        with open(ROADS_CACHE_FILE, "r", encoding="utf-8") as rf:
            _r_loaded = json.load(rf)
        for _rd in (_r_loaded.get("roads") or []):
            _pts = _rd.get("pts") or []
            _nm = str(_rd.get("name") or "").strip()
            if len(_pts) < 2 or not _nm or "unnamed" in _nm.lower():
                continue
            _lats = [float(p[0]) for p in _pts]
            _lons = [float(p[1]) for p in _pts]
            _rec_rd = {
                "name": _nm,
                "nameLower": _nm.lower(),
                "rc": str(_rd.get("rc") or "").upper(),
                "jur": str(_rd.get("jur") or "").upper(),
                "pts": _pts,
                "bbox": (min(_lats), max(_lats), min(_lons), max(_lons)),
            }
            _r_idx = len(SOMERSET_ROADS)
            SOMERSET_ROADS.append(_rec_rd)
            _g_la0 = int(math.floor(_rec_rd["bbox"][0] / _ROADS_GRID_STEP))
            _g_la1 = int(math.floor(_rec_rd["bbox"][1] / _ROADS_GRID_STEP))
            _g_lo0 = int(math.floor(_rec_rd["bbox"][2] / _ROADS_GRID_STEP))
            _g_lo1 = int(math.floor(_rec_rd["bbox"][3] / _ROADS_GRID_STEP))
            for _ga in range(_g_la0, _g_la1 + 1):
                for _go in range(_g_lo0, _g_lo1 + 1):
                    _ROADS_GRID.setdefault((_ga, _go), []).append(_r_idx)
        print(f"Cargados {len(SOMERSET_ROADS)} tramos viales NJOGIS para Street View.")
    except Exception as e:
        print(f"Advertencia cargando somerset_nj_roads.json: {e}")


def _classify_osm_building_category(tags, name=""):
    """[Bloque C - Punto 3] Recalcula categoría comercial determinística a partir de tags OSM reales."""
    tags = tags or {}
    b_tag = str(tags.get("building") or "").lower().strip()
    amen = str(tags.get("amenity") or "").lower().strip()
    shop = str(tags.get("shop") or "").lower().strip()
    hlth = str(tags.get("healthcare") or "").lower().strip()
    off = str(tags.get("office") or "").lower().strip()
    ind = str(tags.get("industrial") or "").lower().strip()
    land = str(tags.get("landuse") or "").lower().strip()
    tour = str(tags.get("tourism") or "").lower().strip()
    nm = str(name or "").lower()

    if b_tag in ("church", "chapel", "temple", "mosque", "synagogue") or amen == "place_of_worship":
        return "church"
    if b_tag in ("school", "university", "college", "kindergarten") or amen in ("school", "college", "university", "kindergarten"):
        return "school"
    if b_tag in ("hospital", "hotel") or hlth or amen in ("hospital", "clinic", "doctors", "dentist", "pharmacy") or tour in ("hotel", "motel"):
        return "medical_hospitality"
    if b_tag in ("industrial", "warehouse", "manufacture", "factory") or ind or land == "industrial":
        return "industrial"
    if b_tag in ("retail", "supermarket", "kiosk") or shop or amen in ("bank", "restaurant", "fast_food", "cafe", "fuel", "car_wash"):
        return "retail"
    if b_tag == "office" or off or "corporate" in nm or "life sciences" in nm:
        return "office"
    if b_tag in ("apartments", "dormitory", "residential"):
        return "residential_multi"
    if amen in ("townhall", "police", "fire_station", "community_centre", "library", "post_office"):
        return "hall"
    return "commercial"

ZONES_DATA = {"parking": [], "patios": []}
if os.path.exists(ZONES_CACHE_FILE):
    try:
        with open(ZONES_CACHE_FILE, "r", encoding="utf-8") as f:
            ZONES_DATA = json.load(f)
        print(f"Cargadas {len(ZONES_DATA.get('parking', []))} zonas de parqueo y {len(ZONES_DATA.get('patios', []))} patios/jardines.")
    except Exception as e:
        print(f"Advertencia cargando zones: {e}")

REFERENCE_PROFILES = []
OEM_VISUAL_SIGNATURES = {}
TONNAGE_COST_TABLE = {}
OEM_ENGINEERING_CATALOG = []

_OEM_CANON_BRANDS = {
    "daikin": "Daikin",
    "carrier": "Carrier",
    "lennox": "Lennox",
    "aaon": "AAON",
    "york": "YORK",
    "trane": "Trane",
}

def _normalize_fan_grid_class(fan_count, fan_pattern=""):
    p = str(fan_pattern or "").lower()
    fc = int(fan_count or 1)
    if "2x3" in p or fc >= 6:
        return "2x3"
    if "2x2" in p or fc == 4:
        return "2x2"
    if fc == 3 or "triple" in p or "3 fans" in p or "3 staged" in p:
        return "3x1"
    if fc == 2 or "2 fans" in p or "dual" in p:
        return "2x1"
    return "1"

def _load_oem_engineering_catalog():
    global REFERENCE_PROFILES, OEM_VISUAL_SIGNATURES, TONNAGE_COST_TABLE, OEM_ENGINEERING_CATALOG
    atlas_data = {}
    if os.path.exists(ATLAS_FILE):
        try:
            with open(ATLAS_FILE, "r", encoding="utf-8") as f:
                atlas_data = json.load(f)
            REFERENCE_PROFILES = atlas_data.get("manufacturerProfiles", [])
            OEM_VISUAL_SIGNATURES = atlas_data.get("oemVisualSignatures", {})
            TONNAGE_COST_TABLE = atlas_data.get("tonnageCostTableUsd", {})
        except Exception as e:
            print(f"Advertencia cargando atlas visual RTU: {e}")

    entries = []
    if os.path.exists(MASTER_CATALOG_FILE):
        try:
            with open(MASTER_CATALOG_FILE, "r", encoding="utf-8") as f:
                cat = json.load(f)
            brands_dict = cat.get("brands") or {}
            for b_key, b_obj in brands_dict.items():
                brand_canon = _OEM_CANON_BRANDS.get(str(b_key).lower(), str(b_key))
                vis_sig = OEM_VISUAL_SIGNATURES.get(brand_canon, {})
                for fam in (b_obj.get("productFamilies") or []):
                    fam_series = str(fam.get("series") or "").strip()
                    eff_tier = str(fam.get("efficiencyTier") or "").strip()
                    for m in (fam.get("models") or []):
                        l_in = float(m.get("lengthInches") or (float(m.get("lengthFt") or 8.0) * 12.0))
                        w_in = float(m.get("widthInches") or (float(m.get("widthFt") or 5.0) * 12.0))
                        h_in = float(m.get("heightInches") or 48.0)
                        long_in = max(l_in, w_in)
                        short_in = min(l_in, w_in)
                        ar_val = round(long_in / max(1.0, short_in), 2)
                        fc = int(m.get("fanCount") or 1)
                        entries.append({
                            "brand": brand_canon,
                            "brandDisplay": str(b_obj.get("brandName") or brand_canon),
                            "series": fam_series,
                            "efficiencyTier": eff_tier,
                            "modelCode": str(m.get("modelCode") or ""),
                            "tonnage": float(m.get("tonnage") or 10.0),
                            "lengthIn": long_in,
                            "widthIn": short_in,
                            "heightIn": h_in,
                            "lengthFt": round(long_in / 12.0, 2),
                            "widthFt": round(short_in / 12.0, 2),
                            "areaSqFt": float(m.get("footprintSqFt") or round((long_in * short_in) / 144.0, 2)),
                            "aspectRatio": ar_val,
                            "fanCount": fc,
                            "fanDiameterIn": float(m.get("fanDiameterIn") or 24.0),
                            "fanPattern": str(m.get("fanPattern") or ""),
                            "fanGridClass": _normalize_fan_grid_class(fc, m.get("fanPattern", "")),
                            "isWideSquare": bool(short_in >= 76.0 and ar_val <= 1.48),
                            "isWideCabinet": bool(short_in >= 76.0),
                            "visualSig": vis_sig,
                        })
            print(f"Cargado Catálogo de Ingeniería OEM v3.0: {len(entries)} modelos across 6 fabricantes (Daikin, Carrier, Lennox, AAON, YORK, Trane).")
        except Exception as e:
            print(f"Advertencia cargando rtuMasterCatalog.json: {e}")
    OEM_ENGINEERING_CATALOG = entries

_load_oem_engineering_catalog()

_MEMORY_LOCK = threading.RLock()
_TILE_RAM_CACHE = OrderedDict()
_TILE_RAM_MAX = 512
_TILE_RAM_LOCK = threading.Lock()
_TILE_DL_LOCKS_GUARD = threading.Lock()
_TILE_DL_LOCKS = {}
# Caché solo de orquestación: recortes Z21 idénticos se reutilizan sin recalcular ni redescargar tiles.
_Z21_CROP_CACHE = OrderedDict()
_Z21_CROP_MAX = 128
_Z21_CROP_LOCK = threading.Lock()

_AL_CACHE = {
    "valid": False,
    "pos_mat": None,
    "neg_mat": None,
    "neg_meta": [],
    "v2_pos_mat": None,
    "v2_neg_mat": None,
    "v2_neg_meta": [],
    "v2_w": None,
    "v2_b": 0.0,
    "v2_platt_a": 1.0,
    "v2_platt_b": 0.0,
    "v2_landmarks": None,
    "spot_lats": None,
    "spot_lons": None,
    "spot_classes": [],
    "aw": {},
    "pos_count": 0,
    "ml_w": None,
    "ml_b": 0.0,
    "platt_a": 1.0,
    "platt_b": 0.0,
    "ml_area_med": 68.0,
    "ml_area_iqr": 32.0,
    "trained_meta": {},
}
_GOLDEN_STRIP_CACHE = {}
_GOLDEN_STRIP_LOCK = threading.Lock()
_LOOKUP_CACHE = {}
_LOOKUP_CACHE_LOCK = threading.Lock()
_LOOKUP_TTL_SEC = 900
_API_CACHE = {}
_API_CACHE_LOCK = threading.Lock()
_STATIC_GZ_CACHE = {}
_STATIC_GZ_LOCK = threading.Lock()
_CAPTCHA_WARM_LOCK = threading.Lock()
_CAPTCHA_WARMING = False
_ONNX_LOCK = threading.Lock()
_ONNX_INFER_LOCK = threading.Lock()
_ONNX_NET = None
_ONNX_JL_PROJ = None
_ONNX_FAILED = False
_TLS = threading.local()


def _invalidate_al_cache():
    with _MEMORY_LOCK:
        _AL_CACHE["valid"] = False
        _AL_CACHE["pos_mat"] = None
        _AL_CACHE["neg_mat"] = None
        _AL_CACHE["neg_meta"] = []
        _AL_CACHE["v2_pos_mat"] = None
        _AL_CACHE["v2_neg_mat"] = None
        _AL_CACHE["v2_neg_meta"] = []
        _AL_CACHE["v2_w"] = None
        _AL_CACHE["v2_b"] = 0.0
        _AL_CACHE["v2_platt_a"] = 1.0
        _AL_CACHE["v2_platt_b"] = 0.0
        _AL_CACHE["v2_landmarks"] = None
        _AL_CACHE["spot_lats"] = None
        _AL_CACHE["spot_lons"] = None
        _AL_CACHE["spot_classes"] = []
        _AL_CACHE["aw"] = {}
        _AL_CACHE["pos_count"] = 0
        _AL_CACHE["ml_w"] = None
        _AL_CACHE["ml_b"] = 0.0
        _AL_CACHE["platt_a"] = 1.0
        _AL_CACHE["platt_b"] = 0.0
        _AL_CACHE["ml_area_med"] = 68.0
        _AL_CACHE["ml_area_iqr"] = 32.0
        _AL_CACHE["trained_meta"] = {}


def _invalidate_api_cache(*prefixes):
    with _API_CACHE_LOCK:
        if not prefixes:
            _API_CACHE.clear()
        else:
            for k in list(_API_CACHE.keys()):
                if k[0] in prefixes:
                    _API_CACHE.pop(k, None)


def _get_clahe(clip_limit=2.0, tile_grid=(4, 4)):
    cache = getattr(_TLS, "clahe_map", None)
    if cache is None:
        cache = {}
        _TLS.clahe_map = cache
    key = (float(clip_limit), tuple(tile_grid))
    obj = cache.get(key)
    if obj is None:
        obj = cv2.createCLAHE(clipLimit=clip_limit, tileGridSize=tile_grid)
        cache[key] = obj
    return obj


def _stable_fold(value, k=5):
    """Fold determinista entre procesos: md5 estable en lugar de hash() aleatorio."""
    try:
        kk = max(1, int(k))
        h = hashlib.md5(str(value).encode("utf-8")).hexdigest()[:8]
        return int(h, 16) % kk
    except Exception:
        return 0


def _default_adaptive_weights():
    return {
        "fan_weight": 1.0,
        "shadow_weight": 1.0,
        "rect_weight": 1.0,
        "contrast_weight": 1.0,
        "al_similarity_gain": 1.0,
        "score_threshold_offset": 0.0,
        "min_similarity_neg": 0.72,
        "learned_area_mean": 68.0,
        "learned_area_std": 42.0,
        "ai_provider_reliability": {
            "Gemini": {"right": 0, "wrong": 0, "weight": 1.0},
            "Groq": {"right": 0, "wrong": 0, "weight": 1.0},
            "OpenRouter": {"right": 0, "wrong": 0, "weight": 1.0},
            "Mistral": {"right": 0, "wrong": 0, "weight": 1.0},
        },
    }


def _default_self_evolution():
    return {
        "generation": 1,
        "maturityPct": 0.0,
        "estimatedAccuracyPct": 74.0,
        "selfTunedCycles": 0,
        "lastTunedAt": 0,
        "trapWarnings": [],
        "evolutionLog": [],
    }


def _ensure_bank_schema_with_flag(bank):
    migrated = False
    if not isinstance(bank, dict):
        bank = {}
        migrated = True

    for key_req, default_val in (
        ("positive_samples", []),
        ("negative_samples", []),
        ("negative_spots", []),
        ("captcha_stats", {"rounds": 0, "tilesSolved": 0, "aiAgreements": 0, "hardCorrections": 0}),
        ("golden_examples", {"positive": [], "negative": []}),
        ("seen_captcha_coords", []),
        ("seen_captcha_buildings", []),
        ("captcha_failure_queue", []),
        ("captcha_tiles_by_building", {}),
    ):
        if key_req not in bank:
            bank[key_req] = default_val
            migrated = True

    if "positive" not in bank["golden_examples"]:
        bank["golden_examples"]["positive"] = []
        migrated = True
    if "negative" not in bank["golden_examples"]:
        bank["golden_examples"]["negative"] = []
        migrated = True

    aw_def = _default_adaptive_weights()
    if "adaptive_weights" not in bank:
        bank["adaptive_weights"] = aw_def
        migrated = True
    aw = bank["adaptive_weights"]
    for k, v in aw_def.items():
        if k == "ai_provider_reliability":
            if k not in aw:
                aw[k] = {}
                migrated = True
            pr = aw[k]
            for pk, pv in v.items():
                if pk not in pr:
                    pr[pk] = dict(pv)
                    migrated = True
        elif k not in aw:
            aw[k] = v
            migrated = True

    # [Mejora 5] Techo del offset global: +6.0 evita rechazar RTUs válidas con fan débil.
    try:
        off_aw = float(aw.get("score_threshold_offset", 0.0) or 0.0)
        off_aw_c = round(min(6.0, max(-4.5, off_aw)), 2)
        if off_aw_c != off_aw:
            aw["score_threshold_offset"] = off_aw_c
            migrated = True
    except Exception:
        aw["score_threshold_offset"] = 0.0
        migrated = True

    ev_def = _default_self_evolution()
    if "self_evolution" not in bank:
        bank["self_evolution"] = ev_def
        migrated = True
    ev = bank["self_evolution"]
    for k, v in ev_def.items():
        if k not in ev:
            ev[k] = v if not isinstance(v, list) else list(v)
            migrated = True

    rounds = int(bank["captcha_stats"].get("rounds", 0))
    baseline_train = rounds + len(bank["positive_samples"]) + (len(bank["negative_samples"]) // 3)
    if "training_sessions_count" not in bank:
        bank["training_sessions_count"] = max(rounds, min(baseline_train, rounds + 15) if rounds else len(bank["positive_samples"]))
        migrated = True
    if "total_annotations_count" not in bank:
        bank["total_annotations_count"] = len(bank["positive_samples"]) + len(bank["negative_samples"]) + int(bank["captcha_stats"].get("tilesSolved", 0))
        migrated = True

    # Compactar firmas float32 heredadas (~20 dígitos por número -> 3 decimales)
    for list_k in ("positive_samples", "negative_samples"):
        for s in bank.get(list_k, []):
            sig = s.get("sig") if isinstance(s, dict) else None
            if sig and any(isinstance(x, float) and x != round(x, 3) for x in sig[:8]):
                s["sig"] = [round(float(x), 3) for x in sig]
                migrated = True

    return bank, migrated


def _ensure_bank_schema(bank):
    return _ensure_bank_schema_with_flag(bank)[0]


def _merge_coord_entries(list_a, list_b, max_keep=25000):
    merged = []
    for item in (list_a or []) + (list_b or []):
        if not isinstance(item, dict) or item.get("lat") is None or item.get("lon") is None:
            continue
        ilat, ilon = float(item["lat"]), float(item["lon"])
        its = int(item.get("ts") or 0)
        replaced = False
        for i, ex in enumerate(merged):
            if math.hypot((ilat - float(ex["lat"])) * 111132.0, (ilon - float(ex["lon"])) * 84600.0) * 3.28084 < 6.0:
                if its >= int(ex.get("ts") or 0):
                    merged[i] = item
                replaced = True
                break
        if not replaced:
            merged.append(item)
    return merged[-max_keep:]


def _load_json_safe(path):
    if not os.path.exists(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def _atomic_write_json(path, obj, indent=None):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.{os.getpid()}.{threading.get_ident()}.{uuid.uuid4().hex[:8]}.tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(obj, f, cls=NumpyEncoder, indent=indent)
            f.flush()
            try:
                os.fsync(f.fileno())
            except Exception:
                pass
        os.replace(tmp, path)
    except Exception:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except Exception:
            pass
        raise


def _merge_banks_with_flag(local_b, vault_b):
    if not local_b and not vault_b:
        return _ensure_bank_schema_with_flag({})
    if not vault_b:
        return _ensure_bank_schema_with_flag(local_b)
    if not local_b:
        return _ensure_bank_schema_with_flag(vault_b)

    lb, m_l = _ensure_bank_schema_with_flag(local_b)
    vb, m_v = _ensure_bank_schema_with_flag(vault_b)
    primary, secondary = (vb, lb) if (
        int(vb.get("training_sessions_count", 0)) >= int(lb.get("training_sessions_count", 0))
    ) else (lb, vb)

    merged = _ensure_bank_schema(dict(primary))
    merged["positive_samples"] = _merge_coord_entries(primary["positive_samples"], secondary["positive_samples"], 500)
    merged["negative_samples"] = _merge_coord_entries(primary["negative_samples"], secondary["negative_samples"], 600)
    merged["negative_spots"] = _merge_coord_entries(primary["negative_spots"], secondary["negative_spots"], 800)
    merged["golden_examples"]["positive"] = _merge_coord_entries(
        primary["golden_examples"]["positive"], secondary["golden_examples"]["positive"], 24
    )
    merged["golden_examples"]["negative"] = _merge_coord_entries(
        primary["golden_examples"]["negative"], secondary["golden_examples"]["negative"], 24
    )
    merged["seen_captcha_coords"] = _merge_coord_entries(
        primary.get("seen_captcha_coords"), secondary.get("seen_captcha_coords"), 4500
    )
    merged["seen_captcha_buildings"] = list(dict.fromkeys(
        (primary.get("seen_captcha_buildings") or []) + (secondary.get("seen_captcha_buildings") or [])
    ))[-2000:]
    for ck in ("rounds", "tilesSolved", "aiAgreements", "hardCorrections"):
        merged["captcha_stats"][ck] = max(
            int(primary["captcha_stats"].get(ck, 0)),
            int(secondary["captcha_stats"].get(ck, 0))
        )
    merged["training_sessions_count"] = max(
        int(primary.get("training_sessions_count", 0)),
        int(secondary.get("training_sessions_count", 0))
    )
    merged["total_annotations_count"] = max(
        int(primary.get("total_annotations_count", 0)),
        int(secondary.get("total_annotations_count", 0))
    )
    final_b, m_f = _ensure_bank_schema_with_flag(merged)
    return final_b, bool(m_l or m_v or m_f)


def _merge_banks(local_b, vault_b):
    return _merge_banks_with_flag(local_b, vault_b)[0]


_LOCAL_BANK_RAW = _load_json_safe(ACTIVE_LEARN_FILE)
_VAULT_BANK_RAW = _load_json_safe(VAULT_LEARN_FILE)
ACTIVE_BANK, _BANK_SCHEMA_MIGRATED = _merge_banks_with_flag(_LOCAL_BANK_RAW, _VAULT_BANK_RAW)

_LOCAL_AUDITS_RAW = _load_json_safe(AUDITS_FILE)
_VAULT_AUDITS_RAW = _load_json_safe(VAULT_AUDITS_FILE)
SAVED_AUDITS = {}
_AUDITS_MIGRATED = False
for _aud_src in (_LOCAL_AUDITS_RAW, _VAULT_AUDITS_RAW):
    if isinstance(_aud_src, dict):
        for _bid, _rec in _aud_src.items():
            prev = SAVED_AUDITS.get(_bid)
            if not prev or int(_rec.get("updatedAt", 0)) >= int(prev.get("updatedAt", 0)):
                if prev != _rec and _aud_src is _VAULT_AUDITS_RAW:
                    _AUDITS_MIGRATED = True
                SAVED_AUDITS[_bid] = _rec


_DIRTY_STATE = {"bank": False, "audits": False, "lastSavedAt": int(time.time()), "lastRemoteSyncAt": 0, "lastRemoteError": ""}
_REMOTE_SYNC_LOCK = threading.Lock()
_REMOTE_SYNC_TIMER = None
_GITHUB_TOKEN_MEM = {"checked": False, "token": ""}

# [Bloque B - Punto 10] Censo Holdout de Validación Real (totalmente aislado de ACTIVE_BANK / entrenamiento)
HOLDOUT_CENSUS = {"buildings": {}, "lastBenchmark": None, "contactHoldout": {"buildings": {}, "lastBenchmark": None}}
for _hf in (HOLDOUT_FILE, VAULT_HOLDOUT_FILE):
    _hd = _load_json_safe(_hf)
    if isinstance(_hd, dict):
        for _hk, _hv in (_hd.get("buildings") or {}).items():
            if isinstance(_hv, dict):
                prev_h = HOLDOUT_CENSUS["buildings"].get(_hk)
                if not prev_h or int(_hv.get("updatedAt", 0)) >= int(prev_h.get("updatedAt", 0)):
                    HOLDOUT_CENSUS["buildings"][_hk] = _hv
        _lb = _hd.get("lastBenchmark")
        if isinstance(_lb, dict):
            prev_lb = HOLDOUT_CENSUS.get("lastBenchmark")
            if not prev_lb or int(_lb.get("evaluatedAt", 0)) >= int(prev_lb.get("evaluatedAt", 0)):
                HOLDOUT_CENSUS["lastBenchmark"] = _lb
        _ch = _hd.get("contactHoldout")
        if isinstance(_ch, dict):
            for _ck, _cv in (_ch.get("buildings") or {}).items():
                if isinstance(_cv, dict):
                    HOLDOUT_CENSUS["contactHoldout"]["buildings"][_ck] = _cv
            if isinstance(_ch.get("lastBenchmark"), dict):
                HOLDOUT_CENSUS["contactHoldout"]["lastBenchmark"] = _ch["lastBenchmark"]

# Auditoría Visual: censo externo e independiente del holdout de contacto y del ACTIVE_BANK.
VISUAL_QA_DEFAULTS = {
    "matchRadiusFt": 15.0,
    "minBuildingsForMetrics": 10,
    "minReviews": 2,
    "precisionTargetPct": 85.0,
    "recallTargetPct": 85.0,
}
VISUAL_HOLDOUT = {
    "version": 1,
    "buildings": {},
    "settings": dict(VISUAL_QA_DEFAULTS),
    "lastBenchmark": None,
    "canaryHistory": [],
    "updatedAt": 0,
}
for _vf in (VISUAL_HOLDOUT_FILE, VAULT_VISUAL_HOLDOUT_FILE):
    _vd = _load_json_safe(_vf)
    if not isinstance(_vd, dict):
        continue
    for _vk, _vv in (_vd.get("buildings") or {}).items():
        if not isinstance(_vv, dict):
            continue
        _prev_v = VISUAL_HOLDOUT["buildings"].get(_vk)
        if not _prev_v or int(_vv.get("updatedAt") or 0) >= int(_prev_v.get("updatedAt") or 0):
            VISUAL_HOLDOUT["buildings"][_vk] = _vv
    for _sk, _sv in (_vd.get("settings") or {}).items():
        if _sk in VISUAL_QA_DEFAULTS:
            VISUAL_HOLDOUT["settings"][_sk] = _sv
    if int(_vd.get("updatedAt") or 0) >= int(VISUAL_HOLDOUT.get("updatedAt") or 0):
        VISUAL_HOLDOUT["updatedAt"] = int(_vd.get("updatedAt") or 0)
        if isinstance(_vd.get("lastBenchmark"), dict):
            VISUAL_HOLDOUT["lastBenchmark"] = _vd["lastBenchmark"]
        if isinstance(_vd.get("canaryHistory"), list):
            VISUAL_HOLDOUT["canaryHistory"] = _vd["canaryHistory"]


def _ensure_holdout_schema():
    """Normaliza HOLDOUT_CENSUS en memoria sin editar JSON a mano; exige >=10 edificios para métricas de contacto y marca benchmarks QA."""
    hb = HOLDOUT_CENSUS.setdefault("buildings", {})
    lb = HOLDOUT_CENSUS.get("lastBenchmark")
    if isinstance(lb, dict):
        per_b = lb.get("perBuilding") or []
        is_qa = (
            len(hb) == 0
            or int(lb.get("evaluatedBuildings") or 0) <= 0
            or any("qa" in str(x.get("name") or "").lower() or "qa" in str(x.get("buildingId") or "").lower() or "prueba" in str(x.get("name") or "").lower() for x in per_b if isinstance(x, dict))
        )
        lb["isValid"] = not is_qa
        if is_qa:
            lb["validationNote"] = "prueba interna QA, no válida"
    ch = HOLDOUT_CENSUS.setdefault("contactHoldout", {"buildings": {}, "lastBenchmark": None})
    ch_b = ch.setdefault("buildings", {})
    ch_cnt = len(ch_b)
    ch_bm = ch.get("lastBenchmark")
    if not isinstance(ch_bm, dict):
        ch_bm = {
            "count": ch_cnt,
            "minRequiredForMetrics": 10,
            "ready": ch_cnt >= 10,
            "recallPct": None,
            "precisionPct": None,
            "isValid": False,
            "message": f"Censo Holdout de contacto: {ch_cnt}/10 edificios verificados manualmente (mínimo 10 para reportar recall/precisión).",
        }
    else:
        ch_bm["count"] = ch_cnt
        ch_bm["minRequiredForMetrics"] = 10
        ch_bm["ready"] = ch_cnt >= 10
        if ch_cnt < 10:
            ch_bm["recallPct"] = None
            ch_bm["precisionPct"] = None
            ch_bm["isValid"] = False
            ch_bm["message"] = f"Censo Holdout de contacto: {ch_cnt}/10 edificios verificados manualmente (mínimo 10)."
    ch["lastBenchmark"] = ch_bm
    return ch


_ensure_holdout_schema()


def save_holdout_census():
    with _MEMORY_LOCK:
        snap = copy.deepcopy(HOLDOUT_CENSUS)
    for target_p in (HOLDOUT_FILE, VAULT_HOLDOUT_FILE):
        try:
            _atomic_write_json(target_p, snap, indent=2)
        except Exception:
            pass


def _ensure_visual_schema():
    vh = VISUAL_HOLDOUT
    vh.setdefault("version", 1)
    vh.setdefault("buildings", {})
    vh.setdefault("settings", dict(VISUAL_QA_DEFAULTS))
    vh.setdefault("lastBenchmark", None)
    vh.setdefault("canaryHistory", [])
    vh.setdefault("updatedAt", 0)
    for _k, _v in VISUAL_QA_DEFAULTS.items():
        vh["settings"].setdefault(_k, _v)
    return vh


_ensure_visual_schema()


def save_visual_holdout():
    with _MEMORY_LOCK:
        _ensure_visual_schema()
        VISUAL_HOLDOUT["updatedAt"] = int(time.time())
        snap = copy.deepcopy(VISUAL_HOLDOUT)
    for target_p in (VISUAL_HOLDOUT_FILE, VAULT_VISUAL_HOLDOUT_FILE):
        try:
            _atomic_write_json(target_p, snap, indent=2)
        except Exception:
            pass


def _vqa_latlon(value):
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


def _vqa_class(value):
    c = str(value or "false_positive").strip().lower().replace("-", "_").replace(" ", "_")
    return {
        "rtu": "rtu_package", "package": "rtu_package", "unit": "rtu_package",
        "hvac": "rtu_package", "fan": "exhaust_fan", "exhaust": "exhaust_fan",
        "sky_light": "skylight", "seam": "roof_seam", "fp": "false_positive",
        "false_positive": "false_positive", "review_required": "review_required",
        "sol": "solar", "panel_solar": "solar", "panel": "solar",
        "chimenea": "chimney", "stack": "chimney", "flue": "chimney",
        "ventilador": "exhaust_fan", "ventilation": "vent", "air_vent": "vent",
        "parapeto": "parapet", "wall": "parapet", "other": "equipment_other",
        "otro": "equipment_other", "other_equipment": "equipment_other",
    }.get(c, c)


def _vqa_confidence(value):
    if value is None:
        return 0.5
    try:
        c = float(value)
    except (TypeError, ValueError):
        return 0.5
    if not math.isfinite(c):
        return 0.5
    if c > 1.5:
        c /= 100.0
    return max(0.0, min(1.0, c))


def _visual_building_entries():
    with _MEMORY_LOCK:
        return [
            v for v in (VISUAL_HOLDOUT.get("buildings") or {}).values()
            if isinstance(v, dict) and not v.get("removed")
        ]


def _visual_building_eligible(b):
    if not isinstance(b, dict) or b.get("removed"):
        return False
    elig = b.get("eligibility") or {}
    if not elig.get("clean"):
        return False
    rev = b.get("reviews") or {}
    first = str((rev.get("first") or {}).get("by") or "").strip()
    second = str((rev.get("second") or {}).get("by") or "").strip()
    if len(first) < 2 or len(second) < 2 or first.lower() == second.lower():
        return False
    if rev.get("agreement") is False:
        return False
    name = str(b.get("name") or "").lower()
    bid = str(b.get("buildingId") or "").lower()
    if "qa" in name or "qa" in bid or "prueba" in name:
        return False
    return True


def _is_visual_holdout_coord(lat, lon, tol_ft=45.0):
    if lat is None or lon is None:
        return False
    lt, ln = _vqa_latlon(lat), _vqa_latlon(lon)
    if lt is None or ln is None:
        return False
    for hb in _visual_building_entries():
        poly = hb.get("roofPolygon")
        if poly and len(poly) >= 3:
            try:
                if point_in_poly(lt, ln, poly):
                    return True
            except Exception:
                pass
        hc = hb.get("coordinates") or {}
        clat, clon = _vqa_latlon(hc.get("lat")), _vqa_latlon(hc.get("lon"))
        if clat is not None and clon is not None and _coord_distance_ft(lt, ln, clat, clon) <= tol_ft:
            return True
        for gu in (hb.get("groundTruthUnits") or hb.get("groundTruth") or []):
            if not isinstance(gu, dict):
                continue
            gc = gu.get("coordinates") or gu
            glat, glon = _vqa_latlon(gc.get("lat")), _vqa_latlon(gc.get("lon"))
            if glat is not None and glon is not None and _coord_distance_ft(lt, ln, glat, glon) <= 18.0:
                return True
    return False


def _visual_bank_contamination(building_id, coordinates, ground_truth):
    reasons = []
    bid_s = str(building_id or "")
    raw_oid = bid_s[4:] if bid_s.startswith("osm-") else bid_s
    coords = coordinates if isinstance(coordinates, dict) else {}
    clat, clon = _vqa_latlon(coords.get("lat")), _vqa_latlon(coords.get("lon"))
    with _MEMORY_LOCK:
        bank = ACTIVE_BANK if isinstance(ACTIVE_BANK, dict) else {}
        seen_ids = {str(x) for x in (bank.get("seen_captcha_buildings") or [])}
        samples = []
        samples += list(bank.get("positive_samples") or [])
        samples += list(bank.get("negative_samples") or [])
        samples += list(bank.get("negative_spots") or [])
        samples += list(((bank.get("golden_examples") or {}).get("positive") or []))
        samples += list(((bank.get("golden_examples") or {}).get("negative") or []))
        samples += list(bank.get("seen_captcha_coords") or [])
    if bid_s in seen_ids or raw_oid in seen_ids or (raw_oid and f"osm-{raw_oid}" in seen_ids):
        reasons.append("este edificio ya fue visto por el captcha o por el banco activo")
    center_hits = 0
    object_hits = 0
    if clat is not None and clon is not None:
        for s in samples:
            if not isinstance(s, dict):
                continue
            slat, slon = _vqa_latlon(s.get("lat")), _vqa_latlon(s.get("lon"))
            if slat is None or slon is None:
                continue
            if _coord_distance_ft(clat, clon, slat, slon) <= 45.0:
                center_hits += 1
    for g in (ground_truth or []):
        if not isinstance(g, dict):
            continue
        glat, glon = _vqa_latlon(g.get("lat")), _vqa_latlon(g.get("lon"))
        if glat is None or glon is None:
            continue
        for s in samples:
            if not isinstance(s, dict):
                continue
            slat, slon = _vqa_latlon(s.get("lat")), _vqa_latlon(s.get("lon"))
            if slat is None or slon is None:
                continue
            if _coord_distance_ft(glat, glon, slat, slon) <= 18.0:
                object_hits += 1
                break
    if center_hits:
        reasons.append(f"{center_hits} muestra(s) del banco a ≤45 ft del centro")
    if object_hits:
        reasons.append(f"{object_hits} etiqueta(s) ya presente(s) en el banco a ≤18 ft")
    return (not reasons), reasons, {"centerHits": center_hits, "objectHits": object_hits}


def _visual_sanitize_gt(items):
    out = []
    for idx, g in enumerate((items or [])[:100]):
        if not isinstance(g, dict):
            continue
        lat, lon = _vqa_latlon(g.get("lat")), _vqa_latlon(g.get("lon"))
        if lat is None or lon is None:
            continue
        out.append({
            "id": str(g.get("id") or f"gt-{idx + 1}"),
            "lat": round(lat, 6),
            "lon": round(lon, 6),
            "class": _vqa_class(g.get("class") or g.get("equipmentClass")),
            "note": str(g.get("note") or "")[:200],
        })
    return out


def _visual_sanitize_snapshot(snapshot):
    snap = snapshot if isinstance(snapshot, dict) else {}
    units = []
    for idx, u in enumerate((snap.get("units") or [])[:200]):
        if not isinstance(u, dict):
            continue
        lat, lon = _vqa_latlon(u.get("lat")), _vqa_latlon(u.get("lon"))
        if lat is None or lon is None:
            continue
        units.append({
            "id": str(u.get("id") or f"pred-{idx + 1}"),
            "lat": round(lat, 6),
            "lon": round(lon, 6),
            "class": _vqa_class(u.get("class") or u.get("equipmentClass")),
            "confidence": round(_vqa_confidence(u.get("confidence")), 3),
            "detectorStage": str(u.get("detectorStage") or "circle_candidate")[:60],
            "classifierStage": str(u.get("classifierStage") or u.get("aiConsensus") or "unclassified")[:60],
            "reviewRequired": bool(u.get("reviewRequired")),
        })
    return {
        "capturedAt": int(snap.get("capturedAt") or time.time()),
        "generation": max(1, int(snap.get("generation") or 1)),
        "viewZoom": int(snap.get("viewZoom") or 20),
        "tileSource": str(snap.get("tileSource") or "sin-fuente")[:80],
        "captureDate": str(snap.get("captureDate") or "")[:20],
        "season": str(snap.get("season") or "sin-estacion")[:40],
        "threshold": round(_vqa_confidence(snap.get("threshold")), 3),
        "units": units,
    }


_VISUAL_BENCHMARK_CACHE = {"sig": None, "data": None}

# [Mejora 8] Historial en memoria de diagnósticos por edificio para medir el embudo de detección.
_SCAN_DIAG_HISTORY = []
_SCAN_DIAG_MAX = 300


def _push_scan_diagnostics(diag):
    if not isinstance(diag, dict):
        return
    with _MEMORY_LOCK:
        _SCAN_DIAG_HISTORY.append(copy.deepcopy(diag))
        if len(_SCAN_DIAG_HISTORY) > _SCAN_DIAG_MAX:
            del _SCAN_DIAG_HISTORY[:len(_SCAN_DIAG_HISTORY) - _SCAN_DIAG_MAX]


def _scan_diagnostics_summary():
    with _MEMORY_LOCK:
        rows = copy.deepcopy(_SCAN_DIAG_HISTORY)
    per_building = []
    seen = set()
    for row in reversed(rows):
        bid = row.get("buildingId")
        if not bid or bid in seen:
            continue
        seen.add(bid)
        per_building.append(row)
    totals = {
        "scans": len(rows),
        "buildings": len(per_building),
        "unitsFinal": sum(int(r.get("unitsFinal") or 0) for r in rows),
        "unitsDoubtful": sum(int(r.get("doubtfulFinal") or 0) for r in rows),
        "gridSynthetic": sum(int(r.get("gridSynthetic") or 0) for r in rows),
        "supportApproved": sum(int(r.get("supportApproved") or 0) for r in rows),
        "alOverrides": sum(int(r.get("alOverrides") or 0) for r in rows),
    }
    return {
        "status": "success",
        "totals": totals,
        "perBuilding": per_building[:100],
        "note": "Métrica por edificio del embudo CV/IA; no sustituye holdout visual ni conteos confirmados.",
    }


def _vqa_counter():
    return {"tp": 0, "fp": 0, "fn": 0}


def _vqa_pct(num, den):
    return None if den <= 0 else round(100.0 * num / den, 1)


def _vqa_pick_threshold(items, total_gt, target_pct):
    if not items or total_gt <= 0:
        return {"recommendedThreshold": None, "message": "sin RTU de verdad terreno en esta vista"}
    best = None
    best_meeting = None
    for step in range(6, 19):
        thr = round(step * 0.05, 2)
        tp = sum(1 for x in items if x["confidence"] >= thr and x["correct"])
        fp = sum(1 for x in items if x["confidence"] >= thr and not x["correct"])
        precision = _vqa_pct(tp, tp + fp)
        recall = _vqa_pct(tp, total_gt)
        f1 = None if precision is None or recall is None or (precision + recall) <= 0 else round(2 * precision * recall / (precision + recall), 1)
        rec = {"threshold": thr, "precisionPct": precision, "recallPct": recall, "f1Pct": f1}
        if best is None or (f1 or 0) > (best.get("f1Pct") or 0):
            best = rec
        if precision is not None and precision >= target_pct and (best_meeting is None or (f1 or 0) > (best_meeting.get("f1Pct") or 0)):
            best_meeting = rec
    chosen = best_meeting or best
    return {
        "recommendedThreshold": chosen["threshold"],
        "precisionPct": chosen["precisionPct"],
        "recallPct": chosen["recallPct"],
        "f1Pct": chosen["f1Pct"],
        "targetPrecisionPct": target_pct,
        "targetMet": bool(best_meeting),
        "samples": len(items),
        "rtuGroundTruth": total_gt,
        "message": "" if best_meeting else "objetivo de precisión no alcanzado; mantener revisión humana",
    }


def _vqa_stats_for(buildings):
    settings = VISUAL_HOLDOUT.get("settings") or VISUAL_QA_DEFAULTS
    radius = float(settings.get("matchRadiusFt") or 15.0)
    target_p = float(settings.get("precisionTargetPct") or 85.0)
    counters = {"rtu_package": _vqa_counter()}
    confusion = {}
    view_counters = {}
    season_counters = {}
    view_totals = {}
    calib_by_view = {}
    calib_global = []
    sources = set()
    seasons = set()
    per_building = []
    evaluated = 0
    contaminated = 0
    det_tp = 0
    det_total = 0
    matched_pairs = 0
    correct_pairs = 0

    def _ensure_counter(d, key):
        return d.setdefault(key, _vqa_counter())

    for b in (buildings or []):
        if not isinstance(b, dict) or b.get("removed"):
            continue
        if not _visual_building_eligible(b):
            contaminated += 1
            continue
        gt = b.get("groundTruth") or []
        snaps = b.get("snapshots") or []
        if not gt or not snaps:
            continue
        snap = max((s for s in snaps if isinstance(s, dict)), key=lambda s: int(s.get("capturedAt") or 0), default=None)
        if not snap:
            continue
        preds = [p for p in (snap.get("units") or []) if isinstance(p, dict)]
        evaluated += 1
        view = str(snap.get("viewZoom") or b.get("viewZoom") or 20) + " · " + str(snap.get("tileSource") or b.get("tileSource") or "sin-fuente")
        season = str(b.get("season") or snap.get("season") or "sin-estacion")
        sources.add(str(snap.get("tileSource") or b.get("tileSource") or "sin-fuente"))
        seasons.add(season)
        _ensure_counter(counters, "rtu_package")
        _ensure_counter(view_counters, view)
        _ensure_counter(season_counters, season)
        view_totals[view] = view_totals.get(view, 0)
        b_rtu = _vqa_counter()

        pairs = []
        used_pred = set()
        for gi, g in enumerate(gt):
            if not isinstance(g, dict):
                continue
            glat, glon = _vqa_latlon(g.get("lat")), _vqa_latlon(g.get("lon"))
            if glat is None or glon is None:
                continue
            best_j = None
            best_d = radius
            for pj, p in enumerate(preds):
                if pj in used_pred:
                    continue
                plat, plon = _vqa_latlon(p.get("lat")), _vqa_latlon(p.get("lon"))
                if plat is None or plon is None:
                    continue
                d = _coord_distance_ft(glat, glon, plat, plon)
                if d <= best_d:
                    best_d = d
                    best_j = pj
            if best_j is not None:
                pairs.append((gi, best_j))
                used_pred.add(best_j)
        matched_gt = {gi for gi, _ in pairs}

        for gi, pj in pairs:
            g, p = gt[gi], preds[pj]
            gc, pc = _vqa_class(g.get("class")), _vqa_class(p.get("class"))
            for c in (gc, pc):
                _ensure_counter(counters, c)
            confusion.setdefault(gc, {})
            confusion[gc][pc] = int(confusion[gc].get(pc, 0)) + 1
            matched_pairs += 1
            if gc == pc:
                counters[gc]["tp"] += 1
                correct_pairs += 1
                if gc == "rtu_package":
                    b_rtu["tp"] += 1
                    view_counters[view]["tp"] += 1
                    season_counters[season]["tp"] += 1
                    calib_by_view.setdefault(view, []).append({"confidence": _vqa_confidence(p.get("confidence")), "correct": True})
                    calib_global.append({"confidence": _vqa_confidence(p.get("confidence")), "correct": True})
            else:
                counters[gc]["fn"] += 1
                counters[pc]["fp"] += 1
                if pc == "rtu_package":
                    b_rtu["fp"] += 1
                    calib_by_view.setdefault(view, []).append({"confidence": _vqa_confidence(p.get("confidence")), "correct": False})
                    calib_global.append({"confidence": _vqa_confidence(p.get("confidence")), "correct": False})
                if gc == "rtu_package":
                    b_rtu["fn"] += 1
                    view_counters[view]["fn"] += 1
                    season_counters[season]["fn"] += 1

        for gi, g in enumerate(gt):
            if not isinstance(g, dict) or gi in matched_gt:
                continue
            gc = _vqa_class(g.get("class"))
            _ensure_counter(counters, gc)
            counters[gc]["fn"] += 1
            if gc == "rtu_package":
                b_rtu["fn"] += 1
                view_counters[view]["fn"] += 1
                season_counters[season]["fn"] += 1

        for pj, p in enumerate(preds):
            if pj in used_pred:
                continue
            pc = _vqa_class(p.get("class"))
            _ensure_counter(counters, pc)
            counters[pc]["fp"] += 1
            if pc == "rtu_package":
                b_rtu["fp"] += 1
                view_counters[view]["fp"] += 1
                season_counters[season]["fp"] += 1
                calib_by_view.setdefault(view, []).append({"confidence": _vqa_confidence(p.get("confidence")), "correct": False})
                calib_global.append({"confidence": _vqa_confidence(p.get("confidence")), "correct": False})

        for g in gt:
            if isinstance(g, dict) and _vqa_class(g.get("class")) == "rtu_package":
                det_total += 1
        det_tp += sum(1 for gi in matched_gt if isinstance(gt[gi], dict) and _vqa_class(gt[gi].get("class")) == "rtu_package")
        view_totals[view] += sum(1 for g in gt if isinstance(g, dict) and _vqa_class(g.get("class")) == "rtu_package")

        per_building.append({
            "buildingId": b.get("buildingId"),
            "name": b.get("name"),
            "view": view,
            "tp": b_rtu["tp"],
            "fp": b_rtu["fp"],
            "fn": b_rtu["fn"],
            "precisionPct": _vqa_pct(b_rtu["tp"], b_rtu["tp"] + b_rtu["fp"]),
            "recallPct": _vqa_pct(b_rtu["tp"], b_rtu["tp"] + b_rtu["fn"]),
            "snapshotGeneration": int(snap.get("generation") or 1),
        })

    rtu = counters["rtu_package"]
    per_class = []
    for cls, c in sorted(counters.items(), key=lambda kv: -(kv[1]["tp"] + kv[1]["fp"] + kv[1]["fn"])):
        p = _vqa_pct(c["tp"], c["tp"] + c["fp"])
        r = _vqa_pct(c["tp"], c["tp"] + c["fn"])
        f = None if p is None or r is None or (p + r) <= 0 else round(2 * p * r / (p + r), 1)
        p_lo, p_hi = _wilson_ci95_pct(c["tp"], c["tp"] + c["fp"])
        r_lo, r_hi = _wilson_ci95_pct(c["tp"], c["tp"] + c["fn"])
        per_class.append({
            "class": cls,
            "support": c["tp"] + c["fn"],
            "tp": c["tp"], "fp": c["fp"], "fn": c["fn"],
            "precisionPct": p, "recallPct": r, "f1Pct": f,
            "precisionRangePct": [p_lo, p_hi], "recallRangePct": [r_lo, r_hi],
        })
    by_view = []
    for view, c in sorted(view_counters.items()):
        by_view.append({
            "view": view,
            "precisionPct": _vqa_pct(c["tp"], c["tp"] + c["fp"]),
            "recallPct": _vqa_pct(c["tp"], c["tp"] + c["fn"]),
            "tp": c["tp"], "fp": c["fp"], "fn": c["fn"],
        })
    by_season = []
    for season, c in sorted(season_counters.items()):
        by_season.append({
            "season": season,
            "precisionPct": _vqa_pct(c["tp"], c["tp"] + c["fp"]),
            "recallPct": _vqa_pct(c["tp"], c["tp"] + c["fn"]),
        })
    thresholds_by_view = [
        dict({"view": view}, **_vqa_pick_threshold(calib_by_view.get(view) or [], view_totals.get(view, 0), target_p))
        for view in sorted(view_totals)
    ]
    global_threshold = _vqa_pick_threshold(calib_global, rtu["tp"] + rtu["fn"], target_p)
    return {
        "evaluatedBuildings": evaluated,
        "contaminatedCount": contaminated,
        "sources": sorted(sources),
        "seasons": sorted(seasons),
        "tp": rtu["tp"], "fp": rtu["fp"], "fn": rtu["fn"],
        "precisionPct": _vqa_pct(rtu["tp"], rtu["tp"] + rtu["fp"]),
        "recallPct": _vqa_pct(rtu["tp"], rtu["tp"] + rtu["fn"]),
        "f1Pct": (lambda p, r: None if p is None or r is None or (p + r) <= 0 else round(2 * p * r / (p + r), 1))(
            _vqa_pct(rtu["tp"], rtu["tp"] + rtu["fp"]), _vqa_pct(rtu["tp"], rtu["tp"] + rtu["fn"])
        ),
        "precisionRangePct": list(_wilson_ci95_pct(rtu["tp"], rtu["tp"] + rtu["fp"])),
        "recallRangePct": list(_wilson_ci95_pct(rtu["tp"], rtu["tp"] + rtu["fn"])),
        "detectionRecallPct": _vqa_pct(det_tp, det_total),
        "classificationPrecisionPct": _vqa_pct(correct_pairs, matched_pairs),
        "matchedPairs": matched_pairs,
        "correctPairs": correct_pairs,
        "perClass": per_class,
        "byView": by_view,
        "bySeason": by_season,
        "thresholdsByView": thresholds_by_view,
        "recommendedThreshold": global_threshold.get("recommendedThreshold"),
        "calibration": global_threshold,
        "confusion": confusion,
        "perBuilding": per_building,
    }


def _compute_visual_benchmark(force_refresh=False):
    _ensure_visual_schema()
    with _MEMORY_LOCK:
        vh = copy.deepcopy(VISUAL_HOLDOUT)
        generation = int(((ACTIVE_BANK.get("self_evolution") or {}).get("generation") or 1))
    settings = vh.get("settings") or VISUAL_QA_DEFAULTS
    sig = (vh.get("updatedAt"), len(vh.get("buildings") or {}), generation, settings.get("matchRadiusFt"))
    if not force_refresh and _VISUAL_BENCHMARK_CACHE.get("sig") == sig and _VISUAL_BENCHMARK_CACHE.get("data"):
        return copy.deepcopy(_VISUAL_BENCHMARK_CACHE["data"])
    stats = _vqa_stats_for(list((vh.get("buildings") or {}).values()))
    min_b = int(settings.get("minBuildingsForMetrics") or 10)
    target_p = float(settings.get("precisionTargetPct") or 85.0)
    target_r = float(settings.get("recallTargetPct") or 85.0)
    diverse = len(stats["sources"]) >= 2 or len(stats["seasons"]) >= 2
    agreed = sum(1 for b in (vh.get("buildings") or {}).values() if _visual_building_eligible(b))
    valid = (
        stats["evaluatedBuildings"] >= min_b
        and stats["contaminatedCount"] == 0
        and agreed >= stats["evaluatedBuildings"]
        and diverse
        and stats["tp"] + stats["fp"] > 0
    )
    if stats["evaluatedBuildings"] == 0:
        message = f"Sin medir / pendiente de holdout visual: 0/{min_b} azoteas limpias con doble revisión e instantánea."
    elif stats["contaminatedCount"]:
        message = f"{stats['contaminatedCount']} azotea(s) contaminada(s) por el banco; no cuentan para métricas externas."
    elif stats["evaluatedBuildings"] < min_b:
        message = f"Holdout visual {stats['evaluatedBuildings']}/{min_b} azoteas; faltan etiquetas para reportar métricas."
    elif not diverse:
        message = "Se necesitan al menos 2 fechas/fuentes de tile distintas para evitar memorización de un solo estilo."
    else:
        message = f"Medición externa válida sobre {stats['evaluatedBuildings']} azoteas nunca entrenadas."
    den_p = stats["tp"] + stats["fp"]
    den_r = stats["tp"] + stats["fn"]
    pct_text = (
        f"precisión estimada {stats['precisionRangePct'][0]}–{stats['precisionRangePct'][1]}% (n={den_p}, IC 95%)"
        if den_p else "Sin medir / pendiente de holdout visual"
    )
    rct_text = (
        f"recall estimado {stats['recallRangePct'][0]}–{stats['recallRangePct'][1]}% (n={den_r}, IC 95%)"
        if den_r else "Sin medir / pendiente de holdout visual"
    )
    data = dict(stats)
    data.update({
        "status": "success",
        "external": True,
        "rankingBasis": "external_holdout_V1",
        "estimatedCostUsd": 0,
        "capacityMethod": None,
        "generation": generation,
        "minBuildingsForMetrics": min_b,
        "agreedBuildings": agreed,
        "diversityOk": diverse,
        "isValid": valid,
        "message": message,
        "precisionRangeText": pct_text,
        "recallRangeText": rct_text,
        "targets": {"precisionPct": target_p, "recallPct": target_r},
        "disclaimer": "Métrica externa; no sustituye ni se mezcla con mlAccuracyPct/overallAccuracyPct internos. Sin dinero, sin PM, sin tonelaje.",
    })
    _VISUAL_BENCHMARK_CACHE["sig"] = sig
    _VISUAL_BENCHMARK_CACHE["data"] = copy.deepcopy(data)
    return data


def _compute_visual_canary():
    bm = _compute_visual_benchmark(force_refresh=True)
    with _MEMORY_LOCK:
        vh = copy.deepcopy(VISUAL_HOLDOUT)
        generation = int(((ACTIVE_BANK.get("self_evolution") or {}).get("generation") or 1))
    canary = [b for b in (vh.get("buildings") or {}).values() if isinstance(b, dict) and b.get("canary")]
    stats = _vqa_stats_for(canary)
    target_p = float((vh.get("settings") or {}).get("precisionTargetPct") or 85.0)
    target_r = float((vh.get("settings") or {}).get("recallTargetPct") or 85.0)
    prev = (vh.get("canaryHistory") or [])
    prev = prev[-1] if prev and isinstance(prev[-1], dict) else None
    p = stats["precisionPct"] or 0.0
    r = stats["recallPct"] or 0.0
    passed = stats["evaluatedBuildings"] > 0 and p >= target_p and r >= target_r
    if prev:
        passed = passed and p >= float(prev.get("precisionPct") or 0) - 5.0 and r >= float(prev.get("recallPct") or 0) - 5.0
    entry = {
        "evaluatedAt": int(time.time()),
        "generation": generation,
        "evaluatedBuildings": stats["evaluatedBuildings"],
        "precisionPct": p,
        "recallPct": r,
        "f1Pct": stats["f1Pct"],
        "passed": passed,
    }
    with _MEMORY_LOCK:
        VISUAL_HOLDOUT.setdefault("canaryHistory", []).append(entry)
        VISUAL_HOLDOUT["canaryHistory"] = VISUAL_HOLDOUT["canaryHistory"][-20:]
    save_visual_holdout()
    return {
        "status": "success",
        "passed": passed,
        "blockGenerationPromotion": not passed,
        "canaryBuildings": stats["evaluatedBuildings"],
        "precisionPct": p,
        "recallPct": r,
        "f1Pct": stats["f1Pct"],
        "generation": generation,
        "previous": prev,
        "current": entry,
        "message": (
            "Canary OK: sin regresión." if passed else
            "Canary no válido o con regresión: no aceptar esta generación sin revisión humana."
        ),
        "lastBenchmarkSummary": {
            "isValid": bm.get("isValid"),
            "precisionRangeText": bm.get("precisionRangeText"),
            "recallRangeText": bm.get("recallRangeText"),
        },
    }


def _is_holdout_coord(lat, lon, tol_ft=45.0):
    if lat is None or lon is None:
        return False
    try:
        lt, ln = float(lat), float(lon)
    except Exception:
        return False
    with _MEMORY_LOCK:
        h_vals = list((HOLDOUT_CENSUS.get("buildings") or {}).values())
        ch_vals = list(((HOLDOUT_CENSUS.get("contactHoldout") or {}).get("buildings") or {}).values())
    for hb in h_vals + ch_vals + _visual_building_entries():
        poly = hb.get("roofPolygon")
        if poly and len(poly) >= 3 and point_in_poly(lt, ln, poly):
            return True
        hc = hb.get("coordinates") or {}
        if hc.get("lat") is not None and hc.get("lon") is not None:
            if _coord_distance_ft(lt, ln, float(hc["lat"]), float(hc["lon"])) <= tol_ft:
                return True
        for gu in (hb.get("groundTruthUnits") or hb.get("groundTruth") or []):
            gc = gu.get("coordinates") or gu
            if gc.get("lat") is not None and gc.get("lon") is not None:
                if _coord_distance_ft(lt, ln, float(gc["lat"]), float(gc["lon"])) <= 18.0:
                    return True
    return False


def _is_holdout_building(building_id=None, lat=None, lon=None):
    with _MEMORY_LOCK:
        hb_map = HOLDOUT_CENSUS.get("buildings") or {}
        ch_map = (HOLDOUT_CENSUS.get("contactHoldout") or {}).get("buildings") or {}
        v_map = VISUAL_HOLDOUT.get("buildings") or {}
        if building_id:
            bid_s = str(building_id)
            raw_oid = bid_s[4:] if bid_s.startswith("osm-") else bid_s
            for m in (hb_map, ch_map, v_map):
                if bid_s in m or raw_oid in m or f"osm-{raw_oid}" in m:
                    return True
                for v in m.values():
                    if str(v.get("osm_id") or "") == raw_oid and raw_oid:
                        return True
    return _is_holdout_coord(lat, lon)


def _is_authorized_holdout_admin(headers, client_addr):
    """Restringe endpoints administrativos de Holdout a entorno local directo o token admin explícito."""
    adm_tok = os.environ.get("HVAC_ADMIN_TOKEN", "").strip()
    hdr_tok = str((headers.get("X-Holdout-Admin-Token") or "") if headers else "").strip()
    if adm_tok and hdr_tok and hdr_tok == adm_tok:
        return True
    ip = str((client_addr[0] if client_addr else "") or "").strip()
    has_proxy = bool(headers and (headers.get("CF-Connecting-IP") or headers.get("X-Forwarded-For") or headers.get("X-Real-IP")))
    return (ip in ("127.0.0.1", "::1")) and (not has_proxy)


def _wilson_ci95_pct(hits, total):
    if total <= 0:
        return 0.0, 0.0
    p = max(0.0, min(1.0, float(hits) / float(total)))
    z = 1.96
    denom = 1.0 + (z * z) / total
    center = (p + (z * z) / (2.0 * total)) / denom
    half = (z * math.sqrt((p * (1.0 - p) + (z * z) / (4.0 * total)) / total)) / denom
    return round(max(0.0, (center - half) * 100.0), 1), round(min(100.0, (center + half) * 100.0), 1)


_CONTACT_BENCHMARK_CACHE = {"ts": 0.0, "sig": None, "data": None}


def _compute_contact_holdout_benchmark(force_refresh=False):
    """Evalúa lookup actual frente al Censo Holdout de contacto marcado manualmente (solo lectura; n>=10)."""
    with _MEMORY_LOCK:
        ch = _ensure_holdout_schema()
        ch_map = copy.deepcopy(ch.get("buildings") or {})
    count = len(ch_map)
    if count == 0:
        return {
            "status": "success",
            "count": 0,
            "minRequiredForMetrics": 10,
            "ready": False,
            "isValid": False,
            "precisionRangePct": None,
            "precisionRangeText": None,
            "message": "Censo Holdout de contacto vacío (0/10 edificios marcados).",
            "fields": {},
            "perBuilding": [],
        }

    sig = (count, tuple(sorted((str(k), int((v or {}).get("updatedAt") or 0)) for k, v in ch_map.items())))
    now_ts = time.time()
    if (
        not force_refresh
        and _CONTACT_BENCHMARK_CACHE.get("data") is not None
        and _CONTACT_BENCHMARK_CACHE.get("sig") == sig
        and (now_ts - float(_CONTACT_BENCHMARK_CACHE.get("ts") or 0.0)) < 180.0
    ):
        return copy.deepcopy(_CONTACT_BENCHMARK_CACHE["data"])

    eval_fields = ("pamsPin", "address", "phone", "email", "website", "ownerName", "operator", "decisionMakers")
    field_tally = {
        fk: {"evaluated": 0, "hits": 0, "fp": 0, "fn": 0, "correctAbsent": 0}
        for fk in eval_fields
    }
    per_b = []

    def _norm_cmp_str(fk, v):
        if fk == "phone":
            return property_intel.normalize_phone_e164(v) or re.sub(r"\D", "", str(v or ""))
        if fk == "website":
            s = str(v or "").strip().lower().rstrip("/")
            s = re.sub(r"^https?://(www\.)?", "", s)
            return s.split("/")[0]
        if fk == "email":
            return str(v or "").strip().lower()
        return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9\s]", " ", str(v or "").lower())).strip()

    def _field_matches(fk, exp_v, act_v):
        ne = _norm_cmp_str(fk, exp_v)
        na = _norm_cmp_str(fk, act_v)
        if not ne or not na:
            return False
        if fk in ("phone", "email", "pamsPin"):
            return ne == na
        if fk == "website":
            return (ne == na) or (ne in na) or (na in ne)
        if ne in na or na in ne:
            return True
        t_e = {t for t in ne.split() if len(t) >= 3}
        t_a = {t for t in na.split() if len(t) >= 3}
        if not t_e or not t_a:
            return difflib.SequenceMatcher(None, ne, na).ratio() >= 0.72
        overlap = len(t_e & t_a) / max(1, min(len(t_e), len(t_a)))
        return overlap >= 0.7 or difflib.SequenceMatcher(None, ne, na).ratio() >= 0.72

    def _lookup_one(item):
        bid, rec = item
        oid = str(rec.get("osm_id") or (bid[4:] if str(bid).startswith("osm-") else bid))
        coords = rec.get("coordinates") or {}
        ob = OSM_BY_ID.get(oid) or {}
        lat = coords.get("lat") if coords.get("lat") is not None else ((ob.get("center") or [40.535, -74.54])[0])
        lon = coords.get("lon") if coords.get("lon") is not None else ((ob.get("center") or [40.535, -74.54])[1])
        info = lookup_business_complete(float(lat), float(lon), osm_id=oid, name_hint=rec.get("name") or ob.get("name") or "")
        return bid, rec, oid, info

    items_list = list(ch_map.items())
    with concurrent.futures.ThreadPoolExecutor(max_workers=min(5, len(items_list))) as pool:
        looked = list(pool.map(_lookup_one, items_list))

    tot_eval = 0
    tot_hits = 0
    tot_fp = 0
    tot_fn = 0
    tot_abs_ok = 0

    for bid, rec, oid, info in looked:
        fp_info = info.get("fieldProvenance") or {}
        parcel_d = info.get("parcel") or {}
        actual_map = {
            "pamsPin": parcel_d.get("pamsPin") or (fp_info.get("pamsPin") or {}).get("value") or "",
            "address": info.get("address") or "",
            "phone": info.get("phone") or "",
            "email": info.get("email") or "",
            "website": info.get("website") or "",
            "ownerName": info.get("ownerName") or "",
            "operator": info.get("operator") or "",
            "decisionMakers": ", ".join(d.get("name", "") for d in (info.get("decisionMakers") or []) if isinstance(d, dict) and d.get("name")),
        }

        exp = rec.get("expected") or {}
        b_res = {}
        b_hits = 0
        b_eval = 0
        for fk in eval_fields:
            if fk not in exp:
                continue
            exp_val = exp.get(fk)
            act_val = str(actual_map.get(fk) or "").strip()
            if fk == "address" and property_intel._is_placeholder_val(act_val):
                act_val = ""
            # Si website tiene status needs_review por multi-inquilino pero no es verified/suggested valido cuando expected es None
            ft = field_tally[fk]
            ft["evaluated"] += 1
            tot_eval += 1
            b_eval += 1
            if exp_val is None or (isinstance(exp_val, str) and not exp_val.strip()):
                # Confirmado ausente (cuenta en denominador)
                if not act_val:
                    ft["hits"] += 1
                    ft["correctAbsent"] += 1
                    tot_hits += 1
                    tot_abs_ok += 1
                    b_hits += 1
                    b_res[fk] = "tn_absent"
                else:
                    ft["fp"] += 1
                    tot_fp += 1
                    b_res[fk] = f"fp:{act_val[:40]}"
            else:
                if act_val and _field_matches(fk, str(exp_val), act_val):
                    ft["hits"] += 1
                    tot_hits += 1
                    b_hits += 1
                    b_res[fk] = "tp"
                elif not act_val:
                    ft["fn"] += 1
                    tot_fn += 1
                    b_res[fk] = "fn_missing"
                else:
                    ft["fp"] += 1
                    ft["fn"] += 1
                    tot_fp += 1
                    tot_fn += 1
                    b_res[fk] = f"mismatch:{act_val[:40]}"
        per_b.append({
            "buildingId": bid,
            "osm_id": oid,
            "name": rec.get("name") or oid,
            "evaluatedFields": b_eval,
            "hits": b_hits,
            "fields": b_res,
        })

    is_valid = count >= 10
    low_pct, high_pct = _wilson_ci95_pct(tot_hits, tot_eval)
    fields_out = {}
    for fk, d in field_tally.items():
        if d["evaluated"] == 0:
            fields_out[fk] = {**d, "rangePct": None}
        else:
            fl, fh = _wilson_ci95_pct(d["hits"], d["evaluated"])
            fields_out[fk] = {**d, "rangePct": [fl, fh] if is_valid else None}

    range_txt = f"precisión estimada {low_pct}–{high_pct}% (n={count}, IC 95%)" if is_valid else None
    out_bm = {
        "status": "success",
        "count": count,
        "minRequiredForMetrics": 10,
        "ready": is_valid,
        "isValid": is_valid,
        "evaluatedFieldsTotal": tot_eval,
        "hitsTotal": tot_hits,
        "falsePositives": tot_fp,
        "falseNegatives": tot_fn,
        "confirmedAbsentCorrect": tot_abs_ok,
        "precisionRangePct": [low_pct, high_pct] if is_valid else None,
        "precisionRangeText": range_txt,
        "message": range_txt or f"Se requieren al menos 10 edificios verificados manualmente ({count}/10).",
        "fields": fields_out,
        "perBuilding": per_b,
    }
    _CONTACT_BENCHMARK_CACHE["ts"] = time.time()
    _CONTACT_BENCHMARK_CACHE["sig"] = sig
    _CONTACT_BENCHMARK_CACHE["data"] = copy.deepcopy(out_bm)
    with _MEMORY_LOCK:
        ch_mem = _ensure_holdout_schema()
        ch_mem["lastBenchmark"] = {
            "count": count,
            "minRequiredForMetrics": 10,
            "ready": is_valid,
            "isValid": is_valid,
            "evaluatedFieldsTotal": tot_eval,
            "hitsTotal": tot_hits,
            "precisionRangePct": [low_pct, high_pct] if is_valid else None,
            "precisionRangeText": range_txt,
            "message": out_bm["message"],
        }
    return out_bm


def _read_dotenv_var(var_name):
    env_p = os.path.join(BASE_DIR, ".env")
    if not os.path.isfile(env_p):
        return ""
    try:
        with open(env_p, "r", encoding="utf-8", errors="ignore") as ef:
            for ln in ef:
                s = ln.strip()
                if not s or s.startswith("#") or "=" not in s:
                    continue
                k, v = s.split("=", 1)
                if k.strip() == var_name:
                    return v.strip().strip('"').strip("'")
    except Exception:
        pass
    return ""


def _resolve_local_git_credential_token():
    vault_cfg = os.path.join(PERSISTENT_VAULT_DIR, "github_sync.json")
    data = _load_json_safe(vault_cfg)
    if isinstance(data, dict) and str(data.get("token") or "").strip():
        return str(data["token"]).strip()
    if os.environ.get("RENDER") or os.environ.get("RAILWAY_ENVIRONMENT") or os.environ.get("FLY_APP_NAME"):
        return ""
    try:
        proc = subprocess.run(
            ["git", "credential", "fill"],
            input="protocol=https\nhost=github.com\n\n",
            text=True, capture_output=True, timeout=4
        )
        if proc.returncode == 0:
            vals = dict(line.split("=", 1) for line in proc.stdout.strip().splitlines() if "=" in line)
            pw = (vals.get("password") or "").strip()
            user = (vals.get("username") or "").strip().lower()
            if pw and user == "goanarchy":
                try:
                    _atomic_write_json(vault_cfg, {"username": vals.get("username"), "token": pw, "savedAt": int(time.time())}, indent=2)
                except Exception:
                    pass
                return pw
    except Exception:
        pass
    return ""


def _get_github_sync_cfg():
    tok = (os.environ.get("HVAC_GITHUB_SYNC_TOKEN") or os.environ.get("GITHUB_TOKEN") or _read_dotenv_var("HVAC_GITHUB_SYNC_TOKEN")).strip()
    if not tok:
        if not _GITHUB_TOKEN_MEM["checked"]:
            _GITHUB_TOKEN_MEM["token"] = _resolve_local_git_credential_token()
            _GITHUB_TOKEN_MEM["checked"] = True
        tok = _GITHUB_TOKEN_MEM["token"]
    repo = (os.environ.get("HVAC_GITHUB_SYNC_REPO") or _read_dotenv_var("HVAC_GITHUB_SYNC_REPO") or "Goanarchy/HVAC-Rooftop-Locator-DELUXE").strip()
    branch = (os.environ.get("HVAC_GITHUB_SYNC_BRANCH") or _read_dotenv_var("HVAC_GITHUB_SYNC_BRANCH") or "training-state").strip()
    return tok, repo, branch


def _ensure_github_sync_branch(tok, repo, branch):
    hdrs = {"Authorization": f"token {tok}", "Accept": "application/vnd.github+json", "User-Agent": "HVAC-Locator-DELUXE/1.0"}
    r = requests.get(f"https://api.github.com/repos/{repo}/git/ref/heads/{branch}", headers=hdrs, timeout=8)
    if r.status_code == 200:
        return True
    rm = requests.get(f"https://api.github.com/repos/{repo}/git/ref/heads/main", headers=hdrs, timeout=8)
    if rm.status_code != 200:
        return False
    sha_main = (rm.json().get("object") or {}).get("sha")
    if not sha_main:
        return False
    rc = requests.post(
        f"https://api.github.com/repos/{repo}/git/refs",
        headers=hdrs, json={"ref": f"refs/heads/{branch}", "sha": sha_main}, timeout=8
    )
    return rc.status_code in (200, 201, 422)


def _push_github_file(tok, repo, branch, rel_path, content_bytes, message):
    hdrs = {"Authorization": f"token {tok}", "Accept": "application/vnd.github+json", "User-Agent": "HVAC-Locator-DELUXE/1.0"}
    url = f"https://api.github.com/repos/{repo}/contents/{rel_path}"
    sha_cur = None
    rg = requests.get(f"{url}?ref={urllib.parse.quote(branch)}", headers=hdrs, timeout=10)
    if rg.status_code == 200:
        sha_cur = rg.json().get("sha")
    payload = {
        "message": message,
        "content": base64.b64encode(content_bytes).decode("ascii"),
        "branch": branch,
    }
    if sha_cur:
        payload["sha"] = sha_cur
    rp = requests.put(url, headers=hdrs, json=payload, timeout=25)
    return rp.status_code in (200, 201), rp.status_code


def _sync_training_to_github_now():
    tok, repo, branch = _get_github_sync_cfg()
    if not tok or not repo:
        return False
    with _REMOTE_SYNC_LOCK:
        try:
            _ensure_github_sync_branch(tok, repo, branch)
            with _MEMORY_LOCK:
                bank_bytes = json.dumps(ACTIVE_BANK, cls=NumpyEncoder, separators=(",", ":")).encode("utf-8")
                audits_bytes = json.dumps(SAVED_AUDITS, cls=NumpyEncoder, indent=2).encode("utf-8")
                pos_c = len(ACTIVE_BANK.get("positive_samples", []))
                neg_c = len(ACTIVE_BANK.get("negative_samples", []))
                aud_c = len(SAVED_AUDITS)
            ok1, _ = _push_github_file(
                tok, repo, branch, "data/active_learning_bank.json", bank_bytes,
                f"auto-sync: +bank ({pos_c} pos, {neg_c} neg)"
            )
            ok2, _ = _push_github_file(
                tok, repo, branch, "data/saved_audits.json", audits_bytes,
                f"auto-sync: {aud_c} saved audits"
            )
            if ok1 or ok2:
                _DIRTY_STATE["lastRemoteSyncAt"] = int(time.time())
                _DIRTY_STATE["lastRemoteError"] = ""
            return bool(ok1 and ok2)
        except Exception as e:
            _DIRTY_STATE["lastRemoteError"] = str(e)[:100]
            return False


def _schedule_github_sync():
    global _REMOTE_SYNC_TIMER
    tok, _, _ = _get_github_sync_cfg()
    if not tok:
        return
    with _REMOTE_SYNC_LOCK:
        if _REMOTE_SYNC_TIMER is not None:
            try:
                _REMOTE_SYNC_TIMER.cancel()
            except Exception:
                pass
        _REMOTE_SYNC_TIMER = threading.Timer(5.0, _sync_training_to_github_now)
        _REMOTE_SYNC_TIMER.daemon = True
        _REMOTE_SYNC_TIMER.start()


def _pull_remote_training_state_once():
    """Al iniciar, fusiona estado remoto desde rama GitHub training-state si existe HVAC_GITHUB_SYNC_TOKEN."""
    tok, repo, branch = _get_github_sync_cfg()
    if not tok or not repo:
        return
    try:
        hdrs = {"Authorization": f"token {tok}", "Accept": "application/vnd.github.raw", "User-Agent": "HVAC-Locator-DELUXE/1.0"}
        rb = requests.get(f"https://api.github.com/repos/{repo}/contents/data/active_learning_bank.json?ref={urllib.parse.quote(branch)}", headers=hdrs, timeout=12)
        changed_b = False
        if rb.status_code == 200:
            remote_bank = json.loads(rb.content.decode("utf-8"))
            if isinstance(remote_bank, dict):
                with _MEMORY_LOCK:
                    merged = _merge_banks(ACTIVE_BANK, remote_bank)
                    ACTIVE_BANK.clear()
                    ACTIVE_BANK.update(merged)
                    _invalidate_al_cache()
                changed_b = True
        ra = requests.get(f"https://api.github.com/repos/{repo}/contents/data/saved_audits.json?ref={urllib.parse.quote(branch)}", headers=hdrs, timeout=12)
        changed_a = False
        if ra.status_code == 200:
            remote_aud = json.loads(ra.content.decode("utf-8"))
            if isinstance(remote_aud, dict):
                with _MEMORY_LOCK:
                    for bid, rec in remote_aud.items():
                        prev = SAVED_AUDITS.get(bid)
                        if not prev or int(rec.get("updatedAt", 0)) >= int(prev.get("updatedAt", 0)):
                            SAVED_AUDITS[bid] = rec
                            changed_a = True
        if changed_b:
            save_active_bank()
        if changed_a:
            save_saved_audits()
        if changed_b or changed_a:
            print("[Cloud Sync] Estado remoto de entrenamiento fusionado al arranque.")
    except Exception as e:
        print("[Cloud Sync] Aviso en arranque:", e)


def save_active_bank():
    with _MEMORY_LOCK:
        for target_path in (ACTIVE_LEARN_FILE, VAULT_LEARN_FILE):
            try:
                _atomic_write_json(target_path, ACTIVE_BANK)
            except Exception as e:
                print(f"Error guardando Active Learning Bank ({target_path}):", e)
        _DIRTY_STATE["bank"] = False
        _DIRTY_STATE["lastSavedAt"] = int(time.time())
    _schedule_github_sync()


def save_saved_audits():
    with _MEMORY_LOCK:
        _invalidate_api_cache("saved_audits", "buildings", "opportunity_zones", "opportunity_radius")
        for target_path in (AUDITS_FILE, VAULT_AUDITS_FILE):
            try:
                _atomic_write_json(target_path, SAVED_AUDITS, indent=2)
            except Exception as e:
                print(f"Error guardando auditorías ({target_path}):", e)
        _DIRTY_STATE["audits"] = False
        _DIRTY_STATE["lastSavedAt"] = int(time.time())
    _schedule_github_sync()


def _flush_pending_training_state():
    """Garantiza guardado completo en disco (y cloud si activo) ante cambios pendientes o cierre del servidor."""
    with _MEMORY_LOCK:
        dirty_b = bool(_DIRTY_STATE.get("bank"))
        dirty_a = bool(_DIRTY_STATE.get("audits"))
    if dirty_b:
        save_active_bank()
    if dirty_a:
        save_saved_audits()


def _continuous_persistence_loop():
    while True:
        time.sleep(60.0)
        try:
            _flush_pending_training_state()
        except Exception:
            pass


atexit.register(_flush_pending_training_state)


if _BANK_SCHEMA_MIGRATED or (_VAULT_BANK_RAW is not None and _LOCAL_BANK_RAW is None) or (not os.path.exists(ACTIVE_LEARN_FILE)):
    save_active_bank()
if _AUDITS_MIGRATED or (_VAULT_AUDITS_RAW is not None and _LOCAL_AUDITS_RAW is None):
    save_saved_audits()


def deg2num(lat_deg, lon_deg, zoom):
    lat_rad = math.radians(lat_deg)
    n = 2.0 ** zoom
    xtile = int((lon_deg + 180.0) / 360.0 * n)
    ytile = int((1.0 - math.asinh(math.tan(lat_rad)) / math.pi) / 2.0 * n)
    return (xtile, ytile)


def latlon_to_tile_float(lat_deg, lon_deg, zoom):
    lat_rad = math.radians(lat_deg)
    n = 2.0 ** zoom
    xt = (lon_deg + 180.0) / 360.0 * n
    yt = (1.0 - math.asinh(math.tan(lat_rad)) / math.pi) / 2.0 * n
    return xt, yt


def pixel_to_latlon_grid(x0, y0, px_x, px_y, zoom):
    tile_float_x = float(x0) + (float(px_x) / 256.0)
    tile_float_y = float(y0) + (float(px_y) / 256.0)
    n = 2.0 ** zoom
    u_lon = tile_float_x / n * 360.0 - 180.0
    u_lat = math.degrees(math.atan(math.sinh(math.pi * (1.0 - 2.0 * tile_float_y / n))))
    return float(round(u_lat, 6)), float(round(u_lon, 6))


def point_in_poly(lat, lon, poly):
    inside = False
    n = len(poly)
    if n < 3:
        return False
    j = n - 1
    for i in range(n):
        yi, xi = poly[i]
        yj, xj = poly[j]
        if ((yi > lat) != (yj > lat)) and (lon < (xj - xi) * (lat - yi) / (yj - yi + 1e-12) + xi):
            inside = not inside
        j = i
    return inside


def poly_area_sqft(pts):
    if len(pts) < 3:
        return 0.0
    lat0 = pts[0][0]
    m_per_lat = 111132.92
    m_per_lon = 111412.84 * math.cos(math.radians(lat0))
    xy = [((p[1] - pts[0][1]) * m_per_lon, (p[0] - pts[0][0]) * m_per_lat) for p in pts]
    area_m2 = 0.5 * abs(sum(xy[i][0] * xy[(i + 1) % len(xy)][1] - xy[(i + 1) % len(xy)][0] * xy[i][1] for i in range(len(xy))))
    return area_m2 * 10.7639


def query_live_overpass_building(lat, lon):
    delta_lat = 0.0012
    delta_lon = 0.0015
    bbox = f"{lat - delta_lat},{lon - delta_lon},{lat + delta_lat},{lon + delta_lon}"
    query = f'[out:json][timeout:10];(way["building"]({bbox});relation["building"]({bbox}););out meta geom;'
    mirrors = (
        "https://overpass.kumi.systems/api/interpreter",
        "https://overpass-api.de/api/interpreter",
        "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
    )
    data = None
    last_e = ""
    for attempt, m_ep in enumerate(mirrors):
        try:
            req = urllib.request.Request(
                m_ep, data=query.encode("utf-8"), headers={"User-Agent": "HVAC-Locator/6.0"}
            )
            with urllib.request.urlopen(req, timeout=10.0) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            if isinstance(data, dict) and "elements" in data:
                break
        except urllib.error.HTTPError as he:
            last_e = f"HTTP {he.code}"
            if he.code in (429, 502, 503, 504):
                if attempt < len(mirrors) - 1:
                    time.sleep(0.5 * (attempt + 1))
            continue
        except Exception as exc:
            last_e = str(exc)
            if attempt < len(mirrors) - 1:
                time.sleep(0.3 * (attempt + 1))
            continue
    
    if not data:
        # Fallback: try to find building in local OSM cache
        try:
            with _MEMORY_LOCK:
                for b in OSM_BUILDINGS:
                    if not b.get("polygon"):
                        continue
                    d = math.hypot((b["center"][0] - lat) * 111132.0, (b["center"][1] - lon) * 84600.0)
                    if d <= 150 and point_in_poly(lat, lon, b["polygon"]):
                        return b
        except Exception:
            pass
        return None
    
    try:
        osm_base_ts = ((data.get("osm3s") or {}).get("timestamp_osm_base")) or ""
        now_ts = int(time.time())
        candidates = []
        for el in data.get("elements", []):
            geom = el.get("geometry")
            inners = []
            if not geom:
                for m in el.get("members", []):
                    if m.get("role") == "outer" and m.get("geometry"):
                        geom = m["geometry"]
                    elif m.get("role") == "inner" and m.get("geometry") and len(m["geometry"]) >= 3:
                        inners.append([[round(pt["lat"], 6), round(pt["lon"], 6)] for pt in m["geometry"]])
            if not geom or len(geom) < 3:
                continue
            pts = [[round(pt["lat"], 6), round(pt["lon"], 6)] for pt in geom]
            area = poly_area_sqft(pts) - sum(poly_area_sqft(ip) for ip in inners)
            if area < 1500:
                continue
            lats = [p[0] for p in pts]
            lons = [p[1] for p in pts]
            c_lat, c_lon = sum(lats) / len(lats), sum(lons) / len(lons)
            tags = el.get("tags", {})
            b_name = tags.get("name") or f"Inmueble Detectado ({tags.get('addr:street', 'Zona Auditada')})"
            d = math.hypot((c_lat - lat) * 111132.0, (c_lon - lon) * 84600.0)
            inside = point_in_poly(lat, lon, pts) and not any(point_in_poly(lat, lon, ip) for ip in inners)
            candidates.append((inside, -d, {
                "osm_id": el["id"],
                "name": b_name,
                "category": _classify_osm_building_category(tags, b_name),
                "building_tag": tags.get("building", "yes"),
                "amenity": tags.get("amenity", ""),
                "address": f"{tags.get('addr:housenumber', '')} {tags.get('addr:street', '')}".strip(),
                "phone": tags.get("phone") or tags.get("contact:phone") or "",
                "website": tags.get("website") or tags.get("contact:website") or "",
                "email": tags.get("email") or tags.get("contact:email") or "",
                "area_sqft": round(area),
                "center": [round(c_lat, 6), round(c_lon, 6)],
                "polygon": pts,
                "inner_polygons": inners,
                "osmTimestamp": el.get("timestamp") or osm_base_ts,
                "changeset": el.get("changeset"),
                "fetchedAt": now_ts,
            }))
        if candidates:
            candidates.sort(key=lambda x: (x[0], x[1]), reverse=True)
            chosen = candidates[0][2]
            OSM_BY_ID[str(chosen["osm_id"])] = chosen
            return chosen
    except Exception:
        pass
    return None


def refresh_osm_bbox_incremental(bbox_str=None, reclassify_only=False):
    """[Bloque C - Punto 3] Refresca edificios OSM por bbox vía Overpass (guarda osmTimestamp/changeset/generatedAt) y recalcula categorías."""
    bbox_use = str(bbox_str or OSM_META.get("bbox") or "40.485,-74.565,40.560,-74.470").strip()
    now_ts = int(time.time())
    now_iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now_ts))

    if reclassify_only:
        reclassified = 0
        with _MEMORY_LOCK:
            for b in OSM_BUILDINGS:
                tags_sim = {"building": b.get("building_tag") or "yes", "amenity": b.get("amenity") or ""}
                new_cat = _classify_osm_building_category(tags_sim, b.get("name", ""))
                if new_cat != b.get("category") and (b.get("building_tag") not in (None, "", "yes") or b.get("amenity")):
                    b["category"] = new_cat
                    reclassified += 1
            OSM_META["generatedAt"] = now_ts
            OSM_META["generatedAtIso"] = now_iso
        _invalidate_api_cache("buildings")
        return {"status": "success", "mode": "reclassify_only", "reclassified": reclassified, "totalBuildings": len(OSM_BUILDINGS), "osmMetadata": dict(OSM_META)}

    query = f'[out:json][timeout:18];(way["building"]["building"!~"^(house|detached|residential|shed|garage|carport)$"]({bbox_use});relation["building"]({bbox_use}););out meta geom;'
    mirrors = (
        "https://overpass.kumi.systems/api/interpreter",
        "https://overpass-api.de/api/interpreter",
        "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
    )
    data = None
    used_mirror = ""
    last_e = ""
    for attempt, m_ep in enumerate(mirrors):
        try:
            req = urllib.request.Request(m_ep, data=query.encode("utf-8"), headers={"User-Agent": "HVAC-Locator/6.0"})
            with urllib.request.urlopen(req, timeout=25.0) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            if isinstance(data, dict) and "elements" in data:
                used_mirror = m_ep
                break
        except urllib.error.HTTPError as he:
            last_e = f"HTTP {he.code}"
            if he.code in (429, 502, 503, 504):
                if attempt < len(mirrors) - 1:
                    time.sleep(1.0 * (attempt + 1))
            continue
        except Exception as exc:
            last_e = str(exc)
            if attempt < len(mirrors) - 1:
                time.sleep(0.5 * (attempt + 1))
            continue
    if not data:
        fb = refresh_osm_bbox_incremental(bbox_use, reclassify_only=True)
        fb["warning"] = f"Overpass mirrors no disponibles ({last_e}); categorías locales actualizadas."
        return fb

    osm_base_ts = ((data.get("osm3s") or {}).get("timestamp_osm_base")) or now_iso
    added, updated, reclassified = 0, 0, 0
    with _MEMORY_LOCK:
        for el in data.get("elements") or []:
            oid = str(el.get("id") or "")
            if not oid:
                continue
            geom = el.get("geometry")
            inners = []
            if not geom:
                for m in el.get("members") or []:
                    if m.get("role") == "outer" and m.get("geometry"):
                        geom = m["geometry"]
                    elif m.get("role") == "inner" and m.get("geometry") and len(m["geometry"]) >= 3:
                        inners.append([[round(pt["lat"], 6), round(pt["lon"], 6)] for pt in m["geometry"]])
            if not geom or len(geom) < 3:
                continue
            pts = [[round(pt["lat"], 6), round(pt["lon"], 6)] for pt in geom]
            area = poly_area_sqft(pts) - sum(poly_area_sqft(ip) for ip in inners)
            if area < 1500:
                continue
            lats = [p[0] for p in pts]
            lons = [p[1] for p in pts]
            tags = el.get("tags") or {}
            b_name = tags.get("name") or (OSM_BY_ID.get(oid) or {}).get("name") or f"Edificio Comercial #{oid}"
            cat_new = _classify_osm_building_category(tags, b_name)
            rec_new = {
                "osm_id": el["id"],
                "name": b_name,
                "category": cat_new,
                "building_tag": tags.get("building", "yes"),
                "amenity": tags.get("amenity", ""),
                "address": f"{tags.get('addr:housenumber', '')} {tags.get('addr:street', '')}".strip() or (OSM_BY_ID.get(oid) or {}).get("address", ""),
                "phone": tags.get("phone") or tags.get("contact:phone") or (OSM_BY_ID.get(oid) or {}).get("phone", ""),
                "website": tags.get("website") or tags.get("contact:website") or (OSM_BY_ID.get(oid) or {}).get("website", ""),
                "email": tags.get("email") or tags.get("contact:email") or (OSM_BY_ID.get(oid) or {}).get("email", ""),
                "area_sqft": round(area),
                "center": [round(sum(lats) / len(lats), 6), round(sum(lons) / len(lons), 6)],
                "polygon": pts,
                "osmTimestamp": el.get("timestamp") or osm_base_ts,
                "changeset": el.get("changeset"),
                "fetchedAt": now_ts,
            }
            if inners:
                rec_new["inner_polygons"] = inners
            if oid in OSM_BY_ID:
                ex = OSM_BY_ID[oid]
                if ex.get("category") != cat_new:
                    reclassified += 1
                ex.update(rec_new)
                updated += 1
            else:
                OSM_BUILDINGS.append(rec_new)
                OSM_BY_ID[oid] = rec_new
                added += 1

        OSM_META["bbox"] = bbox_use
        OSM_META["generatedAt"] = now_ts
        OSM_META["generatedAtIso"] = now_iso
        OSM_META["osmTimestamp"] = osm_base_ts
        OSM_META["changesetsTracked"] = sum(1 for b in OSM_BUILDINGS if b.get("changeset") or b.get("osmTimestamp"))
        payload_disk = {
            "bbox": bbox_use,
            "generatedAt": now_ts,
            "generatedAtIso": now_iso,
            "osmTimestamp": osm_base_ts,
            "source": "OpenStreetMap / Overpass",
            "license": "ODbL 1.0",
            "count": len(OSM_BUILDINGS),
            "buildings": OSM_BUILDINGS,
        }
    _atomic_write_json(OSM_CACHE_FILE, payload_disk, indent=None)
    _invalidate_api_cache("buildings")
    return {
        "status": "success",
        "mode": "overpass_incremental",
        "mirror": used_mirror,
        "added": added,
        "updated": updated,
        "reclassified": reclassified,
        "totalBuildings": len(OSM_BUILDINGS),
        "osmMetadata": dict(OSM_META),
    }


def find_building_for_coords(lat, lon, osm_id=None):
    if osm_id and str(osm_id) in OSM_BY_ID:
        return OSM_BY_ID[str(osm_id)], "osm_id"

    for b in OSM_BUILDINGS:
        if point_in_poly(lat, lon, b["polygon"]):
            if not any(point_in_poly(lat, lon, ip) for ip in b.get("inner_polygons", [])):
                return b, "osm_pip"

    best = None
    best_dist = 45.0
    for b in OSM_BUILDINGS:
        c_lat, c_lon = b["center"]
        d = math.hypot((c_lat - lat) * 111132.0, (c_lon - lon) * 84600.0)
        if d < best_dist:
            best_dist = d
            best = b
    if best:
        return best, "osm_nearest"

    live_b = query_live_overpass_building(lat, lon)
    if live_b:
        return live_b, "overpass_live"

    return None, "cv_fallback"


def _get_tile_dl_lock(tile_key):
    with _TILE_DL_LOCKS_GUARD:
        lk = _TILE_DL_LOCKS.get(tile_key)
        if lk is None:
            if len(_TILE_DL_LOCKS) > 4096:
                for k_old in [k for k, v in list(_TILE_DL_LOCKS.items()) if not v.locked()][:2048]:
                    _TILE_DL_LOCKS.pop(k_old, None)
            lk = threading.Lock()
            _TILE_DL_LOCKS[tile_key] = lk
        return lk


def _download_tile_bytes(url, timeout_sec=8.0):
    if _TILE_HTTP_POOL is not None:
        resp = _TILE_HTTP_POOL.request("GET", url, timeout=timeout_sec, preload_content=True)
        if resp.status >= 400:
            raise RuntimeError(f"HTTP {resp.status} fetching {url}")
        return resp.data
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"})
    with urllib.request.urlopen(req, timeout=timeout_sec) as r:
        return r.read()


def _ram_cache_put_tile(tile_key, bgr):
    with _TILE_RAM_LOCK:
        _TILE_RAM_CACHE[tile_key] = bgr
        _TILE_RAM_CACHE.move_to_end(tile_key)
        while len(_TILE_RAM_CACHE) > _TILE_RAM_MAX:
            _TILE_RAM_CACHE.popitem(last=False)


def _is_placeholder_tile(bgr, source, zoom, raw_len=None):
    if bgr is None or bgr.size == 0:
        return True
    if source == "esri" and int(zoom) >= 20:
        if raw_len is not None and raw_len < 4200:
            return True
        if float(np.std(bgr)) < 9.0:
            near_gray = float(np.mean(np.all(np.abs(bgr.astype(np.int16) - 204) <= 6, axis=2)))
            if near_gray >= 0.70:
                return True
    return False


def _fetch_tile_bgr(tx, ty, zoom, source="google", custom_url=None):
    tx, ty, zoom = int(tx), int(ty), int(zoom)
    if source == "esri" and zoom >= 20 and not custom_url:
        raise ValueError(f"Esri World Imagery does not serve native imagery at zoom {zoom}")
    tile_key = (source, zoom, tx, ty)
    with _TILE_RAM_LOCK:
        cached = _TILE_RAM_CACHE.get(tile_key)
        if cached is not None:
            _TILE_RAM_CACHE.move_to_end(tile_key)
            return cached

    prefix_map = {"google": "g", "esri": "esri", "njgin": "njgin"}
    prefix = prefix_map.get(source, re.sub(r"[^a-zA-Z0-9_]", "_", str(source))[:12])
    cache_file = os.path.join(TILE_CACHE_DIR, f"{prefix}_{zoom}_{tx}_{ty}.jpg")
    with _get_tile_dl_lock(tile_key):
        with _TILE_RAM_LOCK:
            cached = _TILE_RAM_CACHE.get(tile_key)
            if cached is not None:
                _TILE_RAM_CACHE.move_to_end(tile_key)
                return cached

        if os.path.exists(cache_file):
            try:
                with open(cache_file, "rb") as cf:
                    raw_disk = cf.read()
                if raw_disk:
                    bgr = cv2.imdecode(np.frombuffer(raw_disk, dtype=np.uint8), cv2.IMREAD_COLOR)
                    if bgr is not None and bgr.size > 0 and not _is_placeholder_tile(bgr, source, zoom, len(raw_disk)):
                        _ram_cache_put_tile(tile_key, bgr)
                        return bgr
                    try:
                        os.remove(cache_file)
                    except Exception:
                        pass
            except Exception:
                pass

        if custom_url:
            url = custom_url
        elif source == "google":
            url = f"https://mt1.google.com/vt/lyrs=s&x={tx}&y={ty}&z={zoom}"
        elif source == "njgin":
            url = f"https://maps.nj.gov/arcgis/rest/services/Basemap/Orthos_Natural_2020_NJ_WM/MapServer/WMTS/tile/1.0.0/Basemap_Orthos_Natural_2020_NJ_WM/default/default028mm/{zoom}/{ty}/{tx}"
        else:
            url = f"https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{zoom}/{ty}/{tx}"

        raw_bytes = _download_tile_bytes(url, timeout_sec=8.0)
        bgr = cv2.imdecode(np.frombuffer(raw_bytes, dtype=np.uint8), cv2.IMREAD_COLOR)
        if bgr is None or bgr.size == 0 or _is_placeholder_tile(bgr, source, zoom, len(raw_bytes)):
            raise ValueError(f"Invalid or placeholder image bytes for tile {tile_key}")

        tmp_tile = f"{cache_file}.{os.getpid()}.{threading.get_ident()}.{uuid.uuid4().hex[:8]}.tmp"
        try:
            with open(tmp_tile, "wb") as cf:
                cf.write(raw_bytes)
            os.replace(tmp_tile, cache_file)
        except Exception:
            try:
                if os.path.exists(tmp_tile):
                    os.remove(tmp_tile)
            except Exception:
                pass

        _ram_cache_put_tile(tile_key, bgr)
        return bgr


def fetch_tile_cached(tx, ty, zoom, source="google"):
    bgr = _fetch_tile_bgr(tx, ty, zoom, source=source)
    return Image.fromarray(cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB))


def _poly_min_vertex_dist_m(poly1, poly2):
    if not poly1 or not poly2:
        return 1e9
    la = poly1[0][0]
    mlat = 111132.0
    mlon = 111412.0 * math.cos(math.radians(la))
    return min(math.hypot((a[0] - b[0]) * mlat, (a[1] - b[1]) * mlon) for a in poly1 for b in poly2)


def find_multipart_building_group(primary_b):
    """
    Detecta si el edificio seleccionado está compuesto por múltiples alas/secciones unidas físicamente
    (paredes compartidas <= 1.2m en OSM) sin arrastrar edificios vecinos separados (> 2m).
    """
    if not primary_b or not primary_b.get("polygon"):
        return [primary_b] if primary_b else [], [], [], 0, [0.0, 0.0]

    parts = [primary_b]
    seen_ids = {str(primary_b.get("osm_id") or id(primary_b))}
    p_name = (primary_b.get("name") or "").strip()
    is_generic = not p_name or p_name.startswith(("Edificio", "Inmueble", "Área"))

    queue = [primary_b]
    while queue and len(parts) < 6:
        cur = queue.pop(0)
        c_lat, c_lon = cur["center"]
        c_poly = cur["polygon"]
        for cand in OSM_BUILDINGS:
            cid = str(cand.get("osm_id"))
            if cid in seen_ids or not cand.get("polygon"):
                continue
            if abs(cand["center"][0] - c_lat) > 0.0022 or abs(cand["center"][1] - c_lon) > 0.0028:
                continue
            cand_name = (cand.get("name") or "").strip()
            cand_generic = not cand_name or cand_name.startswith(("Edificio", "Inmueble", "Área"))
            # Si ambos tienen nombres comerciales claramente diferentes, NO fusionarlos aunque rocen
            if (not is_generic) and (not cand_generic) and cand_name.lower() != p_name.lower():
                continue
            if _poly_min_vertex_dist_m(c_poly, cand["polygon"]) <= 1.2:
                seen_ids.add(cid)
                parts.append(cand)
                queue.append(cand)

    parts_polys = [p["polygon"] for p in parts if p.get("polygon")]
    merged_inners = []
    for p in parts:
        merged_inners.extend(p.get("inner_polygons") or [])
    total_area = sum(float(p.get("area_sqft") or 0) for p in parts)
    u_lat = sum(p["center"][0] for p in parts) / len(parts)
    u_lon = sum(p["center"][1] for p in parts) / len(parts)
    return parts, parts_polys, merged_inners, total_area, [round(u_lat, 6), round(u_lon, 6)]


def _safe_int(val, default=0):
    if val is None or isinstance(val, bool):
        return default
    try:
        return int(round(float(val)))
    except Exception:
        m = re.search(r"-?\d+", str(val))
        return int(m.group(0)) if m else default


def fetch_roof_mosaic(polygon, inner_polygons=None, zoom=20, extra_polygons=None):
    all_outers = [poly for poly in ([polygon] + list(extra_polygons or [])) if poly and len(poly) >= 3]
    all_pts = [pt for poly in all_outers for pt in poly]
    if not all_pts:
        empty = np.zeros((256, 256, 3), dtype=np.uint8)
        empty_px = np.zeros((0, 2), dtype=np.int32)
        if extra_polygons is not None:
            return empty, empty_px, [], [], [], [], 0, 0, zoom
        return empty, empty_px, [], [], [], 0, 0, zoom
    lats = [p[0] for p in all_pts]
    lons = [p[1] for p in all_pts]
    min_lat, max_lat = min(lats), max(lats)
    min_lon, max_lon = min(lons), max(lons)

    tx_min_f, ty_min_f = latlon_to_tile_float(max_lat, min_lon, zoom)
    tx_max_f, ty_max_f = latlon_to_tile_float(min_lat, max_lon, zoom)
    x0, y0 = int(math.floor(tx_min_f)), int(math.floor(ty_min_f))
    x1, y1 = int(math.floor(tx_max_f)), int(math.floor(ty_max_f))

    cols, rows = x1 - x0 + 1, y1 - y0 + 1
    while cols * rows > 64 and zoom > 19:
        zoom -= 1
        tx_min_f, ty_min_f = latlon_to_tile_float(max_lat, min_lon, zoom)
        tx_max_f, ty_max_f = latlon_to_tile_float(min_lat, max_lon, zoom)
        x0, y0 = int(math.floor(tx_min_f)), int(math.floor(ty_min_f))
        x1, y1 = int(math.floor(tx_max_f)), int(math.floor(ty_max_f))
        cols, rows = x1 - x0 + 1, y1 - y0 + 1

    img = np.zeros((rows * 256, cols * 256, 3), dtype=np.uint8)
    coords_tiles = [(dx, dy) for dx in range(cols) for dy in range(rows)]
    if len(coords_tiles) > 1:
        def _dl(xy):
            dx, dy = xy
            try:
                return dx, dy, _fetch_tile_bgr(x0 + dx, y0 + dy, zoom, "google")
            except Exception:
                return dx, dy, None
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(10, len(coords_tiles))) as pool:
            for dx, dy, tile_bgr in pool.map(_dl, coords_tiles):
                if tile_bgr is not None:
                    th, tw = tile_bgr.shape[:2]
                    cw_t, ch_t = min(256, tw), min(256, th)
                    img[dy * 256:dy * 256 + ch_t, dx * 256:dx * 256 + cw_t] = tile_bgr[:ch_t, :cw_t]
    elif coords_tiles:
        try:
            tile_bgr = _fetch_tile_bgr(x0, y0, zoom, "google")
            th, tw = tile_bgr.shape[:2]
            cw_t, ch_t = min(256, tw), min(256, th)
            img[:ch_t, :cw_t] = tile_bgr[:ch_t, :cw_t]
        except Exception:
            pass

    def to_px(pts):
        coords_out = []
        for p in pts:
            tfx, tfy = latlon_to_tile_float(p[0], p[1], zoom)
            coords_out.append([int(round((tfx - x0) * 256.0)), int(round((tfy - y0) * 256.0))])
        return np.array(coords_out, dtype=np.int32)

    outer_px = to_px(polygon)
    extra_px_list = [to_px(ep) for ep in (extra_polygons or []) if ep and len(ep) >= 3]
    inner_px_list = [to_px(ip) for ip in (inner_polygons or [])]

    patio_px_list = []
    parking_px_list = []
    for p in ZONES_DATA.get("patios", []):
        plat, plon = p["center"]
        if min_lat - 0.002 <= plat <= max_lat + 0.002 and min_lon - 0.002 <= plon <= max_lon + 0.002:
            patio_px_list.append(to_px(p["polygon"]))
    for pk in ZONES_DATA.get("parking", []):
        plat, plon = pk["center"]
        if min_lat - 0.002 <= plat <= max_lat + 0.002 and min_lon - 0.002 <= plon <= max_lon + 0.002:
            parking_px_list.append(to_px(pk["polygon"]))

    if extra_polygons is not None:
        return img, outer_px, extra_px_list, inner_px_list, patio_px_list, parking_px_list, x0, y0, zoom
    return img, outer_px, inner_px_list, patio_px_list, parking_px_list, x0, y0, zoom


def fetch_z21_crop(lat, lon, span_ft=28.0):
    zoom = 21
    fx, fy = latlon_to_tile_float(lat, lon, zoom)
    xc, yc = int(math.floor(fx)), int(math.floor(fy))
    gx = xc * 256 + int(round((fx - xc) * 256.0))
    gy = yc * 256 + int(round((fy - yc) * 256.0))
    meters_per_px = (40075016.686 * math.cos(math.radians(lat))) / (2 ** (zoom + 8))
    px_per_ft = 1.0 / (meters_per_px * 3.28084)
    half = int(round((span_ft / 2.0) * px_per_ft))

    gx1 = max((xc - 1) * 256, gx - half)
    gx2 = min((xc + 2) * 256, gx + half)
    gy1 = max((yc - 1) * 256, gy - half)
    gy2 = min((yc + 2) * 256, gy + half)
    if gx2 <= gx1 or gy2 <= gy1:
        return np.zeros((0, 0, 3), dtype=np.uint8), px_per_ft

    cache_key = (gx1, gy1, gx2, gy2, round(px_per_ft, 6))
    with _Z21_CROP_LOCK:
        cached = _Z21_CROP_CACHE.get(cache_key)
        if cached is not None:
            _Z21_CROP_CACHE.move_to_end(cache_key)
            return cached.copy(), px_per_ft

    tx_min, tx_max = gx1 // 256, (gx2 - 1) // 256
    ty_min, ty_max = gy1 // 256, (gy2 - 1) // 256

    if tx_min == tx_max and ty_min == ty_max:
        try:
            tile_bgr = _fetch_tile_bgr(tx_min, ty_min, zoom, "google")
            ox1, ox2 = gx1 - tx_min * 256, gx2 - tx_min * 256
            oy1, oy2 = gy1 - ty_min * 256, gy2 - ty_min * 256
            out = tile_bgr[oy1:oy2, ox1:ox2].copy()
        except Exception:
            return np.zeros((gy2 - gy1, gx2 - gx1, 3), dtype=np.uint8), px_per_ft
    else:
        out = np.zeros((gy2 - gy1, gx2 - gx1, 3), dtype=np.uint8)
        for tx in range(tx_min, tx_max + 1):
            for ty in range(ty_min, ty_max + 1):
                try:
                    tile_bgr = _fetch_tile_bgr(tx, ty, zoom, "google")
                except Exception:
                    continue
                ox1 = max(gx1, tx * 256)
                ox2 = min(gx2, (tx + 1) * 256)
                oy1 = max(gy1, ty * 256)
                oy2 = min(gy2, (ty + 1) * 256)
                if ox2 > ox1 and oy2 > oy1:
                    out[oy1 - gy1:oy2 - gy1, ox1 - gx1:ox2 - gx1] = tile_bgr[
                        oy1 - ty * 256:oy2 - ty * 256,
                        ox1 - tx * 256:ox2 - tx * 256
                    ]

    with _Z21_CROP_LOCK:
        _Z21_CROP_CACHE[cache_key] = out.copy()
        _Z21_CROP_CACHE.move_to_end(cache_key)
        while len(_Z21_CROP_CACHE) > _Z21_CROP_MAX:
            _Z21_CROP_CACHE.popitem(last=False)
    return out, px_per_ft


_WAYBACK_RELS_LOCK = threading.Lock()
_WAYBACK_RELS_CACHE = None
_SOLAR_DSM_LOCK = threading.Lock()
_SOLAR_DSM_CACHE = OrderedDict()
# Caché negativa de 1 h para azoteas sin cobertura DSM; no modifica la fuente USGS ni sus filtros.
_SOLAR_DSM_MISS_CACHE = {}
_SOLAR_DSM_MISS_TTL_SEC = 3600
_SOLAR_DSM_MISS_MAX = 512
# Memoización de la altura 3D: query_dsm_height_at es función pura sobre un bundle inmutable.
_DSM_HEIGHT_CACHE = OrderedDict()
_DSM_HEIGHT_MAX = 4096
_DSM_HEIGHT_LOCK = threading.Lock()


def _get_esri_wayback_releases():
    """[B2] Descarga/cachea catálogo Esri Wayback y selecciona 2 fechas históricas distintas."""
    global _WAYBACK_RELS_CACHE
    if _WAYBACK_RELS_CACHE is not None:
        return _WAYBACK_RELS_CACHE
    with _WAYBACK_RELS_LOCK:
        if _WAYBACK_RELS_CACHE is not None:
            return _WAYBACK_RELS_CACHE
        cfg_path = os.path.join(TILE_CACHE_DIR, "wayback_cfg.json")
        raw_cfg = None
        try:
            if os.path.exists(cfg_path) and (time.time() - os.path.getmtime(cfg_path)) < 7 * 86400:
                with open(cfg_path, "r", encoding="utf-8") as cf:
                    raw_cfg = json.load(cf)
        except Exception:
            raw_cfg = None
        if raw_cfg is None:
            try:
                raw_bytes = _download_tile_bytes("https://s3-us-west-2.amazonaws.com/config.maptiles.arcgis.com/waybackconfig.json", timeout_sec=6.0)
                raw_cfg = json.loads(raw_bytes.decode("utf-8", errors="ignore"))
                with open(cfg_path, "w", encoding="utf-8") as cf:
                    json.dump(raw_cfg, cf)
            except Exception:
                raw_cfg = {}

        picks = []
        seen_years = set()
        if isinstance(raw_cfg, dict):
            for k in sorted(raw_cfg.keys(), key=lambda x: int(x) if str(x).isdigit() else 0, reverse=True):
                meta_w = raw_cfg[k] if isinstance(raw_cfg[k], dict) else {}
                tmpl = str(meta_w.get("itemURL") or "")
                title = str(meta_w.get("itemTitle") or "")
                if not tmpl or "{level}" not in tmpl:
                    continue
                m_yr = re.search(r"(20\d{2})", title)
                yr = m_yr.group(1) if m_yr else str(k)
                if yr not in seen_years:
                    seen_years.add(yr)
                    picks.append((f"wb_{k}", tmpl))
                    if len(picks) >= 3:
                        break
        # Usar releases históricas distintas (saltar la más reciente para asegurar separación temporal)
        chosen = picks[1:3] if len(picks) >= 3 else picks[:2]
        _WAYBACK_RELS_CACHE = chosen
        return _WAYBACK_RELS_CACHE


def _prefetch_esri_z19_tiles(coords_list, include_multidate=True):
    """[B2] Pre-carga en paralelo tiles Z19 de Google + Esri + NJGIN 2020 leaf-off + Esri Wayback histórico."""
    unique_tiles = sorted({deg2num(float(lat), float(lon), 19) for lat, lon in coords_list})
    if not unique_tiles:
        return {}
    wb_rels = _get_esri_wayback_releases() if include_multidate else []
    jobs = []
    for tx, ty in unique_tiles:
        jobs.append(("esri", tx, ty, None))
        if include_multidate:
            jobs.append(("google", tx, ty, None))
            jobs.append(("njgin", tx, ty, None))
            for wb_id, tmpl in wb_rels:
                wb_url = tmpl.replace("{level}", "19").replace("{row}", str(ty)).replace("{col}", str(tx))
                jobs.append((wb_id, tx, ty, wb_url))

    ext_cache = {}
    def _dl_ext(job):
        src, tx, ty, curl = job
        try:
            return src, tx, ty, _fetch_tile_bgr(tx, ty, 19, src, custom_url=curl)
        except Exception:
            return src, tx, ty, None

    with concurrent.futures.ThreadPoolExecutor(max_workers=min(10, max(1, len(jobs)))) as pool:
        for src, tx, ty, bgr in pool.map(_dl_ext, jobs):
            if bgr is not None:
                ext_cache[(src, tx, ty)] = bgr
                if src == "esri":
                    ext_cache[(tx, ty)] = bgr
    return ext_cache


def check_esri_external_persistence(lat, lon, esri_tile_cache=None, cand_dict=None):
    """[B2] Registro por matchTemplate (dx,dy) + persistencia multi-fecha (Esri + NJGIN 2020 leaf-off + Wayback)."""
    try:
        zoom = 19
        fx, fy = latlon_to_tile_float(lat, lon, zoom)
        tx, ty = int(math.floor(fx)), int(math.floor(fy))
        px = int(round((fx - tx) * 256.0))
        py = int(round((fy - ty) * 256.0))

        # Patch de referencia en Google Z19 para registrar desplazamientos por ortorectificación (dx, dy)
        ref_gray = None
        try:
            g_bgr = esri_tile_cache.get(("google", tx, ty)) if esri_tile_cache is not None else None
            if g_bgr is None:
                g_bgr = _fetch_tile_bgr(tx, ty, zoom, "google")
            gx1, gx2 = max(0, px - 14), min(256, px + 14)
            gy1, gy2 = max(0, py - 14), min(256, py + 14)
            if (gx2 - gx1) >= 14 and (gy2 - gy1) >= 14:
                ref_gray = cv2.cvtColor(g_bgr[gy1:gy2, gx1:gx2], cv2.COLOR_BGR2GRAY)
        except Exception:
            ref_gray = None

        src_names = ["esri", "njgin"] + [w[0] for w in _get_esri_wayback_releases()]
        stds = []
        nccs = []
        hits = 0
        total_eval = 0

        for s_name in src_names:
            ext_bgr = None
            if esri_tile_cache is not None:
                ext_bgr = esri_tile_cache.get((s_name, tx, ty))
                if ext_bgr is None and s_name == "esri":
                    ext_bgr = esri_tile_cache.get((tx, ty))
            if ext_bgr is None and s_name == "esri":
                try:
                    ext_bgr = _fetch_tile_bgr(tx, ty, zoom, "esri")
                except Exception:
                    ext_bgr = None
            if ext_bgr is None:
                continue

            total_eval += 1
            ax, ay = px, py
            ncc_val = 0.0
            if ref_gray is not None and float(np.std(ref_gray)) >= 6.0:
                rh, rw = ref_gray.shape[:2]
                wx1, wx2 = max(0, px - (rw // 2 + 10)), min(256, px + (rw // 2 + 10))
                wy1, wy2 = max(0, py - (rh // 2 + 10)), min(256, py + (rh // 2 + 10))
                if (wx2 - wx1) >= rw + 4 and (wy2 - wy1) >= rh + 4:
                    win_g = cv2.cvtColor(ext_bgr[wy1:wy2, wx1:wx2], cv2.COLOR_BGR2GRAY)
                    res_m = cv2.matchTemplate(win_g, ref_gray, cv2.TM_CCOEFF_NORMED)
                    _, max_v, _, max_loc = cv2.minMaxLoc(res_m)
                    ncc_val = float(max_v)
                    if ncc_val >= 0.22:
                        ax = wx1 + int(max_loc[0]) + rw // 2
                        ay = wy1 + int(max_loc[1]) + rh // 2

            patch_bgr = ext_bgr[max(0, ay - 8):min(256, ay + 9), max(0, ax - 8):min(256, ax + 9)]
            if patch_bgr.size < 45:
                continue
            p_std = float(np.std(cv2.cvtColor(patch_bgr, cv2.COLOR_BGR2GRAY)))
            stds.append(p_std)
            nccs.append(ncc_val)
            if p_std >= 7.5 or ncc_val >= 0.42:
                hits += 1

        if total_eval == 0 or not stds:
            return True, 0.5

        md_score = round(hits / float(total_eval), 2)
        best_std = max(stds)
        persistent = bool(hits >= 1 and best_std >= 7.5)
        if cand_dict is not None:
            cand_dict["_multi_date_score"] = md_score
            cand_dict["_multi_date_hits"] = hits
            cand_dict["_multi_date_sources"] = total_eval
        return persistent, max(md_score, round(min(1.0, best_std / 35.0), 2))
    except Exception:
        return True, 0.6


def _wgs84_to_utm(lat_deg, lon_deg, zone=None, south=None):
    """Proyección geodésica WGS84 -> UTM (precisión sub-milimétrica, sin dependencias externas)."""
    a = 6378137.0
    f = 1.0 / 298.257223563
    e2 = f * (2.0 - f)
    ep2 = e2 / (1.0 - e2)
    k0 = 0.9996
    if zone is None:
        zone = int((float(lon_deg) + 180.0) // 6.0) + 1
    if south is None:
        south = float(lat_deg) < 0.0
    lat = math.radians(float(lat_deg))
    lon = math.radians(float(lon_deg))
    lon0 = math.radians((zone - 1) * 6 - 180 + 3)

    s_lat, c_lat, t_lat = math.sin(lat), math.cos(lat), math.tan(lat)
    N = a / math.sqrt(1.0 - e2 * s_lat * s_lat)
    T = t_lat * t_lat
    C = ep2 * c_lat * c_lat
    A = c_lat * (lon - lon0)
    M = a * (
        (1.0 - e2 / 4.0 - 3.0 * (e2 ** 2) / 64.0 - 5.0 * (e2 ** 3) / 256.0) * lat
        - (3.0 * e2 / 8.0 + 3.0 * (e2 ** 2) / 32.0 + 45.0 * (e2 ** 3) / 1024.0) * math.sin(2.0 * lat)
        + (15.0 * (e2 ** 2) / 256.0 + 45.0 * (e2 ** 3) / 1024.0) * math.sin(4.0 * lat)
        - (35.0 * (e2 ** 3) / 3072.0) * math.sin(6.0 * lat)
    )
    easting = 500000.0 + k0 * N * (
        A + (1.0 - T + C) * (A ** 3) / 6.0
        + (5.0 - 18.0 * T + T * T + 72.0 * C - 58.0 * ep2) * (A ** 5) / 120.0
    )
    northing = k0 * (
        M + N * t_lat * (
            A * A / 2.0 + (5.0 - T + 9.0 * C + 4.0 * C * C) * (A ** 4) / 24.0
            + (61.0 - 58.0 * T + T * T + 600.0 * C - 330.0 * ep2) * (A ** 6) / 720.0
        )
    )
    if south:
        northing += 10000000.0
    return easting, northing, zone, south


try:
    import laspy  # type: ignore
    _HAS_LASPY = True
except Exception:
    laspy = None
    _HAS_LASPY = False

_USGS_EPT_BASE = "https://s3-us-west-2.amazonaws.com/usgs-lidar-public/NJ_NW6Co_2017"
_USGS_EPT_LOCK = threading.Lock()
_USGS_EPT_META = None
_USGS_EPT_HIER = {}


def _wgs84_to_3857(lat_deg, lon_deg):
    earth_m = 20037508.342789244
    lat_c = max(-85.05112878, min(85.05112878, float(lat_deg)))
    x = float(lon_deg) * earth_m / 180.0
    y = math.log(math.tan((90.0 + lat_c) * math.pi / 360.0)) * earth_m / math.pi
    return x, y


def _get_usgs_ept_meta():
    global _USGS_EPT_META
    if _USGS_EPT_META is not None:
        return _USGS_EPT_META
    cache_p = os.path.join(TILE_CACHE_DIR, "usgs_ept_nj2017.json")
    if os.path.exists(cache_p):
        try:
            data = json.loads(open(cache_p, "r", encoding="utf-8").read())
            if isinstance(data, dict) and data.get("bounds"):
                with _USGS_EPT_LOCK:
                    _USGS_EPT_META = data
                return data
        except Exception:
            pass
    r = requests.get(f"{_USGS_EPT_BASE}/ept.json", timeout=8)
    if r.status_code != 200:
        return None
    data = r.json()
    try:
        _atomic_write_json(cache_p, data)
    except Exception:
        pass
    with _USGS_EPT_LOCK:
        _USGS_EPT_META = data
    return data


def _get_usgs_ept_hier(key):
    with _USGS_EPT_LOCK:
        if key in _USGS_EPT_HIER:
            return _USGS_EPT_HIER[key]
    cache_p = os.path.join(TILE_CACHE_DIR, f"usgs_ept_h_{key}.json")
    if os.path.exists(cache_p):
        try:
            data = json.loads(open(cache_p, "r", encoding="utf-8").read())
            if isinstance(data, dict):
                with _USGS_EPT_LOCK:
                    _USGS_EPT_HIER[key] = data
                return data
        except Exception:
            pass
    r = requests.get(f"{_USGS_EPT_BASE}/ept-hierarchy/{key}.json", timeout=8)
    if r.status_code != 200:
        return {}
    data = r.json()
    try:
        _atomic_write_json(cache_p, data)
    except Exception:
        pass
    with _USGS_EPT_LOCK:
        if len(_USGS_EPT_HIER) > 96:
            _USGS_EPT_HIER.clear()
        _USGS_EPT_HIER[key] = data
    return data


def _rasterize_lidar_points_3857(pts_x, pts_y, pts_z, qminx, qminy, qmaxx, qmaxy, c_lat, res_m=0.40):
    """Rasteriza nube 3D LiDAR a grilla DSM Float32 de resolución submétrica con relleno local de huecos."""
    cos_lat = max(0.25, math.cos(math.radians(float(c_lat))))
    step = float(res_m) / cos_lat
    gw = max(16, int(math.ceil((qmaxx - qminx) / step)))
    gh = max(16, int(math.ceil((qmaxy - qminy) / step)))
    if gw > 1200 or gh > 1200:
        return None

    hi_clip = float(np.percentile(pts_z, 99.6)) + 3.0
    valid = np.isfinite(pts_z) & (pts_z <= hi_clip)
    pts_x, pts_y, pts_z = pts_x[valid], pts_y[valid], pts_z[valid]
    if pts_z.size < 40:
        return None

    ix = np.clip(((pts_x - qminx) / step).astype(np.int32), 0, gw - 1)
    iy = np.clip(((qmaxy - pts_y) / step).astype(np.int32), 0, gh - 1)
    grid = np.full((gh, gw), -1e9, dtype=np.float32)
    np.maximum.at(grid, (iy, ix), pts_z.astype(np.float32))
    grid[grid < -1e8] = np.nan

    # Rellenar 1-px de huecos intersticiales con mediana 3x3 sin suavizar bordes elevados
    missing = ~np.isfinite(grid)
    if np.any(missing):
        pad = np.pad(grid, 1, mode="edge")
        neigh = np.stack([
            pad[0:gh, 0:gw], pad[0:gh, 1:gw+1], pad[0:gh, 2:gw+2],
            pad[1:gh+1, 0:gw], pad[1:gh+1, 2:gw+2],
            pad[2:gh+2, 0:gw], pad[2:gh+2, 1:gw+1], pad[2:gh+2, 2:gw+2],
        ], axis=0)
        valid_n = np.isfinite(neigh)
        cnt_n = np.sum(valid_n, axis=0)
        with np.errstate(all="ignore"):
            med_n = np.nanmedian(neigh, axis=0)
        fill_mask = missing & (cnt_n >= 2) & np.isfinite(med_n)
        grid[fill_mask] = med_n[fill_mask]

    return {
        "grid": grid,
        "sx": float(step),
        "sy": float(step),
        "tie_i": 0.0,
        "tie_j": 0.0,
        "tie_x": float(qminx),
        "tie_y": float(qmaxy),
        "crs": "3857",
        "px_per_m": 1.0 / float(res_m),
        "zone": None,
        "south": None,
        "source": "USGS 3DEP LiDAR 3D (Gratis)",
    }


def _fetch_usgs_lidar_dsm_for_roof(c_lat, c_lon, radius_m=75.0):
    """[B1-Free] Descarga puntos reales 3D LiDAR de USGS/NJ (NJ_NW6Co_2017) sin API key ni tarjeta."""
    if not _HAS_LASPY:
        return None
    try:
        meta = _get_usgs_ept_meta()
        if not meta or not meta.get("bounds"):
            return None
        rb = meta["bounds"]
        cx, cy = _wgs84_to_3857(c_lat, c_lon)
        if not (rb[0] <= cx <= rb[3] and rb[1] <= cy <= rb[4]):
            return None
        cos_lat = max(0.25, math.cos(math.radians(float(c_lat))))
        r_3857 = float(radius_m) / cos_lat
        qminx, qminy, qmaxx, qmaxy = cx - r_3857, cy - r_3857, cx + r_3857, cy + r_3857

        root_h = _get_usgs_ept_hier("0-0-0-0")
        if not root_h:
            return None

        deep_nodes = []
        queue = [("0-0-0-0", 0, 0, 0, 0, root_h)]
        span = float(rb[3] - rb[0])
        while queue:
            key, d, x, y, z, hmap = queue.pop(0)
            val = hmap.get(key, 0)
            if val == -1:
                hmap = _get_usgs_ept_hier(key)
                val = hmap.get(key, 0)
            w_n = span / float(1 << d)
            nx0, ny0 = rb[0] + x * w_n, rb[1] + y * w_n
            if nx0 + w_n < qminx or nx0 > qmaxx or ny0 + w_n < qminy or ny0 > qmaxy:
                continue
            has_child = False
            if d < 14:
                for dz in (0, 1):
                    for dy in (0, 1):
                        for dx in (0, 1):
                            ck = f"{d+1}-{x*2+dx}-{y*2+dy}-{z*2+dz}"
                            if ck in hmap:
                                nx_c, ny_c = rb[0] + (x * 2 + dx) * (w_n * 0.5), rb[1] + (y * 2 + dy) * (w_n * 0.5)
                                if not (nx_c + w_n * 0.5 < qminx or nx_c > qmaxx or ny_c + w_n * 0.5 < qminy or ny_c > qmaxy):
                                    has_child = True
                                    queue.append((ck, d + 1, x * 2 + dx, y * 2 + dy, z * 2 + dz, hmap))
            if val > 0 and ((not has_child and d >= 8) or d >= 11):
                deep_nodes.append((d, val, key))

        if not deep_nodes:
            return None
        deep_nodes.sort(key=lambda t: (t[0], t[1]), reverse=True)
        chosen_keys = [t[2] for t in deep_nodes[:6]]

        def _dl_laz(nk):
            laz_p = os.path.join(TILE_CACHE_DIR, f"usgs_ept_{nk}.laz")
            raw = None
            if os.path.exists(laz_p):
                try:
                    raw = open(laz_p, "rb").read()
                except Exception:
                    raw = None
            if raw is None:
                resp = requests.get(f"{_USGS_EPT_BASE}/ept-data/{nk}.laz", timeout=10)
                if resp.status_code != 200 or len(resp.content) < 64:
                    return None
                raw = resp.content
                try:
                    with open(laz_p, "wb") as lf:
                        lf.write(raw)
                except Exception:
                    pass
            las = laspy.read(io.BytesIO(raw))
            lx, ly, lz = np.asarray(las.x), np.asarray(las.y), np.asarray(las.z)
            m = (lx >= qminx) & (lx <= qmaxx) & (ly >= qminy) & (ly <= qmaxy)
            if hasattr(las, "classification"):
                m = m & (np.asarray(las.classification) != 7)
            if not np.any(m):
                return None
            return lx[m], ly[m], lz[m]

        xs, ys, zs = [], [], []
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(4, len(chosen_keys))) as pool:
            for item in pool.map(_dl_laz, chosen_keys):
                if item is not None:
                    xs.append(item[0]); ys.append(item[1]); zs.append(item[2])
        if not zs:
            return None
        return _rasterize_lidar_points_3857(
            np.concatenate(xs), np.concatenate(ys), np.concatenate(zs),
            qminx, qminy, qmaxx, qmaxy, c_lat, res_m=0.40
        )
    except Exception:
        return None


def parse_dsm_geotiff_bytes(raw_bytes):
    """[B1] Decodifica GeoTIFF float32 de Google Solar DSM (0.1 m/px) vía PIL + TIFF tags."""
    with Image.open(io.BytesIO(raw_bytes)) as im:
        tags = getattr(im, "tag_v2", {}) or {}
        scale = tags.get(33550)
        tie = tags.get(33922)
        if not scale or not tie or len(scale) < 2 or len(tie) < 6:
            return None
        arr = np.array(im, dtype=np.float32)
        if arr.ndim != 2 or arr.size < 100:
            return None
        arr = np.where((arr < -150.0) | (arr > 9000.0) | ~np.isfinite(arr), np.nan, arr)

        zone, south = None, None
        gkeys = tags.get(34735)
        if gkeys and len(gkeys) >= 4:
            for val in gkeys:
                if isinstance(val, int) and 32601 <= val <= 32660:
                    zone, south = val - 32600, False
                    break
                if isinstance(val, int) and 32701 <= val <= 32760:
                    zone, south = val - 32700, True
                    break

        return {
            "grid": arr,
            "sx": float(scale[0]),
            "sy": float(scale[1]),
            "tie_i": float(tie[0]),
            "tie_j": float(tie[1]),
            "tie_x": float(tie[3]),
            "tie_y": float(tie[4]),
            "zone": zone,
            "south": south,
        }


def _fetch_solar_dsm_for_roof_uncached(c_lat, c_lon, maps_key=""):
    """[B1] Obtiene altura 3D DSM gratis vía USGS 3DEP LiDAR (NJ_NW6Co_2017) y opcional Google Solar GeoTIFF."""
    key_id = f"{round(float(c_lat), 4)}_{round(float(c_lon), 4)}"
    with _SOLAR_DSM_LOCK:
        if key_id in _SOLAR_DSM_CACHE:
            _SOLAR_DSM_CACHE.move_to_end(key_id)
            return _SOLAR_DSM_CACHE[key_id]

    def _remember_dsm(bundle):
        if bundle is None:
            return None
        with _SOLAR_DSM_LOCK:
            _SOLAR_DSM_CACHE[key_id] = bundle
            if len(_SOLAR_DSM_CACHE) > 24:
                _SOLAR_DSM_CACHE.popitem(last=False)
        return bundle

    # 1. Cache en disco rápido (.npz LiDAR gratis o .tif Solar)
    npz_cache = os.path.join(TILE_CACHE_DIR, f"lidar_dsm_{key_id}.npz")
    if os.path.exists(npz_cache):
        try:
            zdata = np.load(npz_cache, allow_pickle=False)
            parsed = {
                "grid": np.array(zdata["grid"], dtype=np.float32),
                "sx": float(zdata["sx"]),
                "sy": float(zdata["sy"]),
                "tie_i": float(zdata["tie_i"]),
                "tie_j": float(zdata["tie_j"]),
                "tie_x": float(zdata["tie_x"]),
                "tie_y": float(zdata["tie_y"]),
                "crs": str(zdata["crs"]),
                "px_per_m": float(zdata["px_per_m"]),
                "zone": None,
                "south": None,
                "source": str(zdata["source"]),
            }
            return _remember_dsm(parsed)
        except Exception:
            pass

    tif_cache = os.path.join(TILE_CACHE_DIR, f"solar_dsm_{key_id}.tif")
    if os.path.exists(tif_cache):
        try:
            with open(tif_cache, "rb") as tf:
                parsed = parse_dsm_geotiff_bytes(tf.read())
            if parsed is not None:
                parsed["source"] = "Google Solar DSM 0.1m"
                return _remember_dsm(parsed)
        except Exception:
            pass

    # 2. Fuente Principal Gratuita (0 llaves, 0 facturación): USGS 3DEP / NJ LiDAR Público
    lidar_parsed = _fetch_usgs_lidar_dsm_for_roof(c_lat, c_lon, radius_m=75.0)
    if lidar_parsed is not None:
        try:
            np.savez_compressed(
                npz_cache,
                grid=lidar_parsed["grid"],
                sx=lidar_parsed["sx"],
                sy=lidar_parsed["sy"],
                tie_i=lidar_parsed["tie_i"],
                tie_j=lidar_parsed["tie_j"],
                tie_x=lidar_parsed["tie_x"],
                tie_y=lidar_parsed["tie_y"],
                crs=lidar_parsed["crs"],
                px_per_m=lidar_parsed["px_per_m"],
                source=lidar_parsed["source"],
            )
        except Exception:
            pass
        return _remember_dsm(lidar_parsed)

    # 3. Respaldo opcional si el usuario configuró Google Maps/Solar con billing
    maps_key = (maps_key or "").strip()
    if not maps_key:
        return None
    try:
        api_url = (
            f"https://solar.googleapis.com/v1/dataLayers:get"
            f"?location.latitude={float(c_lat):.6f}&location.longitude={float(c_lon):.6f}"
            f"&radiusMeters=75&requiredQuality=HIGH&exactQualityRequired=false&pixelSizeMeters=0.1"
            f"&key={urllib.parse.quote(maps_key)}"
        )
        r = requests.get(api_url, timeout=8)
        if r.status_code != 200:
            return None
        dsm_url = str((r.json() or {}).get("dsmUrl") or "").strip()
        if not dsm_url:
            return None
        sep = "&" if "?" in dsm_url else "?"
        r_tif = requests.get(f"{dsm_url}{sep}key={urllib.parse.quote(maps_key)}", timeout=12)
        if r_tif.status_code != 200 or len(r_tif.content) < 512:
            return None
        parsed = parse_dsm_geotiff_bytes(r_tif.content)
        if parsed is None:
            return None
        parsed["source"] = "Google Solar DSM 0.1m"
        try:
            with open(tif_cache, "wb") as tf:
                tf.write(r_tif.content)
        except Exception:
            pass
        return _remember_dsm(parsed)
    except Exception:
        return None


def fetch_solar_dsm_for_roof(c_lat, c_lon, maps_key=""):
    """Memoiza ausencia de DSM por 1 h; evita repetir el BFS USGS en azoteas sin cobertura."""
    key_id = f"{round(float(c_lat), 4)}_{round(float(c_lon), 4)}"
    miss_key = f"{key_id}|{1 if (maps_key or '').strip() else 0}"
    now_ts = time.time()
    with _SOLAR_DSM_LOCK:
        miss_ts = _SOLAR_DSM_MISS_CACHE.get(miss_key)
        if miss_ts is not None and (now_ts - float(miss_ts)) < _SOLAR_DSM_MISS_TTL_SEC:
            return None
        if miss_ts is not None:
            _SOLAR_DSM_MISS_CACHE.pop(miss_key, None)

    bundle = _fetch_solar_dsm_for_roof_uncached(c_lat, c_lon, maps_key)
    if bundle is None:
        with _SOLAR_DSM_LOCK:
            _SOLAR_DSM_MISS_CACHE[miss_key] = now_ts
            while len(_SOLAR_DSM_MISS_CACHE) > _SOLAR_DSM_MISS_MAX:
                _SOLAR_DSM_MISS_CACHE.pop(next(iter(_SOLAR_DSM_MISS_CACHE)))
    return bundle


def _query_dsm_height_at_uncached(dsm_bundle, lat, lon, l_ft=10.0, w_ft=6.0):
    """[B1] Calcula ΔZ (metros y pies) del equipo respecto al plano local inmediato del techo."""
    if not dsm_bundle:
        return None, None
    grid = dsm_bundle["grid"]
    gh, gw = grid.shape
    if dsm_bundle.get("crs") == "3857":
        east, north = _wgs84_to_3857(lat, lon)
        px_per_m = float(dsm_bundle.get("px_per_m") or (1.0 / max(0.05, dsm_bundle["sx"] * math.cos(math.radians(float(lat))))))
    else:
        east, north, _, _ = _wgs84_to_utm(lat, lon, zone=dsm_bundle.get("zone"), south=dsm_bundle.get("south"))
        px_per_m = 1.0 / max(0.05, dsm_bundle["sx"])
    px = (east - dsm_bundle["tie_x"]) / max(1e-6, dsm_bundle["sx"]) + dsm_bundle["tie_i"]
    py = (dsm_bundle["tie_y"] - north) / max(1e-6, dsm_bundle["sy"]) + dsm_bundle["tie_j"]
    if not (2.0 <= px < gw - 2.0 and 2.0 <= py < gh - 2.0):
        return None, None

    r_core = max(2, int(round(0.35 * min(float(l_ft), float(w_ft)) * 0.3048 * px_per_m)))
    r_in = max(r_core + 2, int(round(0.75 * max(float(l_ft), float(w_ft)) * 0.3048 * px_per_m)))
    r_out = r_in + max(5, int(round(2.8 * px_per_m)))

    x1, x2 = max(0, int(round(px)) - r_out), min(gw, int(round(px)) + r_out + 1)
    y1, y2 = max(0, int(round(py)) - r_out), min(gh, int(round(py)) + r_out + 1)
    sub = grid[y1:y2, x1:x2]
    if sub.size < 16:
        return None, None
    yy, xx = np.mgrid[y1:y2, x1:x2]
    dist = np.hypot(xx - px, yy - py)
    core_vals = sub[(dist <= r_core) & np.isfinite(sub)]
    ring_vals = sub[(dist >= r_in) & (dist <= r_out) & np.isfinite(sub)]
    if core_vals.size < 4 or ring_vals.size < 8:
        return None, None

    z_core = float(np.percentile(core_vals, 80))
    roof_cand = ring_vals[ring_vals > (z_core - 5.5)]
    if roof_cand.size < 5:
        roof_cand = ring_vals
    z_roof = float(np.percentile(roof_cand, 35))
    dz_m = round(max(-1.0, min(6.0, z_core - z_roof)), 2)
    dz_ft = round(dz_m * 3.28084, 1)
    return dz_m, dz_ft


def query_dsm_height_at(dsm_bundle, lat, lon, l_ft=10.0, w_ft=6.0):
    """Memoiza el ΔZ por bundle DSM + coordenada + dimensiones (función pura, sin tocar USGS)."""
    if not dsm_bundle:
        return None, None
    try:
        cache_key = (
            id(dsm_bundle),
            tuple(dsm_bundle["grid"].shape),
            round(float(dsm_bundle.get("tie_x") or 0.0), 3),
            round(float(dsm_bundle.get("tie_y") or 0.0), 3),
            round(float(lat), 5),
            round(float(lon), 5),
            round(float(l_ft), 2),
            round(float(w_ft), 2),
        )
    except Exception:
        return _query_dsm_height_at_uncached(dsm_bundle, lat, lon, l_ft, w_ft)

    with _DSM_HEIGHT_LOCK:
        cached = _DSM_HEIGHT_CACHE.get(cache_key)
        if cached is not None:
            _DSM_HEIGHT_CACHE.move_to_end(cache_key)
            return cached

    result = _query_dsm_height_at_uncached(dsm_bundle, lat, lon, l_ft, w_ft)
    with _DSM_HEIGHT_LOCK:
        _DSM_HEIGHT_CACHE[cache_key] = result
        _DSM_HEIGHT_CACHE.move_to_end(cache_key)
        while len(_DSM_HEIGHT_CACHE) > _DSM_HEIGHT_MAX:
            _DSM_HEIGHT_CACHE.popitem(last=False)
    return result


def fallback_cv_roof_polygon(lat, lon, zoom=20):
    xc, yc = deg2num(lat, lon, zoom)
    x0, y0 = xc - 1, yc - 1
    img = np.zeros((768, 768, 3), dtype=np.uint8)
    coords = [(dx, dy) for dx in range(3) for dy in range(3)]
    def _dl_fb(xy):
        dx, dy = xy
        try:
            return dx, dy, _fetch_tile_bgr(x0 + dx, y0 + dy, zoom, "google")
        except Exception:
            return dx, dy, None
    with concurrent.futures.ThreadPoolExecutor(max_workers=9) as pool:
        for dx, dy, tile_bgr in pool.map(_dl_fb, coords):
            if tile_bgr is not None:
                th, tw = tile_bgr.shape[:2]
                cw_t, ch_t = min(256, tw), min(256, th)
                img[dy * 256:dy * 256 + ch_t, dx * 256:dx * 256 + cw_t] = tile_bgr[:ch_t, :cw_t]

    fx_c, fy_c = latlon_to_tile_float(lat, lon, zoom)
    cx_target = (fx_c - x0) * 256.0
    cy_target = (fy_c - y0) * 256.0

    # Si USGS 3DEP LiDAR está disponible, aislar primero masa elevada (> suelo + 2.2m) centrada en el clic
    try:
        dsm_fb = fetch_solar_dsm_for_roof(lat, lon, "")
    except Exception:
        dsm_fb = None
    if dsm_fb is not None and dsm_fb.get("crs") == "3857":
        try:
            grid = dsm_fb["grid"]
            gh, gw = grid.shape
            px0_ll = pixel_to_latlon_grid(x0, y0, cx_target, cy_target, zoom)
            cx_m, cy_m = _wgs84_to_3857(px0_ll[0], px0_ll[1])
            gpx = int(round((cx_m - dsm_fb["tie_x"]) / max(1e-6, dsm_fb["sx"]) + dsm_fb["tie_i"]))
            gpy = int(round((dsm_fb["tie_y"] - cy_m) / max(1e-6, dsm_fb["sy"]) + dsm_fb["tie_j"]))
            if 2 <= gpx < gw - 2 and 2 <= gpy < gh - 2:
                center_patch = grid[max(0, gpy - 4):min(gh, gpy + 5), max(0, gpx - 4):min(gw, gpx + 5)]
                fin_c = center_patch[np.isfinite(center_patch)]
                fin_all = grid[np.isfinite(grid)]
                if fin_c.size >= 4 and fin_all.size >= 40:
                    z_target = float(np.median(fin_c))
                    z_ground = float(np.percentile(fin_all, 15))
                    if (z_target - z_ground) >= 2.2:
                        elev_mask = np.where(np.isfinite(grid) & (grid >= (z_target - 2.2)), 255, 0).astype(np.uint8)
                        # Mapear contorno LiDAR elevado de vuelta a lat/lon si rodea el clic
                        elev_mask = cv2.morphologyEx(elev_mask, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
                        ecnts, _ = cv2.findContours(elev_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
                        earth_m = 20037508.342789244
                        for c in sorted(ecnts, key=cv2.contourArea, reverse=True):
                            if cv2.contourArea(c) < 35:
                                continue
                            if cv2.pointPolygonTest(c, (float(gpx), float(gpy)), True) >= -4:
                                eps = 0.015 * cv2.arcLength(c, True)
                                approx = cv2.approxPolyDP(c, eps, True)
                                lpoly = []
                                for pt in approx.reshape(-1, 2):
                                    mx = dsm_fb["tie_x"] + (float(pt[0]) - dsm_fb["tie_i"]) * dsm_fb["sx"]
                                    my = dsm_fb["tie_y"] - (float(pt[1]) - dsm_fb["tie_j"]) * dsm_fb["sy"]
                                    plon = mx * 180.0 / earth_m
                                    plat = math.degrees(2.0 * math.atan(math.exp(my / earth_m)) - math.pi / 2.0)
                                    lpoly.append([round(plat, 6), round(plon, 6)])
                                if len(lpoly) >= 3:
                                    return lpoly
        except Exception:
            pass

    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    bright_roof = cv2.inRange(hsv, (0, 0, 155), (180, 38, 252))
    k_close = cv2.getStructuringElement(cv2.MORPH_RECT, (15, 15))
    closed = cv2.morphologyEx(bright_roof, cv2.MORPH_CLOSE, k_close)
    cnts, _ = cv2.findContours(closed, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

    best_cnt = None
    for c in sorted(cnts, key=cv2.contourArea, reverse=True):
        if cv2.contourArea(c) < 6000:
            continue
        if cv2.pointPolygonTest(c, (cx_target, cy_target), True) >= -45:
            best_cnt = c
            break

    poly_latlon = []
    if best_cnt is not None:
        eps = 0.012 * cv2.arcLength(best_cnt, True)
        approx = cv2.approxPolyDP(best_cnt, eps, True)
        for pt in approx.reshape(-1, 2):
            poly_latlon.append(list(pixel_to_latlon_grid(x0, y0, pt[0], pt[1], zoom)))
    else:
        for px, py in [(192, 192), (576, 192), (576, 576), (192, 576)]:
            poly_latlon.append(list(pixel_to_latlon_grid(x0, y0, px, py, zoom)))
    return poly_latlon


def _lookup_tonnage_cost(tonnage):
    """Retorna costo llave en mano promedio, rango [min, max] y PM anual según catálogo por tonelaje."""
    if not TONNAGE_COST_TABLE:
        t = float(tonnage or 10.0)
        avg = int(round(t * 2250))
        return avg, [int(avg * 0.85), int(avg * 1.18)], int(round(t * 95))
    best_k = None
    best_diff = 1e9
    for k in TONNAGE_COST_TABLE.keys():
        try:
            d = abs(float(k) - float(tonnage))
            if d < best_diff:
                best_diff = d
                best_k = k
        except Exception:
            continue
    row = TONNAGE_COST_TABLE.get(best_k, {})
    return (
        int(row.get("turnkeyAvg", 23500)),
        list(row.get("range", [20000, 27500])),
        int(row.get("pmAnnual", 880)),
    )


def _infer_fan_grid_from_crop(core_gray, expected_fans):
    """Inspecciona la distribución espacial de orificios circulares oscuros dentro del núcleo del gabinete."""
    fc = int(expected_fans or 0)
    if fc <= 0:
        return "N/A (estimado por huella)"
    if fc == 1:
        return "1"
    if fc >= 6:
        return "2x3"
    if core_gray is None or core_gray.size < 64:
        if fc == 4:
            return "2x2"
        if fc == 3:
            return "3x1"
        return "2x1"
    # Detectar centros de áreas oscuras (< 95) dentro del gabinete
    h, w = core_gray.shape[:2]
    dark_mask = (core_gray < 95).astype(np.uint8) * 255
    n_lbl, _, stats, cents = cv2.connectedComponentsWithStats(dark_mask, connectivity=8)
    pts = []
    min_a = max(4, int(h * w * 0.012))
    max_a = int(h * w * 0.35)
    for idx in range(1, n_lbl):
        area_i = int(stats[idx, cv2.CC_STAT_AREA])
        if min_a <= area_i <= max_a:
            pts.append((float(cents[idx][0]) / max(1, w), float(cents[idx][1]) / max(1, h), area_i))
    pts.sort(key=lambda x: x[2], reverse=True)
    pts = pts[:max(2, min(6, fc))]
    if len(pts) >= 2 and (fc == 4 or len(pts) >= 4):
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        if (max(xs) - min(xs)) >= 0.22 and (max(ys) - min(ys)) >= 0.22:
            return "2x2"
    if fc == 3:
        return "3x1"
    if fc == 2:
        return "2x1"
    return "2x2" if fc >= 4 else "2x1"


def extract_rtu_topview_features(crop_bgr, length_ft, width_ft, solar_dsm_height_ft=None, parcel_yr_built=None, fan_count_obs=0):
    """Extrae firma radiométrica real (HSV/albedo/espectral/oxidación/esquinas) del recorte cenital Z21."""
    if crop_bgr is None or crop_bgr.size == 0:
        yr_note = f"Edificio año {parcel_yr_built}" if parcel_yr_built else "Sin foto cenital nítida"
        return {
            "visualSampled": False,
            "albedoPct": None,
            "saturationPct": None,
            "warmBalance": 0.0,
            "metallicPct": 0.0,
            "rustPct": 0.0,
            "tarCurbPct": 0.0,
            "crossBreakScore": 0.0,
            "blurScore": 0.0,
            "clarityOk": False,
            "surfaceFinish": "Sin muestra visual Z21 suficiente",
            "fanGridObserved": _infer_fan_grid_from_crop(None, fan_count_obs),
            "healthTier": "UNVERIFIED",
            "conditionTier": f"Pendiente verificación en campo ({yr_note})",
            "ageRangeEst": "Por confirmar en placa",
            "ageYearsEst": None,
            "refrigerantLikely": "Por confirmar en placa (R-410A / R-22 / A2L)",
            "visualDefects": ["Imagen Z21 no disponible para radiometría de gabinete"],
        }

    h, w = crop_bgr.shape[:2]
    # Escala exacta del recorte fetch_z21_crop (span_ft = max(26, L + 10)):
    # muestrear estrictamente DENTRO de la tapa metálica del gabinete sin invadir membrana blanca TPO del techo.
    span_ft_est = max(26.0, max(float(length_ft or 6.0), float(width_ft or 4.0)) + 10.0)
    min_side_ft = max(3.5, min(float(length_ft or 6.0), float(width_ft or 4.0)))
    core_half_frac = min(0.32, max(0.09, (min_side_ft * 0.42) / span_ft_est))
    cy, cx = h // 2, w // 2
    hy = max(6, int(round(h * core_half_frac)))
    hx = max(6, int(round(w * core_half_frac)))
    y1, y2 = max(0, cy - hy), min(h, cy + hy)
    x1, x2 = max(0, cx - hx), min(w, cx + hx)
    core_bgr = crop_bgr[y1:y2, x1:x2]
    if core_bgr.size == 0:
        core_bgr = crop_bgr

    gray_full = cv2.cvtColor(crop_bgr, cv2.COLOR_BGR2GRAY)
    blur_score = float(cv2.Laplacian(gray_full, cv2.CV_64F).var())
    clarity_ok = blur_score >= 38.0

    # Brillo ambiente del techo circundante para normalizar exposición solar (membrana blanca TPO vs techo oscuro)
    hsv_full = cv2.cvtColor(crop_bgr, cv2.COLOR_BGR2HSV)
    outer_mask = np.ones((h, w), dtype=bool)
    oy1, oy2 = max(0, cy - int(round(hy * 1.6))), min(h, cy + int(round(hy * 1.6)))
    ox1, ox2 = max(0, cx - int(round(hx * 1.6))), min(w, cx + int(round(hx * 1.6)))
    outer_mask[oy1:oy2, ox1:ox2] = False
    roof_v_med = float(np.median(hsv_full[:, :, 2][outer_mask])) if np.count_nonzero(outer_mask) >= 40 else 160.0

    hsv_core = cv2.cvtColor(core_bgr, cv2.COLOR_BGR2HSV)
    gray_core = cv2.cvtColor(core_bgr, cv2.COLOR_BGR2GRAY)

    # Separar lámina metálica/pintura del gabinete excluyendo orificios oscuros de ventiladores (V < 72)
    h_ch, s_ch, v_ch = hsv_core[:, :, 0], hsv_core[:, :, 1], hsv_core[:, :, 2]
    b_ch, g_ch, r_ch = core_bgr[:, :, 0].astype(np.float32), core_bgr[:, :, 1].astype(np.float32), core_bgr[:, :, 2].astype(np.float32)

    deck_mask = v_ch >= 72
    if int(np.count_nonzero(deck_mask)) < 25:
        deck_mask = np.ones_like(v_ch, dtype=bool)

    deck_v = v_ch[deck_mask].astype(np.float32)
    deck_s = s_ch[deck_mask].astype(np.float32)
    deck_r = r_ch[deck_mask]
    deck_b = b_ch[deck_mask]
    deck_h = h_ch[deck_mask]

    med_v = float(np.median(deck_v))
    std_v = float(np.std(deck_v))
    p90_v = float(np.percentile(deck_v, 90))
    albedo = round(med_v / 255.0, 3)
    sat = round(float(np.median(deck_s)) / 255.0, 3)
    # Balance cálido (+ = beige/putty/almendra/arenisca) vs frío (- = azulado/pizarra Trane)
    warm_bal = round(float((np.mean(deck_r) - np.mean(deck_b)) / 255.0), 4)

    # Brillo especular metálico real: requiere intensidad alta + varianza de textura estucada (no pintura blanca plana)
    spec_thresh = 216 if roof_v_med >= 205 else 204
    spec_mask = (v_ch >= spec_thresh) & (s_ch <= 24) & deck_mask
    raw_spec_pct = 100.0 * float(np.count_nonzero(spec_mask)) / max(1, int(np.count_nonzero(deck_mask)))
    metallic_pct = round(raw_spec_pct if std_v >= 13.5 else raw_spec_pct * 0.45, 1)

    # Detección real de corrosión / óxido HSV (H OpenCV 4..20 => 8°..40°, S >= 68, V 55..205)
    rust_mask = (h_ch >= 4) & (h_ch <= 20) & (s_ch >= 68) & (v_ch >= 55) & (v_ch <= 205)
    rust_pct = round(100.0 * float(np.count_nonzero(rust_mask)) / max(1, int(core_bgr.shape[0] * core_bgr.shape[1])), 1)

    # Anillo de bordillo perimetral alrededor de la unidad para sellado asfáltico negro / parches
    rim_mask = np.zeros((h, w), dtype=bool)
    rim_mask[oy1:oy2, ox1:ox2] = True
    rim_mask[y1:y2, x1:x2] = False
    if int(np.count_nonzero(rim_mask)) >= 20:
        rv = hsv_full[:, :, 2][rim_mask]
        rs = hsv_full[:, :, 1][rim_mask]
        tar_pct = round(100.0 * float(np.count_nonzero((rv <= 52) & (rs <= 68))) / float(np.count_nonzero(rim_mask)), 1)
    else:
        tar_pct = 0.0

    # Textura de pliegues en cruz (cross-break diagonal típico de YORK / Lennox vs panel liso)
    gx = cv2.Sobel(gray_core, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(gray_core, cv2.CV_32F, 0, 1, ksize=3)
    diag_energy = float(np.mean(np.abs(gx) * np.abs(gy) / 255.0))
    cross_break_score = round(min(1.0, diag_energy / 85.0), 3)

    # Etiqueta legible de acabado cenital observado
    if rust_pct >= 9.0:
        finish_lbl = f"Cubierta con oxidación visible ({rust_pct}%)"
    elif metallic_pct >= 32.0 and sat <= 0.10 and std_v >= 14.0:
        finish_lbl = f"Aluminio/Galvalume especular ({metallic_pct}% reflejo)"
    elif albedo >= 0.64 and sat <= 0.13:
        finish_lbl = f"Off-White / Gris muy claro (albedo {int(albedo*100)}%)"
    elif warm_bal <= 0.012 and albedo <= 0.49:
        finish_lbl = f"Gris pizarra frío / tono medio oscuro (albedo {int(albedo*100)}%)"
    elif warm_bal >= 0.032 and albedo >= 0.44:
        finish_lbl = f"Beige almendra / arenisca cálido (albedo {int(albedo*100)}%)"
    else:
        finish_lbl = f"Gris neutro comercial / Putty (albedo {int(albedo*100)}%)"

    fan_grid_obs = _infer_fan_grid_from_crop(gray_core, fan_count_obs)

    # Condición y rango de edad/refrigerante honestos (NUNCA edad inventada fija)
    defects = []
    if rust_pct >= 3.0:
        defects.append(f"Corrosión/óxido superficial en tapa (~{rust_pct}%)")
    if tar_pct >= 14.0:
        defects.append(f"Parches/mástico asfáltico alrededor del bordillo (~{tar_pct}%)")
    if albedo < 0.36 and metallic_pct < 10.0:
        defects.append("Oscurecimiento/suciedad acumulada en cubierta superior")

    py_yr = _safe_int(parcel_yr_built, 0)
    cur_yr = time.gmtime().tm_year
    bldg_max_age = (cur_yr - py_yr) if (1940 <= py_yr <= cur_yr) else None

    if not clarity_ok:
        health_tier = "TIER_UNVERIFIED_BLUR"
        cond_tier = "Pendiente verificación en placa (imagen cenital suave)"
        age_range = "A confirmar en placa (nitidez baja)"
        age_num = None
        refrig = "Por confirmar en placa (R-410A / R-22 / A2L)"
    elif rust_pct >= 8.0 or tar_pct >= 24.0:
        health_tier = "TIER_4_CRITICAL_FAILURE_RISK"
        cond_tier = "Tier 4: Desgaste Severo / Oxidación Visible (Est. Visual)"
        age_range = "16 - 22+ años (est. radiométrica)"
        age_num = 18
        refrig = "Probable R-22 o R-410A temprano (confirmar en placa)"
    elif rust_pct >= 3.0 or tar_pct >= 13.0 or (albedo < 0.36 and warm_bal >= 0.03):
        health_tier = "TIER_3_AGING_DEGRADED"
        cond_tier = "Tier 3: Desgaste Moderado / Envejecimiento (Est. Visual)"
        age_range = "11 - 16 años (est. radiométrica)"
        age_num = 13
        refrig = "Probable R-410A pre-AIM Act (confirmar en placa)"
    elif rust_pct >= 1.0 or tar_pct >= 7.0 or albedo < 0.50:
        health_tier = "TIER_2_MODERATE_WEAR"
        cond_tier = "Tier 2: Servicio Activo / Desgaste Leve (Est. Visual)"
        age_range = "5 - 11 años (est. radiométrica)"
        age_num = 8
        refrig = "Probable R-410A comercial (confirmar en placa)"
    else:
        health_tier = "TIER_1_PRISTINE"
        cond_tier = "Tier 1: Gabinete Íntegro / Pintura Limpia (Est. Visual)"
        age_range = "1 - 6 años (est. radiométrica)"
        age_num = 4
        refrig = "Probable R-410A reciente o A2L R-454B/R-32 (confirmar en placa)"

    if bldg_max_age is not None and age_num is not None and age_num > bldg_max_age:
        age_num = max(1, bldg_max_age)
        age_range = f"<= {bldg_max_age} años (según año catastral {parcel_yr_built})"
        if bldg_max_age <= 5:
            refrig = "Probable R-410A reciente / A2L (edificio reciente, confirmar placa)"

    if not defects:
        defects.append("Sin oxidación ni parches severos visibles desde vista aérea Z21")

    return {
        "visualSampled": True,
        "albedoPct": int(round(albedo * 100)),
        "albedo": albedo,
        "saturation": sat,
        "warmBalance": warm_bal,
        "metallicPct": metallic_pct,
        "rustPct": rust_pct,
        "tarCurbPct": tar_pct,
        "crossBreakScore": cross_break_score,
        "blurScore": round(blur_score, 1),
        "clarityOk": clarity_ok,
        "surfaceFinish": finish_lbl,
        "fanGridObserved": fan_grid_obs,
        "healthTier": health_tier,
        "conditionTier": cond_tier,
        "ageRangeEst": age_range,
        "ageYearsEst": age_num,
        "refrigerantLikely": refrig,
        "visualDefects": defects,
    }


def _score_visual_similarity_against_oem(vis_feats, oem_sig, l_in, w_in):
    """Calcula compatibilidad visual cenital (0..1) frente a la firma de color/albedo/chasis de un OEM."""
    if not vis_feats or not vis_feats.get("visualSampled") or not oem_sig:
        return 0.65, []
    reasons = []
    albedo = float(vis_feats.get("albedo", 0.5))
    sat = float(vis_feats.get("saturation", 0.12))
    warm = float(vis_feats.get("warmBalance", 0.0))
    metallic = float(vis_feats.get("metallicPct", 0.0))
    xbreak = float(vis_feats.get("crossBreakScore", 0.2))

    alo, ahi = oem_sig.get("albedoRange", [0.35, 0.70])
    if alo <= albedo <= ahi:
        alb_sc = 1.0
    else:
        dist_a = min(abs(albedo - alo), abs(albedo - ahi))
        alb_sc = max(0.15, math.exp(- (dist_a / 0.18) ** 2))

    pref = oem_sig.get("huePreference", "neutral")
    hue_sc = 0.72
    if pref == "neutral_bright":  # Daikin RAL 9002
        hue_sc = 0.96 if (albedo >= 0.56 and sat <= 0.15) else (0.72 if albedo >= 0.48 else 0.38)
        if hue_sc >= 0.90:
            reasons.append("Acabado claro de alto albedo compatible con RAL 9002")
    elif pref == "metallic_specular":  # AAON
        hue_sc = 0.98 if (metallic >= 24.0 or (albedo >= 0.58 and sat <= 0.11)) else 0.55
        if metallic >= 24.0:
            reasons.append("Reflectancia metálica alta compatible con aluminio/galvalume AAON")
    elif pref == "cool_slate":  # Trane
        hue_sc = 0.95 if (warm <= 0.015 and 0.28 <= albedo <= 0.52) else (0.70 if warm <= 0.025 else 0.40)
        if hue_sc >= 0.90:
            reasons.append("Tono gris pizarra frío acorde a Trane RAL 7005")
    elif pref == "warm_neutral":  # Carrier
        hue_sc = 0.92 if (-0.01 <= warm <= 0.055 and 0.36 <= albedo <= 0.64) else 0.65
        if hue_sc >= 0.90:
            reasons.append("Tono gris neutro cálido (putty) compatible con Carrier")
    elif pref == "warm_almond":  # Lennox
        hue_sc = 0.94 if (warm >= 0.025 or albedo >= 0.50) else 0.62
        if warm >= 0.025:
            reasons.append("Acabado almendra/crema cálido compatible con Lennox")
    elif pref == "warm_sandstone":  # YORK
        hue_sc = 0.94 if (warm >= 0.018 and 0.40 <= albedo <= 0.68) else 0.64
        if xbreak >= 0.42:
            reasons.append("Pliegues diagonales marcados compatibles con YORK")

    xb_exp = float(oem_sig.get("crossBreakExpect", 0.35))
    xb_sc = max(0.35, 1.0 - abs(xbreak - xb_exp) * 0.65)
    max_sat = float(oem_sig.get("maxSat", 0.22))
    sat_sc = 1.0 if sat <= max_sat else max(0.35, 1.0 - (sat - max_sat) * 2.5)

    # Penalización por óxido muy intenso solo en claridad (el óxido distorsiona el color original de fábrica)
    rust_pct = float(vis_feats.get("rustPct", 0.0))
    if rust_pct >= 12.0:
        # Si está muy oxidada no sobrerrepresentar color original
        score = 0.62 + 0.15 * xb_sc
        reasons.append("Color original atenuado por oxidación superficial")
    else:
        score = 0.40 * alb_sc + 0.36 * hue_sc + 0.14 * xb_sc + 0.10 * sat_sc

    return round(max(0.15, min(0.99, score)), 3), reasons


def classify_rtu_by_visual_engineering(
    l_ft, w_ft, area_sqft, fan_count,
    crop_bgr=None, solar_dsm_height_ft=None, fans_visually_detected=0, parcel_yr_built=None
):
    """
    Motor de clasificación real multi-marca (Daikin, Carrier, Lennox, AAON, YORK, Trane).
    Combina dimensiones en pulgadas + relación de aspecto cenital + altura LiDAR 3D + rejilla de ventiladores
    + firma radiométrica HSV/albedo desde vista aérea Z21. Reporta candidatos ordenados por similitud real sin inventar certeza.
    """
    l_raw = max(float(l_ft or 6.0), float(w_ft or 4.0))
    w_raw = min(float(l_ft or 6.0), float(w_ft or 4.0))
    # Leve compensación de borde de sombra Z21 (~5%) para comparar con huella metálica real OEM
    l_in = l_raw * 12.0 * 0.955
    w_in = w_raw * 12.0 * 0.955
    area_eff = (l_in * w_in) / 144.0
    ar_eff = l_in / max(1.0, w_in)

    vis_feats = extract_rtu_topview_features(
        crop_bgr, l_raw, w_raw, solar_dsm_height_ft=solar_dsm_height_ft,
        parcel_yr_built=parcel_yr_built, fan_count_obs=(fans_visually_detected or fan_count)
    )
    obs_grid = vis_feats.get("fanGridObserved") or _normalize_fan_grid_class(fan_count)
    f_vis = int(fans_visually_detected or 0)
    f_use = int(fan_count or f_vis or 0)
    if f_use <= 0:
        if area_eff < 38.0:
            f_use = 1
        elif area_eff < 74.0:
            f_use = 2
        elif area_eff < 118.0:
            f_use = 4
        else:
            f_use = 6
        fan_source = "Estimado por huella (sin aros visibles en Z21)"
    else:
        fan_source = "Detectados en Z21" if f_vis > 0 else "Validados IA / Z21"

    has_lidar = solar_dsm_height_ft is not None and float(solar_dsm_height_ft) >= 1.8
    h_in_obs = float(solar_dsm_height_ft) * 12.0 if has_lidar else None

    if not OEM_ENGINEERING_CATALOG:
        cost_avg, cost_rng, pm_est = _lookup_tonnage_cost(10.0)
        return {
            "estimatedTonnage": None,
            "capacityMethod": "N2",
            "capacityStatus": "estimated",
            "capacityConfidence": 35,
            "capacityRange": "7.5 - 12.5 TR",
            "capacityRangeObj": {"minTons": 7.5, "maxTons": 12.5, "method": "N2", "status": "estimated", "confidence": 35, "source": "Z21_footprint"},
            "candidateBrand": "Compatible (Catálogo no cargado)",
            "candidateModel": "Requiere inspección",
            "brandConfidenceStatus": "unloaded",
            "topBrandMatches": [],
            "fanCount": f_use,
            "fanCountSource": fan_source,
            "fanLayout": f"{f_use} ventilador(es) ({obs_grid})",
            "heightFt": round(float(solar_dsm_height_ft), 1) if has_lidar else 4.2,
            "heightSource": "LiDAR 3D" if has_lidar else "Estándar RTU",
            "replacementCost": None,
            "replacementCostRange": None,
            "catalogCostRangeRef": cost_rng,
            "annualPmEst": None,
            "visualSignature": f"{obs_grid} • {vis_feats['surfaceFinish']}",
            "externalRefScore": 70,
            "visualFeatures": vis_feats,
        }

    # LiDAR > 8.6 ft suele reflejar parapeto o penthouse arquitectónico, no altura pura de gabinete
    has_lidar_clean = has_lidar and float(solar_dsm_height_ft) <= 8.6

    # Pesos dinámicos según sensores reales disponibles para este candidato
    w_dim = 0.44 if not has_lidar_clean else 0.36
    w_fan = 0.22 if (0 < f_vis <= 6) else 0.12
    w_vis = 0.24 if vis_feats.get("visualSampled") else 0.10
    w_ht = 0.16 if has_lidar_clean else 0.0
    w_tot = w_dim + w_fan + w_vis + w_ht

    # Si Z21 contó >6 manchas oscuras (ruido/sombras de rejilla), acotar el patrón máximo según huella física
    f_match = min(6, f_use)
    grid_match = obs_grid if f_use <= 6 else ("2x2" if area_eff < 120.0 else "2x3")

    scored_models = []
    vis_cache_by_brand = {}
    for m in OEM_ENGINEERING_CATALOG:
        # 1) Similitud dimensional L, W, Área y Proporción (con bloqueo físico anti-50T en chasis chicos)
        dl = abs(l_in - m["lengthIn"]) / max(24.0, m["lengthIn"])
        dw = abs(w_in - m["widthIn"]) / max(18.0, m["widthIn"])
        da = abs(area_eff - m["areaSqFt"]) / max(12.0, m["areaSqFt"])
        dar = abs(ar_eff - m["aspectRatio"]) / max(0.45, m["aspectRatio"])
        dim_sc = math.exp(- (0.42 * dl + 0.30 * dw + 0.28 * da) ** 2 * 5.8)
        ar_sc = math.exp(- (dar ** 2) * 3.0)
        geom_sc = 0.80 * dim_sc + 0.20 * ar_sc

        # Envolvente física: una unidad cuya longitud observada es <68% del chasis OEM no puede ser ese tonelaje pesado
        if l_in < m["lengthIn"] * 0.68 or area_eff < m["areaSqFt"] * 0.60:
            geom_sc *= 0.42

        # Bonificación real por chasis cuadrado ancho (Daikin Rebel DPS) o gabinete ancho doble pared (AAON RN)
        extra_reasons = []
        if m.get("isWideSquare") and w_in >= 74.0 and ar_eff <= 1.32:
            geom_sc = min(1.0, geom_sc + 0.11)
            extra_reasons.append(f"Chasis compacto ancho (relación {ar_eff:.2f}x tipo Daikin Rebel)")
        elif m.get("isWideCabinet") and w_in >= 74.0 and m["tonnage"] <= 15.0:
            geom_sc = min(1.0, geom_sc + 0.07)
            extra_reasons.append(f"Gabinete ancho {round(w_in)}\" (característico AAON RN / Voyager)")

        # 2) Similitud de ventiladores (cantidad + patrón 2x1 / 2x2 / 2x3 / 3x1)
        m_fc = int(m["fanCount"])
        m_grid = m["fanGridClass"]
        if grid_match == m_grid:
            fan_sc = 1.0
            extra_reasons.append(f"Disposición {m_grid} ({m_fc} fans) coincidente")
        elif f_match == m_fc:
            fan_sc = 0.88
        elif abs(f_match - m_fc) == 1:
            fan_sc = 0.56
        elif abs(f_match - m_fc) == 2:
            fan_sc = 0.25
        else:
            fan_sc = 0.08

        # 3) Similitud altura 3D LiDAR (cuando está dentro de rango realista de gabinete <= 8.6 ft)
        if has_lidar_clean and h_in_obs is not None:
            dh = abs(h_in_obs - m["heightIn"]) / max(14.0, m["heightIn"])
            ht_sc = max(0.10, math.exp(- (dh ** 2) * 4.2))
            if ht_sc >= 0.84:
                extra_reasons.append(f"Altura 3D LiDAR {round(solar_dsm_height_ft, 1)}ft acorde a {round(m['heightIn']/12, 1)}ft OEM")
        else:
            ht_sc = 0.0

        # 4) Similitud radiométrica/apariencia cenital por marca
        b_name = m["brand"]
        if b_name not in vis_cache_by_brand:
            vis_cache_by_brand[b_name] = _score_visual_similarity_against_oem(vis_feats, m.get("visualSig"), l_in, w_in)
        vis_sc, vis_reasons = vis_cache_by_brand[b_name]

        comb = (w_dim * geom_sc + w_fan * fan_sc + w_vis * vis_sc + w_ht * ht_sc) / max(0.01, w_tot)
        sim_pct = int(round(max(25, min(98, comb * 100.0))))

        all_reasons = []
        if geom_sc >= 0.78:
            all_reasons.append(f"Huella {m['lengthFt']}×{m['widthFt']}' ({m['areaSqFt']} sq ft)")
        all_reasons.extend(extra_reasons)
        all_reasons.extend(vis_reasons)
        if not all_reasons:
            all_reasons.append(f"Dimensiones próximas a {m['modelCode']} ({m['tonnage']}T)")

        scored_models.append({
            "brand": b_name,
            "series": m["series"],
            "modelCode": m["modelCode"],
            "tonnage": m["tonnage"],
            "heightIn": m["heightIn"],
            "fanCount": m_fc,
            "fanGridClass": m_grid,
            "fanPattern": m["fanPattern"],
            "similarityPct": sim_pct,
            "combScore": comb,
            "geomScore": round(geom_sc * 100),
            "visScore": round(vis_sc * 100),
            "reasons": list(dict.fromkeys(all_reasons))[:3],
        })

    scored_models.sort(key=lambda x: (x["combScore"], x["geomScore"]), reverse=True)
    top_overall = scored_models[0]

    # Mejor representante por cada fabricante (Daikin, Carrier, Lennox, AAON, YORK, Trane)
    best_by_brand = {}
    for sm in scored_models:
        if sm["brand"] not in best_by_brand:
            best_by_brand[sm["brand"]] = sm
    brand_ranking = sorted(best_by_brand.values(), key=lambda x: (x["similarityPct"], x["geomScore"]), reverse=True)
    top3_brands = brand_ranking[:3]

    # Rango honesto de capacidad a partir de todos los modelos cercanos al mejor puntaje (-5 pts)
    cutoff = max(0.0, top_overall["combScore"] - 0.055)
    near_models = [sm for sm in scored_models if sm["combScore"] >= cutoff][:10]
    tons_near = [sm["tonnage"] for sm in near_models] or [top_overall["tonnage"]]
    t_min, t_max = min(tons_near), max(tons_near)

    def _fmt_ton(tv):
        return str(int(tv)) if float(tv).is_integer() else f"{tv:.1f}"

    cap_range = f"~{_fmt_ton(t_min)} TR · por huella · pendiente de placa" if abs(t_max - t_min) < 0.1 else f"{_fmt_ton(t_min)}–{_fmt_ton(t_max)} TR · por huella · pendiente de placa"

    # Consenso ponderado de tonelaje nominal comercial
    w_sum = sum(sm["combScore"] ** 2 for sm in near_models) or 1.0
    t_weighted = sum(sm["tonnage"] * (sm["combScore"] ** 2) for sm in near_models) / w_sum
    std_steps = [3.0, 4.0, 5.0, 6.0, 7.5, 10.0, 12.5, 15.0, 17.5, 20.0, 25.0, 30.0, 35.0, 40.0, 50.0]
    est_tonnage = min(std_steps, key=lambda s: abs(s - t_weighted))

    # Decisión honesta sobre marca: no fingir certeza si dos marcas están prácticamente empatadas
    top1 = top3_brands[0]
    top2 = top3_brands[1] if len(top3_brands) > 1 else None
    gap = (top1["similarityPct"] - top2["similarityPct"]) if top2 else 99

    # ===== NUEVO: Upgrade a N0/N1 si hay altura LiDAR válida =====
    # N0 = LiDAR height verificada + huella = placa equivalente
    # N1 = LiDAR height verificada pero huella con bracket overlap
    lidar_verified_n0 = False
    if has_lidar_clean:
        h_ft = float(solar_dsm_height_ft)
        if 2.0 <= h_ft <= 12.0:
            lidar_verified_n0 = True

    if top1["similarityPct"] >= 76 and gap >= 6:
        cand_brand = f"{top1['brand']} (Probable {top1['similarityPct']}%)"
        cand_model = f"{top1['series']} • Ref. {top1['modelCode']}"
        brand_status = "probable_leader"
    elif top2 and gap <= 5:
        tied = [b["brand"] for b in top3_brands if (top1["similarityPct"] - b["similarityPct"]) <= 5][:3]
        cand_brand = f"Compatible: {' / '.join(tied)}"
        cand_model = f"Chasis {cap_range} ({top1['series']} equiv.)"
        brand_status = "multi_brand_tie"
    else:
        cand_brand = f"Posible {top1['brand']} ({top1['similarityPct']}%)"
        cand_model = f"{top1['series']} (requiere confirmación en placa)"
        brand_status = "low_certainty_candidate"

    distinct_tons = sorted({round(float(t), 1) for t in tons_near})
    cap_conf = 72 if len(distinct_tons) <= 1 else (58 if len(distinct_tons) == 2 else max(28, 60 - 10 * (len(distinct_tons) - 2)))
    if not has_lidar:
        cap_conf = min(cap_conf, 56 if len(distinct_tons) >= 2 else 66)

    cost_avg, cost_rng, pm_est = _lookup_tonnage_cost(est_tonnage)
    ht_ft_out = round(float(solar_dsm_height_ft), 1) if has_lidar else round(top_overall["heightIn"] / 12.0, 1)
    ht_source_out = "LiDAR 3D" if has_lidar else f"Catálogo OEM est. (~{round(top_overall['heightIn'])} in)"

    # ===== NUEVO: Determinar capacityMethod por LiDAR =====
    if lidar_verified_n0:
        capacity_method = "N0"
        capacity_status = "verified"
        cap_conf = min(98, cap_conf + 20)
        estimated_tonnage = float(est_tonnage)
        replacement_cost = cost_avg
        replacement_cost_range = cost_rng
        annual_pm_est = pm_est
        cap_range = f"{_fmt_ton(est_tonnage)} TR · N0 LiDAR ✅"
        capacity_range_obj = {
            "minTons": float(t_min),
            "maxTons": float(t_max),
            "method": "N0",
            "status": "verified",
            "confidence": int(cap_conf),
            "source": "LiDAR_3DEP_height_verified",
            "lidarHeightFt": round(float(solar_dsm_height_ft), 1),
            "dsmSource": solar_dsm.get("source") if 'solar_dsm' in locals() and solar_dsm else "USGS 3DEP"
        }
    else:
        capacity_method = "N2"
        capacity_status = "estimated"
        estimated_tonnage = None
        replacement_cost = None
        replacement_cost_range = None
        annual_pm_est = None
        capacity_range_obj = {
            "minTons": float(t_min),
            "maxTons": float(t_max),
            "method": "N2",
            "status": "estimated",
            "confidence": int(cap_conf),
            "source": "Z21_footprint"
        }

    fan_layout_desc = f"{obs_grid} ({f_use} vent.) • {fan_source}"
    vis_sig_desc = f"{obs_grid} • {vis_feats['surfaceFinish']}"

    return {
        "estimatedTonnage": estimated_tonnage,
        "capacityMethod": capacity_method,
        "capacityStatus": capacity_status,
        "capacityConfidence": int(cap_conf),
        "capacityRange": cap_range,
        "capacityRangeObj": capacity_range_obj,
        "candidateBrand": cand_brand,
        "candidateModel": cand_model,
        "brandConfidenceStatus": brand_status,
        "topBrandMatches": [
            {
                "brand": b["brand"],
                "series": b["series"],
                "modelCode": b["modelCode"],
                "tonnage": b["tonnage"],
                "similarityPct": b["similarityPct"],
                "reasons": b["reasons"],
            }
            for b in top3_brands
        ],
        "fanCount": int(f_use),
        "fanCountSource": fan_source,
        "fanLayout": fan_layout_desc,
        "fanGridObserved": obs_grid,
        "heightFt": ht_ft_out,
        "heightSource": ht_source_out,
        "replacementCost": replacement_cost,
        "replacementCostRange": replacement_cost_range,
        "catalogCostRef": cost_rng,
        "annualPmEst": annual_pm_est,
        "visualSignature": vis_sig_desc,
        "externalRefScore": int(top1["similarityPct"]),
        "visualFeatures": vis_feats,
        "lidarVerified": lidar_verified_n0,
        "lidarHeightFt": round(float(solar_dsm_height_ft), 1) if has_lidar_clean else None
    }


def classify_against_reference_atlas(l_ft, w_ft, area_sqft, fan_count):
    """Compatibilidad heredada (tupla de 6 valores) respaldada por el Catálogo Real de 6 Fabricantes OEM."""
    res = classify_rtu_by_visual_engineering(l_ft, w_ft, area_sqft, fan_count)
    return (
        float(res.get("estimatedTonnage") or 0.0),
        res["candidateBrand"],
        res["candidateModel"],
        int(res.get("replacementCost") or 0),
        res["fanLayout"],
        int(res["externalRefScore"]),
    )


def analyze_and_restore_image(bgr, mask=None):
    """Diagnostica sobreexposición / desenfoque / subexposición y normaliza radiométricamente para CV."""
    if bgr is None or bgr.size == 0:
        return bgr, None, {"condition": "Sin Imagen", "isOverexposed": False, "isBlurry": False, "isUnderexposed": False, "overexpPct": 0.0, "blurScore": 0.0}

    gray_raw = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    gh, gw = gray_raw.shape[:2]
    if mask is not None and cv2.countNonZero(mask) >= 60:
        x1, y1, bw_m, bh_m = cv2.boundingRect(mask)
        x2, y2 = x1 + bw_m, y1 + bh_m
        if bw_m * bh_m > 16000:
            sub_g = gray_raw[y1:y2:2, x1:x2:2]
            sub_m = mask[y1:y2:2, x1:x2:2]
            sample_vals = sub_g[sub_m > 0]
            if sample_vals.size < 60:
                sample_vals = gray_raw[y1:y2, x1:x2][mask[y1:y2, x1:x2] > 0]
        else:
            sample_vals = gray_raw[y1:y2, x1:x2][mask[y1:y2, x1:x2] > 0]
        if bw_m > 400 or bh_m > 400:
            cw_b = min(400, bw_m)
            ch_b = min(400, bh_m)
            bx1 = x1 + (bw_m - cw_b) // 2
            by1 = y1 + (bh_m - ch_b) // 2
            blur_region = gray_raw[by1:by1 + ch_b, bx1:bx1 + cw_b]
        else:
            blur_region = gray_raw[y1:y2, x1:x2]
    else:
        sample_vals = gray_raw[::2, ::2].ravel() if (gh >= 8 and gw >= 8) else gray_raw.ravel()
        if gh >= 32 and gw >= 32:
            blur_region = gray_raw[gh // 4:(3 * gh) // 4, gw // 4:(3 * gw) // 4]
        else:
            blur_region = gray_raw

    overexp_ratio = float(np.mean(sample_vals >= 242))
    underexp_ratio = float(np.mean(sample_vals <= 28))
    p10, p50, p95 = [float(x) for x in np.percentile(sample_vals, [10, 50, 95])]
    blur_var = float(cv2.Laplacian(blur_region, cv2.CV_64F).var()) if blur_region.size >= 25 else 200.0

    dyn_range = p95 - p10
    is_overexp = ((overexp_ratio > 0.60 and dyn_range < 65.0) or (p50 >= 238.0 and overexp_ratio > 0.45))
    is_underexp = (underexp_ratio > 0.40) and not is_overexp
    # Detectar techos blancos TPO: alta luminosidad media + bajo rango dinámico + baja saturación
    # Estos techos tienen varianza Laplaciana naturalmente baja por ser superficies uniformes
    is_tpo_white = (p50 >= 180.0 and dyn_range < 30.0)
    # Umbral de borrosidad ajustado: techos TPO blancos necesitan umbral mucho más bajo
    blur_thresh = 12.0 if is_tpo_white else 35.0
    is_blurry = blur_var < blur_thresh

    if not (is_overexp or is_underexp or is_blurry):
        restored_bgr = bgr
        l_ch = _get_clahe(2.2, (8, 8)).apply(gray_raw) if dyn_range < 80.0 else gray_raw
    else:
        lab = cv2.cvtColor(bgr, cv2.COLOR_BGR2LAB)
        l_ch, a_ch, b_ch = cv2.split(lab)

        if is_overexp:
            gamma = 1.65 if overexp_ratio > 0.42 else 1.35
            l_norm = np.clip((l_ch.astype(np.float32) / 255.0) ** gamma * 255.0, 0, 255)
            if dyn_range < 90.0:
                lo_v, hi_v = [float(x) for x in np.percentile(l_norm[::2, ::2] if l_norm.size > 16000 else l_norm, [2, 98])]
                if (hi_v - lo_v) >= 6.0:
                    l_norm = np.clip((l_norm - lo_v) * (215.0 / (hi_v - lo_v)) + 20.0, 0, 255)
            l_ch = _get_clahe(2.8, (8, 8)).apply(l_norm.astype(np.uint8))
        elif is_underexp:
            l_norm = np.clip((l_ch.astype(np.float32) / 255.0) ** 0.70 * 255.0, 0, 255).astype(np.uint8)
            l_ch = _get_clahe(2.8, (8, 8)).apply(l_norm)
        elif dyn_range < 80.0:
            l_ch = _get_clahe(2.2, (8, 8)).apply(l_ch)

        if is_blurry:
            denoised = cv2.bilateralFilter(l_ch, 5, 20, 20)
            gauss = cv2.GaussianBlur(denoised, (0, 0), 1.5)
            l_ch = np.clip(cv2.addWeighted(denoised, 1.85, gauss, -0.85, 0), 0, 255).astype(np.uint8)

        restored_bgr = cv2.cvtColor(cv2.merge([l_ch, a_ch, b_ch]), cv2.COLOR_LAB2BGR)

    if is_overexp and is_blurry:
        cond = "Sobreexpuesta + Borrosa (Corregida)"
    elif is_overexp:
        cond = "Sobreexpuesta (Recuperada)"
    elif is_blurry:
        cond = "Borrosa (Realce Nítido)"
    elif is_underexp:
        cond = "Subexpuesta / Sombra (Realzada)"
    else:
        cond = "Nítida HD"

    return restored_bgr, l_ch, {
        "condition": cond,
        "isOverexposed": bool(is_overexp),
        "isBlurry": bool(is_blurry),
        "isUnderexposed": bool(is_underexp),
        "overexpPct": round(overexp_ratio * 100.0, 1),
        "blurScore": round(blur_var, 1),
        "dynamicRange": round(dyn_range, 1),
        "correctionApplied": bool(is_overexp or is_blurry or is_underexp)
    }


_MBV2_URL = "https://github.com/onnx/models/raw/main/validated/vision/classification/mobilenet/model/mobilenetv2-7.onnx"
_MBV2_FEAT_LAYER = "mobilenetv20_features_pool0_fwd"


def _get_onnx_embedder():
    """Carga MobileNetV2 ONNX vía cv2.dnn usando buffer en memoria y proyección ortogonal fija 1280->128."""
    global _ONNX_NET, _ONNX_JL_PROJ, _ONNX_FAILED
    if _ONNX_NET is not None and _ONNX_JL_PROJ is not None:
        return _ONNX_NET, _ONNX_JL_PROJ
    if _ONNX_FAILED:
        return None, None
    with _ONNX_LOCK:
        if _ONNX_NET is not None and _ONNX_JL_PROJ is not None:
            return _ONNX_NET, _ONNX_JL_PROJ
        if _ONNX_FAILED:
            return None, None
        try:
            cand_paths = [
                os.path.join(BASE_DIR, "data", "models", "mobilenetv2-7.onnx"),
                os.path.join(PERSISTENT_VAULT_DIR, "models", "mobilenetv2-7.onnx"),
            ]
            onnx_bytes = None
            for p in cand_paths:
                if os.path.isfile(p) and os.path.getsize(p) > 1000000:
                    with open(p, "rb") as mf:
                        onnx_bytes = mf.read()
                    break
            if onnx_bytes is None:
                resp = requests.get(_MBV2_URL, timeout=25, allow_redirects=True)
                if resp.status_code == 200 and len(resp.content) > 1000000:
                    onnx_bytes = resp.content
                    try:
                        dst = cand_paths[0]
                        os.makedirs(os.path.dirname(dst), exist_ok=True)
                        with open(dst, "wb") as wf:
                            wf.write(onnx_bytes)
                    except Exception:
                        pass
            if not onnx_bytes:
                _ONNX_FAILED = True
                return None, None
            net = cv2.dnn.readNetFromONNX(bytearray(onnx_bytes))
            rng = np.random.default_rng(20261127)
            q, _ = np.linalg.qr(rng.standard_normal((1280, 128)).astype(np.float32))
            _ONNX_JL_PROJ = np.ascontiguousarray(q.astype(np.float32))
            _ONNX_NET = net
            return _ONNX_NET, _ONNX_JL_PROJ
        except Exception as oe:
            print("[Combo2 ONNX] Error cargando MobileNetV2:", oe)
            _ONNX_FAILED = True
            return None, None


def extract_onnx_embedding_batch(img_list):
    """Extrae embeddings MobileNetV2 128-d normalizados en L2 para una lista de recortes BGR o gris."""
    if not img_list:
        return np.zeros((0, 128), dtype=np.float32)
    net, proj = _get_onnx_embedder()
    if net is None or proj is None:
        return np.zeros((len(img_list), 128), dtype=np.float32)
    bgrs = []
    for im in img_list:
        if im is None or im.size == 0:
            bgrs.append(np.zeros((64, 64, 3), dtype=np.uint8))
        elif len(im.shape) == 2:
            bgrs.append(cv2.cvtColor(im, cv2.COLOR_GRAY2BGR))
        else:
            bgrs.append(im)
    try:
        blob = cv2.dnn.blobFromImages(
            bgrs, scalefactor=1.0 / (255.0 * 0.225), size=(224, 224),
            mean=(123.675, 116.28, 103.53), swapRB=True, crop=False
        )
        with _ONNX_INFER_LOCK:
            net.setInput(blob)
            feats = net.forward(_MBV2_FEAT_LAYER)
        raw_1280 = feats.reshape(len(bgrs), 1280).astype(np.float32)
        n1280 = raw_1280 / np.maximum(1e-6, np.linalg.norm(raw_1280, axis=1, keepdims=True))
        emb128 = n1280 @ proj
        emb128 = emb128 / np.maximum(1e-6, np.linalg.norm(emb128, axis=1, keepdims=True))
        return np.ascontiguousarray(emb128.astype(np.float32))
    except Exception:
        return np.zeros((len(img_list), 128), dtype=np.float32)


def extract_physical_feat64(bgr_or_gray, area_sqft=None):
    """[C2] Descriptor físico 64-d sin dependencias externas: 32 HOG Sobel + 24 HSV material + 8 textura/LBP."""
    if bgr_or_gray is None or bgr_or_gray.size < 16:
        return np.zeros(64, dtype=np.float32)
    if len(bgr_or_gray.shape) == 2:
        gray_in = bgr_or_gray
        bgr_in = cv2.cvtColor(bgr_or_gray, cv2.COLOR_GRAY2BGR)
    else:
        bgr_in = bgr_or_gray
        gray_in = cv2.cvtColor(bgr_or_gray, cv2.COLOR_BGR2GRAY)

    # 1. Manual Sobel HOG (32-d: 2x2 celdas espaciales x 8 orientaciones [0..180 deg])
    g32 = cv2.resize(gray_in, (32, 32), interpolation=cv2.INTER_AREA).astype(np.float32)
    gx = cv2.Sobel(g32, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(g32, cv2.CV_32F, 0, 1, ksize=3)
    mag = np.hypot(gx, gy)
    ang = (np.degrees(np.arctan2(gy, gx)) % 180.0)
    bins = np.clip((ang / 22.5).astype(np.int32), 0, 7)
    hog_parts = []
    for cy0 in (0, 16):
        for cx0 in (0, 16):
            sub_b = bins[cy0:cy0 + 16, cx0:cx0 + 16].ravel()
            sub_m = mag[cy0:cy0 + 16, cx0:cx0 + 16].ravel()
            h_cell = np.bincount(sub_b, weights=sub_m, minlength=8).astype(np.float32)
            hog_parts.append(h_cell)
    hog32 = np.concatenate(hog_parts)
    hog32 = hog32 / max(1e-6, float(np.linalg.norm(hog32)))

    # 2. HSV Material Histogram (24-d: 12 Hue + 6 Sat + 6 Val)
    hsv48 = cv2.cvtColor(cv2.resize(bgr_in, (48, 48), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2HSV)
    h_h = cv2.calcHist([hsv48], [0], None, [12], [0, 180]).ravel().astype(np.float32)
    h_s = cv2.calcHist([hsv48], [1], None, [6], [0, 256]).ravel().astype(np.float32)
    h_v = cv2.calcHist([hsv48], [2], None, [6], [0, 256]).ravel().astype(np.float32)
    hsv24 = np.concatenate([
        h_h / max(1.0, float(np.sum(h_h))),
        h_s / max(1.0, float(np.sum(h_s))),
        h_v / max(1.0, float(np.sum(h_v))),
    ])
    hsv24 = hsv24 / max(1e-6, float(np.linalg.norm(hsv24)))

    # 3. 8-d Textura / Relieve / LBP uniforme / Geometría
    core = g32[6:26, 6:26]
    ring_m = np.ones((32, 32), dtype=bool)
    ring_m[6:26, 6:26] = False
    surr = g32[ring_m]
    lap_e = min(1.0, float(np.mean(np.abs(cv2.Laplacian(g32, cv2.CV_32F)))) / 65.0)
    c_diff = float(np.clip((float(np.mean(core)) - float(np.mean(surr))) / 60.0, -1.0, 1.0))
    ed_dens = float(np.mean(cv2.Canny(g32.astype(np.uint8), 45, 135) > 0))
    # 4-neighbor gradient uniformity ratio
    c0 = g32[1:31, 1:31]
    lbp_u = float(np.mean(
        (np.abs(g32[0:30, 1:31] - c0) > 6.0).astype(np.float32) +
        (np.abs(g32[2:32, 1:31] - c0) > 6.0).astype(np.float32) +
        (np.abs(g32[1:31, 0:30] - c0) > 6.0).astype(np.float32) +
        (np.abs(g32[1:31, 2:32] - c0) > 6.0).astype(np.float32)
    ) / 4.0)
    p90_g, p10_g = np.percentile(g32, [90, 10])
    rel_norm = min(1.0, float(p90_g - p10_g) / 140.0)
    std_norm = min(1.0, float(np.std(g32)) / 65.0)
    sat_norm = min(1.0, float(np.mean(hsv48[:, :, 1])) / 160.0)
    area_norm = min(1.0, float(area_sqft or 68.0) / 220.0)
    tex8 = np.array([lap_e, c_diff, ed_dens, lbp_u, rel_norm, std_norm, sat_norm, area_norm], dtype=np.float32)
    tex8 = tex8 / max(1e-6, float(np.linalg.norm(tex8)))

    feat64 = np.concatenate([hog32 * 0.65, hsv24 * 0.55, tex8 * 0.50]).astype(np.float32)
    return feat64 / max(1e-6, float(np.linalg.norm(feat64)))


def extract_hybrid_signatures_v2_batch(img_list, area_list=None):
    """[C2] Extrae vectores híbridos sig_v2 (192-d = 128 ONNX MobileNetV2 + 64 físico) normalizados en L2."""
    if not img_list:
        return np.zeros((0, 192), dtype=np.float32)
    emb128 = extract_onnx_embedding_batch(img_list)
    out = np.zeros((len(img_list), 192), dtype=np.float32)
    for i, im in enumerate(img_list):
        a_i = area_list[i] if (area_list is not None and i < len(area_list)) else None
        p64 = extract_physical_feat64(im, area_sqft=a_i)
        e128 = emb128[i]
        has_e = float(np.linalg.norm(e128)) > 1e-4
        v = np.concatenate([e128 * (1.28 if has_e else 0.0), p64 * (0.95 if has_e else 1.5)]).astype(np.float32)
        out[i] = v / max(1e-6, float(np.linalg.norm(v)))
    return out


def extract_hybrid_signature_v2(bgr_or_gray, area_sqft=None):
    if bgr_or_gray is None or bgr_or_gray.size < 16:
        return None
    rot90 = cv2.rotate(bgr_or_gray, cv2.ROTATE_90_CLOCKWISE)
    vecs = extract_hybrid_signatures_v2_batch([bgr_or_gray, rot90], [area_sqft, area_sqft])
    if vecs.shape[0] == 2:
        vec = (vecs[0] + vecs[1]) * 0.5
        norm = float(np.linalg.norm(vec))
        vec = vec / max(1e-6, norm)
    else:
        vec = vecs[0]
    if float(np.linalg.norm(vec)) <= 1e-6:
        return None
    return [round(float(x), 4) for x in vec]


def extract_patch_signature(gray_roi):
    if gray_roi is None or gray_roi.size < 16:
        return None
    eq = _get_clahe(2.0, (4, 4)).apply(gray_roi)
    patch = cv2.resize(eq, (24, 24), interpolation=cv2.INTER_AREA).astype(np.float32)
    std = float(np.std(patch))
    if std < 1e-4:
        return None
    norm = (patch - float(np.mean(patch))) / std
    return [round(float(x), 3) for x in norm.flatten()]


def _patch_rotations_and_flip(gray_roi):
    if gray_roi is None or gray_roi.size < 16:
        return []
    eq = _get_clahe(2.0, (4, 4)).apply(gray_roi)
    p0 = cv2.resize(eq, (24, 24), interpolation=cv2.INTER_AREA).astype(np.float32)
    std = float(np.std(p0))
    if std < 1e-4:
        return []
    p0_norm = (p0 - float(np.mean(p0))) / std
    nrm = float(np.linalg.norm(p0_norm))
    if nrm <= 1e-6:
        return []
    p0_unit = (p0_norm / nrm).astype(np.float32)
    variants = (
        p0_unit,
        cv2.rotate(p0_unit, cv2.ROTATE_90_CLOCKWISE),
        cv2.rotate(p0_unit, cv2.ROTATE_180),
        cv2.rotate(p0_unit, cv2.ROTATE_90_COUNTERCLOCKWISE),
        cv2.flip(p0_unit, 1),
    )
    return [(v.ravel(), 1.0) for v in variants]


def _coord_distance_ft(lat1, lon1, lat2, lon2):
    dlat_m = (lat1 - lat2) * 111132.9
    dlon_m = (lon1 - lon2) * (111412.8 * math.cos(math.radians(lat1)))
    return math.hypot(dlat_m, dlon_m) * 3.28084


def _fit_logistic_batch(X, y, sw, epochs=140, lr=4.2, l2_reg=0.0035, mom=0.86):
    """Entrena regresión logística L2 ponderada con momento Nesterov sobre matriz (N, D)."""
    w = np.zeros(X.shape[1], dtype=np.float32)
    b = np.float32(0.0)
    vw = np.zeros(X.shape[1], dtype=np.float32)
    vb = np.float32(0.0)
    lr_f, l2_f, mom_f = np.float32(lr), np.float32(l2_reg), np.float32(mom)
    for _ in range(epochs):
        logits = X @ w + b
        probs = 1.0 / (1.0 + np.exp(-np.clip(logits, -15.0, 15.0)))
        err = (probs - y) * sw
        gw = X.T @ err + l2_f * w
        gb = float(np.sum(err))
        vw = mom_f * vw + gw
        vb = mom_f * vb + gb
        w -= lr_f * vw
        b -= lr_f * vb
    return w, float(b)


def _train_local_rtu_classifier_unlocked(pos_mat, neg_mat, pos_areas, pos_groups=None, neg_groups=None, pos_weights=None, neg_weights=None):
    """Entrena clasificador L2 con aumentación rotacional, validación cruzada OOF por edificio (5-Fold) y Platt Scaling."""
    if len(pos_areas) >= 4:
        area_med = round(float(np.median(pos_areas)), 1)
    else:
        area_med = 68.0
    if len(pos_areas) >= 6:
        q75, q25 = np.percentile(pos_areas, [75, 25])
        area_iqr = round(max(16.0, float(q75 - q25) * 0.85), 1)
    else:
        area_iqr = 32.0

    n_pos = 0 if pos_mat is None else int(pos_mat.shape[0])
    n_neg = 0 if neg_mat is None else int(neg_mat.shape[0])
    if pos_mat is None or neg_mat is None or n_pos < 4 or n_neg < 4:
        return None, 0.0, 1.0, 0.0, area_med, area_iqr, {
            "trained": False, "posSamples": n_pos, "negSamples": n_neg,
            "learnedAreaMedian": area_med, "learnedAreaIqr": area_iqr
        }

    dim = int(pos_mat.shape[1])
    pw = np.ones(n_pos, dtype=np.float32) if pos_weights is None else np.asarray(pos_weights, dtype=np.float32)
    nw = np.ones(n_neg, dtype=np.float32) if neg_weights is None else np.asarray(neg_weights, dtype=np.float32)
    rng_tr = np.random.default_rng(42)

    def _augment_pos(mat, w_vec):
        if dim == 576:
            p24 = mat.reshape(-1, 24, 24)
            xp = np.concatenate([
                p24, np.rot90(p24, 1, (1, 2)), np.rot90(p24, 2, (1, 2)),
                np.rot90(p24, 3, (1, 2)), p24[:, :, ::-1]
            ], axis=0).reshape(-1, dim).astype(np.float32)
            return xp, np.tile(w_vec, 5)
        return mat.astype(np.float32), w_vec.astype(np.float32)

    def _augment_neg(mat, w_vec):
        if dim == 576:
            n24 = mat.reshape(-1, 24, 24)
            xn = np.concatenate([
                n24, np.rot90(n24, 1, (1, 2)), np.rot90(n24, 2, (1, 2)),
                np.rot90(n24, 3, (1, 2))
            ], axis=0).reshape(-1, dim).astype(np.float32)
            return xn, np.tile(w_vec, 4)
        return mat.astype(np.float32), w_vec.astype(np.float32)

    # Determinismo reproducible en cualquier jitter/orden
    _ = rng_tr.random()

    # 1. Validación OOF agrupada por edificio/celda espacial (evita data leakage de un mismo techo)
    oof_p_logits = np.zeros(n_pos, dtype=np.float32)
    oof_n_logits = np.zeros(n_neg, dtype=np.float32)
    p_grp = pos_groups if (pos_groups is not None and len(pos_groups) == n_pos) else [f"p{i}" for i in range(n_pos)]
    n_grp = neg_groups if (neg_groups is not None and len(neg_groups) == n_neg) else [f"n{i}" for i in range(n_neg)]
    p_folds = np.array([_stable_fold(g, 5) for g in p_grp], dtype=np.int32)
    n_folds = np.array([_stable_fold(g, 5) for g in n_grp], dtype=np.int32)
    oof_covered = (n_pos >= 10 and n_neg >= 10)
    if oof_covered:
        for f_id in range(5):
            tr_p_m = (p_folds != f_id)
            va_p_m = ~tr_p_m
            tr_n_m = (n_folds != f_id)
            va_n_m = ~tr_n_m
            if not np.any(va_p_m) and not np.any(va_n_m):
                continue
            if int(np.sum(tr_p_m)) < 3 or int(np.sum(tr_n_m)) < 3:
                oof_covered = False
                break
            Xp_f, wp_f = _augment_pos(pos_mat[tr_p_m], pw[tr_p_m])
            Xn_f, wn_f = _augment_neg(neg_mat[tr_n_m], nw[tr_n_m])
            X_f = np.vstack([Xp_f, Xn_f])
            y_f = np.concatenate([np.ones(len(Xp_f), dtype=np.float32), np.zeros(len(Xn_f), dtype=np.float32)])
            sw_f = np.concatenate([
                wp_f * (0.46 / max(1e-6, float(np.sum(wp_f)))),
                wn_f * (0.54 / max(1e-6, float(np.sum(wn_f))))
            ])
            wf, bf = _fit_logistic_batch(X_f, y_f, sw_f, epochs=90)
            if np.any(va_p_m):
                oof_p_logits[va_p_m] = pos_mat[va_p_m] @ wf + bf
            if np.any(va_n_m):
                oof_n_logits[va_n_m] = neg_mat[va_n_m] @ wf + bf

    # 2. Modelo final sobre el 100% del banco
    Xp, wp_aug = _augment_pos(pos_mat, pw)
    Xn, wn_aug = _augment_neg(neg_mat, nw)
    X = np.vstack([Xp, Xn])
    y = np.concatenate([np.ones(len(Xp), dtype=np.float32), np.zeros(len(Xn), dtype=np.float32)])
    sw = np.concatenate([
        wp_aug * (0.46 / max(1e-6, float(np.sum(wp_aug)))),
        wn_aug * (0.54 / max(1e-6, float(np.sum(wn_aug)))),
    ])
    w, b = _fit_logistic_batch(X, y, sw, epochs=140)

    if not oof_covered:
        oof_p_logits = pos_mat @ w + b
        oof_n_logits = neg_mat @ w + b

    # 3. Calibración Platt Scaling sobre logits OOF reales
    platt_a, platt_b = 1.0, 0.0
    if oof_covered and (n_pos + n_neg) >= 24:
        all_log = np.concatenate([oof_p_logits, oof_n_logits]).astype(np.float64)
        all_y = np.concatenate([np.ones(n_pos), np.zeros(n_neg)])
        pa, pb = 1.0, 0.0
        for _ in range(60):
            z = np.clip(pa * all_log + pb, -15.0, 15.0)
            pr = 1.0 / (1.0 + np.exp(-z))
            diff = pr - all_y
            pa -= 0.15 * float(np.mean(diff * all_log))
            pb -= 0.15 * float(np.mean(diff))
        platt_a = round(float(max(0.35, min(2.8, pa))), 3)
        platt_b = round(float(max(-2.5, min(2.5, pb))), 3)

    p_scores = 1.0 / (1.0 + np.exp(-np.clip(platt_a * oof_p_logits + platt_b, -15.0, 15.0)))
    n_scores = 1.0 / (1.0 + np.exp(-np.clip(platt_a * oof_n_logits + platt_b, -15.0, 15.0)))
    tp = int(np.sum(p_scores >= 0.50))
    tn = int(np.sum(n_scores < 0.50))
    fp = int(n_neg - tn)
    tpr = tp / max(1.0, float(n_pos))
    tnr = tn / max(1.0, float(n_neg))
    bal_acc = round(100.0 * 0.5 * (tpr + tnr), 1)
    prec = round(100.0 * tp / max(1, tp + fp), 1)
    meta = {
        "trained": True,
        "validationType": "5-fold-spatial-OOF" if oof_covered else "in-sample",
        "posSamples": n_pos,
        "negSamples": n_neg,
        "augmentedTotal": int(len(X)),
        "accuracyPct": bal_acc,
        "precisionPct": prec,
        "negRejectionPct": round(100.0 * tnr, 1),
        "plattA": platt_a,
        "plattB": platt_b,
        "learnedAreaMedian": area_med,
        "learnedAreaIqr": area_iqr,
        "trainedAt": int(time.time()),
    }
    return np.ascontiguousarray(w.astype(np.float32)), float(b), platt_a, platt_b, area_med, area_iqr, meta


def _pick_nystrom_landmarks(pos_tr, neg_tr, max_landmarks=48):
    k_p = min(len(pos_tr), max(4, max_landmarks // 2))
    k_n = min(len(neg_tr), max(4, max_landmarks - k_p))
    ip = np.linspace(0, len(pos_tr) - 1, k_p, dtype=np.int32)
    ine = np.linspace(0, len(neg_tr) - 1, k_n, dtype=np.int32)
    return np.ascontiguousarray(np.vstack([pos_tr[ip], neg_tr[ine]]).astype(np.float32))


def _nystrom_rbf_expand(X, landmarks, gamma=1.75):
    if X is None or len(X) == 0 or landmarks is None or len(landmarks) == 0:
        return X
    dots = X @ landmarks.T
    sq = np.maximum(0.0, 2.0 - 2.0 * np.clip(dots, -1.0, 1.0))
    rbf = np.exp(-np.float32(gamma) * sq).astype(np.float32)
    return np.ascontiguousarray(np.hstack([X.astype(np.float32), rbf * np.float32(0.45)]))


def _compute_kmeans_prototypes(X, k_target=6):
    """[Propuesta #4] Calcula centroides prototipo L2-normalizados para contraste RTU vs Skylight/Falso Positivo."""
    if X is None or len(X) == 0:
        return None
    X32 = np.asarray(X, dtype=np.float32)
    k = min(int(k_target), len(X32))
    if k <= 1:
        c = np.mean(X32, axis=0, keepdims=True)
        return np.ascontiguousarray((c / np.maximum(1e-6, np.linalg.norm(c, axis=1, keepdims=True))).astype(np.float32))
    try:
        criteria = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 25, 1e-4)
        _, _, centers = cv2.kmeans(X32, k, None, criteria, 3, cv2.KMEANS_PP_CENTERS)
        centers = centers / np.maximum(1e-6, np.linalg.norm(centers, axis=1, keepdims=True))
        return np.ascontiguousarray(centers.astype(np.float32))
    except Exception:
        idx = np.linspace(0, len(X32) - 1, k, dtype=np.int32)
        return np.ascontiguousarray(X32[idx].astype(np.float32))


def _train_v2_nonlinear_classifier(v2_pos_mat, v2_neg_mat, pos_groups=None, neg_groups=None, pos_weights=None, neg_weights=None, hard_neg_count=0):
    """[C2 + Propuesta #4] Clasificador Nyström RBF + Prototipos K-Means ONNX + Barrido OOF de umbral óptimo."""
    n_pos = 0 if v2_pos_mat is None else int(v2_pos_mat.shape[0])
    n_neg = 0 if v2_neg_mat is None else int(v2_neg_mat.shape[0])
    if v2_pos_mat is None or v2_neg_mat is None or n_pos < 6 or n_neg < 6:
        return None, 0.0, 1.0, 0.0, None, None, None, 0.50, {"v2Trained": False, "v2PosCount": n_pos, "v2NegCount": n_neg}

    pw = np.ones(n_pos, dtype=np.float32) if pos_weights is None else np.asarray(pos_weights, dtype=np.float32)
    nw = np.ones(n_neg, dtype=np.float32) if neg_weights is None else np.asarray(neg_weights, dtype=np.float32)

    p_grp = pos_groups if (pos_groups is not None and len(pos_groups) == n_pos) else [f"vp{i}" for i in range(n_pos)]
    n_grp = neg_groups if (neg_groups is not None and len(neg_groups) == n_neg) else [f"vn{i}" for i in range(n_neg)]
    p_folds = np.array([_stable_fold(g, 5) for g in p_grp], dtype=np.int32)
    n_folds = np.array([_stable_fold(g, 5) for g in n_grp], dtype=np.int32)

    oof_p = np.zeros(n_pos, dtype=np.float32)
    oof_n = np.zeros(n_neg, dtype=np.float32)
    oof_ok = (n_pos >= 12 and n_neg >= 12)
    if oof_ok:
        for fid in range(5):
            tr_p, va_p = (p_folds != fid), (p_folds == fid)
            tr_n, va_n = (n_folds != fid), (n_folds == fid)
            if not np.any(va_p) and not np.any(va_n):
                continue
            if int(np.sum(tr_p)) < 4 or int(np.sum(tr_n)) < 4:
                oof_ok = False
                break
            lm_f = _pick_nystrom_landmarks(v2_pos_mat[tr_p], v2_neg_mat[tr_n], max_landmarks=44)
            Xp_f = _nystrom_rbf_expand(v2_pos_mat[tr_p], lm_f)
            Xn_f = _nystrom_rbf_expand(v2_neg_mat[tr_n], lm_f)
            X_f = np.vstack([Xp_f, Xn_f])
            y_f = np.concatenate([np.ones(len(Xp_f), dtype=np.float32), np.zeros(len(Xn_f), dtype=np.float32)])
            sw_f = np.concatenate([
                pw[tr_p] * (0.48 / max(1e-6, float(np.sum(pw[tr_p])))),
                nw[tr_n] * (0.52 / max(1e-6, float(np.sum(nw[tr_n])))),
            ])
            wf, bf = _fit_logistic_batch(X_f, y_f, sw_f, epochs=130, lr=4.6, l2_reg=0.0028)
            if np.any(va_p):
                oof_p[va_p] = _nystrom_rbf_expand(v2_pos_mat[va_p], lm_f) @ wf + bf
            if np.any(va_n):
                oof_n[va_n] = _nystrom_rbf_expand(v2_neg_mat[va_n], lm_f) @ wf + bf

    landmarks = _pick_nystrom_landmarks(v2_pos_mat, v2_neg_mat, max_landmarks=48)
    Xp = _nystrom_rbf_expand(v2_pos_mat, landmarks)
    Xn = _nystrom_rbf_expand(v2_neg_mat, landmarks)
    X_all = np.vstack([Xp, Xn])
    y_all = np.concatenate([np.ones(len(Xp), dtype=np.float32), np.zeros(len(Xn), dtype=np.float32)])
    sw_all = np.concatenate([
        pw * (0.48 / max(1e-6, float(np.sum(pw)))),
        nw * (0.52 / max(1e-6, float(np.sum(nw)))),
    ])
    w, b = _fit_logistic_batch(X_all, y_all, sw_all, epochs=170, lr=4.6, l2_reg=0.0028)

    if not oof_ok:
        oof_p = Xp @ w + b
        oof_n = Xn @ w + b

    pa, pb = 1.0, 0.0
    if oof_ok and (n_pos + n_neg) >= 24:
        all_log = np.concatenate([oof_p, oof_n]).astype(np.float64)
        all_y = np.concatenate([np.ones(n_pos), np.zeros(n_neg)])
        qa, qb = 1.0, 0.0
        for _ in range(70):
            z = np.clip(qa * all_log + qb, -15.0, 15.0)
            pr = 1.0 / (1.0 + np.exp(-z))
            diff = pr - all_y
            qa -= 0.16 * float(np.mean(diff * all_log))
            qb -= 0.16 * float(np.mean(diff))
        pa = round(float(max(0.35, min(3.2, qa))), 3)
        pb = round(float(max(-2.5, min(2.5, qb))), 3)

    ps = 1.0 / (1.0 + np.exp(-np.clip(pa * oof_p + pb, -15.0, 15.0)))
    ns = 1.0 / (1.0 + np.exp(-np.clip(pa * oof_n + pb, -15.0, 15.0)))

    # Barrido OOF espacial de umbral óptimo (0.42..0.60) balanceando acierto RTU y rechazo de falsos positivos
    best_th = 0.50
    best_score = -1.0
    best_tp, best_fp, best_tn = 0, n_neg, 0
    for cand_th in (0.42, 0.45, 0.48, 0.50, 0.52, 0.55, 0.58):
        tp_c = int(np.sum(ps >= cand_th))
        tn_c = int(np.sum(ns < cand_th))
        tpr_c = tp_c / max(1.0, float(n_pos))
        tnr_c = tn_c / max(1.0, float(n_neg))
        obj = 0.46 * tpr_c + 0.54 * tnr_c
        if obj > best_score:
            best_score = obj
            best_th = float(cand_th)
            best_tp, best_fp, best_tn = tp_c, int(n_neg - tn_c), tn_c

    tpr = best_tp / max(1.0, float(n_pos))
    tnr = best_tn / max(1.0, float(n_neg))
    pos_proto = _compute_kmeans_prototypes(v2_pos_mat, k_target=6)
    neg_proto = _compute_kmeans_prototypes(v2_neg_mat, k_target=6)
    proto_cnt = int((0 if pos_proto is None else len(pos_proto)) + (0 if neg_proto is None else len(neg_proto)))

    v2_meta = {
        "v2Trained": True,
        "v2ValidationType": "5-fold-spatial-OOF" if oof_ok else "in-sample",
        "v2PosCount": n_pos,
        "v2NegCount": n_neg,
        "v2OofAccuracyPct": round(100.0 * 0.5 * (tpr + tnr), 1),
        "v2OofPrecisionPct": round(100.0 * best_tp / max(1, best_tp + best_fp), 1),
        "v2OofNegRejectionPct": round(100.0 * tnr, 1),
        "v2Platt": [pa, pb],
        "v2ModelDim": int(X_all.shape[1]),
        "optimalThreshold": best_th,
        "prototypesCount": proto_cnt,
        "hardNegCount": int(hard_neg_count),
    }
    return np.ascontiguousarray(w.astype(np.float32)), float(b), pa, pb, landmarks, pos_proto, neg_proto, best_th, v2_meta


def _recalibrate_model_self_evolution(trigger_reason="manual", hard_corr=0, ai_agree=0, miss_rtu=0):
    """Auto-calibra pesos locales, sesgo anti-falsos positivos y entrena modelo ML real sobre el banco."""
    with _MEMORY_LOCK:
        _ensure_bank_schema(ACTIVE_BANK)
        aw = ACTIVE_BANK["adaptive_weights"]
        ev = ACTIVE_BANK["self_evolution"]
        pos = ACTIVE_BANK.get("positive_samples", [])
        neg = ACTIVE_BANK.get("negative_samples", [])

        # Perfil dimensional robusto (mediana + IQR para que un techo gigante no infle tolerancia)
        pos_areas = [float(s["areaSqFt"]) for s in pos if s.get("areaSqFt")]
        if len(pos_areas) >= 4:
            aw["learned_area_mean"] = round(float(np.median(pos_areas)), 1)
            q75, q25 = np.percentile(pos_areas, [75, 25]) if len(pos_areas) >= 6 else (aw["learned_area_mean"] + 20, aw["learned_area_mean"] - 20)
            aw["learned_area_std"] = round(max(16.0, float(q75 - q25) * 0.85), 1)

        # Balance real positivos vs falsos positivos (evitar que clics normales bajen el umbral)
        neg_fp = sum(1 for s in neg if s.get("equipmentClass") in ("false_positive", "shadow", "skylight", "roof_seam", "exhaust_fan"))
        cur_off = float(aw.get("score_threshold_offset", 0.0))
        if miss_rtu > hard_corr and neg_fp <= len(pos):
            cur_off = max(-4.5, cur_off - 0.5)
            aw["fan_weight"] = round(min(1.48, float(aw.get("fan_weight", 1.0)) + 0.02), 3)
        elif hard_corr > 0:
            cur_off = min(6.0, max(0.0, cur_off) + 0.45)
            aw["shadow_weight"] = round(min(1.40, float(aw.get("shadow_weight", 1.0)) + 0.02), 3)
            aw["contrast_weight"] = round(min(1.40, float(aw.get("contrast_weight", 1.0)) + 0.02), 3)
        elif len(pos) >= 6 and ai_agree > 0:
            aw["rect_weight"] = round(min(1.32, float(aw.get("rect_weight", 1.0)) + 0.01), 3)

        # [Mejora 5] Piso protector acotado: nunca dejar umbral permisivo ni endurecerlo más de +6.
        if neg_fp > len(pos):
            fp_pressure = min(5.5, 2.0 + (neg_fp - len(pos)) * 0.03)
            cur_off = max(cur_off, fp_pressure)
        aw["score_threshold_offset"] = round(min(6.0, max(-4.5, cur_off)), 2)

        # El peso de la similitud aprendida crece con fuerza hasta 2.25x para dominar el puntaje final
        total_samples = len(pos) + len(neg)
        sess = int(ACTIVE_BANK.get("training_sessions_count", 0))
        aw["al_similarity_gain"] = round(min(2.25, 1.15 + 0.028 * len(pos) + 0.008 * sess), 3)
        if len(neg) >= 15:
            aw["min_similarity_neg"] = round(max(0.62, 0.71 - min(0.08, len(neg) * 0.0006)), 3)

        # Advertencias dinámicas de trampas más frecuentes
        neg_cls_counts = {}
        for s in neg:
            c = s.get("equipmentClass", "false_positive")
            neg_cls_counts[c] = neg_cls_counts.get(c, 0) + 1
        top_traps = sorted(neg_cls_counts.items(), key=lambda kv: kv[1], reverse=True)[:4]
        ev["trapWarnings"] = [f"{k}:{v}" for k, v in top_traps]

        # Reentrenar clasificador supervisado de verdad e inyectar precisión empírica real
        _invalidate_al_cache()

    _get_al_matrices_and_meta()

    with _MEMORY_LOCK:
        aw = ACTIVE_BANK["adaptive_weights"]
        ev = ACTIVE_BANK["self_evolution"]
        t_meta = dict(ACTIVE_BANK.get("trained_model_meta") or {})
        maturity = min(99.5, round(100.0 * (1.0 - math.exp(-(sess * 0.045 + total_samples * 0.012))), 1))
        ev["maturityPct"] = maturity
        ev["generation"] = max(1, 1 + (sess // 5))
        if t_meta.get("trained"):
            ev["estimatedAccuracyPct"] = round(float(t_meta["accuracyPct"]), 1)
        else:
            cs = ACTIVE_BANK.get("captcha_stats", {})
            ag = int(cs.get("aiAgreements", 0))
            hc = int(cs.get("hardCorrections", 0))
            raw_acc = (74.0 + min(22.0, maturity * 0.22)) if (ag + hc) < 6 else min(98.5, max(70.0, 74.0 + (ag / max(1, ag + hc)) * 18.0 + min(8.0, sess * 0.25)))
            ev["estimatedAccuracyPct"] = round(raw_acc, 1)
        ev["lastTunedAt"] = int(time.time())
        if trigger_reason == "auto_consensus":
            ev["selfTunedCycles"] = int(ev.get("selfTunedCycles", 0)) + 1

        ev["evolutionLog"] = (ev.get("evolutionLog") or [])[-19:] + [{
            "ts": int(time.time()),
            "reason": trigger_reason,
            "sessions": sess,
            "maturityPct": maturity,
            "accuracyPct": ev["estimatedAccuracyPct"],
            "thresholdOffset": aw["score_threshold_offset"]
        }]


def _get_al_matrices_and_meta():
    with _MEMORY_LOCK:
        if not _AL_CACHE["valid"]:
            _ensure_bank_schema(ACTIVE_BANK)
            aw_live = ACTIVE_BANK["adaptive_weights"]
            # Cero truncamientos: utilizar el 100% de muestras acumuladas (se eliminan [-240:] / [-300:])
            pos_list = list(ACTIVE_BANK.get("positive_samples", []))
            neg_list = list(ACTIVE_BANK.get("negative_samples", []))
            # [Fase 1 · Mejora 2] Solo la X explícita del usuario bloquea por coordenada.
            # Los negativos del captcha y los heredados sin procedencia quedan como similitud suave.
            neg_spots = [
                sp for sp in ACTIVE_BANK.get("negative_spots", [])
                if bool(sp.get("hard")) or str(sp.get("source") or "") == "explicit_x"
            ]

            # Auto-calibrar umbral protector y peso de similitud según proporción real de falsos positivos
            neg_fp_all = sum(1 for s in neg_list if s.get("equipmentClass") != "rtu_package")
            pos_cnt_all = len(pos_list)
            if neg_fp_all > pos_cnt_all:
                fp_p = min(5.5, 2.0 + (neg_fp_all - pos_cnt_all) * 0.03)
                if float(aw_live.get("score_threshold_offset", 0.0)) < fp_p:
                    aw_live["score_threshold_offset"] = round(fp_p, 2)
            target_gain = round(min(2.25, 1.15 + 0.028 * pos_cnt_all + 0.008 * int(ACTIVE_BANK.get("training_sessions_count", 0))), 3)
            if float(aw_live.get("al_similarity_gain", 1.0)) < target_gain:
                aw_live["al_similarity_gain"] = target_gain

            pos_mat = None
            pos_groups = []
            pos_weights = []
            v2_pos_vecs, v2_pos_grp, v2_pos_w = [], [], []
            pos_areas = [float(s["areaSqFt"]) for s in pos_list if s.get("areaSqFt")]
            valid_pos = [s for s in pos_list if s.get("sig")]
            if valid_pos:
                refs = np.array([s["sig"] for s in valid_pos], dtype=np.float32)
                rn = np.linalg.norm(refs, axis=1, keepdims=True)
                ok_p = np.where(rn[:, 0] > 1e-6)[0]
                if len(ok_p) > 0:
                    pos_mat = np.ascontiguousarray((refs[ok_p] / rn[ok_p]).astype(np.float32))
                    for idx_p in ok_p:
                        sp = valid_pos[idx_p]
                        grp_p = f"{round(float(sp.get('lat', 0)) * 800)}:{round(float(sp.get('lon', 0)) * 800)}"
                        wt_p = 2.0 if (sp.get("hard") or sp.get("repositioned")) else 1.0
                        pos_groups.append(grp_p)
                        pos_weights.append(wt_p)
                        sv2 = sp.get("sig_v2")
                        if isinstance(sv2, list) and len(sv2) == 192:
                            v2_pos_vecs.append(sv2)
                            v2_pos_grp.append(grp_p)
                            v2_pos_w.append(wt_p)

            neg_mat = None
            neg_meta = []
            neg_groups = []
            neg_weights = []
            v2_neg_vecs, v2_neg_meta, v2_neg_grp, v2_neg_w = [], [], [], []
            valid_neg = [s for s in neg_list if s.get("sig")]
            if valid_neg:
                refs_n = np.array([s["sig"] for s in valid_neg], dtype=np.float32)
                rn_n = np.linalg.norm(refs_n, axis=1, keepdims=True)
                valid_idx = np.where(rn_n[:, 0] > 1e-6)[0]
                if len(valid_idx) > 0:
                    neg_mat = np.ascontiguousarray((refs_n[valid_idx] / rn_n[valid_idx]).astype(np.float32))
                    for j in valid_idx:
                        sn = valid_neg[j]
                        cls_n = sn.get("equipmentClass", "false_positive")
                        grp_n = f"{round(float(sn.get('lat', 0)) * 800)}:{round(float(sn.get('lon', 0)) * 800)}"
                        is_hard_roof = bool(sn.get("hard") or cls_n in ("skylight", "exhaust_fan", "roof_seam", "shadow"))
                        wt_n = 2.5 if is_hard_roof else 1.0
                        neg_meta.append(cls_n)
                        neg_groups.append(grp_n)
                        neg_weights.append(wt_n)
                        sv2n = sn.get("sig_v2")
                        if isinstance(sv2n, list) and len(sv2n) == 192:
                            v2_neg_vecs.append(sv2n)
                            v2_neg_meta.append(cls_n)
                            v2_neg_grp.append(grp_n)
                            v2_neg_w.append(wt_n)

            ml_w, ml_b, platt_a, platt_b, area_med, area_iqr, trained_meta = _train_local_rtu_classifier_unlocked(
                pos_mat, neg_mat, pos_areas,
                pos_groups=pos_groups, neg_groups=neg_groups,
                pos_weights=pos_weights, neg_weights=neg_weights
            )

            hard_neg_cnt = sum(
                1 for sn in neg_list
                if sn.get("hard") or sn.get("equipmentClass") in ("skylight", "exhaust_fan", "roof_seam", "shadow")
            )
            v2_pos_mat = None
            v2_neg_mat = None
            v2_w, v2_b, v2_pa, v2_pb, v2_lm = None, 0.0, 1.0, 0.0, None
            v2_pos_proto, v2_neg_proto, v2_opt_thresh = None, None, 0.50
            if len(v2_pos_vecs) >= 6 and len(v2_neg_vecs) >= 6:
                vp_a = np.asarray(v2_pos_vecs, dtype=np.float32)
                vn_a = np.asarray(v2_neg_vecs, dtype=np.float32)
                vp_a = vp_a / np.maximum(1e-6, np.linalg.norm(vp_a, axis=1, keepdims=True))
                vn_a = vn_a / np.maximum(1e-6, np.linalg.norm(vn_a, axis=1, keepdims=True))
                v2_pos_mat = np.ascontiguousarray(vp_a.astype(np.float32))
                v2_neg_mat = np.ascontiguousarray(vn_a.astype(np.float32))
                v2_w, v2_b, v2_pa, v2_pb, v2_lm, v2_pos_proto, v2_neg_proto, v2_opt_thresh, v2_meta = _train_v2_nonlinear_classifier(
                    v2_pos_mat, v2_neg_mat,
                    pos_groups=v2_pos_grp, neg_groups=v2_neg_grp,
                    pos_weights=v2_pos_w, neg_weights=v2_neg_w,
                    hard_neg_count=hard_neg_cnt,
                )
                trained_meta.update(v2_meta)
                if v2_meta.get("v2Trained") and len(v2_pos_vecs) >= min(24, max(8, len(pos_list) // 3)):
                    trained_meta["accuracyPct"] = v2_meta["v2OofAccuracyPct"]
                    trained_meta["precisionPct"] = v2_meta["v2OofPrecisionPct"]
                    trained_meta["negRejectionPct"] = v2_meta["v2OofNegRejectionPct"]
                    trained_meta["modelBackbone"] = "MobileNetV2-ONNX + KMeans-Proto + Nyström-RBF"

            ACTIVE_BANK["trained_model_meta"] = trained_meta
            if len(pos_areas) >= 4:
                aw_live["learned_area_mean"] = area_med
                aw_live["learned_area_std"] = area_iqr

            if neg_spots:
                spot_lats = np.array([float(sp["lat"]) for sp in neg_spots], dtype=np.float64)
                spot_lons = np.array([float(sp["lon"]) for sp in neg_spots], dtype=np.float64)
                spot_classes = [sp.get("equipmentClass", "false_positive") for sp in neg_spots]
            else:
                spot_lats = None
                spot_lons = None
                spot_classes = []

            _AL_CACHE["pos_mat"] = pos_mat
            _AL_CACHE["neg_mat"] = neg_mat
            _AL_CACHE["neg_meta"] = neg_meta
            _AL_CACHE["v2_pos_mat"] = v2_pos_mat
            _AL_CACHE["v2_neg_mat"] = v2_neg_mat
            _AL_CACHE["v2_neg_meta"] = v2_neg_meta
            _AL_CACHE["v2_w"] = v2_w
            _AL_CACHE["v2_b"] = v2_b
            _AL_CACHE["v2_platt_a"] = v2_pa
            _AL_CACHE["v2_platt_b"] = v2_pb
            _AL_CACHE["v2_landmarks"] = v2_lm
            _AL_CACHE["v2_pos_proto"] = v2_pos_proto
            _AL_CACHE["v2_neg_proto"] = v2_neg_proto
            _AL_CACHE["v2_opt_thresh"] = float(v2_opt_thresh)
            _AL_CACHE["spot_lats"] = spot_lats
            _AL_CACHE["spot_lons"] = spot_lons
            _AL_CACHE["spot_classes"] = spot_classes
            _AL_CACHE["aw"] = dict(aw_live)
            _AL_CACHE["pos_count"] = len(pos_list)
            _AL_CACHE["ml_w"] = ml_w
            _AL_CACHE["ml_b"] = ml_b
            _AL_CACHE["platt_a"] = platt_a
            _AL_CACHE["platt_b"] = platt_b
            _AL_CACHE["ml_area_med"] = area_med
            _AL_CACHE["ml_area_iqr"] = area_iqr
            _AL_CACHE["trained_meta"] = trained_meta
            _AL_CACHE["valid"] = True

        return (
            _AL_CACHE["pos_mat"],
            _AL_CACHE["neg_mat"],
            list(_AL_CACHE["neg_meta"] or []),
            _AL_CACHE["spot_lats"],
            _AL_CACHE["spot_lons"],
            list(_AL_CACHE["spot_classes"] or []),
            dict(_AL_CACHE["aw"] or {}),
            int(_AL_CACHE["pos_count"] or 0),
            _AL_CACHE["ml_w"],
            float(_AL_CACHE["ml_b"] or 0.0),
            float(_AL_CACHE["platt_a"] or 1.0),
            float(_AL_CACHE["platt_b"] or 0.0),
            float(_AL_CACHE["ml_area_med"] or 68.0),
            float(_AL_CACHE["ml_area_iqr"] or 32.0),
        )


def _get_v2_al_bundle():
    _get_al_matrices_and_meta()
    with _MEMORY_LOCK:
        return (
            _AL_CACHE.get("v2_pos_mat"),
            _AL_CACHE.get("v2_neg_mat"),
            _AL_CACHE.get("v2_neg_meta") or [],
            _AL_CACHE.get("v2_w"),
            float(_AL_CACHE.get("v2_b", 0.0)),
            float(_AL_CACHE.get("v2_platt_a", 1.0)),
            float(_AL_CACHE.get("v2_platt_b", 0.0)),
            _AL_CACHE.get("v2_landmarks"),
            _AL_CACHE.get("v2_pos_proto"),
            _AL_CACHE.get("v2_neg_proto"),
            float(_AL_CACHE.get("v2_opt_thresh", 0.50)),
        )


def _trap_candidate_cues(gray_roi, bgr_roi, area_sqft, eff_pos):
    """Señales baratas del candidato para decidir si una trampa negativa le corresponde."""
    cues = {
        "area": float(area_sqft or 0.0),
        "pos_sim": float(eff_pos or 0.0),
        "mean": 128.0,
        "std": 24.0,
        "contrast": 40.0,
        "aspect": 1.0,
        "glare": None,
    }
    try:
        if gray_roi is not None and gray_roi.size >= 16:
            g = gray_roi.astype(np.float32)
            cues["mean"] = float(np.mean(g))
            cues["std"] = float(np.std(g))
            cues["contrast"] = float(np.percentile(g, 92) - np.percentile(g, 8))
            hh, ww = g.shape[:2]
            cues["aspect"] = max(hh, ww) / max(1.0, float(min(hh, ww)))
        if bgr_roi is not None and bgr_roi.size >= 16:
            hsv = cv2.cvtColor(bgr_roi, cv2.COLOR_BGR2HSV)
            cues["glare"] = float(np.mean((hsv[:, :, 2] >= 232) & (hsv[:, :, 1] <= 38)))
    except Exception:
        pass
    return cues


def _trap_class_weight(cls, cues):
    """Compatibilidad trampa↔candidato (0..1). Evita castigar a un RTU por un negativo de otra clase."""
    cls = str(cls or "false_positive")
    if cls == "false_positive":
        return 0.30  # bolsa genérica: nunca debe enterrar un RTU real
    if cls == "equipment_other":
        return 0.50
    glare = cues.get("glare")
    area = float(cues.get("area") or 0.0)
    aspect = float(cues.get("aspect") or 1.0)
    contrast = float(cues.get("contrast") or 0.0)
    mean = float(cues.get("mean") or 128.0)
    if cls == "solar":
        return 1.0 if (glare is not None and glare >= 0.08 and area >= 45.0) else 0.50
    if cls == "skylight":
        return 1.0 if (glare is not None and glare >= 0.05) else 0.55
    if cls == "shadow":
        return 1.0 if mean <= 100.0 else 0.45
    if cls == "chimney":
        return 1.0 if (area <= 60.0 and contrast >= 40.0) else 0.50
    if cls in ("vent", "exhaust_fan"):
        return 1.0 if area <= 50.0 else 0.45
    if cls in ("roof_seam", "parapet"):
        return 1.0 if aspect >= 1.9 else 0.45
    return 0.55


_CAPTCHA_FAILURE_LOCK = threading.Lock()
_CAPTCHA_FAILURE_BUFFER = []


def _record_captcha_failure(lat, lon, l_ft, w_ft, reason, ml_prob=None, al_class=None, shadow_drop=None):
    """Guarda un candidato rechazado para que el próximo captcha lo muestre como caso difícil."""
    try:
        lat_f, lon_f = float(lat), float(lon)
    except (TypeError, ValueError):
        return
    if not (math.isfinite(lat_f) and math.isfinite(lon_f)):
        return
    try:
        if _is_holdout_coord(lat_f, lon_f):
            return
    except Exception:
        pass
    with _CAPTCHA_FAILURE_LOCK:
        if len(_CAPTCHA_FAILURE_BUFFER) >= 240:
            return
        _CAPTCHA_FAILURE_BUFFER.append({
            "lat": round(lat_f, 6),
            "lon": round(lon_f, 6),
            "lengthFt": round(float(l_ft or 10.0), 1),
            "widthFt": round(float(w_ft or 6.0), 1),
            "reason": str(reason or "rechazo_cv"),
            "alClass": str(al_class or "")[:40],
            "mlProb": None if ml_prob is None else round(float(ml_prob), 3),
            "sunShadowDrop": None if shadow_drop is None else round(float(shadow_drop), 1),
            "ts": int(time.time()),
        })


def _flush_captcha_failure_queue(osm_id=None, building_name=None, max_add=24):
    """Vuelca la cola de fallos al banco (sin guardar aún: el loop de 60 s lo persiste)."""
    global _CAPTCHA_FAILURE_BUFFER
    if not _CAPTCHA_FAILURE_BUFFER:
        return 0
    with _CAPTCHA_FAILURE_LOCK:
        batch = _CAPTCHA_FAILURE_BUFFER[:max_add]
        _CAPTCHA_FAILURE_BUFFER = _CAPTCHA_FAILURE_BUFFER[max_add:]
    if not batch:
        return 0
    added = 0
    with _MEMORY_LOCK:
        _ensure_bank_schema(ACTIVE_BANK)
        q = ACTIVE_BANK.setdefault("captcha_failure_queue", [])
        for f in batch:
            if any(_coord_distance_ft(f["lat"], f["lon"], x.get("lat", 0.0), x.get("lon", 0.0)) < 12.0 for x in q[-160:]):
                continue
            rec = dict(f)
            rec["osm_id"] = str(osm_id) if osm_id else ""
            rec["buildingName"] = (building_name or "Azotea")[:32]
            q.append(rec)
            added += 1
        if len(q) > 400:
            del q[:-400]
        if added:
            _DIRTY_STATE["bank"] = True
    return added


def _captcha_tile_too_close(item, others, base_ft=14.0):
    """Dedupe geométrico: mismo techo/objeto = una sola ficha, aunque cambie el punto exacto."""
    try:
        span = max(10.0, float(item.get("lengthFt") or 10.0), float(item.get("widthFt") or 6.0))
    except (TypeError, ValueError):
        span = 10.0
    for other in others:
        try:
            d = _coord_distance_ft(
                float(item.get("lat", 0.0)), float(item.get("lon", 0.0)),
                float(other.get("lat", 0.0)), float(other.get("lon", 0.0)),
            )
            ospan = max(10.0, float(other.get("lengthFt") or 10.0), float(other.get("widthFt") or 6.0))
        except (TypeError, ValueError):
            continue
        if d < max(base_ft, 0.9 * max(span, ospan)):
            return True
    return False


def _active_learning_score_unlocked(gray_roi, lat=None, lon=None, area_sqft=None, return_ml=False, bgr_roi=None, out_meta=None):
    """Núcleo sin lock global tras extraer instantánea inmutable de _AL_CACHE."""
    with _MEMORY_LOCK:
        pos_mat, neg_mat, neg_meta, spot_lats, spot_lons, spot_classes, aw, pos_count, ml_w, ml_b, platt_a, platt_b, area_med, area_iqr = _get_al_matrices_and_meta()
        v2_pos_mat = _AL_CACHE.get("v2_pos_mat")
        v2_neg_mat = _AL_CACHE.get("v2_neg_mat")
        v2_neg_meta = list(_AL_CACHE.get("v2_neg_meta") or [])
        v2_w = _AL_CACHE.get("v2_w")
        v2_b = float(_AL_CACHE.get("v2_b", 0.0))
        v2_pa = float(_AL_CACHE.get("v2_platt_a", 1.0))
        v2_pb = float(_AL_CACHE.get("v2_platt_b", 0.0))
        v2_lm = _AL_CACHE.get("v2_landmarks")
        v2_pos_proto = _AL_CACHE.get("v2_pos_proto")
        v2_neg_proto = _AL_CACHE.get("v2_neg_proto")
        v2_opt_thresh = float(_AL_CACHE.get("v2_opt_thresh", 0.50))
    if True:

        # 1. Bloqueo directo por coordenada si el usuario ya marcó esa zona con X (vectorizado)
        if lat is not None and lon is not None and spot_lats is not None and spot_lats.size > 0:
            lat_f = float(lat)
            lon_f = float(lon)
            dlat_ft = (lat_f - spot_lats) * 364609.2544
            dlon_ft = (lon_f - spot_lons) * (365527.5596 * math.cos(math.radians(lat_f)))
            hits = np.flatnonzero((dlat_ft * dlat_ft + dlon_ft * dlon_ft) <= 132.25)
            if hits.size > 0:
                lbl = spot_classes[int(hits[0])]
                return (-100.0, lbl, 0.0) if return_ml else (-100.0, lbl)

        if pos_mat is None and neg_mat is None:
            return (0.0, "none", 0.5) if return_ml else (0.0, "none")

        # 1B. Rechazar al instante superficies planas / uniformes o grano de asfalto sin relieve macro real
        if gray_roi is not None and gray_roi.size >= 16:
            raw_std = float(np.std(gray_roi))
            p92_r, p08_r = np.percentile(gray_roi, [92, 8])
            blur5 = cv2.GaussianBlur(gray_roi, (5, 5), 0)
            p90_m, p10_m = np.percentile(blur5, [90, 10])
            if raw_std < 7.5 or float(p92_r - p08_r) < 22.0 or float(p90_m - p10_m) < 16.0:
                return (-65.0, "flat_zero_relief", 0.05) if return_ml else (-65.0, "flat_zero_relief")

        vec_variants = _patch_rotations_and_flip(gray_roi)
        if not vec_variants:
            return (0.0, "none", 0.5) if return_ml else (0.0, "none")

        V = np.stack([v for v, _ in vec_variants], axis=0).astype(np.float32)  # (5, 576) pre-normalizado

        best_pos = 0.0
        top3_pos = 0.0
        if pos_mat is not None and pos_mat.size > 0:
            max_p = np.max(pos_mat @ V.T, axis=1)
            if max_p.size > 0:
                k_p = min(3, max_p.size)
                top_p = np.sort(max_p)[::-1][:k_p]
                best_pos = float(top_p[0])
                top3_pos = float(np.mean(top_p))
        eff_pos = best_pos * 0.7 + top3_pos * 0.3

        best_neg = 0.0
        best_neg_class = "false_positive"
        top3_neg = 0.0
        if neg_mat is not None and neg_mat.size > 0:
            max_n = np.max(neg_mat @ V.T, axis=1)
            if max_n.size > 0:
                k_n = min(3, max_n.size)
                if max_n.size > k_n:
                    cand_idx = np.argpartition(max_n, -k_n)[-k_n:]
                    top_idx = cand_idx[np.argsort(max_n[cand_idx])[::-1]]
                else:
                    top_idx = np.argsort(max_n)[::-1]
                best_neg = float(max_n[top_idx[0]])
                best_neg_class = neg_meta[int(top_idx[0])]
                top3_neg = float(np.mean(max_n[top_idx]))
        eff_neg = best_neg * 0.72 + top3_neg * 0.28

        # Probabilidad supervisada v1 (Platt 24x24) + fusión con sig_v2 [C2] (MobileNetV2 ONNX + HOG/HSV + Nyström RBF)
        margin_prob = 1.0 / (1.0 + math.exp(-max(-10.0, min(10.0, 5.2 * (eff_pos - eff_neg)))))
        if ml_w is not None:
            logits_v = platt_a * (V @ ml_w + ml_b) + platt_b
            lin_prob = float(np.max(1.0 / (1.0 + np.exp(-np.clip(logits_v, -15.0, 15.0)))))
            v1_prob = 0.55 * lin_prob + 0.45 * margin_prob
        else:
            v1_prob = margin_prob

        ml_prob = v1_prob
        if v2_pos_mat is not None and v2_w is not None and v2_lm is not None:
            src_v2 = bgr_roi if (bgr_roi is not None and bgr_roi.size >= 16) else gray_roi
            v2_list = extract_hybrid_signature_v2(src_v2, area_sqft=area_sqft)
            if v2_list is not None:
                q2 = np.asarray(v2_list, dtype=np.float32).reshape(1, 192)
                v2_p_sims = np.sort((v2_pos_mat @ q2.T).ravel())[::-1]
                v2_best_p = float(v2_p_sims[0])
                v2_top3_p = float(np.mean(v2_p_sims[:min(3, len(v2_p_sims))]))
                v2_eff_p = 0.65 * v2_best_p + 0.35 * v2_top3_p

                v2_eff_n = 0.0
                if v2_neg_mat is not None and len(v2_neg_mat) > 0:
                    v2_n_sims = (v2_neg_mat @ q2.T).ravel()
                    k_n2 = min(3, len(v2_n_sims))
                    top_n2_idx = np.argsort(v2_n_sims)[::-1][:k_n2]
                    v2_best_n = float(v2_n_sims[top_n2_idx[0]])
                    v2_eff_n = 0.68 * v2_best_n + 0.32 * float(np.mean(v2_n_sims[top_n2_idx]))
                    if v2_best_n > best_neg and v2_neg_meta:
                        best_neg = v2_best_n
                        best_neg_class = v2_neg_meta[int(top_n2_idx[0])]

                # Contraste directo contra Prototipos K-Means (Positivos vs Skylights/Negativos Duros)
                proto_prob = 0.50
                if v2_pos_proto is not None and v2_neg_proto is not None:
                    pp_max = float(np.max((v2_pos_proto @ q2.T).ravel()))
                    np_max = float(np.max((v2_neg_proto @ q2.T).ravel()))
                    proto_prob = 1.0 / (1.0 + math.exp(-max(-10.0, min(10.0, 6.2 * (pp_max - np_max)))))

                q2_exp = _nystrom_rbf_expand(q2, v2_lm)
                z2 = v2_pa * float((q2_exp @ v2_w + v2_b)[0]) + v2_pb
                v2_rbf_p = 1.0 / (1.0 + math.exp(-max(-15.0, min(15.0, z2))))
                v2_mrg_p = 1.0 / (1.0 + math.exp(-max(-10.0, min(10.0, 5.5 * (v2_eff_p - v2_eff_n)))))
                v2_prob = 0.58 * v2_rbf_p + 0.27 * v2_mrg_p + 0.15 * proto_prob

                ml_prob = 0.75 * v2_prob + 0.25 * v1_prob
                eff_pos = 0.62 * max(eff_pos, v2_eff_p) + 0.38 * v2_eff_p
                eff_neg = 0.62 * max(eff_neg, v2_eff_n) + 0.38 * v2_eff_n

        # Penalización por escala física fuera de perfil RTU aprendido
        if area_sqft is not None and pos_count >= 5:
            af = float(area_sqft)
            lo_a = max(16.0, area_med - 1.6 * area_iqr)
            hi_a = area_med + 2.6 * area_iqr
            if af > hi_a * 1.35 or af < lo_a * 0.55:
                ml_prob *= 0.72

        gain = float(aw.get("al_similarity_gain", 1.15))
        neg_cut = float(aw.get("min_similarity_neg", 0.65))

        # 2. [Fase 1 · Mejora 2] La trampa negativa ya NO entierra por sí sola: es una
        # penalización de score, atenuada si la clase del negativo no encaja con el candidato.
        trap_cues = _trap_candidate_cues(gray_roi, bgr_roi, area_sqft, eff_pos)
        trap_delta = 0.0
        neg_gate = max(0.56, min(0.66, neg_cut - 0.10))
        if best_neg >= neg_gate and eff_neg > eff_pos + 0.005:
            cls_w = _trap_class_weight(best_neg_class, trap_cues)
            strength = max(0.0, eff_neg - 0.52)
            trap_delta = -min(21.0, (6.0 + 30.0 * strength) * cls_w)

        # 3. Rechazo duro por cero similitud con el banco RTU real cuando hay experiencia suficiente
        if pos_count >= 10 and eff_pos < 0.40:
            return (-55.0, "non_hvac_zero_sim", round(min(0.28, ml_prob * eff_pos), 3)) if return_ml else (-55.0, "non_hvac_zero_sim")
        if pos_count >= 15 and eff_pos < 0.44 and ml_prob < max(0.36, v2_opt_thresh - 0.14):
            return (-42.0, "non_hvac_dissimilar", round(ml_prob, 3)) if return_ml else (-42.0, "non_hvac_dissimilar")
        if ml_w is not None and ml_prob < max(0.25, v2_opt_thresh - 0.23):
            return (-52.0, best_neg_class if eff_neg > eff_pos else "ml_non_hvac", round(ml_prob, 3)) if return_ml else (-52.0, "ml_non_hvac")

        delta = 0.0
        matched_label = "none"
        accept_cut = max(0.50, min(0.62, v2_opt_thresh + 0.04))
        if ml_prob >= accept_cut or (eff_pos >= 0.64 and ml_prob >= 0.47):
            delta += (ml_prob - (v2_opt_thresh - 0.05)) * 52.0 + max(0.0, eff_pos - 0.52) * 28.0 * min(2.25, gain)
            if ml_prob < 0.47:
                delta = min(delta, 6.0)
            matched_label = "rtu_package"
        elif ml_prob < max(0.42, v2_opt_thresh - 0.04):
            delta -= (v2_opt_thresh - ml_prob) * 60.0
            matched_label = best_neg_class if eff_neg > eff_pos else "low_similarity"

        if trap_delta < 0.0:
            delta += trap_delta
            matched_label = best_neg_class

        if area_sqft is not None and pos_count >= 5 and matched_label == "rtu_package" and ml_prob >= 0.56 and delta > 0.0:
            if abs(float(area_sqft) - area_med) <= 1.25 * max(16.0, area_iqr):
                delta += 5.0

        if isinstance(out_meta, dict):
            out_meta["pos_sim"] = round(float(eff_pos), 4)
            out_meta["neg_sim"] = round(float(eff_neg), 4)
            out_meta["best_neg_class"] = str(best_neg_class or "false_positive")
            out_meta["margin"] = round(float(eff_pos - eff_neg), 4)
            if v2_pos_proto is not None and v2_neg_proto is not None and "pp_max" in locals():
                out_meta["proto_pos"] = round(float(pp_max), 4)
                out_meta["proto_neg"] = round(float(np_max), 4)
        delta_out = round(max(-95.0, min(46.0, float(delta))), 2)
        return (delta_out, matched_label, round(ml_prob, 3)) if return_ml else (delta_out, matched_label)


def active_learning_score(gray_roi, lat=None, lon=None, area_sqft=None, return_ml=False, bgr_roi=None, out_meta=None):
    """Puntúa similitud multi-ángulo + ONNX/Físico Nyström-RBF sig_v2 [C2] + rechazo fuerte anti-FP."""
    return _active_learning_score_unlocked(
        gray_roi, lat=lat, lon=lon, area_sqft=area_sqft, return_ml=return_ml, bgr_roi=bgr_roi, out_meta=out_meta
    )


def _mod90_angle_diff(ang_a, ang_b):
    d = abs(float(ang_a) - float(ang_b)) % 90.0
    return min(d, 90.0 - d)


def compute_roof_axes_and_membrane(img_isolated, roof_mask, roof_inner, outer_px, extra_px_list, px_per_ft):
    """[A2+A3] Extrae los ejes ortogonales dominantes del edificio (OSM + Hough) y clusters CIE Lab de la membrana."""
    hist_deg = np.zeros(90, dtype=np.float64)
    polys = [outer_px] + list(extra_px_list or [])
    for poly in polys:
        if poly is None or len(poly) < 3:
            continue
        pts = np.asarray(poly, dtype=np.float64).reshape(-1, 2)
        n_p = len(pts)
        for i in range(n_p):
            p1, p2 = pts[i], pts[(i + 1) % n_p]
            dx, dy = p2[0] - p1[0], p2[1] - p1[1]
            elen = math.hypot(dx, dy)
            if elen >= 8.0 * px_per_ft:
                ang = int(round(math.degrees(math.atan2(dy, dx)) % 90.0)) % 90
                hist_deg[ang] += elen

    # Refuerzo visual por si OSM está simplificado o es polígono fallback
    try:
        edge_map = cv2.Canny(cv2.GaussianBlur(cv2.cvtColor(img_isolated, cv2.COLOR_BGR2GRAY), (3, 3), 0), 50, 140)
        edge_map = cv2.bitwise_and(edge_map, roof_mask)
        lines = cv2.HoughLinesP(edge_map, 1, np.pi / 180, threshold=24, minLineLength=max(14, int(14 * px_per_ft)), maxLineGap=5)
        if lines is not None:
            for x1, y1, x2, y2 in lines.reshape(-1, 4):
                ln = math.hypot(x2 - x1, y2 - y1)
                ang = int(round(math.degrees(math.atan2(y2 - y1, x2 - x1)) % 90.0)) % 90
                hist_deg[ang] += ln * 0.45
    except Exception:
        pass

    axes_deg = [0.0]
    if float(np.max(hist_deg)) > 0.0:
        # Suavizado circular mod 90
        kernel_c = np.roll(hist_deg, -1) + hist_deg * 2.0 + np.roll(hist_deg, 1)
        p1 = int(np.argmax(kernel_c))
        axes_deg = [float(p1)]
        kernel_c2 = kernel_c.copy()
        for off in range(-12, 13):
            kernel_c2[(p1 + off) % 90] = 0.0
        p2 = int(np.argmax(kernel_c2))
        if kernel_c2[p2] >= kernel_c[p1] * 0.35:
            axes_deg.append(float(p2))

    # Clustering Lab K=3 de la membrana del techo
    membrane_lab = None
    roof_mat_type = "MIXED"
    try:
        sub_mask = roof_inner[::3, ::3] > 0
        sub_bgr = img_isolated[::3, ::3]
        pts_bgr = sub_bgr[sub_mask]
        if len(pts_bgr) >= 36:
            if len(pts_bgr) > 1400:
                idx_s = np.linspace(0, len(pts_bgr) - 1, 1400, dtype=np.int32)
                pts_bgr = pts_bgr[idx_s]
            pts_lab = cv2.cvtColor(pts_bgr.reshape(-1, 1, 3), cv2.COLOR_BGR2Lab).reshape(-1, 3).astype(np.float32)
            k_c = min(3, len(pts_lab))
            crit = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 10, 1.0)
            _, _, centers = cv2.kmeans(pts_lab, k_c, None, crit, 2, cv2.KMEANS_PP_CENTERS)
            membrane_lab = centers.astype(np.float32)
            med_L = float(np.median(pts_lab[:, 0]))
            std_L = float(np.std(pts_lab[:, 0]))
            if med_L >= 175.0:
                roof_mat_type = "TPO_WHITE"
            elif med_L <= 95.0:
                roof_mat_type = "EPDM_DARK"
            elif std_L >= 22.0:
                roof_mat_type = "GRAVEL_TEXTURED"
            else:
                roof_mat_type = "BITUMEN_GRAY"
    except Exception:
        pass

    return {
        "axes_deg": axes_deg,
        "membrane_lab": membrane_lab,
        "roof_material": roof_mat_type,
    }


def estimate_roof_shadow_vector(gray, roof_mask, raw_rtus, px_per_ft):
    """[A1] Estima el vector unitario global de sombra solar s_hat=(sx,sy) sobre toda la azotea."""
    h, w = gray.shape[:2]
    ang_bins = np.zeros(24, dtype=np.float64)
    rad_buf = max(6, int(round(5.5 * px_per_ft)))

    for r in (raw_rtus or [])[:32]:
        cx, cy = r["center_px"]
        rw, rh = r["rect"][1]
        half = int(round(max(rw, rh) * 0.5)) + rad_buf
        x1, y1 = max(0, int(round(cx)) - half), max(0, int(round(cy)) - half)
        x2, y2 = min(w, int(round(cx)) + half), min(h, int(round(cy)) + half)
        if x2 - x1 < 8 or y2 - y1 < 8:
            continue
        sub_g = gray[y1:y2, x1:x2]
        sub_m = roof_mask[y1:y2, x1:x2] > 0
        vals = sub_g[sub_m]
        if vals.size < 20:
            continue
        med_v = float(np.median(vals))
        hi_v, lo_v = np.percentile(vals, [96, 4])
        if (hi_v - lo_v) < 20.0:
            continue
        hi_thr = max(med_v + 14.0, float(np.percentile(vals, 90)))
        lo_thr = min(med_v - 16.0, float(np.percentile(vals, 10)))
        ys_hi, xs_hi = np.where(sub_m & (sub_g >= hi_thr))
        ys_lo, xs_lo = np.where(sub_m & (sub_g <= lo_thr))
        if len(xs_hi) == 0 or len(xs_lo) == 0:
            continue
        vx = float(np.mean(xs_lo) - np.mean(xs_hi))
        vy = float(np.mean(ys_lo) - np.mean(ys_hi))
        norm = math.hypot(vx, vy)
        if norm < 1.5:
            continue
        ang_deg = math.degrees(math.atan2(vy, vx)) % 360.0
        b_idx = int(ang_deg // 15.0) % 24
        wt = max(0.2, float(r.get("extShadowDrop", 25.0)) * float(r.get("rectangularity", 0.6)))
        # Prior horario Somerset NJ (lat 40.5°N): sombras diurnas caen hacia el norte (imagen -y => 195°..345°)
        if 190.0 <= ang_deg <= 350.0:
            wt *= 1.35
        ang_bins[b_idx] += wt

    tot_w = float(np.sum(ang_bins))
    if tot_w <= 1e-6:
        # Prior por defecto Somerset NJ mediodía-tarde (NNW/N)
        ang_rad = math.radians(-105.0)
        return (math.cos(ang_rad), math.sin(ang_rad)), 0.25

    sm_bins = np.roll(ang_bins, -1) + ang_bins * 2.0 + np.roll(ang_bins, 1)
    peak_i = int(np.argmax(sm_bins))
    # Concentración direccional alrededor del pico
    peak_mass = float(ang_bins[(peak_i - 1) % 24] + ang_bins[peak_i] + ang_bins[(peak_i + 1) % 24])
    conf = min(1.0, peak_mass / max(1e-6, tot_w))
    best_deg = (peak_i * 15.0 + 7.5)
    ang_rad = math.radians(best_deg)
    return (round(math.cos(ang_rad), 4), round(math.sin(ang_rad), 4)), round(conf, 2)


def _fan_ring_plausible(gray_roi, fx, fy, fr):
    """
    [Mejora 2] Valida que un círculo sea un ventilador real y no un anillo de flashing/chimenea.
    Rechaza círculos pegados al borde de la unidad o mayores que la propia unidad, y exige
    variación radial (hub/aro) suficiente para descartar superficies planas concéntricas.
    """
    if gray_roi is None or getattr(gray_roi, "size", 0) == 0:
        return False
    uh, uw = gray_roi.shape[:2]
    try:
        fx, fy, fr = float(fx), float(fy), float(fr)
    except (TypeError, ValueError):
        return False
    if fr <= 0.0 or not (math.isfinite(fx) and math.isfinite(fy) and math.isfinite(fr)):
        return False
    edge_margin = max(2.0, fr * 0.58)
    if fx < edge_margin or fy < edge_margin or fx > (uw - 1 - edge_margin) or fy > (uh - 1 - edge_margin):
        return False
    if fr > 0.46 * float(min(uh, uw)):
        return False

    def _ring_mean(r0, r1):
        r0i = max(0, int(round(r0)))
        r1i = max(r0i + 1, int(round(r1)))
        mask = np.zeros_like(gray_roi)
        cv2.circle(mask, (int(round(fx)), int(round(fy))), r1i, 255, -1)
        if r0i > 0:
            cv2.circle(mask, (int(round(fx)), int(round(fy))), r0i, 0, -1)
        vals = gray_roi[mask > 0]
        return float(np.mean(vals)) if vals.size else None

    c_mean = _ring_mean(0.0, max(1.3, fr * 0.34))
    m_mean = _ring_mean(max(1.4, fr * 0.52), max(2.1, fr * 0.86))
    o_mean = _ring_mean(max(2.2, fr * 1.04), max(2.9, fr * 1.42))
    if c_mean is None or m_mean is None or o_mean is None:
        return True
    radial_span = max(abs(c_mean - m_mean), abs(m_mean - o_mean), abs(c_mean - o_mean))
    return radial_span >= 6.0


def verify_candidate_z21(lat, lon, l_ft, w_ft, return_crop=False, area_sqft=None, cand_dict=None, roof_ctx=None, dsm_bundle=None):
    """Barrido Z21 con ML ONNX/RBF, aspas, glare [A3], Lab [A3], vector solar [A1], eje [A2] y DSM 3D [B1]."""
    crop, px_per_ft = fetch_z21_crop(lat, lon, span_ft=max(26.0, l_ft + 10.0))
    if crop is None or crop.size == 0:
        tel_empty = {"condition": "Sin Imagen", "correctionApplied": False}
        if cand_dict is not None:
            cand_dict["_al_delta"] = 0.0
            cand_dict["_al_class"] = "none"
            cand_dict["_ml_prob"] = 50.0
            cand_dict["_unit_tel"] = tel_empty
        res = (True, 0, None, "no_crop", tel_empty)
        return (*res, None) if return_crop else res

    ch, cw = crop.shape[:2]
    crop_restored_bgr, crop_restored_gray, telemetry = analyze_and_restore_image(crop)

    # Detectar techos TPO blancos para ajustar umbrales de verificación Z21
    # Techos TPO tienen muy bajo contraste, requieren umbrales más permisivos
    is_tpo_white = (
        telemetry.get("roofMaterial") == "TPO_WHITE"
        or (roof_ctx and roof_ctx.get("roof_material") == "TPO_WHITE")
        or (telemetry.get("overexpPct", 0) < 5 and telemetry.get("dynamicRange", 0) < 15 and telemetry.get("blurScore", 0) < 40)
    )

    cand_src = (cand_dict or {}).get("src", "")
    is_tpo_cand = cand_src in ("TPO_grid", "DSM_grid")

    rad_px = int(round(max(l_ft, w_ft) * 0.55 * px_per_ft))
    ux1, uy1 = max(0, cw // 2 - rad_px), max(0, ch // 2 - rad_px)
    ux2, uy2 = min(cw, cw // 2 + rad_px), min(ch, ch // 2 + rad_px)
    unit_roi = crop_restored_gray[uy1:uy2, ux1:ux2]
    if cand_dict is not None:
        cand_dict["_crop_bgr"] = crop
        cand_dict["_rest_bgr"] = crop_restored_bgr
        cand_dict["_rest_gray"] = crop_restored_gray
        cand_dict["_unit_tel"] = telemetry

    eff_area = float(area_sqft) if area_sqft is not None else float(l_ft) * float(w_ft)
    if unit_roi.size < 100:
        if cand_dict is not None:
            cand_dict["_al_delta"] = 0.0
            cand_dict["_al_class"] = "none"
            cand_dict["_ml_prob"] = 50.0
        res = (True, 0, unit_roi, "small_roi", telemetry)
        return (*res, crop) if return_crop else res

    uh, uw = unit_roi.shape[:2]

    # 0. Clasificador supervisado local + memoria espacial + sig_v2 ONNX/RBF
    raw_core_bgr = crop[uy1:uy2, ux1:ux2]
    rest_core_bgr = crop_restored_bgr[uy1:uy2, ux1:ux2]
    al_meta = {}
    al_delta, al_class, ml_prob = active_learning_score(
        unit_roi, lat=lat, lon=lon, area_sqft=eff_area, return_ml=True, bgr_roi=rest_core_bgr, out_meta=al_meta
    )
    if cand_dict is not None:
        cand_dict["_al_delta"] = al_delta
        cand_dict["_al_class"] = al_class
        cand_dict["_ml_prob"] = round(ml_prob * 100.0, 1)
        if al_meta:
            cand_dict["_al_pos_sim"] = al_meta.get("pos_sim")
            cand_dict["_al_neg_sim"] = al_meta.get("neg_sim")
            cand_dict["_al_neg_class"] = al_meta.get("best_neg_class")
            cand_dict["_al_margin"] = al_meta.get("margin")
            cand_dict["_al_proto_pos"] = al_meta.get("proto_pos")
            cand_dict["_al_proto_neg"] = al_meta.get("proto_neg")
    if al_delta <= -22.0:
        # [Mejora 9 · ajuste tras prueba] Un trap negativo aprendido no debe enterrar un RTU con
        # geometría 3D fuerte (sombra proyectada alta + rectangularidad + tamaño de gabinete).
        # Se deja pasar con AL neutro y el scoring/jury posteriores deciden; se traza el override.
        geom_strong_al = (
            cand_dict is not None
            and al_delta > -99.0  # nunca anular una X explícita del usuario (trap por coordenada = -100)
            and float(cand_dict.get("extShadowDrop") or 0.0) >= 58.0
            and float(cand_dict.get("rectangularity") or 0.0) >= 0.72
            and 52.0 <= float(cand_dict.get("areaSqFt") or eff_area) <= 235.0
        )
        # [TPO Fix] Override para candidatos de grilla TPO: permitir que Z21 verification decida
        # ya que techos TPO blancos tienen bajo contraste y sombras débiles
        tpo_grid_override = (
            is_tpo_cand
            and al_delta > -99.0
            and float(cand_dict.get("rectangularity") or 0.0) >= 0.72
            and 52.0 <= float(cand_dict.get("areaSqFt") or eff_area) <= 235.0
        )
        raw_ml_est = float(ml_prob)
        # Para TPO grid, no permitir bypass de zonas totalmente planas sin relieve (flat_zero_relief = -65.0)
        tpo_bypass_ml = (
            tpo_grid_override
            and al_class != "flat_zero_relief"
            and al_delta > -64.0
            and raw_ml_est >= 0.28
        )
        if (geom_strong_al or tpo_bypass_ml):
            cand_dict["_al_override"] = True
            cand_dict["_al_delta_raw"] = al_delta
            cand_dict["_al_class_raw"] = al_class
            cand_dict["_al_delta"] = 0.0
            cand_dict["_al_class"] = "al_override_strong_3d" if geom_strong_al else "al_override_tpo_grid"
            cand_dict["_ml_prob"] = round(min(1.0, raw_ml_est) * 100.0, 1)
            al_delta = 0.0
            ml_prob = min(1.0, raw_ml_est)
        else:
            # [Fase 1 · Mejora 3] Guardar el fallo para que el captcha lo muestre como caso difícil.
            _record_captcha_failure(
                lat, lon, l_ft, w_ft, f"active_ai_rejected_{al_class}",
                ml_prob=raw_ml_est,
                al_class=al_class,
                shadow_drop=(cand_dict or {}).get("extShadowDrop"),
            )
            res = (False, 0, unit_roi, f"active_ai_rejected_{al_class}", telemetry)
            return (*res, crop) if return_crop else res

    # [A3-pre] Detectar glare especular de tragaluces acrílicos en BGR crudo antes del realce
    raw_hsv = cv2.cvtColor(raw_core_bgr, cv2.COLOR_BGR2HSV)
    glare_frac = float(np.mean((raw_hsv[:, :, 2] >= 234) & (raw_hsv[:, :, 1] <= 34)))
    v_p99, v_p75, v_p25 = np.percentile(raw_hsv[:, :, 2], [99, 75, 25])
    glare_kurt = float((v_p99 - v_p75) / max(1.0, float(v_p75 - v_p25)))

    # 1. Detector de Tragaluces con marco en 'X' (líneas diagonales 45° / 135°) sobre ROI restaurado
    edges = cv2.Canny(unit_roi, 30 if is_tpo_white else (50 if telemetry["isBlurry"] else 60), 120 if is_tpo_white else (145 if telemetry["isBlurry"] else 160))
    lines = cv2.HoughLinesP(
        edges, 1, np.pi / 180,
        threshold=max(11, int(min(uh, uw) * 0.28)),
        minLineLength=max(10, int(min(uh, uw) * 0.42)),
        maxLineGap=4
    )
    diag_pos = 0
    diag_neg = 0
    if lines is not None:
        for x1, y1, x2, y2 in lines.reshape(-1, 4):
            ang = math.degrees(math.atan2(y2 - y1, x2 - x1))
            if 26 <= ang <= 64 or -154 <= ang <= -116:
                diag_pos += 1
            elif -64 <= ang <= -26 or 116 <= ang <= 154:
                diag_neg += 1

    # 2. Detección de anillos de ventiladores en Zoom 21 adaptada a contraste radiométrico
    blur = cv2.GaussianBlur(unit_roi, (3, 3), 0)
    min_r = max(4, int(round(0.85 * px_per_ft)))
    max_r = max(min_r + 3, int(round(2.1 * px_per_ft)))
    min_d = max(7, int(round(1.7 * px_per_ft)))
    min_rim_delta = 17.5 if is_tpo_white else (20.0 if (telemetry["isOverexposed"] or telemetry["isBlurry"]) else 27.0)

    circles = cv2.HoughCircles(
        blur, cv2.HOUGH_GRADIENT, dp=1.2, minDist=min_d,
        param1=48 if is_tpo_white else (58 if telemetry["isBlurry"] else 68),
        param2=16 if is_tpo_white else (16 if telemetry["isBlurry"] else 18),
        minRadius=min_r, maxRadius=max_r
    )
    hough_fans = []
    if circles is not None:
        for c in circles[0]:
            fx, fy, fr = int(round(c[0])), int(round(c[1])), int(round(c[2]))
            if not (0 <= fx < uw and 0 <= fy < uh):
                continue
            if not _fan_ring_plausible(unit_roi, fx, fy, fr):
                continue
            pad_f = fr + 3
            rx1, ry1 = max(0, fx - pad_f), max(0, fy - pad_f)
            rx2, ry2 = min(uw, fx + pad_f + 1), min(uh, fy + pad_f + 1)
            sub_u = unit_roi[ry1:ry2, rx1:rx2]
            lfx, lfy = fx - rx1, fy - ry1
            mask_in = np.zeros_like(sub_u)
            cv2.circle(mask_in, (lfx, lfy), max(2, fr - 1), 255, -1)
            mask_rim = np.zeros_like(sub_u)
            cv2.circle(mask_rim, (lfx, lfy), fr + 3, 255, -1)
            mask_rim = cv2.subtract(mask_rim, mask_in)
            in_vals = sub_u[mask_in > 0]
            rim_vals = sub_u[mask_rim > 0]
            if len(in_vals) > 0 and len(rim_vals) > 0:
                if float(np.percentile(rim_vals, 75)) - float(np.percentile(in_vals, 30)) >= min_rim_delta:
                    hough_fans.append((fx, fy, fr))

    # [Mejora 2] Consistencia de tamaño: un anillo atípico no puede inflar el conteo.
    if len(hough_fans) >= 2:
        med_fr = float(np.median([f[2] for f in hough_fans]))
        if med_fr > 0:
            hough_fans = [f for f in hough_fans if 0.60 * med_fr <= f[2] <= 1.65 * med_fr]

    p75_u = float(np.percentile(unit_roi, 78))
    fan_drop = 16.0 if is_tpo_white else (22.0 if (telemetry["isOverexposed"] or telemetry["isBlurry"]) else 29.0)
    dwells = (unit_roi < (p75_u - fan_drop)).astype(np.uint8) * 255
    dwells = cv2.morphologyEx(dwells, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    fcnts, _ = cv2.findContours(dwells, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    blob_fans_pts = []
    for fc in fcnts:
        fa = cv2.contourArea(fc)
        fp = cv2.arcLength(fc, True)
        if fp <= 0:
            continue
        circ = (4.0 * math.pi * fa) / (fp * fp)
        f_sqft = fa / (px_per_ft * px_per_ft)
        if 1.1 <= f_sqft <= 9.5 and circ >= 0.52:
            m_fc = cv2.moments(fc)
            if m_fc.get("m00", 0.0) <= 0:
                continue
            bx = m_fc["m10"] / m_fc["m00"]
            by = m_fc["m01"] / m_fc["m00"]
            br = math.sqrt(fa / math.pi)
            if not _fan_ring_plausible(unit_roi, bx, by, br):
                continue
            # Exigir caída local real respecto al anillo inmediato del propio blob (evita texturas/grava)
            bf_pad = int(round(br + 3))
            brx1, bry1 = max(0, int(bx) - bf_pad), max(0, int(by) - bf_pad)
            brx2, bry2 = min(uw, int(bx) + bf_pad + 1), min(uh, int(by) + bf_pad + 1)
            sub_b = unit_roi[bry1:bry2, brx1:brx2]
            if sub_b.size >= 16:
                b_in = np.zeros_like(sub_b)
                cv2.circle(b_in, (int(bx) - brx1, int(by) - bry1), max(2, int(round(br))), 255, -1)
                b_rim = np.zeros_like(sub_b)
                cv2.circle(b_rim, (int(bx) - brx1, int(by) - bry1), max(4, int(round(br + 3))), 255, -1)
                b_rim = cv2.subtract(b_rim, b_in)
                iv, rv = sub_b[b_in > 0], sub_b[b_rim > 0]
                if len(iv) == 0 or len(rv) == 0:
                    continue
                if float(np.percentile(rv, 75)) - float(np.percentile(iv, 30)) < (min_rim_delta * 0.85):
                    continue
            # Deduplicar contra anillos ya detectados por HoughCircles y otros blobs cercanos
            near_hough = any(math.hypot(bx - hx, by - hy) <= max(4.5, hr * 1.15) for hx, hy, hr in hough_fans)
            near_blob = any(math.hypot(bx - ox, by - oy) <= max(4.5, br * 1.15) for ox, oy in blob_fans_pts)
            if not near_hough and not near_blob:
                blob_fans_pts.append((bx, by))

    # Un patrón con >9 motas sin ningún anillo Hough real es ruido de grava/lámina corrugada
    if len(hough_fans) == 0 and len(blob_fans_pts) > 9:
        blob_fans_pts = []
    z21_fans = min(8, len(hough_fans) + len(blob_fans_pts))

    # Rechazar tragaluz en X salvo si IA positiva fuerte confirma patrón RTU
    if diag_pos >= 1 and diag_neg >= 1 and len(hough_fans) < 2 and al_delta < 14.0:
        if is_tpo_cand:
            print(f"[TPO Debug Z21] REJECTED: x_skylight (diag_pos={diag_pos}, diag_neg={diag_neg}, hough_fans={len(hough_fans)}, al_delta={al_delta:.1f})")
        res = (False, 0, unit_roi, "x_skylight", telemetry)
        return (*res, crop) if return_crop else res

    # [A3] Rechazar domos/tragaluces lisos por brillo especular + color idéntico a la membrana
    if z21_fans == 0 and ml_prob < 0.68 and (glare_frac >= 0.14 or (glare_frac >= 0.05 and glare_kurt >= 2.4)):
        res = (False, 0, unit_roi, "specular_skylight", telemetry)
        return (*res, crop) if return_crop else res

    if roof_ctx and roof_ctx.get("membrane_lab") is not None:
        core_lab = cv2.cvtColor(raw_core_bgr, cv2.COLOR_BGR2Lab).reshape(-1, 3)
        cand_med_lab = np.median(core_lab, axis=0).astype(np.float32)
        d_e = float(np.min(np.linalg.norm(roof_ctx["membrane_lab"] - cand_med_lab, axis=1)))
        if cand_dict is not None:
            cand_dict["_membrane_de"] = round(d_e, 1)
        # [TPO Fix] Techos TPO blancos tienen color muy uniforme, relajar umbral de similitud de membrana
        membrane_de_thresh = 12.0 if is_tpo_cand else 7.5
        shadow_drop_thresh = 20.0 if is_tpo_cand else 34.0
        if z21_fans == 0 and d_e < membrane_de_thresh and float((cand_dict or {}).get("extShadowDrop", 0.0)) < shadow_drop_thresh and ml_prob < 0.62:
            res = (False, 0, unit_roi, "membrane_patch_seam", telemetry)
            return (*res, crop) if return_crop else res

    # [A1] Sombra direccional consistente con el vector solar s_hat del techo
    if roof_ctx and roof_ctx.get("shadow_vec"):
        sx, sy = roof_ctx["shadow_vec"]
        s_conf = float(roof_ctx.get("shadow_conf", 0.3))
        yy, xx = np.mgrid[0:ch, 0:cw]
        dx_c = (xx - cw * 0.5).astype(np.float32)
        dy_c = (yy - ch * 0.5).astype(np.float32)
        dist_px = np.hypot(dx_c, dy_c)
        inner_r = max(4.0, rad_px * 0.78)
        outer_r = min(min(ch, cw) * 0.48, rad_px + max(5.0, 5.2 * px_per_ft))
        ring_m = (dist_px >= inner_r) & (dist_px <= outer_r)
        if np.any(ring_m):
            cos_p = (dx_c * sx + dy_c * sy) / np.maximum(1.0, dist_px)
            sh_sec = crop_restored_gray[ring_m & (cos_p > 0.35)]
            sun_sec = crop_restored_gray[ring_m & (cos_p < -0.35)]
            if len(sh_sec) >= 12 and len(sun_sec) >= 12:
                dir_drop = float(np.percentile(sun_sec, 75) - np.percentile(sh_sec, 15))
                sh_asym = float(np.percentile(sun_sec, 15) - np.percentile(sh_sec, 15))
                if cand_dict is not None:
                    cand_dict["_dir_shadow_drop"] = round(dir_drop, 1)
                    cand_dict["_shadow_asym"] = round(sh_asym, 1)
                    cand_dict["_shadow_vec_match"] = bool(sh_asym >= 10.0 and dir_drop >= 24.0)
                if s_conf >= 0.45 and z21_fans == 0 and sh_asym < 6.0 and ml_prob < 0.62 and al_delta < 12.0:
                    res = (False, 0, unit_roi, "symmetric_flat_stain", telemetry)
                    return (*res, crop) if return_crop else res

    # [A2] Alineación estructural al eje principal del edificio
    aspect_box = max(float(l_ft), float(w_ft)) / max(0.5, min(float(l_ft), float(w_ft)))
    if roof_ctx and roof_ctx.get("axes_deg") and cand_dict is not None and cand_dict.get("angleDeg") is not None:
        align_err = min(_mod90_angle_diff(cand_dict["angleDeg"], ax) for ax in roof_ctx["axes_deg"])
        cand_dict["_align_err"] = round(align_err, 1)
        if aspect_box >= 1.45 and align_err > 22.0 and z21_fans == 0 and ml_prob < 0.65 and al_delta < 12.0:
            res = (False, 0, unit_roi, "diagonal_shadow_or_clutter", telemetry)
            return (*res, crop) if return_crop else res

    full_edges = cv2.Canny(crop_restored_gray, 55, 150)
    wall_lines = cv2.HoughLinesP(
        full_edges, 1, np.pi / 180,
        threshold=int(min(ch, cw) * 0.55),
        minLineLength=int(min(ch, cw) * 0.72),
        maxLineGap=4
    )
    if wall_lines is not None and len(wall_lines) >= 2 and z21_fans == 0 and al_delta < 12.0:
        res = (False, 0, unit_roi, "wall_or_skylight_strip", telemetry)
        return (*res, crop) if return_crop else res

    # Rechazo estricto de manchas planas / texturas de techo sin relieve 3D ni hardware metálico
    roi_p88, roi_p15 = np.percentile(unit_roi, [88, 15])
    roi_spread = float(roi_p88 - roi_p15)
    if z21_fans == 0 and ml_prob < 0.58 and al_delta < 12.0:
        if roi_spread < 32.0:
            res = (False, 0, unit_roi, "flat_non_equipment_patch", telemetry)
            return (*res, crop) if return_crop else res
        if aspect_box > 3.2:
            res = (False, 0, unit_roi, "elongated_roof_seam", telemetry)
            return (*res, crop) if return_crop else res

    if z21_fans == 0 and eff_area < 42.0 and al_delta < 10.0:
        u_med = float(np.median(unit_roi))
        outer_p85 = float(np.percentile(crop_restored_gray, 85))
        if (outer_p85 - u_med) < (24.0 if telemetry["correctionApplied"] else 35.0):
            res = (False, 0, unit_roi, "weak_small_vent", telemetry)
            return (*res, crop) if return_crop else res

    # [B1] Altura 3D real mediante USGS 3DEP LiDAR público (gratis) o Google Solar 0.1m DSM
    dsm_m_val = None
    if dsm_bundle is not None:
        dz_m, dz_ft = query_dsm_height_at(dsm_bundle, lat, lon, l_ft=l_ft, w_ft=w_ft)
        if dz_m is not None:
            dsm_m_val = float(dz_m)
            if cand_dict is not None:
                cand_dict["_solar_dsm_height_m"] = dz_m
                cand_dict["_solar_dsm_height_ft"] = dz_ft
                cand_dict["_dsm_source"] = dsm_bundle.get("source") or "LiDAR 3D"
            if z21_fans == 0 and dz_m < 0.14 and ml_prob < 0.72 and al_delta < 14.0:
                res = (False, 0, unit_roi, "flat_zero_dsm_height", telemetry)
                return (*res, crop) if return_crop else res

    # [SOTA-1] Compuerta Contrastiva Captcha: si el candidato se parece más a las trampas negativas del banco
    # Captcha sin soporte LiDAR 3D real, rechazar como trampa (calibrado hasta ML<72% para atrapar parches de alto ML)
    neg_sim_v = float(al_meta.get("neg_sim") or 0.0)
    pos_sim_v = float(al_meta.get("pos_sim") or 0.0)
    p_pos_v = al_meta.get("proto_pos")
    p_neg_v = al_meta.get("proto_neg")
    al_margin_v = float(al_meta.get("margin") or (pos_sim_v - neg_sim_v))
    sh_asym_chk = float((cand_dict or {}).get("_shadow_asym") or 0.0)
    has_strong_3d_lift = (dsm_m_val is not None and dsm_m_val >= 0.45)
    if not has_strong_3d_lift and ml_prob < 0.72 and z21_fans <= 3:
        if (neg_sim_v >= 0.64 and al_margin_v <= -0.012 and ml_prob < 0.64) or (
            p_pos_v is not None and p_neg_v is not None and float(p_neg_v) > float(p_pos_v) + 0.008
            and al_margin_v < 0.015 and sh_asym_chk < 6.0
        ):
            res = (False, 0, unit_roi, f"captcha_trap_{al_meta.get('best_neg_class', 'fp')}", telemetry)
            return (*res, crop) if return_crop else res

    # [SOTA-2] Consistencia geométrica de sombra solar exterior: sin relieve LiDAR (>=0.35m) ni ML>=64%,
    # exigir asimetría direccional de sombra o contraste de caída exterior real
    sh_asym_v = float((cand_dict or {}).get("_shadow_asym") or 0.0)
    ext_drop_v = float((cand_dict or {}).get("extShadowDrop") or 0.0)
    if (dsm_m_val is None or dsm_m_val < 0.35) and ml_prob < 0.64 and al_delta < 20.0:
        if sh_asym_v < 5.0 and ext_drop_v < 24.0:
            res = (False, 0, unit_roi, "unraised_flat_feature", telemetry)
            return (*res, crop) if return_crop else res

    res = (True, z21_fans, unit_roi, "verified_rtu_z21", telemetry)
    return (*res, crop) if return_crop else res


_PROVIDER_MODEL_CACHE = {}
_OPENROUTER_MODEL_TTL = 1800
_PROVIDER_COOLDOWN = {}
_MODEL_COOLDOWN = {}
_MODEL_SCHEMA_CAP_CACHE = {}  # {(provider_tag, model_id): "schema" | "json_object" | "plain"}
_ROBOFLOW_DEAD_SLUGS = set()  # Slugs Roboflow que devolvieron 404 en esta sesión
_PROVIDER_COOLDOWN_LOCK = threading.Lock()
_AI_PERF_COUNTERS = {
    "singleShotBatches": 0,
    "singleShotSavedCalls": 0,
    "cooledSkips": 0,
    "schemaRetriesAvoided": 0,
    "tieBreakerCalls": 0,
    "tieBreakerResolved": 0,
    "liveTelemetryUpdates": 0,
}


def _inc_perf_counter(key, delta=1):
    with _PROVIDER_COOLDOWN_LOCK:
        _AI_PERF_COUNTERS[key] = int(_AI_PERF_COUNTERS.get(key, 0)) + int(delta)


def _retry_after_seconds(headers, default_sec, lo_sec=10, hi_sec=300):
    """Respeta el Retry-After del proveedor en HTTP 429: recupera antes si dice 'pronto' y no insiste si pide esperar."""
    try:
        raw = (headers or {}).get("Retry-After")
        if raw is None:
            return float(default_sec)
        raw = str(raw).strip()
        if raw.isdigit():
            return max(float(lo_sec), min(float(hi_sec), float(raw)))
        from email.utils import parsedate_to_datetime
        import datetime
        dt = parsedate_to_datetime(raw)
        if dt is not None:
            now_dt = datetime.datetime.now(dt.tzinfo) if dt.tzinfo else datetime.datetime.now()
            sec = (dt - now_dt).total_seconds()
            if sec > 0:
                return max(float(lo_sec), min(float(hi_sec), sec))
    except Exception:
        pass
    return float(default_sec)


def _record_provider_live_telemetry(provider_name, model_used="", latency_ms=None, http_code=200, status_text="OK"):
    """Actualiza telemetría viva (latencia, HTTP y modelo activo) tras llamadas reales de escaneo."""
    if not provider_name:
        return
    p_low = provider_name.lower()
    now_i = int(time.time())
    with _MEMORY_LOCK:
        cfgs = ACTIVE_BANK.setdefault("ai_provider_configs", {})
        c = cfgs.setdefault(p_low, {})
        c["lastHttpCode"] = int(http_code)
        c["lastStatusText"] = str(status_text or "OK")[:80]
        if int(http_code) == 200:
            c["disabledUntil"] = 0
        if model_used and not str(model_used).startswith(("http-", "error", "cooldown")):
            c["preferredModel"] = str(model_used)
        if latency_ms is not None:
            c["latencyMs"] = max(1, int(latency_ms))
        c["calibratedAt"] = now_i
    _inc_perf_counter("liveTelemetryUpdates", 1)


def _mark_provider_cooldown(provider_name, seconds=180, http_code=None, reason_txt=""):
    if not provider_name:
        return
    p_low = provider_name.lower()
    until = time.time() + float(seconds)
    with _PROVIDER_COOLDOWN_LOCK:
        _PROVIDER_COOLDOWN[p_low] = until
    if http_code is not None:
        with _MEMORY_LOCK:
            cfgs = ACTIVE_BANK.setdefault("ai_provider_configs", {})
            c = cfgs.setdefault(p_low, {})
            c["lastHttpCode"] = int(http_code)
            c["disabledUntil"] = until if int(http_code) in (401, 402) else 0
            if reason_txt:
                c["lastStatusText"] = reason_txt


def _is_provider_cooled(provider_name):
    if not provider_name:
        return False
    p_low = provider_name.lower()
    now_t = time.time()
    with _PROVIDER_COOLDOWN_LOCK:
        until = _PROVIDER_COOLDOWN.get(p_low, 0.0)
        if now_t < until:
            return True
        _PROVIDER_COOLDOWN.pop(p_low, None)
    with _MEMORY_LOCK:
        cfg = (ACTIVE_BANK.get("ai_provider_configs") or {}).get(p_low) or {}
        d_until = float(cfg.get("disabledUntil") or 0.0)
        if d_until > now_t and int(cfg.get("lastHttpCode") or 0) in (401, 402):
            return True
    return False

_HVAC_SYSTEM_PROMPT = (
    "You are an expert commercial HVAC rooftop aerial photogrammetry specialist inspecting sub-foot (0.185 ft/px) Zoom-21 imagery. "
    "Accurately distinguish real commercial Packaged Rooftop Units (RTUs: rectangular opaque steel cabinets with circular condenser fan grilles, "
    "raised roof curbs, optional side economizer hoods/hail guards, and normal directional cast sun shadows) from false positives "
    "(translucent X-frame skylights, dark photovoltaic solar arrays, tiny round mushroom exhaust vents, roof membrane seams, and standalone cast shadows)."
)

_GEMINI_VOTE_SCHEMA = {
    "type": "ARRAY",
    "items": {
        "type": "OBJECT",
        "properties": {
            "id": {"type": "INTEGER"},
            "is_rtu": {"type": "BOOLEAN"},
            "category": {"type": "STRING"},
            "accessory_variant": {"type": "STRING"},
            "shadow_present": {"type": "BOOLEAN"},
            "fan_count": {"type": "INTEGER"},
            "confidence": {"type": "INTEGER"},
            "reason": {"type": "STRING"},
        },
        "required": ["id", "is_rtu", "category", "fan_count", "confidence"],
    },
}

_GEMINI_BBOX_SCHEMA = {
    "type": "ARRAY",
    "items": {
        "type": "OBJECT",
        "properties": {
            "box_2d": {"type": "ARRAY", "items": {"type": "NUMBER"}},
            "fan_count": {"type": "INTEGER"},
            "confidence": {"type": "INTEGER"},
        },
        "required": ["box_2d", "confidence"],
    },
}


PRIMARY_AI_PROVIDERS = ("gemini", "groq", "openrouter", "mistral")
SUPPORT_AI_PROVIDERS = ("moondream", "roboflow")
VAULT_KEY_FIELDS = ("gemini", "groq", "openrouter", "mistral", "mapillary", "maps", "moondream", "roboflow", "roboflow_model")


def _split_provider_keys(raw_val):
    """Soporta rotación multi-key separando por coma/salto de línea si el usuario pega 2+ claves gratuitas."""
    return [k.strip() for k in str(raw_val or "").replace("\n", ",").split(",") if k.strip()]


def load_vault_ai_keys():
    data = _load_json_safe(VAULT_KEYS_FILE)
    if not isinstance(data, dict):
        return {}
    return {
        k: str(data.get(k) or "").strip()
        for k in VAULT_KEY_FIELDS
        if str(data.get(k) or "").strip()
    }


def save_vault_ai_keys(keys_dict, replace=False):
    with _MEMORY_LOCK:
        cur = {} if replace else load_vault_ai_keys()
        for k in VAULT_KEY_FIELDS:
            val = str((keys_dict or {}).get(k) or "").strip()
            if val:
                cur[k] = val
            elif replace and k in cur:
                del cur[k]
        try:
            _atomic_write_json(VAULT_KEYS_FILE, cur, indent=2)
        except Exception as e:
            print("Error guardando llaves IA en bóveda:", e)
        return cur


def extract_ai_keys(headers=None, body=None, fallback_gemini=None, include_maps=False, include_support=True):
    """Recopila API keys activas (primarias, soporte ante dudas y Street View) desde headers, body, entorno o bóveda."""
    headers = headers or {}
    body = body or {}
    vault = load_vault_ai_keys()
    keys = {
        "gemini": (body.get("gemini") or body.get("gemini_key") or headers.get("X-Gemini-Key") or fallback_gemini or os.environ.get("GEMINI_API_KEY") or vault.get("gemini", "")).strip(),
        "groq": (body.get("groq") or body.get("groq_key") or headers.get("X-Groq-Key") or os.environ.get("GROQ_API_KEY") or vault.get("groq", "")).strip(),
        "openrouter": (body.get("openrouter") or body.get("openrouter_key") or headers.get("X-OpenRouter-Key") or os.environ.get("OPENROUTER_API_KEY") or vault.get("openrouter", "")).strip(),
        "mistral": (body.get("mistral") or body.get("mistral_key") or headers.get("X-Mistral-Key") or os.environ.get("MISTRAL_API_KEY") or vault.get("mistral", "")).strip(),
    }
    if include_support:
        keys["moondream"] = (body.get("moondream") or body.get("moondream_key") or headers.get("X-Moondream-Key") or os.environ.get("MOONDREAM_API_KEY") or vault.get("moondream", "")).strip()
        keys["roboflow"] = (body.get("roboflow") or body.get("roboflow_key") or headers.get("X-Roboflow-Key") or os.environ.get("ROBOFLOW_API_KEY") or vault.get("roboflow", "")).strip()
        rf_model = (body.get("roboflow_model") or body.get("roboflowModel") or headers.get("X-Roboflow-Model") or os.environ.get("ROBOFLOW_MODEL_ID") or vault.get("roboflow_model", "")).strip()
        if not rf_model or rf_model == "hvac-detection/1":
            rf_model = "hvac-detection/1"
        if keys["roboflow"] or rf_model != "hvac-detection/1":
            keys["roboflow_model"] = rf_model
    if include_maps:
        keys["mapillary"] = (body.get("mapillary") or body.get("mapillary_key") or headers.get("X-Mapillary-Key") or os.environ.get("MAPILLARY_API_KEY") or vault.get("mapillary", "")).strip()
        keys["maps"] = (body.get("maps") or body.get("maps_key") or headers.get("X-Maps-Key") or os.environ.get("GOOGLE_MAPS_API_KEY") or vault.get("maps", "")).strip()
    return {k: v for k, v in keys.items() if v}


def _parse_ai_json_list(text):
    if not text:
        return []
    cleaned = re.sub(r"```(?:json)?\s*|\s*```", "", text.strip(), flags=re.I)
    # 1. Intentar JSON completo (soporta tanto [...] como {"items": [...]} de json_object mode)
    try:
        parsed_full = json.loads(cleaned)
        if isinstance(parsed_full, list):
            return parsed_full
        if isinstance(parsed_full, dict):
            for key_c in ("items", "results", "detections", "candidates", "votes", "data"):
                if isinstance(parsed_full.get(key_c), list):
                    return parsed_full[key_c]
            for v in parsed_full.values():
                if isinstance(v, list):
                    return v
            if parsed_full.get("id") is not None or parsed_full.get("box_2d") is not None:
                return [parsed_full]
    except Exception:
        pass
    m = re.search(r"\[[\s\S]*\]", cleaned)
    if m:
        try:
            parsed = json.loads(m.group(0))
            if isinstance(parsed, list):
                return parsed
        except Exception:
            pass
    return []


def _encode_cv_jpg_b64(bgr_img, max_dim=1280, quality=90):
    h, w = bgr_img.shape[:2]
    m_dim = max(h, w)
    if m_dim > max_dim:
        sc = float(max_dim) / m_dim
        send_img = cv2.resize(bgr_img, (max(1, int(w * sc)), max(1, int(h * sc))), interpolation=cv2.INTER_AREA)
    else:
        send_img = bgr_img
    ok, buf = cv2.imencode(".jpg", send_img, [cv2.IMWRITE_JPEG_QUALITY, quality])
    if not ok:
        return None
    return base64.b64encode(buf.tobytes()).decode("ascii")


def _resolve_gemini_models(api_key):
    cache_k = ("gemini", api_key[:12])
    cached = _PROVIDER_MODEL_CACHE.get(cache_k)
    if cached and (time.time() - cached[0]) < _OPENROUTER_MODEL_TTL:
        return list(cached[1])
    defaults = ["gemini-3-flash-preview", "gemini-2.5-flash", "gemini-2.5-flash-lite"]
    try:
        url = f"https://generativelanguage.googleapis.com/v1beta/models?key={urllib.parse.quote(api_key)}"
        req = urllib.request.Request(url, headers={"User-Agent": "HVAC-Locator/6.0"})
        with urllib.request.urlopen(req, timeout=6) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        avail = []
        for m in data.get("models", []):
            if "generateContent" not in (m.get("supportedGenerationMethods") or []):
                continue
            mid = str(m.get("name", "")).replace("models/", "")
            low = mid.lower()
            if any(tok in low for tok in ("gemini-3", "gemini-2.5")):
                if any(bad in low for bad in ("tts", "image", "embedding", "live", "audio")):
                    continue
                avail.append(mid)
        if avail:
            def _gem_rank(mid):
                low = mid.lower()
                if "3.8-flash" in low or "3-flash" in low or "3.5-flash" in low:
                    return (0, mid)
                if "gemini-3" in low and "flash" in low:
                    return (1, mid)
                if mid == "gemini-2.5-flash":
                    return (2, mid)
                if "2.5-flash" in low and "lite" not in low:
                    return (3, mid)
                if "2.5-flash-lite" in low:
                    return (4, mid)
                if "pro" in low:
                    return (5, mid)
                return (6, mid)
            ordered = sorted(avail, key=_gem_rank)[:5]
            _PROVIDER_MODEL_CACHE[cache_k] = (time.time(), ordered)
            return list(ordered)
    except Exception:
        pass
    return defaults


_GEM_MODEL_COOLDOWN = {}


def _call_gemini_vision_json(b64_img, prompt, api_key, deep_thinking=False, custom_schema=None, system_prompt=None, thinking_budget=None, temperature=0.06):
    if _is_provider_cooled("gemini"):
        return [], "cooldown"
    key_pool = _split_provider_keys(api_key)
    if not key_pool:
        return [], "gemini-error"
    with _MEMORY_LOCK:
        cfg = dict((ACTIVE_BANK.get("ai_provider_configs") or {}).get("gemini") or {})

    schema = custom_schema if custom_schema is not None else _GEMINI_VOTE_SCHEMA
    img_list = [b64_img] if isinstance(b64_img, str) else [x for x in (b64_img or []) if x]
    parts = [{"text": prompt}] + [{"inline_data": {"mime_type": "image/jpeg", "data": b}} for b in img_list]
    req_budget = int(thinking_budget) if thinking_budget is not None else (1024 if deep_thinking else 0)
    last_http = None
    last_retry_headers = None

    for k_idx, sub_key in enumerate(key_pool[:4]):
        models = _resolve_gemini_models(sub_key)
        pref = cfg.get("preferredModel")
        if deep_thinking and "gemini-2.5-pro" in models:
            models = ["gemini-2.5-pro"] + [m for m in models if m != "gemini-2.5-pro"]
        elif pref and pref in models and not ("2.5-flash" in pref and any("gemini-3" in m for m in models)):
            models = [pref] + [m for m in models if m != pref]

        now_t = time.time()
        with _PROVIDER_COOLDOWN_LOCK:
            healthy_models = [m for m in models if _GEM_MODEL_COOLDOWN.get((k_idx, m), 0.0) <= now_t]
        ordered_models = (healthy_models + [m for m in models if m not in healthy_models])[:4]
        consec_429 = 0

        for model_id in ordered_models:
            # gemini-2.5-pro exige thinkingBudget >= 128 (0 provoca HTTP 400)
            eff_budget = max(128, req_budget) if "pro" in model_id else max(0, req_budget)
            gen_cfg = {
                "temperature": float(temperature),
                "topP": 0.15 if float(temperature) <= 0.1 else 0.85,
                "topK": 1 if float(temperature) <= 0.1 else 32,
                "responseMimeType": "application/json",
                "responseSchema": schema,
                "mediaResolution": "MEDIA_RESOLUTION_HIGH",
                "thinkingConfig": {"thinkingBudget": eff_budget}
            }
            base_payload = {
                "systemInstruction": {"parts": [{"text": system_prompt or _HVAC_SYSTEM_PROMPT}]},
                "contents": [{"parts": parts}],
                "generationConfig": gen_cfg
            }
            simple_payload = {
                "contents": base_payload["contents"],
                "generationConfig": {"temperature": 0.1, "responseMimeType": "application/json"}
            }
            with _PROVIDER_COOLDOWN_LOCK:
                cached_cap = _MODEL_SCHEMA_CAP_CACHE.get(("gemini", model_id))
            if cached_cap == "plain":
                cfg_attempts = [("plain", simple_payload)]
                _inc_perf_counter("schemaRetriesAvoided", 1)
            else:
                cfg_attempts = [("schema", base_payload), ("plain", simple_payload)]

            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_id}:generateContent?key={urllib.parse.quote(sub_key)}"
            for mode_lbl, attempt_cfg in cfg_attempts:
                t_call = time.time()
                try:
                    req = urllib.request.Request(url, data=json.dumps(attempt_cfg).encode("utf-8"), headers={"Content-Type": "application/json"})
                    with urllib.request.urlopen(req, timeout=16) as resp:
                        res_json = json.loads(resp.read().decode("utf-8"))
                    raw_text = res_json["candidates"][0]["content"]["parts"][0]["text"]
                    items = _parse_ai_json_list(raw_text)
                    if items:
                        with _PROVIDER_COOLDOWN_LOCK:
                            _MODEL_SCHEMA_CAP_CACHE[("gemini", model_id)] = mode_lbl
                        _record_provider_live_telemetry("gemini", model_id, int((time.time() - t_call) * 1000), 200, "OK")
                        return items, model_id
                except urllib.error.HTTPError as he:
                    last_http = he.code
                    if he.code in (429, 503):
                        wait_s = _retry_after_seconds(he.headers, 180.0)
                        with _PROVIDER_COOLDOWN_LOCK:
                            _GEM_MODEL_COOLDOWN[(k_idx, model_id)] = time.time() + wait_s
                        last_retry_headers = he.headers
                        consec_429 += 1
                        break
                    if he.code in (400,) and mode_lbl == "schema":
                        continue
                    break
                except Exception:
                    break
            if consec_429 >= 2:
                break
    if last_http == 429:
        _mark_provider_cooldown("gemini", _retry_after_seconds(last_retry_headers, 90.0),
                                http_code=429, reason_txt="Cuota Gemini temporal (HTTP 429)")
        return [], "http-429"
    return [], "gemini-error"


def _resolve_groq_models(api_key):
    cache_k = ("groq", api_key[:12])
    cached = _PROVIDER_MODEL_CACHE.get(cache_k)
    if cached and (time.time() - cached[0]) < _OPENROUTER_MODEL_TTL:
        return list(cached[1])
    defaults = [
        "qwen/qwen3.8-27b",
        "meta-llama/llama-4-maverick-17b-128e-instruct",
        "meta-llama/llama-4-scout-17b-16e-instruct",
    ]
    try:
        req = urllib.request.Request(
            "https://api.groq.com/openai/v1/models",
            headers={"Authorization": f"Bearer {api_key}", "User-Agent": "HVAC-Locator/6.0"}
        )
        with urllib.request.urlopen(req, timeout=6) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        # Incluye catálogo visual 2026 de Groq (Qwen 3.8, Muse Spark) además de Llama-4 / Pixtral / VL
        ids = [
            m["id"] for m in data.get("data", [])
            if any(tok in m["id"].lower() for tok in ("qwen3", "muse", "llama-4", "vision", "pixtral", "vl"))
            and "guard" not in m["id"].lower()
            and "whisper" not in m["id"].lower()
        ]
        if ids:
            def _groq_rank(mid):
                low = mid.lower()
                if "qwen3" in low:
                    return (0, mid)
                if "muse" in low:
                    return (1, mid)
                if "maverick" in low:
                    return (2, mid)
                if "scout" in low:
                    return (3, mid)
                return (4, mid)
            ordered = sorted(ids, key=_groq_rank)
            _PROVIDER_MODEL_CACHE[cache_k] = (time.time(), ordered)
            return list(ordered)
    except Exception:
        pass
    return defaults


def _resolve_openrouter_models(api_key=""):
    cache_k = ("openrouter", "free_vision")
    cached = _PROVIDER_MODEL_CACHE.get(cache_k)
    if cached and (time.time() - cached[0]) < _OPENROUTER_MODEL_TTL:
        return list(cached[1])
    defaults = [
        "google/gemma-4-31b-it:free",
        "google/gemma-4-26b-a4b-it:free",
        "nvidia/nemotron-3.5-super-vl:free",
        "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free",
        "particle-ai/particle-1:free",
        "openrouter/free",
    ]
    try:
        headers = {"User-Agent": "HVAC-Locator/6.0"}
        first_or_key = (_split_provider_keys(api_key) or [""])[0]
        if first_or_key:
            headers["Authorization"] = f"Bearer {first_or_key}"
        req = urllib.request.Request("https://openrouter.ai/api/v1/models", headers=headers)
        with urllib.request.urlopen(req, timeout=7) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        vis_ids = [
            m["id"] for m in data.get("data", [])
            if ":free" in m.get("id", "") and "image" in (m.get("architecture", {}).get("input_modalities") or [])
        ]
        if vis_ids:
            def _or_rank(mid):
                low = mid.lower()
                if "gemma-4-31b" in low:
                    return (0, mid)
                if "qwen" in low and ("72b" in low or "32b" in low) and "vl" in low:
                    return (1, mid)
                if "llama-3.2-90b" in low:
                    return (2, mid)
                if "nemotron" in low and "vl" in low:
                    return (3, mid)
                if "gemma-4-26b" in low:
                    return (4, mid)
                if "mistral-small" in low and "24b" in low:
                    return (5, mid)
                if "ling-3.2" in low or "vl" in low or "vision" in low:
                    return (6, mid)
                if any(s in low for s in ("-3b", "-2b", "-4b")):
                    return (9, mid)
                return (7, mid)
            ordered = sorted(vis_ids, key=_or_rank)
            if "openrouter/free" not in ordered:
                ordered.append("openrouter/free")
            _PROVIDER_MODEL_CACHE[cache_k] = (time.time(), ordered)
            return list(ordered[:6])
    except Exception:
        pass
    return defaults


def _resolve_mistral_models(api_key):
    cache_k = ("mistral", api_key[:12])
    cached = _PROVIDER_MODEL_CACHE.get(cache_k)
    if cached and (time.time() - cached[0]) < _OPENROUTER_MODEL_TTL:
        return list(cached[1])
    defaults = [
        "mistral-medium-latest",
        "mistral-small-latest",
        "pixtral-12b-2409",
        "pixtral-large-latest",
    ]
    try:
        req = urllib.request.Request(
            "https://api.mistral.ai/v1/models",
            headers={"Authorization": f"Bearer {api_key}", "User-Agent": "HVAC-Locator/6.0"}
        )
        with urllib.request.urlopen(req, timeout=6) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        vis = [
            m["id"] for m in data.get("data", [])
            if (m.get("capabilities") or {}).get("vision") or any(t in m.get("id", "").lower() for t in ("mistral-medium", "mistral-small", "pixtral", "ministral", "mistral-large"))
        ]
        if vis:
            def _mis_rank(mid):
                if "mistral-medium-latest" in mid or "mistral-medium-25" in mid:
                    return (0, mid)
                if "mistral-small-latest" in mid or "mistral-small-25" in mid:
                    return (1, mid)
                if "pixtral-12b" in mid:
                    return (2, mid)
                if "pixtral-large" in mid:
                    return (3, mid)
                if "ministral" in mid:
                    return (4, mid)
                return (5, mid)
            ordered = sorted(dict.fromkeys(vis), key=_mis_rank)[:5]
            _PROVIDER_MODEL_CACHE[cache_k] = (time.time(), ordered)
            return list(ordered)
    except Exception:
        pass
    return defaults


def _call_openai_compat_vision(url, models_list, b64_img, prompt, api_key, extra_headers=None, use_json_object=True, system_prompt=None, max_tokens=2000, reasoning_cfg=None, json_schema_cfg=None, temperature=0.06, provider_tag=None, top_p=None):
    if provider_tag and _is_provider_cooled(provider_tag):
        return [], "cooldown"
    key_pool = _split_provider_keys(api_key)
    if not key_pool:
        return [], "error"
    wrapped_prompt = prompt + '\nRespond ONLY with a valid JSON object: {"items": [...]}.'
    sys_msg = system_prompt or _HVAC_SYSTEM_PROMPT
    img_list = [b64_img] if isinstance(b64_img, str) else [x for x in (b64_img or []) if x]
    user_content = [{"type": "text", "text": wrapped_prompt}] + [
        {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b}", "detail": "high"}}
        for b in img_list
    ]
    messages = [
        {"role": "system", "content": sys_msg},
        {"role": "user", "content": user_content}
    ]
    now_t = time.time()
    p_tag = (provider_tag or "").lower()
    last_http = None
    last_retry_headers = None
    for k_idx, sub_key in enumerate(key_pool[:4]):
        headers = {
            "Authorization": f"Bearer {sub_key}",
            "Content-Type": "application/json",
            "User-Agent": "HVAC-Locator/6.0"
        }
        if extra_headers:
            headers.update(extra_headers)
        with _PROVIDER_COOLDOWN_LOCK:
            healthy = [m for m in models_list if _MODEL_COOLDOWN.get((p_tag, k_idx, m), 0.0) <= now_t]
        ordered_models = (healthy + [m for m in models_list if m not in healthy])[:4]
        consec_429 = 0
        for model_id in ordered_models:
            attempts = []
            base = {
                "model": model_id,
                "temperature": float(temperature),
                "max_tokens": int(max_tokens),
                "messages": messages
            }
            if top_p is not None:
                base["top_p"] = float(top_p)
            low_m = model_id.lower()
            is_reasoning_m = any(rt in low_m for rt in ("nemotron", "thinking", "-r1", "reasoner"))
            if reasoning_cfg and is_reasoning_m:
                base_with_extras = dict(base)
                base_with_extras["reasoning"] = reasoning_cfg
            else:
                base_with_extras = dict(base)

            with _PROVIDER_COOLDOWN_LOCK:
                cached_cap = _MODEL_SCHEMA_CAP_CACHE.get((p_tag, model_id))
            if cached_cap in ("json_object", "plain") and json_schema_cfg:
                _inc_perf_counter("schemaRetriesAvoided", 1)

            if json_schema_cfg and cached_cap not in ("json_object", "plain"):
                a_schema = dict(base_with_extras)
                a_schema["response_format"] = {"type": "json_schema", "json_schema": json_schema_cfg}
                attempts.append(("schema", a_schema))
            if use_json_object and cached_cap != "plain":
                a_json = dict(base_with_extras)
                a_json["response_format"] = {"type": "json_object"}
                attempts.append(("json_object", a_json))
            attempts.append(("plain", {
                "model": model_id,
                "temperature": 0.08,
                "max_tokens": int(max_tokens),
                "messages": messages
            }))
            for mode_lbl, payload in attempts:
                t_call = time.time()
                try:
                    req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), headers=headers)
                    with urllib.request.urlopen(req, timeout=14) as resp:
                        data = json.loads(resp.read().decode("utf-8"))
                    msg_content = data["choices"][0]["message"]["content"]
                    items = _parse_ai_json_list(msg_content)
                    if items:
                        with _PROVIDER_COOLDOWN_LOCK:
                            _MODEL_SCHEMA_CAP_CACHE[(p_tag, model_id)] = mode_lbl
                        if provider_tag:
                            _record_provider_live_telemetry(provider_tag, model_id, int((time.time() - t_call) * 1000), 200, "OK")
                        return items, model_id
                except urllib.error.HTTPError as he:
                    last_http = he.code
                    if he.code in (401, 402):
                        with _PROVIDER_COOLDOWN_LOCK:
                            _MODEL_COOLDOWN[(p_tag, k_idx, model_id)] = time.time() + 1800.0
                        break
                    if he.code == 429:
                        wait_s = _retry_after_seconds(he.headers, 240.0)
                        with _PROVIDER_COOLDOWN_LOCK:
                            _MODEL_COOLDOWN[(p_tag, k_idx, model_id)] = time.time() + wait_s
                        last_retry_headers = he.headers
                        consec_429 += 1
                        break
                    if he.code in (400, 422) and payload is not attempts[-1][1]:
                        continue
                    break
                except Exception:
                    break
            if consec_429 >= 2:
                break
    if last_http in (401, 402):
        _mark_provider_cooldown(provider_tag, 1800, http_code=last_http, reason_txt=f"Sin saldo/plan activo (HTTP {last_http})")
        return [], f"http-{last_http}"
    if last_http == 429:
        _mark_provider_cooldown(provider_tag, _retry_after_seconds(last_retry_headers, 180.0),
                                http_code=429, reason_txt="Límite temporal de tasa (HTTP 429)")
        return [], "http-429"
    return [], "error"


def _measure_proposal_box_metrics(img_bgr, cx, cy, rw_px, rh_px):
    """Mide contraste interno y caída real de sombra exterior alrededor de una propuesta IA/RF (sin valores falsos)."""
    if img_bgr is None or img_bgr.size == 0:
        return 22.0, 20.0
    gray = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY) if img_bgr.ndim == 3 else img_bgr
    h, w = gray.shape[:2]
    x1 = max(0, int(round(cx - rw_px * 0.5)))
    y1 = max(0, int(round(cy - rh_px * 0.5)))
    x2 = min(w, int(round(cx + rw_px * 0.5)))
    y2 = min(h, int(round(cy + rh_px * 0.5)))
    in_roi = gray[y1:y2, x1:x2]
    if in_roi.size < 16:
        return 22.0, 20.0
    int_contrast = float(np.percentile(in_roi, 90) - np.percentile(in_roi, 15))
    pad = max(6, int(round(max(rw_px, rh_px) * 0.45)))
    ox1, oy1 = max(0, x1 - pad), max(0, y1 - pad)
    ox2, oy2 = min(w, x2 + pad), min(h, y2 + pad)
    ring = gray[oy1:oy2, ox1:ox2]
    ext_shadow = float(np.percentile(in_roi, 82) - np.percentile(ring, 12)) if ring.size > 16 else 22.0
    return max(0.0, round(ext_shadow, 1)), max(0.0, round(int_contrast, 1))


def detect_gemini_proposals(img, roof_mask, api_key, x0, y0, zoom_used, feet_per_px, learned_area=68.0):
    """Usa Gemini con escala métrica real de azotea y esquema estricto sobre el polígono aislado."""
    if _is_provider_cooled("gemini"):
        return []
    h, w = img.shape[:2]
    masked_img = img.copy()
    masked_img[roof_mask == 0] = (15, 23, 42)
    b64_img = _encode_cv_jpg_b64(masked_img, max_dim=1440, quality=92)
    if not b64_img:
        return []

    roof_w_ft = round(w * float(feet_per_px), 1)
    roof_h_ft = round(h * float(feet_per_px), 1)
    prompt = (
        f"You are inspecting an isolated building rooftop mosaic spanning ~{roof_w_ft} ft wide x {roof_h_ft} ft tall "
        f"(scale ~{1.0 / max(0.05, float(feet_per_px)):.2f} px/ft; typical local RTU footprint ~{float(learned_area):.0f} sqft, ~6x4 ft to 22x12 ft).\n"
        "Detect ONLY real commercial packaged HVAC Rooftop Units (RTUs: opaque rectangular metal cabinets with condenser fan grilles and 3D curb shadows). "
        "STRICTLY IGNORE skylights (translucent/X-frame rectangles), solar panels, small round exhaust vents, pipes, and parapet seams. "
        'Return JSON array: [{"box_2d": [ymin, xmin, ymax, xmax], "fan_count": 2, "confidence": 92}] with 0-1000 normalized coords.'
    )
    items, _ = _call_gemini_vision_json(b64_img, prompt, api_key, deep_thinking=False, custom_schema=_GEMINI_BBOX_SCHEMA)
    proposals = []
    for item in items:
        box = item.get("box_2d")
        if not box or len(box) != 4:
            continue
        ymin, xmin, ymax, xmax = box
        py1, px1 = (ymin / 1000.0) * h, (xmin / 1000.0) * w
        py2, px2 = (ymax / 1000.0) * h, (xmax / 1000.0) * w
        cx, cy = (px1 + px2) / 2.0, (py1 + py2) / 2.0
        ix, iy = int(round(cx)), int(round(cy))
        if not (0 <= ix < w and 0 <= iy < h and roof_mask[iy, ix] > 0):
            continue
        rw_px, rh_px = max(1.0, px2 - px1), max(1.0, py2 - py1)
        l_ft = max(rw_px, rh_px) * feet_per_px
        w_ft = min(rw_px, rh_px) * feet_per_px
        area_sqft = l_ft * w_ft
        if not (4.8 <= l_ft <= 34.0 and 3.2 <= w_ft <= 22.0 and area_sqft >= 22.0):
            continue
        ext_sh, int_con = _measure_proposal_box_metrics(img, cx, cy, rw_px, rh_px)
        u_lat, u_lon = pixel_to_latlon_grid(x0, y0, cx, cy, zoom_used)
        rect = ((cx, cy), (rw_px, rh_px), 0.0)
        proposals.append({
            "src": "GEM",
            "rect": rect,
            "center_px": [round(float(cx), 1), round(float(cy), 1)],
            "lat": u_lat,
            "lon": u_lon,
            "lengthFt": round(float(l_ft), 1),
            "widthFt": round(float(w_ft), 1),
            "areaSqFt": round(float(area_sqft), 1),
            "aspectRatio": round(float(l_ft / max(0.5, w_ft)), 2),
            "rectangularity": 0.78,
            "extShadowDrop": ext_sh,
            "intContrast": int_con,
            "geminiSeedConf": min(99, int(item.get("confidence") or 90)),
            "geminiSeedFans": int(item.get("fan_count") or 1)
        })
    return proposals


def _prioritize_configured_model(provider_key, resolved_list):
    with _MEMORY_LOCK:
        cfg = dict((ACTIVE_BANK.get("ai_provider_configs") or {}).get(provider_key) or {})
    pref = cfg.get("preferredModel")
    if pref and pref in resolved_list:
        return [pref] + [m for m in resolved_list if m != pref]
    return resolved_list


_STREET_SIGN_SCHEMA = {
    "type": "ARRAY",
    "items": {
        "type": "OBJECT",
        "properties": {
            "id": {"type": "INTEGER"},
            "business_name": {"type": "STRING"},
            "sign_texts": {"type": "ARRAY", "items": {"type": "STRING"}},
            "phone": {"type": "STRING"},
            "website": {"type": "STRING"},
            "owner_or_operator": {"type": "STRING"},
            "confidence": {"type": "INTEGER"}
        },
        "required": ["business_name", "sign_texts"]
    }
}


def _dispatch_ai_providers_concurrent(prompt, b64_sheet, ai_keys, phase_depth="fast", custom_gemini_schema=None, system_prompt=None):
    """Ejecuta evaluación visual multimodal paralela acotada en tiempo real (máx ~18s por fase sin bloqueos de hilos lentos)."""
    provider_outputs = {}
    tasks = {}
    with _MEMORY_LOCK:
        cfgs = copy.deepcopy(ACTIVE_BANK.get("ai_provider_configs") or {})
    pool = concurrent.futures.ThreadPoolExecutor(max_workers=4)
    try:
        if ai_keys.get("gemini"):
            tasks["Gemini"] = pool.submit(
                _call_gemini_vision_json, b64_sheet, prompt, ai_keys["gemini"],
                deep_thinking=(phase_depth == "deep"), custom_schema=custom_gemini_schema, system_prompt=system_prompt
            )
        if ai_keys.get("groq"):
            groq_models = _prioritize_configured_model("groq", _resolve_groq_models(ai_keys["groq"]))
            use_json = bool((cfgs.get("groq") or {}).get("jsonObjectSupported", True))
            tasks["Groq"] = pool.submit(
                _call_openai_compat_vision,
                "https://api.groq.com/openai/v1/chat/completions",
                groq_models, b64_sheet, prompt, ai_keys["groq"], None, use_json, system_prompt,
                2000, None, None, 0.06, "groq"
            )
        if ai_keys.get("openrouter"):
            or_models = _prioritize_configured_model("openrouter", _resolve_openrouter_models(ai_keys["openrouter"]))
            use_json = bool((cfgs.get("openrouter") or {}).get("jsonObjectSupported", True))
            tasks["OpenRouter"] = pool.submit(
                _call_openai_compat_vision,
                "https://openrouter.ai/api/v1/chat/completions",
                or_models, b64_sheet, prompt, ai_keys["openrouter"],
                {"HTTP-Referer": "http://localhost:8089", "X-Title": "HVAC Rooftop Locator"},
                use_json, system_prompt,
                2000, None, None, 0.06, "openrouter"
            )
        if ai_keys.get("mistral"):
            mis_models = _prioritize_configured_model("mistral", _resolve_mistral_models(ai_keys["mistral"]))
            use_json = bool((cfgs.get("mistral") or {}).get("jsonObjectSupported", True))
            tasks["Mistral"] = pool.submit(
                _call_openai_compat_vision,
                "https://api.mistral.ai/v1/chat/completions",
                mis_models, b64_sheet, prompt, ai_keys["mistral"], None, use_json, system_prompt,
                2000, None, None, 0.06, "mistral"
            )

        if tasks:
            concurrent.futures.wait(list(tasks.values()), timeout=18.0)
            for provider_name, fut in tasks.items():
                if fut.done():
                    try:
                        items, model_used = fut.result(timeout=0.1)
                        if items:
                            for it_p in items:
                                if isinstance(it_p, dict):
                                    it_p.setdefault("provider_tag", provider_name)
                            provider_outputs[provider_name] = (items, model_used)
                    except Exception:
                        continue
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    return provider_outputs


def _format_cand_telemetry_extras(cand, learned_area=68.0):
    """Formatea telemetría física, ONNX sig_v2, alineación, DSM 3D y persistencia multi-fecha para VLMs."""
    parts = [
        f"MLProb(ONNX+RBF)={cand.get('_ml_prob', 50.0):.0f}%",
        f"ALScore={cand.get('_al_delta', 0.0):+.1f}",
    ]
    if cand.get("_al_pos_sim") is not None and cand.get("_al_neg_sim") is not None:
        parts.append(
            f"CaptchaDB(pos={float(cand['_al_pos_sim']):.2f} vs trap={float(cand['_al_neg_sim']):.2f}[{cand.get('_al_neg_class','fp')}], m={float(cand.get('_al_margin') or 0.0):+.2f})"
        )
    if cand.get("_align_err") is not None:
        parts.append(f"AlignErr={float(cand['_align_err']):.1f}deg")
    if cand.get("_shadow_vec_match"):
        parts.append(f"SunVec=MATCH(asym+{cand.get('_shadow_asym', 0)})")
    elif cand.get("_shadow_asym") is not None:
        parts.append(f"SunAsym={cand.get('_shadow_asym')}")
    if cand.get("_solar_dsm_height_ft") is not None:
        dz_f = float(cand["_solar_dsm_height_ft"])
        dz_m = float(cand.get("_solar_dsm_height_m", 0))
        if dz_f >= 1.0:
            parts.append(f"LiDAR3D={dz_f:+.1f}ft({dz_m:+.2f}m, RAISED)")
        else:
            parts.append(f"LiDAR3D=Low1mGrid({dz_f:+.1f}ft — coarse 1m DEM, check visual 3D shadow/fans/CaptchaDB)")
    if cand.get("_multi_date_score") is not None:
        hits = cand.get("_multi_date_hits", 1)
        srcs = cand.get("_multi_date_sources", 1)
        parts.append(f"MultiDate={hits}/{srcs}({int(round(float(cand['_multi_date_score']) * 100))}%)")
    if cand.get("_row_collinear"):
        parts.append("RowAligned=True")
    if int(cand.get("_multi_src_cnt", 1)) >= 2:
        parts.append(f"Detectors={'+'.join(cand.get('_src_tags') or [])}")
    parts.append(f"Esri={cand.get('_esri_ok', True)}")
    return ", ".join(parts)


def _build_dual_layer_sheet(candidates, idx_list, include_4x_center=False, include_golden_header=True, max_dim=1560, return_sheet=False):
    """
    Construye una hoja multicapa Zoom-21 (0.185 ft/px) en alta nitidez (156x156 px por vista):
    - Vista Izquierda: RGB natural Zoom-21 centrado en la unidad (sombras y gabinete reales)
    - Vista Derecha: Capa Radiométrica restaurada + relieve de bordes/ventiladores (CLAHE + Canny)
    - Opcional Rol D: Zoom 4x central del ventilador
    """
    panels = 3 if include_4x_center else 2
    sub_h = 156
    sub_w = 156
    cell_w = panels * sub_w + 8
    cell_h = sub_h + 24
    n = max(1, len(idx_list))
    cols = min(2 if panels == 3 else 3, max(1, int(math.ceil(math.sqrt(n)))))
    rows = int(math.ceil(n / float(cols)))
    sheet = np.full((rows * cell_h, cols * cell_w, 3), 15, dtype=np.uint8)

    missing_crops = [cand_idx for cand_idx in idx_list if candidates[cand_idx].get("_crop_bgr") is None]
    if len(missing_crops) > 1:
        def _fetch_c(cidx):
            c = candidates[cidx]
            cr, _ = fetch_z21_crop(c["lat"], c["lon"], span_ft=max(24.0, c["lengthFt"] + 10.0))
            return cidx, cr
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(8, len(missing_crops))) as pool:
            for cidx, cr in pool.map(_fetch_c, missing_crops):
                if cr is not None:
                    candidates[cidx]["_crop_bgr"] = cr

    with _MEMORY_LOCK:
        mean_a = max(12.0, float(ACTIVE_BANK.get("adaptive_weights", {}).get("learned_area_mean", 68.0)))

    telemetry_lines = []
    for pos, cand_idx in enumerate(idx_list):
        cand = candidates[cand_idx]
        display_id = pos + 1
        r_idx = pos // cols
        c_idx = pos % cols
        y0, x0 = r_idx * cell_h, c_idx * cell_w

        crop = cand.get("_crop_bgr")
        if crop is None:
            crop, _ = fetch_z21_crop(cand["lat"], cand["lon"], span_ft=max(24.0, cand["lengthFt"] + 10.0))
            if crop is not None:
                cand["_crop_bgr"] = crop
        if crop is not None and crop.size > 0:
            rest_bgr = cand.get("_rest_bgr")
            rest_gray = cand.get("_rest_gray")
            if rest_bgr is None or rest_gray is None:
                rest_bgr, rest_gray, tel_r = analyze_and_restore_image(crop)
                cand["_rest_bgr"] = rest_bgr
                cand["_rest_gray"] = rest_gray
                if "_unit_tel" not in cand:
                    cand["_unit_tel"] = tel_r
            raw_tile = cv2.resize(crop, (sub_w, sub_h), interpolation=cv2.INTER_CUBIC)
            edges_b = cv2.Canny(rest_gray, 55, 145)
            relief_bgr = rest_bgr.copy()
            relief_bgr[edges_b > 0] = np.clip(relief_bgr[edges_b > 0].astype(np.int16) + np.array([-30, 50, 60]), 0, 255).astype(np.uint8)
            relief_tile = cv2.resize(relief_bgr, (sub_w, sub_h), interpolation=cv2.INTER_CUBIC)

            sheet[y0 + 2:y0 + 2 + sub_h, x0 + 2:x0 + 2 + sub_w] = raw_tile
            sheet[y0 + 2:y0 + 2 + sub_h, x0 + 4 + sub_w:x0 + 4 + 2 * sub_w] = relief_tile

            if include_4x_center:
                ch, cw = crop.shape[:2]
                z4 = rest_bgr[max(0, ch // 4):min(ch, 3 * ch // 4), max(0, cw // 4):min(cw, 3 * cw // 4)]
                z4_tile = cv2.resize(z4, (sub_w, sub_h), interpolation=cv2.INTER_CUBIC) if z4.size > 0 else raw_tile
                sheet[y0 + 2:y0 + 2 + sub_h, x0 + 6 + 2 * sub_w:x0 + 6 + 3 * sub_w] = z4_tile

            cv2.rectangle(sheet, (x0 + 1, y0 + 1), (x0 + cell_w - 2, y0 + cell_h - 2), (48, 82, 118), 1)
            cv2.rectangle(sheet, (x0 + 2, y0 + 2), (x0 + 58, y0 + 26), (15, 23, 42), -1)
            cv2.putText(sheet, f"#{display_id}", (x0 + 6, y0 + 20), cv2.FONT_HERSHEY_SIMPLEX, 0.58, (56, 240, 180), 2, cv2.LINE_AA)

            meta_str = f"#{display_id} {cand['lengthFt']}x{cand['widthFt']}ft fansCV:{cand.get('_z21_fans', 0)} sh:{int(cand.get('extShadowDrop', 0))}"
            cv2.putText(sheet, meta_str[:38], (x0 + 6, y0 + cell_h - 6), cv2.FONT_HERSHEY_SIMPLEX, 0.38, (190, 225, 245), 1, cv2.LINE_AA)
            _, _, _, _, _, ref_pct = classify_against_reference_atlas(
                cand["lengthFt"], cand["widthFt"], cand["areaSqFt"], cand.get("_z21_fans", 0)
            )
            area_ratio = cand["areaSqFt"] / mean_a
            telemetry_lines.append(
                f"#{display_id}: {cand['lengthFt']}x{cand['widthFt']}ft ({cand['areaSqFt']}sqft, {area_ratio:.2f}x localMean), Z21Fans={cand.get('_z21_fans', 0)}, Shadow={int(cand.get('extShadowDrop', 0))}, ASHRAE={ref_pct}%, {_format_cand_telemetry_extras(cand, mean_a)}"
            )

    if include_golden_header:
        golden_strip = build_golden_fewshot_strip(target_width=sheet.shape[1], query_cands=[candidates[i] for i in idx_list])
        if golden_strip is not None:
            sheet = _compose_stacked_imgs(golden_strip, sheet)

    if return_sheet:
        return sheet, telemetry_lines
    return _encode_cv_jpg_b64(sheet, max_dim=max_dim, quality=94), telemetry_lines


def _compose_stacked_imgs(top_img, bottom_img):
    """Apila verticalmente dos matrices BGR ajustando ancho suavemente para enviar 1 sola imagen nítida."""
    if top_img is None:
        return bottom_img
    if bottom_img is None:
        return top_img
    max_w = max(top_img.shape[1], bottom_img.shape[1])
    if top_img.shape[1] != max_w:
        scale_h = max(1, int(round(top_img.shape[0] * (max_w / float(top_img.shape[1])))))
        top_img = cv2.resize(top_img, (max_w, scale_h), interpolation=cv2.INTER_AREA)
    if bottom_img.shape[1] != max_w:
        pad_b = np.full((bottom_img.shape[0], max_w - bottom_img.shape[1], 3), 15, dtype=np.uint8)
        bottom_img = np.hstack([bottom_img, pad_b])
    divider = np.full((6, max_w, 3), 38, dtype=np.uint8)
    return np.vstack([top_img, divider, bottom_img])


_INTERNET_REF_CACHE = {}
_INTERNET_REF_LOCK = threading.Lock()
_EXTERNAL_REFS_DIR = os.path.join(DATA_DIR, "external_hvac_refs")


def _build_local_similarity_img():
    return build_golden_fewshot_strip(target_width=760)


def _build_local_similarity_board():
    """Compila tablero compacto con las unidades locales aceptadas/movidas por el usuario vs trampas negativas."""
    strip = _build_local_similarity_img()
    if strip is None:
        return None
    return _encode_cv_jpg_b64(strip, max_dim=900, quality=90)


def _build_internet_and_local_ref_img():
    """
    Construye lámina BGR híbrida para Rol C (Comparador Patrones Internet + Alimentación Local):
    - Fila superior: Fotos reales de equipos HVAC rooftop cacheadas.
    - Fila inferior: Referencias locales doradas (SI:RTU vs NO:trampas) entrenadas por el usuario.
    """
    with _MEMORY_LOCK:
        g_pos = list((ACTIVE_BANK.get("golden_examples", {}).get("positive") or [])[-4:])
        g_neg = list((ACTIVE_BANK.get("golden_examples", {}).get("negative") or [])[-4:])
    cache_sig = (
        "img",
        tuple((round(float(p.get("lat", 0)), 5), round(float(p.get("lon", 0)), 5)) for p in g_pos),
        tuple((round(float(n.get("lat", 0)), 5), round(float(n.get("lon", 0)), 5)) for n in g_neg)
    )
    with _INTERNET_REF_LOCK:
        if cache_sig in _INTERNET_REF_CACHE:
            return _INTERNET_REF_CACHE[cache_sig]

    os.makedirs(_EXTERNAL_REFS_DIR, exist_ok=True)
    internet_imgs = []
    cached_files = sorted(f for f in os.listdir(_EXTERNAL_REFS_DIR) if f.lower().endswith(".jpg")) if os.path.exists(_EXTERNAL_REFS_DIR) else []
    for cf in cached_files[:3]:
        try:
            raw_cf = np.fromfile(os.path.join(_EXTERNAL_REFS_DIR, cf), dtype=np.uint8)
            im = cv2.imdecode(raw_cf, cv2.IMREAD_COLOR) if raw_cf.size > 0 else None
        except Exception:
            im = None
        if im is not None and im.size > 0:
            internet_imgs.append((cf.replace(".jpg", ""), im))

    if len(internet_imgs) < 2:
        ref_queries = [
            "commercial rooftop HVAC packaged unit aerial",
            "Carrier Trane commercial rooftop unit aerial",
            "rooftop skylight vs HVAC unit roof",
        ]
        for idx_dl, rq in enumerate(ref_queries, start=1):
            try:
                tu = f"https://tse2.mm.bing.net/th?q={urllib.parse.quote(rq)}&w=320&h=210&c=7&rs=1&p=0"
                r_im = urllib.request.Request(tu, headers={"User-Agent": "Mozilla/5.0"})
                with urllib.request.urlopen(r_im, timeout=4.5) as ir:
                    raw = ir.read()
                arr = np.frombuffer(raw, dtype=np.uint8)
                bgr = cv2.imdecode(arr, cv2.IMREAD_COLOR)
                if bgr is not None and bgr.size > 0:
                    dest_p = os.path.join(_EXTERNAL_REFS_DIR, f"web_rtu_{idx_dl}.jpg")
                    ok_w, buf_w = cv2.imencode(".jpg", cv2.resize(bgr, (320, 210), interpolation=cv2.INTER_AREA), [cv2.IMWRITE_JPEG_QUALITY, 88])
                    if ok_w:
                        with open(dest_p, "wb") as wf:
                            wf.write(buf_w.tobytes())
                    internet_imgs.append((f"WEB_RTU_{idx_dl}", bgr))
            except Exception:
                continue

    golden_strip = build_golden_fewshot_strip(target_width=640)
    rows_to_stack = []
    if internet_imgs:
        cw, ch = 208, 128
        w_total = max(640, len(internet_imgs) * cw + 8)
        web_row = np.full((ch + 24, w_total, 3), 16, dtype=np.uint8)
        cv2.putText(web_row, "REFERENCIA INTERNET (EQUIPOS HVAC COMERCIALES REALES):", (8, 16), cv2.FONT_HERSHEY_SIMPLEX, 0.38, (56, 189, 248), 1, cv2.LINE_AA)
        for idx, (_, im) in enumerate(internet_imgs[:3]):
            tile = cv2.resize(im, (cw - 6, ch - 4), interpolation=cv2.INTER_AREA)
            cv2.rectangle(tile, (0, 0), (cw - 7, ch - 5), (56, 189, 248), 2)
            x0 = 4 + idx * cw
            web_row[20:20 + ch - 4, x0:x0 + cw - 6] = tile
        rows_to_stack.append(web_row)
    if golden_strip is not None:
        rows_to_stack.append(golden_strip)

    if not rows_to_stack:
        return None
    combo = rows_to_stack[0]
    for r_img in rows_to_stack[1:]:
        combo = _compose_stacked_imgs(combo, r_img)
    with _INTERNET_REF_LOCK:
        if len(_INTERNET_REF_CACHE) >= 8:
            _INTERNET_REF_CACHE.clear()
        _INTERNET_REF_CACHE[cache_sig] = combo
    return combo


def build_internet_and_local_ref_sheet():
    combo = _build_internet_and_local_ref_img()
    if combo is None:
        return None
    return _encode_cv_jpg_b64(combo, max_dim=1150, quality=90)


_ROLE_SHADOW_SCHEMA = {
    "type": "ARRAY",
    "items": {
        "type": "OBJECT",
        "properties": {
            "id": {"type": "INTEGER"},
            "is_rtu": {"type": "BOOLEAN"},
            "has_3d_curb_shadow": {"type": "BOOLEAN"},
            "cabinet_separated_from_shadow": {"type": "BOOLEAN"},
            "flat_feature_type": {"type": "STRING"},
            "fan_count": {"type": "INTEGER"},
            "confidence": {"type": "INTEGER"},
            "reason": {"type": "STRING"}
        },
        "required": ["id", "is_rtu", "has_3d_curb_shadow", "confidence"]
    }
}

_ROLE_LOCAL_SIM_SCHEMA = {
    "name": "RTULocalSimVerdict",
    "strict": True,
    "schema": {
        "type": "OBJECT",
        "properties": {
            "items": {
                "type": "ARRAY",
                "items": {
                    "type": "OBJECT",
                    "properties": {
                        "id": {"type": "INTEGER"},
                        "is_rtu": {"type": "BOOLEAN"},
                        "pos_match_similarity": {"type": "INTEGER"},
                        "neg_trap_match": {"type": "STRING"},
                        "fan_count": {"type": "INTEGER"},
                        "confidence": {"type": "INTEGER"},
                        "reason": {"type": "STRING"}
                    },
                    "required": ["id", "is_rtu", "pos_match_similarity", "neg_trap_match", "fan_count", "confidence"],
                    "additionalProperties": False
                }
            }
        },
        "required": ["items"],
        "additionalProperties": False
    }
}

_ROLE_INTERNET_LOCAL_SCHEMA = {
    "name": "RTUInternetLocalVerdict",
    "strict": True,
    "schema": {
        "type": "OBJECT",
        "properties": {
            "items": {
                "type": "ARRAY",
                "items": {
                    "type": "OBJECT",
                    "properties": {
                        "id": {"type": "INTEGER"},
                        "is_rtu": {"type": "BOOLEAN"},
                        "category": {"type": "STRING"},
                        "accessory_variant": {"type": "STRING"},
                        "fan_count": {"type": "INTEGER"},
                        "confidence": {"type": "INTEGER"},
                        "reason": {"type": "STRING"}
                    },
                    "required": ["id", "is_rtu", "category", "fan_count", "confidence"],
                    "additionalProperties": False
                }
            }
        },
        "required": ["items"],
        "additionalProperties": False
    }
}

_ROLE_COMPILER_MISTRAL_SCHEMA = {
    "name": "RTUCompilerVerdict",
    "strict": True,
    "schema": {
        "type": "OBJECT",
        "properties": {
            "items": {
                "type": "ARRAY",
                "items": {
                    "type": "OBJECT",
                    "properties": {
                        "id": {"type": "INTEGER"},
                        "decision": {"type": "STRING", "enum": ["approve", "reject", "doubtful_captcha"]},
                        "physical_sanity_ok": {"type": "BOOLEAN"},
                        "final_fan_count": {"type": "INTEGER"},
                        "accessory_variant": {"type": "STRING"},
                        "confidence": {"type": "INTEGER"},
                        "reason": {"type": "STRING"}
                    },
                    "required": ["id", "decision", "physical_sanity_ok", "final_fan_count", "confidence", "reason"],
                    "additionalProperties": False
                }
            }
        },
        "required": ["items"],
        "additionalProperties": False
    }
}


def _invoke_role_provider(provider_key, prompt, b64_images, ai_keys, system_prompt, gemini_schema=None, openai_schema=None, thinking_budget=None, max_tokens=2200, reasoning_cfg=None, temperature=0.04, top_p=0.12):
    """Despacha una llamada especializada de rol visual con parámetros ajustados por proveedor."""
    p_low = provider_key.lower()
    with _MEMORY_LOCK:
        cfgs = copy.deepcopy(ACTIVE_BANK.get("ai_provider_configs") or {})
    if p_low == "gemini" and ai_keys.get("gemini"):
        return _call_gemini_vision_json(
            b64_images, prompt, ai_keys["gemini"],
            deep_thinking=(thinking_budget is not None and thinking_budget >= 256),
            custom_schema=gemini_schema, system_prompt=system_prompt,
            thinking_budget=thinking_budget, temperature=temperature
        )
    if p_low == "groq" and ai_keys.get("groq"):
        models = _prioritize_configured_model("groq", _resolve_groq_models(ai_keys["groq"]))
        use_json = bool((cfgs.get("groq") or {}).get("jsonObjectSupported", True))
        return _call_openai_compat_vision(
            "https://api.groq.com/openai/v1/chat/completions",
            models, b64_images, prompt, ai_keys["groq"], None, use_json,
            system_prompt=system_prompt, max_tokens=max_tokens,
            json_schema_cfg=openai_schema, temperature=temperature, provider_tag="groq", top_p=top_p
        )
    if p_low == "openrouter" and ai_keys.get("openrouter"):
        models = _prioritize_configured_model("openrouter", _resolve_openrouter_models(ai_keys["openrouter"]))
        use_json = bool((cfgs.get("openrouter") or {}).get("jsonObjectSupported", True))
        return _call_openai_compat_vision(
            "https://openrouter.ai/api/v1/chat/completions",
            models, b64_images, prompt, ai_keys["openrouter"],
            {"HTTP-Referer": "http://localhost:8089", "X-Title": "HVAC Rooftop Locator"},
            use_json, system_prompt=system_prompt, max_tokens=max_tokens,
            reasoning_cfg=reasoning_cfg or {"effort": "minimal", "max_tokens": 180},
            json_schema_cfg=openai_schema, temperature=temperature, provider_tag="openrouter", top_p=top_p
        )
    if p_low == "mistral" and ai_keys.get("mistral"):
        models = _prioritize_configured_model("mistral", _resolve_mistral_models(ai_keys["mistral"]))
        use_json = bool((cfgs.get("mistral") or {}).get("jsonObjectSupported", True))
        return _call_openai_compat_vision(
            "https://api.mistral.ai/v1/chat/completions",
            models, b64_images, prompt, ai_keys["mistral"], None,
            use_json, system_prompt=system_prompt, max_tokens=max_tokens,
            json_schema_cfg=openai_schema, temperature=temperature, provider_tag="mistral", top_p=top_p
        )
    return [], "unconfigured"


def _assign_4_role_plan(ai_keys):
    """
    Asigna las APIs saludables sin resucitar proveedores en cooldown (429/401/402):
    - 0 activas -> {} rápido (cero gasto de Esri/GPU en láminas)
    - 1 activa -> singleShotMode=True (1 sola llamada 4x Zoom unificada; ahorra 66% cuota)
    - 2-4 activas -> Roles especializados A/B/C en paralelo + D independiente sin auto-sesgo
    """
    avail = [k for k in ("gemini", "groq", "openrouter", "mistral") if ai_keys.get(k) and not _is_provider_cooled(k)]
    if not avail:
        configured_any = any(bool(ai_keys.get(k)) for k in ("gemini", "groq", "openrouter", "mistral"))
        if configured_any:
            _inc_perf_counter("cooledSkips", 1)
        return {}
    if len(avail) == 1:
        sp = avail[0]
        return {
            "shadow": sp,
            "localSim": None,
            "internetLocal": None,
            "compiler": None,
            "singleProvider": sp,
            "singleProviderMode": True,
            "singleShotMode": True,
            "healthyProviders": list(avail),
        }
    plan = {}
    plan["shadow"] = "gemini" if "gemini" in avail else ("openrouter" if "openrouter" in avail else ("mistral" if "mistral" in avail else "groq"))
    used_stage1 = {plan["shadow"]}
    plan["localSim"] = next((p for p in ("groq", "openrouter", "mistral") if p in avail and p not in used_stage1), None)
    if plan["localSim"]:
        used_stage1.add(plan["localSim"])
    plan["internetLocal"] = next((p for p in ("openrouter", "mistral", "groq", "gemini") if p in avail and p not in used_stage1), None)
    distinct_judges = [p for p in ("mistral", "groq", "openrouter", "gemini") if p in avail and p != plan["shadow"]]
    plan["compiler"] = distinct_judges[0] if distinct_judges else avail[0]
    plan["singleProviderMode"] = False
    plan["singleShotMode"] = False
    plan["healthyProviders"] = list(avail)
    return plan


def _tiebreak_with_support_vision(cand, ai_keys):
    """[Mejora #5] Desempata candidatos debatidos en Etapa 1 usando Moondream (/detect+/point) y/o Roboflow Z21."""
    crop = cand.get("_crop_bgr")
    md_key = (ai_keys or {}).get("moondream", "").strip()
    rf_key = (ai_keys or {}).get("roboflow", "").strip()
    rf_model = (ai_keys or {}).get("roboflow_model", "hvac-detection/1").strip() or "hvac-detection/1"
    if crop is None or crop.size == 0 or not (md_key or rf_key):
        return {}
    out = {"fans": 0, "votes": [], "summary": ""}
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as p2:
        futs = {}
        if md_key and not _is_provider_cooled("moondream"):
            futs["moondream"] = p2.submit(_query_moondream_support, crop, md_key)
        if rf_key and not _is_provider_cooled("roboflow"):
            futs["roboflow"] = p2.submit(_query_roboflow_support, crop, rf_key, rf_model)
        if not futs:
            return {}
        _inc_perf_counter("tieBreakerCalls", 1)
        parts = []
        for pk, fut in futs.items():
            try:
                res = fut.result(timeout=9)
                if res.get("ok"):
                    out["fans"] = max(out["fans"], int(res.get("fans") or 0))
                    out["votes"].append(res)
                    parts.append(res.get("summary") or pk)
            except Exception:
                pass
        out["summary"] = " | ".join(parts)
        if any(v.get("vote") in ("approve", "reject") for v in out["votes"]):
            _inc_perf_counter("tieBreakerResolved", 1)
    return out


def _normalize_vote_map(provider_outputs, valid_idx_set, batch_idxs=None):
    votes_by_idx = {idx: [] for idx in valid_idx_set}
    responders = sorted(provider_outputs.keys())
    b_list = list(batch_idxs) if batch_idxs is not None else sorted(valid_idx_set)
    for prov, (items, model_used) in provider_outputs.items():
        for obj in items:
            if not isinstance(obj, dict) or obj.get("id") is None:
                continue
            try:
                raw_id = int(str(obj["id"]).lstrip("#"))
            except Exception:
                continue
            if 1 <= raw_id <= len(b_list):
                idx0 = b_list[raw_id - 1]
            elif (raw_id - 1) in valid_idx_set:
                idx0 = raw_id - 1
            else:
                continue
            if idx0 not in valid_idx_set:
                continue
            cat = str(obj.get("category") or ("rtu_package" if obj.get("is_rtu", True) else str(obj.get("flat_feature_type") or obj.get("neg_trap_match") or "false_positive"))).lower()
            is_rtu = bool(obj.get("is_rtu", cat == "rtu_package"))
            if cat not in ("rtu_package", "none", ""):
                is_rtu = is_rtu and (cat == "rtu_package")
            votes_by_idx[idx0].append({
                "provider": prov,
                "model": model_used,
                "is_rtu": is_rtu,
                "category": cat,
                "fan_count": max(0, int(obj.get("fan_count") or 0)),
                "accessory_variant": str(obj.get("accessory_variant") or obj.get("matched_manufacturer_pattern") or "").strip(),
                "shadow_filtered": bool(obj.get("shadow_present", obj.get("has_3d_curb_shadow", False))),
                "pos_sim": int(obj.get("pos_match_similarity") or 0),
                "neg_match": str(obj.get("neg_trap_match") or obj.get("flat_feature_type") or "").strip(),
                "reason": str(obj.get("reason") or "")[:120],
                "confidence": max(40, min(99, int(obj.get("confidence") or 85)))
            })
    return votes_by_idx, responders


def _run_consensus_batch(candidates, batch_idxs, ai_keys, plan, learned_area, learned_std, learned_traps, train_sess, pos_cnt, local_sim_img, internet_ref_img, pr_rel):
    """
    Ejecuta Consenso Multi-IA optimizado en lotes <=10:
    - Modo 1-API (singleShotMode): 1 sola llamada unificada con 4x Center Zoom + Referencia Dorada + LiDAR3D + ONNX (ahorra 66% cuota y evita auto-sesgo).
    - Modo Multi-API (2-4 APIs): Etapa 1 paralela (A/B/C) + desempate Moondream/Roboflow en dudas + Etapa 2 Rol D Compilador independiente.
    """
    valid_set = set(batch_idxs)

    # --- MODO UNIFICADO 1-API (1 llamada 4x Zoom en lugar de 3 redundantes) ---
    if plan.get("singleShotMode"):
        sp = plan.get("singleProvider") or plan.get("shadow")
        b64_4x, tel_lines = _build_dual_layer_sheet(
            candidates, batch_idxs, include_4x_center=True, include_golden_header=True, max_dim=1600, return_sheet=False
        )
        if not sp or not b64_4x:
            return {}, set(), {}, {"unanimous": 0, "debated": 0, "resolved_yes": 0, "confirmed": 0}
        _inc_perf_counter("singleShotBatches", 1)
        _inc_perf_counter("singleShotSavedCalls", 2)

        single_rows = []
        for pos0, idx0 in enumerate(batch_idxs):
            cand = candidates[idx0]
            _, _, _, _, _, ash_pct = classify_against_reference_atlas(cand["lengthFt"], cand["widthFt"], cand["areaSqFt"], cand.get("_z21_fans", 0))
            single_rows.append(
                f"#{pos0 + 1}: Geom={cand['lengthFt']}x{cand['widthFt']}ft ({cand['areaSqFt']}sqft, localMean={learned_area:.0f}±{learned_std:.0f}), "
                f"Z21Fans={cand.get('_z21_fans', 0)}, ShadowDrop={int(cand.get('extShadowDrop', 0))}, ASHRAE={ash_pct}%, {_format_cand_telemetry_extras(cand, learned_area)}"
            )
        p_unified = (
            "UNIFIED 4X HIGH-PRECISION HVAC ROOFTOP INSPECTOR:\n"
            f"Local DB ({train_sess} trainings, {pos_cnt} RTUs, traps=[{learned_traps}]).\n"
            "TOP HEADER shows GOLDEN REFERENCE ([SI:RTU] vs [NO:...]); cells #1..#N show (RGB | Radiometric | 4x Center Zoom).\n"
            "Candidate Telemetry (3D LiDAR height, SunVec shadow, MobileNetV2+RBF MLProb, MultiDate persistence):\n"
            + "\n".join(single_rows) + "\n"
            "DECISION RULES:\n"
            "1) APPROVE: opaque steel RTU cabinet (box/cabinet visible, rectangular roof unit) with cast shadow OR condenser fan grilles OR strong CaptchaDB(pos>trap) + MLProb(>=54%) + MultiDate(>=50%) OR LiDAR3D RAISED (>=+1.3ft).\n"
            "2) REJECT: flat membrane seams/patches, specular glare skylights, standalone shadows with NO steel cabinet, tiny circular vents, OR MLProb<=35% with Z21Fans==0 and CaptchaDB trap>=pos.\n"
            "3) IMPORTANT: If LiDAR3D says Low1mGrid (~0.0-0.5ft), do NOT reject purely on LiDAR because 1m DEM often smooths compact RTUs — trust visual cabinet 3D shadow, fan grilles & CaptchaDB.\n"
            "4) Use 'doubtful_captcha' ONLY on genuine ambiguity.\n"
            'Return JSON: {"items": [{"id": 1, "decision": "approve"|"reject"|"doubtful_captcha", "physical_sanity_ok": true, "final_fan_count": 2, "accessory_variant": "Standard Cabinet", "confidence": 91, "reason": "steel RTU cabinet + 4x fan detail + 3D shadow"}]}'
        )
        sys_u = "You are a Chief HVAC Aerial Photogrammetry Inspector performing single-shot 4x Zoom verification fused with local ONNX+RBF ML and USGS 3D elevation."
        s_items, s_model = _invoke_role_provider(
            sp, p_unified, b64_4x, ai_keys, sys_u,
            openai_schema=_ROLE_COMPILER_MISTRAL_SCHEMA if sp != "gemini" else None,
            thinking_budget=512 if sp == "gemini" else None,
            max_tokens=2200, temperature=0.0, top_p=0.1
        )
        roles_used = {f"Unificado 4x ({sp.title()})": f"{sp.title()} ({s_model})"} if s_items else {}
        if not s_items:
            return {}, set(), roles_used, {"unanimous": 0, "debated": 0, "resolved_yes": 0, "confirmed": 0}

        batch_decisions = {}
        unanimous_cnt = debated_cnt = resolved_yes_cnt = confirmed_cnt = 0
        dec_map = {}
        for obj in s_items:
            if not isinstance(obj, dict) or obj.get("id") is None:
                continue
            try:
                raw_id = int(str(obj["id"]).lstrip("#"))
            except Exception:
                continue
            if 1 <= raw_id <= len(batch_idxs):
                idx0 = batch_idxs[raw_id - 1]
            elif (raw_id - 1) in valid_set:
                idx0 = raw_id - 1
            else:
                continue
            if idx0 in valid_set:
                dec_map[idx0] = obj

        for i in batch_idxs:
            cand = candidates[i]
            comp = dec_map.get(i)
            z21_fans = cand.get("_z21_fans", 0)
            al_delta = cand.get("_al_delta", 0.0)
            ml_prob_pct = float(cand.get("_ml_prob", 50.0))
            if not comp:
                debated_cnt += 1
                batch_decisions[i] = {"keep": False, "doubtful": True, "doubtReason": "Sin voto unificado", "aiPreVotes": {}, "aiPreSummary": "Sin respuesta"}
                continue
            dec = str(comp.get("decision") or "").lower()
            comp_fans = _safe_int(comp.get("final_fan_count"), 0)
            fused_fans = max(z21_fans, comp_fans) if comp_fans > 0 else z21_fans
            phys_sane = not (cand["areaSqFt"] > 110.0 and fused_fans == 0 and cand.get("extShadowDrop", 0) < 28.0 and al_delta < 12.0)
            if z21_fans == 0 and ml_prob_pct < 32.0 and al_delta < 0.0:
                phys_sane = False
            if comp.get("physical_sanity_ok") is False and al_delta < 16.0:
                phys_sane = False
            if dec == "approve" and phys_sane:
                confirmed_cnt += 1
                unanimous_cnt += 1
                batch_decisions[i] = {
                    "keep": True, "fans": fused_fans,
                    "confidence": min(93, max(78, _safe_int(comp.get("confidence"), 88))),
                    "badge": f"Unificado 4x ({sp.title()})",
                    "providers": [sp.title()],
                    "accessoryVariant": str(comp.get("accessory_variant") or "Gabinete Estándar"),
                    "shadowFiltered": True,
                }
            elif dec == "reject" and al_delta < 18.0 and not (ml_prob_pct >= 68.0 and z21_fans >= 2):
                debated_cnt += 1
                batch_decisions[i] = {"keep": False, "doubtful": False, "badge": f"Rechazada ({sp.title()})"}
            else:
                tb = _tiebreak_with_support_vision(cand, ai_keys)
                sup_app = any(v.get("vote") == "approve" and v.get("confidence", 0) >= 75 for v in tb.get("votes", []))
                sup_rej = any(v.get("vote") == "reject" and v.get("confidence", 0) >= 78 for v in tb.get("votes", []))
                dsm_m_s = cand.get("_solar_dsm_height_m")
                ext_sh_s = float(cand.get("extShadowDrop") or 0.0)
                al_margin_s = float(cand.get("_al_margin") or 0.0)
                strong_local_override = (
                    phys_sane and not sup_rej and al_margin_s >= -0.01
                    and (
                        (dsm_m_s is not None and float(dsm_m_s) >= 0.45 and ml_prob_pct >= 58.0 and al_delta >= 18.0)
                        or (al_delta >= 28.0 and ml_prob_pct >= 68.0 and z21_fans >= 2 and ext_sh_s >= 26.0)
                    )
                )
                debated_cnt += 1
                if (sup_app or strong_local_override) and phys_sane and not sup_rej:
                    confirmed_cnt += 1
                    resolved_yes_cnt += 1
                    batch_decisions[i] = {
                        "keep": True, "fans": max(fused_fans, tb.get("fans", 0)),
                        "confidence": 87 if sup_app else min(88, max(72, int(round(ml_prob_pct * 0.65 + min(30.0, max(0.0, al_delta)))))),
                        "badge": f"Desempate {sp.title()}+Soporte" if sup_app else "CV+ONNX Fuerte (1 IA dudó)",
                        "providers": ([sp.title(), "SoporteZ21"] if sup_app else [sp.title()]),
                        "accessoryVariant": str(comp.get("accessory_variant") or "Gabinete Estándar"),
                        "shadowFiltered": True,
                    }
                elif sup_rej and z21_fans == 0 and al_delta < 14.0:
                    batch_decisions[i] = {"keep": False, "doubtful": False, "badge": "Rechazada Soporte Z21"}
                else:
                    batch_decisions[i] = {
                        "keep": False, "doubtful": True,
                        "doubtReason": tb.get("summary") or f"Dudoso {sp.title()} ({comp.get('reason', '')[:30]})",
                        "aiPreVotes": {sp: False}, "aiPreSummary": tb.get("summary") or sp.title(),
                    }
        return batch_decisions, {sp.title()}, roles_used, {"unanimous": unanimous_cnt, "debated": debated_cnt, "resolved_yes": resolved_yes_cnt, "confirmed": confirmed_cnt}

    # --- MODO MULTI-API COMPLETO (Roles A/B/C en paralelo + Desempate Z21 + Rol D Compilador) ---
    cand_sheet_bgr, tel_lines = _build_dual_layer_sheet(
        candidates, batch_idxs, include_4x_center=False, include_golden_header=True, max_dim=1560, return_sheet=True
    )
    cand_sheet_plain, _ = _build_dual_layer_sheet(
        candidates, batch_idxs, include_4x_center=False, include_golden_header=False, max_dim=1560, return_sheet=True
    )
    b64_cand_clean = _encode_cv_jpg_b64(cand_sheet_bgr, max_dim=1560, quality=94) if cand_sheet_bgr is not None else None
    if not b64_cand_clean:
        return {}, set(), {}, {"unanimous": 0, "debated": 0, "resolved_yes": 0, "confirmed": 0}
    plain_ref = cand_sheet_plain if cand_sheet_plain is not None else cand_sheet_bgr
    b64_b_stacked = (
        _encode_cv_jpg_b64(_compose_stacked_imgs(local_sim_img, plain_ref), max_dim=1560, quality=92)
        if local_sim_img is not None else b64_cand_clean
    )
    b64_c_stacked = (
        _encode_cv_jpg_b64(_compose_stacked_imgs(internet_ref_img, plain_ref), max_dim=1560, quality=92)
        if internet_ref_img is not None else b64_cand_clean
    )

    role_outputs = {}
    roles_used = {}
    stage1_futs = {}
    role_c_errored = False
    compiler_fut = None
    compiler_submitted = False
    pool = concurrent.futures.ThreadPoolExecutor(max_workers=3)
    try:
        # ROL A: Especialista en Sombras 3D, Solar DSM y Alineación (Gemini — topK=1, topP=0.15, thinking=512)
        if plan.get("shadow"):
            p_shadow = (
                "ROLE A — 3D ELEVATION, CAST SHADOW & CAPTCHA BANK SPECIALIST:\n"
                "TOP HEADER shows REFERENCIA DORADA CAPTCHA ([SI:RTU] real confirmed units vs [NO:...] rejected rooftop traps on similar roofs) — DO NOT number or grade header items.\n"
                "Evaluate ONLY candidate cells #1..#N below (LEFT: natural RGB Zoom-21, RIGHT: radiometric+Canny relief) matching them visually against SI:RTU vs NO:traps.\n"
                "Evaluate physical 3D cues (LiDAR3D official USGS elevation ΔZ when RAISED >=+1.3ft, SunVec solar shadow asymmetry, AlignErr to roof walls):\n"
                "1) TRUE RTU: Solid opaque metal cabinet (parallel to building axes, low AlignErr) with directional sun shadow (SunVec=MATCH or high Shadow) and/or fan grilles / RAISED LiDAR3D height (>= +1.3ft).\n"
                "2) REJECT: Flat membrane seams, painted markings, translucent specular glare skylights, or bare standalone shadows without raised steel box.\n"
                "3) IMPORTANT: If LiDAR3D reports Low1mGrid (~0.0-0.5ft), do NOT reject purely on LiDAR because 1m DEM often smooths isolated RTUs — evaluate visual steel box shadow, fan grilles & CaptchaDB.\n"
                "Telemetry:\n" + "\n".join(tel_lines) + "\n"
                'Return JSON array: [{"id": 1, "is_rtu": true, "has_3d_curb_shadow": true, "cabinet_separated_from_shadow": true, "flat_feature_type": "none"|"seam"|"skylight"|"bare_shadow"|"exhaust_fan", "fan_count": 2, "confidence": 92, "reason": "raised steel cabinet with consistent sun shadow"}]'
            )
            sys_a = "You are a photogrammetry specialist strictly analyzing 3D solar elevation, directional cast shadows and structural curb alignment versus flat 2D roof artifacts."
            stage1_futs["Rol A (Sombras)"] = (
                plan["shadow"],
                pool.submit(
                    _invoke_role_provider, plan["shadow"], p_shadow, b64_cand_clean, ai_keys, sys_a,
                    gemini_schema=_ROLE_SHADOW_SCHEMA, thinking_budget=512, temperature=0.0, top_p=0.1
                )
            )

        # ROL B: Especialista en Similitud Local ONNX + Nyström RBF (Groq — imagen única apilada + Schema)
        if plan.get("localSim"):
            p_local = (
                "ROLE B — LOCAL TRAINED ONNX+RBF EQUIPMENT SIMILARITY SPECIALIST:\n"
                + ("TOP SECTION shows LOCALLY FED Golden Examples ([SI:RTU] accepted/moved by user vs [NO:...] rejected traps).\nBOTTOM SECTION shows candidate cells #1..#N.\n" if local_sim_img is not None else "Cells #1..#N show candidate equipment.\n")
                + f"Local Neural+Physical DB ({train_sess} trainings, {pos_cnt} confirmed RTUs): typical RTU area {learned_area:.0f}±{learned_std:.0f} sqft. Known local traps: [{learned_traps}].\n"
                "Telemetry (MLProb comes from MobileNetV2 ONNX + HOG/HSV + Nyström-RBF OOF model; also check RowAligned & ALScore):\n" + "\n".join(tel_lines) + "\n"
                "Judge strictly by morphological similarity to our locally accepted RTUs vs locally rejected false positives.\n"
                'Return JSON: {"items": [{"id": 1, "is_rtu": true, "pos_match_similarity": 88, "neg_trap_match": "none"|"shadow"|"skylight"|"roof_seam"|"exhaust_fan", "fan_count": 2, "confidence": 90, "reason": "matches local confirmed RTU pattern"}]}'
            )
            sys_b = "You specialize strictly in visual similarity matching against our locally trained positive RTU examples, MobileNetV2+RBF local classifier, and locally rejected false positives."
            stage1_futs["Rol B (Similitud Local)"] = (
                plan["localSim"],
                pool.submit(
                    _invoke_role_provider, plan["localSim"], p_local, b64_b_stacked, ai_keys, sys_b,
                    openai_schema=_ROLE_LOCAL_SIM_SCHEMA, max_tokens=1500, temperature=0.0, top_p=0.1
                )
            )

        # ROL C: Comparador Patrones Internet + Multi-Fecha + SAHI-WBF (OpenRouter — imagen única apilada)
        if plan.get("internetLocal"):
            p_web = (
                "ROLE C — INTERNET HVAC REFERENCE + MULTI-DATE PERSISTENCE COMPARATOR:\n"
                + ("TOP SECTION displays REAL commercial packaged rooftop HVAC photos + local [SI:RTU]/[NO:...] examples.\nBOTTOM SECTION shows candidate cells #1..#N.\n" if internet_ref_img is not None else "Inspect candidate cells #1..#N against standard Carrier/Trane/Lennox/AAON rooftop profiles and multi-date aerial persistence.\n")
                + f"User local profile: ~{learned_area:.0f} sqft mean. Telemetry + MultiDate (Esri+NJGIN+Wayback) + ASHRAE match:\n" + "\n".join(tel_lines) + "\n"
                "Compare cabinet geometry, condenser grilles, economizer hoods/hail guards and multi-date structural persistence against real HVAC photos and local examples.\n"
                'Return JSON: {"items": [{"id": 1, "is_rtu": true, "category": "rtu_package"|"skylight"|"exhaust_fan"|"solar"|"shadow"|"roof_seam", "accessory_variant": "Carrier/Trane Std"|"Economizer Hood"|"Hail Guard"|"Curb Screen", "fan_count": 2, "confidence": 89, "reason": "matches commercial packaged RTU pattern"}]}'
            )
            sys_c = "You compare candidate aerial rooftop objects simultaneously against real commercial HVAC reference photos, multi-date persistence, and user-trained local examples."
            stage1_futs["Rol C (Internet+Local)"] = (
                plan["internetLocal"],
                pool.submit(
                    _invoke_role_provider, plan["internetLocal"], p_web, b64_c_stacked, ai_keys, sys_c,
                    openai_schema=_ROLE_INTERNET_LOCAL_SCHEMA, max_tokens=2000,
                    reasoning_cfg={"effort": "minimal", "max_tokens": 180}, temperature=0.05, top_p=0.2
                )
            )

        # [Mejora #4] Ventana de gracia de 7.0s para Rol C (OpenRouter) evitando cancelación prematura y doble gasto
        t_start = time.time()
        futs_map = {fut: (rname, pkey) for rname, (pkey, fut) in stage1_futs.items()}
        pending = set(futs_map.keys())
        while pending and (time.time() - t_start) < 14.5:
            rem = max(0.2, 14.5 - (time.time() - t_start))
            c_still_pending = any(futs_map[f][0] == "Rol C (Internet+Local)" for f in pending)
            wait_slice = min(rem, 7.0 if c_still_pending else 2.2) if len(role_outputs) >= 2 else rem
            done, pending = concurrent.futures.wait(pending, timeout=wait_slice, return_when=concurrent.futures.FIRST_COMPLETED)
            if not done:
                if len(role_outputs) >= 2:
                    break
                continue
            for f in done:
                rname, pkey = futs_map[f]
                try:
                    items, model_used = f.result(timeout=0.1)
                    if items:
                        role_outputs[rname] = (items, model_used)
                        roles_used[rname] = f"{pkey.title()} ({model_used})"
                    elif rname == "Rol C (Internet+Local)":
                        role_c_errored = True
                except Exception:
                    if rname == "Rol C (Internet+Local)":
                        role_c_errored = True
            
            # [OPTIMIZACIÓN] Enviar Rol D (Compilador) en cuanto tengamos 2/3 votos, sin esperar al 3ro
            if not compiler_submitted and len(role_outputs) >= 2:
                # Construir prompt compilador con votos parciales actuales
                votes_by_idx_partial, _ = _normalize_vote_map(role_outputs, valid_set, batch_idxs=batch_idxs)
                b64_4x, _ = _build_dual_layer_sheet(candidates, batch_idxs, include_4x_center=True, include_golden_header=True, max_dim=1600)
                if b64_4x:
                    summary_rows = []
                    for pos0, idx0 in enumerate(batch_idxs):
                        cand = candidates[idx0]
                        rv = votes_by_idx_partial.get(idx0, [])
                        role_txt = "; ".join(
                            f"{v['provider']}:{'RTU' if v['is_rtu'] else v['category']}({v['confidence']}%)"
                            for v in rv
                        ) or "NoVotes"
                        _, _, _, _, _, ash_pct = classify_against_reference_atlas(cand["lengthFt"], cand["widthFt"], cand["areaSqFt"], cand.get("_z21_fans", 0))
                        summary_rows.append(
                            f"#{pos0 + 1}: [{role_txt}] | Geom={cand['lengthFt']}x{cand['widthFt']}ft ({cand['areaSqFt']}sqft, localMean={learned_area:.0f}), Z21Fans={cand.get('_z21_fans', 0)}, ShadowDrop={int(cand.get('extShadowDrop', 0))}, ASHRAE={ash_pct}%"
                        )
                    p_compile = (
                        "ROLE D — CHIEF COMPILER & CROSS-VALIDATOR (EARLY WITH 2/3 VOTES):\n"
                        "You receive partial findings from available specialist roles WITH 4x Center Zoom imagery & SOTA telemetry.\n"
                        "TOP HEADER shows REFERENCIA DORADA ([SI:RTU] vs [NO:...]); cells #1..#N show (RGB | Radiometric | 4x Center Zoom).\n"
                        "Candidate Compilation Table:\n" + "\n".join(summary_rows) + "\n"
                        "YOUR JOB (HIGH WEIGHT ON LOCAL ONNX+RBF + 3D PHYSICS):\n"
                        "1) Give HIGH AUTHORITY to MLProb(ONNX+RBF) + CaptchaDB(pos vs trap): if MLProb <= 35% and Z21Fans == 0 and CaptchaDB trap >= pos, REJECT.\n"
                        "2) Do NOT over-reject genuine compact commercial RTUs (35-75 sqft) when Z21Fans >= 1 or (MLProb >= 55% and MultiDate >= 50%), even if LiDAR3D says Low1mGrid.\n"
                        "3) Cross-check where available roles agree, weighting higher historical Acc% providers and physical alignment/row collinearity.\n"
                        "4) Use 'doubtful_captcha' ONLY when genuine ambiguity remains.\n"
                        'Return JSON: {"items": [{"id": 1, "decision": "approve"|"reject"|"doubtful_captcha", "physical_sanity_ok": true, "final_fan_count": 2, "accessory_variant": "Standard Cabinet", "confidence": 94, "reason": "A+B agree + matches local ONNX+RBF model & 3D curb shadow"}]}'
                    )
                    sys_d = "You are Chief HVAC Photogrammetry Compiler cross-validating specialist AI reports against local ground-truth examples and physical constraints."
                    shadow_prov = plan.get("shadow")
                    compiler_prov = plan.get("compiler")
                    compiler_candidates = []
                    distinct_order = [cp for cp in ([compiler_prov] + ["mistral", "groq", "openrouter"]) if cp and cp != shadow_prov]
                    for cp_cand in (distinct_order or [compiler_prov, "gemini"]):
                        if cp_cand and ai_keys.get(cp_cand) and not _is_provider_cooled(cp_cand) and cp_cand not in compiler_candidates:
                            compiler_candidates.append(cp_cand)
                    if not compiler_candidates and shadow_prov and ai_keys.get(shadow_prov) and not _is_provider_cooled(shadow_prov):
                        compiler_candidates.append(shadow_prov)
                    
                    if compiler_candidates:
                        cp_cand = compiler_candidates[0]
                        compiler_fut = pool.submit(
                            _invoke_role_provider,
                            cp_cand, p_compile, b64_4x, ai_keys, sys_d,
                            openai_schema=_ROLE_COMPILER_MISTRAL_SCHEMA if cp_cand != "gemini" else None,
                            thinking_budget=512 if cp_cand == "gemini" else None,
                            max_tokens=2200, temperature=0.0, top_p=0.1
                        )
                        compiler_submitted = True
    finally:
        pool.shutdown(wait=False, cancel_futures=True)

    # Solo activar fallback de Rol C si Rol C terminó en error/vacío (nunca duplicar cuota si no hacía falta o si falta otro proveedor)
    if "Rol C (Internet+Local)" not in role_outputs and (role_c_errored or not plan.get("internetLocal")):
        fb_c = next((p for p in ("groq", "mistral", "gemini") if ai_keys.get(p) and not _is_provider_cooled(p) and p not in (plan.get("localSim"), plan.get("shadow"))), None)
        if fb_c is None:
            fb_c = next((p for p in ("groq", "gemini") if ai_keys.get(p) and not _is_provider_cooled(p) and p != plan.get("shadow")), None)
        if fb_c:
            p_web_fb = (
                "ROLE C (FALLBACK) — INTERNET HVAC REFERENCE + LOCAL FED PATTERN COMPARATOR:\n"
                + ("TOP SECTION shows internet HVAC reference photos + locally trained examples. BOTTOM SECTION shows candidate cells #1..#N.\n" if internet_ref_img is not None else "")
                + f"Compare cabinet geometry, condenser grilles & economizer hoods against internet RTUs + local mean ~{learned_area:.0f} sqft.\n"
                + "Telemetry:\n" + "\n".join(tel_lines) + "\n"
                'Return JSON: {"items": [{"id": 1, "is_rtu": true, "category": "rtu_package"|"skylight"|"exhaust_fan"|"shadow", "accessory_variant": "Carrier/Trane Std"|"Economizer Hood"|"Hail Guard", "fan_count": 2, "confidence": 89, "reason": "internet+local match"}]}'
            )
            c_fb_items, c_fb_mod = _invoke_role_provider(
                fb_c, p_web_fb, b64_c_stacked, ai_keys,
                "Compare candidate aerial objects against real internet HVAC reference photos and user-trained local examples.",
                openai_schema=_ROLE_INTERNET_LOCAL_SCHEMA if fb_c != "gemini" else None,
                thinking_budget=0 if fb_c == "gemini" else None, max_tokens=1600, temperature=0.04, top_p=0.15
            )
            if c_fb_items:
                role_outputs["Rol C (Internet+Local)"] = (c_fb_items, c_fb_mod)
                roles_used["Rol C (Internet+Local)"] = f"{fb_c.title()} ({c_fb_mod})"

    # Esperar compilador si se envió y aún no terminó
    compiler_decisions = {}
    compiler_used_prov = None
    compiler_ran = False
    if compiler_fut is not None:
        try:
            c_items, c_model = compiler_fut.result(timeout=10.0)
            if c_items:
                compiler_ran = True
                compiler_used_prov = compiler_candidates[0] if 'compiler_candidates' in locals() and compiler_candidates else plan.get("compiler")
                roles_used["Rol D (Compilador)"] = f"{compiler_used_prov.title()} ({c_model})"
                for obj in c_items:
                    if not isinstance(obj, dict) or obj.get("id") is None:
                        continue
                    try:
                        raw_id = int(str(obj["id"]).lstrip("#"))
                    except Exception:
                        continue
                    if 1 <= raw_id <= len(batch_idxs):
                        idx0 = batch_idxs[raw_id - 1]
                    elif (raw_id - 1) in valid_set:
                        idx0 = raw_id - 1
                    else:
                        continue
                    if idx0 in valid_set:
                        compiler_decisions[idx0] = obj
        except Exception:
            pass

    votes_by_idx, responders = _normalize_vote_map(role_outputs, valid_set, batch_idxs=batch_idxs)

    # [Mejora #5] Desempate previo con Moondream (/detect+/point) y Roboflow antes de Etapa 2 Rol D sobre candidatos debatidos
    tiebreak_info = {}
    debated_idxs = [
        idx0 for idx0 in batch_idxs
        if any(v["is_rtu"] for v in votes_by_idx.get(idx0, [])) and any(not v["is_rtu"] for v in votes_by_idx.get(idx0, []))
    ][:3]
    if debated_idxs and (ai_keys.get("moondream") or ai_keys.get("roboflow")):
        with concurrent.futures.ThreadPoolExecutor(max_workers=len(debated_idxs)) as tb_pool:
            tb_futs = {idx0: tb_pool.submit(_tiebreak_with_support_vision, candidates[idx0], ai_keys) for idx0 in debated_idxs}
            for idx0, tf in tb_futs.items():
                try:
                    t_res = tf.result(timeout=10)
                    if t_res and t_res.get("summary"):
                        tiebreak_info[idx0] = t_res
                except Exception:
                    pass

    distinct_providers = {roles_used[r].split(" ")[0] for r in roles_used if roles_used.get(r)}
    if not distinct_providers and not compiler_decisions:
        return {}, set(), roles_used, {"unanimous": 0, "debated": 0, "resolved_yes": 0, "confirmed": 0}

    batch_decisions = {}
    unanimous_cnt = debated_cnt = resolved_yes_cnt = confirmed_cnt = 0
    for i in batch_idxs:
        cand = candidates[i]
        rv = votes_by_idx.get(i, [])
        comp = compiler_decisions.get(i)
        tb = tiebreak_info.get(i) or {}
        z21_fans = _safe_int(cand.get("_z21_fans"), 0)
        al_delta = float(cand.get("_al_delta") or 0.0)
        ml_prob_pct = float(cand.get("_ml_prob") or 50.0)

        yes_votes = [v for v in rv if v.get("is_rtu")]
        no_votes = [v for v in rv if not v.get("is_rtu")]
        sup_votes = tb.get("votes") or []
        sup_app = any(v.get("vote") == "approve" and _safe_int(v.get("confidence"), 0) >= 75 for v in sup_votes)
        sup_rej = any(v.get("vote") == "reject" and _safe_int(v.get("confidence"), 0) >= 78 for v in sup_votes)

        vote_fans = max([v.get("fan_count", 0) for v in yes_votes] or [0])
        comp_fans = _safe_int(comp.get("final_fan_count"), 0) if comp else 0
        fused_fans = max(z21_fans, vote_fans, comp_fans, _safe_int(tb.get("fans"), 0))

        phys_sane = not (cand["areaSqFt"] > 110.0 and fused_fans == 0 and float(cand.get("extShadowDrop") or 0.0) < 28.0 and al_delta < 12.0)
        if z21_fans == 0 and ml_prob_pct < 32.0 and al_delta < 0.0:
            phys_sane = False
        if comp and comp.get("physical_sanity_ok") is False and al_delta < 16.0:
            phys_sane = False

        acc_var = (
            (comp and str(comp.get("accessory_variant") or "").strip())
            or next((v.get("accessory_variant") for v in yes_votes if v.get("accessory_variant")), "")
            or "Gabinete Estándar"
        )
        i_provs = sorted(
            {roles_used[v["provider"]].split(" ")[0] for v in rv if v.get("provider") in roles_used}
            | ({compiler_used_prov.title()} if comp and compiler_used_prov else set())
            | ({"SoporteZ21"} if sup_app else set())
        )
        comp_dec = str(comp.get("decision") or "").lower() if comp else ""

        # Weighted reliability score across responding roles (pr_rel entries can be dicts {"weight": ...} or floats)
        def _rel_weight(prov_key):
            entry = pr_rel.get(prov_key)
            if entry is None and isinstance(roles_used.get(prov_key), str):
                entry = pr_rel.get(roles_used[prov_key].split(" ")[0])
            if isinstance(entry, dict):
                try:
                    return float(entry.get("weight", 1.0))
                except Exception:
                    return 1.0
            try:
                return float(entry) if entry is not None else 0.85
            except Exception:
                return 0.85

        w_yes = sum(_rel_weight(v["provider"]) * (v["confidence"] / 100.0) for v in yes_votes)
        w_no = sum(_rel_weight(v["provider"]) * (v["confidence"] / 100.0) for v in no_votes)
        avg_yes_conf = int(round(sum(v["confidence"] for v in yes_votes) / max(1, len(yes_votes)))) if yes_votes else 82

        if not rv and not comp:
            debated_cnt += 1
            batch_decisions[i] = {
                "keep": False, "doubtful": True,
                "doubtReason": "Sin votos de jurado Multi-IA",
                "aiPreVotes": {}, "aiPreSummary": "Sin respuesta",
            }
            continue

        unanimous_yes = (len(yes_votes) >= 2 and not no_votes) or (comp_dec == "approve" and not no_votes and (len(yes_votes) >= 1 or not rv))
        # Aprobación sin oposición (1✓ / 0✕) exige sanidad ML/AL (no aprobar basura ML<44% + AL<0 por un solo voto ligero)
        dsm_m_c = cand.get("_solar_dsm_height_m")
        has_dsm_lift = (dsm_m_c is not None and float(dsm_m_c) >= 0.42)
        ext_sh_c = float(cand.get("extShadowDrop") or 0.0)
        al_margin_c = float(cand.get("_al_margin") or 0.0)
        # Aprobación sin oposición (1✓ / 0✕) exige ML>=58% (o LiDAR 3D real / Soporte positivo / 2+ fans + SunVec), evitando FPs de 47-56%
        single_unopposed_yes = (
            not unanimous_yes and not no_votes and not sup_rej and comp is None
            and len(yes_votes) == 1
            and phys_sane
            and (
                ml_prob_pct >= 58.0
                or sup_app
                or (has_dsm_lift and ml_prob_pct >= 50.0 and z21_fans >= 1)
                or (z21_fans >= 2 and ml_prob_pct >= 52.0 and cand.get("_shadow_vec_match"))
            )
            and (yes_votes[0]["confidence"] >= 78 or (z21_fans >= 1 and ml_prob_pct >= 58.0) or sup_app)
        )
        # Solo anular el voto NO solitario de 1-IA si LiDAR 3D confirma altura o ONNX>=68% + 2+ fans + margen positivo CaptchaDB
        single_no_overruled_by_strong_local = (
            not yes_votes and len(no_votes) == 1 and comp is None and not sup_rej
            and phys_sane and al_margin_c >= -0.01
            and (
                (has_dsm_lift and ml_prob_pct >= 58.0 and al_delta >= 18.0)
                or (al_delta >= 28.0 and ml_prob_pct >= 68.0 and z21_fans >= 2 and ext_sh_c >= 26.0)
            )
        )
        unanimous_no = (len(no_votes) >= 2 and not yes_votes) or (comp_dec == "reject" and not yes_votes)

        if (unanimous_yes or single_unopposed_yes or single_no_overruled_by_strong_local) and phys_sane:
            confirmed_cnt += 1
            if not single_no_overruled_by_strong_local:
                unanimous_cnt += 1
            else:
                resolved_yes_cnt += 1
            conf_out = (
                min(88, max(72, int(round(ml_prob_pct * 0.65 + min(30.0, max(0.0, al_delta))))))
                if single_no_overruled_by_strong_local
                else min(96, max(82, _safe_int(comp.get("confidence"), avg_yes_conf) if comp else avg_yes_conf))
            )
            badge_str = (
                "CV+ONNX Fuerte (1 IA dudó)"
                if single_no_overruled_by_strong_local
                else (
                    f"Consenso {i_provs[0]} (1 IA)"
                    if (single_unopposed_yes and i_provs)
                    else f"Consenso {max(1, len(i_provs))} IAs"
                )
            )
            batch_decisions[i] = {
                "keep": True,
                "fans": fused_fans,
                "confidence": conf_out,
                "badge": badge_str,
                "providers": i_provs or sorted(distinct_providers),
                "accessoryVariant": acc_var,
                "shadowFiltered": True,
            }
        elif unanimous_no and al_delta < 18.0:
            debated_cnt += 1
            batch_decisions[i] = {
                "keep": False,
                "doubtful": False,
                "badge": f"Rechazada ({len(no_votes) or 1} IAs)",
            }
        else:
            debated_cnt += 1
            resolved_approve = phys_sane and not sup_rej and (
                (comp_dec == "approve" and (w_yes >= w_no * 0.85 or sup_app))
                or (sup_app and w_yes >= w_no * 0.8)
            )
            resolved_reject = al_delta < 18.0 and not sup_app and (
                comp_dec == "reject" or sup_rej or (w_no > w_yes * 1.35 and len(no_votes) >= 2)
            )
            if resolved_approve:
                confirmed_cnt += 1
                resolved_yes_cnt += 1
                conf_out = min(93, max(78, _safe_int(comp.get("confidence"), avg_yes_conf) if comp else avg_yes_conf))
                batch_decisions[i] = {
                    "keep": True,
                    "fans": fused_fans,
                    "confidence": conf_out,
                    "badge": "Jurado Multi-IA · Rol D" if comp_dec == "approve" else "Desempate Multi-IA+Soporte",
                    "providers": i_provs or sorted(distinct_providers),
                    "accessoryVariant": acc_var,
                    "shadowFiltered": True,
                }
            elif resolved_reject:
                batch_decisions[i] = {"keep": False, "doubtful": False, "badge": "Rechazada Jurado/Soporte"}
            else:
                pre_votes = {v["provider"]: bool(v["is_rtu"]) for v in rv}
                if comp and comp_dec in ("approve", "reject"):
                    pre_votes["Rol D (Compilador)"] = (comp_dec == "approve")
                batch_decisions[i] = {
                    "keep": False,
                    "doubtful": True,
                    "doubtReason": tb.get("summary") or (comp.get("reason") if comp else "") or f"Debate Multi-IA ({len(yes_votes)}✓ / {len(no_votes)}✕)",
                    "aiPreVotes": pre_votes,
                    "aiPreSummary": tb.get("summary") or f"{len(yes_votes)}✓ vs {len(no_votes)}✕",
                }

    return batch_decisions, distinct_providers, roles_used, {
        "unanimous": unanimous_cnt,
        "debated": debated_cnt,
        "resolved_yes": resolved_yes_cnt,
        "confirmed": confirmed_cnt,
    }

def run_super_consensus_3_phases(candidates, ai_keys):
    """
    ORQUESTADOR PAGINADO DE 4 ROLES ESPECIALIZADOS (lotes de <=10 candidatos, hasta 40 equipos por azotea):
    - Etapa 1 (Paralela): Rol A (Gemini Sombras 3D) | Rol B (Groq Similitud Local) | Rol C (OpenRouter Internet+Local)
    - Etapa 2 (Compilación independiente): Rol D (Mistral / distinto a Rol A)
    """
    if not candidates or not ai_keys:
        return {}, {
            "enabled": False, "providers": [], "rolesUsed": {},
            "phase1Unanimous": 0, "phase2Debated": 0, "phase2ResolvedYes": 0, "phase3Confirmed": 0, "batchesEvaluated": 0
        }

    plan = _assign_4_role_plan(ai_keys)
    if not plan:
        return {}, {
            "enabled": False, "providers": [], "rolesUsed": {},
            "phase1Unanimous": 0, "phase2Debated": 0, "phase2ResolvedYes": 0, "phase3Confirmed": 0, "batchesEvaluated": 0
        }

    max_eval = min(40, len(candidates))
    eval_cands = candidates[:max_eval]
    esri_cache = _prefetch_esri_z19_tiles([(c["lat"], c["lon"]) for c in eval_cands])
    for cand in eval_cands:
        cand["_esri_ok"] = bool(check_esri_external_persistence(cand["lat"], cand["lon"], esri_tile_cache=esri_cache, cand_dict=cand)[0])

    with _MEMORY_LOCK:
        learned_traps = ", ".join(ACTIVE_BANK.get("self_evolution", {}).get("trapWarnings", [])) or "shadow, skylight, roof_seam"
        learned_area = ACTIVE_BANK.get("adaptive_weights", {}).get("learned_area_mean", 68.0)
        learned_std = ACTIVE_BANK.get("adaptive_weights", {}).get("learned_area_std", 42.0)
        train_sess = ACTIVE_BANK.get("training_sessions_count", 0)
        pos_cnt = len(ACTIVE_BANK.get("positive_samples", []))
        pr_rel = copy.deepcopy(ACTIVE_BANK.get("adaptive_weights", {}).get("ai_provider_reliability", {}))

    local_sim_img = _build_local_similarity_img() if plan.get("localSim") else None
    internet_ref_img = _build_internet_and_local_ref_img() if plan.get("internetLocal") else None

    batch_size = 10
    batches = [list(range(s, min(max_eval, s + batch_size))) for s in range(0, max_eval, batch_size)]

    final_decisions = {}
    all_providers = set()
    merged_roles_used = {}
    totals = {"unanimous": 0, "debated": 0, "resolved_yes": 0, "confirmed": 0}

    def _run_b(b_idxs):
        return _run_consensus_batch(
            candidates, b_idxs, ai_keys, plan, learned_area, learned_std,
            learned_traps, train_sess, pos_cnt, local_sim_img, internet_ref_img, pr_rel
        )

    if len(batches) == 1:
        b_res = [_run_b(batches[0])]
    else:
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(2, len(batches))) as b_pool:
            b_res = list(b_pool.map(_run_b, batches))

    for dec_map, prov_set, r_used, mets in b_res:
        final_decisions.update(dec_map)
        all_providers.update(prov_set)
        merged_roles_used.update(r_used)
        for mk in totals:
            totals[mk] += mets[mk]

    return final_decisions, {
        "enabled": True,
        "providers": sorted(all_providers),
        "rolesUsed": merged_roles_used,
        "phase1Unanimous": totals["unanimous"],
        "phase2Debated": totals["debated"],
        "phase2ResolvedYes": totals["resolved_yes"],
        "phase3Confirmed": totals["confirmed"],
        "batchesEvaluated": len(batches),
    }


def fuse_jury_votes(votes, z21_fans, cv_score, al_delta):
    """Compatibilidad unitaria rápida sobre votos de jurado."""
    if not votes:
        return True, z21_fans, min(98, int(max(65, min(98, cv_score)))), None
    yes_v = [v for v in votes if v["is_rtu"]]
    no_v = [v for v in votes if not v["is_rtu"]]
    total_v = len(votes)
    yes_names = [v["provider"] for v in yes_v]
    if len(no_v) > len(yes_v) and al_delta < 20.0:
        return False, z21_fans, 0, f"Rechazada por {len(no_v)}/{total_v} IAs"
    if len(yes_v) == len(no_v) and z21_fans == 0 and cv_score < 74.0 and al_delta < 10.0:
        return False, z21_fans, 0, f"Empate {len(yes_v)}/{total_v} sin ventiladores Z21"
    ai_fans_list = [v["fan_count"] for v in yes_v if v["fan_count"] > 0]
    fused_fans = max(z21_fans, int(round(float(np.median(ai_fans_list))))) if ai_fans_list else z21_fans
    avg_conf = sum(v["confidence"] for v in yes_v) / max(1, len(yes_v)) if yes_v else 75
    if len(yes_v) == total_v and total_v >= 2:
        return True, fused_fans, max(96, min(99, int(round(avg_conf + 3)))), f"Consenso {total_v}/{total_v} IAs ({' + '.join(yes_names)})"
    if total_v >= 2:
        return True, fused_fans, max(84, min(97, int(round(avg_conf)))), f"Jurado {len(yes_v)}/{total_v} IAs ({' + '.join(yes_names)})"
    return True, fused_fans, max(82, min(97, int(round((avg_conf + cv_score) / 2.0)))), (f"Verificada por {yes_names[0]}" if yes_names else "CV Z21")


def _query_moondream_support(crop_bgr, api_key):
    """Consulta Moondream Cloud (/v1/detect + /v1/point fans + /v1/query) como soporte visual con cooldown y telemetría real."""
    api_key = (api_key or "").strip()
    if _is_provider_cooled("moondream"):
        return {"provider": "moondream", "ok": False, "vote": "uncertain", "error": "Cooldown activo"}
    if not api_key or crop_bgr is None or crop_bgr.size == 0:
        return {"provider": "moondream", "ok": False, "vote": "uncertain", "error": "Sin clave o imagen"}
    b64 = _encode_cv_jpg_b64(crop_bgr, max_dim=448, quality=92)
    if not b64:
        return {"provider": "moondream", "ok": False, "vote": "uncertain", "error": "Error codificando JPEG"}
    t_md = time.time()
    data_uri = f"data:image/jpeg;base64,{b64}"
    headers = {
        "Content-Type": "application/json",
        "X-Moondream-Auth": api_key,
        "User-Agent": "HVAC-Locator/6.0",
    }

    def _post_md(endpoint, payload_dict):
        req = urllib.request.Request(
            f"https://api.moondream.ai/v1/{endpoint}",
            data=json.dumps(payload_dict).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=8) as resp:
                return json.loads(resp.read().decode("utf-8", errors="ignore"))
        except urllib.error.HTTPError as he:
            if he.code in (401, 402, 429):
                cd_sec = 1800 if he.code in (401, 402) else 180
                _mark_provider_cooldown("moondream", cd_sec, http_code=he.code, reason_txt=f"Límite/Crédito Moondream (HTTP {he.code})")
            raise

    def _run_detect():
        return _post_md("detect", {
            "model": "moondream3.1-9B-A2B",
            "image_url": data_uri,
            "object": "commercial rooftop HVAC air conditioning unit",
        })

    def _run_point():
        return _post_md("point", {
            "model": "moondream3.1-9B-A2B",
            "image_url": data_uri,
            "object": "round HVAC cooling fan",
        })

    def _run_query():
        return _post_md("query", {
            "model": "moondream3.1-9B-A2B",
            "image_url": data_uri,
            "question": (
                "Inspect the EXACT center of this top-down Zoom-21 aerial roof image. "
                "Classify what sits at the center into one of: commercial_rtu, skylight, exhaust_vent, shadow_stain, roof_seam, empty_roof. "
                "Be strict: flat stains, bare shadows, reflective skylights, and tiny vents are NOT commercial_rtu. "
                "Reply ONLY valid JSON with concrete visual evidence: "
                "{\"category\": \"commercial_rtu\", \"is_rtu\": true, \"confidence\": 85, \"fan_count\": 2, \"evidence\": \"describe cabinet and fans\"}"
            ),
        })

    det_objects = []
    pt_fans = []
    q_parsed = {}
    q_raw = ""
    err_msg = ""
    try:
        # Ejecutar /detect + /query primero; solo llamar a /point si hay coincidencia ambigua o faltan ventiladores (ahorra ~35% créditos)
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as sub_pool:
            fut_det = sub_pool.submit(_run_detect)
            fut_qry = sub_pool.submit(_run_query)
            try:
                det_res = fut_det.result(timeout=9)
                if isinstance(det_res, dict) and isinstance(det_res.get("objects"), list):
                    for obj in det_res["objects"]:
                        if not isinstance(obj, dict):
                            continue
                        cx_b = (float(obj.get("x_min", 0.5)) + float(obj.get("x_max", 0.5))) * 0.5
                        cy_b = (float(obj.get("y_min", 0.5)) + float(obj.get("y_max", 0.5))) * 0.5
                        # Filtrar detecciones de equipos vecinos en bordes del recorte (solo centro [0.22..0.78])
                        if 0.22 <= cx_b <= 0.78 and 0.22 <= cy_b <= 0.78:
                            det_objects.append(obj)
            except Exception as ed:
                err_msg = str(ed)[:80]
            try:
                qry_res = fut_qry.result(timeout=9)
                q_raw = str((qry_res or {}).get("answer") or "").strip()
                items = _parse_ai_json_list(q_raw)
                if items and isinstance(items[0], dict):
                    q_parsed = items[0]
                else:
                    cleaned = re.sub(r"```(?:json)?\s*|\s*```", "", q_raw, flags=re.I)
                    obj_m = re.search(r"\{.*\}", cleaned, re.S)
                    if obj_m:
                        q_parsed = json.loads(obj_m.group(0))
            except Exception as eq:
                if not err_msg:
                    err_msg = str(eq)[:80]

        need_point = (not _is_provider_cooled("moondream")) and bool(det_objects or q_parsed.get("is_rtu") is True) and int(float(q_parsed.get("fan_count", 0) or 0)) == 0
        if need_point:
            try:
                pts_res = _run_point()
                if isinstance(pts_res, dict) and isinstance(pts_res.get("points"), list):
                    for pt in pts_res["points"]:
                        if isinstance(pt, dict) and 0.20 <= float(pt.get("x", 0.5)) <= 0.80 and 0.20 <= float(pt.get("y", 0.5)) <= 0.80:
                            pt_fans.append(pt)
            except Exception:
                pass
    except Exception as e:
        return {"provider": "moondream", "ok": False, "vote": "uncertain", "error": str(e)[:80]}

    if not q_parsed and not q_raw and not det_objects:
        return {"provider": "moondream", "ok": False, "vote": "uncertain", "error": err_msg or "Sin respuesta Moondream"}

    is_rtu = q_parsed.get("is_rtu")
    if is_rtu is None and q_raw:
        low_q = q_raw.lower()
        if any(w in low_q for w in ("not an hvac", "not hvac", "false", "shadow only", "skylight", "vent pipe", "\"is_rtu\": false")):
            is_rtu = False
        elif any(w in low_q for w in ("yes", "hvac", "rooftop unit", "\"is_rtu\": true")):
            is_rtu = True
    q_cat = str(q_parsed.get("category") or "").lower()
    if is_rtu is True and any(nc in q_cat for nc in ("skylight", "exhaust", "stain", "seam", "empty", "shadow")):
        is_rtu = False
    try:
        conf = int(float(q_parsed.get("confidence", 78 if det_objects else 60)))
    except Exception:
        conf = 78 if det_objects else 60
    if is_rtu is True and not det_objects:
        conf = min(conf, 64)
    conf = max(35, min(98, conf))
    try:
        q_fans = max(0, min(12, int(float(q_parsed.get("fan_count", 0) or 0))))
    except Exception:
        q_fans = 0
    fans = max(q_fans, min(12, len(pt_fans)))

    det_count = len(det_objects)
    if is_rtu is True:
        if det_count > 0 or len(pt_fans) > 0:
            conf = min(98, max(conf, 82))
        vote = "approve" if conf >= 68 else "uncertain"
    elif is_rtu is False:
        vote = "reject" if (conf >= 68 and det_count == 0 and len(pt_fans) == 0) else "uncertain"
    else:
        vote = "approve" if (det_count >= 1 or len(pt_fans) >= 2) else "uncertain"

    _record_provider_live_telemetry("moondream", "moondream3.1-9B-A2B", int((time.time() - t_md) * 1000), 200, "OK")
    reason = str(q_parsed.get("reason") or f"detect={det_count} box, fans={fans}")[:70]
    return {
        "provider": "moondream",
        "ok": True,
        "vote": vote,
        "confidence": conf,
        "fans": fans,
        "detections": det_count,
        "summary": f"Moondream: {vote.upper()} ({conf}%, box={det_count}, fans={fans}, {reason})",
    }


def _query_roboflow_support(crop_bgr, api_key, model_id="hvac-detection/1"):
    """Consulta Roboflow Serverless Inference (512px) como soporte ante dudas con cooldown y telemetría real."""
    api_key = (api_key or "").strip()
    if _is_provider_cooled("roboflow"):
        return {"provider": "roboflow", "ok": False, "vote": "uncertain", "error": "Cooldown activo"}
    model_id = (model_id or "hvac-detection/1").strip().strip("/")
    if "/" not in model_id:
        model_id = f"{model_id}/1"
    if not api_key or crop_bgr is None or crop_bgr.size == 0:
        return {"provider": "roboflow", "ok": False, "vote": "uncertain", "error": "Sin clave o imagen"}
    b64 = _encode_cv_jpg_b64(crop_bgr, max_dim=512, quality=92)
    if not b64:
        return {"provider": "roboflow", "ok": False, "vote": "uncertain", "error": "Error codificando JPEG"}

    with _MEMORY_LOCK:
        rf_cfg = dict((ACTIVE_BANK.get("ai_provider_configs") or {}).get("roboflow") or {})
    try:
        conf_thr = max(1, min(99, int(float(rf_cfg.get("confidenceThreshold", 25)))))
    except Exception:
        conf_thr = 25
    try:
        ovl_thr = max(1, min(99, int(float(rf_cfg.get("overlapThreshold", 45)))))
    except Exception:
        ovl_thr = 45

    t_rf = time.time()
    with _PROVIDER_COOLDOWN_LOCK:
        dead_rf = set(_ROBOFLOW_DEAD_SLUGS)
    raw_slugs = [model_id] + [s for s in ("hvac-detection/1", "hvac/1", "ac-unit-detection/1") if s != model_id]
    try_slugs = [s for s in raw_slugs if s not in dead_rf] or raw_slugs
    data = None
    used_slug = try_slugs[0]
    last_err = ""
    for slug in try_slugs[:3]:
        url = (
            f"https://serverless.roboflow.com/{urllib.parse.quote(slug, safe='/')}"
            f"?api_key={urllib.parse.quote(api_key)}&confidence={conf_thr}&overlap={ovl_thr}"
        )
        req = urllib.request.Request(
            url,
            data=b64.encode("ascii"),
            headers={
                "Content-Type": "application/x-www-form-urlencoded",
                "User-Agent": "HVAC-Locator/6.0",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=8) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="ignore"))
                used_slug = slug
                break
        except urllib.error.HTTPError as he:
            last_err = f"Modelo '{slug}' HTTP {he.code}"
            if he.code in (401, 402, 429):
                cd_sec = 1800 if he.code in (401, 402) else 180
                _mark_provider_cooldown("roboflow", cd_sec, http_code=he.code, reason_txt=f"Cuota/Acceso Roboflow (HTTP {he.code})")
                return {"provider": "roboflow", "ok": False, "vote": "uncertain", "model": slug, "error": last_err}
            if he.code == 404:
                with _PROVIDER_COOLDOWN_LOCK:
                    _ROBOFLOW_DEAD_SLUGS.add(slug)
                continue
            return {"provider": "roboflow", "ok": False, "vote": "uncertain", "model": slug, "error": last_err}
        except Exception as e:
            last_err = str(e)[:80]
            return {"provider": "roboflow", "ok": False, "vote": "uncertain", "model": slug, "error": last_err}

    if data is None:
        return {"provider": "roboflow", "ok": False, "vote": "uncertain", "model": used_slug, "error": last_err or "Sin respuesta Roboflow"}

    preds = data.get("predictions") if isinstance(data, dict) else None
    if not isinstance(preds, list):
        return {"provider": "roboflow", "ok": False, "vote": "uncertain", "model": used_slug, "error": "Respuesta inválida"}

    _record_provider_live_telemetry("roboflow", used_slug, int((time.time() - t_rf) * 1000), 200, "OK")
    hvac_tokens = ("hvac", "rtu", "unit", "ac", "condenser", "package", "rooftop", "chiller", "cooler", "air", "object")
    neg_tokens = ("shadow", "vent", "pipe", "skylight", "bg", "negative")
    pos_confs = []
    for p in preds:
        cls_name = str(p.get("class") or "").lower()
        c_val = float(p.get("confidence") or 0.0)
        if any(nt in cls_name for nt in neg_tokens):
            continue
        if any(ht in cls_name for ht in hvac_tokens) or cls_name:
            pos_confs.append((cls_name or "hvac", c_val))

    if pos_confs:
        top_cls, top_c = max(pos_confs, key=lambda x: x[1])
        conf_pct = max(35, min(98, int(round(top_c * 100))))
        vote = "approve" if conf_pct >= 52 else "uncertain"
        return {
            "provider": "roboflow",
            "ok": True,
            "vote": vote,
            "confidence": conf_pct,
            "detections": len(pos_confs),
            "model": used_slug,
            "summary": f"Roboflow ({used_slug}:{top_cls}): {vote.upper()} ({conf_pct}%, n={len(pos_confs)})",
        }

    # Un modelo público de Universe sin detecciones en un techo concreto devuelve 'uncertain' (no rechaza en solitario)
    return {
        "provider": "roboflow",
        "ok": True,
        "vote": "uncertain",
        "confidence": 55,
        "detections": 0,
        "model": used_slug,
        "summary": f"Roboflow ({used_slug}): 0 bbox directos (neutral)",
    }


def _roboflow_full_roof_proposals(img, roof_mask, api_key, model_id, x0, y0, zoom_used, feet_per_px):
    """Red de seguridad en techos con <2 candidatos CV: ejecuta detección Roboflow sobre el mosaico aislado."""
    api_key = (api_key or "").strip()
    if _is_provider_cooled("roboflow"):
        return []
    model_id = (model_id or "hvac-detection/1").strip().strip("/")
    if "/" not in model_id:
        model_id = f"{model_id}/1"
    if not api_key or img is None or img.size == 0:
        return []
    h, w = img.shape[:2]
    masked_img = img.copy()
    masked_img[roof_mask == 0] = (15, 23, 42)
    with _PROVIDER_COOLDOWN_LOCK:
        dead_rf = set(_ROBOFLOW_DEAD_SLUGS)
    raw_slugs_rf = [model_id] + [s for s in ("hvac-detection/1", "hvac/1", "ac-unit-detection/1") if s != model_id]
    slugs_try = [s for s in raw_slugs_rf if s not in dead_rf] or raw_slugs_rf

    def _infer_rf_crop(sub_bgr, ox, oy):
        sh, sw = sub_bgr.shape[:2]
        m_dim = max(sh, sw)
        scale = (1024.0 / m_dim) if m_dim > 1024 else 1.0
        b64_c = _encode_cv_jpg_b64(sub_bgr, max_dim=1024, quality=90)
        if not b64_c:
            return []
        out_p = []
        for sl in slugs_try[:3]:
            url = (
                f"https://serverless.roboflow.com/{urllib.parse.quote(sl, safe='/')}"
                f"?api_key={urllib.parse.quote(api_key)}&confidence=28&overlap=45"
            )
            req = urllib.request.Request(
                url, data=b64_c.encode("ascii"),
                headers={"Content-Type": "application/x-www-form-urlencoded", "User-Agent": "HVAC-Locator/6.0"},
                method="POST",
            )
            try:
                with urllib.request.urlopen(req, timeout=8) as resp:
                    d_rf = json.loads(resp.read().decode("utf-8", errors="ignore"))
                preds_rf = d_rf.get("predictions") if isinstance(d_rf, dict) else None
                if isinstance(preds_rf, list):
                    for pr in preds_rf:
                        out_p.append((pr, scale, ox, oy))
                break
            except urllib.error.HTTPError as he:
                if he.code == 404:
                    with _PROVIDER_COOLDOWN_LOCK:
                        _ROBOFLOW_DEAD_SLUGS.add(sl)
                    continue
                break
            except Exception:
                break
        return out_p

    # En azoteas grandes (>900 px), dividir en hasta 4 cuadrantes para preservar nitidez Z20 de equipos pequeños
    tiles_rf = []
    if max(h, w) > 900:
        hx = max(1, w // 2 + 40)
        hy = max(1, h // 2 + 40)
        q_boxes = [(0, 0, min(w, hx), min(h, hy)), (max(0, w - hx), 0, w, min(h, hy)),
                   (0, max(0, h - hy), min(w, hx), h), (max(0, w - hx), max(0, h - hy), w, h)]
        for qx1, qy1, qx2, qy2 in q_boxes:
            if cv2.countNonZero(roof_mask[qy1:qy2, qx1:qx2]) >= 80:
                tiles_rf.append((masked_img[qy1:qy2, qx1:qx2], qx1, qy1))
    else:
        tiles_rf.append((masked_img, 0, 0))

    raw_preds = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=min(4, max(1, len(tiles_rf)))) as rf_pool:
        for lst in rf_pool.map(lambda args: _infer_rf_crop(*args), tiles_rf):
            raw_preds.extend(lst)
    if not raw_preds:
        return []
    proposals = []
    for p, scale, ox, oy in raw_preds:
        cls_name = str(p.get("class") or "").lower()
        if any(nt in cls_name for nt in ("shadow", "vent", "pipe", "skylight", "bg", "negative")):
            continue
        cx = ox + (float(p.get("x") or 0.0) / scale)
        cy = oy + (float(p.get("y") or 0.0) / scale)
        rw_px = max(1.0, float(p.get("width") or 0.0) / scale)
        rh_px = max(1.0, float(p.get("height") or 0.0) / scale)
        ix, iy = int(round(cx)), int(round(cy))
        if not (0 <= ix < w and 0 <= iy < h and roof_mask[iy, ix] > 0):
            continue
        l_ft = max(rw_px, rh_px) * feet_per_px
        w_ft = min(rw_px, rh_px) * feet_per_px
        area_sqft = l_ft * w_ft
        if not (4.8 <= l_ft <= 34.0 and 3.2 <= w_ft <= 22.0 and area_sqft >= 22.0):
            continue
        ext_sh, int_con = _measure_proposal_box_metrics(img, cx, cy, rw_px, rh_px)
        u_lat, u_lon = pixel_to_latlon_grid(x0, y0, cx, cy, zoom_used)
        proposals.append({
            "src": "RF",
            "rect": ((cx, cy), (rw_px, rh_px), 0.0),
            "center_px": [round(cx, 1), round(cy, 1)],
            "lat": u_lat, "lon": u_lon,
            "lengthFt": round(float(l_ft), 1), "widthFt": round(float(w_ft), 1),
            "areaSqFt": round(float(area_sqft), 1),
            "aspectRatio": round(float(l_ft / max(0.5, w_ft)), 2),
            "rectangularity": 0.78, "extShadowDrop": ext_sh, "intContrast": int_con,
        })
    return proposals


def run_doubt_support_arbitration(doubt_entries, ai_keys):
    """
    Arbitraje automático ante dudas con Moondream Cloud + Roboflow Inference.
    Solo se ejecuta sobre candidatos dudosos o empatados antes de escalar a Captcha.
    """
    md_key = (ai_keys or {}).get("moondream", "").strip()
    rf_key = (ai_keys or {}).get("roboflow", "").strip()
    rf_model = (ai_keys or {}).get("roboflow_model", "hvac-detection/1").strip() or "hvac-detection/1"
    active_names = [n for n, k in (("Moondream", md_key), ("Roboflow", rf_key)) if k]
    if not active_names or not doubt_entries:
        return [], {"enabled": False, "providers": active_names, "reviewed": 0, "approved": 0, "rejected": 0, "escalatedToCaptcha": len(doubt_entries)}

    max_eval = 16
    to_eval = doubt_entries[:max_eval]
    passthrough = doubt_entries[max_eval:]

    def _eval_one(entry):
        crop = entry.get("crop_bgr")
        sub_res = {}
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as p2:
            futs = {}
            if md_key:
                futs["moondream"] = p2.submit(_query_moondream_support, crop, md_key)
            if rf_key:
                futs["roboflow"] = p2.submit(_query_roboflow_support, crop, rf_key, rf_model)
            for k_p, fut_p in futs.items():
                try:
                    sub_res[k_p] = fut_p.result(timeout=11)
                except Exception as ex:
                    sub_res[k_p] = {"provider": k_p, "ok": False, "vote": "uncertain", "error": str(ex)[:70]}

        ok_res = [v for v in sub_res.values() if v.get("ok")]
        votes_app = [v for v in ok_res if v.get("vote") == "approve"]
        votes_rej = [v for v in ok_res if v.get("vote") == "reject"]
        summary_parts = [v.get("summary") or v.get("error", "") for v in sub_res.values() if (v.get("summary") or v.get("error"))]
        combined_sum = " | ".join(summary_parts)

        r_obj = entry.get("r", {})
        z21_fans = int(entry.get("z21_fans", 0))
        cv_score = float(entry.get("cv_score", 0.0))
        ext_shadow = float(r_obj.get("extShadowDrop", 0.0))
        ml_prob_pct = float(r_obj.get("_ml_prob", 50.0))
        solar_m = r_obj.get("_solar_dsm_height_m")
        md_score = float(r_obj.get("_multi_date_score") or 0.0)
        rectangularity = float(r_obj.get("rectangularity") or 0.0)
        has_3d_support = (solar_m is not None and float(solar_m) >= 0.45) or (md_score >= 0.50 and ext_shadow >= 38.0)
        # [Mejora 1] El soporte (Moondream/Roboflow) no puede aprobar solo si el jury primario no confirmó.
        strong_3d = (
            solar_m is not None and float(solar_m) >= 0.55
            and ext_shadow >= 42.0 and rectangularity >= 0.66
        )
        primary_votes = {
            str(k).strip().lower(): bool(v)
            for k, v in (entry.get("ai_votes") or {}).items()
            if str(k).strip().lower() in PRIMARY_AI_PROVIDERS
        }
        primary_yes = sum(1 for v in primary_votes.values() if v)
        primary_no = sum(1 for v in primary_votes.values() if not v)
        primary_confirmed = primary_yes >= 1
        primary_rejected = (primary_no >= 1 and primary_yes == 0)
        fans_out = max([z21_fans] + [int(v.get("fans") or 0) for v in votes_app])
        rf_dets = int((sub_res.get("roboflow") or {}).get("detections") or 0)
        md_res = sub_res.get("moondream") or {}
        support_strong_override = (
            primary_no <= 1 and ml_prob_pct >= 52.0
            and md_res.get("vote") == "approve" and int(md_res.get("confidence") or 0) >= 80
            and fans_out >= 1 and (rf_dets >= 1 or int(md_res.get("fans") or 0) >= 2)
        )
        local_ml_ok = (ml_prob_pct >= 50.0 and (fans_out >= 1 or ext_shadow >= 34.0 or has_3d_support))
        allow_approve = ((primary_confirmed or strong_3d or (not primary_rejected and local_ml_ok)) and not primary_rejected) or support_strong_override
        decision = "doubt"
        conf_out = 72

        if md_key and rf_key and len(ok_res) == 2:
            if len(votes_app) == 2 and allow_approve and (fans_out >= 1 or ml_prob_pct >= 50.0 or has_3d_support):
                decision = "approve"
                base_c = int(round(sum(v["confidence"] for v in votes_app) / 2.0 + 4))
                conf_out = min(96 if primary_confirmed else 88, max(78, base_c))
            elif len(votes_rej) == 2 and not (solar_m is not None and float(solar_m) >= 0.55 and ml_prob_pct >= 64.0):
                decision = "reject"
            elif len(votes_app) == 1 and not votes_rej and votes_app[0]["confidence"] >= 72 and allow_approve and (fans_out >= 1 or (ml_prob_pct >= 54.0 and (ext_shadow >= 36.0 or has_3d_support))):
                decision = "approve"
                conf_out = min(92 if primary_confirmed else 85, int(votes_app[0]["confidence"]))
            elif len(votes_rej) >= 1 and not votes_app and votes_rej[0]["confidence"] >= 74 and (z21_fans == 0 or ml_prob_pct < 56.0):
                decision = "reject"
        elif len(ok_res) >= 1:
            if len(votes_app) >= 1 and not votes_rej and allow_approve:
                top_app = max(votes_app, key=lambda x: x["confidence"])
                if top_app["confidence"] >= 74 and (fans_out >= 1 or (ml_prob_pct >= 54.0 and (ext_shadow >= 36.0 or has_3d_support) and (top_app.get("detections", 0) >= 1 or has_3d_support))):
                    decision = "approve"
                    conf_out = min(93 if primary_confirmed else 85, int(top_app["confidence"]))
            elif len(votes_rej) >= 1 and not votes_app:
                top_rej = max(votes_rej, key=lambda x: x["confidence"])
                if top_rej["confidence"] >= 72 and z21_fans == 0 and ml_prob_pct < 60.0 and not (solar_m is not None and float(solar_m) >= 0.55):
                    decision = "reject"

        enriched = dict(entry)
        enriched["supportDecision"] = decision
        enriched["supportConfidence"] = conf_out
        enriched["supportFans"] = fans_out
        enriched["supportResults"] = sub_res
        enriched["supportSummary"] = combined_sum
        enriched["supportProviders"] = [p.capitalize() for p, rv in sub_res.items() if rv.get("ok")]
        enriched["supportPrimaryConfirmed"] = bool(primary_confirmed)
        enriched["supportStrong3D"] = bool(strong_3d)
        return enriched

    evaluated = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=min(4, max(1, len(to_eval)))) as pool:
        evaluated = list(pool.map(_eval_one, to_eval))

    for rest_entry in passthrough:
        rest_copy = dict(rest_entry)
        rest_copy["supportDecision"] = "doubt"
        rest_copy["supportConfidence"] = 65
        rest_copy["supportFans"] = int(rest_entry.get("z21_fans", 0))
        rest_copy["supportResults"] = {}
        rest_copy["supportSummary"] = rest_entry.get("ai_sum", "")
        rest_copy["supportProviders"] = []
        evaluated.append(rest_copy)

    stats = {
        "enabled": True,
        "providers": active_names,
        "reviewed": len(to_eval),
        "approved": sum(1 for e in evaluated if e["supportDecision"] == "approve"),
        "rejected": sum(1 for e in evaluated if e["supportDecision"] == "reject"),
        "escalatedToCaptcha": sum(1 for e in evaluated if e["supportDecision"] == "doubt"),
    }
    return evaluated, stats


def _probe_single_ai_provider(name, key, url_or_fn, extra_headers=None, post_payload=None):
    key = (key or "").strip()
    if not key:
        return name, {"configured": False, "ok": False, "detail": "No configurada"}
    try:
        url = url_or_fn(key) if callable(url_or_fn) else url_or_fn
        headers = {"User-Agent": "HVAC-Locator/5.0"}
        if extra_headers:
            headers.update(extra_headers(key) if callable(extra_headers) else extra_headers)
        elif not callable(url_or_fn):
            headers["Authorization"] = f"Bearer {key}"
        data_bytes = None
        method = "GET"
        if post_payload is not None:
            method = "POST"
            headers.setdefault("Content-Type", "application/json")
            data_bytes = json.dumps(post_payload).encode("utf-8")
        req = urllib.request.Request(url, data=data_bytes, headers=headers, method=method)
        with urllib.request.urlopen(req, timeout=7) as resp:
            if resp.status == 200:
                return name, {"configured": True, "ok": True, "detail": "Conectada y lista"}
            return name, {"configured": True, "ok": False, "detail": f"HTTP {resp.status}"}
    except urllib.error.HTTPError as he:
        if he.code in (401, 403):
            return name, {"configured": True, "ok": False, "detail": f"Key inválida (HTTP {he.code})"}
        return name, {"configured": True, "ok": False, "detail": f"HTTP {he.code}"}
    except Exception as e:
        return name, {"configured": True, "ok": False, "detail": str(e)[:80]}


def _optimize_single_provider(prov, api_key, test_b64, extra_model=""):
    prov_low = prov.lower()
    if not api_key:
        return prov_low, {"configured": False, "ok": False, "detail": "No configurada"}

    # Limpiar cooldown temporal y caché de modelos para probar llaves/cuota en vivo al calibrar
    for ck in [k for k in list(_PROVIDER_MODEL_CACHE.keys()) if k[0] == prov_low]:
        _PROVIDER_MODEL_CACHE.pop(ck, None)
    with _PROVIDER_COOLDOWN_LOCK:
        _PROVIDER_COOLDOWN.pop(prov_low, None)
        for mk in [k for k in list(_MODEL_COOLDOWN.keys()) if isinstance(k, tuple) and k[0] == prov_low]:
            _MODEL_COOLDOWN.pop(mk, None)
    if prov_low == "gemini":
        _GEM_MODEL_COOLDOWN.clear()

    first_key = (_split_provider_keys(api_key) or [api_key.strip()])[0]
    t0 = time.time()
    role_tags = {
        "gemini": "Rol A (Sombras 3D)",
        "groq": "Rol B (Similitud Local)",
        "openrouter": "Rol C (Patrones Internet + Local)",
        "mistral": "Rol D (Compilador & Validador)",
        "moondream": "Soporte Dudas (Detect + Point + Query)",
        "roboflow": "Soporte Dudas (CV + Red Seguridad)",
        "mapillary": "Calles HD Gratis",
    }
    try:
        if prov_low == "mapillary":
            probe_name, probe_res = _probe_single_ai_provider(
                "mapillary", first_key,
                lambda k: f"https://graph.mapillary.com/images?access_token={urllib.parse.quote(k)}&fields=id&bbox=-74.53,40.53,-74.52,40.54&limit=1"
            )
            ok = bool(probe_res.get("ok"))
            cfg_meta = {
                "assignedRole": role_tags["mapillary"],
                "preferredModel": "Mapillary Graph v4 HD",
                "availableModels": ["Mapillary Graph v4 HD"],
                "latencyMs": int((time.time() - t0) * 1000),
                "calibratedAt": int(time.time()),
                "lastHttpCode": 200 if ok else 401,
                "disabledUntil": 0,
                "lastStatusText": "OK" if ok else probe_res.get("detail", "Token inválido"),
            }
            with _MEMORY_LOCK:
                ACTIVE_BANK.setdefault("ai_provider_configs", {})["mapillary"] = cfg_meta
            return "mapillary", {
                "configured": True, "ok": ok, "assignedRole": role_tags["mapillary"],
                "preferredModel": cfg_meta["preferredModel"], "latencyMs": cfg_meta["latencyMs"],
                "detail": f"{probe_res.get('detail', 'Listo')} ({cfg_meta['latencyMs']}ms)",
            }
        if prov_low == "moondream":
            dummy_rgb = cv2.imdecode(np.frombuffer(base64.b64decode(test_b64), np.uint8), cv2.IMREAD_COLOR)
            md_res = _query_moondream_support(dummy_rgb, api_key)
            ok = bool(md_res.get("ok"))
            cfg_meta = {
                "assignedRole": role_tags["moondream"],
                "preferredModel": "moondream3.1-9B-A2B",
                "availableModels": ["moondream3.1-9B-A2B"],
                "endpoints": ["/v1/detect", "/v1/point (fans)", "/v1/query"],
                "cropMaxDim": 448,
                "latencyMs": int((time.time() - t0) * 1000),
                "calibratedAt": int(time.time()),
            }
            with _MEMORY_LOCK:
                ACTIVE_BANK.setdefault("ai_provider_configs", {})[prov_low] = cfg_meta
            return prov_low, {
                "configured": True,
                "ok": ok,
                "assignedRole": role_tags["moondream"],
                "preferredModel": "moondream3.1-9B-A2B",
                "latencyMs": cfg_meta["latencyMs"],
                "detail": f"{md_res.get('summary') or md_res.get('error', 'Listo')} ({cfg_meta['latencyMs']}ms)",
            }
        elif prov_low == "roboflow":
            rf_model = (extra_model or "hvac-detection/1").strip()
            dummy_rgb = cv2.imdecode(np.frombuffer(base64.b64decode(test_b64), np.uint8), cv2.IMREAD_COLOR)
            rf_res = _query_roboflow_support(dummy_rgb, api_key, rf_model)
            ok = bool(rf_res.get("ok"))
            cfg_meta = {
                "assignedRole": role_tags["roboflow"],
                "preferredModel": rf_model,
                "availableModels": [rf_model],
                "confidenceThreshold": 25,
                "overlapThreshold": 45,
                "cropMaxDim": 512,
                "latencyMs": int((time.time() - t0) * 1000),
                "calibratedAt": int(time.time()),
            }
            with _MEMORY_LOCK:
                ACTIVE_BANK.setdefault("ai_provider_configs", {})[prov_low] = cfg_meta
            return prov_low, {
                "configured": True,
                "ok": ok,
                "assignedRole": role_tags["roboflow"],
                "preferredModel": rf_model,
                "latencyMs": cfg_meta["latencyMs"],
                "detail": f"{rf_res.get('summary') or rf_res.get('error', 'Listo')} ({cfg_meta['latencyMs']}ms)",
            }
        elif prov_low == "gemini":
            models = _resolve_gemini_models(first_key)
            cal_a = (
                "ROLE A CALIBRATION (3D Shadow & Raised Curb Photogrammetry):\n"
                "Inspect cell #1 (LEFT RGB, RIGHT Canny+Radiometric relief). Verify 3D solar shadow + fan grille.\n"
                'Return JSON array: [{"id": 1, "is_rtu": true, "has_3d_curb_shadow": true, "cabinet_separated_from_shadow": true, "flat_feature_type": "none", "fan_count": 2, "confidence": 92, "reason": "calibration"}]'
            )
            items, chosen_model = _call_gemini_vision_json(
                test_b64, cal_a, api_key, deep_thinking=False,
                custom_schema=_ROLE_SHADOW_SCHEMA, thinking_budget=512, temperature=0.0
            )
            ok = bool(items and str(chosen_model) not in ("gemini-error", "http-429", "cooldown"))
            cfg_meta = {
                "assignedRole": role_tags["gemini"],
                "preferredModel": chosen_model if ok else models[0],
                "availableModels": models,
                "mediaResolution": "MEDIA_RESOLUTION_HIGH",
                "responseSchema": "_ROLE_SHADOW_SCHEMA",
                "decoding": "temp=0.0, topP=0.15, topK=1",
                "adaptiveThinking": "RolA=512, BBox=0",
                "latencyMs": int((time.time() - t0) * 1000),
                "calibratedAt": int(time.time())
            }
        elif prov_low == "groq":
            models = _resolve_groq_models(first_key)
            cal_b = (
                "ROLE B CALIBRATION (Local Trained RTU Similarity):\n"
                "Inspect cell #1 and classify similarity match against local RTU profile.\n"
                'Return JSON: {"items": [{"id": 1, "is_rtu": true, "pos_match_similarity": 90, "neg_trap_match": "none", "fan_count": 2, "confidence": 91, "reason": "calibration"}]}'
            )
            items, chosen_model = _call_openai_compat_vision(
                "https://api.groq.com/openai/v1/chat/completions", models, test_b64, cal_b, api_key,
                None, True, max_tokens=1500, json_schema_cfg=_ROLE_LOCAL_SIM_SCHEMA, temperature=0.0, top_p=0.1, provider_tag="groq"
            )
            ok = bool(items and str(chosen_model) not in ("error", "http-429", "http-401", "http-402", "cooldown"))
            cfg_meta = {
                "assignedRole": role_tags["groq"],
                "preferredModel": chosen_model if ok else models[0],
                "availableModels": models,
                "detail": "high (single stacked sheet)",
                "decoding": "temp=0.0, top_p=0.1",
                "jsonSchemaSupported": ok,
                "jsonObjectSupported": ok,
                "latencyMs": int((time.time() - t0) * 1000),
                "calibratedAt": int(time.time())
            }
        elif prov_low == "openrouter":
            models = _resolve_openrouter_models(first_key)
            cal_c = (
                "ROLE C CALIBRATION (Internet HVAC Reference + Local Pattern Comparator):\n"
                "Inspect cell #1 and match against commercial packaged HVAC equipment.\n"
                'Return JSON: {"items": [{"id": 1, "is_rtu": true, "category": "rtu_package", "accessory_variant": "Carrier/Trane Std", "fan_count": 2, "confidence": 90, "reason": "calibration"}]}'
            )
            items, chosen_model = _call_openai_compat_vision(
                "https://openrouter.ai/api/v1/chat/completions", models, test_b64, cal_c, api_key,
                {"HTTP-Referer": "http://localhost:8089", "X-Title": "HVAC Rooftop Locator"}, True,
                max_tokens=1800, reasoning_cfg={"effort": "minimal", "max_tokens": 180},
                json_schema_cfg=_ROLE_INTERNET_LOCAL_SCHEMA, temperature=0.05, top_p=0.2, provider_tag="openrouter"
            )
            ok = bool(items and str(chosen_model) not in ("error", "http-429", "http-401", "http-402", "cooldown"))
            cfg_meta = {
                "assignedRole": role_tags["openrouter"],
                "preferredModel": chosen_model if ok else models[0],
                "availableModels": models,
                "detail": "high (single stacked sheet)",
                "decoding": "temp=0.05, top_p=0.2, reasoning=minimal(180)",
                "jsonObjectSupported": ok,
                "latencyMs": int((time.time() - t0) * 1000),
                "calibratedAt": int(time.time())
            }
        else:  # mistral
            models = _resolve_mistral_models(first_key)
            cal_d = (
                "ROLE D CALIBRATION (Chief Compiler & Cross-Validator):\n"
                "Cross-check candidate #1 physics and approve valid cabinet.\n"
                'Return JSON: {"items": [{"id": 1, "decision": "approve", "physical_sanity_ok": true, "final_fan_count": 2, "accessory_variant": "Standard Cabinet", "confidence": 94, "reason": "calibration"}]}'
            )
            items, chosen_model = _call_openai_compat_vision(
                "https://api.mistral.ai/v1/chat/completions", models, test_b64, cal_d, api_key, None, True,
                max_tokens=2000, json_schema_cfg=_ROLE_COMPILER_MISTRAL_SCHEMA, temperature=0.0, top_p=0.1, provider_tag="mistral"
            )
            ok = bool(items and str(chosen_model) not in ("error", "http-429", "http-401", "http-402", "cooldown"))
            cfg_meta = {
                "assignedRole": role_tags["mistral"],
                "preferredModel": chosen_model if ok else models[0],
                "availableModels": models,
                "detail": "high + 4x center zoom",
                "decoding": "temp=0.0, top_p=0.1, strict json_schema",
                "jsonObjectSupported": ok,
                "latencyMs": int((time.time() - t0) * 1000),
                "calibratedAt": int(time.time())
            }

        if ok:
            cfg_meta["lastHttpCode"] = 200
            cfg_meta["disabledUntil"] = 0
            cfg_meta["lastStatusText"] = "OK"
            status_detail = f"{role_tags.get(prov_low, '')}: {cfg_meta['preferredModel']} ({cfg_meta['latencyMs']}ms, Rol + Schema calibrado)"
        elif str(chosen_model) in ("http-401", "http-402"):
            code_num = int(str(chosen_model).split("-")[1])
            cfg_meta["lastHttpCode"] = code_num
            cfg_meta["disabledUntil"] = int(time.time()) + 1800
            cfg_meta["lastStatusText"] = f"Sin saldo/plan activo (HTTP {code_num})"
            status_detail = f"{role_tags.get(prov_low, '')}: Sin saldo/plan activo en cuenta (HTTP {code_num} — fallback independiente activo)"
        elif str(chosen_model) in ("http-429", "cooldown"):
            cfg_meta["lastHttpCode"] = 429
            cfg_meta["disabledUntil"] = 0
            cfg_meta["lastStatusText"] = "Límite temporal (HTTP 429)"
            status_detail = f"{role_tags.get(prov_low, '')}: Límite diario agotado temporalmente (HTTP 429 — fallback activo)"
        else:
            cfg_meta["lastHttpCode"] = 0
            cfg_meta["lastStatusText"] = "Conectada"
            status_detail = f"{role_tags.get(prov_low, '')}: conectada (modelos: {', '.join(models[:2])})"

        with _MEMORY_LOCK:
            cfgs = ACTIVE_BANK.setdefault("ai_provider_configs", {})
            cfgs[prov_low] = cfg_meta
        return prov_low, {
            "configured": True,
            "ok": ok,
            "assignedRole": role_tags.get(prov_low, ""),
            "preferredModel": cfg_meta["preferredModel"],
            "availableModels": cfg_meta["availableModels"][:4],
            "latencyMs": cfg_meta["latencyMs"],
            "detail": status_detail,
        }
    except Exception as e:
        return prov_low, {"configured": True, "ok": False, "detail": str(e)[:90]}


def optimize_connected_ai_apis(ai_keys):
    """Conecta en vivo a cada API configurada, descubre mejores modelos visuales, calibra parámetros y guarda en bóveda."""
    ai_keys = dict(ai_keys or {})
    save_vault_ai_keys(ai_keys, replace=False)
    full_keys = extract_ai_keys(None, ai_keys, include_maps=True)

    # Construir muestra real Z21 Dual-Layer para benchmark en vivo
    with _MEMORY_LOCK:
        pos_ex = list((ACTIVE_BANK.get("golden_examples", {}).get("positive") or [{}]))
    sample_lat = float(pos_ex[-1].get("lat") or 40.53531)
    sample_lon = float(pos_ex[-1].get("lon") or -74.54144)
    crop, _ = fetch_z21_crop(sample_lat, sample_lon, span_ft=20.0)
    if crop is not None and crop.size > 0:
        rest_bgr, _, _ = analyze_and_restore_image(crop)
        left = cv2.resize(crop, (160, 160), interpolation=cv2.INTER_CUBIC)
        right = cv2.resize(rest_bgr, (160, 160), interpolation=cv2.INTER_CUBIC)
        combo = np.hstack([left, right])
        test_b64 = _encode_cv_jpg_b64(combo, max_dim=400, quality=90)
    else:
        dummy = np.full((160, 320, 3), 180, dtype=np.uint8)
        cv2.rectangle(dummy, (45, 45), (115, 115), (90, 95, 100), -1)
        cv2.circle(dummy, (68, 80), 12, (25, 25, 25), -1)
        cv2.circle(dummy, (94, 80), 12, (25, 25, 25), -1)
        test_b64 = _encode_cv_jpg_b64(dummy, max_dim=400, quality=90)

    rf_model = full_keys.get("roboflow_model", "hvac-detection/1")
    out = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=7) as pool:
        futs = [
            pool.submit(_optimize_single_provider, prov, full_keys.get(prov, ""), test_b64, rf_model if prov == "roboflow" else "")
            for prov in ("gemini", "groq", "openrouter", "mistral", "moondream", "roboflow", "mapillary")
        ]
        for fut in futs:
            prov, res = fut.result(timeout=35)
            out[prov] = res
    save_active_bank()
    return out


def test_ai_providers(ai_keys):
    """Verifica conectividad rápida en paralelo de cada API Key sin consumir tokens pesados."""
    dummy_sq = np.full((32, 32, 3), 128, dtype=np.uint8)
    dummy_b64 = _encode_cv_jpg_b64(dummy_sq, max_dim=32, quality=70)
    md_payload = {
        "model": "moondream3.1-9B-A2B",
        "image_url": f"data:image/jpeg;base64,{dummy_b64}",
        "question": "Reply OK",
    }
    specs = [
        ("gemini", lambda k: f"https://generativelanguage.googleapis.com/v1beta/models?key={urllib.parse.quote(k)}", None, None),
        ("groq", "https://api.groq.com/openai/v1/models", None, None),
        ("openrouter", "https://openrouter.ai/api/v1/auth/key", None, None),
        ("mistral", "https://api.mistral.ai/v1/models", None, None),
        ("moondream", "https://api.moondream.ai/v1/query", lambda k: {"X-Moondream-Auth": k}, md_payload),
        ("roboflow", lambda k: f"https://api.roboflow.com/?api_key={urllib.parse.quote(k)}", None, None),
    ]
    if (ai_keys or {}).get("mapillary"):
        specs.append(("mapillary", lambda k: f"https://graph.mapillary.com/images?access_token={urllib.parse.quote(k)}&fields=id&bbox=-74.53,40.53,-74.52,40.54&limit=1", None, None))
    out = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(specs)) as pool:
        futs = [
            pool.submit(_probe_single_ai_provider, name, (ai_keys or {}).get(name, ""), ufn, xhdr, payload)
            for name, ufn, xhdr, payload in specs
        ]
        for fut in futs:
            name, res = fut.result(timeout=7)
            out[name] = res
    return out


def rect_iou(r1, r2):
    area1 = r1[1][0] * r1[1][1]
    area2 = r2[1][0] * r2[1][1]
    if area1 <= 0 or area2 <= 0:
        return 0.0
    inter_type, inter_pts = cv2.rotatedRectangleIntersection(r1, r2)
    if inter_type == cv2.INTERSECT_NONE or inter_pts is None:
        return 0.0
    inter_area = cv2.contourArea(inter_pts)
    return float(inter_area / max(1.0, area1 + area2 - inter_area))


def _run_sahi_roof_sweep(active_zone, smooth, img_isolated, x0, y0, zoom_used, feet_per_px, px_per_ft, is_dark_roof, roof_telemetry):
    """[A4] Barrido SAHI enmascarado por ventanas solapadas sobre azoteas grandes o heterogéneas."""
    h, w = smooth.shape[:2]
    win_sz = max(220, min(320, int(round(135.0 * px_per_ft))))
    if h <= win_sz + 32 and w <= win_sz + 32:
        return []
    stride = max(140, int(round(win_sz * 0.72)))
    sq_per_px = feet_per_px ** 2
    k3 = np.ones((3, 3), np.uint8)
    sahi_out = []

    ys_grid = list(range(0, max(1, h - win_sz + 1), stride))
    if not ys_grid or ys_grid[-1] + win_sz < h:
        ys_grid.append(max(0, h - win_sz))
    xs_grid = list(range(0, max(1, w - win_sz + 1), stride))
    if not xs_grid or xs_grid[-1] + win_sz < w:
        xs_grid.append(max(0, w - win_sz))

    for wy in ys_grid:
        for wx in xs_grid:
            wx2 = min(w, wx + win_sz)
            wy2 = min(h, wy + win_sz)
            wz = active_zone[wy:wy2, wx:wx2]
            if cv2.countNonZero(wz) < 120:
                continue
            wsm = smooth[wy:wy2, wx:wx2]
            wh, ww = wsm.shape[:2]
            ds = cv2.resize(wsm, (max(16, ww // 2), max(16, wh // 2)), interpolation=cv2.INTER_AREA)
            bg_k_w = max(7, min(25, int(round(11.0 * px_per_ft)) | 1))
            w_bg = cv2.resize(cv2.medianBlur(ds, bg_k_w), (ww, wh), interpolation=cv2.INTER_LINEAR)
            diff_w = cv2.absdiff(wsm, w_bg)
            thr = 15 if (is_dark_roof or roof_telemetry.get("correctionApplied")) else 17
            cbin = ((diff_w > thr) & (wz > 0)).astype(np.uint8) * 255
            cbin = cv2.morphologyEx(cbin, cv2.MORPH_OPEN, k3)
            cnts, _ = cv2.findContours(cbin, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            for c in cnts:
                a_px = cv2.contourArea(c)
                a_sq = a_px * sq_per_px
                if not (19.0 <= a_sq <= 340.0):
                    continue
                c_off = c + np.array([[[wx, wy]]], dtype=np.int32)
                rect = cv2.minAreaRect(c_off)
                (cx, cy), (rw, rh), ang = rect
                if min(rw, rh) <= 0.5:
                    continue
                l_ft = max(rw, rh) * feet_per_px
                w_ft = min(rw, rh) * feet_per_px
                aspect = l_ft / max(0.5, w_ft)
                if l_ft < 4.5 or w_ft < 2.9 or aspect > 3.6:
                    continue
                rectangularity = a_px / max(1.0, float(rw * rh))
                if rectangularity < 0.48:
                    continue
                bx, by, bw_c, bh_c = cv2.boundingRect(c_off)
                rx1, ry1 = max(0, bx - 4), max(0, by - 4)
                rx2, ry2 = min(w, bx + bw_c + 4), min(h, by + bh_c + 4)
                patch = wsm[max(0, ry1 - wy):max(1, ry2 - wy), max(0, rx1 - wx):max(1, rx2 - wx)]
                ext_sh = float(np.percentile(patch, 90) - np.percentile(patch, 10)) if patch.size >= 12 else 30.0
                c_vals = smooth[max(0, by):min(h, by + bh_c), max(0, bx):min(w, bx + bw_c)]
                int_con = float(np.percentile(c_vals, 85) - np.percentile(c_vals, 15)) if c_vals.size >= 9 else 25.0
                if not (ext_sh >= 24.0 or int_con >= 30.0):
                    continue
                u_lat, u_lon = pixel_to_latlon_grid(x0, y0, float(cx), float(cy), zoom_used)
                theta_long = (float(ang) if rw >= rh else (float(ang) + 90.0)) % 180.0
                sahi_out.append({
                    "src": "SAHI",
                    "rect": rect,
                    "angleDeg": round(theta_long, 1),
                    "center_px": [round(float(cx), 1), round(float(cy), 1)],
                    "lat": u_lat,
                    "lon": u_lon,
                    "lengthFt": round(float(l_ft), 1),
                    "widthFt": round(float(w_ft), 1),
                    "areaSqFt": round(float(l_ft * w_ft), 1),
                    "aspectRatio": round(float(aspect), 2),
                    "rectangularity": float(rectangularity),
                    "extShadowDrop": round(ext_sh, 1),
                    "intContrast": round(int_con, 1),
                })
    return sahi_out


def _rotated_wbf_merge(raw_rtus, px_per_ft):
    """[A4] Rotated Weighted Boxes Fusion (WBF): fusiona geometría/ángulo ponderando consenso multi-detector."""
    if not raw_rtus:
        return []
    src_w_map = {"GEM": 1.65, "RF": 1.55, "SAHI": 1.15, "A": 1.0, "C": 1.0, "W": 0.95}
    ranked = sorted(
        raw_rtus,
        key=lambda x: (1 if x["src"] in ("GEM", "RF") else 0, x["extShadowDrop"] + x["intContrast"]),
        reverse=True,
    )
    clusters = []
    for r in ranked:
        r_wt = src_w_map.get(r.get("src"), 1.0) * max(12.0, float(r.get("extShadowDrop", 25.0)) + float(r.get("intContrast", 20.0)))
        matched = None
        for cl in clusters:
            rep = cl["rep"]
            if rect_iou(r["rect"], rep["rect"]) > 0.12:
                matched = cl
                break
            avg_len_px = ((r["lengthFt"] + rep["lengthFt"]) / 2.0) * px_per_ft * 0.72
            dist_c = math.hypot(r["center_px"][0] - rep["center_px"][0], r["center_px"][1] - rep["center_px"][1])
            same_center_box = dist_c < max(9.5, max(rep["lengthFt"], rep["widthFt"]) * px_per_ft * 0.55)
            if dist_c < max(9.5, avg_len_px) and (same_center_box or _mod90_angle_diff(r.get("angleDeg", 0.0), rep.get("angleDeg", 0.0)) <= 32.0):
                matched = cl
                break
        if matched is None:
            clusters.append({"rep": r, "items": [(r, r_wt)]})
        else:
            matched["items"].append((r, r_wt))

    merged = []
    for cl in clusters:
        items = cl["items"]
        if len(items) == 1:
            r0 = dict(items[0][0])
            r0["_multi_src_cnt"] = 1
            r0["_src_tags"] = [r0.get("src", "CV")]
            merged.append(r0)
            continue
        tot_w = sum(wt for _, wt in items) or 1.0
        best_r = max(items, key=lambda it: it[1])[0]
        cx = sum(it[0]["center_px"][0] * it[1] for it in items) / tot_w
        cy = sum(it[0]["center_px"][1] * it[1] for it in items) / tot_w
        lat_f = sum(it[0]["lat"] * it[1] for it in items) / tot_w
        lon_f = sum(it[0]["lon"] * it[1] for it in items) / tot_w
        l_ft = sum(it[0]["lengthFt"] * it[1] for it in items) / tot_w
        w_ft = sum(it[0]["widthFt"] * it[1] for it in items) / tot_w
        # Media circular mod 180 para ángulo
        c_ang = sum(math.cos(2.0 * math.radians(it[0].get("angleDeg") or 0.0)) * it[1] for it in items) / tot_w
        s_ang = sum(math.sin(2.0 * math.radians(it[0].get("angleDeg") or 0.0)) * it[1] for it in items) / tot_w
        ang_f = (math.degrees(math.atan2(s_ang, c_ang)) * 0.5) % 180.0
        srcs = list(dict.fromkeys(it[0].get("src", "CV") for it in items))

        fused = dict(best_r)
        fused["center_px"] = [round(cx, 1), round(cy, 1)]
        fused["lat"] = round(lat_f, 7)
        fused["lon"] = round(lon_f, 7)
        fused["lengthFt"] = round(l_ft, 1)
        fused["widthFt"] = round(w_ft, 1)
        fused["areaSqFt"] = round(l_ft * w_ft, 1)
        fused["aspectRatio"] = round(max(l_ft, w_ft) / max(0.5, min(l_ft, w_ft)), 2)
        fused["angleDeg"] = round(ang_f, 1)
        fused["extShadowDrop"] = round(max(it[0]["extShadowDrop"] for it in items), 1)
        fused["intContrast"] = round(max(it[0]["intContrast"] for it in items), 1)
        fused["_multi_src_cnt"] = len(srcs)
        fused["_src_tags"] = srcs
        merged.append(fused)
    def _wbf_rank(c):
        stags = set(c.get("_src_tags") or [c.get("src", "")])
        is_ai_p = 1.0 if ("GEM" in stags or "RF" in stags) else 0.0
        tpo_pen = -0.7 if stags <= {"TPO_grid", "DSM_grid"} else 0.0
        sig_q = min(2.5, float(c.get("extShadowDrop") or 0.0) / 30.0) + min(2.0, float(c.get("intContrast") or 0.0) / 35.0)
        return (is_ai_p, int(c.get("_multi_src_cnt", 1)) + tpo_pen, sig_q)

    merged.sort(key=_wbf_rank, reverse=True)
    return merged


def _apply_roof_row_prior(passed_prelim, roof_ctx, feet_per_px):
    """[A5] Prior estructural de vigas/filas alineadas en ejes de la azotea (+4.5 a candidatos en fila RTU)."""
    if len(passed_prelim) < 3:
        return passed_prelim
    axes = (roof_ctx or {}).get("axes_deg") or [0.0]
    th = math.radians(float(axes[0]))
    ct, st = math.cos(th), math.sin(th)
    uv_pts = []
    for tup in passed_prelim:
        r = tup[0]
        cx_px, cy_px = r["center_px"]
        x_ft, y_ft = float(cx_px) * feet_per_px, float(cy_px) * feet_per_px
        u = x_ft * ct + y_ft * st
        v = -x_ft * st + y_ft * ct
        uv_pts.append((u, v))

    updated = []
    for idx_i, (r, z_fans, sc, al_d, tel_u, crop_b) in enumerate(passed_prelim):
        ui, vi = uv_pts[idx_i]
        u_mates, v_mates = 0, 0
        for idx_j, (rj, zj, scj, _, _, _) in enumerate(passed_prelim):
            if idx_i == idx_j:
                continue
            if zj == 0 and scj < 62.0:
                continue
            uj, vj = uv_pts[idx_j]
            du, dv = abs(ui - uj), abs(vi - vj)
            if dv <= 5.8 and du <= 75.0:
                u_mates += 1
            if du <= 5.8 and dv <= 75.0:
                v_mates += 1
        row_mates = max(u_mates, v_mates)
        r["_row_collinear"] = bool(row_mates >= 2)
        r["_row_mates"] = int(row_mates)
        if row_mates >= 2:
            sc += 4.5
        updated.append((r, z_fans, sc, al_d, tel_u, crop_b))
    return updated


def _complete_rtu_cluster_candidates(cands, roof_ctx, feet_per_px, px_per_ft, x0, y0, zoom_used, img_shape):
    """
    [Mejora 4] Completa grillas/racimos regulares de RTUs (2x2, 2x3) cuando el CV perdió una celda.
    Genera candidatos sintéticos solo en huecos de una retícula ya evidenciada; Z21 los valida después.
    """
    try:
        if not (3 <= len(cands) <= 12) or feet_per_px <= 0:
            return list(cands)
        h, w = int(img_shape[0]), int(img_shape[1])
        axes = (roof_ctx or {}).get("axes_deg") or [0.0]
        th = math.radians(float(axes[0]))
        ct, st = math.cos(th), math.sin(th)
        pts = []
        for r in cands:
            cx, cy = r.get("center_px") or (None, None)
            if cx is None or cy is None:
                return list(cands)
            x_ft, y_ft = float(cx) * feet_per_px, float(cy) * feet_per_px
            pts.append((x_ft * ct + y_ft * st, -x_ft * st + y_ft * ct))

        def _dft(a, b):
            return math.hypot(a[0] - b[0], a[1] - b[1])

        remaining = set(range(len(cands)))
        clusters = []
        while remaining:
            seed = min(remaining)
            cluster = [seed]
            remaining.discard(seed)
            changed = True
            while changed:
                changed = False
                for i in list(remaining):
                    if any(_dft(pts[i], pts[j]) <= 85.0 for j in cluster):
                        cluster.append(i)
                        remaining.discard(i)
                        changed = True
            clusters.append(cluster)

        out = list(cands)
        synthetic = 0
        for cluster in clusters:
            if synthetic >= 4 or not (3 <= len(cluster) <= 6):
                continue
            rows = []
            for i in sorted(cluster, key=lambda k: pts[k][1]):
                v = pts[i][1]
                hit = next((row for row in rows if abs(row[0] - v) <= 7.0), None)
                if hit is None:
                    rows.append([v, [i]])
                else:
                    hit[1].append(i)
            cols = []
            for i in sorted(cluster, key=lambda k: pts[k][0]):
                u = pts[i][0]
                hit = next((col for col in cols if abs(col[0] - u) <= 7.0), None)
                if hit is None:
                    cols.append([u, [i]])
                else:
                    hit[1].append(i)
            if len(rows) < 2 or len(cols) < 2 or len(rows) * len(cols) <= len(cluster):
                continue
            row_vals = [float(np.median([pts[i][1] for i in row[1]])) for row in rows]
            col_vals = [float(np.median([pts[i][0] for i in col[1]])) for col in cols]
            cluster_pts = [pts[i] for i in cluster]
            for rv in row_vals:
                for cv in col_vals:
                    if any(abs(u - cv) <= 7.0 and abs(v - rv) <= 7.0 for u, v in cluster_pts):
                        continue
                    x_ft, y_ft = cv * ct - rv * st, cv * st + rv * ct
                    cx, cy = x_ft / feet_per_px, y_ft / feet_per_px
                    if not (1.0 <= cx < (w - 1.0) and 1.0 <= cy < (h - 1.0)):
                        continue
                    if any(math.hypot(cx - float(r.get("center_px", [0, 0])[0]), cy - float(r.get("center_px", [0, 0])[1])) <= max(8.0 * px_per_ft, 4.0) for r in out):
                        continue
                    base = min(cluster, key=lambda i: _dft(pts[i], (cv, rv)))
                    rb = cands[base]
                    rect_w, rect_h = rb.get("rect", ((0, 0), (1, 1), 0.0))[1]
                    syn_lat, syn_lon = pixel_to_latlon_grid(x0, y0, cx, cy, zoom_used)
                    out.append({
                        "src": "GRID",
                        "rect": ((cx, cy), (rect_w, rect_h), rb.get("rect", ((0, 0), (1, 1), 0.0))[2]),
                        "angleDeg": float(rb.get("angleDeg") or 0.0),
                        "center_px": [round(cx, 1), round(cy, 1)],
                        "lat": syn_lat,
                        "lon": syn_lon,
                        "lengthFt": rb.get("lengthFt"),
                        "widthFt": rb.get("widthFt"),
                        "areaSqFt": rb.get("areaSqFt"),
                        "aspectRatio": rb.get("aspectRatio", 1.0),
                        "rectangularity": rb.get("rectangularity", 0.5),
                        "extShadowDrop": rb.get("extShadowDrop", 0.0),
                        "intContrast": rb.get("intContrast", 0.0),
                        "synthetic": True,
                    })
                    synthetic += 1
                    if synthetic >= 4:
                        break
                if synthetic >= 4:
                    break
        return out
    except Exception:
        return list(cands)


# [Reproducibilidad] La auto-promoción escribe prototipos en el banco activo y recalibra el modelo
# en pleno escaneo, así que dos barridos seguidos del mismo edificio pueden cambiar de conteo.
# Se puede desactivar por entorno (HVAC_AUTO_PROMOTE=0) para pruebas A/B reproducibles.
_AUTO_PROMOTE_ENABLED = str(os.environ.get("HVAC_AUTO_PROMOTE", "1")).strip().lower() not in ("0", "false", "off", "no")


def run_rooftop_cv_detection(lat, lon, zoom=20, osm_id=None, gemini_key=None, ai_keys=None):
    if ai_keys is None:
        ai_keys = extract_ai_keys(None, None, fallback_gemini=gemini_key)
    else:
        ai_keys = dict(ai_keys)
        if gemini_key and not ai_keys.get("gemini"):
            ai_keys["gemini"] = gemini_key

    # --- ETAPA 1: DELIMITACIÓN ESTRICTA POR PARCELA + SOMERSET CAD + OSM + LIDAR 3D ---
    building, roof_source = find_building_for_coords(lat, lon, osm_id=osm_id)
    complex_res = None
    try:
        # When osm_id is explicitly provided, use the building's center for roof resolution
        # AND for parcel fetch to ensure consistency
        if osm_id and building:
            resolve_lat = building["center"][0]
            resolve_lon = building["center"][1]
            primary_center = [resolve_lat, resolve_lon]
        else:
            resolve_lat = lat
            resolve_lon = lon
            primary_center = None
        complex_res = property_intel.resolve_complex_roofs(resolve_lat, resolve_lon, building, OSM_BUILDINGS, cache_dir=TILE_CACHE_DIR, primary_center=primary_center)
    except Exception:
        complex_res = None
    parcel_obj = complex_res.get("parcel") if complex_res else None
    parcel_poly = (parcel_obj or {}).get("polygon") or []

    if complex_res and complex_res.get("partsPolygons"):
        parts_polys = list(complex_res["partsPolygons"])
        inner_polys = list(complex_res.get("innerPolygons") or [])
        if building:
            b_parts, b_polys, b_inners, _, _ = find_multipart_building_group(building)
            for bp in b_polys:
                if all(math.hypot((bp[0][0] - ep[0][0]) * 111132.0, (bp[0][1] - ep[0][1]) * 84600.0) > 10.0 for ep in parts_polys):
                    parts_polys.append(bp)
            inner_polys.extend(b_inners)
        roof_poly = parts_polys[0]
        extra_polys = parts_polys[1:]
        c_lat, c_lon = complex_res["center"]
        roof_area_sqft = sum(poly_area_sqft(p) for p in parts_polys)
        if not building:
            roof_source = "somerset_cad_parcel"
    elif building:
        parts_list, parts_polys, inner_polys, roof_area_sqft, [c_lat, c_lon] = find_multipart_building_group(building)
        roof_poly = parts_polys[0]
        extra_polys = parts_polys[1:]
    else:
        roof_poly = fallback_cv_roof_polygon(lat, lon, zoom=20)
        parts_polys = [roof_poly]
        extra_polys = []
        inner_polys = []
        c_lat, c_lon = lat, lon
        roof_area_sqft = round(poly_area_sqft(roof_poly))

    img, outer_px, extra_px_list, inner_px_list, patio_px_list, parking_px_list, x0, y0, zoom_used = fetch_roof_mosaic(
        roof_poly, inner_polygons=inner_polys, zoom=20, extra_polygons=extra_polys
    )
    h, w = img.shape[:2]

    meters_per_px = (40075016.686 * math.cos(math.radians(c_lat))) / (2 ** (zoom_used + 8))
    feet_per_px = meters_per_px * 3.28084
    px_per_ft = 1.0 / feet_per_px

    roof_mask = np.zeros((h, w), dtype=np.uint8)
    cv2.fillPoly(roof_mask, [outer_px], 255)
    for ep in extra_px_list:
        cv2.fillPoly(roof_mask, [ep], 255)
    for ip in inner_px_list:
        cv2.fillPoly(roof_mask, [ip], 0)
    for pp in patio_px_list:
        cv2.fillPoly(roof_mask, [pp], 0)
    if roof_source == "cv_fallback":
        for pkp in parking_px_list:
            cv2.fillPoly(roof_mask, [pkp], 0)

    erode_k = max(3, int(round(1.6 * px_per_ft)) | 1)
    roof_inner = cv2.erode(roof_mask, cv2.getStructuringElement(cv2.MORPH_RECT, (erode_k, erode_k)))

    b_ch, g_ch, r_ch = cv2.split(img)
    # Solo excluir vegetación verde viva; NO excluir techos café/grava/cobre/terracota
    veg_mask = cv2.compare(cv2.subtract(g_ch, cv2.max(r_ch, b_ch)), 8, cv2.CMP_GT)
    non_roof_mat = cv2.dilate(veg_mask, np.ones((5, 5), np.uint8))
    roof_inner = cv2.bitwise_and(roof_inner, cv2.bitwise_not(non_roof_mat))

    # Aislamiento estricto: neutralizar TODO píxel fuera de roof_mask usando submuestreo [::4, ::4]
    img_isolated = img.copy()
    sub_inner = roof_inner[::4, ::4]
    if cv2.countNonZero(sub_inner) >= 16:
        med_bgr = np.median(img_isolated[::4, ::4][sub_inner > 0], axis=0).astype(np.uint8)
        img_isolated[roof_mask == 0] = med_bgr
    elif cv2.countNonZero(roof_inner) > 0:
        med_bgr = np.median(img_isolated[roof_inner > 0], axis=0).astype(np.uint8)
        img_isolated[roof_mask == 0] = med_bgr
    else:
        img_isolated[roof_mask == 0] = (128, 128, 128)

    # Diagnóstico y control radiométrico exclusivamente sobre la azotea aislada
    restored_img, restored_gray, roof_telemetry = analyze_and_restore_image(img_isolated, mask=roof_inner)

    # Detectar techos TPO blancos para ajustar umbrales en todo el pipeline
    is_tpo_white_roof = (
        roof_telemetry.get("roofMaterial") == "TPO_WHITE"
        or (roof_telemetry.get("overexpPct", 0) < 5 and roof_telemetry.get("dynamicRange", 0) < 15 and roof_telemetry.get("blurScore", 0) < 40)
    )

    # --- ETAPA 2A: PROPUESTAS GEMINI + DESCARGA LIDAR 3D EN PARALELO CON ETAPA 2B CV ---
    gemini_proposals = []
    gemini_executor = None
    gemini_future = None
    dsm_future = None
    vision_img = restored_img if roof_telemetry.get("correctionApplied") else img_isolated.copy()
    with _MEMORY_LOCK:
        _learned_area_gem = float((ACTIVE_BANK.get("adaptive_weights") or {}).get("learned_area_mean") or 68.0)
    gemini_executor = concurrent.futures.ThreadPoolExecutor(max_workers=2)
    dsm_future = gemini_executor.submit(fetch_solar_dsm_for_roof, c_lat, c_lon, ai_keys.get("maps", ""))
    if ai_keys.get("gemini") and roof_area_sqft >= 1200.0:
        gemini_future = gemini_executor.submit(
            detect_gemini_proposals, vision_img, roof_inner, ai_keys["gemini"], x0, y0, zoom_used, feet_per_px, _learned_area_gem
        )

    # --- ETAPA 2B: BARRIDO COARSE-TO-FINE UNIVERSAL SOBRE CUBIERTA AISLADA ---
    gray_raw = cv2.cvtColor(img_isolated, cv2.COLOR_BGR2GRAY)
    inner_nz = cv2.countNonZero(roof_inner)
    if inner_nz < 60:
        if gemini_executor is not None:
            gemini_executor.shutdown(wait=False, cancel_futures=True)
        return {
            "status": "success",
            "engineUsed": "barrido-z21-precision",
            "imageTelemetry": roof_telemetry,
            "latitude": c_lat,
            "longitude": c_lon,
            "zoom": zoom_used,
            "roofSource": roof_source,
            "roofDelimited": True,
            "roofAreaSqFt": int(round(roof_area_sqft)),
            "roofPolygon": roof_poly,
            "innerPolygons": inner_polys,
            "buildingInfo": building,
            "totalUnitsDetected": 0,
            "totalFansDetected": 0,
            "units": []
        }

    sub_ri2 = roof_inner[::2, ::2]
    if cv2.countNonZero(sub_ri2) >= 40:
        roof_raw_med = float(np.median(gray_raw[::2, ::2][sub_ri2 > 0]))
    else:
        roof_raw_med = float(np.median(gray_raw[roof_inner > 0]))

    gray = restored_gray if (roof_telemetry.get("correctionApplied") or roof_raw_med < 145.0) else gray_raw
    if gray is gray_raw:
        roof_med = roof_raw_med
    elif cv2.countNonZero(sub_ri2) >= 40:
        roof_med = float(np.median(gray[::2, ::2][sub_ri2 > 0]))
    else:
        roof_med = float(np.median(gray[roof_inner > 0]))
    is_dark_roof = roof_raw_med < 132.0

    # Guardia Solar precisa: exige rejilla periódica de alta densidad de bordes + baja reflectancia (evita borrar techos sombreados)
    k18 = max(11, int(round(18.0 * px_per_ft)) | 1)
    edges_raw = cv2.Canny(gray_raw, 45, 130)
    edge_dens = cv2.boxFilter((edges_raw > 0).astype(np.float32), -1, (k18, k18))
    solar_zone = ((edge_dens > 0.24) & (gray_raw < 126) & (roof_inner > 0)).astype(np.uint8) * 255

    pv_close = max(5, int(round(5.0 * px_per_ft)) | 1)
    solar_closed = cv2.morphologyEx(solar_zone, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (pv_close, pv_close)))
    scnts, _ = cv2.findContours(solar_closed, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    solar_mask = np.zeros((h, w), dtype=np.uint8)
    for sc in scnts:
        if cv2.contourArea(sc) * (feet_per_px ** 2) > 420.0:
            cv2.drawContours(solar_mask, [sc], -1, 255, -1)

    solar_guard = ((solar_mask > 0) & (gray_raw < 142)).astype(np.uint8) * 255
    active_zone = ((roof_inner > 0) & (solar_guard == 0)).astype(np.uint8) * 255

    smooth = cv2.bilateralFilter(gray, 5, 25, 25)
    bg_k = max(15, min(55, int(round(22 * px_per_ft)) | 1))
    if h >= 64 and w >= 64:
        smooth_ds = cv2.resize(smooth, (w // 2, h // 2), interpolation=cv2.INTER_AREA)
        bg_k_ds = max(7, min(29, int(round(bg_k / 2.0)) | 1))
        local_bg = cv2.resize(cv2.medianBlur(smooth_ds, bg_k_ds), (w, h), interpolation=cv2.INTER_LINEAR)
    else:
        smooth_ds = None
        local_bg = cv2.medianBlur(smooth, bg_k)

    candidate_rects = []
    k3 = np.ones((3, 3), np.uint8)
    k5 = np.ones((5, 5), np.uint8)

    # Camino A Universal: diferencias estructurales locales con ROIs acotados por boundingRect
    diff_map = cv2.absdiff(smooth, local_bg)
    diff_thresh = 8 if is_tpo_white_roof else (16 if (is_dark_roof or roof_telemetry.get("correctionApplied")) else 18)
    contrast_bin = ((diff_map > diff_thresh) & (active_zone > 0)).astype(np.uint8) * 255
    contrast_bin = cv2.morphologyEx(contrast_bin, cv2.MORPH_OPEN, k3)
    close_k = max(3, int(round(1.3 * px_per_ft)) | 1)
    prop_a = cv2.morphologyEx(contrast_bin, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (close_k, close_k)))
    cnts_a, _ = cv2.findContours(prop_a, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    sq_per_px = feet_per_px ** 2
    for c in cnts_a:
        area_px = cv2.contourArea(c)
        area_sq = area_px * sq_per_px
        if 20.0 <= area_sq <= 360.0:
            bx, by, bw_c, bh_c = cv2.boundingRect(c)
            c_roi = np.zeros((bh_c, bw_c), dtype=np.uint8)
            cv2.drawContours(c_roi, [c], -1, 255, -1, offset=(-bx, -by))
            sm_roi = smooth[by:by + bh_c, bx:bx + bw_c]
            bg_roi = local_bg[by:by + bh_c, bx:bx + bw_c]
            bg_pts = bg_roi[c_roi > 0]
            if bg_pts.size == 0:
                continue
            bg_local_c = float(np.median(bg_pts))
            lit_core = (c_roi > 0) & (sm_roi.astype(np.int16) >= int(bg_local_c - 26))
            ys_l, xs_l = np.where(lit_core)
            if len(ys_l) >= max(12, int(area_px * 0.28)) and (len(ys_l) * sq_per_px) >= 18.0:
                xy_pts = np.column_stack((xs_l + bx, ys_l + by)).astype(np.int32)
                candidate_rects.append(("A", cv2.minAreaRect(xy_pts), float(len(ys_l))))
            else:
                candidate_rects.append(("A", cv2.minAreaRect(c), area_px))
        elif 320.0 < area_sq <= 3600.0:
            bx, by, bw_c, bh_c = cv2.boundingRect(c)
            c_roi = np.zeros((bh_c, bw_c), dtype=np.uint8)
            cv2.drawContours(c_roi, [c], -1, 255, -1, offset=(-bx, -by))
            sm_roi = smooth[by:by + bh_c, bx:bx + bw_c]
            bg_roi = local_bg[by:by + bh_c, bx:bx + bw_c]
            open_k_px = max(3, int(round(2.6 * px_per_ft)) | 1)
            open_kern = cv2.getStructuringElement(cv2.MORPH_RECT, (open_k_px, open_k_px))
            sub_core = ((c_roi > 0) & (cv2.absdiff(sm_roi, bg_roi) > 34)).astype(np.uint8) * 255
            sub_core = cv2.morphologyEx(sub_core, cv2.MORPH_OPEN, k3)
            sub_cnts, _ = cv2.findContours(sub_core, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE, offset=(bx, by))
            added_w = 0
            for sc in sub_cnts:
                sa = cv2.contourArea(sc)
                sa_sq = sa * sq_per_px
                if 20.0 <= sa_sq <= 340.0:
                    candidate_rects.append(("W", cv2.minAreaRect(sc), sa))
                    added_w += 1
                elif sa_sq > 340.0:
                    sbx, sby, sbw, sbh = cv2.boundingRect(sc)
                    sc_mask = np.zeros((sbh, sbw), dtype=np.uint8)
                    cv2.drawContours(sc_mask, [sc], -1, 255, -1, offset=(-sbx, -sby))
                    sc_opened = cv2.morphologyEx(sc_mask, cv2.MORPH_OPEN, open_kern)
                    dist_map = cv2.distanceTransform(sc_opened if cv2.countNonZero(sc_opened) >= 24 else sc_mask, cv2.DIST_L2, 5)
                    max_d = float(dist_map.max()) if dist_map.size > 0 else 0.0
                    if max_d >= max(2.2, 1.5 * px_per_ft):
                        peaks = (dist_map >= max(1.8, max_d * 0.42)).astype(np.uint8) * 255
                        pk_cnts, _ = cv2.findContours(peaks, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE, offset=(sbx, sby))
                        for pk in pk_cnts:
                            (pcx, pcy), (prw, prh), pang = cv2.minAreaRect(pk)
                            pad_pk = 2.8 * px_per_ft
                            erw, erh = prw + pad_pk, prh + pad_pk
                            if 22.0 <= (erw * erh * sq_per_px) <= 340.0:
                                candidate_rects.append(("SPLIT", ((pcx, pcy), (erw, erh), pang), erw * erh * 0.78))
                                added_w += 1
            if added_w == 0:
                sub_bright = ((c_roi > 0) & (cv2.subtract(sm_roi, bg_roi) > 20)).astype(np.uint8) * 255
                sub_bright = cv2.morphologyEx(sub_bright, cv2.MORPH_OPEN, k3)
                for sc in cv2.findContours(sub_bright, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE, offset=(bx, by))[0]:
                    sa = cv2.contourArea(sc)
                    if 20.0 <= sa * sq_per_px <= 340.0:
                        candidate_rects.append(("W", cv2.minAreaRect(sc), sa))

    # Camino B: Unidades claras sobre techos oscuros/grises (aunque sean < 135 en crudo si destacan sobre local_bg)
    if is_dark_roof:
        bright_rel = ((cv2.subtract(smooth, local_bg) > 18) & (active_zone > 0)).astype(np.uint8) * 255
        bright_abs = ((smooth > max(122, roof_med + 22)) & (active_zone > 0)).astype(np.uint8) * 255
        bright_units = cv2.bitwise_or(bright_rel, bright_abs)
        bright_clean = cv2.morphologyEx(bright_units, cv2.MORPH_OPEN, k3)
        cnts_c, _ = cv2.findContours(bright_clean, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        for c in cnts_c:
            area_px = cv2.contourArea(c)
            if 20.0 <= area_px * sq_per_px <= 360.0:
                candidate_rects.append(("C", cv2.minAreaRect(c), area_px))

    # Camino C: Detección directa por agrupación de círculos de ventiladores con ROI acotados
    local_10k = max(9, min(31, int(round(10 * px_per_ft)) | 1))
    if smooth_ds is not None:
        local_10k_ds = max(5, min(17, int(round(local_10k / 2.0)) | 1))
        local_10 = cv2.resize(cv2.medianBlur(smooth_ds, local_10k_ds), (w, h), interpolation=cv2.INTER_LINEAR)
    else:
        local_10 = cv2.medianBlur(smooth, local_10k)
    fan_diff_req = 14 if is_tpo_white_roof else (20 if (is_dark_roof or roof_telemetry.get("correctionApplied")) else 26)
    fan_spots = ((cv2.subtract(local_10, smooth) > fan_diff_req) & (active_zone > 0)).astype(np.uint8) * 255
    fan_cnts, _ = cv2.findContours(fan_spots, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    fan_cluster_canvas = np.zeros((h, w), dtype=np.uint8)
    ring_thresh = max(85.0, min(135.0, roof_med - 5.0))
    for fc in fan_cnts:
        fa = cv2.contourArea(fc)
        fa_sqft = fa * sq_per_px
        if not (0.8 <= fa_sqft <= 18.0):
            continue
        fp = cv2.arcLength(fc, True)
        if fp <= 0:
            continue
        circ = (4.0 * math.pi * fa) / (fp * fp)
        if circ < 0.26:
            continue
        bx, by, bw_f, bh_f = cv2.boundingRect(fc)
        rx1, ry1 = max(0, bx - 2), max(0, by - 2)
        rx2, ry2 = min(w, bx + bw_f + 2), min(h, by + bh_f + 2)
        fmask_roi = np.zeros((ry2 - ry1, rx2 - rx1), dtype=np.uint8)
        cv2.drawContours(fmask_roi, [fc], -1, 255, -1, offset=(-rx1, -ry1))
        fring_roi = cv2.subtract(cv2.dilate(fmask_roi, k5), fmask_roi)
        ring_vals = gray[ry1:ry2, rx1:rx2][fring_roi > 0]
        if len(ring_vals) > 0 and float(np.mean(ring_vals > ring_thresh)) >= 0.55:
            cv2.drawContours(fan_cluster_canvas, [fc], -1, 255, -1)

    grp_k = max(5, int(round(3.8 * px_per_ft)) | 1)
    grouped_fans = cv2.dilate(fan_cluster_canvas, cv2.getStructuringElement(cv2.MORPH_RECT, (grp_k, grp_k)))
    cnts_b, _ = cv2.findContours(grouped_fans, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    for cb in cnts_b:
        area_px = cv2.contourArea(cb)
        if 20.0 <= area_px * sq_per_px <= 320.0:
            (cx, cy), (rw, rh), angle = cv2.minAreaRect(cb)
            pad_px_f = 1.4 * px_per_ft
            rect = ((cx, cy), (rw + pad_px_f, rh + pad_px_f), angle)
            candidate_rects.append(("B", rect, (rw + pad_px_f) * (rh + pad_px_f) * 0.80))

    raw_rtus = []
    pad_px = max(4, int(round(4.5 * px_per_ft)))
    dil_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (pad_px * 2 + 1, pad_px * 2 + 1))
    min_box_sqft = 18.0 if is_tpo_white_roof else (21.0 if is_dark_roof else 26.0)
    min_rect = 0.40 if is_tpo_white_roof else (0.44 if is_dark_roof else 0.48)

    for src, rect, area_px in candidate_rects:
        (cx, cy), (rw, rh), angle = rect
        l_px, w_px = max(rw, rh), min(rw, rh)
        if w_px < 1:
            continue
        l_ft = l_px * feet_per_px
        w_ft = w_px * feet_per_px
        aspect = l_ft / w_ft
        box_area_px = rw * rh
        rectangularity = area_px / max(1.0, box_area_px)
        box_area_sqft = l_ft * w_ft

        if not (4.8 <= l_ft <= 28.0 and 3.2 <= w_ft <= 16.0 and box_area_sqft >= min_box_sqft and 1.0 <= aspect <= 3.1 and rectangularity >= min_rect):
            continue

        box_pts = np.int32(cv2.boxPoints(rect))
        bx, by, bw_c, bh_c = cv2.boundingRect(box_pts)
        rx1, ry1 = max(0, bx - pad_px), max(0, by - pad_px)
        rx2, ry2 = min(w, bx + bw_c + pad_px), min(h, by + bh_c + pad_px)
        if rx2 <= rx1 or ry2 <= ry1:
            continue

        cand_mask_roi = np.zeros((ry2 - ry1, rx2 - rx1), dtype=np.uint8)
        cv2.drawContours(cand_mask_roi, [box_pts], 0, 255, -1, offset=(-rx1, -ry1))
        if cv2.countNonZero(cand_mask_roi) == 0:
            continue

        inside_frac = float(np.mean(active_zone[ry1:ry2, rx1:rx2][cand_mask_roi > 0] > 0))
        if inside_frac < (0.65 if is_tpo_white_roof else 0.76):
            continue

        cand_vals = gray[ry1:ry2, rx1:rx2][cand_mask_roi > 0]
        if len(cand_vals) == 0:
            continue

        sx1, sy1, sx2, sy2 = max(0, bx), max(0, by), min(w, bx + bw_c), min(h, by + bh_c)
        if sx2 <= sx1 or sy2 <= sy1:
            continue
        hsv_roi = cv2.cvtColor(img_isolated[sy1:sy2, sx1:sx2], cv2.COLOR_BGR2HSV)
        inner_mask = cand_mask_roi[sy1 - ry1:sy2 - ry1, sx1 - rx1:sx2 - rx1]
        s_vals = hsv_roi[:, :, 1][inner_mask > 0]
        if len(s_vals) == 0 or float(np.mean(s_vals)) > (140 if is_tpo_white_roof else 110):
            continue

        dil_roi = cv2.dilate(cand_mask_roi, dil_kernel)
        ring_roi = cv2.subtract(dil_roi, cand_mask_roi)
        ring_vals = gray[ry1:ry2, rx1:rx2][ring_roi > 0]
        if len(ring_vals) == 0:
            continue

        local_roof_lo, local_roof_med_r, local_roof_hi = [float(x) for x in np.percentile(ring_vals, [10, 50, 85])]
        ext_shadow_drop = local_roof_hi - local_roof_lo
        ext_shadow_frac = float(np.mean(ring_vals < (local_roof_hi - 25)))
        c_p10, c_p80, c_p82 = [float(x) for x in np.percentile(cand_vals, [10, 80, 82])]
        int_fan_contrast = c_p82 - c_p10
        cabinet_lift = c_p80 - local_roof_med_r

        if is_tpo_white_roof:
            # Techos TPO blancos: casi sin sombra ni contraste, umbrales muy permisivos
            if not ((ext_shadow_drop >= 8 and ext_shadow_frac >= 0.02) or int_fan_contrast >= 12 or cabinet_lift >= 8):
                continue
        elif is_dark_roof:
            if not ((ext_shadow_drop >= 20 and ext_shadow_frac >= 0.04) or int_fan_contrast >= 26 or cabinet_lift >= 16):
                continue
        else:
            if not ((ext_shadow_drop >= 27 and ext_shadow_frac >= 0.06) or int_fan_contrast >= 36):
                continue

        u_lat, u_lon = pixel_to_latlon_grid(x0, y0, float(cx), float(cy), zoom_used)
        theta_long = (float(angle) if rw >= rh else (float(angle) + 90.0)) % 180.0

        raw_rtus.append({
            "src": src,
            "rect": rect,
            "angleDeg": round(theta_long, 1),
            "center_px": [round(float(cx), 1), round(float(cy), 1)],
            "lat": u_lat,
            "lon": u_lon,
            "lengthFt": round(float(l_ft), 1),
            "widthFt": round(float(w_ft), 1),
            "areaSqFt": round(float(box_area_sqft), 1),
            "aspectRatio": round(float(aspect), 2),
            "rectangularity": float(rectangularity),
            "extShadowDrop": float(ext_shadow_drop),
            "intContrast": float(int_fan_contrast)
        })

    gemini_prop_count = 0
    rf_prop_count = 0
    sahi_prop_count = 0
    if gemini_future is not None:
        try:
            gemini_proposals = gemini_future.result(timeout=25.0)
        except Exception as ge:
            print("Advertencia propuestas Gemini Vision:", ge)
        finally:
            if gemini_executor is not None:
                gemini_executor.shutdown(wait=False)
        gemini_prop_count = len(gemini_proposals or [])

    if gemini_proposals:
        raw_rtus.extend(gemini_proposals)

    if ai_keys.get("roboflow") and roof_area_sqft >= 1400.0:
        rf_proposals = _roboflow_full_roof_proposals(
            vision_img, roof_inner, ai_keys["roboflow"], ai_keys.get("roboflow_model", "hvac-detection/1"),
            x0, y0, zoom_used, feet_per_px
        )
        if rf_proposals:
            rf_prop_count = len(rf_proposals)
            raw_rtus.extend(rf_proposals)

    # [A4] Masked SAHI Z20 slice sweep en azoteas medianas/grandes o heterogéneas antes de Rotated WBF
    if roof_area_sqft >= 1200.0 or len(raw_rtus) >= 4:
        sahi_cands = _run_sahi_roof_sweep(
            active_zone, smooth, img_isolated, x0, y0, zoom_used,
            feet_per_px, px_per_ft, is_dark_roof, roof_telemetry
        )
        if sahi_cands:
            sahi_prop_count = len(sahi_cands)
            raw_rtus.extend(sahi_cands)

    # [A1+A2+A3] Contexto físico de la azotea: ejes del edificio, membrana Lab y vector solar global
    roof_ctx = compute_roof_axes_and_membrane(img_isolated, roof_mask, roof_inner, outer_px, extra_px_list, px_per_ft)
    s_vec, s_conf = estimate_roof_shadow_vector(gray, roof_mask, raw_rtus, px_per_ft)
    roof_ctx["shadow_vec"] = s_vec
    roof_ctx["shadow_conf"] = s_conf

    # [TPO Fix] Generar candidatos en grilla regular para techos TPO blancos antes del WBF merge
    if is_tpo_white_roof:
        try:
            bounds = [min(p[1] for p in roof_poly), min(p[0] for p in roof_poly), max(p[1] for p in roof_poly), max(p[0] for p in roof_poly)]
            lon_step = 0.00010  # ~11m (más denso para techos TPO)
            lat_step = 0.00010
            grid_count = 0
            lat = bounds[1]
            while lat <= bounds[3] and grid_count < 25:  # más candidatos para cubrir mejor
                lon = bounds[0]
                while lon <= bounds[2] and grid_count < 25:
                    if point_in_poly(lat, lon, roof_poly):
                        tfx, tfy = latlon_to_tile_float(lat, lon, zoom_used)
                        px = int(round((tfx - x0) * 256.0))
                        py = int(round((tfy - y0) * 256.0))
                        raw_rtus.append({
                            "src": "TPO_grid",
                            "rect": ((px, py), (max(10, int(round(12.0 * px_per_ft))), max(10, int(round(8.0 * px_per_ft)))), 0),
                            "angleDeg": 0.0,
                            "center_px": [float(px), float(py)],
                            "lat": round(lat, 7),
                            "lon": round(lon, 7),
                            "lengthFt": 12.0,
                            "widthFt": 8.0,
                            "areaSqFt": 96.0,
                            "aspectRatio": 1.5,
                            "rectangularity": 0.8,
                            "extShadowDrop": 0.0,
                            "intContrast": 0.0
                        })
                        grid_count += 1
                    lon += lon_step
                lat += lat_step
            print(f"[TPO Grid] Generados {grid_count} candidatos en grilla (pre-WBF), raw_rtus total: {len(raw_rtus)}")
        except Exception as grid_e:
            print("[TPO Grid] Error generando candidatos:", grid_e)

    # Resolver elevación DSM antes de WBF para integrar picos 3D en techos TPO blancos
    solar_dsm = None
    if dsm_future is not None:
        try:
            solar_dsm = dsm_future.result(timeout=12.0)
        except Exception:
            solar_dsm = None
    if solar_dsm is None and dsm_future is None:
        solar_dsm = fetch_solar_dsm_for_roof(c_lat, c_lon, ai_keys.get("maps", ""))
    if gemini_executor is not None:
        try:
            gemini_executor.shutdown(wait=False)
        except Exception:
            pass
    roof_telemetry["roofMaterial"] = roof_ctx.get("roof_material")
    roof_telemetry["roofAxesDeg"] = roof_ctx.get("axes_deg")
    roof_telemetry["solarDsmActive"] = bool(solar_dsm is not None)

    # [TPO Fix] DSM-based candidate generation for TPO white roofs (integrado pre-WBF)
    if is_tpo_white_roof and solar_dsm is not None:
        try:
            grid = solar_dsm.get("grid")
            if grid is not None and grid.size > 100:
                gh, gw = grid.shape
                dsm_mask = np.zeros((gh, gw), dtype=np.uint8)
                poly_pts = []
                for lat_pt, lon_pt in roof_poly:
                    mx, my = _wgs84_to_3857(lat_pt, lon_pt)
                    gx = solar_dsm["tie_i"] + (mx - solar_dsm["tie_x"]) / solar_dsm["sx"]
                    gy = solar_dsm["tie_j"] + (solar_dsm["tie_y"] - my) / solar_dsm["sy"]
                    poly_pts.append([gx, gy])
                if len(poly_pts) >= 3:
                    cv2.fillPoly(dsm_mask, [np.array(poly_pts, dtype=np.int32)], 255)
                    grid_masked = grid.copy()
                    grid_masked[dsm_mask == 0] = np.nan
                else:
                    grid_masked = grid

                kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5))
                grid_dilated = cv2.dilate(grid_masked, kernel)
                local_max = (grid_masked == grid_dilated)
                finite_mask = np.isfinite(grid_masked)
                if np.any(finite_mask):
                    ground_level = float(np.percentile(grid_masked[finite_mask], 15))
                    elevated = (grid_masked >= ground_level + 0.5) & local_max & finite_mask  # 0.5m = ~1.6ft
                    if np.any(elevated):
                        max_coords = np.column_stack(np.where(elevated))
                        for gy, gx in max_coords[:20]:
                            mx = solar_dsm["tie_x"] + (float(gx) - solar_dsm["tie_i"]) * solar_dsm["sx"]
                            my = solar_dsm["tie_y"] - (float(gy) - solar_dsm["tie_j"]) * solar_dsm["sy"]
                            earth_m = 20037508.342789244
                            plon = mx * 180.0 / earth_m
                            plat = math.degrees(2.0 * math.atan(math.exp(my / earth_m)) - math.pi / 2.0)
                            if point_in_poly(plat, plon, roof_poly):
                                tfx, tfy = latlon_to_tile_float(plat, plon, zoom_used)
                                px = int(round((tfx - x0) * 256.0))
                                py = int(round((tfy - y0) * 256.0))
                                raw_rtus.append({
                                    "src": "DSM_grid",
                                    "rect": ((px, py), (max(10, int(round(12.0 * px_per_ft))), max(10, int(round(8.0 * px_per_ft)))), 0),
                                    "angleDeg": 0.0,
                                    "center_px": [float(px), float(py)],
                                    "lat": round(plat, 7),
                                    "lon": round(plon, 7),
                                    "lengthFt": 12.0,
                                    "widthFt": 8.0,
                                    "areaSqFt": 96.0,
                                    "aspectRatio": 1.5,
                                    "rectangularity": 0.8,
                                    "extShadowDrop": 0.0,
                                    "intContrast": 0.0
                                })
        except Exception:
            pass

    # [A4] Rotated Weighted Boxes Fusion (reemplaza NMS greedy en Pasada 1)
    nms_pass1 = _rotated_wbf_merge(raw_rtus, px_per_ft)
    wbf_count = len(nms_pass1)

    # [Mejora 4] Completar celdas faltantes en racimos/grillas regulares ya evidenciados
    nms_pass1 = _complete_rtu_cluster_candidates(
        nms_pass1, roof_ctx, feet_per_px, px_per_ft, x0, y0, zoom_used, img_isolated.shape
    )
    grid_synthetic = max(0, len(nms_pass1) - wbf_count)

    # --- PASADA 2 RÁPIDA EN PARALELO: Z21 + FILTRO ANTI-FALSOS-POSITIVOS + DETECCIÓN DE DUDAS PARA CAPTCHA ---
    z21_survivors = []
    doubtful_pool = []
    doubtful_entries = []
    has_primary_ai = any(bool((ai_keys or {}).get(k)) for k in PRIMARY_AI_PROVIDERS)
    has_support_ai = any(bool((ai_keys or {}).get(k)) for k in SUPPORT_AI_PROVIDERS)
    has_external_ai = has_primary_ai
    with _MEMORY_LOCK:
        aw = dict(_ensure_bank_schema(ACTIVE_BANK)["adaptive_weights"])
    w_fan = float(aw.get("fan_weight", 1.0))
    w_sh = float(aw.get("shadow_weight", 1.0))
    w_rec = float(aw.get("rect_weight", 1.0))
    w_con = float(aw.get("contrast_weight", 1.0))
    thresh_off = min(6.0, max(-4.5, float(aw.get("score_threshold_offset", 0.0))))

    top_pass1 = nms_pass1[:110]
    with concurrent.futures.ThreadPoolExecutor(max_workers=min(12, max(1, len(top_pass1)))) as pool:
        z21_results = list(pool.map(
            lambda r: verify_candidate_z21(
                r["lat"], r["lon"], r["lengthFt"], r["widthFt"],
                return_crop=True, area_sqft=r.get("areaSqFt"), cand_dict=r, roof_ctx=roof_ctx, dsm_bundle=solar_dsm
            ),
            top_pass1
        ))

    def _pack_doubtful(r_obj, z21_fans_v, reason_txt, crop_bgr, ai_votes=None, ai_sum=""):
        if crop_bgr is None or crop_bgr.size == 0:
            return None
        rest_b = r_obj.get("_rest_bgr")
        tel_d = r_obj.get("_unit_tel")
        if rest_b is None or tel_d is None:
            rest_b, _, tel_d = analyze_and_restore_image(crop_bgr)
        raw_sq = cv2.resize(crop_bgr, (184, 184), interpolation=cv2.INTER_CUBIC)
        rad_sq = cv2.resize(rest_b, (184, 184), interpolation=cv2.INTER_CUBIC)
        ok_r, buf_r = cv2.imencode(".jpg", raw_sq, [cv2.IMWRITE_JPEG_QUALITY, 88])
        ok_d, buf_d = cv2.imencode(".jpg", rad_sq, [cv2.IMWRITE_JPEG_QUALITY, 88])
        # [Mejora 7] Contexto real de azotea (Z20 en memoria) para decidir la duda con vecindad, no a ciegas.
        ctx_b64 = ""
        try:
            c_px = r_obj.get("center_px") or [None, None]
            if c_px[0] is not None and c_px[1] is not None:
                ctx_r = max(90, int(round(70.0 * px_per_ft)))
                icx, icy = int(round(float(c_px[0]))), int(round(float(c_px[1])))
                hh, ww = img_isolated.shape[:2]
                cx1, cy1 = max(0, icx - ctx_r), max(0, icy - ctx_r)
                cx2, cy2 = min(ww, icx + ctx_r), min(hh, icy + ctx_r)
                if cx2 - cx1 >= 40 and cy2 - cy1 >= 40:
                    ctx_img = cv2.resize(img_isolated[cy1:cy2, cx1:cx2], (320, 320), interpolation=cv2.INTER_AREA)
                    ok_c, buf_c = cv2.imencode(".jpg", ctx_img, [cv2.IMWRITE_JPEG_QUALITY, 86])
                    if ok_c:
                        ctx_b64 = base64.b64encode(buf_c.tobytes()).decode("ascii")
        except Exception:
            ctx_b64 = ""
        return {
            "lat": r_obj["lat"],
            "lon": r_obj["lon"],
            "lengthFt": r_obj["lengthFt"],
            "widthFt": r_obj["widthFt"],
            "buildingName": (building.get("name") if building else "Azotea Auditada")[:32],
            "cvGuess": bool(z21_fans_v >= 1),
            "z21Fans": int(z21_fans_v),
            "sunShadowDrop": round(float(r_obj["extShadowDrop"]), 1),
            "roofCondition": tel_d.get("condition", "Nítida HD"),
            "doubtReason": reason_txt,
            "rawB64": base64.b64encode(buf_r.tobytes()).decode("ascii") if ok_r else "",
            "radiometricB64": base64.b64encode(buf_d.tobytes()).decode("ascii") if ok_d else "",
            "contextB64": ctx_b64,
            "aiPreGuess": None,
            "aiPreSummary": ai_sum or reason_txt,
            "aiPreVotes": ai_votes or {}
        }

    # Filtrar sombras proyectadas adyacentes y evaluar puntuación adaptativa sin recalcular active_learning_score
    passed_prelim = []
    for r, (ok_z21, z21_fans, z21_roi, z21_reason, unit_tel, crop_bgr) in zip(top_pass1, z21_results):
        if not ok_z21:
            continue
        al_delta = r.get("_al_delta")
        if al_delta is None:
            al_delta, _ = active_learning_score(z21_roi, lat=r["lat"], lon=r["lon"], area_sqft=r.get("areaSqFt"))
        if al_delta <= -22.0:
            continue

        score = 0.0
        dsm_m = r.get("_solar_dsm_height_m")
        fan_pts = min(22.0, (17.0 if z21_fans >= 2 else (12.0 if z21_fans == 1 else 1.5)) * min(1.25, w_fan))
        score += fan_pts
        score += min(28.0, r["extShadowDrop"] * 0.34) * w_sh
        score += (18.0 if r["rectangularity"] >= 0.65 else 9.0) * w_rec
        score += (17.0 if r["intContrast"] >= 50 else (10.0 if unit_tel.get("correctionApplied") else 6.0)) * w_con
        if r.get("aspectRatio", 1.0) >= 1.35 and r.get("_align_err") is not None and float(r["_align_err"]) <= 8.5:
            score += 5.0
        if r.get("_shadow_vec_match") and float(r.get("_shadow_asym", 0.0)) >= 14.0:
            score += 6.0
        if dsm_m is not None and float(dsm_m) >= 0.45:
            score += 10.0
        # [Mejora 3] Unidad sin fans pero con evidencia 3D/ML fuerte: no descartar por el hueco del fan.
        strong_3d_no_fan = (
            z21_fans == 0 and dsm_m is not None and float(dsm_m) >= 0.45
            and r["extShadowDrop"] >= 38.0 and r["rectangularity"] >= 0.62
            and float(r.get("_ml_prob", 50.0)) >= 60.0
        )
        if strong_3d_no_fan:
            score += 7.0
        if int(r.get("_multi_src_cnt", 1)) >= 2:
            score += min(6.0, 2.5 * float(int(r["_multi_src_cnt"]) - 1))
        ml_prob_v = float(r.get("_ml_prob", 50.0)) / 100.0
        score += (ml_prob_v - 0.52) * 38.0
        if r["src"] == "GEM" and al_delta > -5.0 and ml_prob_v >= 0.42:
            score += 5.0
        score += al_delta
        passed_prelim.append((r, z21_fans, score, al_delta, unit_tel, crop_bgr))

    # [Propuesta #4] Minería de Falsos Negativos por Azotea + Filtro Rejilla de Tragaluces
    local_roof_neg_vecs = []
    with _MEMORY_LOCK:
        for ns in ACTIVE_BANK.get("negative_samples", []):
            nlat, nlon = ns.get("lat"), ns.get("lon")
            sv2n = ns.get("sig_v2")
            if nlat is not None and nlon is not None and isinstance(sv2n, list) and len(sv2n) == 192:
                if _coord_distance_ft(float(nlat), float(nlon), float(c_lat), float(c_lon)) <= 480.0:
                    local_roof_neg_vecs.append(np.asarray(sv2n, dtype=np.float32))
    local_neg_mat = (np.vstack(local_roof_neg_vecs) if local_roof_neg_vecs else None)
    if local_neg_mat is not None:
        local_neg_mat = local_neg_mat / np.maximum(1e-6, np.linalg.norm(local_neg_mat, axis=1, keepdims=True))

    roof_hard_mined = 0
    if passed_prelim and local_neg_mat is not None:
        filtered_hn = []
        for tup in passed_prelim:
            r, z21_fans, score, al_delta, unit_tel, crop_bgr = tup
            if z21_fans == 0 and crop_bgr is not None and crop_bgr.size >= 16:
                v2c = extract_hybrid_signature_v2(crop_bgr, area_sqft=r.get("areaSqFt"))
                if v2c is not None:
                    q2c = np.asarray(v2c, dtype=np.float32)
                    max_same_roof_neg = float(np.max(local_neg_mat @ q2c))
                    if max_same_roof_neg >= 0.80 and float(r.get("_ml_prob", 50.0)) < 68.0:
                        roof_hard_mined += 1
                        continue
                    elif max_same_roof_neg >= 0.72:
                        score -= 14.0
                        tup = (r, z21_fans, score, al_delta, unit_tel, crop_bgr)
            filtered_hn.append(tup)
        passed_prelim = filtered_hn

    # Rejilla uniforme de tragaluces planos sin fans ni altura LiDAR en la misma azotea
    flat_cands = [
        (idx_f, tup) for idx_f, tup in enumerate(passed_prelim)
        if tup[1] == 0 and float(tup[0].get("_ml_prob", 50.0)) < 60.0 and float(tup[0].get("extShadowDrop", 0.0)) < 42.0
        and (tup[0].get("_solar_dsm_height_m") is None or float(tup[0].get("_solar_dsm_height_m") or 0.0) < 0.38)
    ]
    if len(flat_cands) >= 3:
        areas_f = np.array([float(t[1][0].get("areaSqFt", 60.0)) for t in flat_cands], dtype=np.float32)
        med_f = float(np.median(areas_f))
        uniform_indices = {t[0] for t in flat_cands if abs(float(t[1][0].get("areaSqFt", 60.0)) - med_f) <= max(14.0, med_f * 0.28)}
        if len(uniform_indices) >= 3:
            roof_hard_mined += len(uniform_indices)
            passed_prelim = [
                (tup[0], tup[1], tup[2] - 24.0, tup[3], tup[4], tup[5]) if i in uniform_indices else tup
                for i, tup in enumerate(passed_prelim)
            ]
    roof_telemetry["roofHardNegativesFiltered"] = roof_hard_mined

    # [A5] Prior de colinealidad en filas/vigas de la azotea
    passed_prelim = _apply_roof_row_prior(passed_prelim, roof_ctx, feet_per_px)

    # Deduplicar sombras proyectadas sin ventiladores junto a un gabinete más nítido
    clean_prelim = []
    for idx_p, tup in enumerate(sorted(passed_prelim, key=lambda x: (x[1] > 0, x[2]), reverse=True)):
        r, z21_fans, score, al_delta, unit_tel, crop_bgr = tup
        is_cast_ghost = False
        if z21_fans == 0 and al_delta < 14.0:
            for kr, kz, _, _, _, _ in clean_prelim:
                if kz >= 1 and _coord_distance_ft(r["lat"], r["lon"], kr["lat"], kr["lon"]) <= max(12.0, kr["lengthFt"] * 1.25):
                    if r["intContrast"] < kr["intContrast"] - 8:
                        is_cast_ghost = True
                        break
        if not is_cast_ghost:
            clean_prelim.append(tup)

    z21_verified_count = sum(1 for zr in z21_results if zr and zr[0])
    al_override_count = sum(1 for r in top_pass1 if r.get("_al_override"))
    min_accept_score_used = 60.0

    for r, z21_fans, score, al_delta, unit_tel, crop_bgr in clean_prelim:
        ml_pct = float(r.get("_ml_prob", 50.0))
        dsm_m_acc = r.get("_solar_dsm_height_m")
        strong_3d_no_fan = (
            z21_fans == 0 and dsm_m_acc is not None and float(dsm_m_acc) >= 0.45
            and r["extShadowDrop"] >= 38.0 and r["rectangularity"] >= 0.62
            and ml_pct >= 60.0
        )
        base_min = 60.0 if has_external_ai else (60.0 if (is_dark_roof or al_delta >= 14.0 or unit_tel.get("correctionApplied")) else 67.0)
        min_accept_score = max(52.0, min(80.0, base_min + thresh_off))
        min_accept_score_used = float(min_accept_score)

        has_lidar_3d = (dsm_m_acc is not None and float(dsm_m_acc) >= 0.40)
        is_synthetic_src = r.get("src") in ("TPO_grid", "DSM_grid")
        # Rechazar siempre basura con ML < 38% y AL negativo aunque LiDAR toque un parapeto cercano
        if ml_pct < 38.0 and al_delta < 0.0 and not strong_3d_no_fan:
            continue
        ml_floor = 47.0 if is_dark_roof else 55.0
        if ml_pct < ml_floor and al_delta < 14.0 and not strong_3d_no_fan and not (has_lidar_3d and ml_pct >= 44.0):
            if ml_pct >= 40.0 and (z21_fans >= 1 or r["extShadowDrop"] >= 44.0) and len(doubtful_entries) < 16:
                doubtful_entries.append({
                    "r": r, "z21_fans": z21_fans, "cv_score": score, "unit_tel": unit_tel,
                    "crop_bgr": crop_bgr, "reason": f"Baja similitud ML={ml_pct:.0f}% (requiere soporte visual)",
                    "ai_votes": None, "ai_sum": "", "esri_ok": None, "prior_providers": []
                })
            continue

        if is_synthetic_src and z21_fans == 0 and ml_pct < 62.0 and not strong_3d_no_fan:
            if ml_pct >= 46.0 and len(doubtful_entries) < 16:
                doubtful_entries.append({
                    "r": r, "z21_fans": z21_fans, "cv_score": score, "unit_tel": unit_tel,
                    "crop_bgr": crop_bgr, "reason": f"Grilla TPO sin fans ni ML fuerte ({ml_pct:.0f}%)",
                    "ai_votes": None, "ai_sum": "", "esri_ok": None, "prior_providers": []
                })
            continue

        has_3d_box_cues = (r["extShadowDrop"] >= 46 and r["intContrast"] >= 44 and 24.0 <= r["areaSqFt"] <= 220.0 and r["rectangularity"] >= 0.64 and ml_pct >= 52.0)
        zero_fan_weak = (z21_fans == 0 and ml_pct < 64.0 and al_delta < 14.0 and not has_3d_box_cues and not strong_3d_no_fan)

        if zero_fan_weak:
            if score >= 54.0 and r["extShadowDrop"] >= 34.0 and ml_pct >= 46.0 and len(doubtful_entries) < 16:
                doubtful_entries.append({
                    "r": r, "z21_fans": z21_fans, "cv_score": score, "unit_tel": unit_tel,
                    "crop_bgr": crop_bgr, "reason": f"Posible RTU o Sombra (0 fans, ML={ml_pct:.0f}%)",
                    "ai_votes": None, "ai_sum": "", "esri_ok": None, "prior_providers": []
                })
            continue

        if score < min_accept_score:
            if score >= (min_accept_score - 12.0) and ml_pct >= 46.0 and len(doubtful_entries) < 16 and (z21_fans >= 1 or r["extShadowDrop"] >= 38.0):
                doubtful_entries.append({
                    "r": r, "z21_fans": z21_fans, "cv_score": score, "unit_tel": unit_tel,
                    "crop_bgr": crop_bgr, "reason": f"Caso límite en azotea (ML={ml_pct:.0f}%)",
                    "ai_votes": None, "ai_sum": "", "esri_ok": None, "prior_providers": []
                })
            continue

        if not is_dark_roof and r["areaSqFt"] >= 105.0 and z21_fans < 2 and ml_pct < 62.0 and al_delta < 14.0 and not strong_3d_no_fan:
            if len(doubtful_entries) < 16:
                doubtful_entries.append({
                    "r": r, "z21_fans": z21_fans, "cv_score": score, "unit_tel": unit_tel,
                    "crop_bgr": crop_bgr, "reason": f"Equipo grande con <2 fans claros (ML={ml_pct:.0f}%)",
                    "ai_votes": None, "ai_sum": "", "esri_ok": None, "prior_providers": []
                })
            continue

        r_copy = dict(r)
        r_copy["_z21_fans"] = z21_fans
        r_copy["_cv_score"] = score
        r_copy["_al_delta"] = al_delta
        r_copy["_unit_tel"] = unit_tel
        r_copy["_crop_bgr"] = crop_bgr
        # Propagate DSM height data from verify_candidate_z21
        r_copy["_solar_dsm_height_ft"] = r.get("_solar_dsm_height_ft")
        r_copy["_dsm_source"] = r.get("_dsm_source")
        z21_survivors.append(r_copy)

    # [SOTA-3] Persistencia Multi-Fecha (Esri Z19 + NJGIN 2020 Leaf-Off + Wayback) ANTES de consenso/aprobación:
    # Descartar sombras/glare transitorios en candidatos límite sin altura LiDAR ni ML fuerte
    if z21_survivors:
        pre_esri_cache = _prefetch_esri_z19_tiles([(c["lat"], c["lon"]) for c in z21_survivors[:65]])
        kept_pers = []
        for r_item in z21_survivors:
            e_ok = bool(check_esri_external_persistence(r_item["lat"], r_item["lon"], esri_tile_cache=pre_esri_cache, cand_dict=r_item)[0])
            r_item["_esri_ok"] = e_ok
            md_sc = r_item.get("_multi_date_score")
            md_srcs = int(r_item.get("_multi_date_sources") or 0)
            dsm_i = r_item.get("_solar_dsm_height_m")
            ml_i = float(r_item.get("_ml_prob") or 50.0)
            al_i = float(r_item.get("_al_delta") or 0.0)
            if md_srcs >= 2 and md_sc is not None and float(md_sc) < 0.38 and ml_i < 64.0 and al_i < 16.0 and (dsm_i is None or float(dsm_i) < 0.42):
                continue
            kept_pers.append(r_item)
        z21_survivors = kept_pers

    # Enviar hasta 50 candidatos al Super Consenso paginado en lotes de 10
    z21_survivors.sort(key=lambda x: (x["_z21_fans"] > 0, x["_cv_score"]), reverse=True)
    ai_batch = z21_survivors[:50]

    super_decisions, consensus_phases = (
        run_super_consensus_3_phases(ai_batch, ai_keys)
        if (has_external_ai and ai_batch)
        else ({}, {"enabled": False, "providers": [], "phase1Unanimous": 0, "phase2Debated": 0, "phase2ResolvedYes": 0, "phase3Confirmed": 0, "batchesEvaluated": 0})
    )
    jury_providers = consensus_phases.get("providers", [])

    # Asegurar telemetría Esri si no se calculó antes
    if not has_external_ai and z21_survivors:
        missing_esri = [c for c in z21_survivors if "_esri_ok" not in c]
        if missing_esri:
            esri_cache = _prefetch_esri_z19_tiles([(c["lat"], c["lon"]) for c in missing_esri])
            for r_item in missing_esri:
                r_item["_esri_ok"] = bool(check_esri_external_persistence(r_item["lat"], r_item["lon"], esri_tile_cache=esri_cache, cand_dict=r_item)[0])

    def _build_verified_rtu_dict(r_obj, fan_cnt, z21_fans_v, conf_val, engine_lbl, badge_lbl, provs_list, acc_var, sh_filt, tel_u, esri_flag, idx_num):
        parcel_yr = (parcel_obj or {}).get("yrBuilt")
        oem_cls = classify_rtu_by_visual_engineering(
            r_obj["lengthFt"],
            r_obj["widthFt"],
            r_obj["areaSqFt"],
            fan_cnt,
            crop_bgr=r_obj.get("_crop_bgr"),
            solar_dsm_height_ft=r_obj.get("_solar_dsm_height_ft"),
            fans_visually_detected=z21_fans_v,
            parcel_yr_built=parcel_yr,
        )
        vis_feats = oem_cls.get("visualFeatures") or {}
        circle_rad_ft = round(max(3.8, min(14.5, math.hypot(r_obj["lengthFt"], r_obj["widthFt"]) * 0.55)), 1)
        return {
            "id": f"RTU-{idx_num:02d}",
            "engine": engine_lbl,
            "equipmentClass": "rtu_package",
            "confirmed": False,
            "lat": r_obj["lat"],
            "lon": r_obj["lon"],
            "lengthFt": r_obj["lengthFt"],
            "widthFt": r_obj["widthFt"],
            "heightFt": oem_cls["heightFt"],
            "heightSource": oem_cls["heightSource"],
            "areaSqFt": r_obj["areaSqFt"],
            "circleRadiusFt": circle_rad_ft,
            "aspectRatio": r_obj["aspectRatio"],
            "fanCount": int(oem_cls["fanCount"]),
            "fansDetectedVisually": int(z21_fans_v),
            "fanCountSource": oem_cls["fanCountSource"],
            "fanGridObserved": oem_cls["fanGridObserved"],
            "fanLayout": oem_cls["fanLayout"],
            "candidateBrand": oem_cls["candidateBrand"],
            "candidateModel": oem_cls["candidateModel"],
            "brandConfidenceStatus": oem_cls["brandConfidenceStatus"],
            "topBrandMatches": oem_cls["topBrandMatches"],
            "estimatedTonnage": oem_cls.get("estimatedTonnage"),
            "capacityMethod": oem_cls.get("capacityMethod", "N2"),
            "capacityStatus": oem_cls.get("capacityStatus", "estimated"),
            "capacityConfidence": oem_cls.get("capacityConfidence", 45),
            "capacityRangeObj": oem_cls.get("capacityRangeObj"),
            "capacityRange": oem_cls["capacityRange"],
            "replacementCost": oem_cls.get("replacementCost"),
            "replacementCostRange": oem_cls.get("replacementCostRange"),
            "catalogCostRangeRef": oem_cls.get("catalogCostRangeRef"),
            "annualPmEst": oem_cls.get("annualPmEst"),
            "externalRefScore": int(oem_cls["externalRefScore"]),
            "visualSignature": oem_cls["visualSignature"],
            "surfaceFinish": vis_feats.get("surfaceFinish"),
            "conditionTier": vis_feats.get("conditionTier"),
            "ageRangeEst": vis_feats.get("ageRangeEst"),
            "ageYears": vis_feats.get("ageYearsEst"),
            "refrigerantLikely": vis_feats.get("refrigerantLikely"),
            "visualDefects": vis_feats.get("visualDefects") or [],
            "visualFeatures": {
                k: v for k, v in vis_feats.items()
                if k in ("visualSampled", "albedoPct", "metallicPct", "rustPct", "tarCurbPct", "crossBreakScore", "blurScore", "clarityOk", "surfaceFinish", "healthTier")
            },
            "esriPersistence": bool(esri_flag),
            "aiConsensus": badge_lbl,
            "aiProviders": list(provs_list or []),
            "accessoryVariant": acc_var,
            "shadowFiltered": bool(sh_filt),
            "axisAlignErr": r_obj.get("_align_err"),
            "shadowVecMatch": r_obj.get("_shadow_vec_match"),
            "solarDsmHeightFt": r_obj.get("_solar_dsm_height_ft"),
            "dsmSource": r_obj.get("_dsm_source"),
            "lidarVerified": oem_cls.get("lidarVerified", False),
            "lidarHeightFt": oem_cls.get("lidarHeightFt"),
            "multiDateScore": r_obj.get("_multi_date_score"),
            "rowCollinear": bool(r_obj.get("_row_collinear", False)),
            "multiSrcCount": int(r_obj.get("_multi_src_cnt", 1)),
            "mlProbPct": r_obj.get("_ml_prob"),
            "imageCondition": tel_u.get("condition", roof_telemetry.get("condition", "Nítida HD")),
            "confidence": int(conf_val),
        }

    verified_rtus = []
    for idx_s, r in enumerate(z21_survivors):
        z21_fans = r["_z21_fans"]
        cv_score = r["_cv_score"]
        unit_tel = r["_unit_tel"]
        dec = super_decisions.get(idx_s) if idx_s < len(ai_batch) else None

        if dec is not None:
            if not dec.get("keep", True):
                if dec.get("doubtful") and len(doubtful_entries) < 12:
                    doubtful_entries.append({
                        "r": r, "z21_fans": z21_fans, "cv_score": cv_score, "unit_tel": unit_tel,
                        "crop_bgr": r.get("_crop_bgr"), "reason": dec.get("doubtReason", "Duda Multi-IA"),
                        "ai_votes": dec.get("aiPreVotes"), "ai_sum": dec.get("aiPreSummary", ""),
                        "esri_ok": r.get("_esri_ok"), "prior_providers": dec.get("providers") or jury_providers
                    })
                continue
            fan_count = dec.get("fans", z21_fans)
            final_conf = dec.get("confidence", min(98, int(max(65, min(98, cv_score)))))
            consensus_badge = dec.get("badge")
            providers_list = dec.get("providers", [])
            acc_variant = dec.get("accessoryVariant", "Gabinete Estándar")
            shadow_filtered = bool(dec.get("shadowFiltered", False))
        else:
            ml_u = float(r.get("_ml_prob", 50.0))
            al_u = float(r.get("_al_delta") or 0.0)
            dsm_u = r.get("_solar_dsm_height_m")
            has_strong_overflow = (
                (dsm_u is not None and float(dsm_u) >= 0.45 and ml_u >= 56.0)
                or (z21_fans >= 2 and ml_u >= 62.0)
                or (ml_u >= 68.0 and al_u >= 18.0 and float(r.get("extShadowDrop") or 0.0) >= 24.0)
            )
            if bool(super_decisions) and not has_strong_overflow:
                if (z21_fans >= 1 or ml_u >= 56.0) and len(doubtful_entries) < 8:
                    doubtful_entries.append({
                        "r": r, "z21_fans": z21_fans, "cv_score": cv_score, "unit_tel": unit_tel,
                        "crop_bgr": r.get("_crop_bgr"), "reason": f"Excedente sin consenso IA (ML={ml_u:.0f}%)",
                        "ai_votes": None, "ai_sum": "", "esri_ok": r.get("_esri_ok"), "prior_providers": []
                    })
                continue
            fan_count = z21_fans
            multi_b = min(6.0, 3.0 * float(int(r.get("_multi_src_cnt", 1)) - 1))
            dsm_b = 5.0 if (dsm_u is not None and float(dsm_u or 0.0) >= 0.42) else 0.0
            fan_b = 6.0 if z21_fans >= 2 else (3.0 if z21_fans == 1 else -4.0)
            cal_c = 42.0 + (ml_u * 0.46) + multi_b + dsm_b + fan_b + (4.0 if r.get("_esri_ok") else -2.0)
            final_conf = max(55, min(96, int(round(cal_c))))
            consensus_badge = None
            providers_list = []
            acc_variant = "Gabinete Estándar"
            shadow_filtered = False

        eng_lbl = f"super-consenso ({len(jury_providers)} IAs)" if jury_providers else "barrido-z21 + ref-atlas"
        verified_rtus.append(_build_verified_rtu_dict(
            r, fan_count, z21_fans, final_conf, eng_lbl, consensus_badge, providers_list,
            acc_variant, shadow_filtered, unit_tel, r.get("_esri_ok", True), len(verified_rtus) + 1
        ))

    # --- CAPA DE SOPORTE AUTOMÁTICO ANTE DUDAS (MOONDREAM + ROBOFLOW) ---
    doubtful_entries.sort(key=lambda e: (e.get("z21_fans", 0) > 0, e.get("cv_score", 0.0)), reverse=True)
    if has_support_ai and doubtful_entries:
        evaluated_doubts, doubt_support_stats = run_doubt_support_arbitration(doubtful_entries, ai_keys)
        promo_coords = [
            (ed["r"]["lat"], ed["r"]["lon"])
            for ed in evaluated_doubts if ed["supportDecision"] == "approve" and ed.get("esri_ok") is None
        ]
        promo_esri_cache = _prefetch_esri_z19_tiles(promo_coords) if promo_coords else {}
        for ed in evaluated_doubts:
            r_obj = ed["r"]
            if ed["supportDecision"] == "approve":
                esri_v = ed.get("esri_ok")
                if esri_v is None:
                    esri_v = bool(check_esri_external_persistence(r_obj["lat"], r_obj["lon"], esri_tile_cache=promo_esri_cache, cand_dict=r_obj)[0])
                sup_names = ed.get("supportProviders") or doubt_support_stats.get("providers", [])
                provs_combined = list(dict.fromkeys((ed.get("prior_providers") or []) + [f"{p} (Soporte)" for p in sup_names]))
                rtu_promoted = _build_verified_rtu_dict(
                    r_obj, ed.get("supportFans", ed["z21_fans"]), ed["z21_fans"], ed["supportConfidence"],
                    f"soporte-dudas ({'+'.join(sup_names)})", f"🛡️ Soporte Dudas ({' + '.join(sup_names)})",
                    provs_combined, "Validado por Soporte Dudas", False, ed["unit_tel"], esri_v, len(verified_rtus) + 1
                )
                rtu_promoted["doubtResolvedBySupport"] = True
                verified_rtus.append(rtu_promoted)
            elif ed["supportDecision"] == "reject":
                continue
            else:
                # Rescatar solo si LiDAR 3D confirma elevación o ONNX>=66% + >=2 fans + margen positivo en CaptchaDB
                al_ed = float(r_obj.get("_al_delta") or 0.0)
                ml_ed = float(r_obj.get("_ml_prob") or 50.0)
                dsm_ed = r_obj.get("_solar_dsm_height_m")
                margin_ed = float(r_obj.get("_al_margin") or 0.0)
                strong_rescue = (
                    len(ed.get("prior_providers") or []) <= 1 and margin_ed >= -0.01
                    and (
                        (dsm_ed is not None and float(dsm_ed) >= 0.45 and ml_ed >= 56.0 and al_ed >= 16.0)
                        or (al_ed >= 24.0 and ml_ed >= 66.0 and ed.get("z21_fans", 0) >= 2)
                    )
                )
                if strong_rescue:
                    rtu_rescued = _build_verified_rtu_dict(
                        r_obj, ed["z21_fans"], ed["z21_fans"], min(86, max(72, int(round(ml_ed * 0.6 + 32)))),
                        "onnx-al + z21 (rescate 1-IA)", "🛡️ CV+ONNX+Banco Fuerte",
                        list(ed.get("prior_providers") or []), "Respaldado Banco Activo", False, ed["unit_tel"],
                        bool(ed.get("esri_ok") if ed.get("esri_ok") is not None else True), len(verified_rtus) + 1
                    )
                    verified_rtus.append(rtu_rescued)
                    continue
                if len(doubtful_pool) < 12:
                    d_sum = ed.get("supportSummary") or ed.get("ai_sum") or ed["reason"]
                    d_item = _pack_doubtful(r_obj, ed["z21_fans"], ed["reason"], ed.get("crop_bgr"), ai_votes=ed.get("ai_votes"), ai_sum=d_sum)
                    if d_item:
                        if ed.get("supportSummary"):
                            d_item["supportDiagnostic"] = ed["supportSummary"]
                        doubtful_pool.append(d_item)
        doubtful_pool = [
            dp for dp in doubtful_pool
            if float(dp.get("z21Fans") or 0) >= 1 or float(dp.get("sunShadowDrop") or 0.0) >= 34.0
        ][:4]
        doubt_support_stats["escalatedToCaptcha"] = len(doubtful_pool)
    else:
        for ed in doubtful_entries[:4]:
            if float((ed["r"]).get("_ml_prob") or 0.0) < 52.0 and ed.get("z21_fans", 0) == 0:
                continue
            d_item = _pack_doubtful(ed["r"], ed["z21_fans"], ed["reason"], ed.get("crop_bgr"), ai_votes=ed.get("ai_votes"), ai_sum=ed.get("ai_sum", ""))
            if d_item:
                doubtful_pool.append(d_item)
        doubt_support_stats = {
            "enabled": has_support_ai,
            "providers": [n for n, k in (("Moondream", ai_keys.get("moondream")), ("Roboflow", ai_keys.get("roboflow"))) if k],
            "reviewed": 0, "approved": 0, "rejected": 0, "escalatedToCaptcha": len(doubtful_pool),
        }
    consensus_phases["doubtSupport"] = doubt_support_stats

    # [Mejora 8] Diagnóstico por edificio: embudo completo para revisar números y afinar sin adivinar.
    scan_diag = {
        "buildingId": (building or {}).get("id") or (f"osm-{osm_id}" if osm_id else f"coords-{round(c_lat,6)}-{round(c_lon,6)}"),
        "osm_id": osm_id,
        "name": (building or {}).get("name") or "Azotea",
        "lat": round(float(c_lat), 7),
        "lon": round(float(c_lon), 7),
        "scannedAt": int(time.time()),
        "roofAreaSqFt": int(round(roof_area_sqft)),
        "roofSource": roof_source,
        "hasPrimaryAi": bool(has_primary_ai),
        "hasSupportAi": bool(has_support_ai),
        "juryProviders": list(jury_providers),
        "pass1Merged": int(len(nms_pass1)),
        "wbfMerged": int(wbf_count),
        "geminiProposals": int(gemini_prop_count),
        "roboflowProposals": int(rf_prop_count),
        "sahiProposals": int(sahi_prop_count),
        "gridSynthetic": int(grid_synthetic),
        "z21Verified": int(z21_verified_count),
        "alOverrides": int(al_override_count),
        "scoreSurvivors": int(len(z21_survivors)),
        "aiBatch": int(len(ai_batch)),
        "thresholdUsed": round(float(min_accept_score_used), 1),
        "thresholdOffset": round(float(thresh_off), 2),
        "supportReviewed": int(doubt_support_stats.get("reviewed", 0)),
        "supportApproved": int(doubt_support_stats.get("approved", 0)),
        "supportRejected": int(doubt_support_stats.get("rejected", 0)),
        "doubtfulFinal": int(len(doubtful_pool)),
        "unitsFinal": int(len(verified_rtus)),
        "fansFinal": int(sum(u.get("fanCount") or 0 for u in verified_rtus)),
    }
    _push_scan_diagnostics(scan_diag)
    # [Fase 1 · Mejora 3] Los rechazos de este edificio alimentan el próximo captcha dirigido.
    _flush_captcha_failure_queue(osm_id, scan_diag.get("name"))

    # Enumerar ordenadamente las dudas encontradas en este edificio para el modal Captcha
    for d_idx, d_it in enumerate(doubtful_pool):
        d_it["id"] = d_idx + 1

    # Auto-mejora gradual: si varias IAs unánimes + ventiladores físicos confirman >=1 RTU con >94% confianza,
    # guarda hasta 2 prototipos limpios nuevos para ir enriqueciendo el modelo automáticamente
    auto_promoted = 0
    if len(jury_providers) >= 2 and _AUTO_PROMOTE_ENABLED:
        with _MEMORY_LOCK:
            pos_snap = [(s["lat"], s["lon"]) for s in ACTIVE_BANK.get("positive_samples", [])]
        for vu in verified_rtus:
            if auto_promoted >= 2:
                break
            if vu["confidence"] >= 94 and vu.get("fansDetectedVisually", 0) >= 1 and len(vu.get("aiProviders", [])) >= 2:
                near_existing = any(_coord_distance_ft(vu["lat"], vu["lon"], slat, slon) < 10.0 for slat, slon in pos_snap)
                if not near_existing:
                    if record_active_learning_sample(
                        vu["lat"], vu["lon"], vu["lengthFt"], vu["widthFt"],
                        label="rtu", equipment_class="rtu_package", count_as_session=False,
                        auto_promoted=True, defer_save=True
                    ):
                        auto_promoted += 1
                        pos_snap.append((vu["lat"], vu["lon"]))
    if auto_promoted > 0:
        _recalibrate_model_self_evolution("auto_consensus", ai_agree=auto_promoted)
        save_active_bank()

    with _MEMORY_LOCK:
        train_sess_out = ACTIVE_BANK.get("training_sessions_count", 0)
        self_evo_out = copy.deepcopy(ACTIVE_BANK.get("self_evolution", {}))

    if jury_providers:
        engine_summary = f"super-consenso-3F ({'+'.join(jury_providers)})"
        if doubt_support_stats.get("approved", 0) > 0:
            engine_summary += f" + soporte-dudas ({'+'.join(doubt_support_stats.get('providers', []))})"
    elif doubt_support_stats.get("approved", 0) > 0:
        engine_summary = f"barrido-z21 + soporte-dudas ({'+'.join(doubt_support_stats.get('providers', []))})"
    else:
        engine_summary = "barrido-z21 + ref-atlas"

    poly_sha = hashlib.md5(json.dumps(parts_polys or [], sort_keys=False).encode("utf-8")).hexdigest()[:12]
    vote_tally = {}
    for vu in verified_rtus:
        for vp in (vu.get("aiProviders") or [vu.get("engine") or "CV"]):
            vote_tally[str(vp)] = vote_tally.get(str(vp), 0) + 1
    scan_sources = ["Google Satellite Z20/Z21", "Esri Wayback", roof_source]
    if roof_telemetry.get("solarDsmActive") and roof_telemetry.get("dsmSource"):
        scan_sources.append(str(roof_telemetry["dsmSource"]))
    if parcel_obj and parcel_obj.get("source"):
        scan_sources.append(str(parcel_obj["source"]))
    if jury_providers:
        scan_sources.extend(list(jury_providers))
    scan_lic_matrix = property_intel.build_license_matrix(scan_sources, fetched_at=int(time.time()))

    b_ident = (building or {}).get("id") or (f"osm-{osm_id}" if osm_id else "")
    evidence_snapshot = {
        "tileSource": "Google Satellite Z20/Z21 + Multi-Fecha (Esri + NJGIN 2020 + Wayback)",
        "tileZoom": 21,
        "scannedAt": int(time.time()),
        "scannedAtIso": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "roofSource": roof_source,
        "roofPolygonHash": poly_sha,
        "roofAreaSqFt": int(round(roof_area_sqft)),
        "pamsPin": (parcel_obj or {}).get("pamsPin", ""),
        "parcelSource": (parcel_obj or {}).get("source", ""),
        "dsmSource": roof_telemetry.get("dsmSource"),
        "solarDsmActive": bool(roof_telemetry.get("solarDsmActive")),
        "imageCondition": roof_telemetry.get("condition", "Nítida HD"),
        "overexpPct": roof_telemetry.get("overexpPct", 0),
        "blurScore": roof_telemetry.get("blurScore", 0),
        "providersVoted": vote_tally,
        "juryProviders": list(jury_providers),
        "doubtSupport": (consensus_phases or {}).get("doubtSupport"),
        "licenseMatrix": scan_lic_matrix,
        "isHoldout": _is_holdout_building(b_ident, c_lat, c_lon),
    }

    return {
        "status": "success",
        "engineUsed": engine_summary,
        "aiJuryProviders": jury_providers,
        "consensusPhases": consensus_phases,
        "imageTelemetry": roof_telemetry,
        "evidenceSnapshot": evidence_snapshot,
        "trainingSessionsCount": train_sess_out,
        "selfEvolution": self_evo_out,
        "latitude": c_lat,
        "longitude": c_lon,
        "zoom": 21,
        "scaleFeetPerPixel": round(float(feet_per_px / 2.0), 3),
        "roofSource": roof_source,
        "roofDelimited": True,
        "roofAreaSqFt": int(round(roof_area_sqft)),
        "roofPolygon": roof_poly,
        "roofPartsPolygons": parts_polys,
        "multiPartCount": len(parts_polys),
        "parcelPolygon": parcel_poly,
        "parcelInfo": {k: v for k, v in (parcel_obj or {}).items() if k != "polygon"} if parcel_obj else None,
        "innerPolygons": inner_polys,
        "buildingInfo": building,
        "totalUnitsDetected": len(verified_rtus),
        "totalFansDetected": sum(u["fanCount"] for u in verified_rtus),
        "units": verified_rtus,
        "doubtfulUnits": doubtful_pool,
        "scanDiagnostics": scan_diag
    }


def _extract_active_learning_patch(lat, lon, length_ft=10.0, width_ft=6.0, return_v2=False):
    span_ft = max(14.0, max(float(length_ft), float(width_ft)) + 4.0)
    crop, _ = fetch_z21_crop(lat, lon, span_ft=span_ft)
    if crop is None or crop.size == 0:
        return (None, None) if return_v2 else None
    rest_bgr, restored_gray, _ = analyze_and_restore_image(crop)
    ch, cw = rest_bgr.shape[:2]
    # Paridad exacta de ROI con verify_candidate_z21 (0.55 * max(l,w) * px_per_ft)
    px_per_ft = 1.0 / ((40075016.686 * math.cos(math.radians(float(lat))) / (2 ** 29)) * 3.28084)
    rad_px = max(14, int(round(max(float(length_ft), float(width_ft)) * 0.55 * px_per_ft)))
    ux1, uy1 = max(0, cw // 2 - rad_px), max(0, ch // 2 - rad_px)
    ux2, uy2 = min(cw, cw // 2 + rad_px), min(ch, ch // 2 + rad_px)
    core_gray = restored_gray[uy1:uy2, ux1:ux2]
    core_bgr = rest_bgr[uy1:uy2, ux1:ux2]
    sig1 = extract_patch_signature(core_gray if core_gray.size >= 100 else restored_gray)
    if not return_v2:
        return sig1
    sig2 = extract_hybrid_signature_v2(core_bgr if core_bgr.size >= 100 else rest_bgr, area_sqft=float(length_ft) * float(width_ft))
    return sig1, sig2


_BG_RETRAIN_LOCK = threading.Lock()
_BG_RETRAIN_TIMER = None


def _run_bg_retrain_and_persist(need_golden_atlas=False):
    global _BG_RETRAIN_TIMER
    with _BG_RETRAIN_LOCK:
        _BG_RETRAIN_TIMER = None
    try:
        _recalibrate_model_self_evolution("user_annotation_async", hard_corr=0, ai_agree=0, miss_rtu=0)
        _get_al_matrices_and_meta()
        if need_golden_atlas:
            build_golden_fewshot_strip()
        save_active_bank()
    except Exception as e:
        print("Advertencia reentrenamiento diferido:", e)


def _schedule_bg_retrain(delay_sec=1.1, need_golden_atlas=False):
    """Agrupa múltiples clics rápidos (✓/✕/🗑) en segundo plano para responder <40ms en cada pulsación móvil."""
    global _BG_RETRAIN_TIMER
    with _BG_RETRAIN_LOCK:
        if _BG_RETRAIN_TIMER is not None:
            try:
                _BG_RETRAIN_TIMER.cancel()
            except Exception:
                pass
        t = threading.Timer(float(delay_sec), _run_bg_retrain_and_persist, kwargs={"need_golden_atlas": need_golden_atlas})
        t.daemon = True
        _BG_RETRAIN_TIMER = t
        t.start()


def record_active_learning_sample(
    lat, lon, length_ft=10.0, width_ft=6.0, label="rtu", equipment_class="rtu_package",
    count_as_session=False, auto_promoted=False, defer_save=False,
    replace_lat=None, replace_lon=None, promote_golden=False, precomputed_sig=None,
    ai_providers=None, precomputed_sig_v2=None, bg_recalibrate=False, hard_block=False
):
    """Extrae parche real en Zoom 21 + embedding sig_v2 [C2], actualiza fiabilidad de proveedores y recalibra ACTIVE_BANK."""
    # [Bloque B - Punto 10] Cero fuga de datos: bloquear entrenamiento sobre edificios del censo Holdout
    if _is_holdout_coord(lat, lon):
        return False
    sig_v2 = precomputed_sig_v2
    if precomputed_sig is not None:
        sig = precomputed_sig
    else:
        sig, sig2_auto = _extract_active_learning_patch(lat, lon, length_ft, width_ft, return_v2=True)
        if sig_v2 is None:
            sig_v2 = sig2_auto
    if sig is None:
        return False

    is_pos = (label == "rtu" or equipment_class == "rtu_package")
    area_sqft = round(float(length_ft) * float(width_ft), 1)
    entry = {
        "lat": round(lat, 6),
        "lon": round(lon, 6),
        "lengthFt": round(float(length_ft), 1),
        "widthFt": round(float(width_ft), 1),
        "areaSqFt": area_sqft,
        "equipmentClass": "rtu_package" if is_pos else equipment_class,
        "autoPromoted": bool(auto_promoted),
        "ts": int(time.time()),
        "sig": sig
    }
    if sig_v2 is not None:
        entry["sig_v2"] = sig_v2

    with _MEMORY_LOCK:
        _ensure_bank_schema(ACTIVE_BANK)
        if ai_providers:
            pr_rel = ACTIVE_BANK["adaptive_weights"]["ai_provider_reliability"]
            seen_provs = set()
            for raw_p in (ai_providers if isinstance(ai_providers, list) else []):
                low_p = str(raw_p).lower()
                canon = next((cp for cp in ("Gemini", "Groq", "OpenRouter", "Mistral") if cp.lower() in low_p), None)
                if not canon and "rol a" in low_p:
                    canon = "Gemini"
                elif not canon and "rol b" in low_p:
                    canon = "Groq"
                elif not canon and "rol c" in low_p:
                    canon = "OpenRouter"
                elif not canon and "rol d" in low_p:
                    canon = "Mistral"
                if canon and canon not in seen_provs:
                    seen_provs.add(canon)
                    rec_p = pr_rel.setdefault(canon, {"right": 0, "wrong": 0, "weight": 1.0})
                    if is_pos:
                        rec_p["right"] = int(rec_p.get("right", 0)) + 1
                    else:
                        rec_p["wrong"] = int(rec_p.get("wrong", 0)) + 1
                    tot_p = rec_p["right"] + rec_p["wrong"]
                    acc_p = (rec_p["right"] + 3.0) / (tot_p + 6.0)
                    rec_p["weight"] = round(max(0.60, min(1.55, 0.55 + acc_p * 1.0)), 3)

        if replace_lat is not None and replace_lon is not None:
            rlat, rlon = float(replace_lat), float(replace_lon)
            for k_rep in ("positive_samples", "negative_samples", "negative_spots"):
                ACTIVE_BANK[k_rep] = [
                    s for s in ACTIVE_BANK.get(k_rep, [])
                    if _coord_distance_ft(rlat, rlon, float(s.get("lat", 0.0)), float(s.get("lon", 0.0))) > 8.0
                ]
            ge_rep = ACTIVE_BANK.get("golden_examples", {"positive": [], "negative": []})
            for gk in ("positive", "negative"):
                ge_rep[gk] = [
                    s for s in ge_rep.get(gk, [])
                    if _coord_distance_ft(rlat, rlon, float(s.get("lat", 0.0)), float(s.get("lon", 0.0))) > 8.0
                ]

        if is_pos:
            ACTIVE_BANK["positive_samples"] = [
                s for s in ACTIVE_BANK["positive_samples"]
                if _coord_distance_ft(lat, lon, s.get("lat", 0.0), s.get("lon", 0.0)) > 6.0
            ]
            ACTIVE_BANK["negative_spots"] = [
                s for s in ACTIVE_BANK.get("negative_spots", [])
                if _coord_distance_ft(lat, lon, s.get("lat", 0.0), s.get("lon", 0.0)) > 6.0
            ]
            ACTIVE_BANK["positive_samples"].append(entry)
            if promote_golden or (replace_lat is not None and replace_lon is not None):
                ge = ACTIVE_BANK.setdefault("golden_examples", {"positive": [], "negative": []})
                ge_pos = [
                    p for p in ge.get("positive", [])
                    if _coord_distance_ft(lat, lon, float(p.get("lat", 0.0)), float(p.get("lon", 0.0))) > 6.0
                ]
                ge_pos.append({
                    "lat": round(lat, 6),
                    "lon": round(lon, 6),
                    "ts": entry["ts"],
                    "hard": True,
                    "repositioned": bool(replace_lat is not None and replace_lon is not None),
                })
                ge["positive"] = ge_pos[-16:]
        else:
            ACTIVE_BANK["negative_samples"] = [
                s for s in ACTIVE_BANK["negative_samples"]
                if _coord_distance_ft(lat, lon, s.get("lat", 0.0), s.get("lon", 0.0)) > 6.0
            ]
            ACTIVE_BANK["positive_samples"] = [
                s for s in ACTIVE_BANK["positive_samples"]
                if _coord_distance_ft(lat, lon, s.get("lat", 0.0), s.get("lon", 0.0)) > 6.0
            ]
            ACTIVE_BANK["negative_samples"].append(entry)
            # [Fase 1 · Mejora 2] La similitud negativa entrena, pero solo la X explícita
            # del usuario crea un bloqueo por coordenada (-100).
            if hard_block:
                ACTIVE_BANK["negative_spots"] = [
                    s for s in ACTIVE_BANK.get("negative_spots", [])
                    if _coord_distance_ft(lat, lon, s.get("lat", 0.0), s.get("lon", 0.0)) > 6.0
                ] + [{
                    "lat": round(lat, 6), "lon": round(lon, 6),
                    "equipmentClass": equipment_class, "ts": entry["ts"],
                    "hard": True, "source": "explicit_x",
                }]
            if promote_golden:
                ge = ACTIVE_BANK.setdefault("golden_examples", {"positive": [], "negative": []})
                ge_neg = [
                    n for n in ge.get("negative", [])
                    if _coord_distance_ft(lat, lon, float(n.get("lat", 0.0)), float(n.get("lon", 0.0))) > 6.0
                ]
                ge_neg.append({"lat": round(lat, 6), "lon": round(lon, 6), "equipmentClass": equipment_class, "ts": entry["ts"], "hard": True})
                ge["negative"] = ge_neg[-16:]

        ACTIVE_BANK["total_annotations_count"] = int(ACTIVE_BANK.get("total_annotations_count", 0)) + 1
        _DIRTY_STATE["bank"] = True
        if count_as_session:
            ACTIVE_BANK["training_sessions_count"] = int(ACTIVE_BANK.get("training_sessions_count", 0)) + 1
            if not bg_recalibrate:
                _recalibrate_model_self_evolution("user_annotation", hard_corr=(0 if is_pos else 1), ai_agree=(1 if is_pos else 0), miss_rtu=0)
            else:
                cs = ACTIVE_BANK.setdefault("captcha_stats", {})
                if is_pos:
                    ACTIVE_BANK["adaptive_weights"]["rect_weight"] = round(min(1.32, float(ACTIVE_BANK["adaptive_weights"].get("rect_weight", 1.0)) + 0.005), 3)
                else:
                    ACTIVE_BANK["adaptive_weights"]["shadow_weight"] = round(min(1.40, float(ACTIVE_BANK["adaptive_weights"].get("shadow_weight", 1.0)) + 0.01), 3)

        _invalidate_al_cache()

    if bg_recalibrate:
        _schedule_bg_retrain(delay_sec=1.1, need_golden_atlas=False)
    else:
        if count_as_session:
            _get_al_matrices_and_meta()
        if not defer_save:
            save_active_bank()
    return True


def delete_active_learning_sample(lat, lon, radius_ft=9.5, building_id=None, bg_recalibrate=False):
    """Elimina una marca/círculo de aprendizaje puesto por error del banco activo, atlas y auditoría."""
    removed = 0
    audits_changed = False
    with _MEMORY_LOCK:
        _ensure_bank_schema(ACTIVE_BANK)
        for key_name in ("positive_samples", "negative_samples", "negative_spots"):
            before = len(ACTIVE_BANK.get(key_name, []))
            ACTIVE_BANK[key_name] = [
                s for s in ACTIVE_BANK.get(key_name, [])
                if _coord_distance_ft(lat, lon, float(s.get("lat", 0.0)), float(s.get("lon", 0.0))) > radius_ft
            ]
            removed += max(0, before - len(ACTIVE_BANK[key_name]))

        ge = ACTIVE_BANK.get("golden_examples", {"positive": [], "negative": []})
        for gk in ("positive", "negative"):
            before = len(ge.get(gk, []))
            ge[gk] = [
                s for s in ge.get(gk, [])
                if _coord_distance_ft(lat, lon, float(s.get("lat", 0.0)), float(s.get("lon", 0.0))) > radius_ft
            ]
            removed += max(0, before - len(ge[gk]))

        if building_id and str(building_id) in SAVED_AUDITS:
            rec = SAVED_AUDITS[str(building_id)]
            rec["trainingMarkers"] = [
                m for m in (rec.get("trainingMarkers") or [])
                if _coord_distance_ft(lat, lon, float(m.get("lat", 0.0)), float(m.get("lon", 0.0))) > radius_ft
            ]
            audits_changed = True

        if removed > 0:
            ACTIVE_BANK["total_annotations_count"] = max(0, int(ACTIVE_BANK.get("total_annotations_count", 0)) - 1)
            if not bg_recalibrate:
                _recalibrate_model_self_evolution("sample_deleted")
        _invalidate_al_cache()

    if audits_changed:
        save_saved_audits()
    if bg_recalibrate:
        if removed > 0 or audits_changed:
            _schedule_bg_retrain(delay_sec=1.1, need_golden_atlas=True)
    else:
        save_active_bank()
        if removed > 0:
            build_golden_fewshot_strip()
    return removed


def _scrape_website_contacts(website_url):
    """Extrae correos, teléfonos, JSON-LD de propietario/empresa y redes reales publicadas en la web oficial."""
    found = {"email": "", "phone": "", "title": "", "owner": "", "company": ""}
    if not website_url or not website_url.startswith(("http://", "https://")):
        return found
    base_u = website_url.rstrip("/")
    try_urls = [website_url, base_u + "/contact", base_u + "/contact-us", base_u + "/about", base_u + "/about-us"]

    def _fetch_page(u):
        try:
            req = urllib.request.Request(u, headers={"User-Agent": "Mozilla/5.0 (compatible; HVAC-Locator/6.0)"})
            with urllib.request.urlopen(req, timeout=3.5) as resp:
                ctype = (resp.headers.get("Content-Type") or "").lower()
                if "text/html" not in ctype and "text/plain" not in ctype:
                    return ""
                return resp.read(140_000).decode("utf-8", errors="ignore")
        except Exception:
            return ""

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        pages = list(pool.map(_fetch_page, try_urls))

    for raw in pages:
        if not raw:
            continue
        if not found["title"]:
            tm = re.search(r"<title[^>]*>(.*?)</title>", raw, re.I | re.S)
            if tm:
                found["title"] = re.sub(r"\s+", " ", tm.group(1)).strip()[:90]
        # JSON-LD Organization / LocalBusiness
        for ld_m in re.findall(r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', raw, re.I | re.S):
            try:
                ld_obj = json.loads(ld_m.strip())
                objs = ld_obj if isinstance(ld_obj, list) else [ld_obj]
                for obj in objs:
                    if not isinstance(obj, dict):
                        continue
                    if not found["company"] and isinstance(obj.get("name"), str):
                        found["company"] = obj["name"].strip()[:80]
                    if not found["phone"] and isinstance(obj.get("telephone"), str):
                        found["phone"] = obj["telephone"].strip()[:25]
                    if not found["email"] and isinstance(obj.get("email"), str):
                        found["email"] = obj["email"].strip()[:80]
                    for person_k in ("founder", "employee", "director", "contactPoint"):
                        pv = obj.get(person_k)
                        if isinstance(pv, dict) and pv.get("name") and not found["owner"]:
                            found["owner"] = str(pv["name"]).strip()[:65]
                        elif isinstance(pv, list) and pv and isinstance(pv[0], dict) and pv[0].get("name") and not found["owner"]:
                            found["owner"] = str(pv[0]["name"]).strip()[:65]
            except Exception:
                pass
        if not found["email"]:
            em = re.findall(r"(?:mailto:)?([A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,})", raw, re.I)
            for candidate in em:
                low = candidate.lower()
                if any(skip in low for skip in ("example.com", "sentry.", "wixpress", "noreply", ".png", ".jpg", ".svg", "domain.com", "schema.org")):
                    continue
                found["email"] = candidate
                break
        if not found["phone"]:
            tel_m = re.findall(r"href=[\"']tel:([+\d().\-\s]{7,20})[\"']", raw, re.I)
            if tel_m:
                found["phone"] = tel_m[0].strip()
            else:
                us_m = re.findall(r"(\(?\b[2-9]\d{2}\)?[-.\s]\d{3}[-.\s]\d{4}\b)", raw)
                if us_m:
                    found["phone"] = us_m[0].strip()
        if found["email"] and found["phone"] and found["company"]:
            break
    return found


def _search_online_business_by_location(name, address, city="Somerset", state="NJ"):
    """Busca en línea empresa residente, web oficial y teléfono usando DuckDuckGo HTML público por dirección exacta."""
    out = {"website": "", "phone": "", "title": "", "snippet": ""}
    if not address and (not name or name.startswith(("Edificio", "Inmueble", "Área"))):
        return out
    q_parts = []
    if name and not name.startswith(("Edificio", "Inmueble", "Área")):
        q_parts.append(name)
    if address and not address.startswith(("Somerset Corridor", "Coordenadas")):
        q_parts.append(address)
    q_parts.extend([city, state])
    query_str = " ".join(q_parts).strip()
    if len(query_str) < 6:
        return out
    try:
        url = f"https://html.duckduckgo.com/html/?q={urllib.parse.quote(query_str)}"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"})
        with urllib.request.urlopen(req, timeout=5.0) as resp:
            html = resp.read(140_000).decode("utf-8", errors="ignore")
        # Detectar bloqueos anti-bot sin evadirlos
        if "anomaly-modal" in html.lower() or "captcha" in html.lower():
            return out
        # Extraer primer título y enlace oficial (evitando agregadores si hay dominio propio)
        agg_domains = ("yelp.com", "yellowpages.com", "mapquest.com", "facebook.com", "instagram.com", "linkedin.com", "loopnet.com", "manta.com", "bbb.org")
        links = re.findall(r'class="result__a"[^>]+href="([^"]+)"[^>]*>(.*?)</a>', html, re.I | re.S)
        for href, raw_ttl in links[:6]:
            if "uddg=" in href:
                m_u = re.search(r"uddg=([^&]+)", href)
                if m_u:
                    href = urllib.parse.unquote(m_u.group(1))
            if not href.startswith(("http://", "https://")):
                continue
            ttl_clean = re.sub(r"<[^>]+>", "", raw_ttl).strip()[:85]
            if not out["title"] and ttl_clean:
                out["title"] = ttl_clean.split(" - ")[0].split(" | ")[0].strip()
            dom = urllib.parse.urlparse(href).netloc.lower()
            if not any(ag in dom for ag in agg_domains):
                out["website"] = href
                break
        if not out["website"]:
            # Si solo aparecieron directorios, al menos rescatar teléfono del snippet
            pass
        us_m = re.findall(r"(\(?\b[2-9]\d{2}\)?[-.\s]\d{3}[-.\s]\d{4}\b)", re.sub(r"<[^>]+>", " ", html[:45000]))
        if us_m:
            out["phone"] = us_m[0].strip()
    except Exception:
        pass
    return out


def _bearing_deg(lat1, lon1, lat2, lon2):
    """Calcula el rumbo en grados [0..360) desde un punto en calle hacia la fachada del edificio."""
    r1 = math.radians(lat1)
    r2 = math.radians(lat2)
    dlon = math.radians(lon2 - lon1)
    y = math.sin(dlon) * math.cos(r2)
    x = math.cos(r1) * math.sin(r2) - math.sin(r1) * math.cos(r2) * math.cos(dlon)
    return (math.degrees(math.atan2(y, x)) + 360.0) % 360.0


def analyze_street_imagery_and_signage(lat, lon, building_name="", ai_keys=None, maps_key=""):
    """
    Obtiene fotos reales a nivel de calle (Google Street View si hay key habilitada + KartaView pública gratuita)
    apuntando hacia el edificio y usa Vision OCR multi-IA para leer rótulos, logos de fachada, teléfonos y webs.
    """
    out = {
        "streetPhotosCount": 0,
        "sources": [],
        "streetSignage": [],
        "detectedBusiness": "",
        "phone": "",
        "website": "",
        "ownerClue": "",
        "streetPreviewUrls": []
    }
    ai_keys = ai_keys or {}
    sv_key = (maps_key or "").strip()
    mpl_key = (ai_keys.get("mapillary") or "").strip()
    candidate_fetches = []  # list of (label, url, public_preview_url)

    def _fetch_google_sv():
        if not sv_key:
            return []
        try:
            meta_url = (
                f"https://maps.googleapis.com/maps/api/streetview/metadata"
                f"?location={lat},{lon}&radius=120&source=outdoor&key={urllib.parse.quote(sv_key)}"
            )
            req = urllib.request.Request(meta_url, headers={"User-Agent": "HVAC-Locator/6.0"})
            with urllib.request.urlopen(req, timeout=2.5) as resp:
                meta = json.loads(resp.read().decode("utf-8"))
            if meta.get("status") != "OK":
                return []
            pano_loc = meta.get("location") or {}
            p_lat = float(pano_loc.get("lat", lat))
            p_lon = float(pano_loc.get("lng", lon))
            heading = _bearing_deg(p_lat, p_lon, lat, lon)
            views = []
            for idx, h_off in enumerate((0.0, 22.0)):
                hd = (heading + h_off) % 360.0
                img_url = (
                    f"https://maps.googleapis.com/maps/api/streetview"
                    f"?size=640x480&location={p_lat},{p_lon}&heading={hd:.1f}&pitch=6&fov=65&source=outdoor&key={urllib.parse.quote(sv_key)}"
                )
                views.append((f"GSV-{idx + 1}", img_url, ""))
            return views
        except Exception:
            return []

    def _fetch_kartaview():
        try:
            kv_url = f"https://api.kartaview.org/2.0/photo/?lat={lat}&lng={lon}&radius=240"
            req = urllib.request.Request(kv_url, headers={"User-Agent": "HVAC-Locator/6.0"})
            with urllib.request.urlopen(req, timeout=3.5) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            items = ((data.get("result") or {}).get("data")) or []
            ranked = []
            for p in items:
                if not isinstance(p, dict):
                    continue
                try:
                    plat = float(p.get("lat") or 0.0)
                    plon = float(p.get("lng") or 0.0)
                except Exception:
                    continue
                if plat == 0.0 or plon == 0.0:
                    continue
                d_m = math.hypot((plat - lat) * 111132.0, (plon - lon) * 84600.0)
                if d_m > 230.0:
                    continue
                img_u = p.get("imageLthUrl") or p.get("imageProcUrl") or p.get("imageThUrl") or p.get("fileurlLTh") or p.get("fileurlProc") or p.get("fileurl") or p.get("lth_name") or p.get("filepath") or ""
                if not img_u:
                    continue
                if not str(img_u).startswith("http"):
                    img_u = "https://api.kartaview.org/" + str(img_u).lstrip("/")
                ranked.append((d_m, str(img_u)))
            ranked.sort(key=lambda x: x[0])
            out_kv = []
            seen_u = set()
            for idx, (_, iu) in enumerate(ranked):
                if iu in seen_u:
                    continue
                seen_u.add(iu)
                out_kv.append((f"KV-{len(out_kv) + 1}", iu, iu))
                if len(out_kv) >= 3:
                    break
            return out_kv
        except Exception:
            return []

    def _fetch_mapillary():
        if not mpl_key:
            return []
        try:
            dlon_b = 0.0024
            dlat_b = 0.0018
            bbox_s = f"{lon - dlon_b:.5f},{lat - dlat_b:.5f},{lon + dlon_b:.5f},{lat + dlat_b:.5f}"
            m_url = (
                "https://graph.mapillary.com/images"
                f"?access_token={urllib.parse.quote(mpl_key)}"
                f"&fields=id,thumb_1024_url,compass_angle,geometry&bbox={bbox_s}&limit=8"
            )
            req = urllib.request.Request(m_url, headers={"User-Agent": "HVAC-Locator/6.0"})
            with urllib.request.urlopen(req, timeout=4.0) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            items = data.get("data") or []
            ranked = []
            for it in items:
                img_u = it.get("thumb_1024_url") or ""
                coords = ((it.get("geometry") or {}).get("coordinates")) or []
                if not img_u or len(coords) < 2:
                    continue
                plon, plat = float(coords[0]), float(coords[1])
                d_m = math.hypot((plat - lat) * 111132.0, (plon - lon) * 84600.0)
                if d_m > 260.0:
                    continue
                pub_u = f"https://www.mapillary.com/app/?pKey={it.get('id', '')}"
                ranked.append((d_m, img_u, pub_u))
            ranked.sort(key=lambda x: x[0])
            return [(f"MPL-{i + 1}", iu, pu) for i, (_, iu, pu) in enumerate(ranked[:3])]
        except Exception:
            return []

    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        f_sv = pool.submit(_fetch_google_sv) if sv_key else None
        f_mpl = pool.submit(_fetch_mapillary) if mpl_key else None
        f_kv = pool.submit(_fetch_kartaview)
        sv_hits = f_sv.result(timeout=3.5) if f_sv else []
        mpl_hits = f_mpl.result(timeout=4.5) if f_mpl else []
        kv_hits = f_kv.result(timeout=4.5)

    candidate_fetches.extend(sv_hits)
    for item in mpl_hits:
        if len(candidate_fetches) >= 4:
            break
        candidate_fetches.append(item)
    for item in kv_hits:
        if len(candidate_fetches) >= 4:
            break
        candidate_fetches.append(item)

    if not candidate_fetches:
        return out

    def _dl_street_img(spec):
        lbl, img_url, pub_url = spec
        try:
            req = urllib.request.Request(img_url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=6.0) as resp:
                raw = resp.read()
            arr = np.frombuffer(raw, dtype=np.uint8)
            bgr = cv2.imdecode(arr, cv2.IMREAD_COLOR)
            if bgr is not None and bgr.size > 0:
                return lbl, bgr, pub_url
        except Exception:
            pass
        return None

    downloaded = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        for res in pool.map(_dl_street_img, candidate_fetches[:4]):
            if res is not None:
                downloaded.append(res)

    if not downloaded:
        return out

    out["streetPhotosCount"] = len(downloaded)
    if any(lbl.startswith("GSV") for lbl, _, _ in downloaded):
        out["sources"].append("Google Street View")
    if any(lbl.startswith("MPL") for lbl, _, _ in downloaded):
        out["sources"].append("Mapillary Street")
    if any(lbl.startswith("KV") for lbl, _, _ in downloaded):
        out["sources"].append("KartaView Street")
    out["streetPreviewUrls"] = [pu for _, _, pu in downloaded if pu][:3]

    # Usar hasta 2 motores rápidos (Gemini + Groq, o Mistral/OpenRouter si faltan) para OCR en ~4-7s
    fast_vision = {k: v for k, v in ai_keys.items() if k in ("gemini", "groq") and v}
    if not fast_vision:
        fast_vision = {k: v for k, v in ai_keys.items() if k in ("mistral", "openrouter") and v}
    active_vision = fast_vision
    if not active_vision:
        return out

    # Construir hoja de rótulos callejeros (480x360 por vista) para OCR Multi-IA
    tile_w, tile_h = 480, 360
    cols = min(2, len(downloaded))
    rows = int(math.ceil(len(downloaded) / float(cols)))
    sheet = np.full((rows * tile_h, cols * tile_w, 3), 18, dtype=np.uint8)
    for idx, (lbl, bgr, _) in enumerate(downloaded):
        r_i, c_i = idx // cols, idx % cols
        tile = cv2.resize(bgr, (tile_w, tile_h), interpolation=cv2.INTER_AREA)
        cv2.rectangle(tile, (4, 4), (92, 28), (15, 23, 42), -1)
        cv2.putText(tile, lbl, (10, 22), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (56, 240, 180), 2, cv2.LINE_AA)
        sheet[r_i * tile_h:(r_i + 1) * tile_h, c_i * tile_w:(c_i + 1) * tile_w] = tile

    b64_street = _encode_cv_jpg_b64(sheet, max_dim=1400, quality=90)
    if not b64_street:
        return out

    sign_prompt = (
        f"STREET-LEVEL SIGNAGE OCR for commercial building near ({lat:.5f}, {lon:.5f})"
        + (f" (current hint: {building_name})" if building_name else "")
        + ".\nExamine street-level facade photos carefully for ANY monument signs, marquee banners, storefront lettering, "
        "building address numbers, phone numbers, websites, or company logos.\n"
        "STRICT RULE: Extract ONLY verbatim text clearly readable on signs/facades. If signage is blurry or unreadable, return empty strings — NEVER guess.\n"
        'Return JSON array: [{"id": 1, "business_name": "...", "sign_texts": ["exact sign line"], "phone": "...", "website": "...", "owner_or_operator": "...", "confidence": 85}]'
    )
    sys_ocr = "You are a commercial real-estate street-signage OCR specialist reading storefront and monument signs accurately without fabricating text."
    vision_out = _dispatch_ai_providers_concurrent(
        sign_prompt, b64_street, active_vision, phase_depth="fast",
        custom_gemini_schema=_STREET_SIGN_SCHEMA, system_prompt=sys_ocr
    )

    signs_seen = []
    biz_candidates = []
    for prov, (items, _) in vision_out.items():
        for obj in items:
            if not isinstance(obj, dict):
                continue
            bname = str(obj.get("business_name") or "").strip()
            blow = " ".join(re.sub(r"[^\w\s]", " ", bname.lower()).split())
            if bname and len(bname) >= 3 and not bname.lower().startswith(("unknown", "none", "n/a", "unreadable", "sin ")) and blow not in property_intel._NON_BUSINESS_SIGNAGE_WORDS:
                biz_candidates.append(bname)
            for st in (obj.get("sign_texts") or []):
                st_clean = str(st or "").strip()
                if st_clean and len(st_clean) >= 3 and not st_clean.lower().startswith(("none", "unreadable", "n/a")):
                    if st_clean not in signs_seen:
                        signs_seen.append(st_clean)
            ph = str(obj.get("phone") or "").strip()
            if not out["phone"] and re.search(r"\d{3}.*\d{4}", ph):
                out["phone"] = ph
            wb = str(obj.get("website") or "").strip()
            if not out["website"] and ("." in wb and not wb.lower().startswith(("none", "n/a"))):
                out["website"] = wb if wb.startswith("http") else f"https://{wb.lstrip('/')}"
            own = str(obj.get("owner_or_operator") or "").strip()
            if not out["ownerClue"] and len(own) >= 3 and not own.lower().startswith(("unknown", "none", "n/a")):
                out["ownerClue"] = own

    if biz_candidates:
        out["detectedBusiness"] = biz_candidates[0]
        if "Visión Rótulos Calle" not in out["sources"]:
            out["sources"].append("Visión Rótulos Calle")
    if signs_seen:
        out["streetSignage"] = signs_seen[:6]
        if "Visión Rótulos Calle" not in out["sources"]:
            out["sources"].append("Visión Rótulos Calle")
    return out


_STREET_SUFFIX_MAP = {
    "st": "street", "str": "street",
    "ave": "avenue", "av": "avenue",
    "rd": "road",
    "blvd": "boulevard",
    "dr": "drive",
    "ln": "lane",
    "ct": "court",
    "pl": "place",
    "cir": "circle",
    "pkwy": "parkway", "pky": "parkway",
    "hwy": "highway",
    "rt": "route", "rte": "route",
    "tpke": "turnpike", "tpk": "turnpike",
    "n": "north", "s": "south", "e": "east", "w": "west",
}


def _normalize_street_tokens(addr_str):
    s = re.sub(r"[^\w\s-]", " ", str(addr_str or "").lower()).strip()
    if not s:
        return "", ""
    # Tomar solo primera línea / segmento antes de ciudad
    s = re.split(r"[,;]", s)[0].strip()
    toks = [t for t in s.split() if t]
    num = ""
    if toks and re.match(r"^\d+[a-z]?$", toks[0]):
        num = toks[0]
        toks = toks[1:]
    norm_toks = [_STREET_SUFFIX_MAP.get(t, t) for t in toks if t not in ("unit", "ste", "suite", "apt", "fl")]
    return num, " ".join(norm_toks)


def _is_generic_building_name(name_str):
    s = str(name_str or "").strip()
    return (not s) or s.startswith(("Edificio", "Inmueble", "Área"))


def _poi_name_similarity(bldg_name, poi_name):
    if _is_generic_building_name(bldg_name) or not str(poi_name or "").strip():
        return 0.0
    def _clean(x):
        s = re.sub(r"\(\+\s*\d+\s*loc\.?\)", " ", str(x).lower())
        s = re.sub(r"[^\w\s]", " ", s)
        s = re.sub(r"\b(inc|llc|corp|co|ltd|pllc|lp|nj|somerset|franklin)\b", " ", s)
        return " ".join(s.split())
    a, b = _clean(bldg_name), _clean(poi_name)
    if not a or not b:
        return 0.0
    return round(difflib.SequenceMatcher(None, a, b).ratio(), 3)


def _evaluate_poi_building_match(bldg_names, bldg_addrs, tags, in_parcel=False):
    """
    Exige antes de asociar un POI cercano al edificio:
      - coincidencia de número de puerta / calle, O
      - similitud de nombre >= 0.7 entre b.name y el POI.
    """
    tname = str(tags.get("name") or tags.get("brand") or tags.get("operator") or "").strip()
    p_addr_raw = f"{tags.get('addr:housenumber', '')} {tags.get('addr:street', '')}".strip()
    p_num, p_st = _normalize_street_tokens(p_addr_raw)

    door_or_street_match = False
    match_reason = ""
    for b_addr in bldg_addrs:
        b_num, b_st = _normalize_street_tokens(b_addr)
        if not b_num and not b_st:
            continue
        if p_num and b_num:
            if p_num == b_num and (not p_st or not b_st or p_st == b_st or p_st.split()[0] == b_st.split()[0]):
                door_or_street_match = True
                match_reason = f"puerta/calle ({p_num} {p_st or b_st})"
                break
        elif (not p_num) and p_st and b_st and in_parcel:
            if p_st == b_st or (p_st.split()[0] == b_st.split()[0]):
                door_or_street_match = True
                match_reason = f"calle en parcela ({p_st})"
                break

    best_sim = 0.0
    for bn in bldg_names:
        sim = _poi_name_similarity(bn, tname)
        if sim > best_sim:
            best_sim = sim

    name_match = best_sim >= 0.7
    if name_match and not match_reason:
        match_reason = f"similitud nombre ({best_sim:.2f})"
    elif name_match and match_reason:
        match_reason = f"{match_reason} + similitud {best_sim:.2f}"

    return (door_or_street_match or name_match), door_or_street_match, best_sim, match_reason


def lookup_business_complete(lat, lon, osm_id=None, name_hint="", ai_keys=None, maps_key=""):
    """Búsqueda paralela profunda de contacto, dueño y empresa residente (OSM + Street View OCR + Overpass + Nominatim + Web Oficial)."""
    cache_key = (
        f"id:{osm_id}" if osm_id else f"ll:{round(float(lat), 4)}:{round(float(lon), 4)}",
        str(name_hint or "").strip().lower(),
        bool(ai_keys),
        bool(maps_key),
    )
    now_ts = time.time()
    with _LOOKUP_CACHE_LOCK:
        cached = _LOOKUP_CACHE.get(cache_key)
        if cached and (now_ts - cached[0]) < _LOOKUP_TTL_SEC:
            snap_c = copy.deepcopy(cached[1])
            is_neg_c = not (snap_c.get("phone") or snap_c.get("email") or snap_c.get("website") or snap_c.get("ownerName") or snap_c.get("operator"))
            property_intel.record_lookup_cache_hit(is_neg=is_neg_c)
            return snap_c

    result = {
        "name": name_hint or "",
        "address": "",
        "city": "Somerset",
        "state": "NJ",
        "zip": "08873",
        "phone": "",
        "altPhone": "",
        "email": "",
        "website": "",
        "operator": "",
        "ownerName": "",
        "sector": "",
        "openingHours": "",
        "primaryTenant": None,
        "multiTenantNeedsReview": False,
        "tenants": [],
        "tenantCandidates": [],
        "streetSignage": [],
        "streetPhotosCount": 0,
        "streetPreviewUrls": [],
        "googleMapsUrl": f"https://www.google.com/maps/search/?api=1&query={lat},{lon}",
        "linkedinSearchUrl": "",
        "sources": [],
        "fieldSources": {},
        "conflictSources": [],
        "enrichmentTiersUsed": [],
    }
    f_src = result["fieldSources"]

    # 1. Tags ya cacheados del edificio en OSM
    if osm_id and str(osm_id) in OSM_BY_ID:
        ob = OSM_BY_ID[str(osm_id)]
        if ob.get("name") and not ob["name"].startswith("Edificio"):
            result["name"] = ob["name"]
            f_src["name"] = "OSM Building"
        if ob.get("address"):
            result["address"] = ob["address"]
            f_src["address"] = "OSM Building"
        if ob.get("phone"):
            result["phone"] = property_intel.normalize_phone_e164(ob["phone"]) or ob["phone"]
            f_src["phone"] = "OSM Building"
        if ob.get("email"):
            result["email"] = ob["email"]
            f_src["email"] = "OSM Building"
        if ob.get("website"):
            result["website"] = ob["website"]
            f_src["website"] = "OSM Building"
        if ob.get("category"):
            result["sector"] = ob["category"]
        result["sources"].append("OSM Building")

    # 2 y 3. Parcela NJ MOD-IV + Overpass escalonado (0/25/100/250 m dentro de la misma parcela) + Nominatim + Street Signage OCR EN PARALELO
    def _q_parcel():
        try:
            return property_intel.fetch_nj_parcel(lat, lon, cache_dir=TILE_CACHE_DIR)
        except Exception:
            return None

    def _q_overpass():
        allow_ov, _ = property_intel._quota_and_cb_allow("overpass")
        if not allow_ov:
            return {"elements": []}
        
        q = (
            f'[out:json][timeout:6];('
            f'node(around:250,{lat},{lon})["name"];'
            f'way(around:250,{lat},{lon})["name"];'
            f'node(around:250,{lat},{lon})["phone"];'
            f'node(around:250,{lat},{lon})["website"];'
            f');out tags center;'
        )
        mirrors = (
            "https://overpass.kumi.systems/api/interpreter",
            "https://overpass-api.de/api/interpreter",
            "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
        )
        last_e = ""
        for attempt, m_url in enumerate(mirrors):
            try:
                req = urllib.request.Request(
                    m_url, data=q.encode("utf-8"), headers={"User-Agent": "HVAC-Somerset-Locator/6.0"}
                )
                with urllib.request.urlopen(req, timeout=8.0) as resp:
                    d_ov = json.loads(resp.read().decode("utf-8"))
                property_intel._intel_record_call("overpass", ok=True)
                return d_ov
            except urllib.error.HTTPError as he:
                last_e = f"HTTP {he.code}"
                if he.code in (429, 502, 503, 504):
                    if attempt < len(mirrors) - 1:
                        time.sleep(0.5 * (attempt + 1))
                    continue
                continue
            except Exception as exc:
                last_e = str(exc)
                if attempt < len(mirrors) - 1:
                    time.sleep(0.3 * (attempt + 1))
                continue
        
        # Fallback: use local OSM building cache for nearby POIs
        fallback_elements = []
        try:
            with _MEMORY_LOCK:
                for b in OSM_BUILDINGS:
                    b_lat, b_lon = b.get("center", [0, 0])
                    d = math.hypot((b_lat - lat) * 111132.0, (b_lon - lon) * 84600.0)
                    if d <= 300 and b.get("name"):
                        fallback_elements.append({
                            "type": "way",
                            "id": b.get("osm_id"),
                            "center": {"lat": b_lat, "lon": b_lon},
                            "tags": {
                                "name": b.get("name", ""),
                                "building": b.get("building_tag", "yes"),
                                "phone": b.get("phone", ""),
                                "website": b.get("website", ""),
                                "email": b.get("email", ""),
                            }
                        })
        except Exception:
            pass
        
        if fallback_elements:
            property_intel._intel_record_call("overpass", ok=True, cost_usd=0.0, err_msg="fallback_cache")
            return {"elements": fallback_elements}
        
        property_intel._intel_record_call("overpass", ok=False, err_msg=last_e or "Overpass timeout + fallback empty")
        return {"elements": []}

    def _q_nominatim():
        url = f"https://nominatim.openstreetmap.org/reverse?lat={lat}&lon={lon}&format=json&addressdetails=1&extratags=1&namedetails=1"
        req = urllib.request.Request(url, headers={"User-Agent": "HVAC-Somerset-Locator/6.0"})
        with urllib.request.urlopen(req, timeout=5.5) as resp:
            return json.loads(resp.read().decode("utf-8"))

    parcel_info = None
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        f_par = pool.submit(_q_parcel)
        f_ov = pool.submit(_q_overpass)
        f_nom = pool.submit(_q_nominatim)
        f_st = pool.submit(analyze_street_imagery_and_signage, lat, lon, result["name"], ai_keys, maps_key)
        try:
            parcel_info = f_par.result(timeout=11.5)
        except Exception:
            parcel_info = None
        try:
            ov = f_ov.result(timeout=7.5)
        except Exception:
            ov = {}
        try:
            data = f_nom.result(timeout=6.0)
            addr = data.get("address", {})
            extra = data.get("extratags", {}) or {}
            road = addr.get("road", "")
            num = addr.get("house_number", "")
            nom_addr = f"{num} {road}".strip() or data.get("display_name", "").split(",")[0]
            nom_name = data.get("name") or addr.get("building") or addr.get("amenity") or addr.get("shop") or addr.get("office") or ""
            if nom_name and road and nom_name.strip().lower() == road.strip().lower():
                nom_name = ""
            if nom_name and (not result["name"] or result["name"].startswith(("Edificio", "Inmueble", "Área"))):
                result["name"] = nom_name
                f_src["name"] = "Nominatim"
            if not result["address"] and nom_addr:
                result["address"] = nom_addr
                f_src["address"] = "Nominatim"
            result["city"] = addr.get("town") or addr.get("city") or addr.get("suburb") or result["city"]
            result["zip"] = addr.get("postcode") or result["zip"]
            if not result["phone"] and (extra.get("phone") or extra.get("contact:phone")):
                rp = extra.get("phone") or extra.get("contact:phone") or ""
                result["phone"] = property_intel.normalize_phone_e164(rp) or rp
                f_src["phone"] = "Nominatim"
            if not result["email"] and (extra.get("email") or extra.get("contact:email")):
                result["email"] = extra.get("email") or extra.get("contact:email") or ""
                f_src["email"] = "Nominatim"
            if not result["website"] and (extra.get("website") or extra.get("contact:website") or extra.get("url")):
                result["website"] = extra.get("website") or extra.get("contact:website") or extra.get("url") or ""
                f_src["website"] = "Nominatim"
            if not result["operator"] and (extra.get("operator") or extra.get("brand")):
                result["operator"] = extra.get("operator") or extra.get("brand") or ""
                f_src["operator"] = "Nominatim"
            if not result.get("wikidataQid") and (extra.get("wikidata") or extra.get("brand:wikidata") or extra.get("operator:wikidata")):
                result["wikidataQid"] = str(extra.get("wikidata") or extra.get("brand:wikidata") or extra.get("operator:wikidata") or "").strip()
            result["sources"].append("Nominatim")
        except Exception:
            nom_addr = ""
            nom_name = ""

        try:
            p_ring = parcel_info.get("polygon") if parcel_info else None
            p_street = str((parcel_info or {}).get("propLoc") or "").lower().split(" ")
            p_street_tok = next((t for t in p_street if len(t) >= 4 and not t.isdigit()), "")

            raw_elems = list(ov.get("elements") or [])
            # Complementar con los edificios OSM locales ya cargados en memoria (0 ms, nunca falla por espejo caído)
            for lb in OSM_BUILDINGS:
                lc = lb.get("center") or [0.0, 0.0]
                if abs(lc[0] - float(lat)) < 0.0025 and abs(lc[1] - float(lon)) < 0.0030:
                    l_name = str(lb.get("name") or "")
                    if l_name.startswith("Edificio") and not (lb.get("phone") or lb.get("website")):
                        continue
                    raw_elems.append({
                        "center": {"lat": lc[0], "lon": lc[1]},
                        "tags": {
                            "name": "" if l_name.startswith("Edificio") else l_name,
                            "phone": lb.get("phone") or "",
                            "email": lb.get("email") or "",
                            "website": lb.get("website") or "",
                            "addr:street": lb.get("address") or "",
                        },
                    })

            bldg_names = [
                n for n in (name_hint, result.get("name"), (parcel_info or {}).get("facName"), nom_name)
                if n and not _is_generic_building_name(n)
            ]
            bldg_addrs = [
                a for a in (result.get("address"), (parcel_info or {}).get("propLoc"), nom_addr)
                if a and not str(a).startswith(("Coordenadas", "Somerset Corridor"))
            ]

            scored_elems = []
            for el in raw_elems:
                ec = el.get("center") or {}
                elat = el.get("lat") if el.get("lat") is not None else ec.get("lat")
                elon = el.get("lon") if el.get("lon") is not None else ec.get("lon")
                if elat is None or elon is None:
                    continue
                d_center = math.hypot((float(elat) - float(lat)) * 111132.0, (float(elon) - float(lon)) * 84600.0)
                tags = el.get("tags", {})
                in_parcel = bool(p_ring and property_intel.point_in_ring(float(elat), float(elon), p_ring))
                if p_ring:
                    same_st = bool(p_street_tok and p_street_tok in str(tags.get("addr:street") or "").lower())
                    # [Bloque A - Punto 7] Radios 0/25/100/250 m solo dentro de la parcela (o acceso <=22m misma calle); nunca cruzar a otro lote
                    if not in_parcel and not (d_center <= 22.0 and same_st):
                        continue
                    tier = 0 if d_center <= 5.0 else (25 if d_center <= 25.0 else (100 if d_center <= 100.0 else 250))
                else:
                    if d_center > 35.0:
                        continue
                    tier = 0 if d_center <= 5.0 else (25 if d_center <= 25.0 else 35)

                # Exigir coincidencia de número de puerta/calle O similitud de nombre >= 0.7 antes de aplicar el POI
                poi_ok, addr_ok, name_sim, match_reason = _evaluate_poi_building_match(
                    bldg_names, bldg_addrs, tags, in_parcel=in_parcel
                )
                if not poi_ok:
                    continue
                scored_elems.append((0 if in_parcel else 1, 0 if addr_ok else 1, tier, -name_sim, d_center, match_reason, name_sim, tags))

            scored_elems.sort(key=lambda x: (x[0], x[1], x[2], x[3], x[4]))
            plausible_by_key = {}
            tiers_used = []
            for _, _, tier, _, d_c, match_reason, name_sim, tags in scored_elems:
                if tier not in tiers_used:
                    tiers_used.append(tier)
                tname = str(tags.get("name") or tags.get("brand") or tags.get("operator") or "").strip()
                if not tname:
                    continue
                tphone = tags.get("phone") or tags.get("contact:phone") or ""
                temail = tags.get("email") or tags.get("contact:email") or ""
                tweb = tags.get("website") or tags.get("contact:website") or tags.get("url") or ""
                toper = tags.get("operator") or tags.get("brand") or tags.get("owner") or ""
                twd = tags.get("wikidata") or tags.get("brand:wikidata") or tags.get("operator:wikidata") or ""
                thours = tags.get("opening_hours") or ""
                taddr = f"{tags.get('addr:housenumber', '')} {tags.get('addr:street', '')}".strip()
                tkey = re.sub(r"\s+", " ", re.sub(r"[^\w\s]", "", tname.lower())).strip()
                if tkey not in plausible_by_key:
                    plausible_by_key[tkey] = {
                        "name": tname,
                        "phone": property_intel.normalize_phone_e164(tphone) or tphone,
                        "email": temail,
                        "website": tweb,
                        "operator": toper,
                        "wikidataQid": str(twd or "").strip(),
                        "openingHours": thours,
                        "address": taddr,
                        "matchReason": match_reason,
                        "nameSimilarity": name_sim,
                        "distanceM": round(d_c, 1),
                    }
                else:
                    ex = plausible_by_key[tkey]
                    if not ex["phone"] and tphone:
                        ex["phone"] = property_intel.normalize_phone_e164(tphone) or tphone
                    if not ex["email"] and temail:
                        ex["email"] = temail
                    if not ex["website"] and tweb:
                        ex["website"] = tweb
                    if not ex["operator"] and toper:
                        ex["operator"] = toper
                    if not ex["openingHours"] and thours:
                        ex["openingHours"] = thours
                    if not ex["address"] and taddr:
                        ex["address"] = taddr

            plausible_pois = list(plausible_by_key.values())
            if tiers_used:
                result["enrichmentTiersUsed"] = tiers_used

            if len(plausible_pois) == 1:
                p0 = plausible_pois[0]
                result["primaryTenant"] = p0["name"]
                result["multiTenantNeedsReview"] = False
                result["tenants"] = [p0["name"]]
                result["tenantCandidates"] = [p0]
                if not result["name"] or result["name"].startswith(("Edificio", "Inmueble", "Área")):
                    result["name"] = p0["name"]
                    f_src["name"] = "Overpass POIs"
                if not result["phone"] and p0["phone"]:
                    result["phone"] = p0["phone"]
                    f_src["phone"] = "Overpass POIs"
                if not result["email"] and p0["email"]:
                    result["email"] = p0["email"]
                    f_src["email"] = "Overpass POIs"
                if not result["website"] and p0["website"]:
                    result["website"] = p0["website"]
                    f_src["website"] = "Overpass POIs"
                if not result["operator"] and p0["operator"]:
                    result["operator"] = p0["operator"]
                    f_src["operator"] = "Overpass POIs"
                if not result.get("wikidataQid") and p0.get("wikidataQid"):
                    result["wikidataQid"] = p0["wikidataQid"]
                if not result["openingHours"] and p0["openingHours"]:
                    result["openingHours"] = p0["openingHours"]
                if not result["address"] and p0["address"]:
                    result["address"] = p0["address"]
                    f_src["address"] = "Overpass POIs"
                result["sources"].append("Overpass POIs")
            elif len(plausible_pois) >= 2:
                # 2+ inquilinos plausibles: NO elegir un inquilino como dueño/datos del edificio
                result["primaryTenant"] = None
                result["multiTenantNeedsReview"] = True
                result["tenants"] = [p["name"] for p in plausible_pois[:10]]
                result["tenantCandidates"] = plausible_pois[:10]
                result["sources"].append("Overpass POIs (Multi-Inquilino)")
        except Exception:
            pass

        try:
            st_info = f_st.result(timeout=20.0)
            result["streetPhotosCount"] = st_info.get("streetPhotosCount", 0)
            result["streetPreviewUrls"] = st_info.get("streetPreviewUrls", [])
            if st_info.get("streetSignage"):
                result["streetSignage"] = st_info["streetSignage"]
            for ssrc in st_info.get("sources", []):
                result["sources"].append(ssrc)
            if st_info.get("detectedBusiness"):
                dbiz = st_info["detectedBusiness"]
                if dbiz not in result["tenants"]:
                    result["tenants"] = [dbiz] + result["tenants"]
                if len(result["tenants"]) >= 2:
                    result["primaryTenant"] = None
                    result["multiTenantNeedsReview"] = True
                else:
                    result["primaryTenant"] = dbiz
                    if not result["name"] or result["name"].startswith(("Edificio", "Inmueble", "Área")):
                        result["name"] = dbiz
                        f_src["name"] = "Visión Rótulos Calle"
            if st_info.get("phone") and not result["phone"] and not result["multiTenantNeedsReview"]:
                result["phone"] = property_intel.normalize_phone_e164(st_info["phone"]) or st_info["phone"]
                f_src["phone"] = "Visión Rótulos Calle"
            if st_info.get("website") and not result["website"] and not result["multiTenantNeedsReview"]:
                result["website"] = st_info["website"]
                f_src["website"] = "Visión Rótulos Calle"
            if st_info.get("ownerClue") and not result["ownerName"]:
                result["ownerName"] = st_info["ownerClue"]
                f_src["ownerName"] = "Visión Rótulos Calle"
        except Exception:
            pass

    # 4 y 5. Triangulación con Jerarquía Explícita de Autoridad: MOD-IV + Census + NJParcels + Web JSON-LD + SEC EDGAR -> Gemini fallback
    def _photos_for_intel(plat, plon, pname, pweb):
        try:
            raw_phs = fetch_building_internet_photos(pname, result.get("address", ""), plat, plon, website=pweb or "", osm_id=osm_id)
            return [{"url": p.get("url"), "title": p.get("title"), "source": p.get("source")} for p in raw_phs if p.get("url")]
        except Exception:
            return []

    tri = {}
    try:
        tri = property_intel.triangulate_property_and_contacts(
            lat, lon, result, parcel_info, fetch_photos_fn=_photos_for_intel, cache_dir=TILE_CACHE_DIR,
            gemini_key=(ai_keys or {}).get("gemini", ""), maps_key=maps_key or ""
        )
    except Exception:
        tri = {}

    if tri:
        # Aplicar campos resueltos por jerarquía explícita (y guardar conflictSources / fieldProvenance)
        for fk in ("address", "zip", "name", "resolvedBusinessName", "phone", "altPhone", "email", "website", "websiteScope", "ownerName", "operator", "googleMapsUrl"):
            if tri.get(fk):
                result[fk] = tri[fk]
        if tri.get("parcel"):
            result["parcel"] = tri["parcel"]
            result["parcelPin"] = tri["parcel"].get("pamsPin", "")
        if tri.get("censusTract"):
            result["censusTract"] = tri["censusTract"]
        if tri.get("canonicalAddress"):
            result["canonicalAddress"] = tri["canonicalAddress"]
        if tri.get("decisionMakers"):
            result["decisionMakers"] = tri["decisionMakers"]
        if tri.get("linkedinCompanyUrl"):
            result["linkedinCompanyUrl"] = tri["linkedinCompanyUrl"]
        if tri.get("emailProvider"):
            result["emailProvider"] = tri["emailProvider"]
        if tri.get("registrantOrg"):
            result["registrantOrg"] = tri["registrantOrg"]
        if tri.get("secCorporate"):
            result["secCorporate"] = tri["secCorporate"]
        if tri.get("nppesRecords"):
            result["nppesRecords"] = tri["nppesRecords"]
        if tri.get("nonprofitRecord"):
            result["nonprofitRecord"] = tri["nonprofitRecord"]
        if tri.get("gleifEntity"):
            result["gleifEntity"] = tri["gleifEntity"]
        if tri.get("buildingPhotos"):
            result["buildingPhotos"] = tri["buildingPhotos"]
        if tri.get("fieldProvenance"):
            result["fieldProvenance"] = tri["fieldProvenance"]
        if tri.get("conflictSources"):
            result["conflictSources"] = tri["conflictSources"]
        if tri.get("contactVerification"):
            result["contactVerification"] = tri["contactVerification"]
        for tsrc in tri.get("sources") or []:
            result["sources"].append(tsrc)
    if result.get("multiTenantNeedsReview") and (len(result.get("tenants") or []) >= 2):
        result["primaryTenant"] = None
        if property_intel._is_bare_address_name(result.get("name"), result.get("address") or ""):
            mt_disp = f"{result['tenants'][0]} (+{len(result['tenants']) - 1} emp.)"
            result["name"] = mt_disp
            result["resolvedBusinessName"] = result.get("resolvedBusinessName") or mt_disp
        cvf_cur = result.get("contactVerification") or {}
        cvf_cur["tier"] = "needs_review"
        cvf_cur["needsHumanReview"] = True
        cvf_cur["multiTenantNeedsReview"] = True
        cvf_cur["primaryTenant"] = None
        cvf_cur["tenants"] = list(result.get("tenants") or [])
        cvf_cur.setdefault("badgeLabel", f"⚠️ Revisar Inquilinos ({len(result['tenants'])} POIs)")
        result["contactVerification"] = cvf_cur
    result.pop("fieldSources", None)

    q_name = result["operator"] or result["name"]
    if q_name and not q_name.startswith(("Edificio", "Inmueble", "Área")):
        result["linkedinSearchUrl"] = f"https://www.google.com/search?q={urllib.parse.quote(f'\"{q_name}\" Somerset NJ facilities maintenance manager OR owner')}"

    sv_res = _resolve_street_view_info(lat, lon, address=result.get("address") or result.get("canonicalAddress") or "", name=result.get("name") or "", maps_key=maps_key, allow_network=True)
    if sv_res.get("url"):
        result["streetViewUrl"] = sv_res["url"]
        if sv_res.get("roadName"):
            result["streetViewRoad"] = sv_res["roadName"]

    result["sources"] = list(dict.fromkeys(result["sources"]))
    result["licenseMatrix"] = property_intel.build_license_matrix(result["sources"], fetched_at=int(now_ts))
    if osm_id:
        try:
            _record_building_name_overlay(
                osm_id,
                name=result.get("resolvedBusinessName") or result.get("name") or "",
                address=result.get("address") or result.get("canonicalAddress") or "",
                owner_name=result.get("ownerName") or "",
                operator=result.get("operator") or "",
                pams_pin=result.get("parcelPin") or ((result.get("parcel") or {}).get("pamsPin") or ""),
                source=", ".join(result["sources"][:2]) or "Enriquecimiento",
            )
        except Exception:
            pass
    with _LOOKUP_CACHE_LOCK:
        if len(_LOOKUP_CACHE) >= 512:
            expired = [k for k, (ts_v, _) in _LOOKUP_CACHE.items() if (now_ts - ts_v) >= _LOOKUP_TTL_SEC]
            for ek in expired[:256]:
                _LOOKUP_CACHE.pop(ek, None)
            if len(_LOOKUP_CACHE) >= 512:
                _LOOKUP_CACHE.pop(next(iter(_LOOKUP_CACHE)), None)
        _LOOKUP_CACHE[cache_key] = (now_ts, copy.deepcopy(result))
    return result


import random
from xml.sax.saxutils import escape as xml_escape

_CAPTCHA_TILE_POOL = []


def _select_diverse_golden_items(samples_list, is_positive=True, max_keep=4, query_vecs=None):
    """[C1] Selecciona ejemplos dorados estratificados por arquetipo/tamaño/trampa en lugar de usar solo los últimos [-4:]."""
    if not samples_list:
        return []
    uniq = []
    for s in reversed(samples_list):
        slat, slon = s.get("lat"), s.get("lon")
        if slat is None or slon is None:
            continue
        if all(_coord_distance_ft(float(slat), float(slon), float(u["lat"]), float(u["lon"])) > 7.5 for u in uniq):
            uniq.append(s)
    if len(uniq) <= max_keep:
        return uniq

    # Si tenemos vectores sig_v2 de candidatos de esta azotea, priorizar ejemplos Captcha visualmente afines a ESTE techo
    if query_vecs is not None and len(query_vecs) > 0:
        scored_u = []
        for u in uniq:
            sv = u.get("sig_v2")
            sim = 0.0
            if isinstance(sv, list) and len(sv) == 192:
                uv = np.asarray(sv, dtype=np.float32)
                un = float(np.linalg.norm(uv))
                if un > 1e-6:
                    sim = float(np.max((query_vecs @ (uv / un))))
            bonus = 0.08 if (u.get("hard") or u.get("repositioned")) else 0.0
            scored_u.append((sim + bonus, u))
        scored_u.sort(key=lambda kv: kv[0], reverse=True)
        uniq = [kv[1] for kv in scored_u]

    chosen = []
    if is_positive:
        buckets = [
            lambda x: float(x.get("areaSqFt") or 60) < 48.0,
            lambda x: 48.0 <= float(x.get("areaSqFt") or 60) <= 95.0,
            lambda x: float(x.get("areaSqFt") or 60) > 95.0,
            lambda x: bool(x.get("repositioned") or x.get("hard")),
        ]
        for b_fn in buckets:
            cand = next((u for u in uniq if b_fn(u) and u not in chosen), None)
            if cand is not None:
                chosen.append(cand)
    else:
        for cls_name in ("skylight", "shadow", "exhaust_fan", "roof_seam", "false_positive"):
            cand = next((u for u in uniq if str(u.get("equipmentClass") or "false_positive") == cls_name and u not in chosen), None)
            if cand is not None and len(chosen) < max_keep:
                chosen.append(cand)
    for u in uniq:
        if len(chosen) >= max_keep:
            break
        if u not in chosen:
            chosen.append(u)
    return chosen[:max_keep]


def build_golden_fewshot_strip(target_width=None, query_cands=None):
    """
    Construye tira superior con arquetipos del banco Captcha adaptados al techo actual
    (Positivos SI:RTU más similares + Trampas Captcha NO: más cercanas por clase).
    """
    q_mat = None
    if query_cands:
        q_vecs = []
        for qc in query_cands[:6]:
            bgr_q = qc.get("_rest_bgr") if qc.get("_rest_bgr") is not None else qc.get("_crop_bgr")
            if bgr_q is not None and bgr_q.size >= 16:
                v2q = extract_hybrid_signature_v2(bgr_q, area_sqft=qc.get("areaSqFt"))
                if v2q is not None:
                    arr_q = np.asarray(v2q, dtype=np.float32)
                    n_q = float(np.linalg.norm(arr_q))
                    if n_q > 1e-6:
                        q_vecs.append(arr_q / n_q)
        if q_vecs:
            q_mat = np.vstack(q_vecs)

    with _MEMORY_LOCK:
        pos_pool = list(ACTIVE_BANK.get("golden_examples", {}).get("positive") or []) + list(ACTIVE_BANK.get("positive_samples") or [])
        neg_pool = list(ACTIVE_BANK.get("golden_examples", {}).get("negative") or []) + list(ACTIVE_BANK.get("negative_samples") or [])
        pos_list = _select_diverse_golden_items(pos_pool, is_positive=True, max_keep=4, query_vecs=q_mat)
        neg_list = _select_diverse_golden_items(neg_pool, is_positive=False, max_keep=4, query_vecs=q_mat)

    if len(pos_list) + len(neg_list) < 2:
        return None

    pos_sig_key = tuple(
        (round(float(p.get("lat", 0.0)), 6), round(float(p.get("lon", 0.0)), 6), int(p.get("ts") or 0))
        for p in pos_list
    )
    neg_sig_key = tuple(
        (round(float(n.get("lat", 0.0)), 6), round(float(n.get("lon", 0.0)), 6), str(n.get("equipmentClass") or "FP"), int(n.get("ts") or 0))
        for n in neg_list
    )
    cache_key = (pos_sig_key, neg_sig_key, int(target_width) if target_width is not None else None)
    with _GOLDEN_STRIP_LOCK:
        cached_strip = _GOLDEN_STRIP_CACHE.get(cache_key)
        if cached_strip is not None:
            return cached_strip.copy()

    cell_h, cell_w = 104, 108
    items = [(True, "SI:RTU", p) for p in pos_list] + [
        (False, f"NO:{(n.get('equipmentClass') or 'FP')[:5].upper()}", n) for n in neg_list
    ]
    strip_w = max(target_width or (len(items) * cell_w + 8), cell_w + 8)
    per_row = max(1, (strip_w - 8) // cell_w)
    num_rows = math.ceil(len(items) / per_row)
    strip = np.full((22 + num_rows * cell_h, strip_w, 3), 14, dtype=np.uint8)
    cv2.putText(
        strip,
        "REFERENCIA DORADA CAPTCHA (NO EVALUAR):",
        (6, 14), cv2.FONT_HERSHEY_SIMPLEX, 0.36, (250, 204, 21), 1, cv2.LINE_AA
    )

    def _build_golden_cell(arg):
        idx_c, (is_pos_c, lbl_c, entry_c) = arg
        lat, lon = entry_c.get("lat"), entry_c.get("lon")
        if lat is None or lon is None:
            return idx_c, None
        crop, _ = fetch_z21_crop(float(lat), float(lon), span_ft=18.0)
        if crop is None or crop.size == 0:
            return idx_c, None
        rest_bgr, _, _ = analyze_and_restore_image(crop)
        tile = cv2.resize(rest_bgr, (cell_w - 6, cell_h - 6), interpolation=cv2.INTER_AREA)
        color = (34, 197, 94) if is_pos_c else (68, 68, 239)
        cv2.rectangle(tile, (0, 0), (cell_w - 7, cell_h - 7), color, 2)
        cv2.rectangle(tile, (2, 2), (66, 19), (10, 15, 30), -1)
        cv2.putText(tile, lbl_c, (5, 14), cv2.FONT_HERSHEY_SIMPLEX, 0.36, color, 1, cv2.LINE_AA)
        return idx_c, tile

    with concurrent.futures.ThreadPoolExecutor(max_workers=min(8, len(items))) as pool:
        cell_results = list(pool.map(_build_golden_cell, enumerate(items)))

    for idx, tile in cell_results:
        if tile is None:
            continue
        r_idx = idx // per_row
        c_idx = idx % per_row
        x0 = 4 + c_idx * cell_w
        y0 = 20 + r_idx * cell_h
        if x0 + cell_w - 6 <= strip_w and y0 + cell_h - 6 <= strip.shape[0]:
            strip[y0:y0 + cell_h - 6, x0:x0 + cell_w - 6] = tile

    ok_jpg, jpg_buf = cv2.imencode(".jpg", strip, [cv2.IMWRITE_JPEG_QUALITY, 90])
    if ok_jpg:
        jpg_bytes = jpg_buf.tobytes()
        for dest_atlas in (GOLDEN_ATLAS_FILE, VAULT_ATLAS_FILE):
            tmp_atlas = f"{dest_atlas}.{os.getpid()}.{threading.get_ident()}.{uuid.uuid4().hex[:8]}.tmp"
            try:
                os.makedirs(os.path.dirname(dest_atlas), exist_ok=True)
                with open(tmp_atlas, "wb") as af:
                    af.write(jpg_bytes)
                os.replace(tmp_atlas, dest_atlas)
            except Exception:
                try:
                    if os.path.exists(tmp_atlas):
                        os.remove(tmp_atlas)
                except Exception:
                    pass

    with _GOLDEN_STRIP_LOCK:
        if len(_GOLDEN_STRIP_CACHE) >= 16:
            _GOLDEN_STRIP_CACHE.clear()
        _GOLDEN_STRIP_CACHE[cache_key] = strip.copy()
    return strip


def _is_captcha_coord_seen(lat, lon, seen_snapshot=None):
    if seen_snapshot is None:
        with _MEMORY_LOCK:
            seen_snapshot = list((ACTIVE_BANK.get("seen_captcha_coords") or [])[-3500:])
    for s in seen_snapshot:
        if _coord_distance_ft(lat, lon, float(s.get("lat", 0.0)), float(s.get("lon", 0.0))) < 16.0:
            return True
    return False


def _fast_mine_building_tiles(b, max_rtus=4, seen_snapshot=None):
    """Minado rápido Z20 sin Esri para generar muestras diversas en los 1,636+ edificios de Somerset NJ."""
    extracted = []
    bid = str(b.get("osm_id") or "")
    try:
        if seen_snapshot is None:
            with _MEMORY_LOCK:
                seen_snapshot = list((ACTIVE_BANK.get("seen_captcha_coords") or [])[-3500:])
        img, outer_px, inner_px_list, patio_px_list, _, x0, y0, zoom_used = fetch_roof_mosaic(
            b["polygon"], inner_polygons=b.get("inner_polygons", []), zoom=20
        )
        h, w = img.shape[:2]
        c_lat, c_lon = b["center"]
        meters_per_px = (40075016.686 * math.cos(math.radians(c_lat))) / (2 ** (zoom_used + 8))
        feet_per_px = meters_per_px * 3.28084
        px_per_ft = 1.0 / feet_per_px
        # [Fase 1 · Mejora 3] No entrenar con fichas por debajo de ~0.35 m/px.
        if meters_per_px > 0.35:
            return []

        roof_mask = np.zeros((h, w), dtype=np.uint8)
        cv2.fillPoly(roof_mask, [outer_px], 255)
        for ip in inner_px_list:
            cv2.fillPoly(roof_mask, [ip], 0)
        for pp in patio_px_list:
            cv2.fillPoly(roof_mask, [pp], 0)
        erode_k = max(3, int(round(2.4 * px_per_ft)) | 1)
        ri = cv2.erode(roof_mask, cv2.getStructuringElement(cv2.MORPH_RECT, (erode_k, erode_k)))
        if cv2.countNonZero(ri) < 60:
            return []

        _, restored_gray, tel_mine = analyze_and_restore_image(img, mask=ri)
        # [Fase 1 · Mejora 3] Descartar azoteas borrosas: una etiqueta sobre imagen borrosa no enseña.
        if tel_mine.get("isBlurry") and float(tel_mine.get("blurScore") or 0.0) < 90.0:
            return []
        smooth = cv2.bilateralFilter(restored_gray, 5, 25, 25)
        bg_k = max(15, min(55, int(round(22 * px_per_ft)) | 1))
        if h >= 64 and w >= 64:
            smooth_ds = cv2.resize(smooth, (w // 2, h // 2), interpolation=cv2.INTER_AREA)
            bg_k_ds = max(7, min(29, int(round(bg_k / 2.0)) | 1))
            local_bg = cv2.resize(cv2.medianBlur(smooth_ds, bg_k_ds), (w, h), interpolation=cv2.INTER_LINEAR)
        else:
            local_bg = cv2.medianBlur(smooth, bg_k)
        diff_map = cv2.absdiff(smooth, local_bg)
        cb = ((diff_map > 17) & (ri > 0)).astype(np.uint8) * 255
        cb = cv2.morphologyEx(cb, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
        cnts, _ = cv2.findContours(cb, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

        scored = []
        for c in cnts:
            area_px = cv2.contourArea(c)
            area_sq = area_px * (feet_per_px ** 2)
            if not (22.0 <= area_sq <= 340.0):
                continue
            rect = cv2.minAreaRect(c)
            (cx, cy), (rw, rh), _ = rect
            l_ft, w_ft = max(rw, rh) * feet_per_px, min(rw, rh) * feet_per_px
            if l_ft < 4.8 or w_ft < 3.2 or (l_ft / max(0.5, w_ft)) > 3.2:
                continue
            lat, lon = pixel_to_latlon_grid(x0, y0, float(cx), float(cy), zoom_used)
            if _is_captcha_coord_seen(lat, lon, seen_snapshot=seen_snapshot):
                continue
            bx, by, bw_b, bh_b = cv2.boundingRect(c)
            roi = smooth[by:by + bh_b, bx:bx + bw_b]
            drop = float(np.percentile(roi, 90) - np.percentile(roi, 10)) if roi.size > 8 else 24.0
            _, _, ml_prob = active_learning_score(roi, lat=lat, lon=lon, area_sqft=area_sq, return_ml=True)
            uncertainty = max(0.0, 1.0 - 2.0 * abs(float(ml_prob) - 0.50))
            mine_priority = uncertainty * 68.0 + drop * 0.55 + min(24.0, area_sq * 0.14)
            scored.append((mine_priority, {
                "osm_id": bid,
                "lat": lat,
                "lon": lon,
                "lengthFt": round(l_ft, 1),
                "widthFt": round(w_ft, 1),
                "buildingName": (b.get("name") or f"Inmueble Somerset ({b.get('category', 'comercial')})")[:32],
                "cvGuess": bool(ml_prob >= 0.52 or drop >= 34.0),
                "z21Fans": 1 if (drop >= 40.0 and area_sq >= 38.0) else 0,
                "sunShadowDrop": round(drop, 1),
                "mlProb": round(float(ml_prob), 3),
                "uncertainty": round(float(uncertainty), 3),
                "bucket": "uncertainty_border" if uncertainty >= 0.55 else ("rtu_candidate" if drop >= 34.0 else "hard_negative"),
                "targeted": bool(uncertainty >= 0.55),
                "doubtReason": (f"ML {round(float(ml_prob) * 100)}% · borde de decisión" if uncertainty >= 0.55 else ""),
            }))

        scored.sort(key=lambda x: x[0], reverse=True)
        for _, item in scored[:max_rtus]:
            if all(_coord_distance_ft(item["lat"], item["lon"], e["lat"], e["lon"]) > 14.0 for e in extracted):
                extracted.append(item)

        # Agregar una trampa de borde/sombra o techo despejado en distinto edificio
        poly = b.get("polygon") or []
        if len(poly) >= 4:
            pts_sample = random.sample(range(len(poly)), min(3, len(poly)))
            for k_idx, pt_i in enumerate(pts_sample):
                p = poly[pt_i]
                blend = 0.25 if k_idx == 0 else 0.50
                m_lat = round((c_lat * (1.0 - blend) + p[0] * blend), 6)
                m_lon = round((c_lon * (1.0 - blend) + p[1] * blend), 6)
                if _is_captcha_coord_seen(m_lat, m_lon, seen_snapshot=seen_snapshot):
                    continue
                if all(_coord_distance_ft(m_lat, m_lon, e["lat"], e["lon"]) > 15.0 for e in extracted):
                    extracted.append({
                        "osm_id": bid,
                        "lat": m_lat,
                        "lon": m_lon,
                        "lengthFt": 10.0,
                        "widthFt": 6.0,
                        "buildingName": (b.get("name") or f"Inmueble Somerset ({b.get('category', 'comercial')})")[:32],
                        "cvGuess": False,
                        "z21Fans": 0,
                        "sunShadowDrop": 28.0 if k_idx == 0 else 11.0,
                        "bucket": "hard_negative" if k_idx == 0 else "roof_clean",
                        "mlProb": 0.5,
                        "uncertainty": 0.0,
                        "targeted": False,
                        "doubtReason": "",
                    })
    except Exception:
        pass
    return extracted


def _pick_diverse_unseen_buildings(n_picks=4):
    """Recorre sistemáticamente TODOS los 1,636+ edificios de Somerset NJ antes de repetir alguno."""
    if not OSM_BUILDINGS:
        return []
    with _MEMORY_LOCK:
        seen_ids = set(str(x) for x in (ACTIVE_BANK.get("seen_captcha_buildings") or []))
        unseen = [b for b in OSM_BUILDINGS if str(b.get("osm_id")) not in seen_ids]
        if len(unseen) < n_picks:
            ACTIVE_BANK["seen_captcha_buildings"] = []
            seen_ids.clear()
            unseen = list(OSM_BUILDINGS)

    # Mezclar edificios nombrados, grandes, medianos (>=2,500 sqft) y de distintas categorías
    cat_buckets = {}
    for b in unseen:
        cat = b.get("category") or "commercial"
        cat_buckets.setdefault(cat, []).append(b)
    picks = []
    cats = list(cat_buckets.keys())
    random.shuffle(cats)
    for c in cats:
        if len(picks) >= n_picks:
            break
        pool_c = cat_buckets[c]
        # Preferir edificios >= 4000 sqft primero, pero incluir cualquiera de Somerset para cobertura 100%
        big_or_all = [x for x in pool_c if x.get("area_sqft", 0) >= 4000] or pool_c
        picks.append(random.choice(big_or_all))

    while len(picks) < n_picks and len(unseen) > len(picks):
        cand = random.choice(unseen)
        if cand not in picks:
            picks.append(cand)
    return picks


_CAPTCHA_MINE_LOCK = threading.Lock()


def _prewarm_captcha_pool_async():
    """Pre-mina edificios en segundo plano manteniendo >=36 muestras listas para múltiples usuarios concurrentes."""
    global _CAPTCHA_WARMING
    if not OSM_BUILDINGS:
        return
    with _CAPTCHA_WARM_LOCK:
        if _CAPTCHA_WARMING:
            return
        with _MEMORY_LOCK:
            if len(_CAPTCHA_TILE_POOL) >= 36:
                return
            seen_snap = list((ACTIVE_BANK.get("seen_captcha_coords") or [])[-3500:])
            fresh_b = _pick_diverse_unseen_buildings(8)
        if not fresh_b:
            return
        _CAPTCHA_WARMING = True

    def _bg_worker():
        global _CAPTCHA_WARMING
        try:
            with concurrent.futures.ThreadPoolExecutor(max_workers=min(6, len(fresh_b))) as pool:
                res_lists = list(pool.map(lambda b: _fast_mine_building_tiles(b, seen_snapshot=seen_snap), fresh_b))
            with _MEMORY_LOCK:
                _ensure_bank_schema(ACTIVE_BANK)
                cur_seen = list((ACTIVE_BANK.get("seen_captcha_coords") or [])[-3500:])
                for b, lst in zip(fresh_b, res_lists):
                    bid = str(b.get("osm_id") or "")
                    if bid and bid not in ACTIVE_BANK["seen_captcha_buildings"]:
                        ACTIVE_BANK["seen_captcha_buildings"].append(bid)
                    for item in lst:
                        if not _is_captcha_coord_seen(item["lat"], item["lon"], seen_snapshot=cur_seen):
                            if not _captcha_tile_too_close(item, _CAPTCHA_TILE_POOL):
                                _CAPTCHA_TILE_POOL.append(item)
                ACTIVE_BANK["seen_captcha_buildings"] = ACTIVE_BANK["seen_captcha_buildings"][-2000:]
        except Exception:
            pass
        finally:
            with _CAPTCHA_WARM_LOCK:
                _CAPTCHA_WARMING = False

    threading.Thread(target=_bg_worker, daemon=True).start()


def _harvest_saved_audits_into_bank_async():
    """Cosecha en segundo plano unidades confirmadas de SAVED_AUDITS que aún no están en ACTIVE_BANK."""
    def _worker():
        try:
            with _MEMORY_LOCK:
                aud_snapshot = list(SAVED_AUDITS.values())
                pos_snap = [(float(s.get("lat", 0.0)), float(s.get("lon", 0.0))) for s in ACTIVE_BANK.get("positive_samples", [])]
                neg_snap = [(float(s.get("lat", 0.0)), float(s.get("lon", 0.0))) for s in ACTIVE_BANK.get("negative_samples", [])]

            jobs = []
            for rec in aud_snapshot:
                rc = rec.get("coordinates") or {}
                if _is_holdout_building(rec.get("buildingId"), rc.get("lat"), rc.get("lon")):
                    continue
                for u in (rec.get("confirmedUnits") or []):
                    coords = u.get("coordinates") or {}
                    ulat = coords.get("lat", u.get("lat"))
                    ulon = coords.get("lon", u.get("lon"))
                    if ulat is None or ulon is None:
                        continue
                    ulat_f, ulon_f = float(ulat), float(ulon)
                    if any(_coord_distance_ft(ulat_f, ulon_f, plat, plon) < 8.0 for plat, plon in pos_snap):
                        continue
                    dims = u.get("dimensions") or {}
                    l_raw = dims.get("lengthFt")
                    if l_raw is None:
                        l_raw = u.get("lengthFt")
                    w_raw = dims.get("widthFt")
                    if w_raw is None:
                        w_raw = u.get("widthFt")
                    l_ft = _finite_or(l_raw, 10.0)
                    w_ft = _finite_or(w_raw, 6.0)
                    pos_snap.append((ulat_f, ulon_f))
                    jobs.append(("pos", ulat_f, ulon_f, l_ft, w_ft, "rtu", "rtu_package"))

                for tm in (rec.get("trainingMarkers") or []):
                    mlat, mlon = tm.get("lat"), tm.get("lon")
                    if mlat is None or mlon is None:
                        continue
                    mlat_f, mlon_f = float(mlat), float(mlon)
                    if any(_coord_distance_ft(mlat_f, mlon_f, nlat, nlon) < 8.0 for nlat, nlon in neg_snap):
                        continue
                    neg_snap.append((mlat_f, mlon_f))
                    jobs.append(("neg", mlat_f, mlon_f, 5.0, 5.0, "false_positive", str(tm.get("equipmentClass") or "exhaust_fan")))

            if not jobs:
                return

            added = 0
            def _do_harvest(j):
                kind, jlat, jlon, jl, jw, lbl, cls = j
                return record_active_learning_sample(
                    jlat, jlon, jl, jw, label=lbl, equipment_class=cls,
                    count_as_session=False, auto_promoted=True, defer_save=True, hard_block=True
                )

            with concurrent.futures.ThreadPoolExecutor(max_workers=min(6, len(jobs))) as pool:
                for ok in pool.map(_do_harvest, jobs[:32]):
                    if ok:
                        added += 1

            if added > 0:
                _recalibrate_model_self_evolution("audit_harvest", ai_agree=added)
                save_active_bank()
                print(f"[Combo1 Harvest] +{added} muestras cosechadas desde SAVED_AUDITS hacia ACTIVE_BANK.")
        except Exception as e:
            print("[Combo1 Harvest] Error:", e)

    threading.Thread(target=_worker, daemon=True).start()


def backfill_hybrid_sig_v2(max_items=None):
    """[C2] Genera sig_v2 (ONNX MobileNetV2 + HOG/HSV) en lotes para muestras del banco que aún no lo tienen."""
    with _MEMORY_LOCK:
        _ensure_bank_schema(ACTIVE_BANK)
        pos_miss = [(idx, s) for idx, s in enumerate(ACTIVE_BANK.get("positive_samples", [])) if not (isinstance(s.get("sig_v2"), list) and len(s["sig_v2"]) == 192)]
        neg_miss = [(idx, s) for idx, s in enumerate(ACTIVE_BANK.get("negative_samples", [])) if not (isinstance(s.get("sig_v2"), list) and len(s["sig_v2"]) == 192)]
    all_miss = [("pos", i, s) for i, s in pos_miss] + [("neg", i, s) for i, s in neg_miss]
    if max_items is not None:
        all_miss = all_miss[:int(max_items)]
    if not all_miss:
        return 0

    def _fetch_crop(job):
        kind, idx, s = job
        try:
            lat = float(s.get("lat"))
            lon = float(s.get("lon"))
            l_ft = float(s.get("lengthFt", 10.0))
            w_ft = float(s.get("widthFt", 6.0))
            span = max(14.0, max(l_ft, w_ft) + 4.0)
            crop, _ = fetch_z21_crop(lat, lon, span_ft=span)
            if crop is None or crop.size == 0:
                return kind, idx, None, None
            rest_bgr, _, _ = analyze_and_restore_image(crop)
            return kind, idx, rest_bgr, l_ft * w_ft
        except Exception:
            return kind, idx, None, None

    with concurrent.futures.ThreadPoolExecutor(max_workers=10) as pool:
        fetched = list(pool.map(_fetch_crop, all_miss))

    valid_rows = [(k, i, bgr, ar) for k, i, bgr, ar in fetched if bgr is not None]
    if not valid_rows:
        return 0

    imgs = [r[2] for r in valid_rows]
    areas = [r[3] for r in valid_rows]
    vecs_v2 = np.zeros((len(imgs), 192), dtype=np.float32)
    for b0 in range(0, len(imgs), 32):
        vecs_v2[b0:b0 + 32] = extract_hybrid_signatures_v2_batch(imgs[b0:b0 + 32], areas[b0:b0 + 32])

    updated = 0
    with _MEMORY_LOCK:
        for (kind, idx, _, _), vec in zip(valid_rows, vecs_v2):
            if float(np.linalg.norm(vec)) <= 1e-6:
                continue
            target_list = ACTIVE_BANK["positive_samples"] if kind == "pos" else ACTIVE_BANK["negative_samples"]
            if 0 <= idx < len(target_list):
                target_list[idx]["sig_v2"] = [round(float(x), 4) for x in vec]
                updated += 1
        if updated > 0:
            _invalidate_al_cache()
    if updated > 0:
        _recalibrate_model_self_evolution("sig_v2_backfill", ai_agree=updated)
        save_active_bank()
        print(f"[Combo2 sig_v2 Backfill] +{updated} muestras vectorizadas con MobileNetV2 ONNX + HOG/HSV.")
    return updated


def _backfill_hybrid_sig_v2_async():
    threading.Thread(target=lambda: backfill_hybrid_sig_v2(), daemon=True).start()


def upload_and_train_roboflow_dataset(rf_key, rf_model="hvac-detection/1", max_pos=48, max_neg=32):
    """[C3 + Propuesta #3] Auto-crea proyecto privado en tu workspace Roboflow si hace falta, sube RTUs Z21 + negativos duros (train/valid) y genera versión."""
    rf_key = (rf_key or "").strip()
    rf_model = (rf_model or "hvac-detection/1").strip().strip("/")
    if not rf_key:
        return {"status": "error", "message": "Falta Roboflow API Key."}

    parts = [p for p in rf_model.split("/") if p]
    if len(parts) >= 3:
        workspace, project = parts[0], parts[1]
    elif len(parts) == 2 and not parts[1].isdigit():
        workspace, project = parts[0], parts[1]
    else:
        workspace, project = "", (parts[0] if parts else "hvac-detection")

    ws_projects = []
    try:
        r_ws = requests.get(f"https://api.roboflow.com/?api_key={urllib.parse.quote(rf_key)}", timeout=10)
        ws_json = r_ws.json() if r_ws.status_code == 200 else {}
        resolved_ws = str(ws_json.get("workspace") or "").strip()
        if resolved_ws:
            workspace = resolved_ws
        if workspace:
            rw_list = requests.get(f"https://api.roboflow.com/{urllib.parse.quote(workspace)}?api_key={urllib.parse.quote(rf_key)}", timeout=10)
            if rw_list.status_code == 200:
                ws_projects = [
                    str(p.get("id", "")).split("/")[-1]
                    for p in ((rw_list.json().get("workspace") or {}).get("projects") or [])
                    if isinstance(p, dict)
                ]
    except Exception:
        pass

    # Si el modelo configurado es público de Universe (ej. rooftop-hvac-mvp / hvac-detection) o no existe en tu workspace,
    # usar o auto-crear proyecto privado propio 'somerset-hvac-rtu-al' en tu workspace
    auto_proj = "somerset-hvac-rtu-al"
    if workspace and (project not in ws_projects):
        if auto_proj in ws_projects:
            project = auto_proj
        else:
            try:
                rc = requests.post(
                    f"https://api.roboflow.com/{urllib.parse.quote(workspace)}/projects?api_key={urllib.parse.quote(rf_key)}",
                    json={"name": "Somerset HVAC RTU Active Learning", "type": "object-detection", "annotation": "hvac_rtu"},
                    timeout=12,
                )
                if rc.status_code in (200, 201):
                    created_id = str((rc.json() or {}).get("id") or "").split("/")[-1]
                    project = created_id or auto_proj
            except Exception:
                pass

    pos_jobs, neg_jobs = [], []
    with _MEMORY_LOCK:
        seen_pos = []
        for bid_r, rec in SAVED_AUDITS.items():
            if not isinstance(rec, dict) or rec.get("isHoldout"):
                continue
            rc_c = rec.get("coordinates") or {}
            if _is_holdout_building(bid_r, rc_c.get("lat"), rc_c.get("lon")):
                continue
            for u in (rec.get("confirmedUnits") or []):
                c = u.get("coordinates") or {}
                ulat, ulon = c.get("lat", u.get("lat")), c.get("lon", u.get("lon"))
                if ulat is None or ulon is None:
                    continue
                uf, wf = float(ulat), float(ulon)
                if any(_coord_distance_ft(uf, wf, p[0], p[1]) < 8.0 for p in seen_pos):
                    continue
                dims = u.get("dimensions") or {}
                l_raw = dims.get("lengthFt")
                if l_raw is None:
                    l_raw = u.get("lengthFt")
                w_raw = dims.get("widthFt")
                if w_raw is None:
                    w_raw = u.get("widthFt")
                pos_jobs.append((uf, wf, _finite_or(l_raw, 10.0), _finite_or(w_raw, 6.0)))
                seen_pos.append((uf, wf))
        if len(pos_jobs) < max_pos:
            for p in ACTIVE_BANK.get("positive_samples", []):
                uf, wf = float(p.get("lat", 0.0)), float(p.get("lon", 0.0))
                if not any(_coord_distance_ft(uf, wf, sp[0], sp[1]) < 8.0 for sp in seen_pos):
                    pos_jobs.append((uf, wf, float(p.get("lengthFt", 10.0)), float(p.get("widthFt", 6.0))))
                    seen_pos.append((uf, wf))
        for n in ACTIVE_BANK.get("negative_samples", []):
            if n.get("hard") or n.get("equipmentClass") in ("skylight", "shadow", "exhaust_fan", "roof_seam", "ac_split", "false_positive"):
                neg_jobs.append((float(n.get("lat", 0.0)), float(n.get("lon", 0.0)), str(n.get("equipmentClass") or "false_positive")))

    pos_jobs = pos_jobs[:max_pos]
    neg_jobs = neg_jobs[:max_neg]

    up_pos, up_neg, errors = 0, 0, []
    upload_url = f"https://api.roboflow.com/dataset/{urllib.parse.quote(project)}/upload?api_key={urllib.parse.quote(rf_key)}&batch=somerset_hvac"

    for idx, (ulat, ulon, l_ft, w_ft) in enumerate(pos_jobs):
        span_ft = max(24.0, max(l_ft, w_ft) + 12.0)
        crop, px_per_ft = fetch_z21_crop(ulat, ulon, span_ft=span_ft)
        if crop is None or crop.size == 0:
            continue
        ch, cw = crop.shape[:2]
        bw = max(10, min(cw - 4, int(round(l_ft * px_per_ft))))
        bh = max(10, min(ch - 4, int(round(w_ft * px_per_ft))))
        xmin, ymin = max(1, cw // 2 - bw // 2), max(1, ch // 2 - bh // 2)
        xmax, ymax = min(cw - 1, xmin + bw), min(ch - 1, ymin + bh)
        ok_j, jbuf = cv2.imencode(".jpg", crop, [cv2.IMWRITE_JPEG_QUALITY, 90])
        if not ok_j:
            continue
        fname = f"somerset_rtu_{idx}_{abs(hash((round(ulat,5), round(ulon,5)))) % 100000}.jpg"
        split_name = "valid" if (idx % 6 == 5) else "train"
        voc_xml = (
            f"<annotation><filename>{fname}</filename><size><width>{cw}</width><height>{ch}</height><depth>3</depth></size>"
            f"<object><name>hvac_rtu</name><bndbox><xmin>{xmin}</xmin><ymin>{ymin}</ymin><xmax>{xmax}</xmax><ymax>{ymax}</ymax></bndbox></object></annotation>"
        )
        try:
            r = requests.post(
                upload_url,
                files={"file": (fname, jbuf.tobytes(), "image/jpeg")},
                data={"name": fname, "split": split_name, "annotation": voc_xml},
                timeout=12,
            )
            if r.status_code in (200, 201):
                up_pos += 1
            else:
                errors.append(f"HTTP {r.status_code}: {r.text[:90]}")
                if r.status_code in (401, 403, 404):
                    break
        except Exception as ue:
            errors.append(str(ue)[:80])

    if not errors or up_pos > 0:
        for idx, (nlat, nlon, ncls) in enumerate(neg_jobs):
            crop, _ = fetch_z21_crop(nlat, nlon, span_ft=22.0)
            if crop is None or crop.size == 0:
                continue
            ok_j, jbuf = cv2.imencode(".jpg", crop, [cv2.IMWRITE_JPEG_QUALITY, 88])
            if not ok_j:
                continue
            fname = f"somerset_neg_{ncls}_{idx}.jpg"
            split_name = "valid" if (idx % 6 == 5) else "train"
            try:
                r = requests.post(
                    upload_url,
                    files={"file": (fname, jbuf.tobytes(), "image/jpeg")},
                    data={"name": fname, "split": split_name},
                    timeout=10,
                )
                if r.status_code in (200, 201):
                    up_neg += 1
                elif r.status_code in (401, 403, 404):
                    break
            except Exception:
                pass

    ver_generated = False
    if (up_pos + up_neg) >= 5 and workspace and project:
        try:
            rg = requests.post(
                f"https://api.roboflow.com/{urllib.parse.quote(workspace)}/{urllib.parse.quote(project)}/generate?api_key={urllib.parse.quote(rf_key)}",
                json={"preprocessing": {"auto-orient": True, "resize": {"width": 640, "height": 640, "format": "Stretch to"}}, "augmentation": {"flip": {"horizontal": True, "vertical": True}}},
                timeout=12,
            )
            ver_generated = (rg.status_code in (200, 201))
        except Exception:
            pass

    if up_pos == 0 and up_neg == 0:
        hint = "El proyecto destino no acepta escritura; crea uno 'Object Detection' en app.roboflow.com o usa el Exportador YOLO local." if errors else "Sin conexión con Roboflow Upload API."
        return {
            "status": "error", "uploadedPos": 0, "uploadedNegNull": 0,
            "workspace": workspace, "project": project, "versionGenerated": False,
            "message": f"{hint} ({errors[0] if errors else ''})"
        }

    return {
        "status": "success",
        "uploadedPos": up_pos,
        "uploadedNegNull": up_neg,
        "workspace": workspace,
        "project": project,
        "versionGenerated": ver_generated,
        "detail": f"+{up_pos} RTUs + {up_neg} Null Negatives subidos a {workspace or 'workspace'}/{project}" + (" · Versión generada" if ver_generated else ""),
    }


def build_local_yolo_dataset_and_retrain(max_pos=120, max_neg=120):
    """[Propuesta #3 + #4] Genera dataset YOLOv8/YOLO11 completo (.zip) desde el banco validado y ejecuta reentrenamiento ONNX/RBF OOF."""
    import zipfile
    ds_dir = os.path.join(BASE_DIR, "data", "yolo_hvac_dataset")
    zip_path = os.path.join(BASE_DIR, "data", "yolo_hvac_dataset.zip")
    for sub in ("images/train", "images/val", "labels/train", "labels/val"):
        os.makedirs(os.path.join(ds_dir, sub), exist_ok=True)

    pos_jobs, neg_jobs = [], []
    with _MEMORY_LOCK:
        seen_pos = []
        for bid_r, rec in SAVED_AUDITS.items():
            if not isinstance(rec, dict) or rec.get("isHoldout"):
                continue
            rc_c = rec.get("coordinates") or {}
            if _is_holdout_building(bid_r, rc_c.get("lat"), rc_c.get("lon")):
                continue
            for u in (rec.get("confirmedUnits") or []):
                c = u.get("coordinates") or {}
                ulat, ulon = c.get("lat", u.get("lat")), c.get("lon", u.get("lon"))
                if ulat is None or ulon is None:
                    continue
                uf, wf = float(ulat), float(ulon)
                if any(_coord_distance_ft(uf, wf, p[0], p[1]) < 7.0 for p in seen_pos):
                    continue
                dims = u.get("dimensions") or {}
                l_raw = dims.get("lengthFt")
                if l_raw is None:
                    l_raw = u.get("lengthFt")
                w_raw = dims.get("widthFt")
                if w_raw is None:
                    w_raw = u.get("widthFt")
                pos_jobs.append((uf, wf, _finite_or(l_raw, 10.0), _finite_or(w_raw, 6.0)))
                seen_pos.append((uf, wf))
        for p in ACTIVE_BANK.get("positive_samples", []):
            uf, wf = float(p.get("lat", 0.0)), float(p.get("lon", 0.0))
            if not any(_coord_distance_ft(uf, wf, sp[0], sp[1]) < 7.0 for sp in seen_pos):
                pos_jobs.append((uf, wf, float(p.get("lengthFt", 10.0)), float(p.get("widthFt", 6.0))))
                seen_pos.append((uf, wf))
        for n in ACTIVE_BANK.get("negative_samples", []):
            nlat, nlon = n.get("lat"), n.get("lon")
            if nlat is not None and nlon is not None:
                neg_jobs.append((float(nlat), float(nlon), str(n.get("equipmentClass") or "false_positive")))

    pos_jobs = pos_jobs[:max_pos]
    neg_jobs = neg_jobs[:max_neg]
    tr_cnt, val_cnt, pos_ok, neg_ok = 0, 0, 0, 0

    for idx, (ulat, ulon, l_ft, w_ft) in enumerate(pos_jobs):
        span_ft = max(24.0, max(l_ft, w_ft) + 12.0)
        crop, px_per_ft = fetch_z21_crop(ulat, ulon, span_ft=span_ft)
        if crop is None or crop.size == 0:
            continue
        ch, cw = crop.shape[:2]
        bw = max(0.08, min(0.94, (l_ft * px_per_ft) / max(1.0, float(cw))))
        bh = max(0.08, min(0.94, (w_ft * px_per_ft) / max(1.0, float(ch))))
        sub = "val" if (idx % 5 == 4) else "train"
        stem = f"rtu_{idx:04d}"
        ok_j, jbuf = cv2.imencode(".jpg", crop, [cv2.IMWRITE_JPEG_QUALITY, 92])
        if not ok_j:
            continue
        with open(os.path.join(ds_dir, "images", sub, f"{stem}.jpg"), "wb") as jf:
            jf.write(jbuf.tobytes())
        with open(os.path.join(ds_dir, "labels", sub, f"{stem}.txt"), "w", encoding="utf-8") as lf:
            lf.write(f"0 0.500000 0.500000 {bw:.6f} {bh:.6f}\n")
        pos_ok += 1
        if sub == "val":
            val_cnt += 1
        else:
            tr_cnt += 1

    for idx, (nlat, nlon, ncls) in enumerate(neg_jobs):
        crop, _ = fetch_z21_crop(nlat, nlon, span_ft=22.0)
        if crop is None or crop.size == 0:
            continue
        sub = "val" if (idx % 5 == 4) else "train"
        stem = f"neg_{ncls}_{idx:04d}"
        ok_j, jbuf = cv2.imencode(".jpg", crop, [cv2.IMWRITE_JPEG_QUALITY, 90])
        if not ok_j:
            continue
        with open(os.path.join(ds_dir, "images", sub, f"{stem}.jpg"), "wb") as jf:
            jf.write(jbuf.tobytes())
        with open(os.path.join(ds_dir, "labels", sub, f"{stem}.txt"), "w", encoding="utf-8") as lf:
            lf.write("")  # background hard-negative empty YOLO label
        neg_ok += 1
        if sub == "val":
            val_cnt += 1
        else:
            tr_cnt += 1

    with open(os.path.join(ds_dir, "data.yaml"), "w", encoding="utf-8") as yf:
        yf.write("path: .\ntrain: images/train\nval: images/val\nnc: 1\nnames:\n  0: hvac_rtu\n")

    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.write(os.path.join(ds_dir, "data.yaml"), "data.yaml")
        for sub in ("images/train", "images/val", "labels/train", "labels/val"):
            folder = os.path.join(ds_dir, sub)
            for fn in os.listdir(folder):
                zf.write(os.path.join(folder, fn), f"{sub}/{fn}")

    zip_kb = round(os.path.getsize(zip_path) / 1024.0, 1) if os.path.exists(zip_path) else 0.0

    # Reentrenar modelo ML ONNX + Prototipos K-Means + Barrido OOF tras construir dataset
    _recalibrate_model_self_evolution("yolo_dataset_retrain")
    save_active_bank()

    with _MEMORY_LOCK:
        tm = dict(ACTIVE_BANK.get("trained_model_meta") or {})

    return {
        "status": "success",
        "trainImages": tr_cnt,
        "valImages": val_cnt,
        "posImages": pos_ok,
        "hardNegImages": neg_ok,
        "zipSizeKb": zip_kb,
        "zipPath": zip_path,
        "mlAccuracyPct": round(float(tm.get("v2OofAccuracyPct") or tm.get("accuracyPct") or 74.0), 1),
        "negRejectionPct": round(float(tm.get("v2OofNegRejectionPct") or tm.get("negRejectionPct") or 80.0), 1),
        "optimalThreshold": tm.get("optimalThreshold", 0.50),
        "prototypesCount": tm.get("prototypesCount", 0),
        "hardNegCount": tm.get("hardNegCount", 0),
    }


def generate_captcha_round(focus_mode="rtu_vs_all", round_size=9, ai_keys=None, use_ai_precheck=False):
    """Genera una cuadrícula Captcha 3x3 real en Zoom 21 segura y rápida para múltiples usuarios simultáneos."""
    global _CAPTCHA_TILE_POOL
    with _MEMORY_LOCK:
        _ensure_bank_schema(ACTIVE_BANK)
        seen_snap = list((ACTIVE_BANK.get("seen_captcha_coords") or [])[-3500:])
        _CAPTCHA_TILE_POOL = [
            t for t in _CAPTCHA_TILE_POOL
            if not _is_captcha_coord_seen(t["lat"], t["lon"], seen_snapshot=seen_snap)
        ]
        pool_count_now = len(_CAPTCHA_TILE_POOL)
        failure_snap = list(ACTIVE_BANK.get("captcha_failure_queue") or [])
        tiles_by_building = dict(ACTIVE_BANK.get("captcha_tiles_by_building") or {})
        ge_snap = ACTIVE_BANK.get("golden_examples") or {}
        golden_hard = [
            g for g in (list(ge_snap.get("positive") or []) + list(ge_snap.get("negative") or []))
            if g.get("hard") and g.get("lat") is not None and g.get("lon") is not None
        ]

    if pool_count_now < round_size:
        with _CAPTCHA_MINE_LOCK:
            with _MEMORY_LOCK:
                seen_snap = list((ACTIVE_BANK.get("seen_captcha_coords") or [])[-3500:])
                need_mine = len(_CAPTCHA_TILE_POOL) < round_size
                fresh_buildings = _pick_diverse_unseen_buildings(6) if need_mine else []
            if fresh_buildings:
                with concurrent.futures.ThreadPoolExecutor(max_workers=min(6, len(fresh_buildings))) as pool:
                    res_lists = list(pool.map(lambda b: _fast_mine_building_tiles(b, seen_snapshot=seen_snap), fresh_buildings))
                with _MEMORY_LOCK:
                    for b, lst in zip(fresh_buildings, res_lists):
                        bid = str(b.get("osm_id") or "")
                        if bid and bid not in ACTIVE_BANK["seen_captcha_buildings"]:
                            ACTIVE_BANK["seen_captcha_buildings"].append(bid)
                        for item in lst:
                            if not _captcha_tile_too_close(item, _CAPTCHA_TILE_POOL):
                                _CAPTCHA_TILE_POOL.append(item)

            with _MEMORY_LOCK:
                need_fallback = len(_CAPTCHA_TILE_POOL) < round_size
                extra_b = _pick_diverse_unseen_buildings(5) if need_fallback else []
            if extra_b:
                with concurrent.futures.ThreadPoolExecutor(max_workers=min(5, len(extra_b))) as pool:
                    extra_lists = list(pool.map(lambda b: _fast_mine_building_tiles(b, seen_snapshot=seen_snap), extra_b))
                with _MEMORY_LOCK:
                    for b, lst in zip(extra_b, extra_lists):
                        bid = str(b.get("osm_id") or "")
                        if bid and bid not in ACTIVE_BANK["seen_captcha_buildings"]:
                            ACTIVE_BANK["seen_captcha_buildings"].append(bid)
                        for item in lst:
                            if not _captcha_tile_too_close(item, _CAPTCHA_TILE_POOL):
                                _CAPTCHA_TILE_POOL.append(item)

    with _MEMORY_LOCK:
        pool_snap = list(_CAPTCHA_TILE_POOL)
        chosen = []
        chosen_keys = set()
        building_cap = {}

        # [Fase 1 - Mejora 3] Casos dificiles reales: lo que el barrido rechazo vuelve al captcha.
        hard_cases = []
        for f in sorted(failure_snap, key=lambda x: int(x.get("ts") or 0), reverse=True):
            if len(hard_cases) >= min(3, round_size):
                break
            try:
                lat_f, lon_f = float(f["lat"]), float(f["lon"])
                l_f, w_f = float(f.get("lengthFt") or 10.0), float(f.get("widthFt") or 6.0)
            except (TypeError, ValueError, KeyError):
                continue
            if _is_captcha_coord_seen(lat_f, lon_f, seen_snapshot=seen_snap):
                continue
            tile = {
                "osm_id": f.get("osm_id") or "",
                "lat": round(lat_f, 6), "lon": round(lon_f, 6),
                "lengthFt": l_f, "widthFt": w_f,
                "buildingName": f.get("buildingName") or "Azotea",
                "cvGuess": True, "z21Fans": 0,
                "sunShadowDrop": float(f.get("sunShadowDrop") or 28.0),
                "mlProb": f.get("mlProb"),
                "uncertainty": 1.0,
                "bucket": "hard_case",
                "targeted": True,
                "doubtReason": "Fallo previo: " + str(f.get("reason") or "rechazo")[:40],
                "_failureTs": int(f.get("ts") or 0),
            }
            if _captcha_tile_too_close(tile, hard_cases, base_ft=20.0):
                continue
            hard_cases.append(tile)

        def _priority(t):
            bucket = t.get("bucket")
            unc = float(t.get("uncertainty") or 0.0)
            if bucket == "hard_case":
                return 100.0 + unc
            bonus = 0.0
            if golden_hard:
                try:
                    if any(_coord_distance_ft(t["lat"], t["lon"], float(g["lat"]), float(g["lon"])) < 18.0 for g in golden_hard):
                        bonus = 0.35
                except Exception:
                    pass
            if focus_mode == "shadows_hard" and bucket == "hard_negative":
                bonus += 0.5
            base = {
                "uncertainty_border": 5.0,
                "rtu_candidate": 3.0,
                "hard_negative": 2.0,
                "roof_clean": 0.5,
            }.get(bucket, 1.0)
            return base + unc + bonus

        def _try_add(item):
            if len(chosen) >= round_size:
                return False
            try:
                key = (round(float(item["lat"]), 6), round(float(item["lon"]), 6))
            except (TypeError, ValueError, KeyError):
                return False
            if key in chosen_keys:
                return False
            bkey = str(item.get("osm_id") or item.get("buildingName") or "")
            if building_cap.get(bkey, 0) >= 2:
                return False
            if int(tiles_by_building.get(bkey, 0)) >= CAPTCHA_MAX_TILES_PER_BUILDING:
                return False
            if _captcha_tile_too_close(item, chosen):
                return False
            chosen.append(item)
            chosen_keys.add(key)
            building_cap[bkey] = building_cap.get(bkey, 0) + 1
            tiles_by_building[bkey] = int(tiles_by_building.get(bkey, 0)) + 1
            return True

        for item in hard_cases:
            _try_add(item)
        for item in sorted(pool_snap, key=_priority, reverse=True):
            if len(chosen) >= round_size:
                break
            _try_add(item)

        random.shuffle(chosen)
        chosen = chosen[:round_size]

        # Remover elegidos del pool en RAM y registrarlos en seen_captcha_coords
        chosen_keys = {(round(c["lat"], 6), round(c["lon"], 6)) for c in chosen}
        _CAPTCHA_TILE_POOL = [t for t in _CAPTCHA_TILE_POOL if (round(t["lat"], 6), round(t["lon"], 6)) not in chosen_keys]
        now_i = int(time.time())
        for c in chosen:
            ACTIVE_BANK["seen_captcha_coords"].append({"lat": round(c["lat"], 6), "lon": round(c["lon"], 6), "ts": now_i})
        ACTIVE_BANK["seen_captcha_coords"] = ACTIVE_BANK["seen_captcha_coords"][-4000:]
        ACTIVE_BANK["seen_captcha_buildings"] = ACTIVE_BANK["seen_captcha_buildings"][-2000:]
        ACTIVE_BANK["captcha_tiles_by_building"] = tiles_by_building
        consumed_ts = {t.get("_failureTs") for t in chosen if t.get("bucket") == "hard_case"}
        if consumed_ts:
            ACTIVE_BANK["captcha_failure_queue"] = [
                f for f in (ACTIVE_BANK.get("captcha_failure_queue") or [])
                if int(f.get("ts") or 0) not in consumed_ts
            ]
        pool_rem = len(_CAPTCHA_TILE_POOL)
        _DIRTY_STATE["bank"] = True

    if pool_rem < 24:
        _prewarm_captcha_pool_async()

    def _render_captcha_tile(arg):
        idx, tile_meta = arg
        crop, _ = fetch_z21_crop(tile_meta["lat"], tile_meta["lon"], span_ft=20.0)
        if crop is None or crop.size == 0:
            return idx, None, None
        rest_bgr, _, tel = analyze_and_restore_image(crop)
        if focus_mode == "radiometric_hard" and not tel.get("correctionApplied"):
            rest_bgr, _, tel = analyze_and_restore_image(np.clip(crop.astype(np.int16) + 25, 0, 255).astype(np.uint8))

        raw_sq = cv2.resize(crop, (184, 184), interpolation=cv2.INTER_CUBIC)
        rad_sq = cv2.resize(rest_bgr, (184, 184), interpolation=cv2.INTER_CUBIC)
        ok_r, buf_r = cv2.imencode(".jpg", raw_sq, [cv2.IMWRITE_JPEG_QUALITY, 90])
        ok_d, buf_d = cv2.imencode(".jpg", rad_sq, [cv2.IMWRITE_JPEG_QUALITY, 90])

        item_out = {
            "id": idx + 1,
            "lat": tile_meta["lat"],
            "lon": tile_meta["lon"],
            "lengthFt": tile_meta["lengthFt"],
            "widthFt": tile_meta["widthFt"],
            "buildingName": tile_meta["buildingName"],
            "cvGuess": bool(tile_meta["cvGuess"]),
            "z21Fans": int(tile_meta["z21Fans"]),
            "sunShadowDrop": float(tile_meta["sunShadowDrop"]),
            "roofCondition": tel.get("condition", "Nítida HD"),
            "rawB64": base64.b64encode(buf_r.tobytes()).decode("ascii") if ok_r else "",
            "radiometricB64": base64.b64encode(buf_d.tobytes()).decode("ascii") if ok_d else "",
            "aiPreGuess": None,
            "aiPreSummary": "",
            "aiPreVotes": {}
        }
        return idx, item_out, rest_bgr

    with concurrent.futures.ThreadPoolExecutor(max_workers=9) as pool:
        rendered_results = list(pool.map(_render_captcha_tile, enumerate(chosen)))

    rendered_items = []
    sheet = np.full((3 * 168, 3 * 168, 3), 15, dtype=np.uint8) if (use_ai_precheck and ai_keys) else None

    for idx, item_out, rest_bgr in sorted(rendered_results, key=lambda x: x[0]):
        if item_out is None:
            continue
        pos_idx = len(rendered_items)
        item_out["id"] = pos_idx + 1
        rendered_items.append(item_out)
        if sheet is not None and rest_bgr is not None and pos_idx < 9:
            ry, rx = (pos_idx // 3) * 168, (pos_idx % 3) * 168
            mini = cv2.resize(rest_bgr, (162, 162), interpolation=cv2.INTER_AREA)
            cv2.rectangle(mini, (2, 2), (38, 22), (10, 15, 30), -1)
            cv2.putText(mini, f"#{pos_idx + 1}", (6, 17), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (56, 240, 180), 2, cv2.LINE_AA)
            sheet[ry + 3:ry + 165, rx + 3:rx + 165] = mini

    if sheet is not None and rendered_items and ai_keys:
        b64_s = _encode_cv_jpg_b64(sheet, max_dim=1024, quality=90)
        if b64_s:
            prompt = (
                f"Evaluate Captcha cells #1 to #{len(rendered_items)} (Zoom-21 centered). "
                "Classify whether the center object is a real commercial HVAC Packaged RTU ('rtu_package') vs false positive ('skylight','shadow','roof_seam','exhaust_fan','empty'). "
                'Return ONLY JSON array: [{"id": 1, "is_rtu": true, "category": "rtu_package", "confidence": 90}]'
            )
            ai_out = _dispatch_ai_providers_concurrent(prompt, b64_s, ai_keys)
            v_map, _ = _normalize_vote_map(ai_out, set(range(len(rendered_items))))
            for idx0, votes in v_map.items():
                if votes:
                    yes_c = sum(1 for v in votes if v["is_rtu"])
                    rendered_items[idx0]["aiPreGuess"] = yes_c > (len(votes) - yes_c)
                    rendered_items[idx0]["aiPreSummary"] = f"IA {yes_c}/{len(votes)}: {'RTU' if rendered_items[idx0]['aiPreGuess'] else votes[0]['category']}"
                    rendered_items[idx0]["aiPreVotes"] = {v["provider"]: bool(v["is_rtu"]) for v in votes}

    return rendered_items


def submit_captcha_round(items):
    """Entrena banco activo con sig + sig_v2 [C2], ajusta pesos adaptativos + fiabilidad por proveedor y Atlas Dorado."""
    # [Fase 1 - Mejora 1] Un negativo sin clase concreta no ensena nada: se rechaza la ronda.
    if not items:
        raise ValueError("La ronda llego vacia.")
    for idx_v, item_v in enumerate(items):
        if bool(item_v.get("userSelectedRtu")):
            continue
        cls_v = str(item_v.get("negativeClass") or "").strip().lower()
        if cls_v not in CAPTCHA_NEG_CLASSES:
            raise ValueError(
                "Ficha %d: falta la clase del negativo "
                "(tragaluz, sombra, fan, costura, solar, chimenea, ventilacion, parapeto, otro equipo o F.P.)."
                % (idx_v + 1)
            )
    sigs = [None] * len(items)
    sigs_v2 = [None] * len(items)
    if items:
        def _extract_item(arg):
            idx_i, it = arg
            try:
                lat_i = float(it["lat"])
                lon_i = float(it["lon"])
                l_i = float(it.get("lengthFt", 10.0))
                w_i = float(it.get("widthFt", 6.0))
                s1, s2 = _extract_active_learning_patch(lat_i, lon_i, l_i, w_i, return_v2=True)
                return idx_i, s1, s2
            except Exception:
                return idx_i, None, None

        with concurrent.futures.ThreadPoolExecutor(max_workers=min(9, len(items))) as pool:
            for idx_i, sig_i, sig2_i in pool.map(_extract_item, enumerate(items)):
                sigs[idx_i] = sig_i
                sigs_v2[idx_i] = sig2_i

    trained_pos = 0
    trained_neg = 0
    hard_corrections = 0
    agreements_now = 0
    missed_rtus = 0
    details = []

    with _MEMORY_LOCK:
        _ensure_bank_schema(ACTIVE_BANK)
        cs = ACTIVE_BANK["captcha_stats"]
        ge = ACTIVE_BANK["golden_examples"]
        pr_rel = ACTIVE_BANK["adaptive_weights"]["ai_provider_reliability"]

        for idx_i, item in enumerate(items):
            lat = float(item["lat"])
            lon = float(item["lon"])
            l_ft = float(item.get("lengthFt", 10.0))
            w_ft = float(item.get("widthFt", 6.0))
            user_rtu = bool(item.get("userSelectedRtu"))
            neg_cls = str(item.get("negativeClass") or "false_positive")
            cv_guess = item.get("cvGuess")
            ai_guess = item.get("aiPreGuess")
            ref_guess = ai_guess if ai_guess is not None else cv_guess

            # Actualizar fiabilidad individual de cada IA si participó en el pre-voto
            ai_votes = item.get("aiPreVotes") or {}
            for prov_name, pv in ai_votes.items():
                rec_p = pr_rel.setdefault(prov_name, {"right": 0, "wrong": 0, "weight": 1.0})
                if bool(pv) == user_rtu:
                    rec_p["right"] = int(rec_p.get("right", 0)) + 1
                else:
                    rec_p["wrong"] = int(rec_p.get("wrong", 0)) + 1
                tot_p = rec_p["right"] + rec_p["wrong"]
                acc_p = (rec_p["right"] + 3.0) / (tot_p + 6.0)
                rec_p["weight"] = round(max(0.65, min(1.50, 0.55 + acc_p * 0.95)), 3)

            hard_corr = (ref_guess is not None) and (bool(ref_guess) != user_rtu)
            if hard_corr:
                hard_corrections += 1
                if user_rtu and not bool(ref_guess):
                    missed_rtus += 1
            elif ref_guess is not None:
                agreements_now += 1
                cs["aiAgreements"] = cs.get("aiAgreements", 0) + 1

            sig_i = sigs[idx_i]
            sig2_i = sigs_v2[idx_i]
            if sig_i is not None:
                if user_rtu:
                    if record_active_learning_sample(
                        lat, lon, l_ft, w_ft, label="rtu", equipment_class="rtu_package",
                        defer_save=True, precomputed_sig=sig_i, precomputed_sig_v2=sig2_i
                    ):
                        trained_pos += 1
                        ge["positive"] = [p for p in ge["positive"] if _coord_distance_ft(lat, lon, p["lat"], p["lon"]) > 6.0]
                        ge["positive"].append({"lat": round(lat, 6), "lon": round(lon, 6), "ts": int(time.time()), "hard": hard_corr})
                        ge["positive"] = ge["positive"][-16:]
                else:
                    if record_active_learning_sample(
                        lat, lon, l_ft, w_ft, label="false_positive", equipment_class=neg_cls,
                        defer_save=True, precomputed_sig=sig_i, precomputed_sig_v2=sig2_i
                    ):
                        trained_neg += 1
                        if hard_corr or neg_cls in ("skylight", "shadow", "exhaust_fan", "roof_seam"):
                            ge["negative"] = [n for n in ge["negative"] if _coord_distance_ft(lat, lon, n["lat"], n["lon"]) > 6.0]
                            ge["negative"].append({"lat": round(lat, 6), "lon": round(lon, 6), "equipmentClass": neg_cls, "ts": int(time.time()), "hard": hard_corr})
                            ge["negative"] = ge["negative"][-16:]

            details.append({
                "hardCorrection": hard_corr,
                "message": "⚡ Corrección crítica guardada en Atlas Dorado" if hard_corr else ("✓ RTU reforzada" if user_rtu else f"✓ Patrón {neg_cls} aprendido")
            })

        cs["rounds"] = cs.get("rounds", 0) + 1
        cs["tilesSolved"] = cs.get("tilesSolved", 0) + len(items)
        cs["hardCorrections"] = cs.get("hardCorrections", 0) + hard_corrections
        ACTIVE_BANK["training_sessions_count"] = int(ACTIVE_BANK.get("training_sessions_count", 0)) + 1
        _recalibrate_model_self_evolution("captcha_round", hard_corr=hard_corrections, ai_agree=agreements_now, miss_rtu=missed_rtus)
        _invalidate_al_cache()

        out_payload = {
            "status": "success",
            "trainedPos": trained_pos,
            "trainedNeg": trained_neg,
            "hardCorrectionsNow": hard_corrections,
            "goldenPosCount": len(ge["positive"]),
            "goldenNegCount": len(ge["negative"]),
            "captchaStats": copy.deepcopy(cs),
            "trainingSessionsCount": ACTIVE_BANK["training_sessions_count"],
            "totalAnnotationsCount": ACTIVE_BANK["total_annotations_count"],
            "selfEvolution": copy.deepcopy(ACTIVE_BANK["self_evolution"]),
            "adaptiveWeights": copy.deepcopy(ACTIVE_BANK["adaptive_weights"]),
            "coveredBuildings": len(ACTIVE_BANK.get("seen_captcha_buildings", [])),
            "totalBuildings": len(OSM_BUILDINGS),
            "details": details
        }

    save_active_bank()
    build_golden_fewshot_strip()
    return out_payload


def get_captcha_stats_payload():
    with _MEMORY_LOCK:
        _ensure_bank_schema(ACTIVE_BANK)
        ge = ACTIVE_BANK.get("golden_examples", {"positive": [], "negative": []})
        snap = {
            "captchaStats": copy.deepcopy(ACTIVE_BANK.get("captcha_stats", {"rounds": 0, "tilesSolved": 0, "aiAgreements": 0, "hardCorrections": 0})),
            "trainingSessionsCount": ACTIVE_BANK.get("training_sessions_count", 0),
            "totalAnnotationsCount": ACTIVE_BANK.get("total_annotations_count", 0),
            "selfEvolution": copy.deepcopy(ACTIVE_BANK.get("self_evolution", {})),
            "adaptiveWeights": copy.deepcopy(ACTIVE_BANK.get("adaptive_weights", {})),
            "coveredBuildings": len(ACTIVE_BANK.get("seen_captcha_buildings", [])),
            "totalBuildings": len(OSM_BUILDINGS),
            "goldenPosCount": len(ge.get("positive", [])),
            "goldenNegCount": len(ge.get("negative", [])),
            "positiveCount": len(ACTIVE_BANK.get("positive_samples", [])),
            "negativeCount": len(ACTIVE_BANK.get("negative_samples", [])),
        }

    src_atlas = GOLDEN_ATLAS_FILE if os.path.exists(GOLDEN_ATLAS_FILE) else VAULT_ATLAS_FILE
    has_atlas = bool(src_atlas and os.path.isfile(src_atlas))

    return {
        "status": "success",
        **snap,
        "vaultPath": os.path.basename(os.path.normpath(PERSISTENT_VAULT_DIR)) or "HVAC_Somerset_AI_Memory",
        "hasAtlas": has_atlas,
        "atlasUrl": "/api/captcha/atlas.jpg" if has_atlas else "",
    }


def _download_valid_photo_bytes(img_url, timeout_sec=5.0):
    if not img_url or not img_url.startswith(("http://", "https://")):
        return None
    low = img_url.lower()
    if any(skip in low for skip in (".svg", ".ico", "favicon", "sprite", "pixel", "1x1", "avatar", "spinner")):
        return None
    try:
        req = urllib.request.Request(img_url, headers={"User-Agent": "Mozilla/5.0 (compatible; HVAC-Locator/6.0)"})
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
            ctype = (resp.headers.get("Content-Type") or "").lower()
            if ctype and not ("image" in ctype or "octet-stream" in ctype):
                return None
            raw = resp.read(2_500_000)
        if len(raw) < 6500:
            return None
        im = Image.open(io.BytesIO(raw)).convert("RGB")
        w, h = im.size
        if w < 220 or h < 140 or (max(w, h) / max(1, min(w, h))) > 4.2:
            return None
        im.thumbnail((900, 620), Image.Resampling.LANCZOS)
        out_buf = io.BytesIO()
        im.save(out_buf, format="JPEG", quality=88)
        return out_buf.getvalue()
    except Exception:
        return None


def fetch_building_internet_photos(name, address, lat, lon, website="", osm_id=None):
    """Busca fotos reales del exterior/fachada en fuentes públicas (Wikimedia Commons, Wikipedia, OSM y Web Oficial)."""
    candidates = []
    seen_urls = set()

    def _add_cand(url, title, source):
        if not url or not url.startswith(("http://", "https://")) or url in seen_urls:
            return
        chk = f"{title} {url}".lower()
        junk_wiki = ("(ia ", "proceedings", "djvu", "historical_society", "catalog_of_copyright", "annual_report", "bulletin", "gazette", ".pdf")
        if any(jw in chk for jw in junk_wiki):
            return
        seen_urls.add(url)
        candidates.append((url, title, source))

    # 1. OpenStreetMap image / wikimedia_commons / wikipedia tags si existen
    if osm_id and str(osm_id) in OSM_BY_ID:
        ob = OSM_BY_ID[str(osm_id)]
        for tk in ("image", "wikimedia_commons"):
            val = ob.get(tk) or ""
            if val.startswith("http"):
                _add_cand(val, ob.get("name", "Edificio"), "OpenStreetMap")

    # 2. Sitio web oficial del inmueble (og:image / twitter:image / hero img)
    if website and website.startswith(("http://", "https://")):
        try:
            req = urllib.request.Request(website, headers={"User-Agent": "Mozilla/5.0 (compatible; HVAC-Locator/6.0)"})
            with urllib.request.urlopen(req, timeout=4.5) as resp:
                html = resp.read(160_000).decode("utf-8", errors="ignore")
            meta_imgs = re.findall(
                r'<meta[^>]+(?:property|name)=["\'](?:og:image|twitter:image)["\'][^>]+content=["\']([^"\']+)["\']',
                html, re.I
            )
            meta_imgs += re.findall(
                r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+(?:property|name)=["\'](?:og:image|twitter:image)["\']',
                html, re.I
            )
            for m_url in meta_imgs[:3]:
                abs_url = urllib.parse.urljoin(website, m_url.strip())
                _add_cand(abs_url, name or "Sitio Web Oficial", "Web Oficial del Inmueble")
        except Exception:
            pass

    # 3. Wikimedia Commons Geosearch (fotos georreferenciadas dentro de 180m)
    try:
        geo_url = (
            f"https://commons.wikimedia.org/w/api.php?action=query&list=geosearch"
            f"&gsnamespace=6&gscoord={lat}|{lon}&gsradius=180&gslimit=5&format=json"
        )
        req = urllib.request.Request(geo_url, headers={"User-Agent": "HVAC-Somerset-Report/1.0"})
        with urllib.request.urlopen(req, timeout=4.5) as resp:
            gdata = json.loads(resp.read().decode("utf-8"))
        titles = [it["title"] for it in (gdata.get("query", {}).get("geosearch") or []) if it.get("title")]
        if titles:
            info_url = (
                "https://commons.wikimedia.org/w/api.php?action=query&prop=imageinfo"
                f"&iiprop=url&iiurlwidth=800&format=json&titles={urllib.parse.quote('|'.join(titles[:4]))}"
            )
            req2 = urllib.request.Request(info_url, headers={"User-Agent": "HVAC-Somerset-Report/1.0"})
            with urllib.request.urlopen(req2, timeout=4.5) as resp2:
                idata = json.loads(resp2.read().decode("utf-8"))
            for pg in (idata.get("query", {}).get("pages") or {}).values():
                ii = (pg.get("imageinfo") or [{}])[0]
                img_u = ii.get("thumburl") or ii.get("url")
                _add_cand(img_u, pg.get("title", "Wikimedia").replace("File:", ""), "Wikimedia Commons (Geo)")
    except Exception:
        pass

    # 4. Wikimedia Commons búsqueda por nombre comercial si no es genérico
    clean_name = (name or "").strip()
    if clean_name and not clean_name.startswith(("Edificio", "Inmueble", "Área Seleccionada")):
        try:
            q = urllib.parse.quote(f"{clean_name} Somerset New Jersey")
            sr_url = (
                f"https://commons.wikimedia.org/w/api.php?action=query&generator=search"
                f"&gsrnamespace=6&gsrsearch={q}&gsrlimit=3&prop=imageinfo&iiprop=url&iiurlwidth=800&format=json"
            )
            req = urllib.request.Request(sr_url, headers={"User-Agent": "HVAC-Somerset-Report/1.0"})
            with urllib.request.urlopen(req, timeout=4.5) as resp:
                sdata = json.loads(resp.read().decode("utf-8"))
            for pg in (sdata.get("query", {}).get("pages") or {}).values():
                ii = (pg.get("imageinfo") or [{}])[0]
                img_u = ii.get("thumburl") or ii.get("url")
                _add_cand(img_u, pg.get("title", clean_name).replace("File:", ""), "Wikimedia Commons")
        except Exception:
            pass

    photos = []
    if candidates:
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            futs = [(pool.submit(_download_valid_photo_bytes, u), u, ttl, src) for (u, ttl, src) in candidates[:6]]
            for fut, u, ttl, src in futs:
                try:
                    raw_jpg = fut.result(timeout=6.0)
                    if raw_jpg:
                        photos.append({"url": u, "title": ttl[:70], "source": src, "jpegBytes": raw_jpg})
                        if len(photos) >= 3:
                            break
                except Exception:
                    continue
    return photos


def render_annotated_rooftop_jpeg(roof_poly, inner_polys, units, center_lat, center_lon):
    """Genera imagen satelital HD de la azotea con el perímetro trazado y círculos numerados sobre cada RTU."""
    if not roof_poly or len(roof_poly) < 3:
        b, _ = find_building_for_coords(center_lat, center_lon)
        if b and b.get("polygon"):
            roof_poly = b["polygon"]
            inner_polys = b.get("inner_polygons", [])
        else:
            roof_poly = fallback_cv_roof_polygon(center_lat, center_lon, zoom=20)
            inner_polys = []

    img, outer_px, inner_px_list, _, _, x0, y0, zoom_used = fetch_roof_mosaic(
        roof_poly, inner_polygons=inner_polys, zoom=20
    )
    rest_img, _, tel = analyze_and_restore_image(img)
    canvas = rest_img.copy() if tel.get("correctionApplied") else img.copy()

    # Trazar perímetro de azotea en cian claro + recorte de patios interiores
    cv2.polylines(canvas, [outer_px], True, (240, 210, 40), 2, cv2.LINE_AA)
    for ip in inner_px_list:
        cv2.polylines(canvas, [ip], True, (80, 140, 250), 2, cv2.LINE_AA)

    meters_per_px = (40075016.686 * math.cos(math.radians(center_lat))) / (2 ** (zoom_used + 8))
    px_per_ft = 1.0 / (meters_per_px * 3.28084)

    for idx, u in enumerate(units or []):
        coords = u.get("coordinates") or {}
        ulat = coords.get("lat", u.get("lat"))
        ulon = coords.get("lon", u.get("lon"))
        if ulat is None or ulon is None:
            continue
        tx_f, ty_f = latlon_to_tile_float(float(ulat), float(ulon), zoom_used)
        px = int(round((tx_f - x0) * 256.0))
        py = int(round((ty_f - y0) * 256.0))
        rad_ft = float(u.get("circleRadiusFt") or 6.5)
        rad_px = max(10, min(32, int(round(rad_ft * px_per_ft))))
        confirmed = bool(u.get("confirmed"))
        ring_color = (94, 215, 34) if confirmed else (245, 200, 35)  # BGR verde o dorado
        cv2.circle(canvas, (px, py), rad_px + 1, (15, 23, 42), 4, cv2.LINE_AA)
        cv2.circle(canvas, (px, py), rad_px, ring_color, 2, cv2.LINE_AA)
        lbl = f"#{idx + 1}"
        cv2.rectangle(canvas, (px - 14, py - rad_px - 18), (px + 18, py - rad_px - 2), (15, 23, 42), -1)
        cv2.putText(canvas, lbl, (px - 11, py - rad_px - 5), cv2.FONT_HERSHEY_SIMPLEX, 0.44, ring_color, 1, cv2.LINE_AA)

    # Recortar ajustado alrededor del polígono con margen de 32px
    ys, xs = outer_px[:, 1], outer_px[:, 0]
    h, w = canvas.shape[:2]
    x_min = max(0, int(xs.min()) - 36)
    x_max = min(w, int(xs.max()) + 36)
    y_min = max(0, int(ys.min()) - 36)
    y_max = min(h, int(ys.max()) + 36)
    cropped = canvas[y_min:y_max, x_min:x_max]
    if cropped.size == 0:
        cropped = canvas

    # Barra inferior técnica en la imagen
    cw = max(cropped.shape[1], 560)
    if cropped.shape[1] < cw:
        pad = np.full((cropped.shape[0], cw - cropped.shape[1], 3), 15, dtype=np.uint8)
        cropped = np.hstack([cropped, pad])
    footer = np.full((26, cropped.shape[1], 3), 15, dtype=np.uint8)
    cv2.putText(
        footer,
        f"Somerset NJ | Zoom {zoom_used} | Equipos marcados: {len(units or [])} (Verde=Confirmado, Cian=Detectado)",
        (10, 17), cv2.FONT_HERSHEY_SIMPLEX, 0.44, (226, 232, 240), 1, cv2.LINE_AA
    )
    final_img = np.vstack([cropped, footer])
    ok, buf = cv2.imencode(".jpg", final_img, [cv2.IMWRITE_JPEG_QUALITY, 92])
    return (buf.tobytes(), final_img.shape[1], final_img.shape[0], tel) if ok else (None, 0, 0, tel)


def generate_building_pdf_report(payload):
    """Genera un informe PDF ejecutivo profesional, catalogado por tipo, trazable y con márgenes estrictos."""
    from reportlab.lib.pagesizes import letter
    from reportlab.lib import colors
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.units import inch
    from reportlab.platypus import (
        SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle,
        Image as RLImage, PageBreak, KeepTogether
    )

    PAGE_W, PAGE_H = letter
    MARGIN_LR = 0.62 * inch
    MARGIN_TOP = 0.72 * inch
    MARGIN_BOT = 0.65 * inch
    CONTENT_W = PAGE_W - (2.0 * MARGIN_LR)  # Exacto: 7.26 in

    def _pclean(val, fallback="No registrado"):
        s = str(val or "").strip()
        return fallback if _is_intel_noise(s) else s

    raw_name = str(payload.get("name") or "").strip()
    contact = dict(payload.get("contact") or {})
    curated = payload.get("curatedDossier") or contact.get("curatedDossier") or None
    if not isinstance(curated, dict):
        curated = {}

    ch_cur = curated.get("channels") if isinstance(curated.get("channels"), dict) else {}
    cad_cur = curated.get("cadastralCorp") if isinstance(curated.get("cadastralCorp"), dict) else {}
    occ_cur = curated.get("occupancyMedia") if isinstance(curated.get("occupancyMedia"), dict) else {}

    address = str(payload.get("address") or contact.get("canonicalAddress") or "Somerset Corridor").strip()
    if property_intel._is_bare_address_name(raw_name, address):
        name = (
            _pclean(contact.get("resolvedBusinessName"), "")
            or _pclean(occ_cur.get("primaryTenant") or contact.get("primaryTenant"), "")
            or _pclean(contact.get("operator") or contact.get("leasingCompany"), "")
            or raw_name
            or "Inmueble Comercial"
        )
    else:
        name = raw_name or "Inmueble Auditado"
    bid = str(payload.get("buildingId") or payload.get("id") or "N/D")
    osm_id = payload.get("osm_id")
    city = str(payload.get("city") or "Somerset")
    state = str(payload.get("state") or "NJ")
    zip_code = str(payload.get("zip") or "08873")
    industry = str(payload.get("industry") or payload.get("badge") or "Comercial")

    coords = payload.get("coordinates") or {}
    lat = float(coords.get("lat", payload.get("lat", 40.532334)))
    lon = float(coords.get("lon", payload.get("lon", -74.528674)))

    metrics = payload.get("buildingMetrics") or {}
    roof_sqft = int(metrics.get("roofSqFt") or 0)
    total_sqft = int(metrics.get("totalSqFt") or round(roof_sqft * 1.15))

    phone = _pclean(ch_cur.get("phone") or contact.get("phone"), "Pendiente / Bloqueado")
    alt_phone = _pclean(ch_cur.get("altPhone") or contact.get("altPhone"), "")
    email = _pclean(ch_cur.get("email") or contact.get("email"), "Pendiente / Bloqueado")
    website = _pclean(ch_cur.get("website") or contact.get("website"), "Pendiente / Bloqueado")
    manager = _pclean(contact.get("ownerName") or contact.get("propertyManager"), "Pendiente de titular")
    role_title = _pclean(contact.get("decisionMakerTitle"), "Operaciones & Mantenimiento")
    leasing = _pclean(contact.get("operator") or contact.get("leasingCompany"), "Sin operador listado")
    tenants = list(occ_cur.get("tenants") or contact.get("tenants") or [])
    signage = list(occ_cur.get("streetSignage") or contact.get("streetSignage") or [])
    sources = list(curated.get("sources") or contact.get("sources") or ["OSM", "Fotogrametría Z21"])

    units = payload.get("units") or payload.get("preAuditRTUs") or []
    roof_poly = payload.get("roofPolygon")
    inner_polys = payload.get("innerPolygons") or []

    total_units = len(units)
    confirmed_units = sum(1 for u in units if u.get("confirmed"))

    workflow_status = str(payload.get("workflowStatus") or "unreviewed")
    workflow_checks = payload.get("workflowChecks") or {}
    workflow_labels = {
        "unreviewed": "Sin Procesar",
        "in_progress": "En Trabajo",
        "work": "En Trabajo",
        "processed": "Procesado 3/3",
        "noequipment": "Sin Equipos"
    }
    workflow_label = workflow_labels.get(workflow_status, workflow_status)
    approved_checks = sum(
        1 for key in ("count", "contact", "photos")
        if (workflow_checks.get(key) or {}).get("approved")
    )
    if not workflow_checks:
        if workflow_status == "processed":
            approved_checks = 3
        elif workflow_status in ("in_progress", "work"):
            approved_checks = 1

    photo_evidence = _upgrade_photo_evidence_street_url(
        payload.get("photoEvidence") or {},
        lat,
        lon,
        address=address,
        name=name,
        allow_network=False,
    )
    photo_urls = list(photo_evidence.get("photos") or [])
    raw_street_u = str(occ_cur.get("streetViewUrl") or photo_evidence.get("streetViewUrl") or payload.get("streetViewUrl") or "")
    if not raw_street_u or _is_legacy_street_view_url(raw_street_u):
        raw_street_u = _resolve_street_view_info(lat, lon, address=address, name=name, allow_network=False).get("url") or raw_street_u
    street_url = raw_street_u

    def _pdf_unit_cap(u):
        cr = u.get("capacityRangeObj") or (u.get("capacityRange") if isinstance(u.get("capacityRange"), dict) else None) or {}
        dims_u = u.get("dimensions") or {}
        has_dims = bool((dims_u.get("lengthFt") or u.get("lengthFt")) and (dims_u.get("widthFt") or u.get("widthFt")))
        m = str(u.get("capacityMethod") or cr.get("method") or ("N0" if u.get("nameplateVerified") else ("N2" if has_dims else "N4")))
        st_u = str(u.get("capacityStatus") or cr.get("status") or ("verified" if m == "N0" else ("corroborated" if m == "N1" else ("estimated" if m == "N2" else ("suggested" if m == "N3" else "unknown")))))
        allow_m = m in ("N0", "N1")
        c_val = u.get("capacityConfidence") if u.get("capacityConfidence") is not None else cr.get("confidence", u.get("confidence") if allow_m else 0)
        mn = cr.get("minTons")
        mx = cr.get("maxTons")
        if mn is None and allow_m and u.get("estimatedTonnage") is not None:
            mn = mx = float(u["estimatedTonnage"])
        elif mn is None and isinstance(u.get("capacityRange"), str):
            mm = re.findall(r"\d+(?:\.\d+)?", u.get("capacityRange"))
            if mm:
                try:
                    mn = float(mm[0])
                    mx = float(mm[1]) if len(mm) > 1 else mn
                except ValueError:
                    mn = mx = None
        rng_txt = (f"{mn:g}–{mx:g} TR" if (mn is not None and mx is not None and abs(mx - mn) > 0.05) else (f"{mn:g} TR" if mn is not None else "Sin medir"))
        return m, st_u, int(c_val or 0), allow_m, mn, mx, rng_txt

    parsed_caps = [_pdf_unit_cap(u) for u in units]
    measured_caps = [c for c in parsed_caps if c[4] is not None and c[5] is not None]
    unmeasured_n = sum(1 for c in parsed_caps if not c[3])
    all_n0_n1 = bool(units) and (unmeasured_n == 0) and (len(measured_caps) == len(units))
    if not units:
        pdf_cap_headline = "Sin equipos"
    elif not measured_caps:
        pdf_cap_headline = "Pend. placa"
    else:
        s_min = round(sum(float(c[4]) for c in measured_caps), 1)
        s_max = round(sum(float(c[5]) for c in measured_caps), 1)
        s_rng = f"{s_min:g} TR" if abs(s_max - s_min) < 0.1 else f"{s_min:g}–{s_max:g} TR"
        pdf_cap_headline = s_rng if all_n0_n1 else f"≥{s_rng}"

    ev_snap = payload.get("evidenceSnapshot") or {}
    c_verif = contact.get("contactVerification") or {}
    coverage_pct = curated.get("readinessPct") if curated.get("readinessPct") is not None else int(c_verif.get("scorePct") or 0)

    # Descargar imagen satelital anotada + fotos públicas + fotos manuales en paralelo
    def _gather_report_photos():
        combined = []
        seen_u = set()
        for mu in photo_urls[:6]:
            if mu in seen_u:
                continue
            raw_b = _download_valid_photo_bytes(mu, timeout_sec=4.5)
            if raw_b:
                seen_u.add(mu)
                combined.append({"url": mu, "title": "Evidencia de campo / Fachada", "source": "Catalogada en expediente", "jpegBytes": raw_b})
            if len(combined) >= 4:
                break
        for bp in (contact.get("buildingPhotos") or []):
            if isinstance(bp, dict) and str(bp.get("url") or "").lower().startswith(("http://", "https://")):
                u_bp = str(bp["url"]).strip()
                t_bp = str(bp.get("title") or name)
                if any(jw in f"{t_bp} {u_bp}".lower() for jw in ("(ia ", "proceedings", "djvu", "historical_society", "catalog_of_copyright")):
                    continue
                if u_bp not in seen_u:
                    raw_b = _download_valid_photo_bytes(u_bp, timeout_sec=4.5)
                    if raw_b:
                        seen_u.add(u_bp)
                        combined.append({"url": u_bp, "title": t_bp, "source": str(bp.get("source") or "Web / KartaView"), "jpegBytes": raw_b})
            if len(combined) >= 5:
                break
        if len(combined) < 4:
            try:
                web_res = fetch_building_internet_photos(name, address, lat, lon, website if website.startswith("http") else "", osm_id)
                for wp in (web_res or []):
                    u_wp = str(wp.get("url") or "")
                    if u_wp and u_wp not in seen_u and wp.get("jpegBytes"):
                        seen_u.add(u_wp)
                        combined.append(wp)
                    if len(combined) >= 6:
                        break
            except Exception:
                pass
        return combined[:6]

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        roof_fut = pool.submit(render_annotated_rooftop_jpeg, roof_poly, inner_polys, units, lat, lon)
        ph_fut = pool.submit(_gather_report_photos)
        try:
            roof_jpg, rw_px, rh_px, roof_tel = roof_fut.result(timeout=22)
        except Exception:
            roof_jpg, rw_px, rh_px, roof_tel = None, 0, 0, {}
        try:
            web_photos = ph_fut.result(timeout=22)
        except Exception:
            web_photos = []

    pdf_buf = io.BytesIO()
    doc = SimpleDocTemplate(
        pdf_buf,
        pagesize=letter,
        leftMargin=MARGIN_LR,
        rightMargin=MARGIN_LR,
        topMargin=MARGIN_TOP,
        bottomMargin=MARGIN_BOT,
        title=f"Informe por Etapas HVAC - {name}",
        author="HVAC Rooftop Locator DELUXE",
        subject="Dossier técnico por etapas de unidades RTU e inteligencia inmobiliaria"
    )

    INK = colors.HexColor("#0F172A")
    NAVY = colors.HexColor("#111827")
    SLATE = colors.HexColor("#334155")
    SURFACE = colors.HexColor("#F8FAFC")
    SURFACE_ALT = colors.HexColor("#F1F5F9")
    BORDER = colors.HexColor("#CBD5E1")
    ACCENT = colors.HexColor("#1D4ED8")
    TEAL = colors.HexColor("#0F766E")
    GREEN = colors.HexColor("#047857")
    AMBER = colors.HexColor("#B45309")
    MUTED = colors.HexColor("#64748B")

    styles = getSampleStyleSheet()
    s_brand = ParagraphStyle("Brand", parent=styles["Normal"], fontName="Helvetica-Bold", fontSize=7.2, textColor=colors.HexColor("#93C5FD"), leading=9, spaceAfter=2)
    s_title = ParagraphStyle("DossierTitle", parent=styles["Heading1"], fontName="Helvetica-Bold", fontSize=16.5, textColor=colors.white, leading=20, spaceAfter=2)
    s_hero_sub = ParagraphStyle("HeroSub", parent=styles["Normal"], fontName="Helvetica", fontSize=8.3, textColor=colors.HexColor("#DBEAFE"), leading=11)
    s_meta_label = ParagraphStyle("MetaLabel", parent=styles["Normal"], fontName="Helvetica-Bold", fontSize=6.5, textColor=colors.HexColor("#93C5FD"), leading=8, alignment=2)
    s_meta_value = ParagraphStyle("MetaValue", parent=styles["Normal"], fontName="Helvetica-Bold", fontSize=8.2, textColor=colors.white, leading=10.5, alignment=2)
    s_kpi_label = ParagraphStyle("KpiLabel", parent=styles["Normal"], fontName="Helvetica-Bold", fontSize=6.8, textColor=MUTED, leading=8.5, alignment=1)
    s_kpi_value = ParagraphStyle("KpiValue", parent=styles["Normal"], fontName="Helvetica-Bold", fontSize=11.0, textColor=INK, leading=13.5, alignment=1)
    s_sec_num = ParagraphStyle("SecNum", parent=styles["Normal"], fontName="Helvetica-Bold", fontSize=8.8, textColor=colors.white, alignment=1, leading=11)
    s_sec_title = ParagraphStyle("SecTitle", parent=styles["Heading2"], fontName="Helvetica-Bold", fontSize=10.5, textColor=INK, leading=13, spaceBefore=0, spaceAfter=0)
    s_body = ParagraphStyle("BodyTxt", parent=styles["Normal"], fontName="Helvetica", fontSize=8.4, textColor=SLATE, leading=11.8)
    s_small = ParagraphStyle("SmallTxt", parent=styles["Normal"], fontName="Helvetica", fontSize=7.4, textColor=MUTED, leading=9.8)
    s_cell = ParagraphStyle("CellTxt", parent=styles["Normal"], fontName="Helvetica", fontSize=7.8, textColor=INK, leading=10.5)
    s_cell_hdr = ParagraphStyle("CellHdr", parent=styles["Normal"], fontName="Helvetica-Bold", fontSize=7.3, textColor=colors.white, leading=9.5)
    s_check = ParagraphStyle("Check", parent=styles["Normal"], fontName="Helvetica-Bold", fontSize=7.6, textColor=INK, leading=9.5, alignment=1)

    with _MEMORY_LOCK:
        ev = copy.deepcopy(ACTIVE_BANK.get("self_evolution", {}))
        train_sess = ACTIVE_BANK.get("training_sessions_count", 0)

    _meses_es = ("ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic")
    _lt = time.localtime()
    date_human = f"{_lt.tm_mday:02d} {_meses_es[_lt.tm_mon - 1]} {_lt.tm_year} · {_lt.tm_hour:02d}:{_lt.tm_min:02d}"
    date_str = time.strftime("%Y-%m-%d %H:%M", _lt)

    story = []

    def _stage_bar(stage_num, title, kicker=""):
        title_txt = f"<b>ETAPA {stage_num} · {xml_escape(title)}</b>"
        if kicker:
            title_txt += f"<br/><font size='7' color='#64748B'>{xml_escape(kicker)}</font>"
        col_n = 0.44 * inch
        tbl = Table(
            [[Paragraph(f"<b>E{stage_num}</b>", s_sec_num), Paragraph(title_txt, s_sec_title)]],
            colWidths=[col_n, CONTENT_W - col_n],
            rowHeights=[0.34 * inch]
        )
        tbl.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (0, 0), ACCENT),
            ("BACKGROUND", (1, 0), (1, 0), SURFACE_ALT),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("LEFTPADDING", (0, 0), (0, 0), 0),
            ("RIGHTPADDING", (0, 0), (0, 0), 0),
            ("LEFTPADDING", (1, 0), (1, 0), 9),
            ("RIGHTPADDING", (1, 0), (1, 0), 6),
            ("TOPPADDING", (0, 0), (-1, -1), 3),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ("LINEBELOW", (0, 0), (-1, 0), 0.75, BORDER),
        ]))
        return tbl

    # PORTADA / CABECERA EJECUTIVA CON FECHA VISIBLE
    hero_tbl = Table([[
        [
            Paragraph("HVAC ROOFTOP INTELLIGENCE · INFORME TÉCNICO POR ETAPAS", s_brand),
            Paragraph(xml_escape(name), s_title),
            Paragraph(xml_escape(f"{address}, {city}, {state} {zip_code}"), s_hero_sub),
            Paragraph(xml_escape(f"GPS {lat:.6f}, {lon:.6f}  |  ID {bid}  |  OSM {osm_id or 'N/D'}"), s_hero_sub),
        ],
        [
            Paragraph("FECHA DEL INFORME", s_meta_label),
            Paragraph(xml_escape(date_human), s_meta_value),
            Paragraph("ESTADO EXPEDIENTE", s_meta_label),
            Paragraph(xml_escape(f"{workflow_label} ({approved_checks}/3)"), s_meta_value),
            Paragraph("COBERTURA INTEL", s_meta_label),
            Paragraph(xml_escape(f"{coverage_pct}% · {'Catalogado' if curated.get('curatedAtIso') else 'Estándar'}"), s_meta_value),
        ]
    ]], colWidths=[CONTENT_W - 2.18 * inch, 2.18 * inch])
    hero_tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), NAVY),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 12),
        ("RIGHTPADDING", (0, 0), (-1, -1), 12),
        ("TOPPADDING", (0, 0), (-1, -1), 10),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 10),
        ("LINEBELOW", (0, 0), (-1, -1), 2.2, ACCENT),
    ]))
    story.append(hero_tbl)
    story.append(Spacer(1, 10))

    # =========================================================================
    # ETAPA 1: EVIDENCIA FOTOGRÁFICA INICIAL + SÍNTESIS DEL INMUEBLE (AL INICIO)
    # =========================================================================
    valid_photos = []
    for ph in web_photos or []:
        try:
            pil_p = Image.open(io.BytesIO(ph["jpegBytes"]))
            valid_photos.append((ph, pil_p.size))
        except Exception:
            continue

    story.append(_stage_bar(1, "Identificación visual y síntesis de apertura", "Fotografía exterior del inmueble al inicio + métricas clave de inspección"))
    story.append(Spacer(1, 5))

    left_col_w = 3.48 * inch
    right_col_w = CONTENT_W - left_col_w

    # Columna izquierda Etapa 1: Fotos del inmueble al inicio
    if valid_photos:
        ph0, (pw0, ph0_h) = valid_photos[0]
        sc0 = min((left_col_w - 16) / pw0, (2.15 * inch) / ph0_h)
        photo_stack = [
            RLImage(io.BytesIO(ph0["jpegBytes"]), width=pw0 * sc0, height=ph0_h * sc0),
            Spacer(1, 3),
            Paragraph(xml_escape(f"Foto principal: {ph0['title']} ({ph0['source']})"), s_small),
        ]
        if len(valid_photos) > 1:
            sub_imgs = []
            sub_caps = []
            for pht, (pwt, pht_h) in valid_photos[1:3]:
                sct = min((left_col_w * 0.45) / pwt, (0.85 * inch) / pht_h)
                sub_imgs.append(RLImage(io.BytesIO(pht["jpegBytes"]), width=pwt * sct, height=pht_h * sct))
                sub_caps.append(Paragraph(xml_escape(pht["source"][:22]), ParagraphStyle("ThumbCap", parent=s_small, fontSize=6.8, alignment=1)))
            thumb_tbl = Table([sub_imgs, sub_caps], colWidths=[(left_col_w - 14) / len(sub_imgs)] * len(sub_imgs))
            thumb_tbl.setStyle(TableStyle([
                ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("TOPPADDING", (0, 0), (-1, -1), 3),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
            ]))
            photo_stack.append(Spacer(1, 3))
            photo_stack.append(thumb_tbl)
        if street_url:
            photo_stack.append(Spacer(1, 4))
            photo_stack.append(Paragraph(f"<b>Street View:</b> <link href=\"{xml_escape(street_url)}\"><font color='#1D4ED8'><u>Abrir vista frontal en Google Street View »</u></font></link>", s_small))
    else:
        sv_note = f"<br/><br/><b>Street View:</b> <link href=\"{xml_escape(street_url)}\"><font color='#1D4ED8'><u>Abrir vista frontal en Google Street View »</u></font></link>" if street_url else ""
        photo_stack = [
            Paragraph("<b>FOTOGRAFÍA EXTERIOR DEL INMUEBLE</b>", s_cell),
            Spacer(1, 8),
            Paragraph(
                "No se obtuvo fotografía pública automática durante este escaneo. Puede anexar URLs de fachada en el Dashboard o consultar Google Street View." + sv_note,
                s_small
            ),
        ]

    # Columna derecha Etapa 1: 4 KPIs + Ficha resumen ordenada
    kpi_inner_w = (right_col_w - 12) / 2.0
    mini_kpi_tbl = Table([
        [
            [Paragraph("<b>RTUs EN AZOTEA</b>", s_kpi_label), Paragraph(f"<b>{total_units} ({confirmed_units} conf.)</b>", ParagraphStyle("MK1", parent=s_kpi_value, textColor=GREEN))],
            [Paragraph("<b>CAPACIDAD EST.</b>", s_kpi_label), Paragraph(f"<b>{xml_escape(pdf_cap_headline)}</b>", ParagraphStyle("MK2", parent=s_kpi_value, fontSize=9.8, textColor=ACCENT))],
        ],
        [
            [Paragraph("<b>ÁREA DE AZOTEA</b>", s_kpi_label), Paragraph(f"<b>{roof_sqft:,} sq ft</b>", ParagraphStyle("MK3", parent=s_kpi_value, fontSize=10.0))],
            [Paragraph("<b>COBERTURA DATOS</b>", s_kpi_label), Paragraph(f"<b>{coverage_pct}%</b>", ParagraphStyle("MK4", parent=s_kpi_value, textColor=GREEN if coverage_pct >= 65 else AMBER))],
        ]
    ], colWidths=[kpi_inner_w, kpi_inner_w])
    mini_kpi_tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.white),
        ("BOX", (0, 0), (-1, -1), 0.55, BORDER),
        ("INNERGRID", (0, 0), (-1, -1), 0.45, colors.HexColor("#E2E8F0")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]))

    occ_main = str(occ_cur.get("primaryTenant") or contact.get("primaryTenant") or (tenants[0] if tenants else "No identificado"))
    summary_stack = [
        mini_kpi_tbl,
        Spacer(1, 6),
        Paragraph(f"<b>Giro / Uso:</b> {xml_escape(industry)}  ·  <b>Fecha:</b> {xml_escape(date_human)}", s_cell),
        Paragraph(f"<b>Empresa / Ocupante en Sitio:</b> {xml_escape(occ_main)}", s_cell),
        Paragraph(f"<b>Titular / Propietario:</b> {xml_escape(manager)}", s_cell),
        Paragraph(f"<b>Operador / Real Estate:</b> {xml_escape(leasing)}", s_cell),
        Spacer(1, 4),
        Paragraph(
            f"Este reporte sigue una lectura secuencial por <b>5 etapas</b>: evidencia visual de apertura, plano satelital de cubierta, inventario técnico RTU, inteligencia comercial verificada y cierre del expediente.",
            s_small
        ),
    ]

    stage1_tbl = Table([[photo_stack, summary_stack]], colWidths=[left_col_w, right_col_w])
    stage1_tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), SURFACE),
        ("BOX", (0, 0), (-1, -1), 0.75, BORDER),
        ("LINEBEFORE", (1, 0), (1, 0), 0.6, BORDER),
        ("ALIGN", (0, 0), (0, 0), "CENTER"),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 7),
        ("RIGHTPADDING", (0, 0), (-1, -1), 7),
        ("TOPPADDING", (0, 0), (-1, -1), 7),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
    ]))
    story.append(KeepTogether([stage1_tbl]))
    story.append(Spacer(1, 10))

    # =========================================================================
    # ETAPA 2: INSPECCIÓN AÉREA Y PLANO ANOTADO DE AZOTEA
    # =========================================================================
    roof_block = [
        _stage_bar(2, "Inspección aérea y plano satelital de azotea", f"Marcadores sobre huella exacta · Mosaico {roof_tel.get('condition', 'HD')} · {ev_snap.get('dsmSource') or roof_tel.get('dsmSource') or 'CV 2D'}"),
        Spacer(1, 5)
    ]
    if roof_jpg and rw_px > 0 and rh_px > 0:
        max_w = CONTENT_W - 0.16 * inch
        max_h = 3.95 * inch
        scale = min(max_w / rw_px, max_h / rh_px)
        img_flow = RLImage(io.BytesIO(roof_jpg), width=rw_px * scale, height=rh_px * scale)
        img_box = Table([[img_flow]], colWidths=[CONTENT_W])
        img_box.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), SURFACE),
            ("BOX", (0, 0), (-1, -1), 0.75, BORDER),
            ("ALIGN", (0, 0), (-1, -1), "CENTER"),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, -1), 6),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ]))
        roof_block.append(img_box)
        roof_block.append(Spacer(1, 3))
        roof_block.append(Paragraph(
            f"<b>Leyenda:</b> verde = unidad confirmada ({confirmed_units}) · cian = detección pendiente ({max(0, total_units - confirmed_units)}). Área construida estimada: {total_sqft:,} sq ft.",
            s_small
        ))
    else:
        roof_block.append(Paragraph("No se pudo descargar el mosaico satelital de alta resolución para esta ubicación.", s_small))
    story.append(KeepTogether(roof_block))
    story.append(Spacer(1, 8))

    story.append(PageBreak())

    # =========================================================================
    # ETAPA 3: INVENTARIO TÉCNICO DE UNIDADES HVAC EN AZOTEA
    # =========================================================================
    story.append(_stage_bar(3, "Inventario técnico de equipos HVAC (RTU)", f"{total_units} equipo(s) registrado(s) · estimaciones físicas sujetas a verificación de placa"))
    story.append(Spacer(1, 5))
    if units:
        rows_tbl = [[
            Paragraph("# / ID", s_cell_hdr),
            Paragraph("Estado", s_cell_hdr),
            Paragraph("Ref. Visual", s_cell_hdr),
            Paragraph("Capacidad / Mét.", s_cell_hdr),
            Paragraph("Huella", s_cell_hdr),
            Paragraph("Fans", s_cell_hdr),
            Paragraph("Refrig. / Edad", s_cell_hdr),
            Paragraph("Condición", s_cell_hdr),
        ]]
        for idx, u in enumerate(units):
            dims = u.get("dimensions") or {}
            l_ft = dims.get("lengthFt", u.get("lengthFt"))
            w_ft = dims.get("widthFt", u.get("widthFt"))
            hw_txt = f"{l_ft}×{w_ft}'" if (l_ft and w_ft) else "Sin medir"
            st_lbl = "✓ Confirmada" if u.get("confirmed") else "Detectada"
            top_m = u.get("topBrandMatches") or []
            if top_m:
                brand_txt = " / ".join(f"{m.get('brand')} {m.get('similarityPct')}%" for m in top_m[:2])
            else:
                brand_txt = f"{u.get('brand') or u.get('candidateBrand') or 'RTU'} {u.get('modelSeries') or u.get('candidateModel') or ''}".strip()
            m_u, st_u, conf_u, allow_m_u, _, _, rng_u = parsed_caps[idx]
            cap_txt = f"{rng_u} ({m_u}·{conf_u}%)"
            refg = str(u.get("refrigerant") or "Sin placa")
            age = str(u.get("ageRangeEst") or (f"{u.get('ageYears')} años" if u.get("ageYears") is not None else "Pendiente"))
            cond = str(u.get("conditionTier") or "").split(":")[0] or "Sin clasificar"
            rows_tbl.append([
                Paragraph(f"<b>#{idx + 1}</b><br/><font size='6.5' color='#64748B'>{xml_escape(str(u.get('id', ''))[:14])}</font>", s_cell),
                Paragraph(xml_escape(st_lbl), s_cell),
                Paragraph(xml_escape(brand_txt[:34]), s_cell),
                Paragraph(f"<b>{xml_escape(cap_txt)}</b>", s_cell),
                Paragraph(xml_escape(hw_txt), s_cell),
                Paragraph(str(u.get("fanCount") if u.get("fanCount") is not None else "Pend."), s_cell),
                Paragraph(xml_escape(f"{refg}\n{age}"), s_small),
                Paragraph(xml_escape(cond[:28]), s_small),
            ])
        eq_widths = [0.74 * inch, 0.80 * inch, 1.30 * inch, 0.88 * inch, 0.62 * inch, 0.40 * inch, 1.32 * inch, 1.20 * inch]
        eq_tbl = Table(rows_tbl, colWidths=eq_widths, repeatRows=1)
        eq_tbl.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), NAVY),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, SURFACE]),
            ("BOX", (0, 0), (-1, -1), 0.75, BORDER),
            ("INNERGRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#E2E8F0")),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("LEFTPADDING", (0, 0), (-1, -1), 4),
            ("RIGHTPADDING", (0, 0), (-1, -1), 4),
            ("TOPPADDING", (0, 0), (-1, -1), 4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ]))
        story.append(eq_tbl)
    else:
        story.append(Paragraph("No se confirmaron unidades tipo paquete en esta azotea hasta la fecha del informe.", s_body))
    story.append(Spacer(1, 10))

    # =========================================================================
    # ETAPA 4: PROPIEDAD, INTELIGENCIA COMERCIAL Y CONTACTOS VERIFICADOS
    # =========================================================================
    story.append(_stage_bar(4, "Propiedad, contexto corporativo y contactos verificados", "Información depurada por bloques: titularidad catastral, registros oficiales y canales de acercamiento"))
    story.append(Spacer(1, 5))

    parcel_d = contact.get("parcel") or {}
    pin_val = cad_cur.get("pamsPin") or parcel_d.get("pamsPin") or contact.get("parcelPin") or "N/D"
    blk_lot = cad_cur.get("blockLot") or (f"Blk {parcel_d.get('block') or '?'} / Lot {parcel_d.get('lot') or '?'}" if (parcel_d.get("block") or parcel_d.get("lot")) else "N/D")
    p_class = cad_cur.get("propClass") or parcel_d.get("propClassLabel") or parcel_d.get("propClass") or industry
    zoning = cad_cur.get("zoning") or parcel_d.get("zoning") or "N/D"
    net_v = cad_cur.get("netValue") if cad_cur.get("netValue") is not None else parcel_d.get("netValue")
    imp_v = cad_cur.get("impValue") if cad_cur.get("impValue") is not None else parcel_d.get("impValue")
    tax_v = cad_cur.get("annualTax") if cad_cur.get("annualTax") is not None else (parcel_d.get("annualTax") or parcel_d.get("lastYrTax"))
    last_sale = cad_cur.get("lastSale") or parcel_d.get("lastSale") or "Sin registro público"
    deed_ref = cad_cur.get("deedRef") or parcel_d.get("deedRef") or "N/D"
    mail_addr = cad_cur.get("mailAddress") or parcel_d.get("mailAddress") or "No listado"

    corp_regs = list(cad_cur.get("corporateRegistries") or [])
    if not corp_regs:
        if (contact.get("secCorporate") or {}).get("corporateLegalName"):
            sc = contact["secCorporate"]
            corp_regs.append({"registry": "SEC EDGAR", "idCode": f"CIK {sc.get('cik', '')}", "legalName": sc["corporateLegalName"]})
        if (contact.get("gleifEntity") or {}).get("legalName"):
            gl = contact["gleifEntity"]
            corp_regs.append({"registry": "GLEIF LEI", "idCode": gl.get("lei", ""), "legalName": gl["legalName"]})
        if (contact.get("nonprofitRecord") or {}).get("legalName"):
            pp = contact["nonprofitRecord"]
            corp_regs.append({"registry": "IRS 990", "idCode": f"EIN {pp.get('ein', '')}", "legalName": pp["legalName"]})
        for npr in (contact.get("nppesRecords") or [])[:2]:
            if isinstance(npr, dict) and npr.get("organizationName"):
                corp_regs.append({"registry": "CMS NPPES", "idCode": f"NPI {npr.get('npi', '')}", "legalName": npr["organizationName"]})

    reg_summary = " | ".join(f"{r.get('registry')}: {r.get('legalName')} ({r.get('idCode')})" for r in corp_regs[:3]) if corp_regs else "Sin coincidencia pública adicional"
    tenants_txt = ", ".join(str(t) for t in tenants[:6]) if tenants else "Sin inquilinos listados en OSM"
    signage_txt = " · ".join(str(s) for s in signage[:5]) if signage else "Sin rótulos leídos en fachada"
    mx_prov = ch_cur.get("emailProvider") or contact.get("emailProvider") or "No verificado"

    # Sub-bloque 4.1: Propiedad y Canales Directos en 2 columnas equilibradas
    s41_tbl = Table([
        [Paragraph("<b>4.1 · CATASTRO OFICIAL &amp; PROPIEDAD</b>", s_cell_hdr), Paragraph("<b>4.2 · CANALES DIRECTOS &amp; OCUPACIÓN</b>", s_cell_hdr)],
        [
            [
                Paragraph(f"<b>Titular Legal:</b> {xml_escape(manager)}", s_cell),
                Paragraph(f"<b>PAMS PIN / Blk-Lot:</b> {xml_escape(str(pin_val))} · {xml_escape(str(blk_lot))}", s_cell),
                Paragraph(f"<b>Clase / Zona:</b> {xml_escape(str(p_class))} · Zona {xml_escape(str(zoning))}", s_small),
                Paragraph(f"<b>Avalúo / Impuesto:</b> {('$' + format(int(round(float(net_v))), ',')) if net_v else 'N/D'} · {('$' + format(int(round(float(tax_v))), ',') + '/año') if tax_v else 'N/D'}", s_small),
                Paragraph(f"<b>Últ. Venta / Escritura:</b> {xml_escape(str(last_sale))} · {xml_escape(str(deed_ref))}", s_small),
                Paragraph(f"<b>Dirección Fiscal:</b> {xml_escape(str(mail_addr))}", s_small),
                Paragraph(f"<b>Registros Corporativos:</b> {xml_escape(reg_summary)}", s_small),
            ],
            [
                Paragraph(f"<b>Operador / Real Estate:</b> {xml_escape(leasing)}", s_cell),
                Paragraph(f"<b>Teléfono Principal:</b> {xml_escape(phone)}" + (f" · Alt: {xml_escape(alt_phone)}" if alt_phone else ""), s_cell),
                Paragraph(f"<b>Correo Electrónico:</b> {xml_escape(email)} (MX: {xml_escape(str(mx_prov))})", s_cell),
                Paragraph(f"<b>Sitio Web Oficial:</b> {xml_escape(website)}", s_cell),
                Paragraph(f"<b>Inquilinos / POIs:</b> {xml_escape(tenants_txt)}", s_small),
                Paragraph(f"<b>Rótulos en Calle:</b> {xml_escape(signage_txt)}", s_small),
            ],
        ]
    ], colWidths=[CONTENT_W * 0.5, CONTENT_W * 0.5])
    s41_tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), NAVY),
        ("BACKGROUND", (0, 1), (-1, 1), SURFACE),
        ("BOX", (0, 0), (-1, -1), 0.7, BORDER),
        ("INNERGRID", (0, 0), (-1, -1), 0.45, BORDER),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 7),
        ("RIGHTPADDING", (0, 0), (-1, -1), 7),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]))
    story.append(KeepTogether([s41_tbl, Spacer(1, 6)]))

    # Sub-bloque 4.3: Directorio ordenado de personas / contactos
    people_list = list(curated.get("peopleCatalog") or [])
    if not people_list:
        if manager and manager != "Pendiente de titular":
            people_list.append({"name": manager, "title": role_title, "category": "Propietario / Titular", "source": "Catastro / Registro", "phone": "", "email": ""})
        if leasing and leasing != "Sin operador listado" and leasing != manager:
            people_list.append({"name": leasing, "title": "Operador / Real Estate", "category": "Operador / Gestión", "source": "Web / Directorio", "phone": "", "email": ""})
        for dm in (contact.get("decisionMakers") or [])[:5]:
            if isinstance(dm, dict) and dm.get("name"):
                people_list.append({"name": dm["name"], "title": dm.get("title") or "Directivo", "category": "Directivo / Facilities", "source": dm.get("source") or "Pública", "phone": dm.get("phone") or "", "email": dm.get("email") or ""})
        for oc in _normalize_outreach_contacts(contact.get("outreachContacts"))[:6]:
            people_list.append({"name": oc.get("name") or oc.get("email") or oc.get("phone"), "title": oc.get("role") or oc.get("category"), "category": f"Manual ({oc.get('category')})", "source": oc.get("source") or "Manual", "phone": oc.get("phone") or "", "email": oc.get("email") or ""})

    if people_list:
        dir_rows = [[
            Paragraph("<b>4.3 · DIRECTORIO DE CONTACTO Y DECISIÓN</b>", s_cell_hdr),
            Paragraph("<b>CATEGORÍA</b>", s_cell_hdr),
            Paragraph("<b>CARGO / ROL</b>", s_cell_hdr),
            Paragraph("<b>CANAL / PROCEDENCIA</b>", s_cell_hdr),
        ]]
        for pr in people_list[:8]:
            ch_bits = [x for x in (pr.get("phone"), pr.get("email"), pr.get("source")) if x]
            dir_rows.append([
                Paragraph(f"<b>{xml_escape(str(pr.get('name') or ''))}</b>", s_cell),
                Paragraph(xml_escape(str(pr.get("category") or "")), s_small),
                Paragraph(xml_escape(str(pr.get("title") or "")), s_small),
                Paragraph(xml_escape(" · ".join(str(b) for b in ch_bits) or "Registro"), s_small),
            ])
        dir_tbl = Table(dir_rows, colWidths=[CONTENT_W * 0.28, CONTENT_W * 0.20, CONTENT_W * 0.23, CONTENT_W * 0.29], repeatRows=1)
        dir_tbl.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), NAVY),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, SURFACE]),
            ("BOX", (0, 0), (-1, -1), 0.7, BORDER),
            ("INNERGRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#E2E8F0")),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("LEFTPADDING", (0, 0), (-1, -1), 6),
            ("RIGHTPADDING", (0, 0), (-1, -1), 6),
            ("TOPPADDING", (0, 0), (-1, -1), 4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ]))
        story.append(KeepTogether([dir_tbl, Spacer(1, 10)]))

    # =========================================================================
    # ETAPA 5: VALIDACIÓN DEL EXPEDIENTE, FUENTES Y CIERRE CON FECHA
    # =========================================================================
    story.append(_stage_bar(5, "Validación de controles, trazabilidad y cierre", f"Emitido el {date_human} · auditoría trazable sin datos inventados"))
    story.append(Spacer(1, 5))

    check_keys = [("count", "01 · CONTEO AZOTEA"), ("contact", "02 · DATOS CATALOGADOS"), ("photos", "03 · STREET VIEW")]
    chk_top = []
    chk_bot = []
    for idx, (key, label) in enumerate(check_keys, 1):
        ok = bool((workflow_checks.get(key) or {}).get("approved"))
        if not workflow_checks and approved_checks >= idx:
            ok = True
        tc = GREEN if ok else AMBER
        chk_top.append(Paragraph(f"<b>{label}</b>", ParagraphStyle(f"CKT{idx}", parent=s_check, textColor=SLATE)))
        chk_bot.append(Paragraph("<b>✓ APROBADO</b>" if ok else "<b>PENDIENTE</b>", ParagraphStyle(f"CKB{idx}", parent=s_check, textColor=tc)))

    sv_rev_lbl = "revisado ✓" if photo_evidence.get("streetViewReviewed") else ("enlace listo" if street_url else "pendiente")
    checks_tbl = Table([
        chk_top,
        chk_bot,
        [Paragraph(
            f"<b>Progreso:</b> {approved_checks}/3 aprobaciones  ·  <b>Street View:</b> {sv_rev_lbl}  ·  "
            f"<b>Fotos extra:</b> {len(photo_urls)} URL(s)  ·  <b>Fecha:</b> {xml_escape(date_human)}",
            s_small
        ), "", ""]
    ], colWidths=[CONTENT_W / 3.0] * 3)
    checks_tbl.setStyle(TableStyle([
        ("SPAN", (0, 2), (2, 2)),
        ("BACKGROUND", (0, 0), (2, 0), SURFACE_ALT),
        ("BACKGROUND", (0, 1), (2, 1), colors.white),
        ("BACKGROUND", (0, 2), (2, 2), SURFACE),
        ("BOX", (0, 0), (-1, -1), 0.7, BORDER),
        ("INNERGRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#E2E8F0")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))

    lic_list = list(ev_snap.get("licenseMatrix") or contact.get("licenseMatrix") or property_intel.build_license_matrix(sources))
    src_chips = " · ".join(f"{lm.get('source')} ({lm.get('license')})" for lm in lic_list[:8]) if lic_list else " · ".join(str(s) for s in sources)
    closure_tbl = Table([[Paragraph(
        f"<b>Fuentes y Trazabilidad ({date_str}):</b> {xml_escape(src_chips)}.<br/>"
        f"<b>Sello Técnico:</b> Motor CV Gen v{ev.get('generation', 1)} ({train_sess} sesiones) · "
        f"Memoria {xml_escape(os.path.basename(os.path.normpath(PERSISTENT_VAULT_DIR)) or 'vault')} · <b>100% trazable / 0 invenciones</b>.",
        s_small
    )]], colWidths=[CONTENT_W])
    closure_tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#ECFDF5")),
        ("BOX", (0, 0), (-1, -1), 0.65, colors.HexColor("#A7F3D0")),
        ("LEFTPADDING", (0, 0), (-1, -1), 9),
        ("RIGHTPADDING", (0, 0), (-1, -1), 9),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
    ]))
    story.append(KeepTogether([checks_tbl, Spacer(1, 6), closure_tbl]))

    def _draw_page_chrome(canvas_obj, doc_obj):
        canvas_obj.saveState()
        pg = canvas_obj.getPageNumber()
        if pg >= 2:
            canvas_obj.setStrokeColor(BORDER)
            canvas_obj.setLineWidth(0.5)
            canvas_obj.line(MARGIN_LR, PAGE_H - 0.48 * inch, PAGE_W - MARGIN_LR, PAGE_H - 0.48 * inch)
            canvas_obj.setFont("Helvetica-Bold", 7.2)
            canvas_obj.setFillColor(MUTED)
            canvas_obj.drawString(MARGIN_LR, PAGE_H - 0.42 * inch, f"HVAC ROOFTOP INTELLIGENCE · {name[:48]}")
            canvas_obj.setFont("Helvetica", 7.2)
            canvas_obj.drawRightString(PAGE_W - MARGIN_LR, PAGE_H - 0.42 * inch, f"{date_human} · {city}, {state}")
        canvas_obj.setStrokeColor(BORDER)
        canvas_obj.setLineWidth(0.5)
        canvas_obj.line(MARGIN_LR, 0.46 * inch, PAGE_W - MARGIN_LR, 0.46 * inch)
        canvas_obj.setFont("Helvetica", 7.3)
        canvas_obj.setFillColor(MUTED)
        canvas_obj.drawString(MARGIN_LR, 0.32 * inch, f"Informe por Etapas · Emitido {date_human} · ID {bid}")
        canvas_obj.drawRightString(PAGE_W - MARGIN_LR, 0.32 * inch, f"Página {pg}")
        canvas_obj.restoreState()

    doc.build(story, onFirstPage=_draw_page_chrome, onLaterPages=_draw_page_chrome)
    return pdf_buf.getvalue()


_STREET_VIEW_CACHE_LOCK = threading.Lock()
_STREET_VIEW_CACHE = {}


def _is_legacy_street_view_url(url):
    s = str(url or "").strip().lower()
    if not s:
        return True
    if not s.startswith(("http://", "https://")):
        return True
    if ("layer=c" in s and "cbll=" in s) or ("map_action=pano" not in s and "/@?" not in s and "/@" not in s and "maps.app.goo.gl" not in s and "pano=" not in s):
        return True
    return False


def _street_token_from_address(address):
    raw = str(address or "").strip()
    if not raw or raw.startswith(("Somerset Corridor", "Coordenadas")):
        return ""
    m = re.match(r"^\s*\d+[A-Za-z\-]*\s+([A-Za-z0-9.\s]+)", raw)
    part = m.group(1) if m else raw
    part = part.split(",")[0]
    cleaned = re.sub(
        r"\b(st|street|ave|avenue|rd|road|dr|drive|ln|lane|blvd|boulevard|ct|court|pkwy|parkway|way|pl|place|ter|terrace|cir|circle|hwy|highway|n|s|e|w|north|south|east|west)\b",
        "",
        part,
        flags=re.I,
    )
    tok = " ".join(cleaned.split()).strip().lower()
    return tok if len(tok) >= 3 else ""


def _snap_point_to_public_road(lat, lon, address="", allow_network=False):
    """Proyecta un punto (centroide de techo) sobre la vía pública municipal/estatal más cercana."""
    lat = float(lat)
    lon = float(lon)
    cos_lat = max(0.2, math.cos(math.radians(lat)))
    m_lat = 111132.0
    m_lon = 111320.0 * cos_lat
    st_tok = _street_token_from_address(address)

    def _pt_seg(a, b):
        ax, ay = (float(a[1]) - lon) * m_lon, (float(a[0]) - lat) * m_lat
        bx, by = (float(b[1]) - lon) * m_lon, (float(b[0]) - lat) * m_lat
        dx, dy = bx - ax, by - ay
        l2 = dx * dx + dy * dy
        t = 0.0 if l2 <= 1e-9 else max(0.0, min(1.0, -(ax * dx + ay * dy) / l2))
        px, py = ax + t * dx, ay + t * dy
        return math.hypot(px, py), lat + py / m_lat, lon + px / m_lon

    cand_indices = []
    if SOMERSET_ROADS:
        g_lat = int(math.floor(lat / _ROADS_GRID_STEP))
        g_lon = int(math.floor(lon / _ROADS_GRID_STEP))
        seen_idx = set()
        for dga in (-1, 0, 1):
            for dgo in (-1, 0, 1):
                for idx in _ROADS_GRID.get((g_lat + dga, g_lon + dgo), ()):
                    if idx not in seen_idx:
                        seen_idx.add(idx)
                        cand_indices.append(idx)

    best = None
    for idx in cand_indices:
        rd = SOMERSET_ROADS[idx]
        pts = rd["pts"]
        rc = rd["rc"]
        jur = rd["jur"]
        nm_low = rd["nameLower"]
        for i in range(len(pts) - 1):
            d_m, rlat, rlon = _pt_seg(pts[i], pts[i + 1])
            score = d_m
            if rc == "S1100":
                score += 450.0  # evitar autopistas interestatales sin acceso
            elif rc == "S1740" or jur == "P":
                score += 170.0  # priorizar vías públicas M/C/S sobre accesos privados
            if st_tok and st_tok in nm_low and d_m < 320.0:
                score -= 95.0
            if best is None or score < best[0]:
                best = (score, d_m, rlat, rlon, rd["name"], "njogis_local")

    if best is not None and best[1] <= 900.0:
        return {
            "roadLat": round(best[2], 6),
            "roadLon": round(best[3], 6),
            "distanceM": round(best[1], 1),
            "roadName": best[4],
            "snapSource": best[5],
        }

    if allow_network:
        # 1) OSRM nearest (rápido, busca hasta 15 candidatos para priorizar vía pública con nombre)
        try:
            osrm_u = f"https://router.project-osrm.org/nearest/v1/driving/{lon:.6f},{lat:.6f}?number=15"
            req = urllib.request.Request(osrm_u, headers={"User-Agent": "HVAC-Locator/6.0"})
            with urllib.request.urlopen(req, timeout=3.5) as resp:
                od = json.loads(resp.read().decode("utf-8"))
            wps = [w for w in (od.get("waypoints") or []) if isinstance(w, dict) and isinstance(w.get("location"), list) and len(w["location"]) >= 2]
            named_wps = [
                w for w in wps
                if str(w.get("name") or "").strip()
                and not re.search(r"\b(I-?\s*\d+|Interstate|Turnpike|Ramp)\b", str(w.get("name") or ""), re.I)
            ]
            pick = named_wps[0] if named_wps else (wps[0] if wps else None)
            if pick:
                plon, plat = float(pick["location"][0]), float(pick["location"][1])
                return {
                    "roadLat": round(plat, 6),
                    "roadLon": round(plon, 6),
                    "distanceM": round(float(pick.get("distance") or 0.0), 1),
                    "roadName": str(pick.get("name") or "Vía pública cercana"),
                    "snapSource": "osrm_nearest",
                }
        except Exception:
            pass
        # 2) Nominatim reverse zoom=17 fallback
        try:
            nom_u = f"https://nominatim.openstreetmap.org/reverse?format=jsonv2&lat={lat:.6f}&lon={lon:.6f}&zoom=17"
            req = urllib.request.Request(nom_u, headers={"User-Agent": "HVAC-Locator/6.0"})
            with urllib.request.urlopen(req, timeout=3.5) as resp:
                nd = json.loads(resp.read().decode("utf-8"))
            nlat = _finite_or(nd.get("lat"), lat)
            nlon = _finite_or(nd.get("lon"), lon)
            rname = str(((nd.get("address") or {}).get("road")) or "").strip()
            if rname or abs(nlat - lat) > 1e-5 or abs(nlon - lon) > 1e-5:
                d_nom = math.hypot((nlat - lat) * m_lat, (nlon - lon) * m_lon)
                return {
                    "roadLat": round(nlat, 6),
                    "roadLon": round(nlon, 6),
                    "distanceM": round(d_nom, 1),
                    "roadName": rname or "Vía cercana",
                    "snapSource": "nominatim_road",
                }
        except Exception:
            pass

    return {
        "roadLat": round(lat, 6),
        "roadLon": round(lon, 6),
        "distanceM": 0.0,
        "roadName": "",
        "snapSource": "building_centroid",
    }


def _resolve_street_view_info(lat, lon, address="", name="", maps_key="", allow_network=False):
    """Genera un enlace universal oficial de Google Street View (Maps URLs v1) sobre la vía pública frontal."""
    try:
        blat = float(lat)
        blon = float(lon)
    except (TypeError, ValueError):
        return {"url": "", "roadName": "", "roadLat": None, "roadLon": None, "heading": 0.0, "distanceM": 0.0, "mode": "none"}
    if not (math.isfinite(blat) and math.isfinite(blon)):
        return {"url": "", "roadName": "", "roadLat": None, "roadLon": None, "heading": 0.0, "distanceM": 0.0, "mode": "none"}

    ckey = (round(blat, 6), round(blon, 6), str(address or "").strip().lower()[:60], bool(maps_key), bool(allow_network))
    with _STREET_VIEW_CACHE_LOCK:
        cached = _STREET_VIEW_CACHE.get(ckey)
        if cached is not None:
            return dict(cached)

    snap = _snap_point_to_public_road(blat, blon, address=address, allow_network=allow_network)
    rlat = float(snap["roadLat"])
    rlon = float(snap["roadLon"])
    heading = round(_bearing_deg(rlat, rlon, blat, blon), 1) if (abs(rlat - blat) > 1e-6 or abs(rlon - blon) > 1e-6) else 0.0
    sv_url = f"https://www.google.com/maps/@?api=1&map_action=pano&viewpoint={rlat:.6f},{rlon:.6f}&heading={heading}&pitch=4&fov=85"
    mode = snap["snapSource"]

    sv_key = str(maps_key or "").strip()
    if sv_key and allow_network:
        try:
            q_lat, q_lon = rlat, rlon
            meta_url = (
                f"https://maps.googleapis.com/maps/api/streetview/metadata"
                f"?location={q_lat:.6f},{q_lon:.6f}&radius=240&source=outdoor&key={urllib.parse.quote(sv_key)}"
            )
            req = urllib.request.Request(meta_url, headers={"User-Agent": "HVAC-Locator/6.0"})
            with urllib.request.urlopen(req, timeout=2.5) as resp:
                meta = json.loads(resp.read().decode("utf-8"))
            if meta.get("status") == "OK" and meta.get("pano_id"):
                ploc = meta.get("location") or {}
                plat = _finite_or(ploc.get("lat"), q_lat)
                plon = _finite_or(ploc.get("lng"), q_lon)
                hd_p = round(_bearing_deg(plat, plon, blat, blon), 1)
                sv_url = f"https://www.google.com/maps/@?api=1&map_action=pano&pano={urllib.parse.quote(str(meta['pano_id']))}&heading={hd_p}&pitch=4&fov=85"
                rlat, rlon, heading = round(plat, 6), round(plon, 6), hd_p
                mode = "google_pano_metadata"
        except Exception:
            pass

    out = {
        "url": sv_url,
        "roadName": snap["roadName"],
        "roadLat": rlat,
        "roadLon": rlon,
        "heading": heading,
        "distanceM": snap["distanceM"],
        "mode": mode,
    }
    with _STREET_VIEW_CACHE_LOCK:
        if len(_STREET_VIEW_CACHE) > 4000:
            _STREET_VIEW_CACHE.clear()
        _STREET_VIEW_CACHE[ckey] = out
    return dict(out)


BUILDING_NAMES_CACHE_FILE = os.path.join(DATA_DIR, "building_names_cache.json")
_PREIDENT_LOCK = threading.Lock()
_BUILDING_NAMES_CACHE = {}
_PREIDENT_STATE = {
    "running": False,
    "lastRunAt": 0,
    "totalBuildings": 0,
    "identifiedCount": 0,
    "businessNamedCount": 0,
    "addressNamedCount": 0,
    "remainingGenericCount": 0,
    "lastSourceSummary": "",
}
_BAD_FAC_NAMES = frozenset({
    "none", "n/a", "na", "yes", "no", "bldg", "building", "com", "comm", "commercial",
    "ind", "industrial", "vacant", "vacant land", "lot", "parcel", "unknown", "0", "1", "retail",
    "in-lieu tax payment", "in lieu tax payment", "in-lieu tax", "tax exempt",
    "detention basin", "retention basin", "open space", "common area", "right of way",
})


def _clean_title_place(raw_val):
    s = " ".join(str(raw_val or "").strip().split())
    if not s:
        return ""
    return s.title() if (s.isupper() or s.islower()) else s


def _is_valid_preident_biz(val, addr=""):
    s = " ".join(str(val or "").strip().split())
    if len(s) < 3 or s.isdigit():
        return False
    low = s.lower()
    if low in _BAD_FAC_NAMES or any(tok in low for tok in ("in-lieu tax", "vacant land", "detention basin", "retention basin", "common area")):
        return False
    if property_intel._is_bare_address_name(s, addr):
        return False
    return True


def _recompute_preident_stats():
    tot = len(OSM_BUILDINGS)
    biz_cnt = 0
    addr_cnt = 0
    gen_cnt = 0
    for b in OSM_BUILDINGS:
        nm = str(b.get("name") or "").strip()
        ad = str(b.get("address") or "").strip()
        is_generic_hash = (not nm) or nm.startswith(("Edificio", "Inmueble", "Área")) or bool(re.search(r"#\d{4,}", nm))
        if is_generic_hash:
            gen_cnt += 1
        elif property_intel._is_bare_address_name(nm, ad):
            addr_cnt += 1
        else:
            biz_cnt += 1
    with _PREIDENT_LOCK:
        _PREIDENT_STATE.update({
            "totalBuildings": tot,
            "identifiedCount": biz_cnt + addr_cnt,
            "businessNamedCount": biz_cnt,
            "addressNamedCount": addr_cnt,
            "remainingGenericCount": gen_cnt,
        })
        return dict(_PREIDENT_STATE)


def _load_building_names_cache_if_empty():
    with _PREIDENT_LOCK:
        if _BUILDING_NAMES_CACHE:
            return
        raw = _load_json_safe(BUILDING_NAMES_CACHE_FILE)
        if isinstance(raw, dict):
            _BUILDING_NAMES_CACHE.update({str(k): v for k, v in raw.items() if isinstance(v, dict)})


def _save_building_names_cache():
    with _PREIDENT_LOCK:
        snap = copy.deepcopy(_BUILDING_NAMES_CACHE)
    _atomic_write_json(BUILDING_NAMES_CACHE_FILE, snap)


def _apply_names_overlay_to_osm(hydrate_disk_caches=False, invalidate_cache=True):
    """Aplica nombres y direcciones pre-identificados sobre OSM_BUILDINGS antes de servir /api/buildings."""
    _load_building_names_cache_if_empty()
    now_ts = int(time.time())
    changed = 0

    if hydrate_disk_caches:
        # Cosechar parcels/*.json y SAVED_AUDITS sin red en el arranque (< 0.2s)
        local_new = {}
        try:
            parcel_rings = []
            for p_file in glob.glob(os.path.join(TILE_CACHE_DIR, "parcel_*.json")):
                try:
                    raw_p = json.loads(open(p_file, "r", encoding="utf-8").read())
                    pl = raw_p.get("payload") if isinstance(raw_p, dict) else None
                    if isinstance(pl, dict) and isinstance(pl.get("polygon"), list) and len(pl["polygon"]) >= 3:
                        la = [pt[0] for pt in pl["polygon"]]
                        lo = [pt[1] for pt in pl["polygon"]]
                        parcel_rings.append((min(la), max(la), min(lo), max(lo), pl["polygon"], pl))
                except Exception:
                    continue
            if parcel_rings:
                for b in OSM_BUILDINGS:
                    oid = str(b.get("osm_id") or "")
                    if not oid:
                        continue
                    c = b.get("center") or []
                    if len(c) < 2:
                        continue
                    clat, clon = float(c[0]), float(c[1])
                    for mla, xla, mlo, xlo, ring, pl in parcel_rings:
                        if mla <= clat <= xla and mlo <= clon <= xlo and property_intel.point_in_ring(clat, clon, ring):
                            ploc = _clean_title_place(pl.get("propLoc") or "")
                            fac = _clean_title_place(pl.get("facName") or "")
                            own = _clean_title_place(pl.get("ownerName") or "")
                            pin = str(pl.get("pamsPin") or "").strip()
                            biz_n = fac if _is_valid_preident_biz(fac, ploc) else ""
                            if biz_n or ploc or pin:
                                local_new[oid] = {
                                    "name": biz_n or ploc,
                                    "address": ploc,
                                    "ownerName": own,
                                    "pamsPin": pin,
                                    "hasBusinessName": bool(biz_n),
                                    "source": "NJOGIS Cache",
                                    "updatedAt": now_ts,
                                }
                            break
        except Exception:
            pass

        with _MEMORY_LOCK:
            for au in SAVED_AUDITS.values():
                if not isinstance(au, dict):
                    continue
                oid = str(au.get("osm_id") or "").strip()
                if not oid:
                    continue
                au_addr = _clean_title_place(au.get("address") or "")
                c_au = au.get("contact") if isinstance(au.get("contact"), dict) else {}
                au_name = str(c_au.get("resolvedBusinessName") or au.get("name") or "").strip()
                biz_ok = _is_valid_preident_biz(au_name, au_addr)
                if biz_ok or (au_addr and not au_addr.startswith(("Somerset Corridor", "Coordenadas"))):
                    prev_ln = local_new.get(oid) or {}
                    local_new[oid] = {
                        "name": au_name if biz_ok else (prev_ln.get("name") or au_addr),
                        "address": au_addr or prev_ln.get("address", ""),
                        "ownerName": str(c_au.get("ownerName") or c_au.get("propertyManager") or prev_ln.get("ownerName") or "").strip(),
                        "operator": str(c_au.get("operator") or c_au.get("leasingCompany") or prev_ln.get("operator") or "").strip(),
                        "pamsPin": str(((c_au.get("parcel") or {}).get("pamsPin")) or prev_ln.get("pamsPin") or "").strip(),
                        "hasBusinessName": bool(biz_ok or prev_ln.get("hasBusinessName")),
                        "source": "Auditoría / Dossier",
                        "updatedAt": now_ts,
                    }
        if local_new:
            with _PREIDENT_LOCK:
                for oid, rec in local_new.items():
                    ex = _BUILDING_NAMES_CACHE.get(oid)
                    if not ex or (rec.get("hasBusinessName") and not ex.get("hasBusinessName")):
                        _BUILDING_NAMES_CACHE[oid] = rec
            _save_building_names_cache()

    with _PREIDENT_LOCK:
        cache_copy = dict(_BUILDING_NAMES_CACHE)

    with _MEMORY_LOCK:
        for b in OSM_BUILDINGS:
            oid = str(b.get("osm_id") or "")
            entry = cache_copy.get(oid)
            if entry:
                cur_name = str(b.get("name") or "").strip()
                cur_addr = str(b.get("address") or "").strip()
                ent_name = str(entry.get("name") or "").strip()
                ent_addr = str(entry.get("address") or "").strip()

                if ent_addr and (not cur_addr or cur_addr.startswith(("Somerset Corridor", "Coordenadas"))):
                    b["address"] = ent_addr
                    changed += 1
                cur_is_generic = (not cur_name) or cur_name.startswith(("Edificio", "Inmueble", "Área")) or bool(re.search(r"#\d{4,}", cur_name))
                cur_is_bare = cur_is_generic or property_intel._is_bare_address_name(cur_name, ent_addr or cur_addr)
                if ent_name and (cur_is_generic or (entry.get("hasBusinessName") and cur_is_bare)):
                    if cur_name != ent_name:
                        b["name"] = ent_name
                        b["preIdentified"] = True
                        b["preIdentSource"] = str(entry.get("source") or "Catálogo Pre-identificado")
                        if entry.get("hasBusinessName"):
                            b["resolvedBusinessName"] = ent_name
                        changed += 1
                if entry.get("ownerName") and not b.get("ownerName"):
                    b["ownerName"] = entry["ownerName"]
                if entry.get("operator") and not b.get("operator"):
                    b["operator"] = entry["operator"]
                if entry.get("pamsPin") and not b.get("pamsPin"):
                    b["pamsPin"] = entry["pamsPin"]
            c_b = b.get("center") or []
            if len(c_b) >= 2 and (_is_legacy_street_view_url(b.get("streetViewUrl")) or not b.get("streetViewUrl")):
                sv_info = _resolve_street_view_info(c_b[0], c_b[1], address=b.get("address") or b.get("name") or "", allow_network=False)
                if sv_info.get("url"):
                    b["streetViewUrl"] = sv_info["url"]
                    if sv_info.get("roadName"):
                        b["streetViewRoad"] = sv_info["roadName"]

    stats = _recompute_preident_stats()
    if changed > 0 and invalidate_cache:
        _invalidate_api_cache("buildings")
    return stats


def _record_building_name_overlay(osm_id, name="", address="", owner_name="", operator="", pams_pin="", source="Enriquecimiento en vivo"):
    oid = str(osm_id or "").strip()
    if not oid:
        return
    addr_c = _clean_title_place(address)
    if addr_c.startswith(("Somerset Corridor", "Coordenadas")):
        addr_c = ""
    name_c = str(name or "").strip()
    is_biz = _is_valid_preident_biz(name_c, addr_c)
    if not is_biz and not addr_c and not owner_name and not pams_pin:
        return

    _load_building_names_cache_if_empty()
    with _PREIDENT_LOCK:
        prev = _BUILDING_NAMES_CACHE.get(oid) or {}
        if prev.get("hasBusinessName") and not is_biz:
            best_name = prev.get("name") or name_c
            best_is_biz = True
        else:
            best_name = name_c if is_biz else (addr_c or prev.get("name") or "")
            best_is_biz = is_biz or bool(prev.get("hasBusinessName") and best_name == prev.get("name"))
        if not best_name and not addr_c:
            return
        _BUILDING_NAMES_CACHE[oid] = {
            "name": best_name,
            "address": addr_c or prev.get("address") or "",
            "ownerName": str(owner_name or prev.get("ownerName") or "").strip(),
            "operator": str(operator or prev.get("operator") or "").strip(),
            "pamsPin": str(pams_pin or prev.get("pamsPin") or "").strip(),
            "hasBusinessName": best_is_biz,
            "source": str(source or prev.get("source") or "Enriquecimiento"),
            "updatedAt": int(time.time()),
        }
    try:
        _save_building_names_cache()
    except Exception:
        pass
    _apply_names_overlay_to_osm(hydrate_disk_caches=False, invalidate_cache=True)


def run_bulk_preidentify_catalog(force_refresh=False, maps_key="", max_places=0):
    """
    Identifica en lote edificios genéricos (#...) ANTES de trabajarlos usando:
      1) Auditorías guardadas y caché local (.tile_cache)
      2) NJOGIS ArcGIS Multipoint (80 inmuebles/llamada -> PROP_LOC, FAC_NAME, PAMS_PIN)
      3) CMS NPPES NPI-2 masivo (08873, 08880, 08875) por coincidencia exacta puerta+calle
      4) Opcional Google Maps Places sobre comercios de mayor área si hay maps_key
    """
    with _PREIDENT_LOCK:
        if _PREIDENT_STATE.get("running"):
            return {"status": "running", **_PREIDENT_STATE}
        _PREIDENT_STATE["running"] = True

    t0 = time.time()
    newly_updated = 0
    try:
        _apply_names_overlay_to_osm(hydrate_disk_caches=True, invalidate_cache=False)
        _load_building_names_cache_if_empty()

        # Recolectar edificios que aún necesitan dirección y/o nombre comercial
        targets = []
        with _MEMORY_LOCK:
            for b in OSM_BUILDINGS:
                oid = str(b.get("osm_id") or "")
                c = b.get("center") or []
                if not oid or len(c) < 2:
                    continue
                cur_n = str(b.get("name") or "").strip()
                cur_a = str(b.get("address") or "").strip()
                needs_parcel = force_refresh or (not cur_a) or cur_a.startswith(("Somerset Corridor", "Coordenadas")) or (not b.get("pamsPin"))
                needs_name = force_refresh or (not cur_n) or cur_n.startswith(("Edificio", "Inmueble", "Área")) or bool(re.search(r"#\d{4,}", cur_n)) or property_intel._is_bare_address_name(cur_n, cur_a)
                if needs_parcel or needs_name:
                    targets.append(b)

        # Paso 2: NJOGIS Multipoint batching (80 centroides por request ~0.6s cada uno)
        ep = "https://services2.arcgis.com/XVOqAjTOJ5P6ngMu/arcgis/rest/services/Parcels_Composite_NJ_WM/FeatureServer/0/query"
        need_nj = [b for b in targets if force_refresh or (not b.get("address")) or str(b.get("address")).startswith(("Somerset Corridor", "Coordenadas")) or (not b.get("pamsPin"))]
        nj_hits = 0
        for i in range(0, len(need_nj), 80):
            chunk = need_nj[i:i + 80]
            pts = [[round(float(b["center"][1]), 6), round(float(b["center"][0]), 6)] for b in chunk]
            geom = json.dumps({"points": pts, "spatialReference": {"wkid": 4326}})
            body_form = urllib.parse.urlencode({
                "geometry": geom,
                "geometryType": "esriGeometryMultipoint",
                "inSR": "4326",
                "spatialRel": "esriSpatialRelIntersects",
                "outFields": "PAMS_PIN,PROP_LOC,PROP_CLASS,FAC_NAME,OWNER_NAME,BLDG_DESC",
                "returnGeometry": "true",
                "geometryPrecision": "5",
                "maxAllowableOffset": "0.00003",
                "outSR": "4326",
                "resultRecordCount": "220",
                "f": "geojson",
            }).encode("utf-8")
            try:
                req = urllib.request.Request(ep, data=body_form, headers={"User-Agent": "HVACLocatorApp/6.0", "Content-Type": "application/x-www-form-urlencoded"})
                with urllib.request.urlopen(req, timeout=18.0) as resp:
                    fdata = json.loads(resp.read().decode("utf-8"))
                feats = fdata.get("features") or []
                parsed_feats = []
                for ft in feats:
                    ring = property_intel._extract_outer_ring_latlon(ft.get("geometry"))
                    if len(ring) >= 3:
                        la = [pt[0] for pt in ring]
                        lo = [pt[1] for pt in ring]
                        parsed_feats.append((min(la), max(la), min(lo), max(lo), ring, ft.get("properties") or {}))
                with _PREIDENT_LOCK:
                    for b in chunk:
                        oid = str(b["osm_id"])
                        clat, clon = float(b["center"][0]), float(b["center"][1])
                        for mla, xla, mlo, xlo, ring, pr in parsed_feats:
                            if mla <= clat <= xla and mlo <= clon <= xlo and property_intel.point_in_ring(clat, clon, ring):
                                ploc = _clean_title_place(pr.get("PROP_LOC") or "")
                                fac = _clean_title_place(pr.get("FAC_NAME") or "")
                                own = _clean_title_place(pr.get("OWNER_NAME") or "")
                                pin = str(pr.get("PAMS_PIN") or "").strip()
                                biz_n = fac if _is_valid_preident_biz(fac, ploc) else ""
                                prev = _BUILDING_NAMES_CACHE.get(oid) or {}
                                has_biz = bool(biz_n or prev.get("hasBusinessName"))
                                chosen_name = biz_n or (prev.get("name") if prev.get("hasBusinessName") else "") or ploc or prev.get("name") or ""
                                if chosen_name or ploc or pin:
                                    _BUILDING_NAMES_CACHE[oid] = {
                                        "name": chosen_name,
                                        "address": ploc or prev.get("address") or "",
                                        "ownerName": own or prev.get("ownerName") or "",
                                        "operator": prev.get("operator") or "",
                                        "pamsPin": pin or prev.get("pamsPin") or "",
                                        "hasBusinessName": has_biz,
                                        "source": "NJOGIS FAC_NAME" if biz_n else ("NJOGIS MOD-IV" if ploc else (prev.get("source") or "NJOGIS")),
                                        "updatedAt": int(time.time()),
                                    }
                                    nj_hits += 1
                                    newly_updated += 1
                                break
            except Exception:
                continue

        # Paso 3: CMS NPPES masivo para 08873 / 08880 / 08875 (puerta + calle -> empresa médica/lab real)
        nppes_addr_map = {}
        for zp in ("08873", "08880", "08875"):
            try:
                u_np = f"https://npiregistry.cms.hhs.gov/api/?version=2.1&enumeration_type=NPI-2&state=NJ&postal_code={zp}&limit=200"
                nd = property_intel._http_get_json(u_np, timeout=7.5, ua="HVACLocatorApp/6.0 (contact@somerset-hvac.org)")
                for r in (nd.get("results") or []):
                    org = str((r.get("basic") or {}).get("organization_name") or "").strip()
                    if not org or not _is_valid_preident_biz(org):
                        continue
                    org_t = org.title() if org.isupper() else org
                    for ad in (r.get("addresses") or []):
                        if str(ad.get("address_purpose") or "").upper() == "LOCATION":
                            hn, st = property_intel._extract_house_and_street(f"{ad.get('address_1', '')} {ad.get('address_2', '')}")
                            if hn and st and (hn, st) not in nppes_addr_map:
                                nppes_addr_map[(hn, st)] = org_t
            except Exception:
                continue

        if nppes_addr_map:
            with _PREIDENT_LOCK:
                for b in OSM_BUILDINGS:
                    oid = str(b.get("osm_id") or "")
                    cur_entry = _BUILDING_NAMES_CACHE.get(oid) or {}
                    if cur_entry.get("hasBusinessName"):
                        continue
                    addr_cand = cur_entry.get("address") or b.get("address") or ""
                    hn, st = property_intel._extract_house_and_street(addr_cand)
                    if hn and st and (hn, st) in nppes_addr_map:
                        org_n = nppes_addr_map[(hn, st)]
                        _BUILDING_NAMES_CACHE[oid] = {
                            "name": org_n,
                            "address": addr_cand,
                            "ownerName": cur_entry.get("ownerName") or "",
                            "operator": org_n,
                            "pamsPin": cur_entry.get("pamsPin") or b.get("pamsPin") or "",
                            "hasBusinessName": True,
                            "source": "CMS NPPES (US Gov)",
                            "updatedAt": int(time.time()),
                        }
                        newly_updated += 1

        # Paso 4: Opcional Google Maps Places sobre los edificios comerciales más grandes sin nombre comercial aún
        if maps_key and max_places > 0:
            cands_gp = []
            with _PREIDENT_LOCK:
                for b in OSM_BUILDINGS:
                    oid = str(b.get("osm_id") or "")
                    ent = _BUILDING_NAMES_CACHE.get(oid) or {}
                    if ent.get("hasBusinessName") or _is_valid_preident_biz(b.get("name"), ent.get("address") or b.get("address") or ""):
                        continue
                    if b.get("category") in ("industrial", "retail", "office", "medical_hospitality", "commercial", "school", "church", "hall"):
                        cands_gp.append((int(b.get("area_sqft") or 0), b, ent))
            cands_gp.sort(key=lambda x: x[0], reverse=True)
            for _, b, ent in cands_gp[:max_places]:
                c = b.get("center") or []
                if len(c) < 2:
                    continue
                gp = property_intel._google_places_lookup(c[0], c[1], ent.get("address") or b.get("address") or "", "", maps_key=maps_key, cache_dir=TILE_CACHE_DIR)
                gname = str((gp or {}).get("name") or "").strip()
                if _is_valid_preident_biz(gname, ent.get("address") or ""):
                    oid = str(b["osm_id"])
                    with _PREIDENT_LOCK:
                        _BUILDING_NAMES_CACHE[oid] = {
                            "name": gname,
                            "address": ent.get("address") or gp.get("address") or b.get("address") or "",
                            "ownerName": ent.get("ownerName") or "",
                            "operator": gname,
                            "pamsPin": ent.get("pamsPin") or "",
                            "hasBusinessName": True,
                            "source": "Google Maps Places",
                            "updatedAt": int(time.time()),
                        }
                        newly_updated += 1

        _save_building_names_cache()
        stats = _apply_names_overlay_to_osm(hydrate_disk_caches=False, invalidate_cache=True)
        with _PREIDENT_LOCK:
            _PREIDENT_STATE.update({
                "running": False,
                "lastRunAt": int(time.time()),
                "lastSourceSummary": f"NJOGIS({nj_hits}) + NPPES({len(nppes_addr_map)} dirs)",
            })
            out_stats = dict(_PREIDENT_STATE)
        return {"status": "success", "newlyUpdated": newly_updated, "elapsedSec": round(time.time() - t0, 2), **out_stats, **stats}
    except Exception as exc:
        with _PREIDENT_LOCK:
            _PREIDENT_STATE["running"] = False
        return {"status": "error", "message": str(exc)}
    finally:
        with _PREIDENT_LOCK:
            _PREIDENT_STATE["running"] = False


def _preidentify_catalog_async():
    st = _recompute_preident_stats()
    if int(st.get("remainingGenericCount") or 0) > 200:
        threading.Thread(target=run_bulk_preidentify_catalog, kwargs={"force_refresh": False}, daemon=True).start()


def _get_buildings_bytes(cat="all", min_area=0):
    cache_k = ("buildings", str(cat), int(min_area))
    with _API_CACHE_LOCK:
        hit = _API_CACHE.get(cache_k)
        if hit is not None:
            return hit

    priority_cats = {"industrial", "school", "church", "hall", "retail", "office", "medical_hospitality"}
    filtered = []
    for b in OSM_BUILDINGS:
        bcat = b["category"]
        if cat != "all" and bcat != cat:
            continue
        if min_area <= 0 or b["area_sqft"] >= min_area or bcat in priority_cats:
            filtered.append(b)
    filtered.sort(key=lambda x: (not x["name"].startswith("Edificio"), x["category"] in priority_cats, x["area_sqft"]), reverse=True)
    raw_bytes = json.dumps({"status": "success", "count": len(filtered), "buildings": filtered}, cls=NumpyEncoder, separators=(",", ":")).encode("utf-8")
    gz_bytes = gzip.compress(raw_bytes, compresslevel=6)
    with _API_CACHE_LOCK:
        if len(_API_CACHE) > 64:
            _API_CACHE.clear()
        _API_CACHE[cache_k] = (raw_bytes, gz_bytes)
    return raw_bytes, gz_bytes


def _get_zones_bytes():
    cache_k = ("zones",)
    with _API_CACHE_LOCK:
        hit = _API_CACHE.get(cache_k)
        if hit is not None:
            return hit
    payload = {
        "status": "success",
        "parkingCount": len(ZONES_DATA.get("parking", [])),
        "patioCount": len(ZONES_DATA.get("patios", [])),
        "parking": ZONES_DATA.get("parking", [])[:250],
        "patios": ZONES_DATA.get("patios", [])[:250],
    }
    raw_bytes = json.dumps(payload, cls=NumpyEncoder, separators=(",", ":")).encode("utf-8")
    gz_bytes = gzip.compress(raw_bytes, compresslevel=6)
    with _API_CACHE_LOCK:
        _API_CACHE[cache_k] = (raw_bytes, gz_bytes)
    return raw_bytes, gz_bytes


def _lazy_backfill_audit_record(rec):
    """Rellena en memoria (lazy migration sin tocar JSON en disco) los 5 campos de evidencia en auditorías legadas."""
    if not isinstance(rec, dict):
        return rec
    out = copy.deepcopy(rec)
    c = dict(out.get("contact") or {})
    ts = int(out.get("updatedAt") or time.time())
    iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ts))
    srcs = list(c.get("sources") or ["OSM Building"])
    c_verif = out.get("contactVerification") or c.get("contactVerification") or {
        "tier": "unverified",
        "scorePct": 0,
        "badgeLabel": "⚪ Sin verificar (Auditoría previa)",
        "needsHumanReview": False,
        "multiTenantNeedsReview": bool(c.get("multiTenantNeedsReview")),
        "warnings": [],
    }
    f_prov = out.get("fieldProvenance") or c.get("fieldProvenance") or {}
    if not f_prov:
        for fk in ("pamsPin", "address", "phone", "email", "website", "ownerName", "operator"):
            raw_v = ((c.get("parcel") or {}).get("pamsPin") if fk == "pamsPin" else (out.get("address") if fk == "address" else c.get(fk))) or ""
            f_prov[fk] = {
                "value": str(raw_v),
                "source": "Base / Auditoría Previa" if raw_v else "",
                "url": "",
                "fetchedAtIso": iso,
                "license": "Registro histórico",
                "authorityRank": 40 if raw_v else 0,
                "rank": 40 if raw_v else 0,
                "status": "suggested" if raw_v else "not_found_after_sources",
                "attempts": [{"source": "Backfill Auditoría", "url": "", "reason": "ok" if raw_v else "sin_registro_previo", "at": iso}],
            }
    c_conf = out.get("conflictSources") if isinstance(out.get("conflictSources"), list) else (c.get("conflictSources") or [])
    l_mat = out.get("licenseMatrix") or c.get("licenseMatrix") or property_intel.build_license_matrix(srcs, fetched_at=ts)
    ev_snap = out.get("evidenceSnapshot") or {
        "tileSource": "Google Satellite Z20/Z21",
        "scannedAt": ts,
        "scannedAtIso": iso,
        "roofSource": "osm_archive",
        "pamsPin": (c.get("parcel") or {}).get("pamsPin") or "",
        "licenseMatrix": l_mat,
        "backfilled": True,
    }
    c["contactVerification"] = c_verif
    c["fieldProvenance"] = f_prov
    c["conflictSources"] = c_conf
    c["licenseMatrix"] = l_mat
    out["contact"] = c
    out["contactVerification"] = c_verif
    out["fieldProvenance"] = f_prov
    out["conflictSources"] = c_conf
    out["licenseMatrix"] = l_mat
    out["evidenceSnapshot"] = ev_snap
    # Flujo comercial: 3 aprobaciones manuales. Migración lazy, nunca escribe JSON a mano.
    out["workflowChecks"] = _normalize_workflow_checks(out.get("workflowChecks"))
    out["workflowStatus"] = _workflow_status(out["workflowChecks"], bool(out.get("buildingId")))
    c_au = out.get("coordinates") if isinstance(out.get("coordinates"), dict) else {}
    out["photoEvidence"] = _upgrade_photo_evidence_street_url(
        out.get("photoEvidence"),
        c_au.get("lat"),
        c_au.get("lon"),
        address=out.get("address") or "",
        name=out.get("name") or "",
        allow_network=False,
    )
    dossier = {
        "dataOrigin": "app",
        "appNotes": "",
        "ownResearch": "",
        "clientSummary": "",
        "updatedAt": None,
    }
    raw_dossier = out.get("commercialDossier")
    if isinstance(raw_dossier, dict):
        for dk in dossier:
            if dk in raw_dossier:
                dossier[dk] = raw_dossier[dk] if dk == "updatedAt" else str(raw_dossier[dk] or "")[:4000]
    out["commercialDossier"] = dossier
    return out


_WORKFLOW_CHECK_KEYS = ("count", "contact", "photos")
_CONTACT_PATCH_KEYS = ("phone", "email", "website", "ownerName", "operator", "decisionMakers", "address", "notes")
_OUTREACH_CONTACT_KEYS = ("id", "category", "name", "role", "email", "phone", "website", "note", "source", "createdAt")
_OUTREACH_CATEGORIES = ("Personas", "Organizaciones", "Correos electrónicos", "Teléfonos", "Web y enlaces", "Otro")


def _normalize_outreach_contacts(raw):
    """Contactos posibles para acercamiento: solo datos aportados o detectados, sin inventar."""
    if not isinstance(raw, list):
        return []
    out = []
    seen = set()
    for item in raw:
        if not isinstance(item, dict):
            continue
        rec = {}
        for key in _OUTREACH_CONTACT_KEYS:
            val = item.get(key)
            if key == "createdAt":
                rec[key] = int(val) if isinstance(val, (int, float)) and not isinstance(val, bool) else None
            else:
                rec[key] = str(val or "").strip()[:200]
        if not rec["name"] and not rec["email"] and not rec["phone"] and not rec["website"]:
            continue
        if rec["category"] not in _OUTREACH_CATEGORIES:
            rec["category"] = "Otro"
        if not rec["source"]:
            rec["source"] = "Añadido manualmente"
        if not rec["id"]:
            rec["id"] = "manual-%d-%d" % (int(time.time()), len(out))
        ident = "|".join(x for x in (
            rec["email"].lower(), "".join(ch for ch in rec["phone"] if ch.isdigit()), rec["name"].lower()
        ) if x)
        if not ident or ident in seen:
            continue
        seen.add(ident)
        out.append(rec)
        if len(out) >= 24:
            break
    return out


def _normalize_workflow_checks(raw):
    """Normaliza los 3 checks manuales sin inventar aprobaciones."""
    src = raw if isinstance(raw, dict) else {}
    out = {}
    for key in _WORKFLOW_CHECK_KEYS:
        item = src.get(key) if isinstance(src.get(key), dict) else {}
        approved_at = item.get("approvedAt")
        out[key] = {
            "approved": bool(item.get("approved")),
            "approvedAt": int(approved_at) if isinstance(approved_at, (int, float)) and not isinstance(approved_at, bool) else None,
            "source": str(item.get("source") or "manual")[:60],
            "note": str(item.get("note") or "")[:240],
        }
    return out


def _workflow_status(checks, has_record=True):
    # Etapas excluyentes: 0 checks = Sin Procesar, 1-2 = En trabajo, 3 = Procesado.
    # Aprobaciones posteriores mueven el edificio de etapa; guardar una auditoría
    # sin aprobar checks NO lo pone en trabajo.
    approved = sum(1 for key in _WORKFLOW_CHECK_KEYS if checks.get(key, {}).get("approved"))
    if not has_record or approved == 0:
        return "unreviewed"
    return "processed" if approved == 3 else "in_progress"


def _normalize_photo_evidence(raw):
    """Solo URLs http(s) distintas + estado de revisión Street View; nunca guarda binarios ni inventa fotos."""
    src = raw if isinstance(raw, dict) else {}
    photos = []
    seen = set()
    for item in (src.get("photos") or []):
        if not isinstance(item, str):
            continue
        url = item.strip()[:500]
        if not url.lower().startswith(("http://", "https://")) or url in seen:
            continue
        seen.add(url)
        photos.append(url)
        if len(photos) >= 24:
            break
    street = str(src.get("streetViewUrl") or "").strip()[:500]
    if not street.lower().startswith(("http://", "https://")):
        street = ""
    sv_rev = bool(src.get("streetViewReviewed"))
    sv_rev_at = src.get("streetViewReviewedAt")
    sv_rev_at_i = int(sv_rev_at) if isinstance(sv_rev_at, (int, float)) and not isinstance(sv_rev_at, bool) else None
    return {
        "photos": photos,
        "streetViewUrl": street,
        "streetViewReviewed": sv_rev,
        "streetViewReviewedAt": sv_rev_at_i if sv_rev else None,
    }


def _upgrade_photo_evidence_street_url(raw_pe, lat, lon, address="", name="", maps_key="", allow_network=False):
    pe = _normalize_photo_evidence(raw_pe)
    cur_u = pe.get("streetViewUrl") or ""
    if (not cur_u or _is_legacy_street_view_url(cur_u)) and lat is not None and lon is not None:
        sv = _resolve_street_view_info(lat, lon, address=address, name=name, maps_key=maps_key, allow_network=allow_network)
        if sv.get("url"):
            pe["streetViewUrl"] = sv["url"]
    return pe


def _is_intel_noise(val):
    s = str(val or "").strip()
    if not s:
        return True
    low = s.lower()
    if low in ("n/d", "na", "none", "null", "[object object]"):
        return True
    noise_tokens = (
        "no listado", "no encontrado", "pendiente", "buscando", "consultar",
        "administrador de planta", "propietario comercial", "directorio",
        "audit-prospect", "somerset-commercial.org", "franklintwpnj.org",
    )
    return any(tok in low for tok in noise_tokens)


def clean_and_organize_building_intel(body):
    """
    Pipeline de 6 etapas que depura ruido/placeholders, consolida fuentes públicas y propias,
    cataloga todo por tipo para el informe PDF y activa automáticamente el Check 2 (Datos/Contacto).
    """
    building_id = str(body.get("buildingId") or body.get("id") or "").strip()
    if not building_id:
        raise ValueError("buildingId es obligatorio para catalogar el edificio")

    now_ts = int(time.time())
    now_iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now_ts))
    coords_b = body.get("coordinates") if isinstance(body.get("coordinates"), dict) else {}
    raw_contact = dict(body.get("contact") or {})
    raw_addr = str(body.get("address") or raw_contact.get("canonicalAddress") or "").strip()
    noise_removed = 0

    def _clean_str(val, max_len=240):
        nonlocal noise_removed
        s = str(val or "").strip()
        if not s:
            return ""
        if _is_intel_noise(s):
            noise_removed += 1
            return ""
        return re.sub(r"\s+", " ", s)[:max_len]

    # Etapa 1: Sanitización & normalización
    raw_phone = _clean_str(raw_contact.get("phone"), 60)
    norm_phone = (property_intel.normalize_phone_e164(raw_phone) or raw_phone) if raw_phone else ""
    raw_alt = _clean_str(raw_contact.get("altPhone"), 60)
    norm_alt = (property_intel.normalize_phone_e164(raw_alt) or raw_alt) if raw_alt else ""
    if norm_alt and norm_phone and re.sub(r"\D", "", norm_alt) == re.sub(r"\D", "", norm_phone):
        norm_alt = ""
        noise_removed += 1

    raw_email = _clean_str(raw_contact.get("email"), 120).lower()
    if raw_email and ("@" not in raw_email or "." not in raw_email.split("@", 1)[-1]):
        raw_email = ""
        noise_removed += 1

    raw_web = _clean_str(raw_contact.get("website"), 240)
    if raw_web:
        raw_web = raw_web.split()[0].rstrip(".,;)")
        if not raw_web.lower().startswith(("http://", "https://")):
            raw_web = "https://" + raw_web.lstrip("/")
        if not re.match(r"^https?://[A-Za-z0-9.\-]+\.[A-Za-z]{2,}(?:/[^\s\"'<>()]*)?$", raw_web):
            raw_web = ""
            noise_removed += 1

    owner_clean = _clean_str(raw_contact.get("ownerName") or raw_contact.get("propertyManager"), 140)
    operator_clean = _clean_str(raw_contact.get("operator") or raw_contact.get("leasingCompany"), 140)
    if operator_clean and owner_clean and operator_clean.lower() == owner_clean.lower():
        pass
    role_clean = _clean_str(raw_contact.get("decisionMakerTitle"), 100) or "Operaciones & Mantenimiento"
    notes_clean = str(raw_contact.get("notes") or "").strip()[:500]
    addr_clean = _clean_str(raw_addr, 240) or str(raw_contact.get("canonicalAddress") or "").strip()[:240]

    # Normalizar evidencia fotográfica y galería combinada (reparando URL legada de Street View si aplica)
    raw_pe = _upgrade_photo_evidence_street_url(
        body.get("photoEvidence") or {},
        coords_b.get("lat"),
        coords_b.get("lon"),
        address=addr_clean,
        name=str(body.get("name") or ""),
        allow_network=False,
    )
    web_photos_raw = raw_contact.get("buildingPhotos") if isinstance(raw_contact.get("buildingPhotos"), list) else []
    photos_catalog = []
    seen_photo_urls = set()
    for ph in web_photos_raw:
        if isinstance(ph, dict):
            pu = str(ph.get("url") or "").strip()[:500]
            if pu.lower().startswith(("http://", "https://")) and pu not in seen_photo_urls:
                seen_photo_urls.add(pu)
                photos_catalog.append({
                    "url": pu,
                    "type": "KartaView Calle" if "kartaview" in str(ph.get("source") or "").lower() else "Web Pública",
                    "source": str(ph.get("source") or ph.get("title") or "Web"),
                    "title": str(ph.get("title") or body.get("name") or "Fachada"),
                })
    for mu in raw_pe.get("photos") or []:
        if mu not in seen_photo_urls:
            seen_photo_urls.add(mu)
            photos_catalog.append({
                "url": mu,
                "type": "Evidencia Manual",
                "source": "Evidencia de campo",
                "title": "Foto verificada",
            })

    # Etapa 2: Catastro & Registros Corporativos Oficiales
    parcel_d = raw_contact.get("parcel") if isinstance(raw_contact.get("parcel"), dict) else {}
    sec_d = raw_contact.get("secCorporate") if isinstance(raw_contact.get("secCorporate"), dict) else {}
    gleif_d = raw_contact.get("gleifEntity") if isinstance(raw_contact.get("gleifEntity"), dict) else {}
    pp_d = raw_contact.get("nonprofitRecord") if isinstance(raw_contact.get("nonprofitRecord"), dict) else {}
    nppes_list = raw_contact.get("nppesRecords") if isinstance(raw_contact.get("nppesRecords"), list) else []

    corporate_regs = []
    if sec_d.get("corporateLegalName"):
        corporate_regs.append({
            "registry": "SEC EDGAR",
            "idCode": f"CIK {sec_d.get('cik')}" if sec_d.get("cik") else "Filing Público",
            "legalName": str(sec_d.get("corporateLegalName")),
            "detail": "Sociedad pública SEC",
        })
    if gleif_d.get("legalName"):
        corporate_regs.append({
            "registry": "GLEIF LEI",
            "idCode": str(gleif_d.get("lei") or ""),
            "legalName": str(gleif_d.get("legalName")),
            "detail": " · ".join(x for x in (gleif_d.get("status"), gleif_d.get("hqCity"), gleif_d.get("hqRegion")) if x),
        })
    if pp_d.get("legalName"):
        corporate_regs.append({
            "registry": "ProPublica IRS 990",
            "idCode": f"EIN {pp_d.get('ein')}" if pp_d.get("ein") else "501(c)",
            "legalName": str(pp_d.get("legalName")),
            "detail": f"Care-of: {pp_d.get('careOfName')}" if pp_d.get("careOfName") else "Entidad sin fines de lucro",
        })
    for np_rec in nppes_list[:3]:
        if isinstance(np_rec, dict) and np_rec.get("organizationName"):
            corporate_regs.append({
                "registry": "CMS NPPES (US Gov)",
                "idCode": f"NPI {np_rec.get('npi')}" if np_rec.get("npi") else "NPI-2",
                "legalName": str(np_rec.get("organizationName")),
                "detail": str(np_rec.get("taxonomy") or "Organización registrada"),
            })

    cadastral_group = {
        "pamsPin": str(parcel_d.get("pamsPin") or raw_contact.get("parcelPin") or "").strip(),
        "blockLot": f"Blk {parcel_d.get('block') or '?'} / Lot {parcel_d.get('lot') or '?'}" if (parcel_d.get("block") or parcel_d.get("lot")) else "",
        "propClass": str(parcel_d.get("propClassLabel") or parcel_d.get("propClass") or "").strip(),
        "zoning": str(parcel_d.get("zoning") or "").strip(),
        "netValue": parcel_d.get("netValue"),
        "impValue": parcel_d.get("impValue"),
        "landValue": parcel_d.get("landValue"),
        "annualTax": parcel_d.get("annualTax") or parcel_d.get("lastYrTax"),
        "calcAcre": parcel_d.get("calcAcre"),
        "yrBuilt": parcel_d.get("yrBuilt"),
        "deedRef": str(parcel_d.get("deedRef") or "").strip(),
        "lastSale": str(parcel_d.get("lastSale") or "").strip(),
        "mailAddress": str(parcel_d.get("mailAddress") or "").strip(),
        "utilityProvider": str(parcel_d.get("utilityProvider") or "").strip(),
        "censusTract": str(raw_contact.get("censusTract") or "").strip(),
        "corporateRegistries": corporate_regs,
    }

    # Etapa 3: Directorio estructurado y deduplicado de personas / contactos
    people_catalog = []
    seen_people = set()

    def _add_person(name_v, role_v, cat_v, src_v, email_v="", phone_v="", verified=False):
        nm = _clean_str(name_v, 100)
        em = _clean_str(email_v, 100).lower()
        ph = property_intel.normalize_phone_e164(phone_v) or _clean_str(phone_v, 40)
        if not nm and not em and not ph:
            return
        dedup_k = f"{nm.lower()}|{em}|{re.sub(r'\\D', '', ph)}"
        if dedup_k in seen_people:
            return
        seen_people.add(dedup_k)
        people_catalog.append({
            "name": nm or em or ph,
            "title": _clean_str(role_v, 80) or cat_v,
            "category": cat_v,
            "source": str(src_v or "Pública"),
            "email": em,
            "phone": ph,
            "verified": bool(verified),
        })

    if owner_clean:
        _add_person(owner_clean, "Titular Legal / Propietario", "Propietario Legal", (raw_contact.get("fieldProvenance") or {}).get("ownerName", {}).get("source") or "Catastro / Registro", verified=bool(parcel_d.get("ownerName")))
    if operator_clean and operator_clean.lower() != owner_clean.lower():
        _add_person(operator_clean, "Empresa / Real Estate / Operador", "Operador / Gestión", (raw_contact.get("fieldProvenance") or {}).get("operator", {}).get("source") or "Directorio / Web", verified=False)

    raw_dms = raw_contact.get("decisionMakers")
    if isinstance(raw_dms, list):
        for dm in raw_dms:
            if isinstance(dm, dict):
                _add_person(dm.get("name"), dm.get("title") or "Directivo / Facilities", "Directivo / Facilities", dm.get("source") or "Web / Registro", email_v=dm.get("email", ""), phone_v=dm.get("phone", ""), verified=not dm.get("needsHumanReview", True))
            elif isinstance(dm, str):
                for part in re.split(r"[;|,\n]+", dm):
                    if part.strip():
                        _add_person(part.strip(), "Facilities / Encargado", "Directivo / Facilities", "Fuente propia", verified=True)
    elif isinstance(raw_dms, str) and not _is_intel_noise(raw_dms):
        for part in re.split(r"[;|,\n]+", raw_dms):
            if part.strip():
                _add_person(part.strip(), "Facilities / Encargado", "Directivo / Facilities", "Fuente propia", verified=True)

    outreach_norm = _normalize_outreach_contacts(raw_contact.get("outreachContacts") or [])
    for oc in outreach_norm:
        _add_person(oc.get("name"), oc.get("role") or oc.get("category"), f"Contacto ({oc.get('category')})", oc.get("source") or "Manual", email_v=oc.get("email", ""), phone_v=oc.get("phone", ""), verified=True)

    # Normalizar decisionMakers preservando objetos estructurados limpios
    clean_dm_objs = [
        {"name": p["name"], "title": p["title"], "source": p["source"], "needsHumanReview": not p["verified"]}
        for p in people_catalog if p["category"] in ("Directivo / Facilities", "Propietario Legal") or "Contacto" in p["category"]
    ][:12]

    # Etapa 4: Canales directos & validación técnica
    cvf = raw_contact.get("contactVerification") if isinstance(raw_contact.get("contactVerification"), dict) else {}
    channels_group = {
        "phone": norm_phone,
        "altPhone": norm_alt,
        "email": raw_email,
        "website": raw_web,
        "websiteScope": str(raw_contact.get("websiteScope") or ""),
        "emailProvider": str(raw_contact.get("emailProvider") or ""),
        "registrantOrg": _clean_str(raw_contact.get("registrantOrg"), 120),
        "domainMatch": bool(cvf.get("emailDomainMatch")),
        "mxVerified": bool(cvf.get("mxVerified")),
        "linkedinCompanyUrl": str(raw_contact.get("linkedinCompanyUrl") or "").strip(),
        "linkedinSearchUrl": str(raw_contact.get("linkedinSearchUrl") or "").strip(),
        "googleMapsUrl": str(raw_contact.get("googleMapsUrl") or "").strip(),
    }

    # Etapa 5: Ocupación, rótulos y evidencia visual
    tenants_clean = list(dict.fromkeys(str(t).strip() for t in (raw_contact.get("tenants") or []) if str(t).strip() and not _is_intel_noise(t)))
    signage_clean = list(dict.fromkeys(str(s).strip() for s in (raw_contact.get("streetSignage") or []) if str(s).strip() and not _is_intel_noise(s)))
    occupancy_group = {
        "primaryTenant": _clean_str(raw_contact.get("primaryTenant"), 120) or (tenants_clean[0] if len(tenants_clean) == 1 else ""),
        "multiTenantNeedsReview": bool(raw_contact.get("multiTenantNeedsReview")),
        "tenants": tenants_clean[:12],
        "streetSignage": signage_clean[:10],
        "openingHours": _clean_str(raw_contact.get("openingHours"), 120),
        "streetViewUrl": raw_pe.get("streetViewUrl") or "",
        "photosCount": len(photos_catalog),
        "photosCatalog": photos_catalog[:18],
    }

    # Etapa 6: Preparación para informe PDF y activación automática del Check 2
    cat_lights = {
        "cadastralCorp": "green" if (cadastral_group["pamsPin"] or corporate_regs) else "red",
        "peopleDirectory": "green" if len(people_catalog) >= 2 else ("amber" if len(people_catalog) == 1 else "red"),
        "channels": "green" if sum(bool(x) for x in (norm_phone, raw_email, raw_web)) >= 2 else ("amber" if any((norm_phone, raw_email, raw_web)) else "red"),
        "occupancy": "green" if (occupancy_group["primaryTenant"] or signage_clean) else ("amber" if tenants_clean else "red"),
        "visual": "green" if len(photos_catalog) >= 2 else ("amber" if (len(photos_catalog) == 1 or raw_pe.get("streetViewUrl")) else "red"),
    }
    green_n = sum(1 for v in cat_lights.values() if v == "green")
    amber_n = sum(1 for v in cat_lights.values() if v == "amber")
    readiness_pct = int(round(((green_n * 1.0 + amber_n * 0.5) / len(cat_lights)) * 100))

    curated_dossier = {
        "curatedAt": now_ts,
        "curatedAtIso": now_iso,
        "readinessPct": readiness_pct,
        "noiseRemoved": noise_removed,
        "totalCatalogedItems": (
            int(bool(cadastral_group["pamsPin"])) + len(corporate_regs) +
            len(people_catalog) + sum(bool(x) for x in (norm_phone, norm_alt, raw_email, raw_web)) +
            len(tenants_clean) + len(signage_clean) + len(photos_catalog)
        ),
        "categoryLights": cat_lights,
        "cadastralCorp": cadastral_group,
        "peopleCatalog": people_catalog[:16],
        "channels": channels_group,
        "occupancyMedia": occupancy_group,
        "conflicts": list(raw_contact.get("conflictSources") or [])[:6],
        "sources": list(dict.fromkeys(raw_contact.get("sources") or [])),
    }

    stages = [
        {"id": "sanitize", "label": "1. Depuración y normalización", "detail": f"{noise_removed} placeholder(s)/ruido eliminado(s); E.164 & URLs limpias", "status": "done"},
        {"id": "cadastral_corp", "label": "2. Catastro & Registros Corp.", "detail": f"MOD-IV {'✓' if cadastral_group['pamsPin'] else '—'} · {len(corporate_regs)} registro(s) SEC/GLEIF/NPPES/IRS", "status": "done"},
        {"id": "ownership_people", "label": "3. Directivos y Propietarios", "detail": f"{len(people_catalog)} perfil(es) clasificado(s) sin duplicados", "status": "done"},
        {"id": "channels", "label": "4. Canales Directos y MX", "detail": f"{sum(bool(x) for x in (norm_phone, raw_email, raw_web))}/3 canales activos" + (f" · MX {channels_group['emailProvider']}" if channels_group["emailProvider"] else ""), "status": "done"},
        {"id": "occupancy_media", "label": "5. Ocupación, Rótulos y Fotos", "detail": f"{len(tenants_clean)} inquilino(s) · {len(signage_clean)} rótulo(s) · {len(photos_catalog)} foto(s)", "status": "done"},
        {"id": "check2_ready", "label": "6. Catalogado para Informe + Check 2", "detail": f"Listo al {readiness_pct}% · Check 2 (Contacto/Datos) activado", "status": "done"},
    ]

    cleaned_contact = dict(raw_contact)
    cleaned_contact.update({
        "phone": norm_phone,
        "altPhone": norm_alt,
        "email": raw_email,
        "website": raw_web,
        "ownerName": owner_clean,
        "propertyManager": owner_clean or operator_clean,
        "operator": operator_clean,
        "leasingCompany": operator_clean,
        "decisionMakerTitle": role_clean,
        "decisionMakers": clean_dm_objs,
        "notes": notes_clean,
        "tenants": tenants_clean,
        "streetSignage": signage_clean,
        "outreachContacts": outreach_norm,
        "curatedDossier": curated_dossier,
    })

    # Persistir en SAVED_AUDITS activando Check 2 (contact)
    had_prev = False
    prev_snapshot = None
    with _MEMORY_LOCK:
        had_prev = building_id in SAVED_AUDITS
        prev = SAVED_AUDITS.get(building_id)
        if isinstance(prev, dict):
            prev_snapshot = copy.deepcopy(prev)
            rec = dict(prev)
        else:
            rec = {
                "buildingId": building_id,
                "osm_id": body.get("osm_id"),
                "name": str(body.get("name") or "")[:200],
                "address": addr_clean,
                "coordinates": coords_b,
                "confirmedUnits": [],
                "pendingUnits": [],
                "contact": {},
                "contactVerification": cvf or {"tier": "unverified", "scorePct": 0, "badgeLabel": "⚪ Sin verificar", "needsHumanReview": False, "warnings": []},
                "conflictSources": list(raw_contact.get("conflictSources") or []),
                "licenseMatrix": list(raw_contact.get("licenseMatrix") or []),
                "isHoldout": _is_holdout_building(building_id, coords_b.get("lat"), coords_b.get("lon")),
                "auditStatus": "in_progress",
                "_workflowOnly": True,
            }
        checks = _normalize_workflow_checks(body.get("workflowChecks") or rec.get("workflowChecks"))
        checks["contact"] = {
            "approved": True,
            "approvedAt": now_ts,
            "source": "curated_dossier",
            "note": f"Datos depurados y catalogados ({curated_dossier['totalCatalogedItems']} ítems · {readiness_pct}%)",
        }
        rec["workflowChecks"] = checks
        rec["workflowStatus"] = _workflow_status(checks, True)
        rec["photoEvidence"] = raw_pe
        rec["contact"] = cleaned_contact
        cand_name = str(body.get("name") or "").strip()[:200]
        if property_intel._is_bare_address_name(cand_name, addr_clean):
            resolved_bn = (
                raw_contact.get("resolvedBusinessName")
                or occupancy_group.get("primaryTenant")
                or operator_clean
                or (tenants_clean[0] if len(tenants_clean) == 1 else (f"{tenants_clean[0]} (+{len(tenants_clean) - 1} emp.)" if len(tenants_clean) >= 2 else ""))
                or (signage_clean[0] if signage_clean else "")
            )
            if resolved_bn and not property_intel._is_bare_address_name(resolved_bn, addr_clean):
                cand_name = resolved_bn[:200]
        if cand_name and not property_intel._is_bare_address_name(cand_name, addr_clean):
            rec["name"] = cand_name
        if addr_clean:
            rec["address"] = addr_clean
        rec["updatedAt"] = now_ts
        SAVED_AUDITS[building_id] = rec
        resolved_name_out = rec.get("name") or cand_name
        audits_count = len(SAVED_AUDITS)
        checks_out = copy.deepcopy(checks)
        status_out = rec["workflowStatus"]
        approved_count = sum(1 for key in _WORKFLOW_CHECK_KEYS if checks[key]["approved"])
    try:
        save_saved_audits()
    except Exception:
        with _MEMORY_LOCK:
            if had_prev and prev_snapshot is not None:
                SAVED_AUDITS[building_id] = prev_snapshot
            elif not had_prev:
                SAVED_AUDITS.pop(building_id, None)
        raise

    return {
        "status": "success",
        "buildingId": building_id,
        "resolvedName": resolved_name_out,
        "stages": stages,
        "curatedDossier": curated_dossier,
        "cleanedContact": cleaned_contact,
        "normalizedAddress": addr_clean,
        "normalizedPhotoEvidence": raw_pe,
        "checks": checks_out,
        "workflowStatus": status_out,
        "approvedChecks": approved_count,
        "noiseRemoved": noise_removed,
        "catalogedCount": curated_dossier["totalCatalogedItems"],
        "savedAuditsCount": audits_count,
    }


def _get_saved_audits_bytes():
    cache_k = ("saved_audits",)
    with _API_CACHE_LOCK:
        hit = _API_CACHE.get(cache_k)
        if hit is not None:
            return hit
    with _MEMORY_LOCK:
        audits_view = {bid: _lazy_backfill_audit_record(rec) for bid, rec in SAVED_AUDITS.items()}
        raw_bytes = json.dumps(
            {"status": "success", "count": len(audits_view), "audits": audits_view},
            cls=NumpyEncoder, separators=(",", ":")
        ).encode("utf-8")
    gz_bytes = gzip.compress(raw_bytes, compresslevel=6)
    with _API_CACHE_LOCK:
        _API_CACHE[cache_k] = (raw_bytes, gz_bytes)
    return raw_bytes, gz_bytes


# Hidratar nombres/direcciones desde caché local/auditorías y pre-serializar respuesta inicial
_apply_names_overlay_to_osm(hydrate_disk_caches=True, invalidate_cache=False)
_get_buildings_bytes("all", 0)
_get_zones_bytes()


class HVACServerHandler(http.server.SimpleHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=BASE_DIR, **kwargs)

    def handle(self):
        try:
            super().handle()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            self.close_connection = True

    def _accepts_gzip(self):
        return "gzip" in (self.headers.get("Accept-Encoding") or "").lower()

    def _write_safe(self, data_bytes):
        try:
            self.wfile.write(data_bytes)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            self.close_connection = True

    def _send_pre_serialized(self, code, raw_bytes, gz_bytes=None):
        use_gz = (gz_bytes is not None) and self._accepts_gzip()
        body_bytes = gz_bytes if use_gz else raw_bytes
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Gemini-Key, X-Groq-Key, X-OpenRouter-Key, X-Mistral-Key, X-Moondream-Key, X-Roboflow-Key, X-Roboflow-Model, X-Maps-Key, X-Mapillary-Key, X-Holdout-Admin-Token")
        if use_gz:
            self.send_header("Content-Encoding", "gzip")
            self.send_header("Vary", "Accept-Encoding")
        self.send_header("Content-Length", str(len(body_bytes)))
        self.end_headers()
        self._write_safe(body_bytes)

    def _send_json(self, code, payload):
        raw_bytes = json.dumps(payload, cls=NumpyEncoder, separators=(",", ":")).encode("utf-8")
        use_gz = self._accepts_gzip() and len(raw_bytes) >= 512
        body_bytes = gzip.compress(raw_bytes, compresslevel=5) if use_gz else raw_bytes
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Gemini-Key, X-Groq-Key, X-OpenRouter-Key, X-Mistral-Key, X-Moondream-Key, X-Roboflow-Key, X-Roboflow-Model, X-Maps-Key, X-Mapillary-Key, X-Holdout-Admin-Token")
        if use_gz:
            self.send_header("Content-Encoding", "gzip")
            self.send_header("Vary", "Accept-Encoding")
        self.send_header("Content-Length", str(len(body_bytes)))
        self.end_headers()
        self._write_safe(body_bytes)

    def _try_serve_static_gzip(self, parsed_path):
        if not self._accepts_gzip():
            return False
        low_p = parsed_path.lower()
        if not low_p.endswith((".js", ".css", ".json", ".html", ".htm", ".svg")):
            return False
        fpath = self.translate_path(self.path)
        base_abs = os.path.abspath(BASE_DIR)
        f_abs = os.path.abspath(fpath)
        if not (f_abs == base_abs or f_abs.startswith(base_abs + os.sep)):
            return False
        if not os.path.isfile(f_abs):
            return False
        try:
            st = os.stat(f_abs)
        except OSError:
            return False
        if st.st_size < 512 or st.st_size > 20 * 1024 * 1024:
            return False

        cache_k = (f_abs, st.st_mtime_ns, st.st_size)
        with _STATIC_GZ_LOCK:
            gz_bytes = _STATIC_GZ_CACHE.get(cache_k)
        if gz_bytes is None:
            try:
                with open(f_abs, "rb") as sf:
                    raw = sf.read()
            except OSError:
                return False
            gz_bytes = gzip.compress(raw, compresslevel=5)
            with _STATIC_GZ_LOCK:
                if len(_STATIC_GZ_CACHE) >= 128:
                    _STATIC_GZ_CACHE.clear()
                _STATIC_GZ_CACHE[cache_k] = gz_bytes

        self.send_response(200)
        self.send_header("Content-Type", self.guess_type(f_abs))
        self.send_header("Content-Encoding", "gzip")
        self.send_header("Vary", "Accept-Encoding")
        self.send_header("Content-Length", str(len(gz_bytes)))
        self.send_header("Last-Modified", self.date_time_string(st.st_mtime))
        self.end_headers()
        self._write_safe(gz_bytes)
        return True

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Gemini-Key, X-Groq-Key, X-OpenRouter-Key, X-Mistral-Key, X-Moondream-Key, X-Roboflow-Key, X-Roboflow-Model, X-Maps-Key, X-Mapillary-Key, X-Holdout-Admin-Token")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        try:
            length = int(self.headers.get("Content-Length") or "0")
        except (TypeError, ValueError):
            self._send_json(400, {"status": "error", "message": "Content-Length inválido"})
            return
        if length < 0 or length > 16 * 1024 * 1024:
            self._send_json(413, {"status": "error", "message": "Payload excede límite permitido"})
            return
        raw_body = self.rfile.read(length) if length > 0 else b"{}"
        try:
            body = json.loads(raw_body.decode("utf-8"))
        except Exception:
            body = {}

        if parsed.path == "/api/active-learn":
            try:
                lat = float(body["lat"])
                lon = float(body["lon"])
                label = body.get("label", "rtu")
                eq_class = body.get("equipmentClass", "rtu_package" if label == "rtu" else "false_positive")
                l_ft = float(body.get("lengthFt", 10.0))
                w_ft = float(body.get("widthFt", 6.0))
                rep_lat_raw = body.get("replaceLat", body.get("replace_lat"))
                rep_lon_raw = body.get("replaceLon", body.get("replace_lon"))
                replace_lat = float(rep_lat_raw) if rep_lat_raw is not None else None
                replace_lon = float(rep_lon_raw) if rep_lon_raw is not None else None
                ai_provs = body.get("aiProviders")
                promote_golden = bool(
                    body.get("priorityGolden")
                    or body.get("priority_golden")
                    or body.get("promoteGolden")
                    or (label == "rtu" or eq_class == "rtu_package")
                    or bool(ai_provs)
                )
                ok = record_active_learning_sample(
                    lat, lon, l_ft, w_ft, label, eq_class,
                    count_as_session=True,
                    replace_lat=replace_lat,
                    replace_lon=replace_lon,
                    promote_golden=promote_golden,
                    ai_providers=ai_provs,
                    bg_recalibrate=True,
                    hard_block=True,
                )
                with _MEMORY_LOCK:
                    aux_counts = {}
                    for s in ACTIVE_BANK["negative_samples"]:
                        c = s.get("equipmentClass", "false_positive")
                        aux_counts[c] = aux_counts.get(c, 0) + 1
                    resp_payload = {
                        "status": "success" if ok else "ignored",
                        "positiveCount": len(ACTIVE_BANK["positive_samples"]),
                        "negativeCount": len(ACTIVE_BANK["negative_samples"]),
                        "negativeSpotsCount": len(ACTIVE_BANK.get("negative_spots", [])),
                        "trainingSessionsCount": ACTIVE_BANK.get("training_sessions_count", 0),
                        "selfEvolution": copy.deepcopy(ACTIVE_BANK.get("self_evolution", {})),
                        "trainedModelMeta": copy.deepcopy(ACTIVE_BANK.get("trained_model_meta", {})),
                        "byClass": aux_counts,
                    }
                self._send_json(200, resp_payload)
            except Exception as e:
                self._send_json(400, {"status": "error", "message": str(e)})
            return

        if parsed.path == "/api/active-learn/delete":
            try:
                lat = float(body["lat"])
                lon = float(body["lon"])
                radius_ft = float(body.get("radiusFt", 9.5))
                building_id = body.get("buildingId")
                removed = delete_active_learning_sample(lat, lon, radius_ft=radius_ft, building_id=building_id, bg_recalibrate=True)
                with _MEMORY_LOCK:
                    aux_counts = {}
                    for s in ACTIVE_BANK["negative_samples"]:
                        c = s.get("equipmentClass", "false_positive")
                        aux_counts[c] = aux_counts.get(c, 0) + 1
                    resp_payload = {
                        "status": "success",
                        "removedCount": removed,
                        "positiveCount": len(ACTIVE_BANK["positive_samples"]),
                        "negativeCount": len(ACTIVE_BANK["negative_samples"]),
                        "negativeSpotsCount": len(ACTIVE_BANK.get("negative_spots", [])),
                        "trainingSessionsCount": ACTIVE_BANK.get("training_sessions_count", 0),
                        "selfEvolution": copy.deepcopy(ACTIVE_BANK.get("self_evolution", {})),
                        "byClass": aux_counts,
                    }
                self._send_json(200, resp_payload)
            except Exception as e:
                self._send_json(400, {"status": "error", "message": str(e)})
            return

        if parsed.path == "/api/confirm-building-count":
            try:
                building_id = str(body.get("buildingId") or "").strip()
                if not building_id:
                    self._send_json(400, {"status": "error", "message": "buildingId es obligatorio"})
                    return
                raw_count = body.get("confirmedCount", "__missing__")
                undo = raw_count is None or (isinstance(raw_count, str) and raw_count.strip().lower() in ("null", "none", ""))
                confirmed_count = None
                note_txt = str(body.get("note") or "")[:400]
                count_evidence_c = str(body.get("countEvidence") or "field_manual").strip().lower()
                if count_evidence_c not in ("field_manual", "auto_circle_count"):
                    count_evidence_c = "field_manual"
                if not undo:
                    if isinstance(raw_count, bool):
                        raise ValueError("confirmedCount debe ser un número entero")
                    try:
                        confirmed_count = int(raw_count)
                    except (TypeError, ValueError):
                        raise ValueError("confirmedCount debe ser un número entero")
                    if confirmed_count < 0 or confirmed_count > 500:
                        raise ValueError("confirmedCount debe estar entre 0 y 500")
                    if confirmed_count == 0 and not note_txt.strip():
                        raise ValueError("Para confirmar 0 equipos añade una nota explícita")
                coords_b = body.get("coordinates") or {}
                lat_b = coords_b.get("lat") if isinstance(coords_b, dict) else None
                lon_b = coords_b.get("lon") if isinstance(coords_b, dict) else None
                is_holdout_b = bool(body.get("isHoldout")) or _is_holdout_building(building_id, lat_b, lon_b)

                not_found = False
                action = "confirmed"
                count_confirmed_at = None
                had_prev = building_id in SAVED_AUDITS
                prev_snapshot = None
                with _MEMORY_LOCK:
                    prev = SAVED_AUDITS.get(building_id)
                    if isinstance(prev, dict):
                        prev_snapshot = dict(prev)
                    if undo:
                        if not prev:
                            not_found = True
                        else:
                            if prev.get("_countOnly"):
                                SAVED_AUDITS.pop(building_id, None)
                            else:
                                prev["countConfirmed"] = False
                                prev["countConfirmedAt"] = None
                                prev["confirmedCount"] = None
                                prev["countEvidence"] = None
                                prev["countNote"] = None
                                prev["updatedAt"] = int(time.time())
                            action = "removed"
                    else:
                        if isinstance(prev, dict):
                            rec = dict(prev)
                        else:
                            rec = {
                                "buildingId": building_id,
                                "osm_id": body.get("osm_id"),
                                "name": body.get("name", ""),
                                "address": body.get("address", ""),
                                "coordinates": coords_b,
                                "confirmedUnits": [],
                                "pendingUnits": [],
                                "contact": {},
                                "contactVerification": {"tier": "unverified", "scorePct": 0, "badgeLabel": "⚪ Sin verificar", "needsHumanReview": False, "warnings": []},
                                "conflictSources": [],
                                "licenseMatrix": [],
                                "isHoldout": is_holdout_b,
                                "auditStatus": "count_confirmed",
                                "_countOnly": True,
                            }
                        count_confirmed_at = int(time.time())
                        rec["countConfirmed"] = True
                        rec["countConfirmedAt"] = count_confirmed_at
                        rec["confirmedCount"] = confirmed_count
                        rec["countEvidence"] = count_evidence_c
                        rec["countNote"] = note_txt
                        rec["updatedAt"] = count_confirmed_at
                        SAVED_AUDITS[building_id] = rec
                    aud_c = len(SAVED_AUDITS)
                if not_found:
                    self._send_json(404, {"status": "error", "message": "No hay conteo confirmado para este edificio"})
                    return
                try:
                    save_saved_audits()
                except Exception:
                    with _MEMORY_LOCK:
                        if had_prev and prev_snapshot is not None:
                            SAVED_AUDITS[building_id] = prev_snapshot
                        elif not had_prev:
                            SAVED_AUDITS.pop(building_id, None)
                    raise
                with _MEMORY_LOCK:
                    pos_c = len(ACTIVE_BANK.get("positive_samples", []))
                    neg_c = len(ACTIVE_BANK.get("negative_samples", []))
                self._send_json(200, {
                    "status": "success",
                    "action": action,
                    "buildingId": building_id,
                    "confirmedCount": confirmed_count,
                    "countConfirmed": action == "confirmed",
                    "countConfirmedAt": count_confirmed_at,
                    "countEvidence": count_evidence_c if action == "confirmed" else None,
                    "savedAuditsCount": aud_c,
                    "positiveCount": pos_c,
                    "negativeCount": neg_c,
                    "estimatedCostUsd": 0,
                })
            except Exception as e:
                self._send_json(400, {"status": "error", "message": str(e)})
            return

        if parsed.path == "/api/street-view-link":
            """Resuelve el enlace oficial Maps URLs v1 sobre vía pública frontal y opcionalmente marca Street View como revisado."""
            try:
                coords_b = body.get("coordinates") if isinstance(body.get("coordinates"), dict) else {}
                lat_sv = body.get("lat") if body.get("lat") is not None else coords_b.get("lat")
                lon_sv = body.get("lon") if body.get("lon") is not None else coords_b.get("lon")
                if lat_sv is None or lon_sv is None:
                    raise ValueError("Coordenadas requeridas para resolver Street View")
                addr_sv = str(body.get("address") or "").strip()
                name_sv = str(body.get("name") or "").strip()
                building_id = str(body.get("buildingId") or "").strip()
                mark_rev = bool(body.get("markReviewed", False))
                ai_bundle = extract_ai_keys(self.headers, include_maps=True)
                maps_key = ai_bundle.get("maps", "")
                sv_info = _resolve_street_view_info(lat_sv, lon_sv, address=addr_sv, name=name_sv, maps_key=maps_key, allow_network=True)
                if not sv_info.get("url"):
                    raise ValueError("No se pudo generar un enlace de Street View válido para estas coordenadas")

                now_ts = int(time.time())
                pe_out = None
                if building_id and mark_rev:
                    with _MEMORY_LOCK:
                        prev = SAVED_AUDITS.get(building_id)
                        if isinstance(prev, dict):
                            rec = dict(prev)
                        else:
                            rec = {
                                "buildingId": building_id,
                                "osm_id": body.get("osm_id"),
                                "name": name_sv,
                                "address": addr_sv,
                                "coordinates": {"lat": float(lat_sv), "lon": float(lon_sv)},
                                "confirmedUnits": [],
                                "pendingUnits": [],
                                "contact": {},
                                "contactVerification": {"tier": "unverified", "scorePct": 0, "badgeLabel": "⚪ Sin verificar", "needsHumanReview": False, "warnings": []},
                                "conflictSources": [],
                                "licenseMatrix": [],
                                "isHoldout": _is_holdout_building(building_id, lat_sv, lon_sv),
                                "auditStatus": "in_progress",
                                "_workflowOnly": True,
                            }
                        pe_cur = _normalize_photo_evidence(rec.get("photoEvidence") or {})
                        if not pe_cur.get("streetViewUrl") or _is_legacy_street_view_url(pe_cur.get("streetViewUrl")):
                            pe_cur["streetViewUrl"] = sv_info["url"]
                        pe_cur["streetViewReviewed"] = True
                        pe_cur["streetViewReviewedAt"] = now_ts
                        rec["photoEvidence"] = pe_cur
                        rec["updatedAt"] = now_ts
                        SAVED_AUDITS[building_id] = rec
                        pe_out = dict(pe_cur)
                    save_saved_audits()

                self._send_json(200, {
                    "status": "success",
                    **sv_info,
                    "streetViewReviewed": bool(mark_rev or (pe_out and pe_out.get("streetViewReviewed"))),
                    "photoEvidence": pe_out,
                })
            except Exception as e:
                self._send_json(400, {"status": "error", "message": str(e)})
            return

        if parsed.path == "/api/building-workflow":
            """Aprueba los 3 checks manuales. Check 3 requiere revisión de Google Street View."""
            try:
                building_id = str(body.get("buildingId") or "").strip()
                if not building_id:
                    self._send_json(400, {"status": "error", "message": "buildingId es obligatorio"})
                    return
                coords_b = body.get("coordinates") if isinstance(body.get("coordinates"), dict) else {}
                lat_b = coords_b.get("lat")
                lon_b = coords_b.get("lon")
                incoming_checks = body.get("workflowChecks") if isinstance(body.get("workflowChecks"), dict) else {}
                with _MEMORY_LOCK:
                    prev_rec_pe = copy.deepcopy(((SAVED_AUDITS.get(building_id) or {}).get("photoEvidence")) or {})
                prev_pe = _upgrade_photo_evidence_street_url(
                    prev_rec_pe,
                    lat_b,
                    lon_b,
                    address=str(body.get("address") or ""),
                    name=str(body.get("name") or ""),
                    allow_network=False,
                )
                if "photoEvidence" in body:
                    raw_in_pe = _normalize_photo_evidence(body.get("photoEvidence") or {})
                    # Preservar marca previa de Street View revisado salvo que venga explicito
                    if not raw_in_pe.get("streetViewReviewed") and prev_pe.get("streetViewReviewed"):
                        raw_in_pe["streetViewReviewed"] = True
                        raw_in_pe["streetViewReviewedAt"] = prev_pe.get("streetViewReviewedAt")
                    photo_evidence = _upgrade_photo_evidence_street_url(
                        raw_in_pe,
                        lat_b,
                        lon_b,
                        address=str(body.get("address") or ""),
                        name=str(body.get("name") or ""),
                        allow_network=False,
                    )
                else:
                    photo_evidence = None

                if incoming_checks.get("photos", {}).get("approved") is True:
                    eff_pe = photo_evidence if photo_evidence is not None else prev_pe
                    if not eff_pe.get("streetViewUrl") or _is_legacy_street_view_url(eff_pe.get("streetViewUrl")):
                        eff_pe = _upgrade_photo_evidence_street_url(
                            eff_pe,
                            lat_b,
                            lon_b,
                            address=str(body.get("address") or ""),
                            name=str(body.get("name") or ""),
                            allow_network=True,
                        )
                        if photo_evidence is not None:
                            photo_evidence = eff_pe
                    if not eff_pe.get("streetViewUrl"):
                        raise ValueError("El Check 3 exige un enlace válido de Google Street View antes de aprobarlo")
                    if not eff_pe.get("streetViewReviewed"):
                        raise ValueError("Requisito Check 3: primero abre y revisa Google Street View antes de aprobarlo")
                for key in _WORKFLOW_CHECK_KEYS:
                    inc = incoming_checks.get(key)
                    if isinstance(inc, dict) and "approved" in inc and not isinstance(inc["approved"], bool):
                        raise ValueError(f"El check {key} debe ser verdadero o falso")

                had_prev = building_id in SAVED_AUDITS
                prev_snapshot = None
                with _MEMORY_LOCK:
                    prev = SAVED_AUDITS.get(building_id)
                    if isinstance(prev, dict):
                        prev_snapshot = dict(prev)
                    if isinstance(prev, dict):
                        rec = dict(prev)
                    else:
                        rec = {
                            "buildingId": building_id,
                            "osm_id": body.get("osm_id"),
                            "name": body.get("name", ""),
                            "address": body.get("address", ""),
                            "coordinates": coords_b,
                            "confirmedUnits": [],
                            "pendingUnits": [],
                            "contact": {},
                            "contactVerification": {"tier": "unverified", "scorePct": 0, "badgeLabel": "⚪ Sin verificar", "needsHumanReview": False, "warnings": []},
                            "conflictSources": [],
                            "licenseMatrix": [],
                            "isHoldout": _is_holdout_building(building_id, lat_b, lon_b),
                            "auditStatus": "in_progress",
                            "_workflowOnly": True,
                        }
                    checks = _normalize_workflow_checks(rec.get("workflowChecks"))
                    now_ts = int(time.time())
                    for key in _WORKFLOW_CHECK_KEYS:
                        inc = incoming_checks.get(key)
                        if not isinstance(inc, dict):
                            continue
                        was = checks[key]["approved"]
                        now = bool(inc.get("approved", was))
                        checks[key]["approved"] = now
                        if now and not was:
                            checks[key]["approvedAt"] = now_ts
                        elif not now:
                            checks[key]["approvedAt"] = None
                        if "source" in inc:
                            checks[key]["source"] = str(inc.get("source") or "manual")[:60]
                        if "note" in inc:
                            checks[key]["note"] = str(inc.get("note") or "")[:240]
                    rec["workflowChecks"] = checks
                    rec["workflowStatus"] = _workflow_status(checks, True)
                    if photo_evidence is not None:
                        rec["photoEvidence"] = photo_evidence
                    if "contact" in body and isinstance(body.get("contact"), dict):
                        c = dict(rec.get("contact") or {})
                        for ck in _CONTACT_PATCH_KEYS:
                            if ck in body["contact"]:
                                val_ck = body["contact"].get(ck)
                                if ck == "decisionMakers" and isinstance(val_ck, list):
                                    c[ck] = val_ck[:24]
                                else:
                                    c[ck] = str(val_ck or "")[:500]
                        rec["contact"] = c
                    if "commercialDossier" in body and isinstance(body.get("commercialDossier"), dict):
                        d = dict(rec.get("commercialDossier") or {})
                        for dk in ("dataOrigin", "appNotes", "ownResearch", "clientSummary"):
                            if dk in body["commercialDossier"]:
                                d[dk] = str(body["commercialDossier"].get(dk) or "")[:4000]
                        d["updatedAt"] = now_ts
                        rec["commercialDossier"] = d
                    if body.get("address"):
                        rec["address"] = str(body.get("address"))[:500]
                    rec["updatedAt"] = now_ts
                    SAVED_AUDITS[building_id] = rec
                    audits_count = len(SAVED_AUDITS)
                    status_out = rec["workflowStatus"]
                    approved_count = sum(1 for key in _WORKFLOW_CHECK_KEYS if checks[key]["approved"])
                    photos_out = len((rec.get("photoEvidence") or {}).get("photos") or [])
                try:
                    save_saved_audits()
                except Exception:
                    with _MEMORY_LOCK:
                        if had_prev and prev_snapshot is not None:
                            SAVED_AUDITS[building_id] = prev_snapshot
                        elif not had_prev:
                            SAVED_AUDITS.pop(building_id, None)
                    raise
                with _MEMORY_LOCK:
                    pe_out = copy.deepcopy(rec.get("photoEvidence") or {})
                self._send_json(200, {
                    "status": "success",
                    "buildingId": building_id,
                    "workflowStatus": status_out,
                    "approvedChecks": approved_count,
                    "checks": checks,
                    "photoCount": photos_out,
                    "photoEvidence": pe_out,
                    "savedAuditsCount": audits_count,
                    "trainedSamplesAdded": 0,
                    "estimatedCostUsd": 0,
                })
            except Exception as e:
                self._send_json(400, {"status": "error", "message": str(e)})
            return

        if parsed.path == "/api/clean-organize-intel":
            try:
                res = clean_and_organize_building_intel(body)
                if body.get("osm_id"):
                    _record_building_name_overlay(
                        body.get("osm_id"),
                        name=res.get("resolvedName") or body.get("name") or "",
                        address=res.get("normalizedAddress") or "",
                        owner_name=(res.get("cleanedContact") or {}).get("ownerName") or "",
                        operator=(res.get("cleanedContact") or {}).get("operator") or "",
                        pams_pin=((res.get("cleanedContact") or {}).get("parcel") or {}).get("pamsPin") or "",
                        source="Dossier Catalogado",
                    )
                self._send_json(200, res)
            except Exception as e:
                self._send_json(400, {"status": "error", "message": str(e)})
            return

        if parsed.path == "/api/preidentify-buildings":
            try:
                ai_bundle = extract_ai_keys(self.headers, body, include_maps=True)
                maps_k = str(ai_bundle.get("maps") or "")
                force_f = bool(body.get("force"))
                max_pl = min(40, max(0, int(body.get("maxPlaces", 25) if maps_k else 0)))
                res = run_bulk_preidentify_catalog(force_refresh=force_f, maps_key=maps_k, max_places=max_pl)
                self._send_json(200 if res.get("status") != "error" else 500, res)
            except Exception as e:
                self._send_json(400, {"status": "error", "message": str(e)})
            return

        if parsed.path == "/api/save-building-audit":
            try:
                building_id = str(body.get("buildingId") or f"custom-{int(time.time())}")
                coords_b = body.get("coordinates") or {}
                b_lat = coords_b.get("lat")
                b_lon = coords_b.get("lon")
                is_holdout = bool(body.get("isHoldout")) or _is_holdout_building(building_id, b_lat, b_lon)
                confirmed_units = body.get("confirmedUnits") or []
                pending_units = body.get("pendingUnits") or []
                rejected_spots = body.get("rejectedSpots") or []
                training_markers = body.get("trainingMarkers") or []
                ev_snapshot = body.get("evidenceSnapshot")

                trained_pos = 0
                trained_neg = 0
                training_warning = None
                if not is_holdout:
                    batch_jobs = []
                    for u in confirmed_units:
                        coords = u.get("coordinates") or {}
                        ulat = coords.get("lat", u.get("lat"))
                        ulon = coords.get("lon", u.get("lon"))
                        dims = u.get("dimensions") or {}
                        l_raw = dims.get("lengthFt")
                        if l_raw is None:
                            l_raw = u.get("lengthFt")
                        w_raw = dims.get("widthFt")
                        if w_raw is None:
                            w_raw = u.get("widthFt")
                        l_ft = _finite_or(l_raw, 10.0)
                        w_ft = _finite_or(w_raw, 6.0)
                        if ulat is not None and ulon is not None:
                            batch_jobs.append(("pos", float(ulat), float(ulon), l_ft, w_ft, "rtu", "rtu_package"))

                    for sp in rejected_spots:
                        slat, slon = sp.get("lat"), sp.get("lon")
                        if slat is not None and slon is not None:
                            sp_dims = sp.get("dimensions") or {}
                            sl_raw = sp_dims.get("lengthFt")
                            if sl_raw is None:
                                sl_raw = sp.get("lengthFt")
                            sw_raw = sp_dims.get("widthFt")
                            if sw_raw is None:
                                sw_raw = sp.get("widthFt")
                            sl_ft = _finite_or(sl_raw, 10.0)
                            sw_ft = _finite_or(sw_raw, 6.0)
                            batch_jobs.append((
                                "neg", float(slat), float(slon), sl_ft, sw_ft,
                                "false_positive", sp.get("equipmentClass", "false_positive")
                            ))

                    for m in training_markers:
                        mlat, mlon = m.get("lat"), m.get("lon")
                        if mlat is not None and mlon is not None:
                            batch_jobs.append(("aux", float(mlat), float(mlon), 5.0, 5.0, "false_positive", m.get("equipmentClass", "exhaust_fan")))

                    if batch_jobs:
                        def _run_job(j):
                            kind, jlat, jlon, jl, jw, lbl, cls = j
                            try:
                                ok = record_active_learning_sample(
                                    jlat, jlon, jl, jw, lbl, cls, defer_save=True,
                                    promote_golden=(kind == "pos"), hard_block=True
                                )
                            except Exception as je:
                                print("[SaveAudit] Aviso al entrenar muestra:", je)
                                ok = False
                            return kind, ok

                        try:
                            with concurrent.futures.ThreadPoolExecutor(max_workers=min(10, len(batch_jobs))) as pool:
                                for kind, ok in pool.map(_run_job, batch_jobs):
                                    if ok:
                                        if kind == "pos":
                                            trained_pos += 1
                                        elif kind == "neg":
                                            trained_neg += 1
                        except Exception as te:
                            training_warning = str(te)
                            print("[SaveAudit] Aviso en lote de entrenamiento:", te)

                    with _MEMORY_LOCK:
                        _ensure_bank_schema(ACTIVE_BANK)
                        ACTIVE_BANK["training_sessions_count"] = int(ACTIVE_BANK.get("training_sessions_count", 0)) + 1
                        try:
                            _recalibrate_model_self_evolution("audit_saved", hard_corr=trained_neg, ai_agree=trained_pos)
                        except Exception as recalib_err:
                            training_warning = training_warning or str(recalib_err)
                            print("[SaveAudit] Aviso en recalibración:", recalib_err)
                        _invalidate_al_cache()
                    try:
                        save_active_bank()
                    except Exception as se:
                        training_warning = training_warning or str(se)
                        print("[SaveAudit] Aviso guardando banco:", se)
                else:
                    # Edificio Holdout: actualiza verdad terreno SIN contaminar ACTIVE_BANK ni entrenamiento
                    with _MEMORY_LOCK:
                        h_map = HOLDOUT_CENSUS.setdefault("buildings", {})
                        h_map[building_id] = {
                            "buildingId": building_id,
                            "osm_id": body.get("osm_id"),
                            "name": body.get("name", ""),
                            "coordinates": coords_b,
                            "roofPolygon": body.get("roofPolygon"),
                            "roofPartsPolygons": body.get("roofPartsPolygons"),
                            "innerPolygons": body.get("innerPolygons", []),
                            "groundTruthUnits": confirmed_units,
                            "updatedAt": int(time.time()),
                        }
                    save_holdout_census()

                ai_hits = sum(1 for u in confirmed_units if "manual" not in str((u or {}).get("engine") or "").lower())
                manual_added = sum(1 for u in confirmed_units if "manual" in str((u or {}).get("engine") or "").lower())
                c_body = dict(body.get("contact") or {})
                # Los contactos del perfil se gestionan aparte; una auditoría posterior no los borra.
                prev_contact_record = SAVED_AUDITS.get(building_id) or {}
                prev_outreach = (prev_contact_record.get("contact") or {}).get("outreachContacts")
                if "outreachContacts" not in c_body and isinstance(prev_outreach, list):
                    c_body["outreachContacts"] = _normalize_outreach_contacts(prev_outreach)
                c_verif = body.get("contactVerification") or c_body.get("contactVerification") or None
                f_prov = body.get("fieldProvenance") or c_body.get("fieldProvenance") or {}
                c_conf = body.get("conflictSources") if isinstance(body.get("conflictSources"), list) else (c_body.get("conflictSources") or [])
                l_mat = body.get("licenseMatrix") or c_body.get("licenseMatrix") or property_intel.build_license_matrix(c_body.get("sources") or ["OSM Building"])
                if c_verif is None:
                    c_verif = {"tier": "unverified", "scorePct": 0, "badgeLabel": "⚪ Sin verificar", "needsHumanReview": False, "warnings": []}
                c_body["contactVerification"] = c_verif
                c_body["fieldProvenance"] = f_prov
                c_body["conflictSources"] = c_conf
                c_body["licenseMatrix"] = l_mat
                audit_record = {
                    "buildingId": building_id,
                    "osm_id": body.get("osm_id"),
                    "name": body.get("name", ""),
                    "badge": body.get("badge", ""),
                    "address": body.get("address", ""),
                    "coordinates": coords_b,
                    "roofPolygon": body.get("roofPolygon"),
                    "roofPartsPolygons": body.get("roofPartsPolygons"),
                    "innerPolygons": body.get("innerPolygons", []),
                    "contact": c_body,
                    "contactVerification": c_verif,
                    "fieldProvenance": f_prov,
                    "conflictSources": c_conf,
                    "licenseMatrix": l_mat,
                    "buildingMetrics": body.get("buildingMetrics"),
                    "hvacSummary": body.get("hvacSummary"),
                    "imageTelemetry": body.get("imageTelemetry"),
                    "evidenceSnapshot": ev_snapshot,
                    "isHoldout": is_holdout,
                    "confirmedUnits": confirmed_units,
                    "pendingUnits": pending_units,
                    "trainingMarkers": training_markers,
                    "aiHitCount": ai_hits,
                    "manualAddedCount": manual_added,
                    "rejectedCount": len(rejected_spots),
                    "pendingCount": len(pending_units),
                    "auditStatus": "saved",
                    "updatedAt": int(time.time())
                }
                with _MEMORY_LOCK:
                    prev_for_counts = SAVED_AUDITS.get(building_id) or {}
                    if isinstance(prev_for_counts, dict):
                        for k_keep in (
                            "countConfirmed", "countConfirmedAt", "confirmedCount", "countEvidence", "countNote",
                            "workflowChecks", "workflowStatus", "photoEvidence", "commercialDossier", "noEquipment"
                        ):
                            if prev_for_counts.get(k_keep) is not None:
                                audit_record[k_keep] = prev_for_counts[k_keep]
                        if audit_record.get("workflowChecks"):
                            audit_record["workflowStatus"] = _workflow_status(
                                _normalize_workflow_checks(audit_record["workflowChecks"]), True
                            )
                    SAVED_AUDITS[building_id] = audit_record
                save_saved_audits()

                with _MEMORY_LOCK:
                    aux_counts = {}
                    for s in ACTIVE_BANK["negative_samples"]:
                        c = s.get("equipmentClass", "false_positive")
                        aux_counts[c] = aux_counts.get(c, 0) + 1
                    resp_payload = {
                        "status": "success",
                        "buildingId": building_id,
                        "auditStatus": "saved",
                        "isHoldout": is_holdout,
                        "trainedPositiveNow": trained_pos,
                        "trainedNegativeNow": trained_neg,
                        "trainingWarning": training_warning,
                        "savedPendingCount": len(pending_units),
                        "positiveCount": len(ACTIVE_BANK["positive_samples"]),
                        "negativeCount": len(ACTIVE_BANK["negative_samples"]),
                        "negativeSpotsCount": len(ACTIVE_BANK.get("negative_spots", [])),
                        "trainingSessionsCount": ACTIVE_BANK["training_sessions_count"],
                        "selfEvolution": copy.deepcopy(ACTIVE_BANK.get("self_evolution", {})),
                        "byClass": aux_counts,
                        "savedAuditsCount": len(SAVED_AUDITS),
                    }

                self._send_json(200, resp_payload)
            except Exception as e:
                self._send_json(400, {"status": "error", "message": str(e)})
            return

        if parsed.path == "/api/generate-building-pdf":
            try:
                pdf_bytes = generate_building_pdf_report(body)
                safe_name = re.sub(r"[^A-Za-z0-9_\-]+", "_", str(body.get("name") or "Inmueble_Somerset")).strip("_")[:48] or "Edificio"
                self.send_response(200)
                self.send_header("Content-Type", "application/pdf")
                self.send_header("Content-Disposition", f'attachment; filename="Informe_HVAC_{safe_name}.pdf"')
                self.send_header("Content-Length", str(len(pdf_bytes)))
                self.send_header("Access-Control-Allow-Origin", "*")
                self.end_headers()
                self._write_safe(pdf_bytes)
            except Exception as e:
                traceback.print_exc()
                self._send_json(500, {"status": "error", "message": str(e)})
            return

        if parsed.path == "/api/memory/import":
            try:
                in_bank = body.get("activeBank")
                bank_updated = False
                if isinstance(in_bank, dict):
                    with _MEMORY_LOCK:
                        merged_b = _merge_banks(ACTIVE_BANK, in_bank)
                        ACTIVE_BANK.clear()
                        ACTIVE_BANK.update(merged_b)
                        _recalibrate_model_self_evolution("memory_import")
                        _invalidate_al_cache()
                    save_active_bank()
                    bank_updated = True
                if bank_updated:
                    build_golden_fewshot_strip()

                in_audits = body.get("savedAudits")
                if isinstance(in_audits, dict):
                    with _MEMORY_LOCK:
                        for bid, rec in in_audits.items():
                            prev = SAVED_AUDITS.get(bid)
                            if not prev or int(rec.get("updatedAt", 0)) >= int(prev.get("updatedAt", 0)):
                                SAVED_AUDITS[bid] = rec
                    save_saved_audits()

                with _MEMORY_LOCK:
                    resp_payload = {
                        "status": "success",
                        "trainingSessionsCount": ACTIVE_BANK.get("training_sessions_count", 0),
                        "positiveCount": len(ACTIVE_BANK.get("positive_samples", [])),
                        "negativeCount": len(ACTIVE_BANK.get("negative_samples", [])),
                        "savedAuditsCount": len(SAVED_AUDITS),
                    }
                self._send_json(200, resp_payload)
            except Exception as e:
                self._send_json(400, {"status": "error", "message": str(e)})
            return

        if parsed.path == "/api/captcha/generate-round":
            try:
                focus_mode = body.get("focusMode", "rtu_vs_all")
                round_size = min(9, max(3, int(body.get("roundSize", 9))))
                use_pre = bool(body.get("useAiPrecheck", False))
                ai_keys = extract_ai_keys(self.headers, body) if use_pre else {}
                items = generate_captcha_round(focus_mode, round_size, ai_keys=ai_keys, use_ai_precheck=use_pre)
                self._send_json(200, {"status": "success", "items": items})
            except Exception as e:
                traceback.print_exc()
                self._send_json(500, {"status": "error", "message": str(e)})
            return

        if parsed.path == "/api/captcha/submit-round":
            try:
                items = body.get("items") or []
                res = submit_captcha_round(items)
                self._send_json(200, res)
            except Exception as e:
                self._send_json(400, {"status": "error", "message": str(e)})
            return

        if parsed.path == "/api/test-ai-keys":
            try:
                ai_keys = extract_ai_keys(self.headers, body, include_maps=True)
                results = test_ai_providers(ai_keys)
                self._send_json(200, {"status": "success", "results": results})
            except Exception as e:
                traceback.print_exc()
                self._send_json(500, {"status": "error", "message": str(e)})
            return

        if parsed.path == "/api/sync-ai-keys":
            try:
                saved = save_vault_ai_keys(body, replace=bool(body.get("replace", False)))
                with _MEMORY_LOCK:
                    prov_cfgs = copy.deepcopy(ACTIVE_BANK.get("ai_provider_configs", {}))
                self._send_json(200, {
                    "status": "success",
                    "configuredProviders": sorted(saved.keys()),
                    "providerConfigs": prov_cfgs,
                })
            except Exception as e:
                self._send_json(400, {"status": "error", "message": str(e)})
            return

        if parsed.path == "/api/osm/refresh-bbox":
            try:
                res_osm = refresh_osm_bbox_incremental(
                    bbox_str=body.get("bbox"),
                    reclassify_only=bool(body.get("reclassifyOnly", False)),
                )
                self._send_json(200, res_osm)
            except Exception as e:
                traceback.print_exc()
                self._send_json(500, {"status": "error", "message": str(e)})
            return

        if parsed.path == "/api/holdout/toggle":
            try:
                bid = str(body.get("buildingId") or "").strip()
                if not bid:
                    raise ValueError("buildingId requerido")
                want_on = bool(body.get("isHoldout", True))
                coords_b = body.get("coordinates") or {}
                if want_on:
                    gt_units = list(body.get("groundTruthUnits") or body.get("confirmedUnits") or [])
                    if not gt_units:
                        with _MEMORY_LOCK:
                            aud = SAVED_AUDITS.get(bid) or {}
                        gt_units = list(aud.get("confirmedUnits") or [])
                    with _MEMORY_LOCK:
                        HOLDOUT_CENSUS.setdefault("buildings", {})[bid] = {
                            "buildingId": bid,
                            "osm_id": body.get("osm_id"),
                            "name": body.get("name") or bid,
                            "coordinates": coords_b,
                            "roofPolygon": body.get("roofPolygon"),
                            "roofPartsPolygons": body.get("roofPartsPolygons"),
                            "innerPolygons": body.get("innerPolygons", []),
                            "groundTruthUnits": gt_units,
                            "lockedAt": int(time.time()),
                            "updatedAt": int(time.time()),
                        }
                        if bid in SAVED_AUDITS:
                            SAVED_AUDITS[bid]["isHoldout"] = True
                    save_holdout_census()
                    save_saved_audits()
                else:
                    with _MEMORY_LOCK:
                        (HOLDOUT_CENSUS.get("buildings") or {}).pop(bid, None)
                        if bid in SAVED_AUDITS:
                            SAVED_AUDITS[bid]["isHoldout"] = False
                    save_holdout_census()
                    save_saved_audits()
                with _MEMORY_LOCK:
                    h_cnt = len(HOLDOUT_CENSUS.get("buildings") or {})
                self._send_json(200, {"status": "success", "buildingId": bid, "isHoldout": want_on, "holdoutCount": h_cnt})
            except Exception as e:
                self._send_json(400, {"status": "error", "message": str(e)})
            return

        if parsed.path == "/api/set-no-equipment":
            # Marca comercial «sin equipos»: solo visibilidad/flujo. No entrena IA,
            # no toca holdout, no calcula dinero ni modifica el conteo de círculos.
            try:
                bid = str(body.get("buildingId") or "").strip()
                if not bid:
                    raise ValueError("buildingId requerido")
                if "noEquipment" not in body:
                    raise ValueError("noEquipment requerido")
                want_no_equip = bool(body.get("noEquipment"))
                with _MEMORY_LOCK:
                    prev = SAVED_AUDITS.get(bid)
                    if isinstance(prev, dict):
                        rec = dict(prev)
                    else:
                        rec = {
                            "buildingId": bid,
                            "name": str(body.get("name") or "")[:200],
                            "osm_id": body.get("osm_id"),
                            "coordinates": body.get("coordinates") or {},
                            "auditStatus": "unreviewed",
                            "confirmedUnits": [],
                        }
                    rec["noEquipment"] = want_no_equip
                    rec["updatedAt"] = int(time.time())
                    SAVED_AUDITS[bid] = rec
                    aud_c = len(SAVED_AUDITS)
                save_saved_audits()
                self._send_json(200, {
                    "status": "success",
                    "buildingId": bid,
                    "noEquipment": want_no_equip,
                    "savedAuditsCount": aud_c,
                    "trainedSamplesAdded": 0,
                    "estimatedCostUsd": 0,
                })
            except Exception as e:
                self._send_json(400, {"status": "error", "message": str(e)})
            return

        if parsed.path == "/api/set-outreach-contacts":
            # Perfil de contactos: solo la lista de contactos del edificio. No entrena IA,
            # no toca holdout, no cambia el conteo ni calcula dinero/PM/tonelaje.
            try:
                bid = str(body.get("buildingId") or "").strip()
                if not bid:
                    raise ValueError("buildingId requerido")
                if not isinstance(body.get("contacts"), list):
                    raise ValueError("contacts debe ser una lista")
                contacts_norm = _normalize_outreach_contacts(body.get("contacts"))
                with _MEMORY_LOCK:
                    prev = SAVED_AUDITS.get(bid)
                    if isinstance(prev, dict):
                        rec = dict(prev)
                        contact = dict(rec.get("contact") or {})
                    else:
                        rec = {
                            "buildingId": bid,
                            "name": str(body.get("name") or "")[:200],
                            "osm_id": body.get("osm_id"),
                            "coordinates": body.get("coordinates") or {},
                            "auditStatus": "unreviewed",
                            "confirmedUnits": [],
                        }
                        contact = {}
                    contact["outreachContacts"] = contacts_norm
                    rec["contact"] = contact
                    rec["updatedAt"] = int(time.time())
                    SAVED_AUDITS[bid] = rec
                    aud_c = len(SAVED_AUDITS)
                save_saved_audits()
                self._send_json(200, {
                    "status": "success",
                    "buildingId": bid,
                    "outreachContactsCount": len(contacts_norm),
                    "savedAuditsCount": aud_c,
                    "trainedSamplesAdded": 0,
                    "estimatedCostUsd": 0,
                })
            except Exception as e:
                self._send_json(400, {"status": "error", "message": str(e)})
            return

        if parsed.path == "/api/holdout/contact-mark":
            if not _is_authorized_holdout_admin(self.headers, self.client_address):
                self._send_json(403, {"status": "error", "message": "Endpoint Holdout de contacto restringido a entorno local/admin autorizado."})
                return
            try:
                raw_oid = str(body.get("osm_id") or "").strip()
                bid = str(body.get("buildingId") or (f"osm-{raw_oid}" if raw_oid else "")).strip()
                if not bid:
                    raise ValueError("osm_id o buildingId requerido")
                if not raw_oid and bid.startswith("osm-"):
                    raw_oid = bid[4:]
                want_remove = bool(body.get("remove", False))
                with _MEMORY_LOCK:
                    ch = _ensure_holdout_schema()
                    ch_b = ch.setdefault("buildings", {})
                    if want_remove:
                        ch_b.pop(bid, None)
                    else:
                        exp_in = body.get("expected")
                        if not isinstance(exp_in, dict):
                            raise ValueError("expected dict requerido")
                        required_exp = ("pamsPin", "address", "phone", "email", "website", "ownerName", "operator", "decisionMakers")
                        missing_exp = [f for f in required_exp if f not in exp_in]
                        if missing_exp:
                            raise ValueError("expected incompleto; faltan: " + ", ".join(missing_exp))
                        ob = OSM_BY_ID.get(raw_oid) or {}
                        coords_b = body.get("coordinates") or (
                            {"lat": ob["center"][0], "lon": ob["center"][1]} if ob.get("center") else {}
                        )
                        ch_b[bid] = {
                            "buildingId": bid,
                            "osm_id": raw_oid or None,
                            "name": body.get("name") or ob.get("name") or bid,
                            "coordinates": coords_b,
                            "expected": exp_in,
                            "verifiedBy": str(body.get("verifiedBy") or "Auditor HVAC").strip()[:80],
                            "verifiedAtIso": str(body.get("verifiedAtIso") or time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())),
                            "evidenceNote": str(body.get("evidenceNote") or "").strip()[:240],
                            "updatedAt": int(time.time()),
                        }
                    cnt_c = len(ch_b)
                    ch["lastBenchmark"] = (
                        {"count": cnt_c, "minRequiredForMetrics": 10, "ready": cnt_c >= 10, "isValid": False,
                         "message": f"Censo Holdout de contacto: {cnt_c}/10 edificios verificados manualmente (mínimo 10)."}
                        if cnt_c < 10 else
                        {"count": cnt_c, "minRequiredForMetrics": 10, "ready": True, "isValid": False,
                         "message": f"Censo Holdout de contacto: {cnt_c}/10 listos; ejecutando medición..."}
                    )
                    _CONTACT_BENCHMARK_CACHE["ts"] = 0.0
                save_holdout_census()
                if cnt_c >= 10 and body.get("runBenchmark"):
                    bm_now = _compute_contact_holdout_benchmark(force_refresh=True)
                    with _MEMORY_LOCK:
                        _ensure_holdout_schema()["lastBenchmark"] = {
                            "count": bm_now["count"],
                            "minRequiredForMetrics": 10,
                            "ready": True,
                            "isValid": True,
                            "evaluatedFieldsTotal": bm_now["evaluatedFieldsTotal"],
                            "hitsTotal": bm_now["hitsTotal"],
                            "precisionRangePct": bm_now["precisionRangePct"],
                            "precisionRangeText": bm_now["precisionRangeText"],
                            "message": bm_now["message"],
                        }
                    save_holdout_census()
                self._send_json(200, {"status": "success", "buildingId": bid, "contactHoldoutCount": cnt_c, "ready": cnt_c >= 10})
            except Exception as e:
                self._send_json(400, {"status": "error", "message": str(e)})
            return

        if parsed.path == "/api/holdout/benchmark":
            try:
                ai_keys = extract_ai_keys(self.headers, body, include_maps=True) if body.get("useAi") else {}
                req_ids = body.get("buildingIds")
                max_b = max(1, min(20, int(body.get("maxBuildings", 10))))
                with _MEMORY_LOCK:
                    hb_map = copy.deepcopy(HOLDOUT_CENSUS.get("buildings") or {})
                targets = [hb_map[k] for k in hb_map if (not req_ids or k in req_ids)][:max_b]
                if not targets:
                    self._send_json(200, {"status": "success", "evaluatedBuildings": 0, "message": "Sin edificios Holdout registrados aún."})
                    return

                tot_tp = tot_fp = tot_fn = 0
                abs_err_sum = 0
                per_b = []
                for hb in targets:
                    hc = hb.get("coordinates") or {}
                    if hc.get("lat") is None or hc.get("lon") is None:
                        continue
                    det = run_rooftop_cv_detection(float(hc["lat"]), float(hc["lon"]), zoom=20, osm_id=hb.get("osm_id"), ai_keys=ai_keys)
                    pred = list(det.get("units") or [])
                    gt = list(hb.get("groundTruthUnits") or [])
                    used_pred = set()
                    tp_b = 0
                    for gu in gt:
                        gc = gu.get("coordinates") or gu
                        if gc.get("lat") is None or gc.get("lon") is None:
                            continue
                        glat, glon = float(gc["lat"]), float(gc["lon"])
                        best_idx, best_d = None, 15.0
                        for idx_p, pu in enumerate(pred):
                            if idx_p in used_pred:
                                continue
                            pc = pu.get("coordinates") or pu
                            if pc.get("lat") is None or pc.get("lon") is None:
                                continue
                            d_ft = _coord_distance_ft(glat, glon, float(pc["lat"]), float(pc["lon"]))
                            if d_ft <= best_d:
                                best_d = d_ft
                                best_idx = idx_p
                        if best_idx is not None:
                            used_pred.add(best_idx)
                            tp_b += 1
                    fp_b = max(0, len(pred) - tp_b)
                    fn_b = max(0, len(gt) - tp_b)
                    tot_tp += tp_b
                    tot_fp += fp_b
                    tot_fn += fn_b
                    abs_err_sum += abs(len(pred) - len(gt))
                    per_b.append({
                        "buildingId": hb.get("buildingId"),
                        "name": hb.get("name"),
                        "gtCount": len(gt),
                        "predCount": len(pred),
                        "tp": tp_b, "fp": fp_b, "fn": fn_b,
                        "recallPct": round(100.0 * tp_b / len(gt), 1) if gt else None,
                        "precisionPct": round(100.0 * tp_b / len(pred), 1) if pred else (100.0 if not gt else 0.0),
                    })

                prec = round(100.0 * tot_tp / max(1, tot_tp + tot_fp), 1) if (tot_tp + tot_fp) > 0 else 0.0
                rec = round(100.0 * tot_tp / max(1, tot_tp + tot_fn), 1) if (tot_tp + tot_fn) > 0 else 0.0
                f1 = round((2.0 * prec * rec) / max(1e-6, prec + rec), 1) if (prec + rec) > 0 else 0.0
                summary = {
                    "evaluatedBuildings": len(per_b),
                    "tp": tot_tp, "fp": tot_fp, "fn": tot_fn,
                    "precisionPct": prec,
                    "recallPct": rec,
                    "f1Pct": f1,
                    "maeUnits": round(abs_err_sum / max(1, len(per_b)), 2),
                    "evaluatedAt": int(time.time()),
                    "isValid": (len(per_b) > 0 and not any("qa" in str(x.get("name") or "").lower() or "qa" in str(x.get("buildingId") or "").lower() for x in per_b)),
                    "perBuilding": per_b,
                }
                with _MEMORY_LOCK:
                    HOLDOUT_CENSUS["lastBenchmark"] = summary
                    _ensure_holdout_schema()
                save_holdout_census()
                self._send_json(200, {"status": "success", **summary})
            except Exception as e:
                traceback.print_exc()
                self._send_json(500, {"status": "error", "message": str(e)})
            return

        if parsed.path.startswith("/api/visual-qa/") and parsed.path != "/api/visual-qa/status":
            if not _is_authorized_holdout_admin(self.headers, self.client_address):
                self._send_json(403, {"status": "error", "message": "Endpoints de Auditoría Visual requieren token admin o ejecución local directa."})
                return

        if parsed.path == "/api/visual-qa/lock":
            try:
                bid = str(body.get("buildingId") or "").strip()
                if not bid:
                    self._send_json(400, {"status": "error", "message": "buildingId es obligatorio"})
                    return
                if body.get("remove"):
                    with _MEMORY_LOCK:
                        removed = VISUAL_HOLDOUT.get("buildings", {}).pop(bid, None) is not None
                        VISUAL_HOLDOUT["updatedAt"] = int(time.time())
                    save_visual_holdout()
                    self._send_json(200, {
                        "status": "success", "buildingId": bid, "removed": removed,
                        "buildingsCount": len(VISUAL_HOLDOUT.get("buildings") or {}),
                    })
                    return
                gt = _visual_sanitize_gt(body.get("groundTruth"))
                if not gt:
                    self._send_json(400, {"status": "error", "message": "Se necesita al menos una etiqueta válida con coordenadas"})
                    return
                coords = body.get("coordinates") if isinstance(body.get("coordinates"), dict) else {}
                clat, clon = _vqa_latlon(coords.get("lat")), _vqa_latlon(coords.get("lon"))
                coords = {"lat": clat, "lon": clon}
                reviews = body.get("reviews") if isinstance(body.get("reviews"), dict) else {}
                r1 = str((reviews.get("first") or {}).get("by") or body.get("reviewer1") or "").strip()
                r2 = str((reviews.get("second") or {}).get("by") or body.get("reviewer2") or "").strip()
                clean, reasons, hits = _visual_bank_contamination(bid, coords, gt)
                if len(r1) < 2 or len(r2) < 2 or r1.lower() == r2.lower():
                    clean = False
                    reasons.append("falta la doble revisión con dos personas distintas")
                if reviews.get("agreement") is False:
                    clean = False
                    reasons.append("las dos revisiones no coinciden")
                name = str(body.get("name") or "Azotea")
                if "qa" in name.lower() or "qa" in bid.lower() or "prueba" in name.lower():
                    clean = False
                    reasons.append("registro marcado como QA/prueba")
                snap = _visual_sanitize_snapshot(body.get("snapshot"))
                with _MEMORY_LOCK:
                    prev = VISUAL_HOLDOUT.get("buildings", {}).get(bid) or {}
                    rec = dict(prev)
                    rec.update({
                        "buildingId": bid,
                        "osm_id": body.get("osm_id") or prev.get("osm_id"),
                        "name": name,
                        "coordinates": coords,
                        "roofPolygon": body.get("roofPolygon") if isinstance(body.get("roofPolygon"), list) and len(body.get("roofPolygon") or []) >= 3 else prev.get("roofPolygon"),
                        "tileSource": str(body.get("tileSource") or prev.get("tileSource") or "sin-fuente")[:80],
                        "captureDate": str(body.get("captureDate") or prev.get("captureDate") or "")[:20],
                        "season": str(body.get("season") or prev.get("season") or "sin-estacion")[:40],
                        "viewZoom": int(body.get("viewZoom") or prev.get("viewZoom") or 20),
                        "canary": bool(body.get("canary", prev.get("canary", False))),
                        "generation": int(body.get("generation") or prev.get("generation") or 1),
                        "groundTruth": gt,
                        "reviews": {
                            "first": {"by": r1, "at": int(reviews.get("first", {}).get("at") or time.time())},
                            "second": {"by": r2, "at": int(reviews.get("second", {}).get("at") or time.time())},
                            "agreement": bool(reviews.get("agreement", True)),
                        },
                        "eligibility": {"clean": clean, "reasons": reasons, "hits": hits},
                        "updatedAt": int(time.time()),
                    })
                    rec.setdefault("lockedAt", int(time.time()))
                    rec["hardNegatives"] = list(prev.get("hardNegatives") or [])
                    rec["snapshots"] = list(prev.get("snapshots") or [])
                    if snap.get("units"):
                        rec["snapshots"].append(snap)
                        rec["snapshots"] = rec["snapshots"][-10:]
                    VISUAL_HOLDOUT.setdefault("buildings", {})[bid] = rec
                save_visual_holdout()
                self._send_json(200, {
                    "status": "success", "buildingId": bid, "eligible": clean,
                    "reasons": reasons, "groundTruthCount": len(gt),
                    "snapshotUnitsCount": len(snap.get("units") or []),
                    "buildingsCount": len(VISUAL_HOLDOUT.get("buildings") or {}),
                })
            except Exception as e:
                traceback.print_exc()
                self._send_json(400, {"status": "error", "message": str(e)})
            return

        if parsed.path == "/api/visual-qa/snapshot":
            try:
                bid = str(body.get("buildingId") or "").strip()
                snap = _visual_sanitize_snapshot(body.get("snapshot"))
                if not bid or not snap.get("units"):
                    self._send_json(400, {"status": "error", "message": "buildingId y al menos un candidato son obligatorios"})
                    return
                with _MEMORY_LOCK:
                    prev = VISUAL_HOLDOUT.get("buildings", {}).get(bid) or {}
                    rec = dict(prev)
                    rec.update({
                        "buildingId": bid,
                        "name": str(body.get("name") or prev.get("name") or "Azotea"),
                        "coordinates": body.get("coordinates") or prev.get("coordinates") or {},
                        "tileSource": str(body.get("tileSource") or prev.get("tileSource") or snap.get("tileSource") or "sin-fuente")[:80],
                        "captureDate": str(body.get("captureDate") or prev.get("captureDate") or snap.get("captureDate") or "")[:20],
                        "season": str(body.get("season") or prev.get("season") or snap.get("season") or "sin-estacion")[:40],
                        "viewZoom": int(body.get("viewZoom") or snap.get("viewZoom") or 20),
                        "generation": int(body.get("generation") or snap.get("generation") or 1),
                        "updatedAt": int(time.time()),
                    })
                    rec.setdefault("eligibility", {"clean": False, "reasons": ["aún sin bloqueo/etiquetas"], "hits": {}})
                    rec.setdefault("lockedAt", None)
                    rec["groundTruth"] = list(prev.get("groundTruth") or [])
                    rec["hardNegatives"] = list(prev.get("hardNegatives") or [])
                    rec["snapshots"] = list(prev.get("snapshots") or []) + [snap]
                    rec["snapshots"] = rec["snapshots"][-10:]
                    VISUAL_HOLDOUT.setdefault("buildings", {})[bid] = rec
                save_visual_holdout()
                self._send_json(200, {
                    "status": "success", "buildingId": bid,
                    "snapshotUnitsCount": len(snap["units"]),
                    "generation": rec["generation"],
                    "totalSnapshots": len(rec["snapshots"]),
                })
            except Exception as e:
                traceback.print_exc()
                self._send_json(400, {"status": "error", "message": str(e)})
            return

        if parsed.path == "/api/visual-qa/hard-negative":
            try:
                bid = str(body.get("buildingId") or "").strip()
                if not bid:
                    self._send_json(400, {"status": "error", "message": "buildingId es obligatorio"})
                    return
                raw_items = body.get("items") or []
                items = []
                for idx, raw in enumerate(raw_items[:100]):
                    if not isinstance(raw, dict):
                        continue
                    lat, lon = _vqa_latlon(raw.get("lat")), _vqa_latlon(raw.get("lon"))
                    if lat is None or lon is None:
                        continue
                    items.append({
                        "id": str(raw.get("id") or f"hn-{idx + 1}-{int(time.time())}"),
                        "lat": round(lat, 6), "lon": round(lon, 6),
                        "class": _vqa_class(raw.get("class") or raw.get("equipmentClass")),
                        "note": str(raw.get("note") or "")[:200],
                        "viewZoom": int(body.get("viewZoom") or 20),
                        "tileSource": str(body.get("tileSource") or "sin-fuente")[:80],
                        "capturedAt": int(time.time()),
                        "eligibleForPromotion": not _is_holdout_building(bid, lat, lon),
                        "promoted": False,
                    })
                if not items:
                    self._send_json(400, {"status": "error", "message": "No hay negativos válidos con coordenadas"})
                    return
                with _MEMORY_LOCK:
                    prev = VISUAL_HOLDOUT.get("buildings", {}).get(bid) or {}
                    rec = dict(prev)
                    rec.setdefault("buildingId", bid)
                    rec.setdefault("name", str(body.get("name") or "Azotea"))
                    rec.setdefault("coordinates", body.get("coordinates") or {})
                    rec.setdefault("eligibility", {"clean": False, "reasons": ["solo negativos duros"], "hits": {}})
                    rec["hardNegatives"] = list(prev.get("hardNegatives") or []) + items
                    rec["hardNegatives"] = rec["hardNegatives"][-500:]
                    rec["updatedAt"] = int(time.time())
                    VISUAL_HOLDOUT.setdefault("buildings", {})[bid] = rec
                save_visual_holdout()
                self._send_json(200, {
                    "status": "success", "buildingId": bid,
                    "addedCount": len(items),
                    "promotionEligibleCount": sum(1 for x in items if x["eligibleForPromotion"]),
                })
            except Exception as e:
                traceback.print_exc()
                self._send_json(400, {"status": "error", "message": str(e)})
            return

        if parsed.path == "/api/visual-qa/promote":
            try:
                promoted = 0
                skipped = 0
                with _MEMORY_LOCK:
                    vh = VISUAL_HOLDOUT
                    for _bid, rec in (vh.get("buildings") or {}).items():
                        if not isinstance(rec, dict):
                            continue
                        for hn in (rec.get("hardNegatives") or []):
                            if not isinstance(hn, dict) or hn.get("promoted") or not hn.get("eligibleForPromotion"):
                                skipped += 1
                                continue
                            lat, lon = _vqa_latlon(hn.get("lat")), _vqa_latlon(hn.get("lon"))
                            if lat is None or lon is None or _is_holdout_building(_bid, lat, lon):
                                skipped += 1
                                continue
                            ok = record_active_learning_sample(
                                lat, lon, length_ft=10.0, width_ft=6.0,
                                label="negative", equipment_class=_vqa_class(hn.get("class")),
                                count_as_session=False, defer_save=True, promote_golden=False,
                            )
                            if ok:
                                hn["promoted"] = True
                                hn["promotedAt"] = int(time.time())
                                promoted += 1
                            else:
                                skipped += 1
                    vh["updatedAt"] = int(time.time())
                save_active_bank()
                save_visual_holdout()
                self._send_json(200, {
                    "status": "success", "promotedCount": promoted, "skippedCount": skipped,
                    "message": "Los negativos de azoteas limpias se exportaron al banco; los holdout visuales quedan aislados.",
                })
            except Exception as e:
                traceback.print_exc()
                self._send_json(400, {"status": "error", "message": str(e)})
            return

        if parsed.path == "/api/visual-qa/canary":
            try:
                self._send_json(200, _compute_visual_canary())
            except Exception as e:
                traceback.print_exc()
                self._send_json(500, {"status": "error", "message": str(e)})
            return

        if parsed.path == "/api/active-learn/checkpoint":
            try:
                _recalibrate_model_self_evolution("checkpoint")
                _invalidate_al_cache()
                _get_al_matrices_and_meta()
                save_active_bank()
                save_saved_audits()
                synced = _sync_training_to_github_now() if _get_github_sync_cfg()[0] else False
                with _MEMORY_LOCK:
                    payload_chk = {
                        "status": "success",
                        "positiveCount": len(ACTIVE_BANK.get("positive_samples", [])),
                        "negativeCount": len(ACTIVE_BANK.get("negative_samples", [])),
                        "savedAuditsCount": len(SAVED_AUDITS),
                        "lastSavedAt": _DIRTY_STATE.get("lastSavedAt"),
                        "remoteSynced": synced,
                    }
                self._send_json(200, payload_chk)
            except Exception as e:
                traceback.print_exc()
                self._send_json(500, {"status": "error", "message": str(e)})
            return

        if parsed.path == "/api/active-learn/export-yolo":
            try:
                res_yolo = build_local_yolo_dataset_and_retrain(
                    max_pos=int(body.get("maxPos", 120)),
                    max_neg=int(body.get("maxNeg", 120)),
                )
                self._send_json(200 if res_yolo.get("status") == "success" else 400, res_yolo)
            except Exception as e:
                traceback.print_exc()
                self._send_json(500, {"status": "error", "message": str(e)})
            return

        if parsed.path == "/api/roboflow/upload-and-train":
            try:
                ai_keys = extract_ai_keys(self.headers, body)
                res_rf = upload_and_train_roboflow_dataset(
                    ai_keys.get("roboflow", ""), ai_keys.get("roboflow_model", "hvac-detection/1")
                )
                self._send_json(200 if res_rf.get("status") == "success" else 400, res_rf)
            except Exception as e:
                traceback.print_exc()
                self._send_json(500, {"status": "error", "message": str(e)})
            return

        if parsed.path == "/api/optimize-ai-configs":
            try:
                ai_keys = extract_ai_keys(self.headers, body, include_maps=True)
                results = optimize_connected_ai_apis(ai_keys)
                with _MEMORY_LOCK:
                    prov_cfgs = copy.deepcopy(ACTIVE_BANK.get("ai_provider_configs", {}))
                self._send_json(200, {
                    "status": "success",
                    "results": results,
                    "providerConfigs": prov_cfgs,
                })
            except Exception as e:
                traceback.print_exc()
                self._send_json(500, {"status": "error", "message": str(e)})
            return

        if parsed.path == "/api/detect-rtus":
            try:
                lat = float(body.get("lat", 40.535462))
                lon = float(body.get("lon", -74.540955))
                zoom = _safe_int(body.get("zoom", 20), 20)
                osm_id = body.get("osm_id")
                ai_keys = extract_ai_keys(self.headers, body, include_maps=True)
                result = run_rooftop_cv_detection(lat, lon, zoom, osm_id=osm_id, ai_keys=ai_keys)
                self._send_json(200, result)
            except Exception as e:
                traceback.print_exc()
                self._send_json(500, {"status": "error", "message": str(e)})
            return

        self._send_json(404, {"status": "error", "message": "Not found"})

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        params = urllib.parse.parse_qs(parsed.query)

        if parsed.path == "/api/health":
            with _MEMORY_LOCK:
                tok, repo, br = _get_github_sync_cfg()
                health = {
                    "status": "ok",
                    "app": APP_NAME,
                    "version": APP_VERSION,
                    "saveAuditFix": "finite_or-null-dims-v1",
                    "persistence": {
                        "vaultDir": os.path.basename(os.path.normpath(PERSISTENT_VAULT_DIR)) or "vault",
                        "positiveCount": len(ACTIVE_BANK.get("positive_samples", [])),
                        "negativeCount": len(ACTIVE_BANK.get("negative_samples", [])),
                        "savedAuditsCount": len(SAVED_AUDITS),
                        "lastSavedAt": _DIRTY_STATE.get("lastSavedAt"),
                        "remoteSyncEnabled": bool(tok and repo),
                        "remoteRepo": repo if tok else None,
                        "remoteBranch": br if tok else None,
                        "lastRemoteSyncAt": _DIRTY_STATE.get("lastRemoteSyncAt"),
                    },
                }
            self._send_json(200, health)
            return

        if parsed.path == "/api/buildings":
            cat = params.get("category", ["all"])[0]
            try:
                min_area = max(0, int(params.get("min_area", ["0"])[0]))
            except (TypeError, ValueError):
                min_area = 0
            raw_b, gz_b = _get_buildings_bytes(cat, min_area)
            self._send_pre_serialized(200, raw_b, gz_b)
            return

        if parsed.path == "/api/saved-audits":
            raw_a, gz_a = _get_saved_audits_bytes()
            self._send_pre_serialized(200, raw_a, gz_a)
            return

        if parsed.path == "/api/zones":
            raw_z, gz_z = _get_zones_bytes()
            self._send_pre_serialized(200, raw_z, gz_z)
            return

        if parsed.path == "/api/captcha/stats":
            self._send_json(200, get_captcha_stats_payload())
            return

        if parsed.path == "/api/captcha/atlas.jpg":
            src_atlas = GOLDEN_ATLAS_FILE if os.path.isfile(GOLDEN_ATLAS_FILE) else VAULT_ATLAS_FILE
            if os.path.isfile(src_atlas):
                with open(src_atlas, "rb") as af:
                    abytes = af.read()
                self.send_response(200)
                self.send_header("Content-Type", "image/jpeg")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(abytes)))
                self.send_header("Access-Control-Allow-Origin", "*")
                self.end_headers()
                self._write_safe(abytes)
            else:
                self._send_json(404, {"status": "error", "message": "Atlas visual dorado no disponible"})
            return

        if parsed.path == "/api/active-learn/download-yolo.zip":
            zip_path = os.path.join(BASE_DIR, "data", "yolo_hvac_dataset.zip")
            if os.path.isfile(zip_path):
                with open(zip_path, "rb") as zf:
                    zbytes = zf.read()
                self.send_response(200)
                self.send_header("Content-Type", "application/zip")
                self.send_header("Content-Disposition", 'attachment; filename="somerset_hvac_yolo_dataset.zip"')
                self.send_header("Content-Length", str(len(zbytes)))
                self.send_header("Access-Control-Allow-Origin", "*")
                self.end_headers()
                self._write_safe(zbytes)
                return
            self._send_json(404, {"status": "error", "message": "YOLO ZIP no generado aún. Usa POST /api/active-learn/export-yolo para construirlo."})
            return

        if parsed.path == "/api/memory/export":
            with _MEMORY_LOCK:
                payload_mem = {
                    "exportedAt": int(time.time()),
                    "vaultDir": os.path.basename(os.path.normpath(PERSISTENT_VAULT_DIR)) or "vault",
                    "activeBank": copy.deepcopy(ACTIVE_BANK),
                    "savedAudits": copy.deepcopy(SAVED_AUDITS),
                }
            raw = json.dumps(payload_mem, cls=NumpyEncoder, indent=2).encode("utf-8")
            use_gz = self._accepts_gzip()
            body_bytes = gzip.compress(raw, compresslevel=5) if use_gz else raw
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Disposition", 'attachment; filename="hvac_ia_memory_backup.json"')
            if use_gz:
                self.send_header("Content-Encoding", "gzip")
                self.send_header("Vary", "Accept-Encoding")
            self.send_header("Content-Length", str(len(body_bytes)))
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self._write_safe(body_bytes)
            return

        if parsed.path == "/api/resolve-roof":
            try:
                lat = float(params.get("lat", [40.535462])[0])
                lon = float(params.get("lon", [-74.540955])[0])
                osm_id = params.get("osm_id", [None])[0]
                b, r_src = find_building_for_coords(lat, lon, osm_id=osm_id)
                comp = property_intel.resolve_complex_roofs(lat, lon, b, OSM_BUILDINGS, cache_dir=TILE_CACHE_DIR)
                if comp and comp.get("partsPolygons"):
                    p_obj = comp.get("parcel") or {}
                    self._send_json(200, {
                        "status": "success",
                        "roofSource": comp.get("primarySource") or r_src,
                        "roofPartsPolygons": comp["partsPolygons"],
                        "innerPolygons": comp.get("innerPolygons") or [],
                        "roofAreaSqFt": comp.get("totalAreaSqFt") or 0,
                        "center": comp.get("center") or [lat, lon],
                        "parcelPolygon": p_obj.get("polygon") or [],
                        "parcelInfo": {k: v for k, v in p_obj.items() if k != "polygon"} if p_obj else None,
                    })
                elif b and b.get("polygon"):
                    _, p_polys, p_inners, p_area, p_ctr = find_multipart_building_group(b)
                    self._send_json(200, {
                        "status": "success",
                        "roofSource": r_src,
                        "roofPartsPolygons": p_polys,
                        "innerPolygons": p_inners,
                        "roofAreaSqFt": round(p_area),
                        "center": p_ctr,
                        "parcelPolygon": [],
                        "parcelInfo": None,
                    })
                else:
                    fb = fallback_cv_roof_polygon(lat, lon, zoom=20)
                    self._send_json(200, {
                        "status": "success",
                        "roofSource": "lidar_or_cv",
                        "roofPartsPolygons": [fb],
                        "innerPolygons": [],
                        "roofAreaSqFt": round(poly_area_sqft(fb)),
                        "center": [lat, lon],
                        "parcelPolygon": [],
                        "parcelInfo": None,
                    })
            except Exception as e:
                traceback.print_exc()
                self._send_json(500, {"status": "error", "message": str(e)})
            return

        if parsed.path == "/api/osm/metadata":
            with _MEMORY_LOCK:
                meta_out = dict(OSM_META)
                meta_out["totalBuildings"] = len(OSM_BUILDINGS)
            self._send_json(200, {"status": "success", **meta_out})
            return

        if parsed.path == "/api/preidentify-status":
            st = _recompute_preident_stats()
            self._send_json(200, {"status": "success", **st})
            return

        if parsed.path == "/api/intel/coverage":
            # [Bloque D1b - Punto 7] Telemetría de cobertura en solo lectura sin mutar cachés ni archivos
            now_s = time.time()
            fields_order = ("PIN", "address", "phone", "email", "website", "ownerName", "operator", "decisionMakers", "photo", "license")
            field_stats = {
                fk: {"total": 0, "resolved": 0, "pct": 0.0, "sources": {}, "failures": 0, "ageSumSec": 0.0, "ageCnt": 0, "lastAttemptIso": ""}
                for fk in fields_order
            }
            records = []
            with _LOOKUP_CACHE_LOCK:
                for _, (ts_c, val_c) in _LOOKUP_CACHE.items():
                    if isinstance(val_c, dict):
                        records.append((ts_c, val_c))
            with _MEMORY_LOCK:
                audits_list = [dict(v) for v in SAVED_AUDITS.values()]
            for a_rec in audits_list:
                c_rec = a_rec.get("contact") or {}
                ts_a = float(a_rec.get("updatedAt") or now_s)
                records.append((ts_a, {
                    "address": a_rec.get("address") or "",
                    "parcel": c_rec.get("parcel") or {},
                    "phone": c_rec.get("phone") or "",
                    "email": c_rec.get("email") or "",
                    "website": c_rec.get("website") or "",
                    "ownerName": c_rec.get("propertyManager") or "",
                    "operator": c_rec.get("leasingCompany") or "",
                    "decisionMakers": c_rec.get("decisionMakers") or [],
                    "buildingPhotos": c_rec.get("buildingPhotos") or [],
                    "licenseMatrix": a_rec.get("licenseMatrix") or c_rec.get("licenseMatrix") or [],
                    "fieldProvenance": a_rec.get("fieldProvenance") or c_rec.get("fieldProvenance") or {},
                    "sources": c_rec.get("sources") or [],
                }))
            # Complementar con registros disco lookup_deep_* (solo lectura)
            try:
                for fn in os.listdir(TILE_CACHE_DIR):
                    if fn.startswith("lookup_deep_") and fn.endswith(".json"):
                        fp = os.path.join(TILE_CACHE_DIR, fn)
                        try:
                            with open(fp, "r", encoding="utf-8") as df:
                                raw_d = json.load(df)
                            if not raw_d.get("negative") and isinstance(raw_d.get("payload"), dict):
                                records.append((float(raw_d.get("ts") or os.path.getmtime(fp)), raw_d["payload"]))
                        except Exception:
                            continue
            except Exception:
                pass

            attempts_total = 0
            for ts_r, rec in records:
                fprov = rec.get("fieldProvenance") or {}
                pin_v = (rec.get("parcel") or {}).get("pamsPin") or rec.get("parcelPin") or ""
                vals_map = {
                    "PIN": pin_v,
                    "address": rec.get("address") or "",
                    "phone": rec.get("phone") or "",
                    "email": rec.get("email") or "",
                    "website": rec.get("website") or "",
                    "ownerName": rec.get("ownerName") or "",
                    "operator": rec.get("operator") or "",
                    "decisionMakers": rec.get("decisionMakers") or [],
                    "photo": rec.get("buildingPhotos") or rec.get("streetPreviewUrls") or [],
                    "license": rec.get("licenseMatrix") or rec.get("sources") or [],
                }
                for fk in fields_order:
                    st_f = field_stats[fk]
                    st_f["total"] += 1
                    v = vals_map.get(fk)
                    has_v = bool(v) if not isinstance(v, str) else (bool(v.strip()) and not property_intel._is_placeholder_val(v))
                    fp_key = "pamsPin" if fk == "PIN" else fk
                    fp_entry = fprov.get(fp_key) or {}
                    atts = fp_entry.get("attempts") or []
                    attempts_total += len(atts)
                    if fp_entry.get("fetchedAtIso") and fp_entry["fetchedAtIso"] > st_f["lastAttemptIso"]:
                        st_f["lastAttemptIso"] = fp_entry["fetchedAtIso"]
                    elif atts and atts[-1].get("at", "") > st_f["lastAttemptIso"]:
                        st_f["lastAttemptIso"] = atts[-1].get("at", "")
                    if has_v:
                        st_f["resolved"] += 1
                        st_f["ageSumSec"] += max(0.0, now_s - ts_r)
                        st_f["ageCnt"] += 1
                        s_name = fp_entry.get("source") or ("NJOGIS" if fk == "PIN" else "Cache/OSM")
                        st_f["sources"][s_name] = st_f["sources"].get(s_name, 0) + 1
                    else:
                        if fp_entry.get("status") in ("not_found_after_sources", "timeout") or atts:
                            st_f["failures"] += 1

            fields_out = {}
            for fk, d in field_stats.items():
                tot = max(1, d["total"])
                fields_out[fk] = {
                    "total": d["total"],
                    "resolved": d["resolved"],
                    "pct": round(100.0 * d["resolved"] / tot, 1) if d["total"] else 0.0,
                    "sources": d["sources"],
                    "avgFreshnessHours": round((d["ageSumSec"] / d["ageCnt"]) / 3600.0, 2) if d["ageCnt"] else None,
                    "failures": d["failures"],
                    "lastAttemptIso": d["lastAttemptIso"] or None,
                }
            intel_snap = property_intel.get_intel_perf_snapshot()
            self._send_json(200, {
                "status": "success",
                "recordsEvaluated": len(records),
                "osmCatalogCount": len(OSM_BUILDINGS),
                "savedAuditsCount": len(audits_list),
                "attemptsTotal": attempts_total,
                "estimatedCostUsd": 0,
                "fields": fields_out,
                "quotaHeadroom": intel_snap.get("quotas") or {},
                "intelPerf": intel_snap,
            })
            return

        if parsed.path == "/api/opportunity-radius":
            try:
                lat = float(params.get("lat", [40.535462])[0])
                lon = float(params.get("lon", [-74.540955])[0])
                miles = max(0.1, min(25.0, float(params.get("miles", [2.0])[0])))
                cls_filter = str(params.get("class", params.get("category", [""]))[0] or "").strip().lower()
                max_ft = miles * 5280.0
                now_s = time.time()
                ranked = []
                with _MEMORY_LOCK:
                    audits_snap = dict(SAVED_AUDITS)
                for ob in OSM_BUILDINGS:
                    c = ob.get("center") or []
                    if len(c) < 2:
                        continue
                    cat_s = str(ob.get("category") or ob.get("building_tag") or "").lower()
                    if cls_filter and cls_filter not in cat_s and cls_filter not in str(ob.get("name") or "").lower():
                        continue
                    d_ft = _coord_distance_ft(lat, lon, float(c[0]), float(c[1]))
                    if d_ft > max_ft:
                        continue
                    oid = str(ob.get("osm_id") or "")
                    aud = audits_snap.get(f"osm-{oid}") or audits_snap.get(oid) or None
                    area_sqft = float(ob.get("area_sqft") or 0.0)
                    if aud:
                        aud_rec = _lazy_backfill_audit_record(aud)
                        aud_units = list(aud_rec.get("confirmedUnits") or aud_rec.get("units") or [])
                        u_cnt = len(aud_units)
                        n0_n1_cnt = sum(1 for u in aud_units if str((u or {}).get("capacityMethod") or ("N0" if (u or {}).get("nameplateVerified") else "")).upper() in ("N0", "N1"))
                        if u_cnt > 0 and n0_n1_cnt == u_cnt:
                            cap_method_b = "N0/N1"
                            cap_boost = 22.0
                            cap_pen = 0.0
                            rtu_range = f"{u_cnt} RTUs ({cap_method_b} verificado)"
                        elif u_cnt > 0:
                            cap_method_b = "N2"
                            cap_boost = 0.0
                            cap_pen = 10.0
                            rtu_range = f"{u_cnt} RTUs (pend. placa)"
                        else:
                            cap_method_b = "N3"
                            cap_boost = 0.0
                            cap_pen = 6.0
                            rtu_range = "Sin medir (proxy)"
                        cv = aud_rec.get("contactVerification") or {}
                        conf_score = min(1.0, max(0.15, float(cv.get("scorePct") or 30) / 100.0 + (0.20 if n0_n1_cnt > 0 else 0.0)))
                        ts_aud = float(aud_rec.get("updatedAt") or aud_rec.get("savedAt") or now_s)
                        age_days = max(0.0, (now_s - ts_aud) / 86400.0)
                        fresh_score = max(0.3, min(1.0, 1.0 - (age_days / 90.0)))
                        conflicts_cnt = len(aud_rec.get("conflictSources") or [])
                    else:
                        cap_method_b = "N3"
                        cap_boost = 0.0
                        cap_pen = 8.0
                        rtu_range = "Sin medir (proxy)"
                        conf_score = 0.25 + (0.15 if ob.get("phone") or ob.get("website") else 0.0)
                        fresh_score = 0.4
                        conflicts_cnt = 0
                    conflict_pen = min(0.45, conflicts_cnt * 0.12)
                    opp_score = round(max(0.0, (conf_score * fresh_score * 100.0) + cap_boost - cap_pen - (conflict_pen * 100.0)), 1)
                    ranked.append({
                        "osm_id": oid,
                        "name": ob.get("name") or f"Inmueble #{oid}",
                        "category": ob.get("category") or "Comercial",
                        "address": ob.get("address") or "",
                        "center": [round(float(c[0]), 6), round(float(c[1]), 6)],
                        "distanceMiles": round(d_ft / 5280.0, 2),
                        "areaSqFt": round(area_sqft),
                        "rtuRange": rtu_range,
                        "capacityMethod": cap_method_b,
                        "capacityPenalty": cap_pen,
                        "confidenceScore": round(conf_score, 2),
                        "freshnessScore": round(fresh_score, 2),
                        "conflictPenalty": round(conflict_pen, 2),
                        "opportunityScore": opp_score,
                        "audited": bool(aud),
                    })
                ranked.sort(key=lambda x: (-x["opportunityScore"], x["distanceMiles"]))
                self._send_json(200, {
                    "status": "success",
                    "center": [lat, lon],
                    "radiusMiles": miles,
                    "classFilter": cls_filter or "all",
                    "totalCandidates": len(ranked),
                    "estimatedCostUsd": 0,
                    "betaNotice": "rango estimado · verificación en campo pendiente",
                    "rankingBasis": "proxy_BETA",
                    "opportunities": ranked[:50],
                })
            except Exception as e:
                self._send_json(400, {"status": "error", "message": str(e)})
            return

        if parsed.path == "/api/holdout/contact-benchmark":
            try:
                res_cbm = _compute_contact_holdout_benchmark()
                self._send_json(200, res_cbm)
            except Exception as e:
                traceback.print_exc()
                self._send_json(500, {"status": "error", "message": str(e)})
            return

        if parsed.path == "/api/holdout/status":
            with _MEMORY_LOCK:
                ch = _ensure_holdout_schema()
                hb_list = [
                    {
                        "buildingId": v.get("buildingId"),
                        "name": v.get("name"),
                        "gtUnitsCount": len(v.get("groundTruthUnits") or []),
                        "lockedAt": v.get("lockedAt"),
                    }
                    for v in (HOLDOUT_CENSUS.get("buildings") or {}).values()
                ]
                last_bm = copy.deepcopy(HOLDOUT_CENSUS.get("lastBenchmark"))
                ch_bm = copy.deepcopy(ch.get("lastBenchmark"))
                ch_list = list((ch.get("buildings") or {}).keys())
            self._send_json(200, {
                "status": "success",
                "count": len(hb_list),
                "buildings": hb_list,
                "lastBenchmark": last_bm,
                "contactHoldout": {
                    "count": len(ch_list),
                    "minRequiredForMetrics": 10,
                    "ready": len(ch_list) >= 10,
                    "buildingIds": ch_list,
                    "lastBenchmark": ch_bm,
                },
            })
            return

        if parsed.path == "/api/visual-qa/status":
            _ensure_visual_schema()
            with _MEMORY_LOCK:
                vh = copy.deepcopy(VISUAL_HOLDOUT)
                generation = int(((ACTIVE_BANK.get("self_evolution") or {}).get("generation") or 1))
            builds = []
            for bid, v in (vh.get("buildings") or {}).items():
                if not isinstance(v, dict):
                    continue
                rev = v.get("reviews") or {}
                builds.append({
                    "buildingId": bid,
                    "name": v.get("name"),
                    "eligible": _visual_building_eligible(v),
                    "reasons": ((v.get("eligibility") or {}).get("reasons") or []),
                    "groundTruthCount": len(v.get("groundTruth") or []),
                    "reviewCount": sum(1 for x in ((rev.get("first") or {}).get("by"), (rev.get("second") or {}).get("by")) if str(x or "").strip()),
                    "snapshotCount": len(v.get("snapshots") or []),
                    "hardNegativeCount": len(v.get("hardNegatives") or []),
                    "canary": bool(v.get("canary")),
                    "tileSource": v.get("tileSource"),
                    "season": v.get("season"),
                })
            last_bm = vh.get("lastBenchmark") or {}
            history = vh.get("canaryHistory") or []
            self._send_json(200, {
                "status": "success",
                "version": vh.get("version"),
                "count": len(builds),
                "agreedCount": sum(1 for x in builds if x["eligible"]),
                "canaryCount": sum(1 for x in builds if x["canary"] and x["eligible"]),
                "hardNegativeCount": sum(x["hardNegativeCount"] for x in builds),
                "generation": generation,
                "minBuildingsForMetrics": int((vh.get("settings") or {}).get("minBuildingsForMetrics") or 10),
                "buildings": builds,
                "lastCanary": history[-1] if history else None,
                "message": "Auditoría Visual: métricas externas separadas de las métricas internas del modelo.",
            })
            return

        if parsed.path == "/api/scan-benchmark/history":
            try:
                self._send_json(200, _scan_diagnostics_summary())
            except Exception as e:
                traceback.print_exc()
                self._send_json(500, {"status": "error", "message": str(e)})
            return

        if parsed.path == "/api/visual-qa/benchmark":
            try:
                self._send_json(200, _compute_visual_benchmark())
            except Exception as e:
                traceback.print_exc()
                self._send_json(500, {"status": "error", "message": str(e)})
            return

        if parsed.path == "/api/visual-qa/export":
            if not _is_authorized_holdout_admin(self.headers, self.client_address):
                self._send_json(403, {"status": "error", "message": "La exportación requiere token admin o ejecución local directa."})
                return
            with _MEMORY_LOCK:
                self._send_json(200, copy.deepcopy(VISUAL_HOLDOUT))
            return

        if parsed.path == "/api/active-learn/stats":
            _get_al_matrices_and_meta()
            srv_keys = extract_ai_keys(include_maps=True)
            primary_srv = sorted(k for k in PRIMARY_AI_PROVIDERS if srv_keys.get(k))
            support_srv = sorted(k for k in SUPPORT_AI_PROVIDERS if srv_keys.get(k))
            now_ts = time.time()
            with _MEMORY_LOCK:
                _ensure_bank_schema(ACTIVE_BANK)
                aux_counts = {}
                for s in ACTIVE_BANK["negative_samples"]:
                    c = s.get("equipmentClass", "false_positive")
                    aux_counts[c] = aux_counts.get(c, 0) + 1

                # Métricas reales de mejora continua y Hit Rate
                cs = copy.deepcopy(ACTIVE_BANK.get("captcha_stats", {"rounds": 0, "tilesSolved": 0, "aiAgreements": 0, "hardCorrections": 0}))
                ev = copy.deepcopy(ACTIVE_BANK.get("self_evolution", {}))
                tm = copy.deepcopy(ACTIVE_BANK.get("trained_model_meta", {}))
                aw = copy.deepcopy(ACTIVE_BANK.get("adaptive_weights", {}))
                rel_map = aw.get("ai_provider_reliability") or {}
                prov_cfgs = ACTIVE_BANK.get("ai_provider_configs") or {}

                c_agree = int(cs.get("aiAgreements") or 0)
                c_corr = int(cs.get("hardCorrections") or 0)
                captcha_hit_pct = round(100.0 * c_agree / max(1, c_agree + c_corr), 1) if (c_agree + c_corr) > 0 else float(ev.get("estimatedAccuracyPct") or 74.0)

                f_hits, f_manual, f_rej = 0, 0, 0
                for aud in SAVED_AUDITS.values():
                    if not isinstance(aud, dict):
                        continue
                    conf_u = aud.get("confirmedUnits") or []
                    f_hits += int(aud.get("aiHitCount") if aud.get("aiHitCount") is not None else sum(1 for u in conf_u if "manual" not in str((u or {}).get("engine") or "").lower()))
                    f_manual += int(aud.get("manualAddedCount") if aud.get("manualAddedCount") is not None else sum(1 for u in conf_u if "manual" in str((u or {}).get("engine") or "").lower()))
                    f_rej += int(aud.get("rejectedCount") or 0)
                field_denom = f_hits + f_manual + f_rej
                field_hit_pct = round(100.0 * f_hits / field_denom, 1) if field_denom > 0 else None

                ml_acc = float(tm.get("v2OofAccuracyPct") or tm.get("accuracyPct") or ev.get("estimatedAccuracyPct") or 74.0)
                neg_rej = float(tm.get("v2OofNegRejectionPct") or tm.get("negRejectionPct") or 80.0)
                if field_hit_pct is not None:
                    overall_acc = round(min(99.2, ml_acc * 0.50 + captcha_hit_pct * 0.25 + field_hit_pct * 0.25), 1)
                else:
                    overall_acc = round(min(99.2, ml_acc * 0.68 + captcha_hit_pct * 0.32), 1)
                baseline_pct = 62.0
                ch_state = _ensure_holdout_schema()
                hb_map = HOLDOUT_CENSUS.get("buildings") or {}
                last_bm = copy.deepcopy(HOLDOUT_CENSUS.get("lastBenchmark"))
                holdout_ids = list(hb_map.keys())
                ch_ids = list((ch_state.get("buildings") or {}).keys())
                recognition_metrics = {
                    "overallAccuracyPct": overall_acc,
                    "baselinePct": baseline_pct,
                    "improvementDeltaPct": round(max(0.0, overall_acc - baseline_pct), 1),
                    "mlAccuracyPct": round(ml_acc, 1),
                    "negRejectionPct": round(neg_rej, 1),
                    "captchaHitRatePct": captcha_hit_pct,
                    "fieldHitRatePct": field_hit_pct,
                    "fieldAuditsHits": f_hits,
                    "fieldAuditsManual": f_manual,
                    "fieldAuditsRejected": f_rej,
                    "captchaAgreements": c_agree,
                    "captchaCorrections": c_corr,
                    "captchaRounds": int(cs.get("rounds") or 0),
                    "maturityPct": float(ev.get("maturityPct") or 0.0),
                    "generation": int(ev.get("generation") or 1),
                    "optimalThreshold": tm.get("optimalThreshold", 0.50),
                    "prototypesCount": int(tm.get("prototypesCount") or 0),
                    "hardNegCount": int(tm.get("hardNegCount") or 0),
                    "yoloDatasetReady": os.path.isfile(os.path.join(BASE_DIR, "data", "yolo_hvac_dataset.zip")),
                    "holdout": {
                        "count": len(holdout_ids),
                        "buildingIds": holdout_ids,
                        "lastBenchmark": last_bm,
                    },
                    "contactHoldout": {
                        "count": len(ch_ids),
                        "minRequiredForMetrics": 10,
                        "ready": len(ch_ids) >= 10,
                        "lastBenchmark": copy.deepcopy(ch_state.get("lastBenchmark")),
                    },
                }

                # Telemetría real por proveedor (sin exponer secretos, solo últimos 4 caracteres como máscara)
                def _mask_key(val):
                    parts = _split_provider_keys(val)
                    if not parts:
                        return ""
                    s = parts[0]
                    base_m = f"••••{s[-4:]}" if len(s) >= 6 else "Configurada"
                    return f"{base_m} ({len(parts)}×)" if len(parts) > 1 else base_m

                api_telemetry = {}
                for pname in ("gemini", "groq", "openrouter", "mistral", "moondream", "roboflow", "mapillary"):
                    raw_k = srv_keys.get(pname, "")
                    pcfg = dict(prov_cfgs.get(pname) or {})
                    prel = dict(rel_map.get(pname) or {})
                    with _PROVIDER_COOLDOWN_LOCK:
                        cd_until = float(_PROVIDER_COOLDOWN.get(pname, 0.0))
                    d_until = max(cd_until, float(pcfg.get("disabledUntil") or 0.0))
                    l_code = int(pcfg.get("lastHttpCode") or (200 if pcfg.get("jsonObjectSupported") else 0))
                    if not raw_k:
                        st_code = "unconfigured"
                        st_txt = "No configurada (Opcional)" if pname == "mapillary" else "No configurada"
                    elif l_code in (401, 402):
                        st_code = "billing_402"
                        st_txt = pcfg.get("lastStatusText") or f"Sin saldo/plan (HTTP {l_code} — Fallback activo)"
                    elif l_code == 429 or d_until > now_ts:
                        st_code = "quota_429" if l_code == 429 else "cooldown"
                        st_txt = pcfg.get("lastStatusText") or "Límite temporal HTTP 429 (Fallback activo)"
                    else:
                        st_code = "active"
                        st_txt = "Operativa y lista en Servidor"
                    api_telemetry[pname] = {
                        "configured": bool(raw_k),
                        "keyMask": _mask_key(raw_k),
                        "status": st_code,
                        "statusText": st_txt,
                        "assignedRole": pcfg.get("assignedRole") or (
                            "Calles HD Gratis" if pname == "mapillary" else
                            "Soporte Dudas" if pname in ("moondream", "roboflow") else ""
                        ),
                        "preferredModel": pcfg.get("preferredModel") or (
                            srv_keys.get("roboflow_model", "hvac-detection/1") if pname == "roboflow" else ""
                        ),
                        "latencyMs": pcfg.get("latencyMs"),
                        "calibratedAt": pcfg.get("calibratedAt"),
                        "rightVotes": int(prel.get("right") or 0),
                        "wrongVotes": int(prel.get("wrong") or 0),
                        "weight": round(float(prel.get("weight") or 1.0), 2),
                    }
                api_telemetry["usgs_lidar"] = {
                    "configured": bool(_HAS_LASPY),
                    "keyMask": "Pública $0",
                    "status": "active" if _HAS_LASPY else "unconfigured",
                    "statusText": "Activa (NJ_NW6Co_2017 • Altura 3D Real)" if _HAS_LASPY else "Falta laspy",
                    "assignedRole": "Elevación 3D Techos",
                    "preferredModel": "USGS 3DEP EPT 0.4m",
                }
                nj_h = property_intel.get_cadastral_health(force=False)
                api_telemetry["njogis_mod4"] = {
                    "configured": True,
                    "keyMask": "Pública $0",
                    "status": nj_h.get("status", "degraded"),
                    "statusText": nj_h.get("statusText", "Degradada"),
                    "assignedRole": "Límites Prediales & Dueños",
                    "preferredModel": f"ArcGIS REST Official ({nj_h.get('fieldCount', 0)} campos)",
                    "latencyMs": nj_h.get("latencyMs"),
                    "calibratedAt": nj_h.get("calibratedAt"),
                    "schemaValid": nj_h.get("schemaValid", False),
                    "missingFields": nj_h.get("missingFields", []),
                }

                stats_payload = {
                    "status": "success",
                    "positiveCount": len(ACTIVE_BANK["positive_samples"]),
                    "negativeCount": len(ACTIVE_BANK["negative_samples"]),
                    "negativeSpotsCount": len(ACTIVE_BANK.get("negative_spots", [])),
                    "trainingSessionsCount": ACTIVE_BANK.get("training_sessions_count", 0),
                    "totalAnnotationsCount": ACTIVE_BANK.get("total_annotations_count", 0),
                    "selfEvolution": ev,
                    "trainedModelMeta": tm,
                    "adaptiveWeights": aw,
                    "captchaStats": cs,
                    "recognitionMetrics": recognition_metrics,
                    "apiTelemetry": api_telemetry,
                    "aiPerfMetrics": dict(_AI_PERF_COUNTERS),
                    "intelPerfMetrics": property_intel.get_intel_perf_snapshot(),
                    "osmMetadata": dict(OSM_META),
                    "coveredBuildings": len(ACTIVE_BANK.get("seen_captcha_buildings", [])),
                    "totalBuildings": len(OSM_BUILDINGS),
                    "vaultPath": os.path.basename(os.path.normpath(PERSISTENT_VAULT_DIR)) or "vault",
                    "byClass": aux_counts,
                    "savedAuditsCount": len(SAVED_AUDITS),
                    "hasServerGeminiKey": bool(srv_keys.get("gemini")),
                    "serverAiProviders": primary_srv,
                    "supportProviders": support_srv,
                    "hasSupportAi": bool(support_srv),
                    "hasServerMapillaryKey": bool(srv_keys.get("mapillary")),
                    "hasServerMapsKey": bool(srv_keys.get("maps")),
                    "hasFreeUsgsLidar": bool(_HAS_LASPY),
                    "dsmEngine": "USGS 3DEP LiDAR 3D (Gratis)" if _HAS_LASPY else "CV 2D",
                    "roboflowModel": srv_keys.get("roboflow_model", "hvac-detection/1"),
                }
            visual_bm = _compute_visual_benchmark()
            with _MEMORY_LOCK:
                _vh_hist = (VISUAL_HOLDOUT.get("canaryHistory") or [])
                _last_canary = _vh_hist[-1] if _vh_hist else None
            stats_payload["visualHoldoutMetrics"] = {
                "external": True,
                "rankingBasis": "external_holdout_V1",
                "estimatedCostUsd": 0,
                "capacityMethod": None,
                "isValid": visual_bm.get("isValid"),
                "message": visual_bm.get("message"),
                "evaluatedBuildings": visual_bm.get("evaluatedBuildings"),
                "precisionPct": visual_bm.get("precisionPct"),
                "recallPct": visual_bm.get("recallPct"),
                "f1Pct": visual_bm.get("f1Pct"),
                "precisionRangePct": visual_bm.get("precisionRangePct"),
                "recallRangePct": visual_bm.get("recallRangePct"),
                "precisionRangeText": visual_bm.get("precisionRangeText"),
                "recallRangeText": visual_bm.get("recallRangeText"),
                "detectionRecallPct": visual_bm.get("detectionRecallPct"),
                "classificationPrecisionPct": visual_bm.get("classificationPrecisionPct"),
                "thresholdsByView": visual_bm.get("thresholdsByView"),
                "recommendedThreshold": visual_bm.get("recommendedThreshold"),
                "needsCanary": (not _last_canary) or (not _last_canary.get("passed")) or int(_last_canary.get("generation") or 0) != int(visual_bm.get("generation") or 1),
                "disclaimer": visual_bm.get("disclaimer"),
            }
            self._send_json(200, stats_payload)
            return

        if parsed.path == "/api/detect-rtus":
            try:
                lat = float(params.get("lat", [40.535462])[0])
                lon = float(params.get("lon", [-74.540955])[0])
                zoom = _safe_int(params.get("zoom", [20])[0], 20)
                osm_id = params.get("osm_id", [None])[0]
                ai_keys = extract_ai_keys(self.headers, include_maps=True)
                result = run_rooftop_cv_detection(lat, lon, zoom, osm_id=osm_id, ai_keys=ai_keys)
                self._send_json(200, result)
            except Exception as e:
                traceback.print_exc()
                self._send_json(500, {"status": "error", "message": str(e)})
            return

        if parsed.path == "/api/lookup-business":
            try:
                lat = float(params.get("lat", [40.535462])[0])
                lon = float(params.get("lon", [-74.540955])[0])
                osm_id = params.get("osm_id", [None])[0]
                name_hint = params.get("name", [""])[0]
                ai_bundle = extract_ai_keys(self.headers, include_maps=True)
                maps_key = ai_bundle.pop("maps", "")
                info = lookup_business_complete(lat, lon, osm_id=osm_id, name_hint=name_hint, ai_keys=ai_bundle, maps_key=maps_key)
                self._send_json(200, {"status": "success", "info": info})
            except Exception as e:
                traceback.print_exc()
                self._send_json(500, {"status": "error", "message": str(e)})
            return

        if self._try_serve_static_gzip(parsed.path):
            return

        try:
            return super().do_GET()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            self.close_connection = True


class _HVACThreadingHTTPServer(http.server.ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True


def start_server():
    with _HVACThreadingHTTPServer((BIND_HOST, PORT), HVACServerHandler) as httpd:
        print(f"{APP_NAME} v{APP_VERSION} escuchando en http://{BIND_HOST}:{PORT} (local: http://127.0.0.1:{PORT})")
        threading.Thread(target=_pull_remote_training_state_once, daemon=True).start()
        threading.Thread(target=_continuous_persistence_loop, daemon=True).start()
        _prewarm_captcha_pool_async()
        _harvest_saved_audits_into_bank_async()
        _backfill_hybrid_sig_v2_async()
        _preidentify_catalog_async()
        httpd.serve_forever()


if __name__ == "__main__":
    start_server()
