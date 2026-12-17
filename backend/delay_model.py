import math
import os

FEATURE_KEYS = (
    "dist_left_km",
    "current_delay_min",
    "fog_count",
    "min_vis_m",
    "staleness_min",
    "hour_ist",
    "is_live",
)

def predict_delay_distribution(features, is_leg2=False):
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

def connection_probability(eta_dt, dep_dt, req_transfer_min, sigma1_min, sigma2_min):
    mu = (dep_dt - eta_dt).total_seconds() / 60.0 - req_transfer_min
    sigma = max(4.0, math.sqrt(sigma1_min ** 2 + sigma2_min ** 2))
    prob = 0.5 * (1.0 + math.erf(mu / (sigma * math.sqrt(2.0))))
    return max(0, min(100, round(prob * 100))), round(sigma, 1)

def ml_artifact_path():
    return os.getenv("DELAY_MODEL_PATH", "models/fog_delay_model.joblib")
