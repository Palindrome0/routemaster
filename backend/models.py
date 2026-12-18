"""Pydantic v2 data models and external API validation helpers for FogChain."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field, field_validator, model_validator


class DataQuality(str, Enum):
    LIVE = "LIVE"
    CACHED = "CACHED"
    HISTORICAL = "HISTORICAL"
    SCHEDULED = "SCHEDULED"
    ESTIMATED = "ESTIMATED"
    STALE = "STALE"
    MISSING = "MISSING"


class RiskLevel(str, Enum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"


class RoutingObjective(str, Enum):
    FASTEST = "FASTEST"
    CHEAPEST = "CHEAPEST"
    SAFEST = "SAFEST"


class DependencyType(str, Enum):
    RAKE = "RAKE"
    CREW = "CREW"
    TURNAROUND = "TURNAROUND"
    OPERATIONAL = "OPERATIONAL"


class WeatherObservation(BaseModel):
    """Weather observation or forecast attached to a station or railway segment."""

    temp_c: Optional[float] = None
    weather_code: Optional[int] = None
    visibility_m: Optional[float] = Field(default=None, ge=0.0)
    severity: Literal["LOW", "MODERATE", "HIGH", "SEVERE", "UNKNOWN"] = "UNKNOWN"
    label: str = "Unknown"
    foggy: bool = False
    observation_type: Literal[
        "ACTUAL_OBSERVATION",
        "CURRENT_HOUR_FORECAST",
        "FUTURE_FORECAST",
        "CACHED_OBSERVATION",
        "MISSING",
    ] = "MISSING"
    is_predicted: bool = False
    observed_at: Optional[datetime] = None
    received_at: Optional[datetime] = None
    forecast_for: Optional[datetime] = None
    source: str = "open-meteo"
    data_quality: DataQuality = DataQuality.MISSING
    staleness_min: float = Field(default=0.0, ge=0.0)


class Station(BaseModel):
    """Railway station metadata with optional weather observation."""

    code: str = Field(min_length=1)
    name: str = Field(min_length=1)
    lat: Optional[float] = Field(default=None, ge=-90.0, le=90.0)
    lng: Optional[float] = Field(default=None, ge=-180.0, le=180.0)
    compatible_platforms: Optional[list[str]] = None
    wheelchair_accessible: bool = True
    weather: Optional[WeatherObservation] = None

    @field_validator("code")
    @classmethod
    def _upper_code(cls, v: str) -> str:
        return v.strip().upper()


class RailwaySegment(BaseModel):
    """Directed railway segment between two stations with segment-level weather."""

    from_station: str = Field(alias="from", min_length=1)
    to_station: str = Field(alias="to", min_length=1)
    distance_km: float = Field(default=0.0, ge=0.0)
    scheduled_speed_kmph: Optional[float] = Field(default=None, gt=0.0)
    weather: Optional[WeatherObservation] = None
    uncertainty_factor: float = Field(default=1.0, ge=1.0)

    model_config = {"populate_by_name": True}


class TrainStopState(BaseModel):
    """State of a single stop along a train's route."""

    station: str = Field(min_length=1)
    sequence: int = Field(default=0, ge=0)
    sched_arr_min: Optional[float] = None
    sched_dep_min: Optional[float] = None
    live_arr_min: Optional[float] = None
    live_dep_min: Optional[float] = None
    platform: str = "1"
    live_platform: Optional[str] = None
    compatible_platforms: Optional[list[str]] = None
    distance_km: float = Field(default=0.0, ge=0.0)
    speed_next_kmph: Optional[float] = Field(default=None, gt=0.0)
    is_halt: bool = True


class TrainState(BaseModel):
    """Normalized live or scheduled state of a train."""

    id: str = Field(min_length=1)
    name: str = ""
    is_live: bool = False
    delay_min: float = 0.0
    stops: list[TrainStopState] = Field(default_factory=list)
    observed_at: Optional[datetime] = None
    received_at: Optional[datetime] = None
    source: str = "railradar"
    data_quality: DataQuality = DataQuality.SCHEDULED
    staleness_min: float = Field(default=0.0, ge=0.0)


class RoadEdge(BaseModel):
    """Directed road connection between two stations."""

    from_station: str = Field(alias="from", min_length=1)
    to_station: str = Field(alias="to", min_length=1)
    distance_km: float = Field(ge=0.0)
    duration_min: float = Field(ge=0.0)
    bus_min: Optional[float] = Field(default=None, ge=0.0)
    taxi_min: Optional[float] = Field(default=None, ge=0.0)
    estimated_fare_inr: Optional[float] = Field(default=None, ge=0.0)
    wheelchair_accessible: bool = True
    uncertainty_score: float = Field(default=0.1, ge=0.0)
    observed_at: Optional[datetime] = None
    received_at: Optional[datetime] = None
    source: str = "osrm"
    data_quality: DataQuality = DataQuality.CACHED
    staleness_min: float = Field(default=0.0, ge=0.0)

    model_config = {"populate_by_name": True}


