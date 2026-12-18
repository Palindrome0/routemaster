from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from urllib.parse import urlparse, parse_qs
from backend.lambda_handlers import get_corridor_handler, inject_delay_handler, check_trip_handler
from backend.trip_engine import evaluate_journey, list_cached_trains, parse_voice_query, parse_voice_with_alternatives, search_stations, search_trains
from backend.delay_model import _get_predictor
from backend.rag_engine import retrieve_policy
from backend.agent import run_agent
from backend.ops_engine import build_ops_snapshot

CORS = {
    "Content-Type": "application/json",
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Headers": "Content-Type",
    "Access-Control-Allow-Methods": "GET,POST,OPTIONS"
}


import time
import urllib.request
import urllib.parse

_STATION_DELAY_CACHE = {}
_STATION_DELAY_TTL = 180

def _load_railradar_key():
    key = os.getenv("RAILRADAR_API_KEY", "").strip()
    if key:
        return key
    for env_path in (Path(".env"), Path("backend/.env")):
        if env_path.exists():
            for line in env_path.read_text().splitlines():
                s = line.strip()
                if not s or s.startswith("#") or "=" not in s:
                    continue
                k, v = s.split("=", 1)
                if k.strip() == "RAILRADAR_API_KEY":
                    val = v.strip().strip('"').strip("'")
                    if val:
                        os.environ["RAILRADAR_API_KEY"] = val
                        return val
    return ""

