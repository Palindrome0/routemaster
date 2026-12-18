"""Stage 2.2.1 — Final Integrity Fixes. One or more tests per correction.

Rows below are minimal structural fixtures for exercising code paths; they are not railway datasets.
"""

import glob
import hashlib
import os
import tempfile
from unittest.mock import MagicMock, patch

import pandas as pd
import pytest
import requests

from backend.models import DataQuality, DataQualityReport, DatasetProvenance
from data.cleaning import (
    JourneyOrderingError,
    clean_historical_dataframe,
    clean_historical_dataframe_with_stats,
    observed_arrival_mask,
)
from data.historical_ingest import ChecksumMismatchError, verify_file_integrity
from data.pipeline import SchemaDriftError, run_historical_pipeline
from data.validation import (
    IncrementalQualityAccumulator,
    SQLiteDuplicateTracker,
    ValidationThresholds,
    validate_historical_dataframe,
)
from data.weather_history import OpenMeteoHistoricalClient, attach_historical_weather


# --------------------------------------------------------------------------------------- helpers
def src_row(t="12301", d="2025-12-01", seq=1, st="HWH", sa="2025-12-01T10:00:00+05:30",
            aa="2025-12-01T10:10:00+05:30", rep=True, delay=10, name="Rajdhani"):
    return {
        "train_number": t, "train_name": name, "start_date": d, "seq": seq, "station_code": st,
        "scheduled_arrival": sa, "actual_arrival": aa, "scheduled_departure": sa, "actual_departure": aa,
        "arrival_reported": rep, "departure_reported": rep,
        "arrival_delay_min": delay, "departure_delay_min": delay,
    }


def run(tmp_path, name, rows, **kw):
    csv = tmp_path / f"{name}.csv"
    pd.DataFrame(rows).to_csv(csv, index=False)
    out = tmp_path / f"{name}.parquet"
    report = run_historical_pipeline(str(csv), str(out), **kw)
    return report, (pd.read_parquet(out) if out.exists() else None), csv, out


def clean_row(t="12301", d="2025-12-01", st="A", seq=1, sched="2025-12-01T10:00:00Z",
              actual="2025-12-01T10:10:00Z", reported=True, delay=10, **extra):
    r = {"train_number": t, "journey_date": d, "station_code": st, "station_sequence": seq,
         "scheduled_arrival": sched, "actual_arrival": actual, "arrival_reported": reported,
         "arrival_delay_minutes": delay}
    r.update(extra)
    return r


# ============================================================ FIX 1: weather join keeps row order
def test_weather_join_preserves_row_order_and_index():
    stops = pd.DataFrame(
        [
            {"station_code": "HWH", "prediction_timestamp": "2025-12-01T10:00Z", "k": 1},
            {"station_code": "ASN", "prediction_timestamp": "2025-12-01T09:00Z", "k": 2},
            {"station_code": "DDU", "prediction_timestamp": None, "k": 3},
            {"station_code": "GAYA", "prediction_timestamp": "2025-12-01T08:00Z", "k": 4},
        ],
        index=[40, 30, 20, 10],
    )
    wx = pd.DataFrame(
        [{"station_code": s, "observation_timestamp": "2025-12-01T07:30:00Z", "temperature": 10.0 + i}
         for i, s in enumerate(["HWH", "ASN", "DDU", "GAYA"])]
    )
    out = attach_historical_weather(stops, wx)
    assert out["k"].tolist() == [1, 2, 3, 4]
    assert out.index.tolist() == [40, 30, 20, 10]
    assert out["station_code"].tolist() == ["HWH", "ASN", "DDU", "GAYA"]
    assert out.loc[40, "temperature"] == 10.0 and out.loc[10, "temperature"] == 13.0
    assert pd.isna(out.loc[20, "temperature"])  # null prediction timestamp -> no weather
    for helper in ("_pred_ts", "_avail_ts", "_station_key", "_row_order"):
        assert helper not in out.columns


