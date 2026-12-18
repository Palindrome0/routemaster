import math

def predict_fog_severity(visibility_m, humidity=None, temp_c=None, hour_ist=12.0, wind_speed=None):
    """Lightweight deterministic/probabilistic fog severity classifier aligned with IMD visibility bands."""
    vis = 4000.0 if visibility_m is None else float(visibility_m)
    hum = 60.0 if humidity is None else float(humidity)
    wind = 8.0 if wind_speed is None else float(wind_speed)
    is_night = (hour_ist >= 21.0 or hour_ist <= 8.0)

    # Fog probability score (0..1) combining visibility, humidity, calm wind, and night cooling
    score = 0.0
    if vis < 200:
        score = 0.96
    elif vis < 500:
        score = 0.80
    elif vis < 1000:
        score = 0.58
    elif hum >= 88 and is_night and wind <= 6:
        score = 0.42
    elif hum >= 82 and is_night:
        score = 0.25
    else:
        score = max(0.02, min(0.18, (hum - 50) / 300.0 + (0.08 if is_night else 0.0)))

    if vis < 200:
        label = "DENSE"
    elif vis < 500:
        label = "MODERATE"
    elif vis < 1000 or (hum >= 85 and is_night):
        label = "MIST"
    else:
        label = "CLEAR"

    return {
        "label": label,
        "fog_prob": round(float(score), 3),
        "is_foggy": label in ("DENSE", "MODERATE"),
    }
