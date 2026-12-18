"""Historical train-running, timetable, and live-observation ingestion adapters."""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from typing import Any, Iterator, Optional

import pandas as pd
import requests

from backend.models import DatasetProvenance, TimetableRecord, validate_railradar_live_payload


class ConfigurationError(RuntimeError):
    """Raised when a required external API credential or dataset source is missing."""


class SchemaMismatchError(ValueError):
    """Raised when an ingested dataset does not match the required source schema."""


class ChecksumMismatchError(ValueError):
    """Raised when a local dataset file does not match the size/SHA-256 recorded in its provenance."""


def verify_file_integrity(path: str, provenance: DatasetProvenance, block_size: int = 1024 * 1024) -> None:
    """Verify `path` against `provenance.file_size_bytes` / `provenance.sha256_checksum` when they are set.

    A provenance produced by `download_hf_dataset_file` records the checksum of the bytes that were
    downloaded. Without this check, any other file could be processed and still be labelled with that
    verified provenance. Fields that are not set are not checked.
    """
    if not os.path.exists(path):
        raise FileNotFoundError(f"Historical dataset not found at '{path}'.")
    if provenance.file_size_bytes is not None:
        actual_size = os.path.getsize(path)
        if actual_size != provenance.file_size_bytes:
            raise ChecksumMismatchError(
                f"'{path}' is {actual_size} bytes but provenance records {provenance.file_size_bytes} bytes."
            )
    if provenance.sha256_checksum:
        h = hashlib.sha256()
        with open(path, "rb") as f:
            while True:
                blk = f.read(block_size)
                if not blk:
                    break
                h.update(blk)
        if h.hexdigest().lower() != provenance.sha256_checksum.strip().lower():
            raise ChecksumMismatchError(
                f"SHA-256 of '{path}' ({h.hexdigest()[:16]}...) does not match provenance "
                f"({provenance.sha256_checksum[:16]}...)."
            )


class LiveObservationProvider(ABC):
    """Extensible interface for authorized live railway observation providers."""

    @abstractmethod
    def fetch_live_train(self, train_number: str) -> dict[str, Any]:
        """Fetch live running status for a train."""


class RailRadarLiveProvider(LiveObservationProvider):
    """RailRadar API adapter that fails explicitly if `RAILRADAR_API_KEY` is absent."""

    BASE_URL = "https://api.railradar.in/v1"

    def __init__(self, api_key: Optional[str] = None, timeout_sec: float = 15.0) -> None:
        self.api_key = api_key if api_key is not None else os.getenv("RAILRADAR_API_KEY")
        self.timeout_sec = timeout_sec

    def fetch_live_train(self, train_number: str) -> dict[str, Any]:
        if not self.api_key:
            raise ConfigurationError(
                "RAILRADAR_API_KEY is not configured. Set it in .env to fetch live RailRadar observations."
            )
        resp = requests.get(
            f"{self.BASE_URL}/trains/{train_number}/live",
            headers={"Authorization": f"Bearer {self.api_key}"},
            timeout=self.timeout_sec,
        )
        resp.raise_for_status()
        data = resp.json().get("data")
        return validate_railradar_live_payload(data)


HF_DELAYS_PROVENANCE = DatasetProvenance(
    source_dataset="pjay-in/indian-railways-delays",
    license=None,  # Must be verified via fetch_hf_dataset_metadata() before claiming verified license
    verified_live_metadata=False,
    source_url="https://huggingface.co/datasets/pjay-in/indian-railways-delays",
    provenance_notes="Station-wise Indian Railways timing and delay records with arrival_reported/departure_reported flags.",
)

HF_EXPECTED_COLUMNS = {
    "train_number",
    "train_name",
    "start_date",
    "seq",
    "station_code",
    "scheduled_arrival",
    "scheduled_departure",
    "actual_arrival",
    "actual_departure",
    "arrival_reported",
    "departure_reported",
    "arrival_delay_min",
    "departure_delay_min",
}


def fetch_hf_dataset_metadata(
    repo_id: str = "pjay-in/indian-railways-delays",
    timeout_sec: float = 10.0,
) -> DatasetProvenance:
    """Fetch live repository metadata, commit SHA, and license from the Hugging Face Hub API."""
    url = f"https://huggingface.co/api/datasets/{repo_id}"
    resp = requests.get(url, timeout=timeout_sec)
    resp.raise_for_status()
    info = resp.json()
    card = info.get("cardData") if isinstance(info.get("cardData"), dict) else {}
    license_val = card.get("license") or next(
        (t.split(":", 1)[1] for t in info.get("tags", []) if isinstance(t, str) and t.startswith("license:")),
        None,
    )
    commit_sha = info.get("sha")
    if not commit_sha:
        raise ValueError(f"Hugging Face metadata for '{repo_id}' missing commit 'sha'.")
    return DatasetProvenance(
        source_dataset=repo_id,
        license=str(license_val) if license_val else None,
        verified_live_metadata=True,
        commit_sha=str(commit_sha),
        source_url=f"https://huggingface.co/datasets/{repo_id}",
        provenance_notes=f"Verified via Hugging Face Hub API (sha={commit_sha}).",
        ingested_at=datetime.now(timezone.utc),
    )


