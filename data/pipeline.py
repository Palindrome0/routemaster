"""End-to-end incremental historical ETL pipeline exporting Parquet + DataQualityReport."""

from __future__ import annotations

import hashlib
import os
from datetime import timedelta
from typing import Optional

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from backend.models import DataQualityReport, DatasetProvenance
from data.cleaning import clean_historical_dataframe_with_stats
from data.historical_ingest import HF_DELAYS_PROVENANCE, HuggingFaceDelayIngestor, verify_file_integrity
from data.validation import IncrementalQualityAccumulator, ValidationThresholds
from data.weather_history import attach_historical_weather


class SchemaDriftError(ValueError):
    """Raised when a chunk cannot be written under the Parquet schema fixed by the first chunk."""


_STR = pa.string()
_F64 = pa.float64()
# Types that must not depend on which values happen to appear in the first chunk
# (an all-null column otherwise freezes as `null`, and int-vs-float inference differs per chunk).
CANONICAL_ARROW_TYPES: dict[str, pa.DataType] = {
    **{c: _STR for c in (
        "train_number", "train_name", "journey_date", "station_code", "source_dataset",
        "previous_arrival_status", "railway_data_quality", "weather_data_source",
        "weather_observation_type", "weather_data_quality", "data_quality",
    )},
    **{c: _F64 for c in (
        "arrival_delay_minutes", "departure_delay_minutes", "previous_station_delay", "temperature",
        "humidity", "visibility", "wind_speed", "precipitation", "cloud_cover", "weather_code",
    )},
    "station_sequence": pa.int64(),
    "arrival_reported": pa.bool_(),
    "departure_reported": pa.bool_(),
}


def _file_sha256_prefix(path: str, length: int = 16) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            blk = f.read(1024 * 1024)
            if not blk:
                break
            h.update(blk)
    return h.hexdigest()[:length]


def _schema_from_first_chunk(df: pd.DataFrame) -> pa.Schema:
    inferred = pa.Table.from_pandas(df, preserve_index=False).schema
    return pa.schema([pa.field(f.name, CANONICAL_ARROW_TYPES.get(f.name, f.type)) for f in inferred])


def _table_for_schema(df: pd.DataFrame, schema: pa.Schema) -> pa.Table:
    """Build a table with exactly `schema`: missing columns become typed nulls; surprises raise clearly."""
    extra = [c for c in df.columns if c not in schema.names]
    if extra:
        raise SchemaDriftError(
            f"Chunk contains columns not present in the first chunk's schema: {extra}. "
            "Parquet output requires one stable schema across chunks."
        )
    arrays = []
    for field in schema:
        if field.name in df.columns:
            try:
                arrays.append(pa.array(df[field.name], type=field.type, from_pandas=True))
            except (pa.ArrowInvalid, pa.ArrowTypeError, pa.ArrowNotImplementedError) as exc:
                raise SchemaDriftError(
                    f"Column '{field.name}' cannot be written as {field.type} "
                    f"(fixed by the first chunk): {exc}"
                ) from exc
        else:
            arrays.append(pa.nulls(len(df), type=field.type))
    return pa.Table.from_arrays(arrays, schema=schema)


