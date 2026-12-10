# src/quantforge/backtesting/data/store.py
"""
Local data store: one folder per data set snapshot.

    <data_dir>/<dataset_id>/data.parquet    dates as index, one column per series
    <data_dir>/<dataset_id>/manifest.json   where it came from and what it holds
    <data_dir>/<dataset_id>/raw             the downloaded bytes

A snapshot is never overwritten: revised data is a new data set id.
Returns and rates are decimals (0.01 is 1%).
"""

from __future__ import annotations

import hashlib
import json
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import pandas as pd
from pydantic import BaseModel, ConfigDict, Field, model_validator


class DatasetError(ValueError):
    """A data set is missing, altered or would be overwritten."""


class DatasetInfo(BaseModel):
    """What the data is; known before it is stored."""

    model_config = ConfigDict(extra="forbid")

    source: str
    url: str
    description: str
    frequency: Literal["1d", "1mo"]
    kind: Literal["returns", "levels", "rate"]
    adjustment: Literal["total_return", "price", "excess_return"] | None = None
    rate_basis: Literal["per_bar", "annual"] | None = None
    survivorship: Literal["free", "biased", "not_applicable"]

    @model_validator(mode="after")
    def kind_has_its_detail(self) -> "DatasetInfo":
        if (self.kind == "rate") != bool(self.rate_basis):
            raise ValueError("'rate_basis' is required for rates and only for rates")
        if (self.kind == "rate") == bool(self.adjustment):
            raise ValueError("'adjustment' is required for returns and levels, not for rates")
        return self


class Manifest(DatasetInfo):
    dataset_id: str = Field(pattern=r"^[a-z0-9_]+$")
    downloaded_at: str
    raw_sha256: str
    data_sha256: str
    columns: list[str]
    rows: int
    start: str
    end: str


@dataclass(frozen=True)
class Dataset:
    manifest: Manifest
    frame: pd.DataFrame


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def write_dataset(
    data_dir: Path, dataset_id: str, info: DatasetInfo, frame: pd.DataFrame,
    raw: bytes, downloaded_at: str,
) -> Manifest:
    target = data_dir / dataset_id
    if target.exists():
        raise DatasetError(f"data set {dataset_id} already exists; snapshots are never overwritten")
    if frame.empty:
        raise DatasetError(f"data set {dataset_id}: nothing to store")
    staging = data_dir / f".{dataset_id}.tmp"
    shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir(parents=True)
    try:
        frame.to_parquet(staging / "data.parquet")
        (staging / "raw").write_bytes(raw)
        manifest = Manifest(
            **info.model_dump(), dataset_id=dataset_id, downloaded_at=downloaded_at,
            raw_sha256=sha256(raw), data_sha256=sha256((staging / "data.parquet").read_bytes()),
            columns=[str(c) for c in frame.columns], rows=len(frame),
            start=frame.index[0].date().isoformat(), end=frame.index[-1].date().isoformat(),
        )
        (staging / "manifest.json").write_text(
            json.dumps(manifest.model_dump(), indent=2), encoding="utf-8")
        staging.replace(target)
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    return manifest


def load_dataset(data_dir: Path, dataset_id: str) -> Dataset:
    """Load a snapshot, refusing data that changed since it was stored."""
    folder = data_dir / dataset_id
    manifest_path = folder / "manifest.json"
    if not manifest_path.is_file():
        raise DatasetError(f"data set {dataset_id} is not in {data_dir}")
    manifest = Manifest.model_validate_json(manifest_path.read_text(encoding="utf-8"))
    if sha256((folder / "data.parquet").read_bytes()) != manifest.data_sha256:
        raise DatasetError(f"data set {dataset_id}: file differs from its manifest")
    return Dataset(manifest, pd.read_parquet(folder / "data.parquet"))


def list_datasets(data_dir: Path) -> list[Manifest]:
    """Every data set: a folder with both manifest.json and data.parquet. Other folders under data_dir
    with a manifest of their own (the chart store, market_data/charts/) are not data sets."""
    return [Manifest.model_validate_json(p.read_text(encoding="utf-8"))
            for p in sorted(data_dir.glob("*/manifest.json")) if (p.parent / "data.parquet").is_file()]