def test_weather_join_keeps_weather_columns_when_no_stop_has_prediction_timestamp():
    stops = pd.DataFrame([{"station_code": "HWH", "prediction_timestamp": None}])
    wx = pd.DataFrame([{"station_code": "HWH", "observation_timestamp": "2025-12-01T07:30:00Z",
                        "temperature": 10.0, "humidity": 80.0}])
    out = attach_historical_weather(stops, wx)
    assert {"temperature", "humidity"} <= set(out.columns)
    assert out.loc[0, "weather_observation_type"] == "MISSING"
    assert out.loc[0, "weather_data_quality"] == DataQuality.MISSING.value


def test_weather_join_matches_station_code_case_insensitively_without_altering_it():
    stops = pd.DataFrame([{"station_code": "DDU", "prediction_timestamp": "2025-12-01T10:00Z"}])
    wx = pd.DataFrame([{"station_code": " ddu ", "observation_timestamp": "2025-12-01T09:00:00Z", "temperature": 9.0}])
    out = attach_historical_weather(stops, wx)
    assert out.loc[0, "temperature"] == 9.0
    assert out.loc[0, "station_code"] == "DDU"


def test_weather_join_still_rejects_future_weather_after_reordering_fix():
    stops = pd.DataFrame([{"station_code": "DDU", "prediction_timestamp": "2025-12-01T10:00Z"}])
    wx = pd.DataFrame([{"station_code": "DDU", "observation_timestamp": "2025-12-01T10:00:01Z", "temperature": 9.0}])
    assert pd.isna(attach_historical_weather(stops, wx).loc[0, "temperature"])


# ============================================================ FIX 2: weather client retry policy
def _http_response(status):
    r = MagicMock()
    r.status_code = status
    r.text = "err"
    return r


def test_weather_client_does_not_retry_client_errors():
    client = OpenMeteoHistoricalClient(max_retries=3, base_backoff_sec=0.0)
    with patch("data.weather_history.requests.get", return_value=_http_response(400)) as get, \
            patch("data.weather_history.time.sleep") as sleep:
        with pytest.raises(requests.HTTPError):
            client.fetch_station_history("DDU", 25.0, 83.0, "2025-12-01", "2025-12-02")
    assert get.call_count == 1
    sleep.assert_not_called()


def test_weather_client_still_retries_server_errors_and_succeeds():
    client = OpenMeteoHistoricalClient(max_retries=3, base_backoff_sec=0.0)
    ok = _http_response(200)
    ok.json.return_value = {"timezone": "UTC", "hourly": {"time": ["2025-12-01T00:00"], "temperature_2m": [10.0]}}
    with patch("data.weather_history.requests.get", side_effect=[_http_response(503), _http_response(429), ok]) as get, \
            patch("data.weather_history.time.sleep"):
        df = client.fetch_station_history("DDU", 25.0, 83.0, "2025-12-01", "2025-12-02")
    assert get.call_count == 3
    assert len(df) == 1


# ============================================================ FIX 3: cleaning — journey keys
def test_null_journey_key_rows_do_not_share_lag_state_or_crash():
    df = pd.DataFrame([
        clean_row(d=None, seq=1, delay=10),
        clean_row(d=None, seq=2, st="B", sched="2025-12-09T10:00:00Z", actual="2025-12-09T10:05:00Z", delay=5),
        clean_row(seq=None, st="C"),
        clean_row(t=None, seq=1, st="D"),
    ])
    out, stats = clean_historical_dataframe_with_stats(df)  # previously: ValueError on NaN sequence
    assert out["previous_station_delay"].isna().all()
    assert set(out["previous_arrival_status"]) == {"UNAVAILABLE"}
    assert stats.unkeyed_rows == 4


def test_null_journey_key_rows_never_raise_ordering_error():
    df = pd.DataFrame([clean_row(d=None, seq=5), clean_row(d=None, seq=1, st="B")])
    clean_historical_dataframe(df)  # would be a false JourneyOrderingError if both shared key (train, 'nan')


