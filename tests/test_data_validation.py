"""Tests for Pydantic data validation and segment-level weather resolution."""

from datetime import datetime, timezone
import json
from unittest.mock import MagicMock, patch
import pytest
import requests

from backend.models import (
    DataQuality,
    OperationalDependency,
    PlatformOccupancy,
    RailwaySegment,
    RoadEdge,
    Station,
    TrainState,
    WeatherObservation,
    validate_open_meteo_payload,
    validate_osrm_payload,
    validate_railradar_live_payload,
)
from backend.trip_engine import find_nearest_weather_observation, get_segment_weather, get_weather
from data.ingest import WeatherIngestor


def test_pydantic_models_validation():
    st = Station(code=" ddu ", name="DDU Jn", lat=25.27, lng=83.12)
    assert st.code == "DDU"

    wx = WeatherObservation(visibility_m=300.0, severity="HIGH", foggy=True, data_quality=DataQuality.LIVE)
    seg = RailwaySegment(**{"from": "DDU", "to": "GAYA", "distance_km": 200.0, "weather": wx})
    assert seg.from_station == "DDU"
    assert seg.weather.visibility_m == 300.0

    edge = RoadEdge(**{"from": "DDU", "to": "PRYJ", "distance_km": 130.0, "duration_min": 150})
    assert edge.to_station == "PRYJ"

    ts = TrainState(id="12301", name="Rajdhani")
    assert ts.id == "12301"

    dep = OperationalDependency(from_train="12301", to_train="12302")
    assert dep.min_turnaround_buffer_min == 45.0

    occ = PlatformOccupancy(station="DDU", platform="1", train_id="12301", arrival_min=100, departure_min=110)
    assert occ.departure_min == 110

    with pytest.raises(ValueError):
        PlatformOccupancy(station="DDU", platform="1", train_id="12301", arrival_min=120, departure_min=110)


def test_external_api_payload_validators():
    raw_wx = {
        "current": {"time": "2026-12-18T00:00", "temperature_2m": 10.5, "weather_code": 45},
        "hourly": {"time": ["2026-12-18T00:00"], "visibility": [180]},
    }
    obs = validate_open_meteo_payload(raw_wx, received_at=datetime.now(timezone.utc))
    assert obs.foggy is True
    assert obs.severity == "SEVERE"
    assert obs.visibility_m == 180.0
    assert obs.observation_type == "CURRENT_HOUR_FORECAST"
    assert obs.is_predicted is True
    assert obs.forecast_for is not None
    assert obs.data_quality == DataQuality.ESTIMATED

    raw_osrm = {"routes": [{"distance": 125000, "duration": 7200}]}
    road = validate_osrm_payload(raw_osrm, "ASN", "BWN")
    assert road.distance_km == 125.0
    assert road.duration_min == 120

    with pytest.raises(ValueError):
        validate_railradar_live_payload({"route": []})


def test_segment_weather_lookup_and_nearest_fallback(sample_corridor):
    # Explicit segment weather in corridor_data
    wx = get_segment_weather({"code": "DDU"}, {"code": "PRYJ"}, corridor_data=sample_corridor)
    assert wx["visibility_m"] == 350.0
    assert wx["severity"] == "HIGH"
    assert wx["is_predicted"] is False

    # Nearest station observation lookup
    nearest = find_nearest_weather_observation(25.3, 83.0, sample_corridor["stations"])
    assert nearest is not None
    assert nearest["visibility_m"] == 400


def test_weather_forecast_labelling_variants():
    # Future forecast when forecast_for > observed_at
    raw_future = {
        "current": {"time": "2026-12-18T00:00", "temperature_2m": 12.0, "weather_code": 3},
        "hourly": {"time": ["2026-12-18T01:00"], "visibility": [600]},
    }
    fut = validate_open_meteo_payload(raw_future)
    assert fut.observation_type == "FUTURE_FORECAST"
    assert fut.is_predicted is True

    # Actual observation when only current sensor fields are present (no hourly forecast)
    raw_obs = {"current": {"time": "2026-12-18T00:00", "temperature_2m": 12.0, "weather_code": 0}}
    act = validate_open_meteo_payload(raw_obs)
    assert act.observation_type == "ACTUAL_OBSERVATION"
    assert act.is_predicted is False
    assert act.data_quality == DataQuality.LIVE

    # Missing payload
    miss = validate_open_meteo_payload(None)
    assert miss.observation_type == "MISSING"
    assert miss.data_quality == DataQuality.MISSING


def test_weather_ingestor_dedup_retry_and_stale_fallback(tmp_path):
    cache_file = tmp_path / "weather_coords.json"
    ingestor = WeatherIngestor(cache_path=str(cache_file), ttl_sec=900, max_retries=3, base_backoff_sec=0.0)

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {
        "current": {"time": "2026-12-18T00:00", "temperature_2m": 11.0, "weather_code": 45},
        "hourly": {"time": ["2026-12-18T00:00"], "visibility": [320]},
    }

    with patch("data.ingest.requests.get", return_value=mock_resp) as mock_get, patch("data.ingest.time.sleep"):
        # First call hits API; second call with identical coords is deduplicated in-session
        w1 = ingestor.fetch(25.2768, 83.1197, now_ts=1000)
        w2 = ingestor.fetch(25.2768, 83.1197, now_ts=1010)
        assert mock_get.call_count == 1
        assert w1["visibility_m"] == 320.0
        assert w2["visibility_m"] == 320.0

    # New ingestor instance loads from disk cache within TTL -> CACHED_OBSERVATION
    ingestor2 = WeatherIngestor(cache_path=str(cache_file), ttl_sec=900)
    with patch("data.ingest.requests.get") as mock_get2:
        w3 = ingestor2.fetch(25.2768, 83.1197, now_ts=1120)
        assert mock_get2.call_count == 0
        assert w3["observation_type"] == "CACHED_OBSERVATION"
        assert w3["data_quality"] == "CACHED"
        assert w3["staleness_min"] == 2.0

    # Expired TTL + API timeout -> stale-cache fallback
    ingestor3 = WeatherIngestor(cache_path=str(cache_file), ttl_sec=60, max_retries=2, base_backoff_sec=0.0)
    with patch("data.ingest.requests.get", side_effect=requests.Timeout("timed out")), patch("data.ingest.time.sleep"):
        w4 = ingestor3.fetch(25.2768, 83.1197, now_ts=4000)
        assert w4["observation_type"] == "CACHED_OBSERVATION"
        assert w4["data_quality"] == "STALE"
        assert w4["staleness_min"] == 50.0


def test_trip_engine_get_weather_staleness_and_missing(tmp_path, monkeypatch):
    cache_file = tmp_path / "wx.json"
    cache_file.write_text(json.dumps({
        "DDU": {"ts": 1000, "data": {"visibility_m": 450, "label": "Fog", "foggy": True}}
    }))
    monkeypatch.setattr("backend.trip_engine.WEATHER_CACHE", str(cache_file))
    monkeypatch.setattr("backend.trip_engine.time.time", lambda: 1300)

    cached = get_weather("DDU", 25.27, 83.12)
    assert cached["observation_type"] == "CACHED_OBSERVATION"
    assert cached["data_quality"] == "CACHED"
    assert cached["staleness_min"] == 5.0

    missing_coords = get_weather("XXX", None, None)
    assert missing_coords["observation_type"] == "MISSING"
    assert missing_coords["data_quality"] == "MISSING"

