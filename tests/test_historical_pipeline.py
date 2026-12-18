"""Tests for Stage 2, 2.1, and 2.2 historical data acquisition, validation, cleaning, and incremental Parquet export."""

from datetime import datetime, timedelta, timezone
import hashlib
from unittest.mock import MagicMock, patch
import pandas as pd
import pytest
import requests

from backend.models import DataQuality, HistoricalStopRecord
from data.cleaning import JourneyOrderingError, clean_historical_dataframe
from data.historical_ingest import (
    ConfigurationError,
    RailRadarLiveProvider,
    SchemaMismatchError,
    TimetableIngestor,
    download_hf_dataset_file,
    fetch_hf_dataset_metadata,
)
from data.pipeline import run_historical_pipeline
from data.validation import IncrementalQualityAccumulator, ValidationThresholds, validate_historical_dataframe
from data.weather_history import OpenMeteoHistoricalClient, attach_historical_weather


def test_railradar_provider_requires_api_key(monkeypatch):
    monkeypatch.delenv("RAILRADAR_API_KEY", raising=False)
    provider = RailRadarLiveProvider(api_key="")
    with pytest.raises(ConfigurationError):
        provider.fetch_live_train("12301")


def test_timetable_ingestor_flags_outdated():
    ingestor = TimetableIngestor(max_age_days=30)
    old_dt = datetime.now(timezone.utc) - timedelta(days=45)
    recs = ingestor.load_from_corridor_json("data/raw/corridor.json", last_verified=old_dt)
    assert len(recs) > 0
    assert all(r.is_potentially_outdated is True for r in recs)


def test_ist_to_utc_conversion_and_reanalysis_labelling():
    assert "visibility" in OpenMeteoHistoricalClient.HOURLY_VARS
    payload = {
        "timezone": "Asia/Kolkata",
        "hourly": {
            "time": ["2025-12-01T10:00", "not-a-timestamp", "2025-12-01T11:00+05:30"],
            "temperature_2m": [15.0, 16.0, 17.0],
            "relative_humidity_2m": [80.0, 81.0, 82.0],
            "visibility": [450.0, 500.0, None],
            "wind_speed_10m": [4.0, 4.0, 5.0],
            "precipitation": [0.0, 0.0, 0.0],
            "cloud_cover": [50.0, 50.0, 40.0],
            "weather_code": [45, 45, 3],
        },
    }
    df = OpenMeteoHistoricalClient.parse_archive_response(payload, station_code="DDU")
    assert len(df) == 2
    assert df.loc[0, "observation_timestamp"] == pd.Timestamp("2025-12-01T04:30:00Z")
    assert df.loc[1, "observation_timestamp"] == pd.Timestamp("2025-12-01T05:30:00Z")
    assert df.loc[0, "weather_observation_type"] == "HISTORICAL_REANALYSIS"
    assert df.loc[0, "weather_data_quality"] == DataQuality.HISTORICAL.value
    assert pd.isna(df.loc[1, "visibility"])


