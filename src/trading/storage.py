from __future__ import annotations

from pathlib import Path

import pandas as pd


VALID_STORAGE_FORMATS = {"csv", "parquet", "both"}


def ensure_storage_format(storage_format: str) -> str:
    normalized = storage_format.strip().lower()
    if normalized not in VALID_STORAGE_FORMATS:
        raise ValueError(f"Unsupported storage format '{storage_format}'. Expected one of {sorted(VALID_STORAGE_FORMATS)}.")
    return normalized


def build_dataset_layout(root_dir: Path) -> dict[str, Path]:
    return {
        "root": root_dir,
        "raw": root_dir / "raw",
        "normalized": root_dir / "normalized",
        "analytics": root_dir / "analytics",
        "manifests": root_dir / "manifests",
        "raw_futures": root_dir / "raw" / "futures",
        "raw_options": root_dir / "raw" / "options",
        "normalized_options": root_dir / "normalized" / "options",
        "normalized_snapshots": root_dir / "normalized" / "snapshots",
        "analytics_features": root_dir / "analytics" / "features",
    }


def initialize_dataset_layout(root_dir: Path) -> dict[str, Path]:
    layout = build_dataset_layout(root_dir)
    for path in layout.values():
        path.mkdir(parents=True, exist_ok=True)
    return layout


def partitioned_day_dir(base_dir: Path, trading_date: str) -> Path:
    year, month, day = trading_date.split("-")
    path = base_dir / f"year={year}" / f"month={month}" / f"day={day}"
    path.mkdir(parents=True, exist_ok=True)
    return path


def write_frame(frame: pd.DataFrame, base_path: Path, storage_format: str) -> list[Path]:
    chosen = ensure_storage_format(storage_format)
    outputs: list[Path] = []
    if chosen in {"csv", "both"}:
        csv_path = base_path.with_suffix(".csv")
        frame.to_csv(csv_path, index=False)
        outputs.append(csv_path)
    if chosen in {"parquet", "both"}:
        parquet_path = base_path.with_suffix(".parquet")
        try:
            frame.to_parquet(parquet_path, index=False)
        except ImportError as exc:
            raise RuntimeError(
                "Parquet output requires an engine such as 'pyarrow' or 'fastparquet'. Install one, or use --storage-format csv."
            ) from exc
        outputs.append(parquet_path)
    return outputs
