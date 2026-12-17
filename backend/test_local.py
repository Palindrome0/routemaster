import json
from backend.lambda_handlers import get_corridor_handler, inject_delay_handler, check_trip_handler

c = json.loads(get_corridor_handler({})["body"])
print("corridor:", len(c["stations"]), "stations,", len(c["trains"]), "trains,", len(c["road_edges"]), "road_edges")

d = json.loads(inject_delay_handler({"body": json.dumps({"train_id": "12301", "delay_min": 90, "fog_segment": ["DDU", "PRYJ"]})})["body"])
print("inject_delay:", d["delay_map"], "swaps:", len(d["swaps"]), "hard_conflicts:", d["hard_conflicts"])

t = json.loads(check_trip_handler({"body": json.dumps({
    "leg1_train": "12301",
    "leg2_train": "12303",
    "junction": "DDU",
    "target_station": "NDLS",
    "delay_min": 90,
    "fog_segment": ["DDU", "PRYJ"],
    "fog_penalty": 180,
    "feed_staleness_min": 5
})})["body"])
print("check_trip risk:", t["risk"]["risk_pct"], t["risk"]["level"], t["risk"]["reason"])
print("check_trip used_bus:", t["rescue"]["used_bus"], "total_min:", t["rescue"]["total_minutes"])
