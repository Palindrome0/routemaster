import json
import os
import time
from datetime import datetime, timedelta, timezone

try:
    from .trip_engine import SEED_STATIONS, LIVE_CACHE, get_weather_batch
    from .delay_model import predict_delay_distribution
except ImportError:
    from trip_engine import SEED_STATIONS, LIVE_CACHE, get_weather_batch
    from delay_model import predict_delay_distribution

IST = timezone(timedelta(hours=5, minutes=30))
STALE_THRESHOLD_MIN = 20


def classify_fog_severity(w):
    if not w:
        return "UNKNOWN"
    vis = w.get("visibility_m")
    hum = w.get("humidity")
    if vis is not None:
        if vis < 200:
            return "DENSE"
        if vis < 500:
            return "MODERATE"
        if vis < 1000:
            return "MIST"
    if w.get("foggy"):
        return "MODERATE"
    if hum is not None and hum >= 85:
        return "MIST"
    return "CLEAR"


def _scan_stale_feeds():
    stale = []
    if not os.path.exists(LIVE_CACHE):
        return stale
    now = int(time.time())
    for fname in sorted(os.listdir(LIVE_CACHE)):
        if not fname.endswith(".json"):
            continue
        path = os.path.join(LIVE_CACHE, fname)
        try:
            with open(path) as f:
                saved = json.load(f)
            age_min = max(0, round((now - int(saved.get("_fetched_ts", now))) / 60))
            data = saved.get("data") or {}
            if data.get("isLive") and age_min >= STALE_THRESHOLD_MIN:
                stale.append({
                    "train_number": str(data.get("trainNumber") or fname.replace(".json", "")),
                    "train_name": data.get("trainName") or fname.replace(".json", ""),
                    "age_min": age_min,
                    "delay_min": int(data.get("delayMinutes") or 0),
                })
        except Exception:
            continue
    return stale


def build_ops_snapshot(station_codes=None):
    now_ist = datetime.now(IST)
    stations = SEED_STATIONS
    if station_codes:
        want = {c.upper().strip() for c in station_codes if c}
        stations = [s for s in SEED_STATIONS if s["code"] in want] or SEED_STATIONS

    wx_map = get_weather_batch(stations)
    corridor_rows = []
    raw_alerts = []

    for st in stations:
        code = st["code"]
        w = wx_map.get(code) or {}
        sev = classify_fog_severity(w)
        vis = w.get("visibility_m")
        fog_cnt = 2 if sev == "DENSE" else (1 if sev in ("MODERATE", "MIST") else 0)

        p1 = predict_delay_distribution({
            "station_code": code,
            "hour_ist": now_ist.hour + now_ist.minute / 60.0,
            "sched_dow": now_ist.weekday(),
            "current_delay_min": 0.0,
            "fog_count": fog_cnt,
            "min_vis_m": vis if vis is not None else 4000,
            "humidity": w.get("humidity"),
            "temperature": w.get("temp_c"),
            "wind_speed": w.get("wind_speed"),
            "is_live": False,
        }, is_leg2=False)

        p2 = predict_delay_distribution({
            "station_code": code,
            "hour_ist": now_ist.hour + now_ist.minute / 60.0,
            "sched_dow": now_ist.weekday(),
            "current_delay_min": 0.0,
            "fog_count": fog_cnt,
            "min_vis_m": vis if vis is not None else 4000,
            "humidity": w.get("humidity"),
            "temperature": w.get("temp_c"),
            "wind_speed": w.get("wind_speed"),
            "is_live": False,
        }, is_leg2=True)

        l1_ext = round(float(p1.get("extra_delay_min") or 0), 1)
        l2_ext = round(float(p2.get("extra_delay_min") or 0), 1)
        cascade_score = round(l1_ext + l2_ext, 1)

        corridor_rows.append({
            "code": code,
            "name": st["name"],
            "visibility_m": vis,
            "temp_c": w.get("temp_c"),
            "weather_label": w.get("label") or "Unknown",
            "fog_severity": sev,
            "leg1_extra_min": l1_ext,
            "leg2_extra_min": l2_ext,
            "cascade_delay_min": cascade_score,
            "risk_level": p1.get("risk_level") or "LOW",
        })

        if sev in ("DENSE", "MODERATE"):
            raw_alerts.append({
                "key": f"FOG:{code}",
                "type": "FOG_RISK",
                "severity": "SEVERE" if sev == "DENSE" else "HIGH",
                "station": code,
                "title": f"{sev.title()} fog at {st['name']} ({code})",
                "detail": f"Visibility {vis if vis is not None else 'low'}m · est. +{l1_ext}m Leg 1 / +{l2_ext}m Leg 2 cascade.",
            })

    stale_feeds = _scan_stale_feeds()
    for sf in stale_feeds:
        raw_alerts.append({
            "key": f"STALE:{sf['train_number']}",
            "type": "STALE_FEED",
            "severity": "MODERATE",
            "station": None,
            "title": f"Stale live feed: {sf['train_number']} ({sf['age_min']}m old)",
            "detail": f"{sf['train_name']} cached live snapshot exceeds {STALE_THRESHOLD_MIN}m threshold (last delay {sf['delay_min']}m).",
        })

    # Deduplicate alerts by key, keep highest severity first
    sev_rank = {"SEVERE": 0, "HIGH": 1, "MODERATE": 2, "LOW": 3}
    dedup = {}
    for a in raw_alerts:
        dedup[a["key"]] = a
    alerts = sorted(dedup.values(), key=lambda x: sev_rank.get(x["severity"], 9))

    corridor_rows.sort(
        key=lambda r: (
            {"DENSE": 0, "MODERATE": 1, "MIST": 2, "CLEAR": 3, "UNKNOWN": 4}.get(r["fog_severity"], 5),
            -r["cascade_delay_min"],
        )
    )

    return {
        "generated_at_ist": now_ist.isoformat(),
        "summary": {
            "stations_monitored": len(corridor_rows),
            "foggy_stations": sum(1 for r in corridor_rows if r["fog_severity"] in ("DENSE", "MODERATE", "MIST")),
            "stale_feeds": len(stale_feeds),
            "active_alerts": len(alerts),
        },
        "alerts": alerts,
        "corridor": corridor_rows,
        "stale_feeds": stale_feeds,
    }
