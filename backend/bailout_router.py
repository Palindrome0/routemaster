import heapq
import itertools
import math

TRANSFER_MIN = {
    "NDLS": {"rail": 18, "road": 25},
    "CNB":  {"rail": 15, "road": 20},
    "PRYJ": {"rail": 15, "road": 22},
    "DDU":  {"rail": 16, "road": 20},
    "GAYA": {"rail": 12, "road": 18},
    "ASN":  {"rail": 12, "road": 18},
    "DGR":  {"rail": 8,  "road": 15},
    "HWH":  {"rail": 18, "road": 25},
}

def find_bailout_route(data, live_trains, start_station, start_time, target_station, fog_segment=None, fog_penalty=0, bus_freq=30):
    seq = itertools.count()
    pq = [(start_time, next(seq), start_station, "START", None, [])]
    best = {}

    while pq:
        now, _, st, mode, last_tid, path = heapq.heappop(pq)
        key = (st, mode, last_tid)
        if key in best and best[key] <= now:
            continue
        best[key] = now

        if st == target_station:
            return {
                "start_station": start_station,
                "target_station": target_station,
                "depart_time": start_time,
                "arrival_time": now,
                "total_minutes": now - start_time,
                "used_bus": any(leg["mode"] == "BUS" for leg in path),
                "legs": path,
            }

        buf = TRANSFER_MIN.get(st, {"rail": 15, "road": 20})

        for t in live_trains:
            stops = t["stops"]
            for i in range(len(stops) - 1):
                if stops[i]["station"] != st:
                    continue
                wait = 0 if (mode == "START" or last_tid == t["id"]) else buf["rail"]
                if mode == "BUS":
                    wait = buf["road"]
                dep = stops[i]["live_dep"]
                arr = stops[i + 1]["live_arr"]
                shift = 0
                while dep + shift < now + wait:
                    shift += 1440
                if shift > 1440:
                    continue
                nxt = stops[i + 1]["station"]
                extra = fog_penalty if (fog_segment and (st, nxt) == tuple(fog_segment)) else 0
                new_arr = arr + shift + extra
                leg = {
                    "mode": "RAIL",
                    "train": t["id"],
                    "from": st,
                    "to": nxt,
                    "dep": dep + shift,
                    "arr": new_arr,
                }
                heapq.heappush(pq, (new_arr, next(seq), nxt, "RAIL", t["id"], path + [leg]))

        for edge in data["road_edges"]:
            if edge["from"] != st:
                continue
            wait = 0 if mode in ("START", "BUS") else buf["road"]
            dep = math.ceil((now + wait) / bus_freq) * bus_freq
            new_arr = dep + edge["duration_min"]
            leg = {
                "mode": "BUS",
                "train": None,
                "from": st,
                "to": edge["to"],
                "dep": dep,
                "arr": new_arr,
                "distance_km": edge["distance_km"],
            }
            heapq.heappush(pq, (new_arr, next(seq), edge["to"], "BUS", None, path + [leg]))

    return None