def download_hf_dataset_file(
    repo_id: str = "pjay-in/indian-railways-delays",
    filename: str = "data/train-00000-of-00001.parquet",
    dest_path: str = "data/raw/hf_indian_railways_delays.parquet",
    timeout_sec: float = 60.0,
) -> DatasetProvenance:
    """Verify metadata, pin to commit SHA, download with SHA-256 verification, and clean up on failure."""
    prov = fetch_hf_dataset_metadata(repo_id=repo_id, timeout_sec=min(timeout_sec, 15.0))
    revision = prov.commit_sha
    url = f"https://huggingface.co/datasets/{repo_id}/resolve/{revision}/{filename}"

    os.makedirs(os.path.dirname(dest_path) or ".", exist_ok=True)
    tmp_path = f"{dest_path}.tmp"
    if os.path.exists(tmp_path):
        os.remove(tmp_path)

    sha256 = hashlib.sha256()
    total_bytes = 0
    try:
        with requests.get(url, stream=True, timeout=timeout_sec) as resp:
            resp.raise_for_status()
            with open(tmp_path, "wb") as f:
                for chunk in resp.iter_content(chunk_size=1024 * 1024):
                    if chunk:
                        f.write(chunk)
                        sha256.update(chunk)
                        total_bytes += len(chunk)
        os.replace(tmp_path, dest_path)
    except Exception:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
        raise

    return prov.model_copy(
        update={
            "downloaded_filename": filename,
            "file_size_bytes": total_bytes,
            "sha256_checksum": sha256.hexdigest(),
        }
    )


class HuggingFaceDelayIngestor:
    """Chunked ingestor for `pjay-in/indian-railways-delays` (Parquet or CSV) with strict schema checks."""

    def __init__(
        self,
        corridor_stations: Optional[set[str]] = None,
        provenance: DatasetProvenance = HF_DELAYS_PROVENANCE,
        required_columns: Optional[set[str]] = None,
    ) -> None:
        self.corridor_stations = {s.upper() for s in corridor_stations} if corridor_stations else None
        self.provenance = provenance
        self.required_columns = required_columns if required_columns is not None else HF_EXPECTED_COLUMNS

    def validate_schema(self, columns: Iterator[str] | list[str] | pd.Index) -> None:
        present = set(columns)
        missing = sorted(self.required_columns - present)
        if missing:
            raise SchemaMismatchError(
                f"Source dataset '{self.provenance.source_dataset}' is missing required columns: {missing}"
            )

    def iter_chunks(self, file_path: str, chunksize: int = 50_000) -> Iterator[pd.DataFrame]:
        """Yield normalized chunks from a local Parquet or CSV file without loading all rows into RAM."""
        if not os.path.exists(file_path):
            raise FileNotFoundError(
                f"Historical dataset not found at '{file_path}'. "
                "Download pjay-in/indian-railways-delays from Hugging Face before running training."
            )

        if file_path.endswith(".parquet"):
            import pyarrow.parquet as pq

            pf = pq.ParquetFile(file_path)
            self.validate_schema(pf.schema_arrow.names)
            for batch in pf.iter_batches(batch_size=chunksize):
                df = batch.to_pandas()
                yield self._normalize_chunk(df)
        elif file_path.endswith(".csv"):
            schema_validated = False
            for df in pd.read_csv(file_path, chunksize=chunksize, dtype={"train_number": str}):
                if not schema_validated:
                    self.validate_schema(df.columns)
                    schema_validated = True
                yield self._normalize_chunk(df)
        else:
            raise ValueError(f"Unsupported dataset format for '{file_path}'; expected .parquet or .csv")

    def _normalize_chunk(self, df: pd.DataFrame) -> pd.DataFrame:
        rename_map = {
            "seq": "station_sequence",
            "start_date": "journey_date",
            "arrival_delay_min": "arrival_delay_minutes",
            "departure_delay_min": "departure_delay_minutes",
        }
        out = df.rename(columns={k: v for k, v in rename_map.items() if k in df.columns}).copy()
        if "station_code" in out.columns:
            out["station_code"] = out["station_code"].astype(str).str.strip().str.upper()
            if self.corridor_stations:
                out = out[out["station_code"].isin(self.corridor_stations)]
        if "train_number" in out.columns:
            out["train_number"] = out["train_number"].astype(str).str.strip().str.upper()
        if "journey_date" in out.columns:
            out["journey_date"] = pd.to_datetime(out["journey_date"], errors="coerce").dt.strftime("%Y-%m-%d")

        out["source_dataset"] = self.provenance.source_dataset
        return out


class TimetableIngestor:
    """Ingests static railway timetables and flags potentially outdated schedules."""

    def __init__(self, max_age_days: int = 90) -> None:
        self.max_age_days = max_age_days

    def load_from_corridor_json(
        self,
        path: str = "data/raw/corridor.json",
        last_verified: Optional[datetime] = None,
    ) -> list[TimetableRecord]:
        if not os.path.exists(path):
            raise FileNotFoundError(f"Corridor timetable file not found: {path}")
        with open(path) as f:
            raw = json.load(f)

        verified_dt = last_verified or datetime.fromtimestamp(os.path.getmtime(path), tz=timezone.utc)
        outdated = (datetime.now(timezone.utc) - verified_dt) > timedelta(days=self.max_age_days)

        records: list[TimetableRecord] = []
        for item in raw.get("trains", []):
            info = item.get("train", {})
            tnum = str(info.get("number") or "").strip()
            tname = info.get("name", "")
            for s in item.get("route", []):
                st = s.get("station", {}) if isinstance(s.get("station"), dict) else {}
                code = (s.get("stationCode") or st.get("code") or "").strip().upper()
                if not code or not tnum:
                    continue
                records.append(
                    TimetableRecord(
                        train_number=tnum,
                        train_name=tname,
                        station_code=code,
                        station_sequence=int(s.get("sequence") or 0),
                        scheduled_arrival=s.get("arrival"),
                        scheduled_departure=s.get("departure"),
                        distance_km=float(s.get("distance") or 0.0),
                        last_verified=verified_dt,
                        is_potentially_outdated=outdated,
                        source="corridor.json",
                    )
                )
        return records
