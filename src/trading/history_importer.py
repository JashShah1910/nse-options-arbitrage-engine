from __future__ import annotations

from dataclasses import dataclass
from io import BytesIO, StringIO
from pathlib import Path
import re
import zipfile

import pandas as pd

from .storage import initialize_dataset_layout, partitioned_day_dir, write_frame


REQUIRED_COLUMNS = {
    "timestamp": ["timestamp", "date", "datetime", "trade_date", "trading_date"],
    "symbol": ["symbol", "underlying", "underlying_symbol", "name", "ticker"],
    "expiry": ["expiry", "expirydate", "expiry_date"],
    "strike": ["strike", "strikeprice", "strike_price"],
    "option_type": ["option_type", "optiontype", "type", "cp_type"],
    "contract_symbol": ["contract_symbol", "tradingsymbol", "identifier", "symbol_code", "contract"],
    "bid": ["bid", "bidprice", "best_bid", "bid_price"],
    "ask": ["ask", "askprice", "best_ask", "ask_price"],
    "ltp": ["ltp", "lastprice", "last_price", "close", "price", "settle_price"],
    "iv": ["iv", "impliedvolatility", "implied_volatility"],
    "oi": ["oi", "openinterest", "open_interest"],
    "volume": ["volume", "totaltradedvolume", "contracts", "traded_qty"],
    "underlying_price": ["underlying_price", "spot", "spot_price", "underlyingvalue", "underlying_value"],
    "lot_size": ["lot_size", "lotsize"],
}


@dataclass
class ImportResult:
    source_path: str
    output_paths: list[str]
    rows: int
    trading_date: str


class NSEHistoryImporter:
    def discover_files(self, input_dir: Path, excluded_roots: list[Path] | None = None) -> list[Path]:
        candidates = []
        excluded_roots = [root.resolve() for root in (excluded_roots or [])]
        for pattern in ("*.csv", "*.zip", "*.txt"):
            for candidate in input_dir.rglob(pattern):
                resolved = candidate.resolve()
                if any(root == resolved or root in resolved.parents for root in excluded_roots):
                    continue
                candidates.append(candidate)
        return sorted(candidates)

    def import_directory(self, input_dir: Path, output_dir: Path, storage_format: str = "csv") -> list[ImportResult]:
        layout = initialize_dataset_layout(output_dir)
        results: list[ImportResult] = []
        for path in self.discover_files(input_dir, excluded_roots=[output_dir]):
            try:
                frame = self.read_frame(path)
                normalized = self.normalize_frame(frame, source_path=path)
                if normalized.empty:
                    continue
                trading_date = str(pd.to_datetime(normalized["timestamp"].iloc[0]).date())
                day_dir = partitioned_day_dir(layout["normalized_snapshots"], trading_date)
                output_name = path.stem.replace(":", "-")
                output_paths = write_frame(normalized, day_dir / output_name, storage_format)
                results.append(
                    ImportResult(
                        source_path=str(path),
                        output_paths=[str(item) for item in output_paths],
                        rows=len(normalized),
                        trading_date=trading_date,
                    )
                )
            except Exception:
                continue
        return results

    def read_frame(self, path: Path) -> pd.DataFrame:
        if path.suffix.lower() == ".zip":
            return self._read_zip(path)
        if path.suffix.lower() == ".txt":
            return pd.read_csv(path)
        return pd.read_csv(path)

    def normalize_frame(self, frame: pd.DataFrame, source_path: Path | None = None) -> pd.DataFrame:
        mapping = {}
        lowered = {column.lower(): column for column in frame.columns}
        for target, aliases in REQUIRED_COLUMNS.items():
            for alias in aliases:
                if alias in lowered:
                    mapping[target] = lowered[alias]
                    break

        required_minimum = {"symbol", "expiry", "strike", "option_type", "contract_symbol", "ltp"}
        if not required_minimum.issubset(mapping):
            return pd.DataFrame()

        normalized = pd.DataFrame()
        for target, source in mapping.items():
            normalized[target] = frame[source]

        if "timestamp" not in normalized:
            trading_date = self._infer_date_from_path(source_path) if source_path else None
            normalized["timestamp"] = trading_date or pd.Timestamp.utcnow().strftime("%Y-%m-%d")

        defaults = {
            "bid": normalized.get("ltp", 0.0),
            "ask": normalized.get("ltp", 0.0),
            "iv": 0.0,
            "oi": 0.0,
            "volume": 0.0,
            "underlying_price": 0.0,
            "lot_size": 1,
        }
        for column, value in defaults.items():
            if column not in normalized:
                normalized[column] = value

        normalized["timestamp"] = pd.to_datetime(normalized["timestamp"], errors="coerce")
        if normalized["timestamp"].isna().all():
            trading_date = self._infer_date_from_path(source_path) if source_path else None
            normalized["timestamp"] = pd.to_datetime(trading_date, errors="coerce")

        normalized["symbol"] = normalized["symbol"].astype(str).str.upper().str.strip()
        normalized["option_type"] = (
            normalized["option_type"]
            .astype(str)
            .str.upper()
            .str.replace("CALL", "CE")
            .str.replace("PUT", "PE")
            .str.strip()
        )
        normalized["contract_symbol"] = normalized["contract_symbol"].astype(str).str.upper().str.strip()
        normalized["expiry"] = pd.to_datetime(normalized["expiry"], errors="coerce").dt.strftime("%Y-%m-%d")
        normalized["strike"] = pd.to_numeric(normalized["strike"], errors="coerce")
        for column in ["bid", "ask", "ltp", "iv", "oi", "volume", "underlying_price", "lot_size"]:
            normalized[column] = pd.to_numeric(normalized[column], errors="coerce").fillna(0.0)
        normalized = normalized.dropna(subset=["timestamp", "expiry", "strike"])
        normalized["timestamp"] = normalized["timestamp"].dt.strftime("%Y-%m-%d %H:%M:%S")
        normalized = normalized[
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
        ]
        return normalized.reset_index(drop=True)

    def _read_zip(self, path: Path) -> pd.DataFrame:
        with zipfile.ZipFile(path) as archive:
            for member in archive.namelist():
                if member.lower().endswith(".csv"):
                    with archive.open(member) as handle:
                        return pd.read_csv(BytesIO(handle.read()))
                if member.lower().endswith(".txt"):
                    with archive.open(member) as handle:
                        return pd.read_csv(StringIO(handle.read().decode("utf-8", errors="ignore")))
        raise ValueError(f"No CSV or TXT found inside {path}")

    def _infer_date_from_path(self, path: Path | None) -> str | None:
        if path is None:
            return None
        patterns = [
            r"(?P<ymd>\d{4}\d{2}\d{2})",
            r"(?P<dmy>\d{2}\d{2}\d{4})",
            r"(?P<dash>\d{2}-\d{2}-\d{4})",
        ]
        text = path.stem
        for pattern in patterns:
            match = re.search(pattern, text)
            if not match:
                continue
            value = next(group for group in match.groupdict().values() if group)
            parsed = pd.to_datetime(value, errors="coerce", dayfirst=True)
            if pd.notna(parsed):
                return str(parsed.date())
        return None
