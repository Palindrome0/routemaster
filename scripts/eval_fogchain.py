import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend.delay_model import predict_delay_distribution
from backend.trip_engine import _compute_transfer, model_conn_prob

IST = timezone(timedelta(hours=5, minutes=30))

SCENARIOS = [
    {"name": "Clear day (live)", "vis": 6000, "hum": 45, "fog_cnt": 0, "hour": 14.0, "is_live": True, "d1": 15.0, "d2": 0.0, "gap": 30},
    {"name": "Clear night (live)", "vis": 4000, "hum": 60, "fog_cnt": 0, "hour": 23.0, "is_live": True, "d1": 20.0, "d2": 0.0, "gap": 25},
    {"name": "Humid night (live)", "vis": 1400, "hum": 90, "fog_cnt": 0, "hour": 23.5, "is_live": True, "d1": 35.0, "d2": 0.0, "gap": 20},
    {"name": "Moderate fog (live)", "vis": 600, "hum": 88, "fog_cnt": 1, "hour": 23.5, "is_live": True, "d1": 60.0, "d2": 0.0, "gap": 0},
    {"name": "Dense fog (live)", "vis": 120, "hum": 97, "fog_cnt": 2, "hour": 2.0, "is_live": True, "d1": 60.0, "d2": 0.0, "gap": 0},
    {"name": "Dense fog (not live)", "vis": 120, "hum": 97, "fog_cnt": 2, "hour": 2.0, "is_live": False, "d1": 0.0, "d2": 0.0, "gap": 20},
]

def run_eval():
    base = datetime(2026, 12, 18, 22, 30, tzinfo=IST)
    rows = []
    print(f"{'Scenario':22s} | {'Model':24s} | {'L1 +ext':7s} | {'L2 +ext':7s} | {'Margin':6s} | {'Catch%':6s} | {'Risk'}")
    print("-" * 98)
    for sc in SCENARIOS:
        p1 = predict_delay_distribution({
            "train_number": "13009", "station_code": "SHG",
            "hour_ist": sc["hour"], "sched_dow": 4,
            "current_delay_min": sc["d1"], "dist_left_km": 90.0,
            "fog_count": sc["fog_cnt"], "min_vis_m": sc["vis"],
            "humidity": sc["hum"], "temperature": 11.0, "wind_speed": 4.0,
            "is_live": sc["is_live"],
        }, is_leg2=False)
        p2 = predict_delay_distribution({
            "train_number": "14017", "station_code": "SHG",
            "hour_ist": sc["hour"], "sched_dow": 4,
            "current_delay_min": sc["d2"],
            "fog_count": sc["fog_cnt"], "min_vis_m": sc["vis"],
            "humidity": sc["hum"], "temperature": 11.0, "wind_speed": 4.0,
            "is_live": sc["is_live"],
        }, is_leg2=True)

        l1_eta = base + timedelta(minutes=sc["d1"] + round(p1.get("extra_delay_min") or 0))
        l2_dep = base + timedelta(minutes=sc["d1"] + sc["gap"] + round(p2.get("extra_delay_min") or 0))
        tc = _compute_transfer(l1_eta, l2_dep, "6", "6", "SHG", sc["fog_cnt"] > 0)
        cp, _ = model_conn_prob(l1_eta, l2_dep, tc["required_transfer_min"], p1["sigma_min"], p2["sigma_min"])

        row = {
            "scenario": sc["name"],
            "model": p1.get("model"),
            "leg1_pred_min": round(float(p1.get("predicted_delay_min") or 0), 1),
            "leg1_extra_min": round(float(p1.get("extra_delay_min") or 0), 1),
            "leg1_risk": p1.get("risk_level"),
            "leg2_pred_min": round(float(p2.get("predicted_delay_min") or 0), 1),
            "leg2_extra_min": round(float(p2.get("extra_delay_min") or 0), 1),
            "margin_min": tc["rail_margin_min"],
            "catch_prob_pct": cp,
        }
        rows.append(row)
        print(
            f"{sc['name']:22s} | {str(p1.get('model')):24s} | "
            f"+{row['leg1_extra_min']:5.1f}m | +{row['leg2_extra_min']:5.1f}m | "
            f"{row['margin_min']:+5d}m | {row['catch_prob_pct']:5d}% | {row['leg1_risk']}"
        )

    registry = {
        "active_model": rows[0]["model"] if rows else "unknown",
        "evaluated_at_ist": datetime.now(IST).isoformat(),
        "weather_gate": {
            "visibility_m_lt": 1000,
            "fog_count_gt": 0,
            "humid_night": {"humidity_gte": 85, "hours_ist": "21:00-08:00"},
        },
        "symmetric_leg2_shift": True,
        "scenarios": rows,
    }
    out_path = Path("model_registry/metadata.json")
    out_path.write_text(json.dumps(registry, indent=2))
    print(f"\nSaved registry metadata to {out_path}")

if __name__ == "__main__":
    run_eval()
