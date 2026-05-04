from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import pandas as pd

from .nse_historical_api import NSEHistoricalFOClient
from .reconciliation import _normalize_report_frame
from .universe import discover_snapshot_files


@dataclass
class ManifestBuildResult:
    rows: int
    source_files: int


def build_manifest_from_snapshot_file(
    source: Path,
    output_path: Path | None = None,
    symbols: set[str] | None = None,
    limit: int = 0,
    instrument_master: pd.DataFrame | None = None,
) -> ManifestBuildResult:
    frame = pd.read_csv(source)
    manifest = manifest_from_option_frame(frame, symbols=symbols, instrument_master=instrument_master)
    if limit:
        manifest = manifest.head(limit)
    if output_path is not None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        manifest.to_csv(output_path, index=False)
    return ManifestBuildResult(rows=len(manifest), source_files=1)


def build_manifest_from_snapshot_dir(
    source_dir: Path,
    output_path: Path | None = None,
    symbols: set[str] | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    limit: int = 0,
    instrument_master: pd.DataFrame | None = None,
) -> ManifestBuildResult:
    frames: list[pd.DataFrame] = []
    files = discover_snapshot_files(source_dir)
    for path in files:
        try:
            frame = pd.read_csv(path)
        except Exception:
            continue
        if frame.empty or "timestamp" not in frame.columns:
            continue
        trading_date = str(pd.to_datetime(frame["timestamp"].iloc[0], errors="coerce").date())
        if trading_date == "NaT":
            continue
        if start_date and trading_date < start_date:
            continue
        if end_date and trading_date > end_date:
            continue
        frames.append(frame)
    manifest = manifest_from_option_frame(
        pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(),
        symbols=symbols,
        instrument_master=instrument_master,
    )
    if limit:
        manifest = manifest.head(limit)
    if output_path is not None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        manifest.to_csv(output_path, index=False)
    return ManifestBuildResult(rows=len(manifest), source_files=len(frames))


def build_manifest_from_report_dir(
    report_dir: Path,
    output_path: Path | None = None,
    symbols: set[str] | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    limit: int = 0,
    instrument_master: pd.DataFrame | None = None,
) -> ManifestBuildResult:
    frames: list[pd.DataFrame] = []
    used_files = 0
    for path in sorted(report_dir.rglob("*.csv")):
        try:
            frame = pd.read_csv(path)
            normalized = _normalize_report_frame(frame)
        except Exception:
            continue
        if normalized.empty:
            continue
        trading_date = (
            str(normalized["trading_date"].iloc[0])
            if "trading_date" in normalized.columns and not normalized.empty
            else None
        )
        if start_date and trading_date and trading_date < start_date:
            continue
        if end_date and trading_date and trading_date > end_date:
            continue
        frames.append(normalized.rename(columns={"ltp": "ltp", "volume": "volume", "oi": "oi"}))
        used_files += 1
    manifest = manifest_from_option_frame(
        pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(),
        symbols=symbols,
        instrument_master=instrument_master,
    )
    if limit:
        manifest = manifest.head(limit)
    if output_path is not None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        manifest.to_csv(output_path, index=False)
    return ManifestBuildResult(rows=len(manifest), source_files=used_files)


