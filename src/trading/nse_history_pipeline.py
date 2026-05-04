from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd

from .nse_historical_api import ContractQuery, NSEHistoricalFOClient
from .storage import partitioned_day_dir, write_frame


@dataclass
class HistoryDownloadResult:
    raw_files: int
    normalized_files: int


def date_chunks(start_date: date, end_date: date, max_days: int = 90) -> list[tuple[date, date]]:
    chunks = []
    cursor = start_date
    while cursor <= end_date:
        chunk_end = min(end_date, cursor + timedelta(days=max_days - 1))
        chunks.append((cursor, chunk_end))
        cursor = chunk_end + timedelta(days=1)
    return chunks


def relevant_expiries(client: NSEHistoricalFOClient, instrument_type: str, symbol: str, start_date: date, end_date: date) -> list[tuple[int, str]]:
    expiries: list[tuple[datetime, int, str]] = []
    for year in range(start_date.year, end_date.year + 2):
        try:
            values = client.expiries(instrument_type, symbol, year)
        except Exception:
            continue
        for expiry in values:
            expiry_dt = datetime.strptime(expiry, "%d-%b-%Y").date()
            if expiry_dt >= start_date and expiry_dt <= end_date + timedelta(days=120):
                expiries.append((datetime.combine(expiry_dt, datetime.min.time()), year, expiry))
    expiries.sort(key=lambda item: item[0])
    return [(year, expiry) for _, year, expiry in expiries]


def normalize_option_history(raw: pd.DataFrame) -> pd.DataFrame:
    if raw.empty:
        return pd.DataFrame()
    frame = raw.copy()
    frame["timestamp"] = pd.to_datetime(frame["FH_TIMESTAMP"], errors="coerce").dt.strftime("%Y-%m-%d 00:00:00")
    frame["symbol"] = frame["FH_SYMBOL"].astype(str).str.upper()
    frame["expiry"] = pd.to_datetime(frame["FH_EXPIRY_DT"], errors="coerce").dt.strftime("%Y-%m-%d")
    frame["strike"] = pd.to_numeric(frame["FH_STRIKE_PRICE"], errors="coerce")
    frame["option_type"] = frame["FH_OPTION_TYPE"].astype(str).str.upper()
    frame["contract_symbol"] = (
        frame["symbol"]
        + "_"
        + frame["expiry"].astype(str)
        + "_"
        + frame["strike"].fillna(0).astype(int).astype(str)
        + "_"
        + frame["option_type"]
    )
    frame["bid"] = pd.to_numeric(frame["FH_CLOSING_PRICE"], errors="coerce")
    frame["ask"] = pd.to_numeric(frame["FH_CLOSING_PRICE"], errors="coerce")
    frame["ltp"] = pd.to_numeric(frame["FH_CLOSING_PRICE"], errors="coerce")
    frame["iv"] = 0.0
    frame["oi"] = pd.to_numeric(frame["FH_OPEN_INT"], errors="coerce")
    frame["volume"] = pd.to_numeric(frame["FH_TOT_TRADED_QTY"], errors="coerce")
    frame["underlying_price"] = pd.to_numeric(frame["FH_UNDERLYING_VALUE"], errors="coerce")
    frame["lot_size"] = pd.to_numeric(frame["FH_MARKET_LOT"], errors="coerce")
    return frame[
        [
            "timestamp",
            "symbol",
            "expiry",
            "strike",
            "option_type",
            "contract_symbol",
            "bid",
            "ask",
            "ltp",
            "iv",
            "oi",
            "volume",
            "underlying_price",
            "lot_size",
        ]
    ].dropna(subset=["timestamp", "expiry", "strike"])


def save_normalized_snapshots(frame: pd.DataFrame, output_dir: Path, storage_format: str = "csv") -> int:
    if frame.empty:
        return 0
    output_dir.mkdir(parents=True, exist_ok=True)
    count = 0
    for trading_date, group in frame.groupby(frame["timestamp"].str.slice(0, 10)):
        day_dir = partitioned_day_dir(output_dir, trading_date)
        base_path = day_dir / "options_snapshot"
        existing_frames = []
        csv_path = base_path.with_suffix(".csv")
        parquet_path = base_path.with_suffix(".parquet")
        if csv_path.exists():
            existing_frames.append(pd.read_csv(csv_path))
        elif parquet_path.exists():
            existing_frames.append(pd.read_parquet(parquet_path))
        combined = pd.concat([*existing_frames, group], ignore_index=True).drop_duplicates(
            subset=["timestamp", "symbol", "expiry", "strike", "option_type", "contract_symbol"],
            keep="last",
        )
        write_frame(combined, base_path, storage_format)
        count += 1
    return count