def test_valid_journeys_still_enforce_ordering_and_lag():
    df = pd.DataFrame([clean_row(seq=1, delay=10), clean_row(seq=2, st="B", delay=15)])
    out = clean_historical_dataframe(df)
    assert out.loc[1, "previous_station_delay"] == 10.0
    with pytest.raises(JourneyOrderingError):
        clean_historical_dataframe(pd.DataFrame([clean_row(seq=2, st="B"), clean_row(seq=1)]))


# ============================================================ FIX 4: cleaning — duplicates & stats
def test_in_chunk_duplicates_first_occurrence_wins():
    df = pd.DataFrame([clean_row(seq=1, delay=10), clean_row(seq=1, delay=99)])
    out, stats = clean_historical_dataframe_with_stats(df)
    assert out["arrival_delay_minutes"].tolist() == [10]
    assert stats.duplicates_dropped == 1


def test_cleaning_stats_count_dropped_and_coerced_data():
    df = pd.DataFrame([
        clean_row(seq=1, actual_departure="2025-12-01T09:00:00Z"),   # departs before it arrived -> dropped
        clean_row(seq=2, st="B", sched="not-a-time"),                # invalid timestamp coerced to NaT
        clean_row(seq=2, st="B"),                                    # duplicate of previous key -> dropped
    ])
    df["actual_departure"] = df["actual_departure"].fillna("2025-12-01T10:20:00Z")
    out, stats = clean_historical_dataframe_with_stats(df)
    assert stats.rows_in == 3
    assert stats.impossible_durations_dropped == 1
    assert stats.invalid_timestamps_coerced == 1
    assert stats.duplicates_dropped == 1
    assert stats.rows_dropped == 2
    assert len(out) == 1


def test_clean_historical_dataframe_signature_and_result_unchanged():
    df = pd.DataFrame([clean_row(seq=1), clean_row(seq=2, st="B")])
    a = clean_historical_dataframe(df)
    b, _ = clean_historical_dataframe_with_stats(df)
    pd.testing.assert_frame_equal(a, b)


# ============================================================ FIX 5: lag leakage vs prediction time
def test_previous_delay_withheld_if_previous_arrival_is_after_prediction_time():
    df = pd.DataFrame([
        clean_row(seq=1, actual="2025-12-01T10:10:00Z", delay=10, prediction_timestamp="2025-12-01T09:00:00Z"),
        # predicted at 10:05, but stop 1 only arrived at 10:10 -> its delay was NOT yet knowable
        clean_row(seq=2, st="B", sched="2025-12-01T11:00:00Z", actual="2025-12-01T11:12:00Z", delay=12,
                  prediction_timestamp="2025-12-01T10:05:00Z"),
        # predicted at 11:30, after stop 2 arrived at 11:12 -> allowed
        clean_row(seq=3, st="C", sched="2025-12-01T12:00:00Z", actual="2025-12-01T12:20:00Z", delay=20,
                  prediction_timestamp="2025-12-01T11:30:00Z"),
    ])
    out = clean_historical_dataframe(df)
    assert pd.isna(out.loc[1, "previous_station_delay"])
    assert out.loc[1, "previous_arrival_status"] == "UNAVAILABLE"
    assert out.loc[2, "previous_station_delay"] == 12.0
    assert out.loc[2, "previous_arrival_status"] == "OBSERVED"


def test_legacy_three_tuple_journey_state_is_still_accepted():
    state = {("12301", "2025-12-01"): (1, 7.0, "OBSERVED")}  # Stage 2.2 state shape
    out = clean_historical_dataframe(pd.DataFrame([clean_row(seq=2, st="B")]), prior_journey_state=state)
    assert out.loc[0, "previous_station_delay"] == 7.0
    assert len(state[("12301", "2025-12-01")]) == 4  # upgraded in place