def manifest_from_option_frame(
    frame: pd.DataFrame,
    symbols: set[str] | None = None,
    instrument_master: pd.DataFrame | None = None,
) -> pd.DataFrame:
    if frame.empty:
        return pd.DataFrame(columns=["instrument_type", "symbol", "year", "expiry_date", "option_type", "strike_price"])

    working = frame.copy()
    if "symbol" not in working.columns or "expiry" not in working.columns:
        return pd.DataFrame(columns=["instrument_type", "symbol", "year", "expiry_date", "option_type", "strike_price"])

    working["symbol"] = working["symbol"].astype(str).str.upper().str.strip()
    if symbols:
        working = working.loc[working["symbol"].isin({item.upper() for item in symbols})].copy()
    if working.empty:
        return pd.DataFrame(columns=["instrument_type", "symbol", "year", "expiry_date", "option_type", "strike_price"])

    working["expiry"] = pd.to_datetime(working["expiry"], errors="coerce").dt.strftime("%Y-%m-%d")
    working["strike"] = pd.to_numeric(working.get("strike", 0.0), errors="coerce")
    if "option_type" in working.columns:
        working["option_type"] = working["option_type"].astype(str).str.upper().str.strip()
    else:
        working["option_type"] = ""
    working = working.dropna(subset=["expiry", "strike"])
    manifest = working[["symbol", "expiry", "option_type", "strike"]].drop_duplicates().copy()
    manifest["instrument_type"] = manifest["symbol"].apply(
        lambda value: infer_option_instrument_type(value, instrument_master)
    )
    manifest["year"] = pd.to_datetime(manifest["expiry"], errors="coerce").dt.year
    manifest["expiry_date"] = pd.to_datetime(manifest["expiry"], errors="coerce").dt.strftime("%d-%b-%Y").str.upper()
    manifest = manifest.rename(columns={"strike": "strike_price"})
    manifest["strike_price"] = pd.to_numeric(manifest["strike_price"], errors="coerce")
    manifest = manifest.sort_values(["instrument_type", "symbol", "year", "expiry_date", "option_type", "strike_price"])
    return manifest[["instrument_type", "symbol", "year", "expiry_date", "option_type", "strike_price"]].reset_index(drop=True)


def infer_option_instrument_type(symbol: str, instrument_master: pd.DataFrame | None = None) -> str:
    target = str(symbol).upper().strip()
    if instrument_master is not None and not instrument_master.empty:
        frame = instrument_master.copy()
        cols = {column.lower(): column for column in frame.columns}
        symbol_col = cols.get("symbol")
        type_col = cols.get("instrument_type")
        if symbol_col and type_col:
            matched = frame.loc[
                frame[symbol_col].astype(str).str.upper().str.strip() == target
            ]
            opt_types = {
                str(value).upper().strip()
                for value in matched[type_col].dropna()
                if str(value).upper().strip() in {"OPTIDX", "OPTSTK"}
            }
            if "OPTIDX" in opt_types:
                return "OPTIDX"
            if "OPTSTK" in opt_types:
                return "OPTSTK"
    return "OPTIDX" if "NIFTY" in target else "OPTSTK"


def canonicalize_manifest_expiries(
    manifest: pd.DataFrame,
    client: NSEHistoricalFOClient,
) -> pd.DataFrame:
    if manifest.empty:
        return manifest
    normalized = manifest.copy()
    official_cache: dict[tuple[str, str, int], list[str]] = {}
    canonical_dates: list[str] = []
    canonical_years: list[int] = []

    for row in normalized.to_dict(orient="records"):
        instrument_type = str(row["instrument_type"]).upper()
        symbol = str(row["symbol"]).upper()
        year = int(row["year"])
        current = str(row["expiry_date"]).upper()
        cache_key = (instrument_type, symbol, year)
        if cache_key not in official_cache:
            try:
                official_cache[cache_key] = client.expiries(instrument_type, symbol, year)
            except Exception:
                official_cache[cache_key] = []
        official = official_cache[cache_key]
        chosen = choose_official_expiry(current, official)
        canonical_dates.append(chosen or current)
        canonical_years.append(datetime.strptime(chosen or current, "%d-%b-%Y").year)

    normalized["expiry_date"] = canonical_dates
    normalized["year"] = canonical_years
    normalized = normalized.drop_duplicates(
        subset=["instrument_type", "symbol", "year", "expiry_date", "option_type", "strike_price"]
    )
    return normalized.sort_values(
        ["instrument_type", "symbol", "year", "expiry_date", "option_type", "strike_price"]
    ).reset_index(drop=True)


def choose_official_expiry(target_expiry: str, official_expiries: list[str]) -> str | None:
    if not official_expiries:
        return None
    target_upper = str(target_expiry).upper()
    if target_upper in official_expiries:
        return target_upper

    try:
        target_dt = datetime.strptime(target_upper, "%d-%b-%Y").date()
    except ValueError:
        return official_expiries[0]

    parsed = []
    for value in official_expiries:
        try:
            parsed.append((datetime.strptime(value, "%d-%b-%Y").date(), value))
        except ValueError:
            continue
    if not parsed:
        return official_expiries[0]

    same_month = [item for item in parsed if item[0].year == target_dt.year and item[0].month == target_dt.month]
    candidates = same_month or parsed
    candidates.sort(key=lambda item: abs((item[0] - target_dt).days))
    return candidates[0][1]
