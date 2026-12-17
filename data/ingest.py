import os
import json
import requests
from dotenv import load_dotenv

load_dotenv()
API_KEY = os.getenv("RAILRADAR_API_KEY")
HEADERS = {"Authorization": f"Bearer {API_KEY}"}
BASE = "https://api.railradar.in/v1"

TRAIN_NUMBERS = ["12301", "12302", "12303", "12304", "12307", "12308"]
CORRIDOR_CODES = ["HWH", "DGR", "ASN", "GAYA", "DDU", "PRYJ", "CNB", "NDLS"]
OUT_PATH = "data/raw/corridor.json"


def fetch_train(num):
    r = requests.get(f"{BASE}/trains/{num}", params={"haltsOnly": "true"}, headers=HEADERS, timeout=15)
    r.raise_for_status()
    return r.json()["data"]


def fetch_weather(lat, lng):
    r = requests.get(
        "https://api.open-meteo.com/v1/forecast",
        params={"latitude": lat, "longitude": lng, "current": "temperature_2m,weather_code", "hourly": "visibility", "forecast_days": 1},
        timeout=15,
    )
    r.raise_for_status()
    d = r.json()
    vis_list = d.get("hourly", {}).get("visibility", [])
    return {
        "temp_c": d.get("current", {}).get("temperature_2m"),
        "weather_code": d.get("current", {}).get("weather_code"),
        "visibility_m": vis_list[0] if vis_list else None,
    }


def fetch_road(a, b):
    url = f"https://router.project-osrm.org/route/v1/driving/{a['lng']},{a['lat']};{b['lng']},{b['lat']}"
    r = requests.get(url, params={"overview": "false"}, timeout=15)
    r.raise_for_status()
    route = r.json()["routes"][0]
    return {
        "from": a["code"],
        "to": b["code"],
        "distance_km": round(route["distance"] / 1000, 1),
        "duration_min": round(route["duration"] / 60),
    }


def main():
    trains = []
    stations = {}

    for num in TRAIN_NUMBERS:
        data = fetch_train(num)
        trains.append(data)
        route = data.get("route") or data.get("schedule") or data.get("stops") or []
        for s in route:
            st = s.get("station", s)
            code = st.get("code")
            if code in CORRIDOR_CODES and code not in stations and st.get("lat") and st.get("lng"):
                stations[code] = {
                    "code": code,
                    "name": st.get("name", code),
                    "lat": st["lat"],
                    "lng": st["lng"],
                }

    for code, st in stations.items():
        st["weather"] = fetch_weather(st["lat"], st["lng"])

    ordered = [stations[c] for c in CORRIDOR_CODES if c in stations]
    road_edges = []
    for i in range(len(ordered) - 1):
        a, b = ordered[i], ordered[i + 1]
        road_edges.append(fetch_road(a, b))
        road_edges.append(fetch_road(b, a))

    out = {"stations": ordered, "trains": trains, "road_edges": road_edges}
    os.makedirs("data/raw", exist_ok=True)
    with open(OUT_PATH, "w") as f:
        json.dump(out, f, indent=2)

    print(f"saved: {len(trains)} trains, {len(ordered)} stations, {len(road_edges)} road edges -> {OUT_PATH}")


if __name__ == "__main__":
    main()
