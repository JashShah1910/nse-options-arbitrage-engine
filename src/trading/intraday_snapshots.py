from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from .storage import initialize_dataset_layout, partitioned_day_dir, write_frame


@dataclass
class IntradaySnapshotResult:
    days_written: int
    rows_written: int


def build_daily_intraday_snapshots(
    imported_root: Path,
    output_root: Path,
    snapshot_time: str = "09:20",
    storage_format: str = "csv",
    workers: int = 1,
) -> IntradaySnapshotResult:
    layout = initialize_dataset_layout(output_root)
    target_root = layout["analytics"] / "intraday_snapshots"
    target_root.mkdir(parents=True, exist_ok=True)

    paths = sorted((imported_root / "normalized" / "snapshots").rglob("*.csv"))
    if workers > 1 and paths:
        with ThreadPoolExecutor(max_workers=max(int(workers), 1)) as executor:
            snapshot_rows = list(executor.map(lambda path: _build_snapshot_rows(path, snapshot_time), paths))
    else:
        snapshot_rows = [_build_snapshot_rows(path, snapshot_time) for path in paths]

    rows_written = 0
    days_written = 0
    for item in snapshot_rows:
        if item is None:
            continue
        trading_date, selected = item
        day_dir = partitioned_day_dir(target_root, trading_date)
        base_path = day_dir / "options_snapshot"
        existing_frames = []
        csv_path = base_path.with_suffix(".csv")
        parquet_path = base_path.with_suffix(".parquet")
        if csv_path.exists():
            existing_frames.append(pd.read_csv(csv_path))
        elif parquet_path.exists():
            existing_frames.append(pd.read_parquet(parquet_path))
        combined = pd.concat([*existing_frames, selected], ignore_index=True).drop_duplicates(
            subset=["symbol", "expiry", "strike", "option_type", "contract_symbol"],
            keep="last",
        )
        write_frame(combined.reset_index(drop=True), base_path, storage_format)
        rows_written += len(selected)
        days_written += 1
    return IntradaySnapshotResult(days_written=days_written, rows_written=rows_written)


def _build_snapshot_rows(path: Path, snapshot_time: str) -> tuple[str, pd.DataFrame] | None:
    frame = pd.read_csv(path)
    if frame.empty or not {"timestamp", "symbol", "expiry", "strike", "option_type"}.issubset(frame.columns):
        return None
    frame["timestamp"] = pd.to_datetime(frame["timestamp"], errors="coerce")
    if frame["timestamp"].isna().all():
        return None
    trading_date = str(frame["timestamp"].iloc[0].date())
    cutoff = pd.to_datetime(f"{trading_date} {snapshot_time}")
    eligible = frame.loc[frame["timestamp"] <= cutoff].copy()
    if eligible.empty:
        eligible = frame.copy()
    selected = (
        eligible.sort_values("timestamp")
        .groupby(["symbol", "expiry", "strike", "option_type", "contract_symbol"], as_index=False)
        .tail(1)
        .copy()
    )
    if selected.empty:
        return None
    selected["timestamp"] = selected["timestamp"].dt.strftime("%Y-%m-%d %H:%M:%S")
    return trading_date, selected
