from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from gzip import decompress
from io import BytesIO
from pathlib import Path

import pandas as pd
import requests

from .storage import initialize_dataset_layout, partitioned_day_dir, write_frame


CONTRACT_URL_TEMPLATE = "https://nsearchives.nseindia.com/content/fo/NSE_FO_contract_{ddmmyyyy}.csv.gz"
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
    ),
    "Accept": "*/*",
    "Referer": "https://www.nseindia.com/static/products-services/equity-derivatives-individual-securities",
}


@dataclass
class LotSizeHistoryResult:
    files_saved: int
    rows_saved: int
    failures: int


class NSELotSizeHistoryClient:
    def __init__(self) -> None:
        self.session = requests.Session()
        self.session.trust_env = False
        self.session.headers.update(HEADERS)

    def fetch_contract_file(self, trading_day: date) -> pd.DataFrame:
        url = CONTRACT_URL_TEMPLATE.format(ddmmyyyy=trading_day.strftime("%d%m%Y"))
        response = self.session.get(url, timeout=90)
        response.raise_for_status()
        payload = decompress(response.content)
        return pd.read_csv(BytesIO(payload))


def normalize_contract_frame(frame: pd.DataFrame, trading_day: date) -> pd.DataFrame:
    lower_map = {column.lower(): column for column in frame.columns}
    symbol_col = _first_present(lower_map, ["symbol", "underlying", "underlying_symbol", "name"])
    lot_col = _first_present(lower_map, ["market_lot", "market lot", "lot_size", "lot size"])
    freeze_col = _first_present(lower_map, ["qty_freeze", "qty freeze", "quantity_freeze", "vol_frz_qty"])
    instrument_col = _first_present(lower_map, ["instrument", "instrument_type", "type", "segment"])
    if not symbol_col or not lot_col:
        return pd.DataFrame()

    normalized = pd.DataFrame()
    normalized["trading_date"] = trading_day.isoformat()
    normalized["symbol"] = frame[symbol_col].astype(str).str.upper().str.strip()
    normalized["lot_size"] = pd.to_numeric(frame[lot_col], errors="coerce")
    normalized["freeze_qty"] = pd.to_numeric(frame[freeze_col], errors="coerce").fillna(0.0) if freeze_col else 0.0
    normalized["instrument_type"] = frame[instrument_col].astype(str).str.upper().str.strip() if instrument_col else ""
    normalized = normalized.dropna(subset=["symbol", "lot_size"])
    return normalized[["trading_date", "symbol", "lot_size", "freeze_qty", "instrument_type"]].drop_duplicates()


def build_lot_size_history(
    output_root: Path,
    start_date: date,
    end_date: date,
    symbols: set[str] | None = None,
) -> LotSizeHistoryResult:
    layout = initialize_dataset_layout(output_root)
    root = layout["analytics"] / "lot_sizes"
    root.mkdir(parents=True, exist_ok=True)
    client = NSELotSizeHistoryClient()

    files_saved = 0
    rows_saved = 0
    failures = 0
    current = start_date
    while current <= end_date:
        try:
            raw = client.fetch_contract_file(current)
            normalized = normalize_contract_frame(raw, current)
            if symbols:
                normalized = normalized.loc[normalized["symbol"].isin({item.upper() for item in symbols})].copy()
            if not normalized.empty:
                day_dir = partitioned_day_dir(root, current.isoformat())
                write_frame(normalized, day_dir / "lot_sizes", "csv")
                files_saved += 1
                rows_saved += len(normalized)
        except Exception:
            failures += 1
        current += timedelta(days=1)
    return LotSizeHistoryResult(files_saved=files_saved, rows_saved=rows_saved, failures=failures)


def load_lot_sizes(lot_root: Path, trading_date: str) -> pd.DataFrame:
    root = resolve_lot_size_root(lot_root)
    year, month, day = trading_date.split("-")
    csv_path = root / f"year={year}" / f"month={month}" / f"day={day}" / "lot_sizes.csv"
    if csv_path.exists():
        return pd.read_csv(csv_path)
    return pd.DataFrame()


def resolve_lot_size_root(path: Path) -> Path:
    direct = path
    nested = path / "analytics" / "lot_sizes"
    if (direct / "year=2020").exists() or any(direct.glob("year=*")):
        return direct
    if nested.exists():
        return nested
    return direct


def lookup_lot_size(lot_sizes: pd.DataFrame, symbol: str, default: float = 1.0) -> float:
    if lot_sizes.empty:
        return float(default)
    matched = lot_sizes.loc[lot_sizes["symbol"].astype(str).str.upper() == str(symbol).upper()]
    if matched.empty:
        return float(default)
    values = pd.to_numeric(matched["lot_size"], errors="coerce").dropna()
    return float(values.iloc[-1]) if not values.empty else float(default)


def _first_present(lower_map: dict[str, str], candidates: list[str]) -> str | None:
    for candidate in candidates:
        if candidate in lower_map:
            return lower_map[candidate]
    return None