class UncertaintyComponents(BaseModel):
    """Separately identifiable components of arrival uncertainty (sigma, in minutes)."""

    base_eta_sigma_min: float = Field(ge=0.0)
    staleness_sigma_min: float = Field(ge=0.0)
    weather_sigma_min: float = Field(ge=0.0)
    total_sigma_min: float = Field(gt=0.0)


class ConnectionRisk(BaseModel):
    """Probabilistic connection-miss evaluation result."""

    junction: str
    mu_arrival_min: float
    leg2_departure_min: float
    required_transfer_min: float
    raw_buffer_min: float
    effective_margin_min: float
    miss_probability: float = Field(ge=0.0, le=1.0)
    risk_pct: int = Field(ge=0, le=100)
    level: RiskLevel
    uncertainty_components: UncertaintyComponents
    visibility_m: Optional[float] = None
    feed_staleness_min: float = Field(default=0.0, ge=0.0)
    data_quality: DataQuality = DataQuality.LIVE
    should_send_alert: bool = False
    reason: str = "NO_ACTION"
    transition: Optional[str] = None


class PassengerConstraints(BaseModel):
    """Passenger-specific routing constraints."""

    max_walking_min: Optional[float] = Field(default=None, ge=0.0)
    wheelchair_accessible: bool = False
    max_transfers: Optional[int] = Field(default=None, ge=0)
    budget_inr: Optional[float] = Field(default=None, ge=0.0)
    max_arrival_min: Optional[float] = None


class RouteSegment(BaseModel):
    """Single leg of an alternative route."""

    mode: Literal["RAIL", "BUS", "TAXI", "WALK"]
    from_station: str = Field(alias="from")
    to_station: str = Field(alias="to")
    dep_min: float = Field(alias="dep")
    arr_min: float = Field(alias="arr")
    duration_min: float = Field(ge=0.0)
    train: Optional[str] = None
    distance_km: Optional[float] = Field(default=None, ge=0.0)
    fare_inr: float = Field(default=0.0, ge=0.0)
    walking_min: float = Field(default=0.0, ge=0.0)
    transfer_wait_min: float = Field(default=0.0, ge=0.0)
    wheelchair_accessible: bool = True
    uncertainty_score: float = Field(default=0.0, ge=0.0)

    model_config = {"populate_by_name": True}


class AlternativeRoute(BaseModel):
    """Complete multi-modal alternative route returned by bailout_router."""

    objective: RoutingObjective = RoutingObjective.FASTEST
    start_station: str
    target_station: str
    depart_time: float
    arrival_time: float
    total_minutes: float = Field(ge=0.0)
    total_fare_inr: float = Field(default=0.0, ge=0.0)
    transfers: int = Field(default=0, ge=0)
    total_walking_min: float = Field(default=0.0, ge=0.0)
    used_bus: bool = False
    safety_score: float = Field(default=1.0, ge=0.0, le=1.0)
    legs: list[RouteSegment] = Field(default_factory=list)


class OperationalDependency(BaseModel):
    """Typed operational dependency edge between two trains."""

    from_train: str
    to_train: str
    dependency_type: DependencyType = DependencyType.TURNAROUND
    min_turnaround_buffer_min: float = Field(default=45.0, ge=0.0)
    station: Optional[str] = None


class PlatformOccupancy(BaseModel):
    """Occupancy interval [arrival_min, departure_min] for a train at a station platform."""

    station: str
    platform: str
    train_id: str
    arrival_min: float
    departure_min: float

    @model_validator(mode="after")
    def _check_interval(self) -> "PlatformOccupancy":
        if self.departure_min < self.arrival_min:
            raise ValueError(
                f"Invalid occupancy interval for {self.train_id} at {self.station} P{self.platform}: "
                f"departure_min ({self.departure_min}) < arrival_min ({self.arrival_min})"
            )
        return self


class DatasetProvenance(BaseModel):
    """Provenance, revision pinning, and integrity metadata for an ingested dataset."""

    source_dataset: str
    license: Optional[str] = None
    verified_live_metadata: bool = False
    commit_sha: Optional[str] = None
    downloaded_filename: Optional[str] = None
    file_size_bytes: Optional[int] = Field(default=None, ge=0)
    sha256_checksum: Optional[str] = None
    source_url: Optional[str] = None
    provenance_notes: Optional[str] = None
    ingested_at: Optional[datetime] = None