def run_historical_pipeline(
    input_path: str,
    output_parquet_path: str,
    *,
    weather_df: Optional[pd.DataFrame] = None,
    prediction_time_col: str = "prediction_timestamp",
    prediction_horizon_min: Optional[float] = None,
    corridor_stations: Optional[set[str]] = None,
    chunksize: int = 50_000,
    min_training_rows: Optional[int] = None,
    thresholds: Optional[ValidationThresholds] = None,
    provenance: DatasetProvenance = HF_DELAYS_PROVENANCE,
    required_columns: Optional[set[str]] = None,
) -> DataQualityReport:
    """Stream historical train delays, clean & attach weather per chunk, validate, and write Parquet incrementally.

    Preserves any existing valid `output_parquet_path` if the new run fails or produces 0 rows.

    Stage 2.2.1 behaviour:
    - If `provenance` carries `sha256_checksum` / `file_size_bytes`, the input file is verified first.
    - Duplicate rows (same train/journey/station/sequence, first occurrence wins) are removed from the
      OUTPUT, not merely counted, and rows dropped or timestamps coerced during cleaning are reported.
    - The Parquet schema is canonical for known columns, so it cannot be frozen by an unlucky first chunk.
    - `prediction_horizon_min`: the source data has no prediction time. When given (and
      `prediction_time_col` is absent) it is derived as `scheduled_arrival - horizon`, i.e. only from the
      timetable. Without it, `weather_df` cannot be joined and a ValueError is raised.
    """
    ingestor = HuggingFaceDelayIngestor(
        corridor_stations=corridor_stations,
        provenance=provenance,
        required_columns=required_columns,
    )
    cfg = thresholds or (
        ValidationThresholds(
            min_eta_observed_targets=min_training_rows,
            min_fog_samples=min_training_rows,
        )
        if min_training_rows is not None
        else ValidationThresholds()
    )
    acc = IncrementalQualityAccumulator(
        provenance=provenance,
        thresholds=cfg,
        input_source=input_path,
    )
    journey_state: dict[tuple[str, str], tuple] = {}
    use_weather = weather_df is not None and not weather_df.empty

    tmp_path = f"{output_parquet_path}.tmp"
    writer: Optional[pq.ParquetWriter] = None
    target_schema: Optional[pa.Schema] = None

    try:
        verify_file_integrity(input_path, provenance)
        os.makedirs(os.path.dirname(output_parquet_path) or ".", exist_ok=True)
        if os.path.exists(tmp_path):
            os.remove(tmp_path)

        for chunk in ingestor.iter_chunks(input_path, chunksize=chunksize):
            if chunk.empty:
                continue

            if prediction_time_col not in chunk.columns:
                if prediction_horizon_min is not None:
                    if "scheduled_arrival" not in chunk.columns:
                        raise ValueError(
                            "prediction_horizon_min requires a 'scheduled_arrival' column to derive "
                            f"'{prediction_time_col}'."
                        )
                    chunk = chunk.copy()
                    chunk[prediction_time_col] = pd.to_datetime(
                        chunk["scheduled_arrival"], errors="coerce", utc=True
                    ) - timedelta(minutes=float(prediction_horizon_min))
                elif use_weather:
                    raise ValueError(
                        f"weather_df was supplied but the source has no '{prediction_time_col}' column. "
                        "Provide it in the data or pass prediction_horizon_min to derive it from the "
                        "scheduled arrival."
                    )

            cleaned, cstats = clean_historical_dataframe_with_stats(chunk, prior_journey_state=journey_state)
            acc.record_cleaning(
                rows_read=cstats.rows_in,
                duplicates_dropped=cstats.duplicates_dropped,
                impossible_durations_dropped=cstats.impossible_durations_dropped,
                invalid_timestamps_coerced=cstats.invalid_timestamps_coerced,
            )
            if cleaned.empty:
                continue
            cleaned = acc.drop_cross_chunk_duplicates(cleaned)
            if cleaned.empty:
                continue

            if use_weather:
                cleaned = attach_historical_weather(
                    cleaned,
                    weather_df,
                    prediction_time_col=prediction_time_col,
                )

            acc.update(cleaned, assume_unique=True)

            if writer is None:
                target_schema = _schema_from_first_chunk(cleaned)
                writer = pq.ParquetWriter(tmp_path, target_schema, compression="snappy")
            writer.write_table(_table_for_schema(cleaned, target_schema))

        if writer is not None:
            writer.close()
            writer = None
            os.replace(tmp_path, output_parquet_path)
            acc.output_dataset_version = f"sha256:{_file_sha256_prefix(output_parquet_path)}"
        return acc.finalize()
    finally:
        # Runs for ANY exit (including KeyboardInterrupt): never leave a half-written .tmp or a temp SQLite file.
        if writer is not None:
            try:
                writer.close()
            except Exception:
                pass
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
        acc.close()