# ============================================================ FIX 6: one definition of "observed"
def test_null_arrival_reported_is_not_observed_in_cleaning_or_validation():
    df = pd.DataFrame([clean_row(reported=None)])
    assert observed_arrival_mask(df["actual_arrival"], df["arrival_reported"]).tolist() == [False]
    cleaned = clean_historical_dataframe(df)
    assert cleaned.loc[0, "railway_data_quality"] == DataQuality.ESTIMATED.value
    assert validate_historical_dataframe(df).observed_timing_rows == 0


def test_observed_mask_variants():
    ts = pd.Series(["2025-12-01T10:00:00Z", "2025-12-01T10:00:00Z", None, "2025-12-01T10:00:00Z", "2025-12-01T10:00:00Z"])
    flags = pd.Series([True, False, True, "true", "False"], dtype=object)
    assert observed_arrival_mask(ts, flags).tolist() == [True, False, False, True, False]
    assert observed_arrival_mask(ts).tolist() == [True, True, False, True, True]  # no flag column


# ============================================================ FIX 7: validation counts
def test_valid_rows_uses_union_of_defects_not_sum():
    rows = [
        {"train_number": "BAD", "journey_date": "2025-12-01", "station_code": "A", "station_sequence": 1},
        {"train_number": "BAD", "journey_date": "2025-12-01", "station_code": "A", "station_sequence": 1},  # dup AND bad id
        {"train_number": "12302", "journey_date": "2025-12-01", "station_code": "A", "station_sequence": 1},
    ]
    rep = validate_historical_dataframe(pd.DataFrame(rows))
    assert rep.total_rows == 3
    assert rep.valid_rows == 1  # previously 0: the duplicated bad-id row was subtracted twice


def test_dedup_key_treats_int_and_float_sequence_as_same_stop_across_chunks():
    base = {"train_number": "12301", "journey_date": "2025-12-01", "station_code": "A"}
    acc = IncrementalQualityAccumulator()
    acc.update(pd.DataFrame([{**base, "station_sequence": 1}]))
    acc.update(pd.DataFrame([{**base, "station_sequence": 1.0}, {**base, "station_sequence": float("nan")}]))
    rep = acc.finalize()
    assert rep.duplicate_records == 1


def test_fog_labeled_samples_exclude_duplicates():
    row = {"train_number": "12301", "journey_date": "2025-12-01", "station_code": "A", "station_sequence": 1,
           "temperature": 10.0, "humidity": 90.0, "fog_severity_label": 2}
    rep = validate_historical_dataframe(pd.DataFrame([row, row]), min_training_rows=1)
    assert rep.duplicate_records == 1
    assert rep.fog_labeled_samples == 1


def test_validate_historical_dataframe_cleans_tracker_even_if_update_raises():
    before = set(glob.glob(os.path.join(tempfile.gettempdir(), "fogchain_dedup_*")))
    with patch.object(IncrementalQualityAccumulator, "update", side_effect=RuntimeError("boom")):
        with pytest.raises(RuntimeError):
            validate_historical_dataframe(pd.DataFrame([clean_row()]))
    after = set(glob.glob(os.path.join(tempfile.gettempdir(), "fogchain_dedup_*")))
    assert after <= before


def test_sqlite_tracker_close_is_idempotent():
    t = SQLiteDuplicateTracker()
    t.close()
    t.close()


def test_report_model_new_fields_are_backward_compatible():
    rep = DataQualityReport(total_rows=1, valid_rows=1)  # Stage 2.2 style construction
    assert rep.rows_read == 0 and rep.rows_dropped_in_cleaning == 0


# ============================================================ FIX 8: pipeline output integrity
def test_pipeline_removes_cross_chunk_duplicates_from_output_and_reports_them(tmp_path):
    rows = [src_row(seq=1), src_row(seq=2, st="ASN"), src_row(seq=2, st="ASN")]
    report, df, *_ = run(tmp_path, "dup", rows, chunksize=2)  # duplicate lands in the second chunk
    assert len(df) == 2
    assert not df.duplicated(["train_number", "journey_date", "station_code", "station_sequence"]).any()
    assert report.duplicate_records == 1
    assert report.rows_read == 3 and report.rows_dropped_in_cleaning == 1
    assert report.total_rows == 2


