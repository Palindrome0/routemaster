from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from urllib.parse import urlparse, parse_qs
from backend.lambda_handlers import get_corridor_handler, inject_delay_handler, check_trip_handler
from backend.trip_engine import evaluate_journey, list_cached_trains, parse_voice_query, parse_voice_with_alternatives, search_stations, search_trains
from backend.delay_model import _get_predictor

CORS = {
    "Content-Type": "application/json",
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Headers": "Content-Type",
    "Access-Control-Allow-Methods": "GET,POST,OPTIONS"
}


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
        else:
            self._send(404, {"error": "not_found"})


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8000))
    print(f"RouteMaster API listening on 0.0.0.0:{port}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()