def _fetch_station_delays(station_code: str, hours: int = 4):
    code = (station_code or "").strip().upper()
    if not code:
        return None, "missing_station"
    now = time.time()
    cached = _STATION_DELAY_CACHE.get(code)
    if cached and now - cached["ts"] < _STATION_DELAY_TTL:
        return cached["data"], None
    api_key = _load_railradar_key()
    if not api_key:
        return None, "missing_api_key"
    url = f"https://api.railradar.in/v1/stations/{urllib.parse.quote(code)}/live?hours={int(hours)}"
    req = urllib.request.Request(
        url,
        headers={
            "Authorization": f"Bearer {api_key}",
            "X-API-Key": api_key,
            "Accept": "application/json",
            "User-Agent": "RouteMaster/1.0",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except Exception as exc:
        return None, str(exc)

    data_obj = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    raw_trains = data_obj.get("trains") or payload.get("trains") or []
    trains = []
    for item in raw_trains:
        if not isinstance(item, dict):
            continue
        tr = item.get("train") if isinstance(item.get("train"), dict) else item
        st = item.get("stop") if isinstance(item.get("stop"), dict) else item
        lv = item.get("live") if isinstance(item.get("live"), dict) else item

        delay = (
            lv.get("delayMinutes")
            if lv.get("delayMinutes") is not None
            else lv.get("delay_min")
            if lv.get("delay_min") is not None
            else item.get("delay_min")
            or item.get("delayMinutes")
            or item.get("delay")
            or 0
        )
        try:
            delay_min = int(delay)
        except Exception:
            delay_min = 0
        if delay_min <= 0:
            continue

        eta_raw = lv.get("expectedArrivalTime") or lv.get("expectedDepartureTime") or item.get("eta") or ""
        eta = None
        if isinstance(eta_raw, str) and "T" in eta_raw:
            eta = eta_raw.split("T", 1)[1][:5]
        elif eta_raw:
            eta = str(eta_raw)[:5]

        pf = st.get("platform") or st.get("pf") or item.get("platform")
        trains.append({
            "train_number": str(tr.get("number") or tr.get("train_number") or tr.get("trainNumber") or ""),
            "train_name": str(tr.get("name") or tr.get("train_name") or tr.get("trainName") or "Train"),
            "delay_min": delay_min,
            "eta": eta,
            "platform": str(pf) if pf else None,
        })
    trains.sort(key=lambda x: x["delay_min"], reverse=True)
    result = {"station": code, "trains": trains, "source": "railradar"}
    _STATION_DELAY_CACHE[code] = {"ts": now, "data": result}
    return result, None

class Handler(BaseHTTPRequestHandler):
    def _send(self, code, payload):
        body = payload if isinstance(payload, str) else json.dumps(payload, default=str)
        self.send_response(code)
        for k, v in CORS.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body.encode())

    def do_OPTIONS(self):
        self._send(200, "")

    def do_GET(self):
        parsed = urlparse(self.path)
        qs = parse_qs(parsed.query)
        if parsed.path in ("/", "/health"):
            self._send(200, {"service": "RouteMaster", "status": "ok"})
        elif parsed.path == "/corridor":
            res = get_corridor_handler({})
            self._send(res["statusCode"], res["body"])
        elif parsed.path == "/cached-trains":
            self._send(200, {"trains": list_cached_trains()})
        elif parsed.path == "/search-stations":
            self._send(200, {"stations": search_stations((qs.get("q") or [""])[0])})
        elif parsed.path == "/search-trains":
            self._send(200, {"trains": search_trains((qs.get("q") or [""])[0])})
        elif parsed.path == "/station-delays":
            qs = urllib.parse.parse_qs(parsed.query)
            st_code = (qs.get("station", [""])[0] or "").strip().upper()
            try:
                hours = max(1, min(12, int(qs.get("hours", ["4"])[0])))
            except Exception:
                hours = 4
            data, err = _fetch_station_delays(st_code, hours=hours)
            if data is not None:
                body = json.dumps(data).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            else:
                body = json.dumps({"station": st_code, "error": err}).encode("utf-8")
                self.send_response(503)
                self.send_header("Content-Type", "application/json")
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            return
        elif parsed.path == "/ops-corridor":
            codes_raw = (qs.get("stations") or [""])[0].strip()
            codes = [c.strip() for c in codes_raw.split(",") if c.strip()] if codes_raw else None
            try:
                self._send(200, build_ops_snapshot(codes))
            except Exception as e:
                self._send(500, {"error": f"Ops snapshot failed: {e}"})
        elif parsed.path == "/model-registry":
            reg_path = os.path.join("model_registry", "metadata.json")
            if os.path.exists(reg_path):
                with open(reg_path) as f:
                    self._send(200, json.load(f))
            else:
                self._send(404, {"error": "metadata_not_found"})
        elif parsed.path == "/pnr":
            pnr = (qs.get("pnr") or [""])[0].strip()
            if len(pnr) != 10 or not pnr.isdigit():
                self._send(400, {"supported": False, "message": "Enter a valid 10-digit PNR number."})
            else:
                self._send(200, {
                    "supported": False,
                    "pnr": pnr,
                    "message": "PNR auto-fetch is not connected yet. Search your current train directly below."
                })
        else:
            self._send(404, {"error": "not_found"})

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        raw = self.rfile.read(length).decode() if length else "{}"
        body = json.loads(raw) if raw else {}
        if self.path == "/inject-delay":
            res = inject_delay_handler({"body": raw})
            self._send(res["statusCode"], res["body"])
        elif self.path == "/check-trip":
            res = check_trip_handler({"body": raw})
            self._send(res["statusCode"], res["body"])
        elif self.path == "/journey-check":
            try:
                result = evaluate_journey(
                    leg1_train=body.get("leg1_train", ""),
                    junction=body.get("junction") or "BWN",
                    destination=body.get("destination") or "HWH",
                    leg2_train=body.get("leg2_train") or None,
                    user_lat=body.get("user_lat"),
                    user_lng=body.get("user_lng"),
                    refresh=bool(body.get("refresh", False)),
                    leg1_date=body.get("leg1_date") or None
                )
                self._send(200, result)
            except ValueError as e:
                self._send(400, {"error": str(e)})
            except Exception as e:
                self._send(500, {"error": f"Failed to evaluate journey: {e}"})
        elif self.path == "/voice-query":
            try:
                vp = parse_voice_with_alternatives(body.get("text", ""), body.get("alternatives"))
                junction = vp["junction"] or body.get("junction") or "BWN"
                destination = vp["destination"] or body.get("destination") or "HWH"
                result = None
                if body.get("parse_only"):
                    if not vp["leg1_train"]:
                        vp["error"] = "I couldn't catch a 5-digit train number. Try saying, for example: train 12301 changing at Bardhaman to Howrah."
                    self._send(200, {"parsed": vp, "journey": None, "used_junction": junction, "used_destination": destination})
                    return
                if not vp["leg1_train"]:
                    vp["error"] = "I couldn't catch a 5-digit train number. Try saying, for example: train 12301 changing at Bardhaman to Howrah."
                else:
                    try:
                        result = evaluate_journey(
                            leg1_train=vp["leg1_train"],
                            junction=junction,
                            destination=destination,
                            leg2_train=vp["leg2_train"],
                            user_lat=body.get("user_lat"),
                            user_lng=body.get("user_lng"),
                            leg1_date=vp.get("leg1_date") or body.get("leg1_date") or None
                        )
                    except ValueError as e:
                        vp["error"] = str(e)
                    except Exception as e:
                        vp["error"] = f"Failed to evaluate journey: {e}"
                self._send(200, {"parsed": vp, "journey": result, "used_junction": junction, "used_destination": destination})
            except Exception as e:
                self._send(500, {"error": f"Voice query failed: {e}"})
        elif self.path == "/fogchain-predict":
            pred = _get_predictor()
            if pred is None:
                self._send(503, {"error": "fogchain_model_unavailable"})
                return
            try:
                self._send(200, pred.predict_stop(**body))
            except Exception as e:
                self._send(400, {"error": str(e)})
        elif self.path == "/fogchain-rank":
            pred = _get_predictor()
            if pred is None:
                self._send(503, {"error": "fogchain_model_unavailable"})
                return
            try:
                self._send(200, {"ranked": pred.rank_trains(body.get("candidates", []))})
            except Exception as e:
                self._send(400, {"error": str(e)})
        elif self.path == "/rag-query":
            q = (body.get("query") or "").strip()
            top_k = int(body.get("top_k") or 3)
            if not q:
                self._send(400, {"error": "query is required"})
                return
            hits = retrieve_policy(q, top_k=top_k)
            self._send(200, {"query": q, "results": hits})
        elif self.path == "/agent-query":
            q = (body.get("query") or body.get("text") or "").strip()
            if not q:
                self._send(400, {"error": "query is required"})
                return
            try:
                res = run_agent(q, context=body.get("context") or body)
                self._send(200, res)
            except Exception as e:
                self._send(500, {"error": f"Agent failed: {e}"})
        else:
            self._send(404, {"error": "not_found"})


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8000))
    print(f"RouteMaster API listening on 0.0.0.0:{port}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()