def test_pipeline_output_is_identical_for_any_chunksize_even_with_conflicting_duplicates(tmp_path):
    rows = [
        src_row(seq=1, delay=10),
        src_row(seq=1, delay=99, aa="2025-12-01T11:39:00+05:30"),  # conflicting duplicate
        src_row(seq=2, st="ASN", sa="2025-12-01T12:00:00+05:30", aa="2025-12-01T12:05:00+05:30", delay=5),
    ]
    frames = []
    for i, cs in enumerate((1, 2, 100)):
        _, df, *_ = run(tmp_path, f"inv{i}", rows, chunksize=cs)
        frames.append(df)
    for other in frames[1:]:
        pd.testing.assert_frame_equal(frames[0], other)
    assert frames[0]["arrival_delay_minutes"].tolist() == [10.0, 5.0]  # first occurrence wins everywhere


def test_pipeline_report_accounts_for_rows_cleaning_removed(tmp_path):
    bad_duration = src_row(seq=2, st="ASN")
    bad_duration["actual_departure"] = "2025-12-01T09:00:00+05:30"
    rows = [src_row(seq=1), bad_duration, src_row(seq=3, st="DDU", sa="garbage")]
    report, df, *_ = run(tmp_path, "acct", rows, chunksize=10)
    assert len(df) == 2
    assert report.rows_read == 3
    assert report.rows_dropped_in_cleaning == 1
    assert report.impossible_durations == 1      # previously always 0 in the pipeline
    assert report.invalid_timestamps >= 1        # previously always 0 in the pipeline


def test_pipeline_all_rows_dropped_explains_why(tmp_path):
    bad = src_row()
    bad["actual_departure"] = "2025-12-01T09:00:00+05:30"
    report, df, *_ = run(tmp_path, "alldrop", [bad], chunksize=10)
    assert df is None and report.total_rows == 0
    assert "after cleaning" in report.blocking_reasons[0]
    assert report.rows_dropped_in_cleaning == 1


def test_pipeline_schema_is_stable_when_first_chunk_has_all_null_column(tmp_path):
    rows = [src_row(seq=1, name=None), src_row(seq=2, st="ASN", name="Rajdhani")]
    report, df, *_ = run(tmp_path, "nullfirst", rows, chunksize=1)  # previously: ArrowInvalid on chunk 2
    assert df["train_name"].tolist()[1] == "Rajdhani"
    assert len(df) == 2


def test_pipeline_numeric_columns_have_canonical_types(tmp_path):
    rows = [src_row(seq=1, delay=10), src_row(seq=2, st="ASN", delay=12.5)]
    _, df, _, out = run(tmp_path, "types", rows, chunksize=1)
    import pyarrow.parquet as pq
    schema = pq.read_schema(out)
    assert str(schema.field("arrival_delay_minutes").type) == "double"
    assert str(schema.field("station_sequence").type) == "int64"
    assert str(schema.field("arrival_reported").type) == "bool"
    assert df["arrival_delay_minutes"].tolist() == [10.0, 12.5]


def test_pipeline_unwritable_value_raises_schema_drift_error_and_keeps_existing_output(tmp_path):
    good, _, _, out = run(tmp_path, "keep", [src_row()], chunksize=10)
    before = out.read_bytes()
    bad_rows = [src_row(seq=1), src_row(seq=2, st="ASN", rep="maybe")]  # bool column fixed by chunk 1
    csv = tmp_path / "bad_flag.csv"
    pd.DataFrame(bad_rows).to_csv(csv, index=False)
    with pytest.raises(SchemaDriftError):
        run_historical_pipeline(str(csv), str(out), chunksize=1)
    assert out.read_bytes() == before
    assert not (tmp_path / "keep.parquet.tmp").exists()


