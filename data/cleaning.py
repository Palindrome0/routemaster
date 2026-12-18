"""Data cleaning, strict journey ordering validation, and leakage-free lag computation."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional

import numpy as np
import pandas as pd

from backend.models import DataQuality

_TIMESTAMP_COLS = ("scheduled_arrival", "actual_arrival", "scheduled_departure", "actual_departure")
_TRUE_STRINGS = {"true", "t", "1", "yes", "y"}


class JourneyOrderingError(ValueError):
    """Raised when station_sequence for a (train_number, journey_date) arrives out of order."""


@dataclass
class CleaningStats:
    """Rows and cells that cleaning removed or coerced, so downstream reports never under-count them."""

    rows_in: int = 0
    impossible_durations_dropped: int = 0
    duplicates_dropped: int = 0
    invalid_timestamps_coerced: int = 0
    unkeyed_rows: int = 0  # rows without a usable (train, journey_date, sequence) key; excluded from lag state

    @property
    def rows_dropped(self) -> int:
        return self.impossible_durations_dropped + self.duplicates_dropped


def _coerce_flag(series: pd.Series) -> pd.Series:
    """Coerce a reported-flag column to strict booleans. Null / unrecognised values are NOT True."""

    def _one(v: Any) -> bool:
        if v is None or v is pd.NA:
            return False
        if isinstance(v, (bool, np.bool_)):
            return bool(v)
        if isinstance(v, (int, float, np.integer, np.floating)):
            return False if pd.isna(v) else bool(v == 1)
        return str(v).strip().lower() in _TRUE_STRINGS

    return pd.Series([_one(v) for v in series], index=series.index, dtype=bool)


def observed_arrival_mask(actual_arrival: pd.Series, arrival_reported: Optional[pd.Series] = None) -> pd.Series:
    """Single source of truth for "this arrival was genuinely observed".

    `actual_arrival` must parse to a timestamp AND, when an `arrival_reported` column exists, the row's flag
    must be explicitly True. A null flag is "unknown", which is never promoted to observed. Both cleaning
    (`railway_data_quality`, lag state) and validation (observed targets) use this function so they can
    not disagree about the same row.
    """
    has_ts = pd.to_datetime(actual_arrival, errors="coerce", utc=True).notna()
    if arrival_reported is None:
        return has_ts
    return has_ts & _coerce_flag(arrival_reported)


def _valid_journey_key_mask(out: pd.DataFrame) -> tuple[pd.Series, pd.Series]:
    """Return (has_key_mask, integer_sequence) for rows usable in journey-ordering state."""
    train = out["train_number"]
    train_ok = train.notna() & train.astype(str).str.strip().ne("") & ~train.astype(str).str.strip().str.lower().isin(
        ["nan", "none", "nat", "<na>"]
    )
    jd = out["journey_date"]
    jd_ok = jd.notna() & jd.astype(str).str.strip().ne("") & ~jd.astype(str).str.strip().str.lower().isin(
        ["nan", "none", "nat", "<na>"]
    )
    seq_num = pd.to_numeric(out["station_sequence"], errors="coerce")
    seq_ok = seq_num.notna() & (seq_num == np.floor(seq_num.where(seq_num.notna(), 0)))
    return (train_ok & jd_ok & seq_ok), seq_num


def clean_historical_dataframe_with_stats(
    df: pd.DataFrame,
    prior_journey_state: Optional[dict[tuple[str, str], tuple]] = None,
) -> tuple[pd.DataFrame, CleaningStats]:
    """Clean a chunk and also report exactly what was dropped/coerced (see `clean_historical_dataframe`)."""
    stats = CleaningStats(rows_in=int(len(df)))
    if df.empty:
        return df.copy(), stats

    out = df.copy()
    for col in _TIMESTAMP_COLS:
        if col in out.columns:
            raw = out[col]
            parsed = pd.to_datetime(raw, errors="coerce", utc=True)
            stats.invalid_timestamps_coerced += int((raw.notna() & parsed.isna()).sum())
            out[col] = parsed

    # Drop impossible negative halt durations
    if {"actual_arrival", "actual_departure"}.issubset(out.columns):
        both = out["actual_arrival"].notna() & out["actual_departure"].notna()
        bad = both & (out["actual_departure"] < out["actual_arrival"])
        stats.impossible_durations_dropped = int(bad.sum())
        out = out[~bad].copy()

    # Deduplicate within chunk. keep="first" matches the cross-chunk tracker (first occurrence wins), so
    # the output does not depend on where chunk boundaries happen to fall.
    key_cols = [c for c in ("train_number", "journey_date", "station_code", "station_sequence") if c in out.columns]
    if key_cols:
        before = len(out)
        out = out.drop_duplicates(subset=key_cols, keep="first").copy()
        stats.duplicates_dropped = before - len(out)

    if out.empty:
        return out, stats

    if {"train_number", "journey_date", "station_sequence"}.issubset(out.columns):
        out = out.reset_index(drop=True)
        state = prior_journey_state if prior_journey_state is not None else {}
        prev_delays: list[float] = []
        prev_statuses: list[str] = []
        rail_qualities: list[str] = []

        has_actual_arr_col = "actual_arrival" in out.columns
        has_delay_col = "arrival_delay_minutes" in out.columns
        has_sched_col = "scheduled_arrival" in out.columns

        if has_actual_arr_col:
            observed_mask = observed_arrival_mask(
                out["actual_arrival"], out["arrival_reported"] if "arrival_reported" in out.columns else None
            )
        else:
            observed_mask = pd.Series(False, index=out.index)

        has_key, seq_num = _valid_journey_key_mask(out)
        stats.unkeyed_rows = int((~has_key).sum())

        # prediction_timestamp (if present) bounds what lag information was knowable at prediction time.
        pred_ts = (
            pd.to_datetime(out["prediction_timestamp"], errors="coerce", utc=True)
            if "prediction_timestamp" in out.columns
            else None
        )

        # Pre-extract columns once; per-row `.iloc` access is far too slow for 50k-row chunks.
        n_rows = len(out)
        has_key_l = has_key.tolist()
        seq_l = seq_num.tolist()
        trains_l = out["train_number"].tolist()
        dates_l = out["journey_date"].tolist()
        observed_l = observed_mask.tolist()
        actual_l = out["actual_arrival"].tolist() if has_actual_arr_col else [None] * n_rows
        delay_l = out["arrival_delay_minutes"].tolist() if has_delay_col else [None] * n_rows
        sched_l = out["scheduled_arrival"].tolist() if has_sched_col else [None] * n_rows
        pred_l = pred_ts.tolist() if pred_ts is not None else [None] * n_rows

        for i in range(n_rows):
            if not has_key_l[i]:
                # No trustworthy journey identity: never borrow lag from, or leak lag into, another journey.
                prev_delays.append(np.nan)
                prev_statuses.append("UNAVAILABLE")
                jkey = None
                seq = -1
            else:
                jkey = (str(trains_l[i]), str(dates_l[i]))
                seq = int(seq_l[i])

            if jkey is not None and jkey in state:
                prior = state[jkey]
                last_seq, p_delay, p_status = prior[0], prior[1], prior[2]
                p_arrival = prior[3] if len(prior) > 3 else None  # 3-tuples from Stage 2.2 stay valid
                if seq < last_seq:
                    raise JourneyOrderingError(
                        f"Out-of-order station_sequence for journey {jkey}: "
                        f"saw seq={seq} after seq={last_seq}."
                    )
                leaked = (
                    p_arrival is not None
                    and not pd.isna(p_arrival)
                    and pred_l[i] is not None
                    and not pd.isna(pred_l[i])
                    and p_arrival > pred_l[i]
                )
                if seq == last_seq or leaked:
                    # Duplicate sequence, or the previous stop's arrival happened AFTER this row's
                    # prediction time: its delay was not knowable yet, so it must not become a feature.
                    prev_delays.append(np.nan)
                    prev_statuses.append("UNAVAILABLE")
                else:
                    prev_delays.append(np.nan if p_delay is None else float(p_delay))
                    prev_statuses.append(p_status)
            elif jkey is not None:
                prev_delays.append(np.nan)
                prev_statuses.append("UNAVAILABLE")

            actual_arr = actual_l[i]
            delay_val = delay_l[i]

            if observed_l[i]:
                cur_status = "OBSERVED"
                rail_qualities.append(DataQuality.HISTORICAL.value)
                if delay_val is not None and not pd.isna(delay_val):
                    cur_delay: Optional[float] = float(delay_val)
                elif sched_l[i] is not None and not pd.isna(sched_l[i]) and not pd.isna(actual_arr):
                    cur_delay = (actual_arr - sched_l[i]).total_seconds() / 60.0
                else:
                    cur_delay = None
                    cur_status = "UNAVAILABLE"
            elif delay_val is not None and not pd.isna(delay_val):
                cur_status = "ESTIMATED"
                rail_qualities.append(DataQuality.ESTIMATED.value)
                cur_delay = None
            else:
                cur_status = "UNAVAILABLE"
                rail_qualities.append(DataQuality.MISSING.value)
                cur_delay = None

            if jkey is not None and (jkey not in state or seq > state[jkey][0]):
                arrival_for_state = (
                    actual_arr if (observed_l[i] and actual_arr is not None and not pd.isna(actual_arr)) else None
                )
                state[jkey] = (seq, cur_delay, cur_status, arrival_for_state)

        out["previous_station_delay"] = pd.Series(prev_delays, dtype="float64")
        out["previous_arrival_status"] = pd.Series(prev_statuses, dtype="object")
        out["railway_data_quality"] = pd.Series(rail_qualities, dtype="object")

    return out, stats


def clean_historical_dataframe(
    df: pd.DataFrame,
    prior_journey_state: Optional[dict[tuple[str, str], tuple]] = None,
) -> pd.DataFrame:
    """Clean historical stop records, enforce strictly ascending station_sequence per journey,
    and compute `previous_station_delay` from genuinely observed prior stops only.

    Strategy A (Journey-Ordered Streaming):
    Records for different journeys may be interleaved, but within each `(train_number, journey_date)`
    journey, `station_sequence` must be non-decreasing across rows and chunks. Out-of-order
    sequences (`seq < last_seq`) raise `JourneyOrderingError` so `previous_station_delay` can
    never be computed from a later station.

    Stage 2.2.1 guarantees:
    - Rows with no usable journey key (null train/date/sequence) never share lag state with anything.
    - If `prediction_timestamp` is present, a previous-stop delay is only used when that stop's actual
      arrival is not later than the prediction time.
    - Use `clean_historical_dataframe_with_stats` to also obtain counts of dropped / coerced data.
    """
    return clean_historical_dataframe_with_stats(df, prior_journey_state)[0]
