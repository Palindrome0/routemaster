"""Dataset validation, disk-backed cross-chunk duplicate tracking, and readiness gating.

Note on thresholds:
All defaults in `ValidationThresholds` are configurable engineering priors
for initial corridor datasets; they are NOT universal railway standards and
should be tuned per corridor and model family.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import os
import sqlite3
import tempfile
from typing import Any, Optional

import pandas as pd

from backend.models import DataQualityReport, DatasetProvenance
from data.cleaning import observed_arrival_mask


@dataclass(frozen=True)
class ValidationThresholds:
    """Configurable thresholds for ingestion, cleaning, ETA training, and fog training."""

    min_eta_observed_targets: int = 500
    max_missing_target_pct: float = 40.0
    delay_mismatch_tolerance_min: float = 2.0
    min_fog_samples: int = 500
    max_missing_weather_pct: float = 50.0
    fog_target_col: str = "fog_severity_label"


def _normalize_key_part(value: Any) -> str:
    """Canonical text for one dedup-key component.

    Integral floats collapse to ints (`1.0` -> `"1"`) so a `station_sequence` that is int64 in one chunk and
    float64 in another (because a NaN appeared) cannot make the same stop look like two different stops.
    """
    if value is None or value is pd.NA:
        return "<NA>"
    try:
        if pd.isna(value):
            return "<NA>"
    except (TypeError, ValueError):
        pass
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    if hasattr(value, "item") and not isinstance(value, (str, bytes)):
        try:
            return _normalize_key_part(value.item())
        except (ValueError, AttributeError):
            pass
    return str(value).strip()


class SQLiteDuplicateTracker:
    """Memory-bounded disk-backed duplicate detector for (train_number, journey_date, station_code, station_sequence)."""

    def __init__(self) -> None:
        fd, self._db_path = tempfile.mkstemp(prefix="fogchain_dedup_", suffix=".sqlite")
        os.close(fd)
        self._conn = sqlite3.connect(self._db_path)
        self._conn.execute("CREATE TABLE seen_keys (k BLOB PRIMARY KEY)")
        self._conn.commit()

    def count_new_duplicates(self, df: pd.DataFrame) -> pd.Series:
        """Return a boolean Series (True = duplicate of an earlier row in this or a prior chunk)."""
        required = {"train_number", "journey_date", "station_code", "station_sequence"}
        if df.empty or not required.issubset(df.columns):
            return pd.Series(False, index=df.index)

        dup_flags: list[bool] = []
        cur = self._conn.cursor()
        for tnum, jdate, scode, seq in zip(
            df["train_number"], df["journey_date"], df["station_code"], df["station_sequence"]
        ):
            raw_key = "|".join(_normalize_key_part(v) for v in (tnum, jdate, scode, seq)).encode("utf-8")
            digest = hashlib.blake2b(raw_key, digest_size=16).digest()
            cur.execute("INSERT OR IGNORE INTO seen_keys (k) VALUES (?)", (digest,))
            dup_flags.append(cur.rowcount == 0)
        self._conn.commit()
        return pd.Series(dup_flags, index=df.index, dtype=bool)

    def close(self) -> None:
        try:
            self._conn.close()
        finally:
            if os.path.exists(self._db_path):
                os.remove(self._db_path)


def _compute_chunk_masks_and_counts(
    df: pd.DataFrame,
    delay_tol_min: float,
    fog_target_col: str,
    dup_mask: pd.Series,
) -> dict[str, int]:
    """Compute exact per-chunk validation counts including joint ETA and fog sample counts."""
    total = int(len(df))
    if total == 0:
        return {
            "total_rows": 0,
            "valid_rows": 0,
            "duplicates": 0,
            "invalid_timestamps": 0,
            "inconsistent_train_ids": 0,
            "impossible_durations": 0,
            "incorrect_sequences": 0,
            "delay_mismatches": 0,
            "observed_rows": 0,
            "valid_feature_rows": 0,
            "joint_eta_samples": 0,
            "invalid_target_rows": 0,
            "invalid_feature_rows": 0,
            "fog_labeled_samples": 0,
        }

    duplicates = int(dup_mask.sum())

    invalid_ts = 0
    parsed_cols: dict[str, pd.Series] = {}
    for col in ("scheduled_arrival", "actual_arrival", "scheduled_departure", "actual_departure", "prediction_timestamp"):
        if col in df.columns:
            ser = df[col]
            non_null = ser.dropna()
            parsed = pd.to_datetime(ser, errors="coerce", utc=True)
            parsed_cols[col] = parsed
            if not non_null.empty:
                invalid_ts += int(parsed.loc[non_null.index].isna().sum())

    if "train_number" in df.columns:
        valid_id_mask = df["train_number"].astype(str).str.strip().str.match(r"^\d{4,5}[A-Z]?$")
        inconsistent_ids = int((~valid_id_mask).sum())
    else:
        valid_id_mask = pd.Series(False, index=df.index)
        inconsistent_ids = total

    if "actual_arrival" in parsed_cols and "actual_departure" in parsed_cols:
        arr = parsed_cols["actual_arrival"]
        dep = parsed_cols["actual_departure"]
        both = arr.notna() & dep.notna()
        bad_dur_mask = both & (dep < arr)
        impossible_durations = int(bad_dur_mask.sum())
    else:
        bad_dur_mask = pd.Series(False, index=df.index)
        impossible_durations = 0

    incorrect_sequences = 0
    if {"train_number", "journey_date", "station_sequence"}.issubset(df.columns):
        ordered = df.sort_values(["train_number", "journey_date", "station_sequence"])
        incorrect_sequences = int(
            ordered.duplicated(subset=["train_number", "journey_date", "station_sequence"]).sum()
        )

    # Genuinely observed arrival targets. Shares one definition with cleaning (`observed_arrival_mask`):
    # actual_arrival must parse AND, when the column exists, arrival_reported must be explicitly True.
    if "actual_arrival" in parsed_cols:
        obs_target_mask = observed_arrival_mask(
            parsed_cols["actual_arrival"],
            df["arrival_reported"] if "arrival_reported" in df.columns else None,
        )
    else:
        obs_target_mask = pd.Series(False, index=df.index)
    observed_rows = int(obs_target_mask.sum())

    # Consistency between (actual_arrival - scheduled_arrival) and arrival_delay_minutes
    delay_mismatches = 0
    if (
        "actual_arrival" in parsed_cols
        and "scheduled_arrival" in parsed_cols
        and "arrival_delay_minutes" in df.columns
    ):
        arr = parsed_cols["actual_arrival"]
        sched = parsed_cols["scheduled_arrival"]
        rep_delay = pd.to_numeric(df["arrival_delay_minutes"], errors="coerce")
        both = arr.notna() & sched.notna() & rep_delay.notna()
        if both.any():
            derived = (arr[both] - sched[both]).dt.total_seconds() / 60.0
            delay_mismatches = int(((derived - rep_delay[both]).abs() > delay_tol_min).sum())

    # Valid ETA feature mask
    valid_sched = parsed_cols["scheduled_arrival"].notna() if "scheduled_arrival" in parsed_cols else pd.Series(False, index=df.index)
    valid_pred_ts = parsed_cols["prediction_timestamp"].notna() if "prediction_timestamp" in parsed_cols else pd.Series(True, index=df.index)
    valid_seq = df["station_sequence"].notna() if "station_sequence" in df.columns else pd.Series(False, index=df.index)
    valid_st = df["station_code"].notna() if "station_code" in df.columns else pd.Series(False, index=df.index)
    valid_jdate = df["journey_date"].notna() if "journey_date" in df.columns else pd.Series(False, index=df.index)

    valid_feature_mask = valid_id_mask & valid_jdate & valid_st & valid_seq & valid_sched & valid_pred_ts
    valid_feature_rows = int(valid_feature_mask.sum())

    joint_eta_mask = valid_feature_mask & obs_target_mask & (~bad_dur_mask) & (~dup_mask)
    joint_eta_samples = int(joint_eta_mask.sum())

    # Fog model readiness: requires BOTH weather features AND an explicit fog target label
    has_wx_features = (
        {"temperature", "humidity"}.issubset(df.columns)
        and df["temperature"].notna()
        & df["humidity"].notna()
    )
    if isinstance(has_wx_features, bool):
        has_wx_features = pd.Series(False, index=df.index)
    has_fog_label = (
        df[fog_target_col].notna()
        if fog_target_col in df.columns
        else pd.Series(False, index=df.index)
    )
    # Duplicates are excluded here exactly as they are from joint ETA samples.
    fog_labeled_samples = int((has_wx_features & has_fog_label & (~dup_mask)).sum())

    # A row is valid only if NONE of the row-level defects apply. Computed from the union of masks so a row
    # that is both a duplicate and has a bad train id is removed once, not twice.
    invalid_row_mask = dup_mask | bad_dur_mask | (~valid_id_mask)
    valid_rows = int(total - int(invalid_row_mask.sum()))

    return {
        "total_rows": total,
        "valid_rows": valid_rows,
        "duplicates": duplicates,
        "invalid_timestamps": invalid_ts,
        "inconsistent_train_ids": inconsistent_ids,
        "impossible_durations": impossible_durations,
        "incorrect_sequences": incorrect_sequences,
        "delay_mismatches": delay_mismatches,
        "observed_rows": observed_rows,
        "valid_feature_rows": valid_feature_rows,
        "joint_eta_samples": joint_eta_samples,
        "invalid_target_rows": total - observed_rows,
        "invalid_feature_rows": total - valid_feature_rows,
        "fog_labeled_samples": fog_labeled_samples,
    }


@dataclass
class IncrementalQualityAccumulator:
    """Aggregates DataQualityReport metrics across streamed chunks using disk-backed dedup."""

    provenance: Optional[DatasetProvenance] = None
    thresholds: ValidationThresholds = field(default_factory=ValidationThresholds)
    input_source: Optional[str] = None
    output_dataset_version: Optional[str] = None
    total_rows: int = 0
    valid_rows: int = 0
    rows_read: int = 0
    rows_dropped_in_cleaning: int = 0
    dropped_duplicates: int = 0
    dropped_impossible_durations: int = 0
    coerced_invalid_timestamps: int = 0
    missing_values: dict[str, int] = field(default_factory=dict)
    duplicate_records: int = 0
    invalid_timestamps: int = 0
    inconsistent_train_ids: int = 0
    impossible_durations: int = 0
    incorrect_station_sequences: int = 0
    delay_consistency_mismatches: int = 0
    observed_timing_rows: int = 0
    valid_feature_rows: int = 0
    joint_eta_training_samples: int = 0
    invalid_target_rows: int = 0
    invalid_feature_rows: int = 0
    fog_labeled_samples: int = 0
    _dup_tracker: SQLiteDuplicateTracker = field(default_factory=SQLiteDuplicateTracker, init=False, repr=False)

    def record_cleaning(
        self,
        rows_read: int,
        duplicates_dropped: int = 0,
        impossible_durations_dropped: int = 0,
        invalid_timestamps_coerced: int = 0,
    ) -> None:
        """Record rows/cells that cleaning removed or coerced BEFORE this accumulator could see them."""
        self.rows_read += int(rows_read)
        self.dropped_duplicates += int(duplicates_dropped)
        self.dropped_impossible_durations += int(impossible_durations_dropped)
        self.coerced_invalid_timestamps += int(invalid_timestamps_coerced)
        self.rows_dropped_in_cleaning += int(duplicates_dropped) + int(impossible_durations_dropped)

    def drop_cross_chunk_duplicates(self, chunk: pd.DataFrame) -> pd.DataFrame:
        """Remove rows whose key was already seen in this or an earlier chunk; first occurrence wins.

        The removed rows are counted in `dropped_duplicates`. Rows returned are unique, so they must be
        passed to `update(..., assume_unique=True)` (their keys are already registered).
        """
        if chunk.empty:
            return chunk
        dup_mask = self._dup_tracker.count_new_duplicates(chunk)
        n_dup = int(dup_mask.sum())
        if n_dup:
            self.dropped_duplicates += n_dup
            self.rows_dropped_in_cleaning += n_dup
        return chunk[~dup_mask].copy()

    def update(self, chunk: pd.DataFrame, assume_unique: bool = False) -> None:
        if chunk.empty:
            return
        for col in chunk.columns:
            self.missing_values[col] = self.missing_values.get(col, 0) + int(chunk[col].isna().sum())

        if assume_unique:
            dup_mask = pd.Series(False, index=chunk.index, dtype=bool)
        else:
            dup_mask = self._dup_tracker.count_new_duplicates(chunk)
        stats = _compute_chunk_masks_and_counts(
            chunk,
            delay_tol_min=self.thresholds.delay_mismatch_tolerance_min,
            fog_target_col=self.thresholds.fog_target_col,
            dup_mask=dup_mask,
        )
        self.total_rows += stats["total_rows"]
        self.valid_rows += stats["valid_rows"]
        self.duplicate_records += stats["duplicates"]
        self.invalid_timestamps += stats["invalid_timestamps"]
        self.inconsistent_train_ids += stats["inconsistent_train_ids"]
        self.impossible_durations += stats["impossible_durations"]
        self.incorrect_station_sequences += stats["incorrect_sequences"]
        self.delay_consistency_mismatches += stats["delay_mismatches"]
        self.observed_timing_rows += stats["observed_rows"]
        self.valid_feature_rows += stats["valid_feature_rows"]
        self.joint_eta_training_samples += stats["joint_eta_samples"]
        self.invalid_target_rows += stats["invalid_target_rows"]
        self.invalid_feature_rows += stats["invalid_feature_rows"]
        self.fog_labeled_samples += stats["fog_labeled_samples"]

    def close(self) -> None:
        self._dup_tracker.close()

    def finalize(self) -> DataQualityReport:
        try:
            if self.total_rows == 0:
                reason = "Dataset is empty (0 rows)."
                if self.rows_dropped_in_cleaning:
                    reason = (
                        f"Dataset is empty after cleaning ({self.rows_dropped_in_cleaning} of "
                        f"{self.rows_read} rows were dropped as duplicates or impossible durations)."
                    )
                return DataQualityReport(
                    total_rows=0,
                    valid_rows=0,
                    rows_read=self.rows_read,
                    rows_dropped_in_cleaning=self.rows_dropped_in_cleaning,
                    duplicate_records=self.dropped_duplicates,
                    impossible_durations=self.dropped_impossible_durations,
                    invalid_timestamps=self.coerced_invalid_timestamps,
                    input_source=self.input_source,
                    output_dataset_version=self.output_dataset_version,
                    provenance=self.provenance,
                    ingestion_ready=False,
                    cleaning_ready=False,
                    eta_training_ready=False,
                    fog_training_ready=False,
                    training_ready=False,
                    blocking_reasons=[reason],
                )

            missing_pct = {
                col: round((cnt / self.total_rows) * 100.0, 2)
                for col, cnt in self.missing_values.items()
            }
            unreported = self.total_rows - self.observed_timing_rows
            missing_target_pct = round((unreported / self.total_rows) * 100.0, 2)

            ingestion_ready = self.total_rows > 0
            cleaning_ready = self.valid_rows > 0

            eta_reasons: list[str] = []
            if self.joint_eta_training_samples < self.thresholds.min_eta_observed_targets:
                eta_reasons.append(
                    f"Insufficient joint ETA training samples "
                    f"({self.joint_eta_training_samples} < {self.thresholds.min_eta_observed_targets})."
                )
            if missing_target_pct > self.thresholds.max_missing_target_pct:
                eta_reasons.append(
                    f"Missing/unobserved arrival target rate {missing_target_pct}% exceeds "
                    f"threshold {self.thresholds.max_missing_target_pct}%."
                )
            if self.delay_consistency_mismatches > 0:
                eta_reasons.append(
                    f"Detected {self.delay_consistency_mismatches} rows where reported delay disagrees "
                    f"with (actual_arrival - scheduled_arrival) by > {self.thresholds.delay_mismatch_tolerance_min} min."
                )
            eta_ready = len(eta_reasons) == 0

            fog_reasons: list[str] = []
            if self.fog_labeled_samples == 0:
                fog_reasons.append(
                    f"No authoritative fog severity target labels ('{self.thresholds.fog_target_col}') found; "
                    "weather features alone do not establish fog training labels."
                )
            elif self.fog_labeled_samples < self.thresholds.min_fog_samples:
                fog_reasons.append(
                    f"Insufficient fog-labeled training samples "
                    f"({self.fog_labeled_samples} < {self.thresholds.min_fog_samples})."
                )
            fog_ready = len(fog_reasons) == 0

            return DataQualityReport(
                total_rows=self.total_rows,
                valid_rows=self.valid_rows,
                rows_read=self.rows_read if self.rows_read else self.total_rows,
                rows_dropped_in_cleaning=self.rows_dropped_in_cleaning,
                missing_values=self.missing_values,
                missing_pct=missing_pct,
                # Defects found in audited rows PLUS those cleaning had to remove/coerce before auditing.
                duplicate_records=self.duplicate_records + self.dropped_duplicates,
                invalid_timestamps=self.invalid_timestamps + self.coerced_invalid_timestamps,
                inconsistent_train_ids=self.inconsistent_train_ids,
                impossible_durations=self.impossible_durations + self.dropped_impossible_durations,
                incorrect_station_sequences=self.incorrect_station_sequences,
                delay_consistency_mismatches=self.delay_consistency_mismatches,
                observed_timing_rows=self.observed_timing_rows,
                estimated_or_unreported_rows=unreported,
                valid_observed_targets=self.observed_timing_rows,
                valid_feature_rows=self.valid_feature_rows,
                joint_eta_training_samples=self.joint_eta_training_samples,
                invalid_target_rows=self.invalid_target_rows,
                invalid_feature_rows=self.invalid_feature_rows,
                fog_labeled_samples=self.fog_labeled_samples,
                input_source=self.input_source,
                output_dataset_version=self.output_dataset_version,
                provenance=self.provenance,
                ingestion_ready=ingestion_ready,
                cleaning_ready=cleaning_ready,
                eta_training_ready=eta_ready,
                fog_training_ready=fog_ready,
                training_ready=eta_ready,
                blocking_reasons=eta_reasons + fog_reasons,
            )
        finally:
            self.close()


def validate_historical_dataframe(
    df: pd.DataFrame,
    provenance: Optional[DatasetProvenance] = None,
    min_training_rows: Optional[int] = None,
    thresholds: Optional[ValidationThresholds] = None,
) -> DataQualityReport:
    """Audit a historical railway DataFrame and gate readiness for each pipeline stage."""
    cfg = thresholds or (
        ValidationThresholds(
            min_eta_observed_targets=min_training_rows,
            min_fog_samples=min_training_rows,
        )
        if min_training_rows is not None
        else ValidationThresholds()
    )
    acc = IncrementalQualityAccumulator(provenance=provenance, thresholds=cfg)
    try:
        acc.update(df)
        return acc.finalize()
    finally:
        acc.close()  # idempotent; guarantees the temp SQLite file is removed even if update() raises
