# RouteMaster 

Live connection, fog-delay, and railway policy intelligence assistant for Indian Railways travelers. Built with a React + TypeScript + Tailwind CSS frontend and a Python backend (`backend/local_server.py` + `trip_engine.py`), combining live station boards, weather/visibility forecasts, deterministic journey evaluation, ML delay scenarios, and grounded policy Q&A.

---


## System Architecture

### End-to-End Request & Intelligence Flow

```
+-----------------------------------------------------------------------------------+
|                              Application Layer                                    |
|  React + TS + Vite UI  |  Route Planner  |  Weather & Delays  |  en-IN Voice UI   |
+---------+--------------------+-------------------------+-------------------------+
          |                    |                         |
  (Route / Help)       (Station Delays)          (12h Forecast & Hubs)
          v                    v                         v
+-------------------+  +-------------------+     +-------------------+
|   Python Backend  |  |  TTL Cache Layer  |     |  Open-Meteo API   |
| local_server.py   |  |  _STATION_DELAY_  |     |  (Batched live wx |
| + trip_engine.py  |  |  CACHE (180s) +   |     |   & visibility)   |
+---+-------+---+---+  |  Client Cache     |     +-------------------+
    |       |   |      +---------+---------+
    |       |   |                | (cache miss)
    |       |   |                v
    |       |   |      +-------------------+
    |       |   |      |  RailRadar API    |
    |       |   |      |  /stations/{c}/   |
    |       |   |      |  live?hours=4     |
    |       |   |      +-------------------+
    |       |   |
    |       |   +---> Deterministic Engine (connection buffers, propagation, risk)
    |       +-------> ML Delay Scenarios (fogchain_xgb_india_v2 / registry shifts)
    +---------------> RAG / Policy & Rules Q&A (/agent-query + citations)
```

### Query-to-Answer Pipeline (`/agent-query`)

```
User Query + Route Context (leg1, leg2, junction, date)
        |
        v
Intent & Context Router
        |
        +---> Journey / Delay Tools (evaluate_journey, scenario shifts, live/cached feeds)
        +---> Policy Retrieval (SOPs, TDR/refund rules, Tatkal & fog guidance)
        |
        v
Grounded Response + Section Citations + Optional Speech Synthesis
```

### Repository Layout

| Path | Responsibility |
| :--- | :--- |
| `backend/local_server.py` | Stdlib HTTP server (`BaseHTTPRequestHandler` / `ThreadingHTTPServer`), `.env` key loader, `GET /station-delays`, `GET /ops-corridor`, `GET /model-registry`, `POST /agent-query` |
| `trip_engine.py` | Core railway journey evaluation, connection buffer logic, and delay propagation helpers |
| `frontend/src/App.tsx` | Top-level shell, shared `activeLoc` state, dark/light theme sync, `Route Planner` & `Weather & Delays` views |
| `frontend/src/components/LiveWeatherBanner.tsx` | Memoized right-side weather card, 2-minute client cache, 12-hour scrollable forecast & curve |
| `frontend/src/components/OperationsDashboard.tsx` | Station search, GPS sync, station-scoped delay tables, 5-hub visibility table, buffer guide |
| `frontend/src/components/TravelHelpAssistant.tsx` | Policy/rule Q&A, route-aware quick prompts, voice input (`en-IN`), copy & listen actions |
| `frontend/src/data/indianStations.ts` | Station & major-junction registry with distance and nearest-hub helpers |
| `frontend/src/utils/weatherSource.ts` | Batched weather fetching, formatting helpers, and quiet geolocation lookup |

---

## API Endpoints

| Method & Path | Purpose | Notes |
| :--- | :--- | :--- |
| `GET /station-delays?station=NDLS&hours=4` | Delayed trains at a station | Uses `RAILRADAR_API_KEY` (falls back to `.env` / `backend/.env`), 180s in-memory cache, returns `503` if unconfigured/unreachable |
| `GET /ops-corridor` | Corridor snapshot & recent checks | Fallback source when station-live board is unavailable |
| `GET /model-registry` | Delay scenario shifts | Provides moderate/dense fog offset estimates for buffer tables |
| `POST /agent-query` | Policy & route-aware assistant | Accepts `{ query, context }`, returns `{ answer, citations, tools_used }` |

---

## Local Setup

### 1. Environment Variables

Create `.env` in the repository root (never commit this file):

```
RAILRADAR_API_KEY=your_railradar_key_here
```

### 2. Run the Backend

```
python3 -m py_compile backend/local_server.py
python3 -m backend.local_server
```

Verify `/station-delays` from a second terminal:

```
curl -s "http://localhost:8000/station-delays?station=NDLS&hours=4" | head -c 500
```

### 3. Build & Run the Frontend

```
cd frontend
npm install
npm run build
```

---

## Datasets, Storage & Cloud Scope

* **Runtime datasets not required:** Raw Kaggle/Hugging Face/Parquet dumps are **not** needed to run inference, live station boards, weather forecasts, or policy Q&A. Keep offline datasets strictly for optional retraining, seasonal fog calibration, or benchmark evaluation.
* **Current storage posture:** In-memory TTL caching (`_STATION_DELAY_CACHE` on the server, short-lived memo caches on the client) plus `localStorage` for theme/city preferences.
* **Optional AWS layer (deferred):** S3, RDS (`pgvector`), ElastiCache (Redis), Bedrock, CloudFront, API Gateway, and ECS/EKS are architectural targets for multi-region scale rather than prerequisites for local demos.

---

## Disclaimer

Independent travel assistant; not affiliated with Indian Railways or IRCTC. Road times, fares, and policy summaries are estimates—confirm final refunds, TDR deadlines, and platform changes with official railway channels.
