# RouteMaster

Real-time rail connection and multi-modal bail-out planner built for Indian commuters, starting with the **Asansol – Barddhaman – Howrah** corridor.

Enter your current train, change station, and destination—RouteMaster pulls live running status, estimates your arrival using segment speeds and live weather, checks platform transfer feasibility, and lists upcoming connecting trains plus estimated bus and taxi bail-out options.

## Features

- **Live Train Tracking & Physics ETA**: Fetches real-time position, delay, and feed freshness via RailRadar (`/v1/trains/{num}/live`), then projects remaining travel time using segment distance, scheduled speed (`speedToNextStationKmph`), intermediate halts, and live weather/visibility scaling from Open-Meteo.
- **Realistic Platform Transfer Rules**: Normalizes platform identifiers and applies a **1-minute buffer** with no fog walk penalty for same-platform transfers. Different-platform transfers scale by station layout and fog conditions.
- **Honest Verdicts & Bail-Out Options**: Clearly outputs `STAY_ON_TRAIN`, `BAIL_OUT_BUS`, or `IMPOSSIBLE` with step-by-step instructions. Lists numbered connecting trains from live station boards (`/v1/stations/{code}/live`) alongside OSRM road durations and estimated bus/taxi fares.
- **Place-Name Search & GPS**: Autocompletes stations and trains by name or number, with optional browser GPS (`Use my GPS`) to compute your distance to the change station.
- **Voice Ready**: Includes browser speech-to-text (`/voice-query`) and read-aloud (`spoken_summary`) hooks for hands-free checks.
- **Quota-Safe Caching**: Caches live train positions (60s), station boards (120s), weather (15m), and road/search lookups locally so free-tier API quotas last.

## Tech Stack

- **Frontend**: React, TypeScript, Vite, Tailwind CSS v4
- **Backend**: Python (`ThreadingHTTPServer` locally / Render, AWS Lambda handler ready)
- **APIs**: RailRadar (live tracking, station boards, search), Open-Meteo (temperature & visibility), OSRM (road routing & travel times)
- **Deployment**: Vercel (frontend) + Render (backend), with AWS SAM (`template.yaml` / `deploy_backend.sh`) included for Lambda + API Gateway + DynamoDB + SNS migration

## Project Structure

```text
RouteMaster/
├── backend/
│   ├── trip_engine.py       # Live tracking, ETA physics, platform rules, road bail-out engine
│   ├── local_server.py      # HTTP API server for local dev & Render
│   ├── aws_handler.py       # AWS Lambda entrypoint (API Gateway + DynamoDB)
│   └── lambda_handlers.py   # Corridor & alert simulation handlers
├── data/
│   └── raw/corridor.json    # Seed corridor dataset
├── frontend/
│   ├── src/App.tsx          # Clean StoreMax-style commuter UI
│   └── src/index.css        # Tailwind CSS setup
├── requirements.txt         # requests, python-dotenv, boto3
├── template.yaml            # AWS SAM infrastructure template
├── deploy_backend.sh        # Automated SAM build & deploy script
└── amplify.yml              # AWS Amplify build configuration
```

## API Endpoints

| Method | Path | Description |
| :--- | :--- | :--- |
| `GET` | `/health` | Health check for Render |
| `GET` | `/cached-trains` | Lists locally cached train numbers and names |
| `GET` | `/search-stations?q=` | Station name/code autocomplete |
| `GET` | `/search-trains?q=` | Train name/number autocomplete |
| `GET` | `/pnr?pnr=` | Optional 10-digit PNR lookup hook |
| `POST` | `/journey-check` | Core live connection, ETA, platform, and bail-out evaluation |
| `POST` | `/voice-query` | Parses natural-language voice queries into journey checks |

### Example `POST /journey-check` Payload

```json
{
  "leg1_train": "12301",
  "junction": "BWN",
  "destination": "HWH",
  "leg2_train": null,
  "user_lat": null,
  "user_lng": null,
  "refresh": false
}
```

## Local Setup

### 1. Backend

Create a `.env` file in the project root:

```env
RAILRADAR_API_KEY=your_railradar_api_key
```

Install dependencies and start the server:

```bash
pip install -r requirements.txt
python3 -m backend.local_server
```

The API runs on `http://127.0.0.1:8000`.

### 2. Frontend

```bash
cd frontend
npm install
npm run dev
```

Open `http://localhost:5173`. By default, it points to `http://127.0.0.1:8000`.

## Deployment

### Render (Backend)

1. Connect the GitHub repository as a **Web Service**.
2. **Build Command**: `pip install -r requirements.txt`
3. **Start Command**: `python -m backend.local_server`
4. **Health Check Path**: `/health`
5. Add environment variable: `RAILRADAR_API_KEY`

### Vercel (Frontend)

1. Import the same GitHub repository and set **Root Directory** to `frontend`.
2. Add environment variable: `VITE_API_URL` = your Render service URL (no trailing slash).
3. Deploy (and redeploy anytime `VITE_API_URL` changes, since Vite bakes it in at build time).

### AWS (Production Path)

Run `./deploy_backend.sh` with AWS CLI and SAM CLI configured (`ap-south-1`), then point `VITE_API_URL` on Vercel or Amplify to the outputted `ApiUrl`.

## Data Notes

- Timetables, live locations, delays, and platforms come from RailRadar.
- Weather and visibility come from Open-Meteo.
- Road distances and driving times come from OSRM (`1.25x` buffer for bus, `1.05x` for taxi).
- Bus and taxi fares are distance-based estimates rather than live operator tariffs.