def test_weather_alignment_observation_and_archived_forecast():
    stops = pd.DataFrame([
        {
            "train_number": "12301",
            "journey_date": "2025-12-01",
            "station_code": "DDU",
            "station_sequence": 1,
            "prediction_timestamp": "2025-12-01T10:00:00+00:00",
            "railway_data_quality": DataQuality.HISTORICAL.value,
        }
    ])

    # 1. Observation timestamp later than prediction timestamp -> MUST NOT join
    obs_later = pd.DataFrame([{
        "station_code": "DDU",
        "observation_timestamp": "2025-12-01T11:00:00Z",
        "temperature": 12.0,
        "weather_observation_type": "HISTORICAL_OBSERVATION",
        "weather_data_quality": DataQuality.HISTORICAL.value,
        "weather_data_source": "imd",
    }])
    j1 = attach_historical_weather(stops, obs_later, prediction_time_col="prediction_timestamp")
    assert pd.isna(j1.loc[0, "temperature"])
    assert j1.loc[0, "weather_observation_type"] == "MISSING"
    assert j1.loc[0, "railway_data_quality"] == DataQuality.HISTORICAL.value

    # 2. Forecast issued AFTER prediction timestamp -> MUST NOT join
    fc_after = pd.DataFrame([{
        "station_code": "DDU",
        "observation_timestamp": "2025-12-01T12:00:00Z",
        "forecast_issue_timestamp": "2025-12-01T10:30:00Z",
        "forecast_target_timestamp": "2025-12-01T12:00:00Z",
        "temperature": 13.0,
        "weather_observation_type": "ARCHIVED_FORECAST",
        "weather_data_quality": DataQuality.ESTIMATED.value,
        "weather_data_source": "open-meteo-forecast",
    }])
    j2 = attach_historical_weather(stops, fc_after, prediction_time_col="prediction_timestamp")
    assert pd.isna(j2.loc[0, "temperature"])

    # 3. Forecast issued BEFORE prediction timestamp -> SHOULD join
    fc_before = pd.DataFrame([{
        "station_code": "DDU",
        "observation_timestamp": "2025-12-01T12:00:00Z",
        "forecast_issue_timestamp": "2025-12-01T09:00:00Z",
        "forecast_target_timestamp": "2025-12-01T12:00:00Z",
        "temperature": 14.0,
        "weather_observation_type": "ARCHIVED_FORECAST",
        "weather_data_quality": DataQuality.ESTIMATED.value,
        "weather_data_source": "open-meteo-forecast",
    }])
    j3 = attach_historical_weather(stops, fc_before, prediction_time_col="prediction_timestamp")
    assert j3.loc[0, "temperature"] == 14.0
    assert j3.loc[0, "weather_observation_type"] == "ARCHIVED_FORECAST"

    # 4. Empty weather join preserves railway_data_quality
    j4 = attach_historical_weather(stops, pd.DataFrame(), prediction_time_col="prediction_timestamp")
    assert j4.loc[0, "railway_data_quality"] == DataQuality.HISTORICAL.value
    assert j4.loc[0, "weather_data_quality"] == DataQuality.MISSING.value


def test_out_of_order_sequence_raises_and_interleaved_journeys_succeed():
    # Out-of-order within same journey across chunks -> JourneyOrderingError
    state = {}
    c1 = pd.DataFrame([{
        "train_number": "12301", "journey_date": "2025-12-01", "station_code": "DDU", "station_sequence": 3,
        "scheduled_arrival": "2025-12-01T10:00:00Z", "actual_arrival": "2025-12-01T10:10:00Z", "arrival_reported": True,
    }])
    clean_historical_dataframe(c1, prior_journey_state=state)
    c2_bad = pd.DataFrame([{
        "train_number": "12301", "journey_date": "2025-12-01", "station_code": "HWH", "station_sequence": 1,
        "scheduled_arrival": "2025-12-01T05:00:00Z", "actual_arrival": "2025-12-01T05:05:00Z", "arrival_reported": True,
    }])
    with pytest.raises(JourneyOrderingError):
        clean_historical_dataframe(c2_bad, prior_journey_state=state)

    # Interleaved journeys (12301 seq 1, 12302 seq 1, 12301 seq 2) -> valid!
    interleaved = pd.DataFrame([
        {"train_number": "12301", "journey_date": "2025-12-01", "station_code": "HWH", "station_sequence": 1, "scheduled_arrival": "2025-12-01T05:00:00Z", "actual_arrival": "2025-12-01T05:10:00Z", "arrival_reported": True, "arrival_delay_minutes": 10},
        {"train_number": "12302", "journey_date": "2025-12-01", "station_code": "NDLS", "station_sequence": 1, "scheduled_arrival": "2025-12-01T06:00:00Z", "actual_arrival": "2025-12-01T06:20:00Z", "arrival_reported": True, "arrival_delay_minutes": 20},
        {"train_number": "12301", "journey_date": "2025-12-01", "station_code": "DDU", "station_sequence": 2, "scheduled_arrival": "2025-12-01T10:00:00Z", "actual_arrival": "2025-12-01T10:15:00Z", "arrival_reported": True, "arrival_delay_minutes": 15},
    ])
    cleaned = clean_historical_dataframe(interleaved)
    assert cleaned.loc[2, "previous_station_delay"] == 10.0