class HistoricalStopRecord(BaseModel):
    """Unified historical train-stop + weather record for ML feature engineering."""

    train_number: str = Field(min_length=1)
    train_name: str = ""
    journey_date: str = Field(min_length=8)  # ISO YYYY-MM-DD
    station_code: str = Field(min_length=1)
    station_sequence: int = Field(ge=0)
    latitude: Optional[float] = Field(default=None, ge=-90.0, le=90.0)
    longitude: Optional[float] = Field(default=None, ge=-180.0, le=180.0)
    scheduled_arrival: Optional[datetime] = None
    actual_arrival: Optional[datetime] = None
    scheduled_departure: Optional[datetime] = None
    actual_departure: Optional[datetime] = None
    arrival_delay_minutes: Optional[float] = None
    departure_delay_minutes: Optional[float] = None
    arrival_reported: Optional[bool] = None
    departure_reported: Optional[bool] = None
    segment_distance_km: Optional[float] = Field(default=None, ge=0.0)
    temperature: Optional[float] = None
    humidity: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    visibility: Optional[float] = Field(default=None, ge=0.0)
    wind_speed: Optional[float] = Field(default=None, ge=0.0)
    precipitation: Optional[float] = Field(default=None, ge=0.0)
    cloud_cover: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    weather_code: Optional[int] = None
    previous_station_delay: Optional[float] = None
    previous_arrival_status: Optional[Literal["OBSERVED", "ESTIMATED", "UNAVAILABLE"]] = None
    prediction_timestamp: Optional[datetime] = None
    observation_timestamp: Optional[datetime] = None
    forecast_issue_timestamp: Optional[datetime] = None
    forecast_target_timestamp: Optional[datetime] = None
    weather_data_source: str = "missing"
    weather_observation_type: Literal[
        "HISTORICAL_OBSERVATION",
        "HISTORICAL_REANALYSIS",
        "ARCHIVED_FORECAST",
        "LIVE_FORECAST",
        "MISSING",
    ] = "MISSING"
    railway_data_quality: DataQuality = DataQuality.MISSING
    weather_data_quality: DataQuality = DataQuality.MISSING
    data_quality: DataQuality = DataQuality.MISSING
    source_dataset: str = "unknown"

    @field_validator("train_number", "station_code")
    @classmethod
    def _strip_upper(cls, v: str) -> str:
        return v.strip().upper()


class TimetableRecord(BaseModel):
    """Normalized timetable stop record with freshness tracking."""

    train_number: str = Field(min_length=1)
    train_name: str = ""
    station_code: str = Field(min_length=1)
    station_sequence: int = Field(ge=0)
    scheduled_arrival: Optional[str] = None
    scheduled_departure: Optional[str] = None
    distance_km: float = Field(default=0.0, ge=0.0)
    last_verified: Optional[datetime] = None
    is_potentially_outdated: bool = False
    source: str = "unknown"


class DataQualityReport(BaseModel):
    """Structured audit report for an ingested historical dataset."""

    total_rows: int = Field(ge=0)
    valid_rows: int = Field(ge=0)
    missing_values: dict[str, int] = Field(default_factory=dict)
    missing_pct: dict[str, float] = Field(default_factory=dict)
    duplicate_records: int = Field(default=0, ge=0)
    invalid_timestamps: int = Field(default=0, ge=0)
    inconsistent_train_ids: int = Field(default=0, ge=0)
    impossible_durations: int = Field(default=0, ge=0)
    incorrect_station_sequences: int = Field(default=0, ge=0)
    delay_consistency_mismatches: int = Field(default=0, ge=0)
    observed_timing_rows: int = Field(default=0, ge=0)
    estimated_or_unreported_rows: int = Field(default=0, ge=0)
    valid_observed_targets: int = Field(default=0, ge=0)
    valid_feature_rows: int = Field(default=0, ge=0)
    joint_eta_training_samples: int = Field(default=0, ge=0)
    invalid_target_rows: int = Field(default=0, ge=0)
    invalid_feature_rows: int = Field(default=0, ge=0)
    fog_labeled_samples: int = Field(default=0, ge=0)
    # Stage 2.2.1: rows read from the source (after corridor filtering) and rows removed during
    # cleaning / cross-chunk de-duplication. `total_rows` keeps its meaning: rows audited AND written.
    rows_read: int = Field(default=0, ge=0)
    rows_dropped_in_cleaning: int = Field(default=0, ge=0)
    input_source: Optional[str] = None
    output_dataset_version: Optional[str] = None
    provenance: Optional[DatasetProvenance] = None
    ingestion_ready: bool = False
    cleaning_ready: bool = False
    eta_training_ready: bool = False
    fog_training_ready: bool = False
    training_ready: bool = False
    blocking_reasons: list[str] = Field(default_factory=list)


