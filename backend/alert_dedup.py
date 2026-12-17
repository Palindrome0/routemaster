from backend.bailout_router import TRANSFER_MIN

def evaluate_connection_risk(
    leg1_arr_min,
    leg2_dep_min,
    junction,
    visibility_m=5000,
    feed_staleness_min=0,
    last_alert_ts=None,
    last_alert_level=None,
    now_ts=0,
    cooldown_sec=600,
    platform_change=True
):
    buf = TRANSFER_MIN.get(junction, {"rail": 15, "road": 20})["rail"]
    required_transfer = buf if platform_change else max(5, buf // 2)

    dep = leg2_dep_min
    while dep < leg1_arr_min - 360:
        dep += 1440

    raw_buffer = dep - leg1_arr_min
    effective_margin = raw_buffer - required_transfer

    fog_penalty = 0
    if visibility_m is not None:
        if visibility_m < 200:
            fog_penalty = 20
        elif visibility_m < 500:
            fog_penalty = 12
        elif visibility_m < 1000:
            fog_penalty = 6

    staleness_penalty = min(20, max(0, feed_staleness_min) * 0.8)
    confidence = max(0.35, round(1.0 - (feed_staleness_min / 60.0), 2))

    risk_score = 50 - (effective_margin * 2.5) + fog_penalty + staleness_penalty
    risk_pct = max(0, min(100, round(risk_score)))

    if risk_pct >= 75:
        level = "HIGH"
    elif risk_pct >= 45:
        level = "MEDIUM"
    else:
        level = "LOW"

    should_send = False
    reason = "NO_ACTION"

    if level in ("MEDIUM", "HIGH"):
        in_cooldown = last_alert_ts is not None and (now_ts - last_alert_ts) < cooldown_sec
        escalated = last_alert_level != "HIGH" and level == "HIGH"
        if escalated:
            should_send = True
            reason = "ESCALATED_TO_HIGH"
        elif in_cooldown and last_alert_level == level:
            should_send = False
            reason = "SUPPRESSED_COOLDOWN"
        elif feed_staleness_min > 30 and level == "MEDIUM":
            should_send = False
            reason = "HELD_STALE_FEED"
        else:
            should_send = True
            reason = "RISK_THRESHOLD_CROSSED"

    return {
        "junction": junction,
        "raw_buffer_min": raw_buffer,
        "required_transfer_min": required_transfer,
        "effective_margin_min": effective_margin,
        "visibility_m": visibility_m,
        "feed_staleness_min": feed_staleness_min,
        "confidence": confidence,
        "risk_pct": risk_pct,
        "level": level,
        "should_send_alert": should_send,
        "reason": reason
    }