def test_cross_chunk_duplicates_and_joint_eta_and_fog_readiness():
    acc = IncrementalQualityAccumulator(thresholds=ValidationThresholds(min_eta_observed_targets=2, min_fog_samples=1))
    # Row 1: valid features, missing target
    # Row 2: valid target, missing scheduled_arrival (invalid feature)
    # Row 3: valid joint sample + weather features (NO fog label)
    chunk1 = pd.DataFrame([
        {
            "train_number": "12301", "journey_date": "2025-12-01", "station_code": "HWH", "station_sequence": 1,
            "scheduled_arrival": "2025-12-01T05:00:00Z", "actual_arrival": None, "arrival_reported": True,
            "temperature": 14.0, "humidity": 90.0,
        },
        {
            "train_number": "12301", "journey_date": "2025-12-01", "station_code": "ASN", "station_sequence": 2,
            "scheduled_arrival": None, "actual_arrival": "2025-12-01T08:00:00Z", "arrival_reported": True,
            "temperature": 14.0, "humidity": 90.0,
        },
        {
            "train_number": "12301", "journey_date": "2025-12-01", "station_code": "DDU", "station_sequence": 3,
            "scheduled_arrival": "2025-12-01T10:00:00Z", "actual_arrival": "2025-12-01T10:10:00Z", "arrival_reported": True,
            "temperature": 14.0, "humidity": 95.0,
        },
    ])
    # Chunk 2 repeats Row 3 -> cross-chunk duplicate!
    chunk2 = chunk1.iloc[[2]].copy()
    acc.update(chunk1)
    acc.update(chunk2)
    report = acc.finalize()

    assert report.duplicate_records == 1
    assert report.valid_observed_targets == 3  # Row 2 + Row 3 + dup Row 3
    assert report.valid_feature_rows == 3  # Row 1 + Row 3 + dup Row 3
    assert report.joint_eta_training_samples == 1  # Only Row 3 (non-dup with BOTH valid features and valid target!)
    assert report.eta_training_ready is False
    assert report.fog_labeled_samples == 0
    assert report.fog_training_ready is False


