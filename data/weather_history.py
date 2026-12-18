"""Historical weather acquisition via Open-Meteo Historical Weather API with leakage-safe joins."""

from __future__ import annotations

from datetime import date
import time
from typing import Any, Optional

import pandas as pd
import requests

from backend.models import DataQuality


def _parse_open_meteo_timestamps(raw_times: list[Any], default_tz: str = "Asia/Kolkata") -> pd.Series:
    """Parse Open-Meteo timestamps to UTC, localizing naive timestamps to `default_tz` first."""
    parsed_list: list[pd.Timestamp] = []
    for t in raw_times:
        if t is None or (isinstance(t, float) and pd.isna(t)):
            parsed_list.append(pd.NaT)
            continue
        try:
            ts = pd.Timestamp(t)
        except Exception:
            parsed_list.append(pd.NaT)
            continue
        if pd.isna(ts):
            parsed_list.append(pd.NaT)
            continue
        if ts.tzinfo is None:
            ts = ts.tz_localize(default_tz).tz_convert("UTC")
        else:
            ts = ts.tz_convert("UTC")
        parsed_list.append(ts)
    return pd.Series(pd.DatetimeIndex(parsed_list))


class OpenMeteoHistoricalClient:
    """Fetches historical hourly weather from Open-Meteo Archive API with retries and validation."""

    ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"
    HOURLY_VARS = [
        "temperature_2m",
        "relative_humidity_2m",
        "visibility",
        "wind_speed_10m",
        "precipitation",
        "cloud_cover",
        "weather_code",
    ]

    def __init__(
        self,
        timeout_sec: float = 15.0,
        max_retries: int = 3,
        base_backoff_sec: float = 0.5,
    ) -> None:
        self.timeout_sec = timeout_sec
        self.max_retries = max_retries
        self.base_backoff_sec = base_backoff_sec

    @staticmethod
    def validate_query(lat: float, lng: float, start_date: str, end_date: str) -> None:
        if not (-90.0 <= float(lat) <= 90.0):
            raise ValueError(f"Invalid latitude {lat}: must be in [-90, 90].")
        if not (-180.0 <= float(lng) <= 180.0):
            raise ValueError(f"Invalid longitude {lng}: must be in [-180, 180].")
        try:
            sd = date.fromisoformat(start_date)
            ed = date.fromisoformat(end_date)
        except ValueError as exc:
            raise ValueError(f"Invalid date format (expected YYYY-MM-DD): {exc}") from exc
        if sd > ed:
            raise ValueError(f"start_date ({start_date}) cannot be after end_date ({end_date}).")

    def fetch_station_history(
        self,
        station_code: str,
        lat: float,
        lng: float,
        start_date: str,
        end_date: str,
    ) -> pd.DataFrame:
        """Fetch hourly historical weather for a station coordinate range [start_date, end_date]."""
        self.validate_query(lat, lng, start_date, end_date)
        params = {
            "latitude": lat,
            "longitude": lng,
            "start_date": start_date,
            "end_date": end_date,
            "hourly": ",".join(self.HOURLY_VARS),
            "timezone": "Asia/Kolkata",
        }
        last_exc: Optional[Exception] = None
        for attempt in range(self.max_retries):
            try:
                resp = requests.get(self.ARCHIVE_URL, params=params, timeout=self.timeout_sec)
                if resp.status_code in (429, 500, 502, 503, 504) and attempt < self.max_retries - 1:
                    time.sleep(self.base_backoff_sec * (2 ** attempt))
                    continue
                if resp.status_code >= 400:
                    raise requests.HTTPError(
                        f"Open-Meteo Archive HTTP {resp.status_code}: {resp.text[:200]}",
                        response=resp,
                    )
                return self.parse_archive_response(resp.json(), station_code=station_code)
            except (requests.Timeout, requests.RequestException) as exc:
                last_exc = exc
                status = getattr(getattr(exc, "response", None), "status_code", None)
                if status is not None and 400 <= status < 500 and status != 429:
                    # Client errors (bad coordinates/dates, auth) cannot succeed on retry.
                    raise
                if attempt < self.max_retries - 1:
                    time.sleep(self.base_backoff_sec * (2 ** attempt))
        assert last_exc is not None
        raise last_exc

    @staticmethod
    def parse_archive_response(payload: dict[str, Any], station_code: str) -> pd.DataFrame:
        """Normalize Open-Meteo archive JSON into a typed DataFrame with UTC timestamps."""
        hourly = payload.get("hourly") if isinstance(payload, dict) else None
        if not isinstance(hourly, dict) or not hourly.get("time"):
            return pd.DataFrame(
                columns=[
                    "station_code",
                    "observation_timestamp",
                    "temperature",
                    "humidity",
                    "visibility",
                    "wind_speed",
                    "precipitation",
                    "cloud_cover",
                    "weather_code",
                    "weather_data_source",
                    "weather_observation_type",
                    "data_quality",
                ]
            )

        raw_times = hourly["time"]
        n = len(raw_times)
        tz_name = str(payload.get("timezone") or "Asia/Kolkata")
        if tz_name in ("GMT", "UTC"):
            tz_name = "UTC"
        times = _parse_open_meteo_timestamps(raw_times, default_tz=tz_name)

        def _col(name: str) -> list[Any]:
            vals = hourly.get(name)
            if not isinstance(vals, list) or len(vals) != n:
                return [None] * n
            return vals

        temps = _col("temperature_2m")
        hums = _col("relative_humidity_2m")
        vis = _col("visibility")
        winds = _col("wind_speed_10m")
        precips = _col("precipitation")
        clouds = _col("cloud_cover")
        wcodes = _col("weather_code")

        qualities: list[str] = []
        obs_types: list[str] = []
        for i in range(n):
            all_missing = all(
                v is None or (isinstance(v, float) and pd.isna(v))
                for v in (temps[i], hums[i], vis[i], winds[i], precips[i], clouds[i], wcodes[i])
            )
            if all_missing:
                qualities.append(DataQuality.MISSING.value)
                obs_types.append("MISSING")
            else:
                qualities.append(DataQuality.HISTORICAL.value)
                # Open-Meteo /v1/archive is ERA5/IFS reanalysis, NOT a direct station observation or archived forecast
                obs_types.append("HISTORICAL_REANALYSIS")

        df = pd.DataFrame({
            "station_code": [station_code.upper()] * n,
            "observation_timestamp": times,
            "temperature": pd.to_numeric(pd.Series(temps), errors="coerce"),
            "humidity": pd.to_numeric(pd.Series(hums), errors="coerce"),
            "visibility": pd.to_numeric(pd.Series(vis), errors="coerce"),
            "wind_speed": pd.to_numeric(pd.Series(winds), errors="coerce"),
            "precipitation": pd.to_numeric(pd.Series(precips), errors="coerce"),
            "cloud_cover": pd.to_numeric(pd.Series(clouds), errors="coerce"),
            "weather_code": pd.to_numeric(pd.Series(wcodes), errors="coerce"),
            "weather_data_source": ["open-meteo-archive"] * n,
            "weather_observation_type": obs_types,
            "weather_data_quality": qualities,
            "data_quality": qualities,
        })
        return df.dropna(subset=["observation_timestamp"]).sort_values("observation_timestamp").reset_index(drop=True)


