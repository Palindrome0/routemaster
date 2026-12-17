import json
import os
import time
import boto3
from backend.cascade_solver import normalize_trains, solve_cascade
from backend.bailout_router import find_bailout_route
from backend.alert_dedup import evaluate_connection_risk

DATA_PATH = os.getenv("CORRIDOR_DATA_PATH", "data/raw/corridor.json")
SNS_TOPIC_ARN = os.getenv("SNS_TOPIC_ARN")
_CACHE = None

def load_data():
    global _CACHE
    if _CACHE is None:
        with open(DATA_PATH) as f:
            _CACHE = json.load(f)
    return _CACHE

def parse_body(event):
    body = event.get("body")
    if isinstance(body, str):
        return json.loads(body) if body else {}
    return body or event

def response(code, payload):
    return {
        "statusCode": code,
        "headers": {
            "Content-Type": "application/json",
            "Access-Control-Allow-Origin": "*",
            "Access-Control-Allow-Headers": "Content-Type",
            "Access-Control-Allow-Methods": "GET,POST,OPTIONS"
        },
        "body": json.dumps(payload)
    }

def maybe_publish_sns(subject, message):
    if not SNS_TOPIC_ARN:
        return False
    sns = boto3.client("sns")
    sns.publish(TopicArn=SNS_TOPIC_ARN, Subject=subject, Message=message)
    return True

def get_corridor_handler(event, context=None):
    data = load_data()
    return response(200, {
        "stations": data["stations"],
        "trains": normalize_trains(data["trains"]),
        "road_edges": data["road_edges"]
    })

def inject_delay_handler(event, context=None):
    data = load_data()
    body = parse_body(event)
    delayed_train = str(body.get("train_id", "12301"))
    delay_min = int(body.get("delay_min", 90))
    fog_seg = body.get("fog_segment")
    fog_tuple = tuple(fog_seg) if fog_seg and len(fog_seg) == 2 else None
    result = solve_cascade(data, delayed_train, delay_min, fog_tuple)
    return response(200, result)

def check_trip_handler(event, context=None):
    data = load_data()
    body = parse_body(event)
    leg1_id = str(body.get("leg1_train", "12301"))
    leg2_id = str(body.get("leg2_train", "12304"))
    junction = body.get("junction", "DDU")
    target = body.get("target_station", "NDLS")
    delay_min = int(body.get("delay_min", 90))
    fog_seg = body.get("fog_segment")
    fog_tuple = tuple(fog_seg) if fog_seg and len(fog_seg) == 2 else None
    fog_penalty = int(body.get("fog_penalty", 120 if fog_tuple else 0))
    staleness = int(body.get("feed_staleness_min", 5))
    platform_change = bool(body.get("platform_change", True))

    ops = solve_cascade(data, leg1_id, delay_min, fog_tuple)
    tmap = {t["id"]: t for t in ops["trains"]}
    if leg1_id not in tmap or leg2_id not in tmap:
        return response(404, {"error": "train_not_found"})

    s1 = next((s for s in tmap[leg1_id]["stops"] if s["station"] == junction), None)
    s2 = next((s for s in tmap[leg2_id]["stops"] if s["station"] == junction), None)
    if not s1 or not s2:
        return response(400, {"error": "junction_not_on_both_routes"})

    vis_map = {st["code"]: (st.get("weather") or {}).get("visibility_m", 5000) for st in data["stations"]}
    risk = evaluate_connection_risk(
        leg1_arr_min=s1["live_arr"],
        leg2_dep_min=s2["live_dep"],
        junction=junction,
        visibility_m=vis_map.get(junction, 5000),
        feed_staleness_min=staleness,
        now_ts=int(time.time()),
        platform_change=platform_change
    )

    rescue = find_bailout_route(
        data, ops["trains"], junction, s1["live_arr"], target, fog_tuple, fog_penalty
    )

    alert_sent = False
    if risk["should_send_alert"] and rescue:
        msg = f"Risk {risk['risk_pct']}% ({risk['level']}) at {junction}. Buffer {risk['raw_buffer_min']}m vs transfer {risk['required_transfer_min']}m. Best rescue: {'bus' if rescue['used_bus'] else 'rail'} arriving at {rescue['arrival_time']}."
        alert_sent = maybe_publish_sns("RouteMaster Connection Alert", msg)

    return response(200, {
        "risk": risk,
        "rescue": rescue,
        "alert_sent": alert_sent,
        "ops_summary": {
            "delay_map": ops["delay_map"],
            "cascaded": ops["cascaded"],
            "swaps": ops["swaps"],
            "hard_conflicts": ops["hard_conflicts"]
        }
    })
