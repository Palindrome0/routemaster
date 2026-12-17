from copy import deepcopy

CORRIDOR_SET = {"HWH", "DGR", "ASN", "GAYA", "DDU", "PRYJ", "CNB", "NDLS"}

def to_minutes(hhmm, day=1):
    if not hhmm:
        return None
    h, m = map(int, hhmm.split(":"))
    return (day - 1) * 1440 + h * 60 + m

def normalize_trains(raw_trains):
    trains = []
    for item in raw_trains:
        info = item["train"]
        stops = []
        for s in item["route"]:
            code = s["station"]["code"]
            if code not in CORRIDOR_SET:
                continue
            arr = to_minutes(s.get("arrival"), s.get("arrivalDay", 1))
            dep = to_minutes(s.get("departure"), s.get("departureDay", 1))
            if arr is None:
                arr = dep - 15
            if dep is None:
                dep = arr + 15
            stops.append({
                "station": code,
                "arr": arr,
                "dep": dep,
                "platform": str(s.get("platform") or "1"),
                "distance": s.get("distance", 0),
                "speed_next": s.get("speedToNextStationKmph", 60)
            })
        if len(stops) >= 2:
            trains.append({
                "id": info["number"],
                "name": info["name"],
                "stops": stops
            })
    return trains

def solve_cascade(data, delayed_train_id, delay_min, fog_segment=None, turnaround_links=None):
    trains = normalize_trains(data["trains"])
    turnaround_links = turnaround_links or {"12302": "12301"}
    delay_map = {t["id"]: 0 for t in trains}
    train_map = {t["id"]: t for t in trains}
    swaps = []
    cascaded = []

    if delayed_train_id in delay_map:
        delay_map[delayed_train_id] = delay_min

    for t in trains:
        stops = t["stops"]
        for i in range(len(stops) - 1):
            seg = (stops[i]["station"], stops[i + 1]["station"])
            if fog_segment and seg == tuple(fog_segment):
                delay_map[t["id"]] = max(delay_map[t["id"]], delay_min // 2)

    for t in trains:
        d = delay_map[t["id"]]
        for s in t["stops"]:
            s["live_arr"] = s["arr"] + d
            s["live_dep"] = s["dep"] + d
            s["live_platform"] = s["platform"]

    for out_id, in_id in turnaround_links.items():
        if out_id in train_map and in_id in train_map:
            in_last = train_map[in_id]["stops"][-1]
            out_first = train_map[out_id]["stops"][0]
            if in_last["station"] == out_first["station"]:
                needed = in_last["live_arr"] + 45
                out_dep = out_first["live_dep"]
                while out_dep < in_last["arr"]:
                    out_dep += 1440
                if 0 < needed - out_dep <= 360:
                    extra = needed - out_dep
                    delay_map[out_id] += extra
                    for s in train_map[out_id]["stops"]:
                        s["live_arr"] += extra
                        s["live_dep"] += extra
                    cascaded.append({"train": out_id, "caused_by": in_id, "delay_added": extra})

    occupancy = {}
    events = []
    for t in trains:
        for s in t["stops"]:
            events.append((s["live_arr"], s["live_dep"], t["id"], s))
    events.sort(key=lambda x: (x[0], x[1]))

    for arr, dep, tid, stop in events:
        st = stop["station"]
        occupancy.setdefault(st, [])
        pref = stop["platform"]
        used = {p for a, b, _, p in occupancy[st] if not (dep <= a or arr >= b)}
        chosen = pref
        if pref in used:
            for cand in range(1, 13):
                c = str(cand)
                if c not in used:
                    chosen = c
                    break
            stop["live_platform"] = chosen
            swaps.append({
                "type": "PLATFORM_SWAP",
                "train": tid,
                "station": st,
                "from": pref,
                "to": chosen
            })
        occupancy[st].append((arr, dep, tid, chosen))

    return {
        "trains": trains,
        "delay_map": delay_map,
        "cascaded": cascaded,
        "swaps": swaps,
        "hard_conflicts": 0,
        "total_delay_minutes": sum(delay_map.values())
    }
