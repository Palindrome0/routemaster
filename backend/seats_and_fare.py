import json
import os
import time
import requests

BASE_URL = "https://api.railradar.in/v1"
CACHE_DIR = os.path.join("data", "raw", "cache", "seats")
TTL_SEC = 900
LOCKOUT_SEC = 3600
IRCTC_URL = "https://www.irctc.co.in"
VALID_CLASSES = {"1A", "2A", "3A", "3E", "CC", "EC", "SL", "2S"}
VALID_QUOTAS = {"GN", "TQ", "PT", "LD", "SS"}
_PLAN_LOCK_UNTIL = 0

def _read_cache(path):
    if not os.path.exists(path):
        return None
    try:
        with open(path) as f:
            obj = json.load(f)
        if time.time() - obj.get("_ts", 0) < TTL_SEC:
            return obj.get("data")
    except Exception:
        return None
    return None

def _write_cache(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump({"_ts": int(time.time()), "data": data}, f)

def _extract_error(r):
    try:
        eb = r.json()
        err = eb.get("error")
        if isinstance(err, dict):
            return err.get("code") or "", err.get("message") or ""
        return "", str(eb.get("message") or err or "")
    except Exception:
        return "", r.text.strip()[:160]

def _api_get(path, params):
    global _PLAN_LOCK_UNTIL
    key = os.getenv("RAILRADAR_API_KEY", "").strip()
    if not key:
        return None, "Missing RAILRADAR_API_KEY"
    try:
        r = requests.get(
            f"{BASE_URL}{path}",
            params=params,
            headers={"Authorization": f"Bearer {key}"},
            timeout=15,
        )
        if r.status_code == 429:
            return None, "RailRadar quota limit reached (HTTP 429)"
        if r.status_code != 200:
            code, msg = _extract_error(r)
            if code == "PLAN_UPGRADE_REQUIRED" or r.status_code == 403:
                _PLAN_LOCK_UNTIL = time.time() + LOCKOUT_SEC
                return None, "Live seat & fare check requires a paid RailRadar plan — check IRCTC directly."
            return None, f"RailRadar HTTP {r.status_code}{': ' + msg if msg else ''}"
        body = r.json()
        return body.get("data", body), None
    except Exception as e:
        return None, str(e)

def _pick_status(d):
    if not isinstance(d, dict):
        return "Check IRCTC"
    for k in ("currentStatus", "availability", "status", "prediction"):
        v = d.get(k)
        if isinstance(v, str) and v.strip():
            return v.strip()
    rows = d.get("availabilityList") or d.get("forecast") or d.get("days") or d.get("dates")
    if isinstance(rows, list) and rows:
        first = rows[0] if isinstance(rows[0], dict) else {}
        return str(first.get("status") or first.get("availability") or first.get("currentStatus") or "Check IRCTC")
    return "Check IRCTC"

def _pick_fare(d):
    if not isinstance(d, dict):
        return None
    for k in ("totalFare", "fare", "total", "totalAmount"):
        v = d.get(k)
        if isinstance(v, (int, float)):
            return int(round(v))
    return None

def check_seats_and_fare(train_num, src, dst, journey_date, class_code="3A", quota_code="GN", include_fare=False, refresh=False):
    num = str(train_num).strip()
    s_code, d_code = src.upper().strip(), dst.upper().strip()
    cls = class_code.upper().strip() if class_code else "3A"
    qta = quota_code.upper().strip() if quota_code else "GN"
    if cls not in VALID_CLASSES:
        return {"ok": False, "error": f"Unsupported class {cls}", "fallback_url": IRCTC_URL}
    if qta not in VALID_QUOTAS:
        return {"ok": False, "error": f"Unsupported quota {qta}", "fallback_url": IRCTC_URL}
    if os.getenv("RAILRADAR_SEATS_ENABLED", "0") != "1":
        return {
            "ok": False,
            "plan_locked": True,
            "error": "Live seat & fare API disabled on free plan — check availability on IRCTC.",
            "fallback_url": IRCTC_URL,
        }
    if time.time() < _PLAN_LOCK_UNTIL:
        return {
            "ok": False,
            "plan_locked": True,
            "error": "Live seat & fare check requires a paid RailRadar plan — check IRCTC directly.",
            "fallback_url": IRCTC_URL,
        }
    cpath = os.path.join(CACHE_DIR, f"{num}_{s_code}_{d_code}_{journey_date}_{cls}_{qta}.json")
    if not refresh:
        cached = _read_cache(cpath)
        if cached:
            return {**cached, "cached": True}
    params = {
        "source": s_code,
        "destination": d_code,
        "journeyDate": journey_date,
        "classCode": cls,
        "quotaCode": qta,
    }
    seat_data, err = _api_get(f"/trains/{num}/seats", params)
    if err:
        return {"ok": False, "error": err, "fallback_url": IRCTC_URL}
    fare_val = None
    if include_fare:
        f_data, _ = _api_get(f"/trains/{num}/fare", params)
        fare_val = _pick_fare(f_data)
    res = {
        "ok": True,
        "train_number": num,
        "source": s_code,
        "destination": d_code,
        "journey_date": journey_date,
        "class_code": cls,
        "quota_code": qta,
        "status_label": _pick_status(seat_data),
        "fare_inr": fare_val,
        "note": "Third-party estimate via RailRadar; confirm on IRCTC before boarding.",
        "cached": False,
    }
    _write_cache(cpath, res)
    return res
