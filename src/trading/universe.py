from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from .config import FeedSettings
from .storage import initialize_dataset_layout, partitioned_day_dir, write_frame


@dataclass
class UniverseBuildResult:
    snapshots_written: int
    symbols_written: int


def load_symbol_universe(settings: FeedSettings) -> tuple[list[str], list[str]]:
    if settings.instrument_master_path:
        instrument_path = Path(settings.instrument_master_path)
        if instrument_path.exists():
            frame = pd.read_csv(instrument_path)
            symbol_col = _find_column(frame, ["symbol", "name", "tradingsymbol", "underlying"])
            type_col = _find_column(frame, ["segment_type", "instrument_type", "type", "asset_class"])
            if symbol_col:
                symbols = sorted({str(value).strip().upper() for value in frame[symbol_col].dropna() if str(value).strip()})
                if type_col:
                    indices = sorted(
                        {
                            str(row[symbol_col]).strip().upper()
                            for _, row in frame.iterrows()
                            if "INDEX" in str(row[type_col]).upper()
                        }
                    )
                    equities = [symbol for symbol in symbols if symbol not in indices]
                    return indices or settings.indices, equities or settings.equities
                return settings.indices or [], symbols

    return settings.indices, settings.equities


def infer_symbols_from_history(data_dir: Path) -> list[str]:
    if not data_dir.exists():
        return []
    symbols: set[str] = set()
    for path in discover_snapshot_files(data_dir):
        try:
            frame = pd.read_csv(path, usecols=["symbol"])
            symbols.update(str(item).strip().upper() for item in frame["symbol"].dropna())
        except Exception:
            continue
    return sorted(symbols)


def discover_snapshot_files(data_dir: Path) -> list[Path]:
    if not data_dir.exists():
        return []
    candidates: list[Path] = []
    for path in data_dir.rglob("*.csv"):
        lowered_parts = {part.lower() for part in path.parts}
        if {"manifests", "raw"} & lowered_parts:
            continue
        try:
            header = pd.read_csv(path, nrows=0)
        except Exception:
            continue
        if "timestamp" in header.columns and "symbol" in header.columns:
            candidates.append(path)
    return sorted(candidates)


def build_universe_snapshots(source_dir: Path, output_root: Path, storage_format: str = "csv") -> UniverseBuildResult:
    layout = initialize_dataset_layout(output_root)
    universe_root = layout["analytics"] / "universe"
    universe_root.mkdir(parents=True, exist_ok=True)

    snapshots_written = 0
    symbols_written = 0
    for path in discover_snapshot_files(source_dir):
        try:
            frame = pd.read_csv(path, usecols=["timestamp", "symbol", "expiry", "option_type", "lot_size"])
        except Exception:
            continue
        if frame.empty:
            continue
        frame["timestamp"] = pd.to_datetime(frame["timestamp"], errors="coerce")
        frame["symbol"] = frame["symbol"].astype(str).str.upper().str.strip()
        frame = frame.dropna(subset=["timestamp"])
        if frame.empty:
            continue

        trading_date = str(frame["timestamp"].iloc[0].date())
        grouped = (
            frame.groupby("symbol", dropna=True)
            .agg(
                first_seen=("timestamp", "min"),
                last_seen=("timestamp", "max"),
                expiry_count=("expiry", "nunique"),
                option_types=("option_type", lambda items: ",".join(sorted({str(item).upper() for item in items if str(item).strip()}))),
                lot_size=("lot_size", "max"),
            )
            .reset_index()
        )
        grouped["trading_date"] = trading_date
        grouped["active_fno"] = True
        grouped["source_file"] = str(path)
        grouped["first_seen"] = pd.to_datetime(grouped["first_seen"], errors="coerce").dt.strftime("%Y-%m-%d %H:%M:%S")
        grouped["last_seen"] = pd.to_datetime(grouped["last_seen"], errors="coerce").dt.strftime("%Y-%m-%d %H:%M:%S")
        grouped = grouped[
            [
                "trading_date",
                "symbol",
                "active_fno",
                "expiry_count",
                "option_types",
                "lot_size",
                "first_seen",
                "last_seen",
                "source_file",
            ]
        ].sort_values(["symbol"])

        day_dir = partitioned_day_dir(universe_root, trading_date)
        write_frame(grouped, day_dir / "fno_universe", storage_format)
        snapshots_written += 1
        symbols_written += len(grouped)

    return UniverseBuildResult(snapshots_written=snapshots_written, symbols_written=symbols_written)


def load_universe_snapshot(universe_root: Path, trading_date: str) -> pd.DataFrame:
    year, month, day = trading_date.split("-")
    day_dir = universe_root / f"year={year}" / f"month={month}" / f"day={day}"
    csv_path = day_dir / "fno_universe.csv"
    parquet_path = day_dir / "fno_universe.parquet"
    if csv_path.exists():
        return pd.read_csv(csv_path)
    if parquet_path.exists():
        return pd.read_parquet(parquet_path)
    return pd.DataFrame()


def filter_snapshot_by_universe(option_chain: pd.DataFrame, universe_frame: pd.DataFrame) -> pd.DataFrame:
    if option_chain.empty or universe_frame.empty or "symbol" not in universe_frame.columns:
        return option_chain
    allowed = {str(symbol).upper().strip() for symbol in universe_frame["symbol"].dropna()}
    if not allowed:
        return option_chain
    filtered = option_chain.loc[option_chain["symbol"].astype(str).str.upper().isin(allowed)].copy()
    return filtered.reset_index(drop=True)


def _find_column(frame: pd.DataFrame, candidates: list[str]) -> str | None:
    lower_map = {column.lower(): column for column in frame.columns}
    for candidate in candidates:
        if candidate in lower_map:
            return lower_map[candidate]
    return None