def attach_historical_weather(
    stops_df: pd.DataFrame,
    weather_df: pd.DataFrame,
    prediction_time_col: str = "prediction_timestamp",
    max_lookback_hours: int = 3,
) -> pd.DataFrame:
    """Attach historical weather or archived forecasts strictly available at `prediction_time_col`.

    - For HISTORICAL_OBSERVATION / HISTORICAL_REANALYSIS: enforces observation_timestamp <= prediction_timestamp.
    - For ARCHIVED_FORECAST: enforces forecast_issue_timestamp <= prediction_timestamp.
    - Preserves `railway_data_quality` untouched and writes weather metadata to `weather_data_quality`.

    Stage 2.2.1 guarantees:
    - Output rows are in the SAME ORDER (and index) as `stops_df`. Previously rows came back sorted by
      prediction time, which broke journey ordering and made output depend on chunk boundaries.
    - Every weather column is present in the output even if no stop could be joined (e.g. every
      prediction timestamp is null), so successive chunks keep an identical column set.
    - Station codes are matched case/whitespace-insensitively; `stops_df["station_code"]` is never altered.
    """
    out = stops_df.copy()
    if prediction_time_col not in out.columns:
        raise ValueError(
            f"stops_df missing explicit prediction timestamp column '{prediction_time_col}'. "
            "Pass prediction_timestamp or explicitly specify prediction_time_col."
        )
    if "station_code" not in out.columns:
        raise ValueError("stops_df missing required 'station_code' column for weather join.")

    if weather_df.empty or out.empty:
        out["weather_data_source"] = "missing"
        out["weather_observation_type"] = "MISSING"
        out["weather_data_quality"] = DataQuality.MISSING.value
        return out

    original_index = out.index
    out["_row_order"] = range(len(out))
    out["_pred_ts"] = pd.to_datetime(out[prediction_time_col], errors="coerce", utc=True).astype("datetime64[ns, UTC]")
    out["_station_key"] = out["station_code"].astype(str).str.strip().str.upper()
    wx = weather_df.copy()

    # Avoid colliding with railway metadata columns
    for collide_col in ("data_quality", "source_dataset", "railway_data_quality"):
        if collide_col in wx.columns and collide_col in out.columns:
            wx = wx.drop(columns=[collide_col])

    # Handle forecast issue timestamp filtering if ARCHIVED_FORECAST rows are present
    has_issue_col = "forecast_issue_timestamp" in wx.columns
    if has_issue_col:
        wx["forecast_issue_timestamp"] = pd.to_datetime(wx["forecast_issue_timestamp"], errors="coerce", utc=True)
    if "observation_timestamp" in wx.columns:
        wx["observation_timestamp"] = pd.to_datetime(wx["observation_timestamp"], errors="coerce", utc=True)

    # Determine effective availability timestamp (when the weather info became known)
    if has_issue_col:
        is_fc = wx.get("weather_observation_type", pd.Series("", index=wx.index)).isin(
            ["ARCHIVED_FORECAST", "LIVE_FORECAST"]
        )
        avail_ts = wx["observation_timestamp"].copy() if "observation_timestamp" in wx.columns else pd.Series(pd.NaT, index=wx.index)
        avail_ts = avail_ts.where(~is_fc, wx["forecast_issue_timestamp"])
        wx["_avail_ts"] = avail_ts
    else:
        wx["_avail_ts"] = wx["observation_timestamp"]

    wx["_avail_ts"] = pd.to_datetime(wx["_avail_ts"], errors="coerce", utc=True).astype("datetime64[ns, UTC]")
    wx["_station_key"] = wx["station_code"].astype(str).str.strip().str.upper()
    wx = wx.drop(columns=["station_code"]).dropna(subset=["_avail_ts"]).sort_values("_avail_ts")
    wx_cols = [c for c in wx.columns if c not in ("_avail_ts", "_station_key")]

    valid_mask = out["_pred_ts"].notna()
    valid_stops = out[valid_mask].sort_values("_pred_ts", kind="stable")
    invalid_stops = out[~valid_mask].copy()

    if wx.empty or valid_stops.empty:
        merged = out.copy()
    else:
        merged = pd.merge_asof(
            valid_stops,
            wx,
            left_on="_pred_ts",
            right_on="_avail_ts",
            by="_station_key",
            direction="backward",
            tolerance=pd.Timedelta(hours=max_lookback_hours),
        )
        if not invalid_stops.empty:
            merged = pd.concat([merged, invalid_stops], ignore_index=True)

    # Stable column set: any weather column that did not get joined is added (typed, all-null).
    for col in wx_cols:
        if col not in merged.columns:
            merged[col] = weather_df[col].iloc[0:0].reindex(merged.index) if col in weather_df.columns else float("nan")

    # Restore the caller's row order and index.
    merged = merged.sort_values("_row_order", kind="stable").reset_index(drop=True)
    merged.index = original_index

    merged["weather_data_source"] = merged.get("weather_data_source", pd.Series("missing", index=merged.index)).fillna("missing")
    merged["weather_observation_type"] = merged.get("weather_observation_type", pd.Series("MISSING", index=merged.index)).fillna("MISSING")
    merged["weather_data_quality"] = merged.get("weather_data_quality", pd.Series(DataQuality.MISSING.value, index=merged.index)).fillna(DataQuality.MISSING.value)
    return merged.drop(columns=["_pred_ts", "_avail_ts", "_station_key", "_row_order"], errors="ignore")