def download_futures_history(
    client: NSEHistoricalFOClient,
    instrument_master: pd.DataFrame,
    start_date: date,
    end_date: date,
    raw_output_dir: Path,
    storage_format: str = "csv",
    symbol_limit: int = 0,
) -> int:
    raw_output_dir.mkdir(parents=True, exist_ok=True)
    futures_master = instrument_master.loc[instrument_master["INSTRUMENT_TYPE"].isin(["FUTIDX", "FUTSTK"])].copy()
    if "ACTIVE_FNO" in futures_master.columns:
        futures_master = futures_master.loc[futures_master["ACTIVE_FNO"] == True]
    futures_master = futures_master.drop_duplicates(subset=["SYMBOL", "INSTRUMENT_TYPE"])
    if symbol_limit:
        futures_master = futures_master.head(symbol_limit)

    raw_files = 0
    for row in futures_master.to_dict(orient="records"):
        symbol = str(row["SYMBOL"]).upper()
        instrument_type = str(row["INSTRUMENT_TYPE"]).upper()
        for year, expiry in relevant_expiries(client, instrument_type, symbol, start_date, end_date):
            query = ContractQuery(instrument_type=instrument_type, symbol=symbol, year=year, expiry_date=expiry)
            chunks = date_chunks(start_date, end_date)
            parts = []
            for chunk_start, chunk_end in chunks:
                frame = client.contract_history(query, chunk_start, chunk_end)
                if not frame.empty:
                    parts.append(frame)
            if not parts:
                continue
            history = pd.concat(parts, ignore_index=True).drop_duplicates()
            expiry_year = str(datetime.strptime(expiry, "%d-%b-%Y").year)
            target_dir = raw_output_dir / instrument_type.lower() / f"symbol={symbol}" / f"year={expiry_year}"
            target_dir.mkdir(parents=True, exist_ok=True)
            base_path = target_dir / f"{instrument_type}_{symbol}_{expiry}".replace(":", "-")
            write_frame(history, base_path, storage_format)
            raw_files += 1
    return raw_files


def download_option_history_from_manifest(
    client: NSEHistoricalFOClient,
    manifest: pd.DataFrame,
    start_date: date,
    end_date: date,
    raw_output_dir: Path,
    normalized_output_dir: Path,
    storage_format: str = "csv",
) -> HistoryDownloadResult:
    raw_output_dir.mkdir(parents=True, exist_ok=True)
    all_normalized = []
    raw_files = 0

    for row in manifest.to_dict(orient="records"):
        query = ContractQuery(
            instrument_type=str(row["instrument_type"]).upper(),
            symbol=str(row["symbol"]).upper(),
            year=int(row["year"]),
            expiry_date=str(row["expiry_date"]).upper(),
            option_type=str(row["option_type"]).upper(),
            strike_price=float(row["strike_price"]),
        )
        parts = []
        for chunk_start, chunk_end in date_chunks(start_date, end_date):
            frame = client.contract_history(query, chunk_start, chunk_end)
            if not frame.empty:
                parts.append(frame)
        if not parts:
            continue
        raw = pd.concat(parts, ignore_index=True).drop_duplicates()
        target_dir = (
            raw_output_dir
            / query.instrument_type.lower()
            / f"symbol={query.symbol}"
            / f"expiry={query.expiry_date.upper()}"
        )
        target_dir.mkdir(parents=True, exist_ok=True)
        base_path = target_dir / (
            f"{query.instrument_type}_{query.symbol}_{query.expiry_date}_{query.option_type}_{int(query.strike_price)}"
        ).replace(":", "-")
        write_frame(raw, base_path, storage_format)
        raw_files += 1
        normalized = normalize_option_history(raw)
        if not normalized.empty:
            all_normalized.append(normalized)

    normalized_files = 0
    if all_normalized:
        normalized_files = save_normalized_snapshots(
            pd.concat(all_normalized, ignore_index=True),
            normalized_output_dir,
            storage_format=storage_format,
        )
    return HistoryDownloadResult(raw_files=raw_files, normalized_files=normalized_files)