def test_chunked_pipeline_identical_across_chunksizes_and_preserves_existing_on_failure(tmp_path):
    csv_path = tmp_path / "hf_sample.csv"
    df = pd.DataFrame([
        {
            "train_number": "12301", "train_name": "Rajdhani", "start_date": "2025-12-01", "seq": 1, "station_code": "HWH",
            "scheduled_arrival": "2025-12-01T16:50:00+05:30", "actual_arrival": "2025-12-01T17:00:00+05:30",
            "scheduled_departure": "2025-12-01T16:55:00+05:30", "actual_departure": "2025-12-01T17:05:00+05:30",
            "arrival_reported": True, "departure_reported": True, "arrival_delay_min": 10, "departure_delay_min": 10,
        },
        {
            "train_number": "12301", "train_name": "Rajdhani", "start_date": "2025-12-01", "seq": 2, "station_code": "ASN",
            "scheduled_arrival": "2025-12-01T19:00:00+05:30", "actual_arrival": None,
            "scheduled_departure": "2025-12-01T19:05:00+05:30", "actual_departure": None,
            "arrival_reported": False, "departure_reported": False, "arrival_delay_min": 15, "departure_delay_min": 15,
        },
        {
            "train_number": "12301", "train_name": "Rajdhani", "start_date": "2025-12-01", "seq": 3, "station_code": "DDU",
            "scheduled_arrival": "2025-12-02T01:00:00+05:30", "actual_arrival": "2025-12-02T01:25:00+05:30",
            "scheduled_departure": "2025-12-02T01:10:00+05:30", "actual_departure": "2025-12-02T01:35:00+05:30",
            "arrival_reported": True, "departure_reported": True, "arrival_delay_min": 25, "departure_delay_min": 25,
        },
    ])
    df.to_csv(csv_path, index=False)

    pq_1 = tmp_path / "out_1.parquet"
    pq_2 = tmp_path / "out_2.parquet"
    r1 = run_historical_pipeline(str(csv_path), str(pq_1), chunksize=1, min_training_rows=2)
    r2 = run_historical_pipeline(str(csv_path), str(pq_2), chunksize=2, min_training_rows=2)

    assert r1.output_dataset_version is not None and r1.output_dataset_version.startswith("sha256:")
    pd.testing.assert_frame_equal(pd.read_parquet(pq_1), pd.read_parquet(pq_2))

    # Failed replacement run MUST preserve existing valid pq_1!
    orig_bytes = pq_1.read_bytes()
    with patch("data.pipeline.pq.ParquetWriter", side_effect=RuntimeError("disk full")):
        with pytest.raises(RuntimeError, match="disk full"):
            run_historical_pipeline(str(csv_path), str(pq_1), chunksize=1)
    assert pq_1.read_bytes() == orig_bytes
    assert not (tmp_path / "out_1.parquet.tmp").exists()


def test_hf_metadata_verification_and_download_integrity(tmp_path):
    # 1. Metadata verification failure propagates cleanly
    with patch("data.historical_ingest.requests.get", side_effect=requests.ConnectionError("offline")):
        with pytest.raises(requests.ConnectionError):
            fetch_hf_dataset_metadata()

    # 2. Successful metadata + SHA-256 + revision pinning
    meta_resp = MagicMock()
    meta_resp.json.return_value = {"sha": "abc123def", "cardData": {"license": "cc-by-4.0"}}
    dl_resp = MagicMock()
    dl_resp.__enter__ = MagicMock(return_value=dl_resp)
    dl_resp.__exit__ = MagicMock(return_value=False)
    dl_resp.iter_content.return_value = [b"parquet-bytes"]

    dest = tmp_path / "hf.parquet"
    with patch("data.historical_ingest.requests.get", side_effect=[meta_resp, dl_resp]) as mock_get:
        prov = download_hf_dataset_file(dest_path=str(dest))
        assert prov.verified_live_metadata is True
        assert prov.commit_sha == "abc123def"
        assert prov.license == "cc-by-4.0"
        assert prov.file_size_bytes == len(b"parquet-bytes")
        assert prov.sha256_checksum == hashlib.sha256(b"parquet-bytes").hexdigest()
        assert "/resolve/abc123def/" in mock_get.call_args_list[1].args[0]

    # 3. Download interruption cleans up .tmp
    dest2 = tmp_path / "hf_fail.parquet"
    bad_dl = MagicMock()
    bad_dl.__enter__ = MagicMock(return_value=bad_dl)
    bad_dl.__exit__ = MagicMock(return_value=False)
    bad_dl.iter_content.side_effect = requests.Timeout("interrupted")
    with patch("data.historical_ingest.requests.get", side_effect=[meta_resp, bad_dl]):
        with pytest.raises(requests.Timeout):
            download_hf_dataset_file(dest_path=str(dest2))
    assert not dest2.exists()
    assert not (tmp_path / "hf_fail.parquet.tmp").exists()


def test_schema_mismatch_raises(tmp_path):
    bad_csv = tmp_path / "bad_schema.csv"
    pd.DataFrame([{"train_id": "12301", "station": "DDU"}]).to_csv(bad_csv, index=False)
    with pytest.raises(SchemaMismatchError):
        run_historical_pipeline(str(bad_csv), str(tmp_path / "bad.parquet"))
