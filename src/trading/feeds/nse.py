from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pandas as pd
import requests

from ..config import FeedSettings
from ..enrichments import load_enrichments
from ..models import MarketSnapshot
from ..universe import load_symbol_universe
from .base import MarketDataFeed
from .support import load_latest_daily_basis


class NSEOptionChainFeed(MarketDataFeed):
    OPTION_CHAIN_URL = "https://www.nseindia.com/option-chain"
    INDEX_ENDPOINT = "https://www.nseindia.com/api/option-chain-indices"
    EQUITY_ENDPOINT = "https://www.nseindia.com/api/option-chain-equities"
    OPTION_CHAIN_COLUMNS = [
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

    def __init__(self, settings: FeedSettings) -> None:
        self.settings = settings
        self.indices, self.equities = load_symbol_universe(settings)
        self.session = requests.Session()
        self.session.trust_env = False
        self.session.headers.update(
            {
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
                ),
                "Accept": "application/json,text/html,application/xhtml+xml",
                "Accept-Language": "en-US,en;q=0.9",
                "Referer": self.OPTION_CHAIN_URL,
            }
        )

    def fetch(self, data_path: Path | None = None) -> MarketSnapshot:
        if data_path:
            df = pd.read_csv(data_path)
            as_of = str(df["timestamp"].iloc[0])
            rates, corporate_actions = load_enrichments(Path(self.settings.enrichment_dir), as_of)
            return MarketSnapshot(
                as_of=as_of,
                option_chain=df,
                futures=load_latest_daily_basis(self.settings),
                history=self._load_history(),
                rates=rates,
                corporate_actions=corporate_actions,
            )

        self._warmup()
        frames: list[pd.DataFrame] = []
        errors: list[str] = []
        for symbol in self.indices:
            try:
                frames.append(self._fetch_symbol(symbol=symbol, equity=False))
            except Exception as exc:
                errors.append(f"{symbol}: {exc}")
        for symbol in self.equities:
            try:
                frames.append(self._fetch_symbol(symbol=symbol, equity=True))
            except Exception as exc:
                errors.append(f"{symbol}: {exc}")

        non_empty_frames = [frame for frame in frames if not frame.empty]
        option_chain = (
            pd.concat(non_empty_frames, ignore_index=True)
            if non_empty_frames
            else pd.DataFrame(columns=self.OPTION_CHAIN_COLUMNS)
        )

        if option_chain.empty:
            fallback = self._load_fallback_snapshot()
            if fallback is not None:
                return fallback
            details = "; ".join(errors) if errors else "NSE returned empty option-chain payloads."
            raise RuntimeError(
                "No usable NSE option-chain data was fetched and no fallback snapshot was available. "
                "This can happen due to throttling, cookie changes, holidays, blocked symbols, or a broken proxy setup. "
                f"Details: {details}"
            )

        self._persist_snapshot(option_chain)
        history = self._append_history(option_chain)
        futures = load_latest_daily_basis(self.settings)
        as_of = str(option_chain["timestamp"].max()) if not option_chain.empty else datetime.utcnow().isoformat()
        rates, corporate_actions = load_enrichments(Path(self.settings.enrichment_dir), as_of)
        return MarketSnapshot(
            as_of=as_of,
            option_chain=option_chain,
            futures=futures,
            history=history,
            rates=rates,
            corporate_actions=corporate_actions,
        )

    def _warmup(self) -> None:
        response = self.session.get(self.OPTION_CHAIN_URL, timeout=self.settings.request_timeout_seconds)
        response.raise_for_status()

    def _fetch_symbol(self, symbol: str, equity: bool) -> pd.DataFrame:
        endpoint = self.EQUITY_ENDPOINT if equity else self.INDEX_ENDPOINT
        response = self.session.get(
            endpoint,
            params={"symbol": symbol},
            timeout=self.settings.request_timeout_seconds,
        )
        response.raise_for_status()
        payload = response.json()

        rows: list[dict] = []
        timestamp = payload.get("records", {}).get("timestamp") or datetime.utcnow().isoformat()
        underlying_value = payload.get("records", {}).get("underlyingValue")
        data = payload.get("records", {}).get("data", [])
        if not isinstance(data, list):
            return pd.DataFrame(columns=self.OPTION_CHAIN_COLUMNS)
        for item in data:
            for option_type in ("CE", "PE"):
                leg = item.get(option_type)
                if not leg:
                    continue
                rows.append(
                    {
                        "timestamp": timestamp,
                        "symbol": symbol,
                        "expiry": item.get("expiryDate"),
                        "strike": float(item.get("strikePrice", 0.0)),
                        "option_type": option_type,
                        "contract_symbol": leg.get("identifier") or leg.get("underlying"),
                        "bid": float(leg.get("bidprice", 0.0) or 0.0),
                        "ask": float(leg.get("askPrice", 0.0) or 0.0),
                        "ltp": float(leg.get("lastPrice", 0.0) or 0.0),
                        "iv": float(leg.get("impliedVolatility", 0.0) or 0.0),
                        "oi": float(leg.get("openInterest", 0.0) or 0.0),
                        "volume": float(leg.get("totalTradedVolume", 0.0) or 0.0),
                        "underlying_price": float(underlying_value or 0.0),
                        "lot_size": 1,
                    }
                )

        if not rows:
            return pd.DataFrame(columns=self.OPTION_CHAIN_COLUMNS)
        return pd.DataFrame(rows, columns=self.OPTION_CHAIN_COLUMNS)

    def _persist_snapshot(self, df: pd.DataFrame) -> None:
        if df.empty:
            return
        output_dir = Path(self.settings.persistence_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        filename = datetime.utcnow().strftime("option_chain_%Y%m%d_%H%M%S.csv")
        df.to_csv(output_dir / filename, index=False)

    def _append_history(self, df: pd.DataFrame) -> pd.DataFrame:
        history_path = Path(self.settings.history_path)
        history_path.parent.mkdir(parents=True, exist_ok=True)
        if df.empty or not {"timestamp", "symbol", "underlying_price"}.issubset(df.columns):
            return self._load_history()
        series = (
            df[["timestamp", "symbol", "underlying_price"]]
            .dropna()
            .drop_duplicates()
            .rename(columns={"underlying_price": "close"})
        )
        existing = self._load_history()
        combined = pd.concat([existing, series], ignore_index=True).drop_duplicates(
            subset=["timestamp", "symbol"], keep="last"
        )
        combined.to_csv(history_path, index=False)
        return combined

    def _load_history(self) -> pd.DataFrame:
        history_path = Path(self.settings.history_path)
        if history_path.exists():
            return pd.read_csv(history_path)
        return pd.DataFrame(columns=["timestamp", "symbol", "close"])

    def _load_fallback_snapshot(self) -> MarketSnapshot | None:
        candidates: list[Path] = []

        runtime_dir = Path(self.settings.persistence_dir)
        if runtime_dir.exists():
            candidates.extend(sorted(runtime_dir.glob("option_chain_*.csv"), reverse=True))

        csv_fallback = Path(self.settings.csv_path)
        if csv_fallback.exists():
            candidates.append(csv_fallback)

        for path in candidates:
            try:
                df = pd.read_csv(path)
                if df.empty or not {"timestamp", "symbol"}.issubset(df.columns):
                    continue
                as_of = str(df["timestamp"].iloc[0])
                rates, corporate_actions = load_enrichments(Path(self.settings.enrichment_dir), as_of)
                return MarketSnapshot(
                    as_of=as_of,
                    option_chain=df,
                    futures=load_latest_daily_basis(self.settings),
                    history=self._load_history(),
                    rates=rates,
                    corporate_actions=corporate_actions,
                )
            except Exception:
                continue
        return None
