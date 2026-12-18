import math
import os
from pathlib import Path

FEATURE_KEYS = (
    "dist_left_km",
    "current_delay_min",
    "fog_count",
    "min_vis_m",
    "staleness_min",
    "hour_ist",
    "is_live",
)

_PREDICTOR = None
_PREDICTOR_TRIED = False


def _get_predictor():
    global _PREDICTOR, _PREDICTOR_TRIED
    if not _PREDICTOR_TRIED:
        _PREDICTOR_TRIED = True
        model_path = Path(ml_artifact_path())
        lookup_path = Path(os.getenv("FOGCHAIN_LOOKUP_PATH", "data/ml/models/fogchain_india_v1.lookup.json"))
        if model_path.exists() and lookup_path.exists():
            try:
                from backend.fogchain_predictor import FogChainPredictor
                _PREDICTOR = FogChainPredictor(model_path=model_path, lookup_path=lookup_path)
            except Exception:
                _PREDICTOR = None
    return _PREDICTOR


def _baseline(features, is_leg2=False):
    if is_leg2:
        fog_count = int(features.get("fog_count") or 0)
        is_live = bool(features.get("is_live", False))
        sigma = 4.0 + (2.5 * fog_count) + (0.0 if is_live else 8.0)
        return {"extra_delay_min": 0.0, "sigma_min": round(sigma, 1), "model": "physics_baseline_v1"}
    d_km = float(features["dist_left_km"]) if features.get("dist_left_km") is not None else 120.0
    fog_count = int(features.get("fog_count") or 0)
    staleness = float(features.get("staleness_min") or 0.0)
    min_vis = features.get("min_vis_m")
    hour = features.get("hour_ist")
    is_live = bool(features.get("is_live", False))
    sigma = 3.0 + (0.04 * min(d_km, 800.0)) + (fog_count * 4.5) + (staleness * 0.35)
    if not is_live:
        sigma += 8.0
    if min_vis is not None and min_vis < 200 and hour is not None and (hour >= 22 or hour <= 7):
        sigma += 4.0
    return {"extra_delay_min": 0.0, "sigma_min": round(sigma, 1), "model": "physics_baseline_v1"}


def predict_delay_distribution(features, is_leg2=False):
    base = _baseline(features, is_leg2=is_leg2)
    pred_engine = _get_predictor()
    train_number = features.get("train_number")
    station_code = features.get("station_code")
    if pred_engine is None or not train_number or not station_code:
        return base

    curr_delay = features.get("current_delay_min")
    res = pred_engine.predict_stop(
        train_number=str(train_number),
        station_code=str(station_code),
        seq=int(features.get("seq") or 1),
        category=str(features.get("category") or "UNK"),
        sched_hour=float(features.get("hour_ist") if features.get("hour_ist") is not None else 12.0),
        sched_dow=int(features.get("sched_dow") or 0),
        prev_delay=float(curr_delay) if curr_delay is not None else None,
        visibility_m=features.get("min_vis_m"),
        humidity=features.get("humidity"),
        temperature=features.get("temperature"),
        wind_speed=features.get("wind_speed"),
    )
    pred_total = float(res["predicted_delay_min"])
    extra = max(0.0, pred_total - float(curr_delay)) if curr_delay is not None else max(0.0, pred_total)
    sigma = max(base["sigma_min"], min(90.0, 0.35 * float(res["historical_p90_min"])))
    return {
        "extra_delay_min": round(extra, 1),
        "predicted_delay_min": round(pred_total, 1),
        "sigma_min": round(sigma, 1),
        "risk_level": res["risk_level"],
        "model": "fogchain_xgb_india_v2",
    }


def connection_probability(eta_dt, dep_dt, req_transfer_min, sigma1_min, sigma2_min):
    mu = (dep_dt - eta_dt).total_seconds() / 60.0 - req_transfer_min
    sigma = max(4.0, math.sqrt(sigma1_min ** 2 + sigma2_min ** 2))
    prob = 0.5 * (1.0 + math.erf(mu / (sigma * math.sqrt(2.0))))
    return max(0, min(100, round(prob * 100))), round(sigma, 1)


def ml_artifact_path():
    return os.getenv("DELAY_MODEL_PATH", "data/ml/models/fogchain_xgb_india_v1.json")