# ============================================================ FIX 9: weather path through the pipeline
WX = pd.DataFrame([
    {"station_code": "HWH", "observation_timestamp": "2025-12-01T03:00:00Z", "temperature": 12.0, "humidity": 90.0,
     "weather_observation_type": "HISTORICAL_REANALYSIS", "weather_data_source": "open-meteo-archive",
     "weather_data_quality": DataQuality.HISTORICAL.value},
    # ASN weather is AFTER the stop's prediction time (13:30Z - 60 min = 12:30Z) -> must never be joined
    {"station_code": "ASN", "observation_timestamp": "2025-12-01T13:00:00Z", "temperature": 99.0, "humidity": 10.0,
     "weather_observation_type": "HISTORICAL_REANALYSIS", "weather_data_source": "open-meteo-archive",
     "weather_data_quality": DataQuality.HISTORICAL.value},
])
WX_ROWS = [
    src_row(seq=1),  # HWH 10:00+05:30 = 04:30Z -> prediction 03:30Z
    src_row(seq=2, st="ASN", sa="2025-12-01T19:00:00+05:30", aa="2025-12-01T19:05:00+05:30", delay=5),
    src_row(t="12302", seq=1, st="HWH", sa="2025-12-01T10:00:00+05:30", aa="2025-12-01T10:03:00+05:30", delay=3),
]


def test_pipeline_weather_without_prediction_time_fails_fast_and_cleanly(tmp_path):
    csv = tmp_path / "w.csv"
    pd.DataFrame(WX_ROWS).to_csv(csv, index=False)
    out = tmp_path / "w.parquet"
    with pytest.raises(ValueError, match="prediction_horizon_min"):
        run_historical_pipeline(str(csv), str(out), weather_df=WX)
    assert not out.exists() and not (tmp_path / "w.parquet.tmp").exists()


def test_pipeline_weather_with_horizon_is_leak_free_ordered_and_chunk_invariant(tmp_path):
    frames = []
    for i, cs in enumerate((1, 2, 100)):
        _, df, *_ = run(tmp_path, f"wx{i}", WX_ROWS, weather_df=WX, prediction_horizon_min=60, chunksize=cs)
        frames.append(df)
    for other in frames[1:]:
        pd.testing.assert_frame_equal(frames[0], other)
    df = frames[0]
    assert df[["train_number", "station_code"]].values.tolist() == [["12301", "HWH"], ["12301", "ASN"], ["12302", "HWH"]]
    assert df.loc[0, "temperature"] == 12.0
    assert pd.isna(df.loc[1, "temperature"])            # ASN weather postdates prediction time
    assert df.loc[1, "weather_observation_type"] == "MISSING"
    assert df.loc[2, "temperature"] == 12.0


def test_pipeline_horizon_also_blocks_previous_delay_leakage(tmp_path):
    rows = [
        # Train is 3 h late at stop 1 (actual 13:00 local); stop 2 is scheduled 11:00 local, so a prediction
        # made 30 min before schedule (10:30) cannot know stop 1's delay yet.
        src_row(seq=1, sa="2025-12-01T10:00:00+05:30", aa="2025-12-01T13:00:00+05:30", delay=180),
        src_row(seq=2, st="ASN", sa="2025-12-01T11:00:00+05:30", aa="2025-12-01T14:00:00+05:30", delay=180),
        src_row(seq=3, st="DDU", sa="2025-12-01T20:00:00+05:30", aa="2025-12-01T20:10:00+05:30", delay=10),
    ]
    _, df, *_ = run(tmp_path, "lag", rows, prediction_horizon_min=30, chunksize=2)
    assert pd.isna(df.loc[1, "previous_station_delay"])
    assert df.loc[1, "previous_arrival_status"] == "UNAVAILABLE"
    assert df.loc[2, "previous_station_delay"] == 180.0  # stop 3 predicted at 19:30, after stop 2 arrived 14:00


