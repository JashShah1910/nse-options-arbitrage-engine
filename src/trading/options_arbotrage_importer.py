from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
import re

import pandas as pd

from .lot_size_history import load_lot_sizes, lookup_lot_size
from .storage import initialize_dataset_layout, partitioned_day_dir, write_frame


OPTION_SYMBOL_RE = re.compile(r"^(?P<underlying>BANKNIFTY|NIFTY)(?P<day>\d{2})(?P<month>[A-Z]{3})(?P<year>\d{2})(?P<strike>\d+)(?P<option_type>CE|PE)$")


@dataclass
class OptionsArbotrageImportResult:
    days_written: int
    option_rows: int
    futures_rows: int
    spot_rows: int


class OptionsArbotrageImporter:
    def __init__(self, root_dir: Path, workers: int = 1) -> None:
        self.root_dir = root_dir
        self.workers = max(int(workers), 1)

    def import_dataset(
        self,
        output_dir: Path,
        storage_format: str = "csv",
        symbols: set[str] | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
        lot_size_dir: Path | None = None,
    ) -> OptionsArbotrageImportResult:
        layout = initialize_dataset_layout(output_dir)
        option_out = layout["normalized"] / "snapshots"
        futures_out = layout["analytics"] / "futures_intraday"
        spot_out = layout["analytics"] / "spot_intraday"
        manifests_out = layout["manifests"]
        option_out.mkdir(parents=True, exist_ok=True)
        futures_out.mkdir(parents=True, exist_ok=True)
        spot_out.mkdir(parents=True, exist_ok=True)

        spot_map = self._build_spot_map(symbols=symbols, start_date=start_date, end_date=end_date)
        futures_map = self._build_futures_map(symbols=symbols, start_date=start_date, end_date=end_date)

        option_rows = 0
        futures_rows = 0
        spot_rows = 0
        written_days: set[str] = set()
        manifest_rows: list[dict] = []

        option_paths = self._iter_option_files(symbols=symbols, start_date=start_date, end_date=end_date)
        if self.workers > 1 and option_paths:
            with ThreadPoolExecutor(max_workers=self.workers) as executor:
                option_results = list(
                    executor.map(
                        lambda path: self._normalize_option_file(
                            path=path,
                            spot_map=spot_map,
                            start_date=start_date,
                            end_date=end_date,
                            lot_size_dir=lot_size_dir,
                        ),
                        option_paths,
                    )
                )
        else:
            option_results = [
                self._normalize_option_file(
                    path=path,
                    spot_map=spot_map,
                    start_date=start_date,
                    end_date=end_date,
                    lot_size_dir=lot_size_dir,
                )
                for path in option_paths
            ]

        for option_result in option_results:
            if option_result is None:
                continue
            path, trading_date, normalized = option_result
            day_dir = partitioned_day_dir(option_out, trading_date)
            source_name = path.stem.replace(":", "-")
            write_frame(normalized, day_dir / source_name, storage_format)
            option_rows += len(normalized)
            written_days.add(trading_date)
            manifest_rows.append(
                {
                    "source_path": str(path),
                    "trading_date": trading_date,
                    "rows": len(normalized),
                    "dataset": "options",
                }
            )

        for symbol, by_date in futures_map.items():
            for trading_date, frame in by_date.items():
                day_dir = partitioned_day_dir(futures_out, trading_date)
                write_frame(frame, day_dir / f"{symbol.lower()}_futures", storage_format)
                futures_rows += len(frame)
                manifest_rows.append(
                    {
                        "source_path": frame["source_path"].iloc[0] if "source_path" in frame.columns else "",
                        "trading_date": trading_date,
                        "rows": len(frame),
                        "dataset": "futures",
                    }
                )

        for symbol, by_date in spot_map.items():
            for trading_date, frame in by_date.items():
                day_dir = partitioned_day_dir(spot_out, trading_date)
                write_frame(frame, day_dir / f"{symbol.lower()}_spot", storage_format)
                spot_rows += len(frame)
                manifest_rows.append(
                    {
                        "source_path": frame["source_path"].iloc[0] if "source_path" in frame.columns else "",
                        "trading_date": trading_date,
                        "rows": len(frame),
                        "dataset": "spot",
                    }
                )

        if manifest_rows:
            pd.DataFrame(manifest_rows).to_csv(manifests_out / "options_arbotrage_import_manifest.csv", index=False)

        return OptionsArbotrageImportResult(
            days_written=len(written_days),
            option_rows=option_rows,
            futures_rows=futures_rows,
            spot_rows=spot_rows,
        )

    def _normalize_option_file(
        self,
        path: Path,
        spot_map: dict[str, dict[str, pd.DataFrame]],
        start_date: str | None,
        end_date: str | None,
        lot_size_dir: Path | None,
    ) -> tuple[Path, str, pd.DataFrame] | None:
        frame = self._read_option_file(path)
        if frame.empty:
            return None
        trading_date = str(frame["timestamp"].iloc[0].date())
        if start_date and trading_date < start_date:
            return None
        if end_date and trading_date > end_date:
            return None
        lot_sizes = load_lot_sizes(lot_size_dir, trading_date) if lot_size_dir else pd.DataFrame()
        frame["underlying_price"] = frame.apply(
            lambda row: self._lookup_series_value(spot_map, row["symbol"], row["timestamp"], "close"),
            axis=1,
        )
        frame["lot_size"] = frame["symbol"].astype(str).apply(lambda value: lookup_lot_size(lot_sizes, value, 1.0))
        normalized = frame[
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
        ].copy()
        normalized["timestamp"] = pd.to_datetime(normalized["timestamp"], errors="coerce").dt.strftime("%Y-%m-%d %H:%M:%S")
        return path, trading_date, normalized

    def _iter_option_files(
        self,
        symbols: set[str] | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> list[Path]:
        paths: list[Path] = []
        for parent in ("banknifty_data", "nifty_data"):
            option_dir = self.root_dir / parent / ("banknifty_options" if "bank" in parent else "nifty_options")
            if not option_dir.exists():
                continue
            for candidate_dir in self._candidate_month_dirs(option_dir, start_date, end_date):
                if candidate_dir.exists():
                    paths.extend(sorted(candidate_dir.glob("*.csv")))
        if not symbols:
            return paths
        return [
            path for path in paths
            if any(symbol.lower() in str(path).lower() for symbol in symbols)
        ]

    def _build_spot_map(self, symbols: set[str] | None, start_date: str | None, end_date: str | None) -> dict[str, dict[str, pd.DataFrame]]:
        return self._build_time_series_map(kind="spot", symbols=symbols, start_date=start_date, end_date=end_date)

    def _build_futures_map(self, symbols: set[str] | None, start_date: str | None, end_date: str | None) -> dict[str, dict[str, pd.DataFrame]]:
        return self._build_time_series_map(kind="fut", symbols=symbols, start_date=start_date, end_date=end_date)

    def _build_time_series_map(
        self,
        kind: str,
        symbols: set[str] | None,
        start_date: str | None,
        end_date: str | None,
    ) -> dict[str, dict[str, pd.DataFrame]]:
        result: dict[str, dict[str, pd.DataFrame]] = {}
        folder_lookup = {
            ("banknifty_data", "spot"): "banknifty_spot",
            ("banknifty_data", "fut"): "banknifty_fut",
            ("nifty_data", "spot"): "nifty_spot",
            ("nifty_data", "fut"): "nifty_fut",
        }
        for parent in ("banknifty_data", "nifty_data"):
            symbol = "BANKNIFTY" if "bank" in parent else "NIFTY"
            if symbols and symbol not in symbols:
                continue
            source_dir = self.root_dir / parent / folder_lookup[(parent, kind)]
            if not source_dir.exists():
                continue
            for candidate_dir in self._candidate_month_dirs(source_dir, start_date, end_date):
                if not candidate_dir.exists():
                    continue
                paths = sorted(candidate_dir.glob("*.csv"))
                if self.workers > 1 and paths:
                    with ThreadPoolExecutor(max_workers=self.workers) as executor:
                        frames = list(
                            executor.map(
                                lambda path: self._read_time_series_file(
                                    path=path,
                                    symbol=symbol,
                                    start_date=start_date,
                                    end_date=end_date,
                                ),
                                paths,
                            )
                        )
                else:
                    frames = [
                        self._read_time_series_file(
                            path=path,
                            symbol=symbol,
                            start_date=start_date,
                            end_date=end_date,
                        )
                        for path in paths
                    ]
                for item in frames:
                    if item is None:
                        continue
                    trading_date, frame = item
                    result.setdefault(symbol, {})[trading_date] = frame.reset_index(drop=True)
        return result

    def _read_time_series_file(
        self,
        path: Path,
        symbol: str,
        start_date: str | None,
        end_date: str | None,
    ) -> tuple[str, pd.DataFrame] | None:
        trading_date = self._infer_date_from_filename(path)
        if start_date and trading_date and trading_date < start_date:
            return None
        if end_date and trading_date and trading_date > end_date:
            return None
        frame = pd.read_csv(path)
        if frame.empty or not {"date", "time", "close"}.issubset(frame.columns):
            return None
        frame["timestamp"] = pd.to_datetime(frame["date"].astype(str) + " " + frame["time"].astype(str), errors="coerce")
        frame["symbol"] = symbol
        frame = frame.assign(source_path=str(path))
        trading_date = str(frame["timestamp"].iloc[0].date())
        if start_date and trading_date < start_date:
            return None
        if end_date and trading_date > end_date:
            return None
        return trading_date, frame

    def _read_option_file(self, path: Path) -> pd.DataFrame:
        frame = pd.read_csv(path)
        if frame.empty or not {"date", "time", "symbol", "close", "oi", "volume"}.issubset(frame.columns):
            return pd.DataFrame()
        parsed = frame["symbol"].astype(str).apply(self._parse_option_symbol)
        mask = parsed.notna()
        if not mask.any():
            return pd.DataFrame()
        extracted = pd.DataFrame(parsed[mask].tolist(), index=frame.index[mask])
        working = frame.loc[mask].copy()
        working["timestamp"] = pd.to_datetime(working["date"].astype(str) + " " + working["time"].astype(str), errors="coerce")
        working["symbol"] = extracted["underlying"].values
        working["expiry"] = extracted["expiry"].values
        working["strike"] = extracted["strike"].astype(float).values
        working["option_type"] = extracted["option_type"].values
        working["contract_symbol"] = frame.loc[mask, "symbol"].astype(str).str.upper().values
        working["bid"] = pd.to_numeric(working["close"], errors="coerce")
        working["ask"] = pd.to_numeric(working["close"], errors="coerce")
        working["ltp"] = pd.to_numeric(working["close"], errors="coerce")
        working["iv"] = 0.0
        working["oi"] = pd.to_numeric(working["oi"], errors="coerce").fillna(0.0)
        working["volume"] = pd.to_numeric(working["volume"], errors="coerce").fillna(0.0)
        working = working.dropna(subset=["timestamp", "expiry", "strike"])
        return working.reset_index(drop=True)

    def _parse_option_symbol(self, value: str) -> dict | None:
        text = str(value).upper().strip()
        match = OPTION_SYMBOL_RE.match(text)
        if not match:
            return None
        parts = match.groupdict()
        expiry = pd.to_datetime(
            f"{parts['day']}-{parts['month']}-{parts['year']}",
            format="%d-%b-%y",
            errors="coerce",
        )
        if pd.isna(expiry):
            return None
        return {
            "underlying": parts["underlying"],
            "expiry": expiry.strftime("%Y-%m-%d"),
            "strike": float(parts["strike"]),
            "option_type": parts["option_type"],
        }

    def _lookup_series_value(
        self,
        series_map: dict[str, dict[str, pd.DataFrame]],
        symbol: str,
        timestamp: pd.Timestamp,
        value_column: str,
    ) -> float:
        by_date = series_map.get(str(symbol).upper(), {})
        trading_date = str(pd.to_datetime(timestamp, errors="coerce").date())
        series = by_date.get(trading_date)
        if series is None or series.empty or value_column not in series.columns:
            return 0.0
        matched = series.loc[series["timestamp"] == timestamp]
        if matched.empty:
            matched = series.loc[series["timestamp"] <= timestamp].tail(1)
        if matched.empty:
            return 0.0
        return float(pd.to_numeric(matched[value_column], errors="coerce").fillna(0.0).iloc[-1])

    def _infer_date_from_filename(self, path: Path) -> str | None:
        text = path.stem
        patterns = [
            r"(?P<dd>\d{2})_(?P<mm>\d{2})_(?P<yyyy>\d{4})",
            r"(?P<dd>\d{2})(?P<mm>\d{2})(?P<yyyy>\d{4})",
            r"(?P<yyyy>\d{4})-(?P<mm>\d{2})-(?P<dd>\d{2})",
        ]
        for pattern in patterns:
            match = re.search(pattern, text)
            if not match:
                continue
            parts = match.groupdict()
            try:
                parsed = pd.Timestamp(year=int(parts["yyyy"]), month=int(parts["mm"]), day=int(parts["dd"]))
            except Exception:
                continue
            return str(parsed.date())
        return None

    def _candidate_month_dirs(self, base_dir: Path, start_date: str | None, end_date: str | None) -> list[Path]:
        if not start_date and not end_date:
            return [path for path in base_dir.glob("*/*") if path.is_dir()]
        start = pd.to_datetime(start_date or end_date, errors="coerce")
        end = pd.to_datetime(end_date or start_date, errors="coerce")
        if pd.isna(start) or pd.isna(end):
            return [path for path in base_dir.glob("*/*") if path.is_dir()]
        if end < start:
            start, end = end, start
        dirs: list[Path] = []
        cursor = pd.Timestamp(year=start.year, month=start.month, day=1)
        end_month = pd.Timestamp(year=end.year, month=end.month, day=1)
        while cursor <= end_month:
            dirs.append(base_dir / str(cursor.year) / str(cursor.month))
            cursor = cursor + pd.offsets.MonthBegin(1)
        return dirs