def validate_open_meteo_payload(raw: Any, received_at: Optional[datetime] = None) -> WeatherObservation:
    """Validate and normalize an Open-Meteo JSON response into a WeatherObservation.

    Open-Meteo's `hourly.visibility` is a model forecast, NOT a direct live sensor
    observation. When visibility comes from `hourly.visibility`, `is_predicted=True`,
    `forecast_for` is populated, and `observation_type` is set to
    `CURRENT_HOUR_FORECAST` or `FUTURE_FORECAST`.
    """
    if not isinstance(raw, dict):
        return WeatherObservation(
            observation_type="MISSING",
            data_quality=DataQuality.MISSING,
            received_at=received_at,
        )

    cur = raw.get("current") if isinstance(raw.get("current"), dict) else {}
    hourly = raw.get("hourly") if isinstance(raw.get("hourly"), dict) else {}
    times = hourly.get("time") or []
    vis_list = hourly.get("visibility") or []

    vis = vis_list[0] if vis_list else None
    matched_time_str: Optional[str] = times[0] if times and isinstance(times[0], str) else None
    cur_time_str = cur.get("time")
    cur_hour = (cur_time_str or "")[:13]
    if cur_hour and isinstance(times, list):
        for idx, t in enumerate(times):
            if isinstance(t, str) and t.startswith(cur_hour) and idx < len(vis_list):
                vis = vis_list[idx]
                matched_time_str = t
                break

    vis_val = float(vis) if vis is not None else None
    wcode = cur.get("weather_code")
    temp = cur.get("temperature_2m")

    obs_dt: Optional[datetime] = None
    if isinstance(cur_time_str, str) and cur_time_str:
        try:
            obs_dt = datetime.fromisoformat(cur_time_str.replace("Z", "+00:00"))
        except ValueError:
            obs_dt = None

    forecast_dt: Optional[datetime] = None
    if isinstance(matched_time_str, str) and matched_time_str:
        try:
            forecast_dt = datetime.fromisoformat(matched_time_str.replace("Z", "+00:00"))
        except ValueError:
            forecast_dt = None

    foggy = (vis_val is not None and vis_val < 1000) or wcode in (45, 48)
    if vis_val is None:
        severity = "UNKNOWN"
        label = "Unavailable"
    elif vis_val < 200:
        severity = "SEVERE"
        label = "Dense fog"
    elif vis_val < 500:
        severity = "HIGH"
        label = "Fog"
    elif vis_val < 1000:
        severity = "MODERATE"
        label = "Mist / Fog"
    else:
        severity = "LOW"
        label = "Clear" if vis_val >= 1500 else "Haze"

    has_hourly_vis = vis_val is not None
    has_current = temp is not None or wcode is not None
    if has_hourly_vis:
        is_predicted = True
        if forecast_dt and obs_dt and forecast_dt > obs_dt:
            obs_type = "FUTURE_FORECAST"
        else:
            obs_type = "CURRENT_HOUR_FORECAST"
        quality = DataQuality.ESTIMATED
    elif has_current:
        is_predicted = False
        obs_type = "ACTUAL_OBSERVATION"
        quality = DataQuality.LIVE
    else:
        is_predicted = False
        obs_type = "MISSING"
        quality = DataQuality.MISSING

    return WeatherObservation(
        temp_c=float(temp) if temp is not None else None,
        weather_code=int(wcode) if wcode is not None else None,
        visibility_m=vis_val,
        severity=severity,
        label=label,
        foggy=foggy,
        observation_type=obs_type,
        is_predicted=is_predicted,
        observed_at=obs_dt,
        received_at=received_at,
        forecast_for=forecast_dt if has_hourly_vis else None,
        source="open-meteo",
        data_quality=quality,
        staleness_min=0.0,
    )


def validate_osrm_payload(raw: Any, from_code: str, to_code: str, received_at: Optional[datetime] = None) -> RoadEdge:
    """Validate an OSRM route response into a RoadEdge."""
    if not isinstance(raw, dict) or not raw.get("routes"):
        raise ValueError(f"Invalid OSRM payload for {from_code}->{to_code}")
    route = raw["routes"][0]
    dist_km = round(float(route["distance"]) / 1000.0, 1)
    dur_min = max(1, round(float(route["duration"]) / 60.0))
    return RoadEdge(
        **{"from": from_code, "to": to_code},
        distance_km=dist_km,
        duration_min=dur_min,
        received_at=received_at,
        source="osrm",
        data_quality=DataQuality.LIVE,
        staleness_min=0.0,
    )


def validate_railradar_live_payload(raw: Any) -> dict[str, Any]:
    """Validate minimal required structure of a RailRadar live train payload."""
    if not isinstance(raw, dict):
        raise ValueError("RailRadar payload must be a JSON object")
    route = raw.get("route")
    if not isinstance(route, list) or not route:
        raise ValueError("RailRadar payload missing non-empty 'route' list")
    return raw