# ============================================================ FIX 10: input integrity & cleanup
def _provenance_for(path):
    data = path.read_bytes()
    return DatasetProvenance(
        source_dataset="pjay-in/indian-railways-delays",
        verified_live_metadata=True,
        commit_sha="abc",
        file_size_bytes=len(data),
        sha256_checksum=hashlib.sha256(data).hexdigest(),
    )


def test_pipeline_verifies_input_checksum_when_provenance_has_one(tmp_path):
    csv = tmp_path / "in.csv"
    pd.DataFrame([src_row()]).to_csv(csv, index=False)
    prov = _provenance_for(csv)
    out = tmp_path / "ok.parquet"
    report = run_historical_pipeline(str(csv), str(out), provenance=prov)
    assert report.total_rows == 1 and report.provenance.sha256_checksum == prov.sha256_checksum

    csv.write_text(csv.read_text() + "\n")  # tamper (size and hash both change)
    out2 = tmp_path / "tampered.parquet"
    with pytest.raises(ChecksumMismatchError):
        run_historical_pipeline(str(csv), str(out2), provenance=prov)
    assert not out2.exists()


def test_checksum_mismatch_with_same_size_is_detected_and_existing_output_preserved(tmp_path):
    csv = tmp_path / "in.csv"
    pd.DataFrame([src_row()]).to_csv(csv, index=False)
    prov = _provenance_for(csv)
    out = tmp_path / "keep.parquet"
    run_historical_pipeline(str(csv), str(out), provenance=prov)
    kept = out.read_bytes()

    raw = bytearray(csv.read_bytes())
    raw[0] = ord("X") if raw[0] != ord("X") else ord("Y")  # same length, different content
    csv.write_bytes(bytes(raw))
    with pytest.raises(ChecksumMismatchError, match="SHA-256"):
        run_historical_pipeline(str(csv), str(out), provenance=prov)
    assert out.read_bytes() == kept


def test_verify_file_integrity_skips_unset_fields(tmp_path):
    f = tmp_path / "x.bin"
    f.write_bytes(b"abc")
    verify_file_integrity(str(f), DatasetProvenance(source_dataset="s"))  # nothing recorded -> nothing to verify
    with pytest.raises(ChecksumMismatchError, match="bytes"):
        verify_file_integrity(str(f), DatasetProvenance(source_dataset="s", file_size_bytes=4))


def test_pipeline_cleans_tmp_and_dedup_db_on_keyboard_interrupt(tmp_path):
    csv = tmp_path / "ki.csv"
    pd.DataFrame([src_row()]).to_csv(csv, index=False)
    out = tmp_path / "ki.parquet"
    before = set(glob.glob(os.path.join(tempfile.gettempdir(), "fogchain_dedup_*")))
    with patch("data.pipeline.pq.ParquetWriter.write_table", side_effect=KeyboardInterrupt):
        with pytest.raises(KeyboardInterrupt):
            run_historical_pipeline(str(csv), str(out))
    after = set(glob.glob(os.path.join(tempfile.gettempdir(), "fogchain_dedup_*")))
    assert after <= before
    assert not out.exists() and not (tmp_path / "ki.parquet.tmp").exists()


def test_pipeline_cleans_dedup_db_when_output_directory_cannot_be_created(tmp_path):
    csv = tmp_path / "d.csv"
    pd.DataFrame([src_row()]).to_csv(csv, index=False)
    blocker = tmp_path / "file_not_dir"
    blocker.write_text("x")
    before = set(glob.glob(os.path.join(tempfile.gettempdir(), "fogchain_dedup_*")))
    with pytest.raises(OSError):
        run_historical_pipeline(str(csv), str(blocker / "sub" / "out.parquet"))
    after = set(glob.glob(os.path.join(tempfile.gettempdir(), "fogchain_dedup_*")))
    assert after <= before
