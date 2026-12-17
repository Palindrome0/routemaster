from datetime import timedelta

MAX_BAILOUT_KM = 50.0
MAX_BAILOUT_RESTRICTED_KM = 35.0
MAX_DIRECT_BUS_KM = 100.0
MAX_DIRECT_TAXI_KM = 150.0

def is_overnight(dt):
    return dt is not None and (dt.hour >= 23 or dt.hour < 5)

def evaluate_road_bailout(mode, distance_km, drive_min, exit_dt, leg2_dep_dt, foggy=False):
    if distance_km is None or drive_min is None or not exit_dt or not leg2_dep_dt:
        return {"feasible": False, "reason": "Missing route data"}
    night = is_overnight(exit_dt)
    cap_km = MAX_BAILOUT_RESTRICTED_KM if (night or foggy) else MAX_BAILOUT_KM
    if distance_km > cap_km:
        return {"feasible": False, "reason": f"{distance_km:.1f} km exceeds {cap_km:.0f} km limit"}
    m = mode.upper()
    if m == "BUS":
        if night:
            return {"feasible": False, "reason": "No reliable overnight bus"}
        overhead = 10 + (25 if foggy else 15) + 10
        buffer_req = 30
    elif m == "TAXI":
        overhead = (15 if night else 10) + 5
        buffer_req = 30 if foggy else 20
    else:
        return {"feasible": False, "reason": "Unknown mode"}
    eff_arr = exit_dt + timedelta(minutes=drive_min + overhead)
    margin = round((leg2_dep_dt - eff_arr).total_seconds() / 60.0)
    if margin < buffer_req:
        return {"feasible": False, "reason": f"Only {margin}m left (need {buffer_req}m buffer)"}
    return {
        "feasible": True,
        "reason": f"{margin}m buffer after {overhead}m transfer",
        "effective_arr": eff_arr,
        "margin_min": margin,
        "overhead_min": overhead,
        "buffer_required_min": buffer_req,
    }

def direct_road_allowed(mode, distance_km, ref_dt=None):
    if distance_km is None:
        return False
    m = mode.upper()
    if m == "BUS":
        return distance_km <= MAX_DIRECT_BUS_KM and not is_overnight(ref_dt)
    if m == "TAXI":
        return distance_km <= MAX_DIRECT_TAXI_KM
    return False

def should_scan_alt_hubs(primary_trains, best_prob=None):
    if not primary_trains:
        return True
    if best_prob is not None and best_prob < 70:
        return True
    return False

def rank_hubs(hub_entries):
    scored = []
    for h in hub_entries:
        viable = [
            t for t in h.get("trains", [])
            if (t.get("catch_prob_pct") is not None and t["catch_prob_pct"] >= 65)
            or (t.get("catch_prob_pct") is None and t.get("can_make", False))
        ]
        viable.sort(key=lambda t: t.get("dest_arr_dt") or t["dep_dt"])
        best_t = viable[0] if viable else None
        key = (
            0 if best_t else 1,
            (best_t.get("dest_arr_dt") or best_t["dep_dt"]).timestamp() if best_t else float("inf"),
            -len(viable),
            -len(h.get("trains", [])),
        )
        scored.append((key, {**h, "viable_trains": viable, "backup_count": len(viable)}))
    scored.sort(key=lambda x: x[0])
    return [item for _, item in scored]
