from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd


@dataclass
class SymbolIntradayContext:
    symbol: str
    as_of: str
    minutes_from_open: float
    spot_ret_5m: float
    spot_ret_15m: float
    spot_ret_from_open: float
    spot_rv_15m: float
    spot_range_15m: float
    spot_rsi_14: float
    fut_ret_5m: float
    fut_ret_15m: float
    fut_basis_pct: float
    fut_oi_change_15m: float


class IntradayContextLoader:
    def __init__(self, data_root: Path) -> None:
        self.data_root = data_root
        self._cache: dict[tuple[str, str, str], pd.DataFrame] = {}

    def enrich_snapshot(self, snapshot: pd.DataFrame, as_of: str) -> pd.DataFrame:
        if snapshot.empty or "symbol" not in snapshot.columns:
            return snapshot
        as_of_ts = pd.to_datetime(as_of, errors="coerce")
        if pd.isna(as_of_ts):
            return snapshot
        trading_date = str(as_of_ts.date())
        context_rows = [self._build_symbol_context(str(symbol).upper(), trading_date, as_of_ts) for symbol in sorted(snapshot["symbol"].astype(str).str.upper().unique())]
        context_frame = pd.DataFrame([row.__dict__ for row in context_rows if row is not None])
        if context_frame.empty:
            return snapshot
        enriched = snapshot.copy()
        enriched["symbol"] = enriched["symbol"].astype(str).str.upper()
        return enriched.merge(context_frame, on="symbol", how="left")

    def _build_symbol_context(self, symbol: str, trading_date: str, as_of: pd.Timestamp) -> SymbolIntradayContext | None:
        spot = self._load_series("spot_intraday", symbol, trading_date)
        fut = self._load_series("futures_intraday", symbol, trading_date)
        if spot.empty:
            return None
        spot = self._slice_until(spot, as_of)
        fut = self._slice_until(fut, as_of)
        if spot.empty:
            return None
        minutes_from_open = float(max(0.0, (as_of - pd.to_datetime(f"{trading_date} 09:15")).total_seconds() / 60.0))
        spot_close = self._last_value(spot, "close")
        fut_close = self._last_value(fut, "close")
        fut_oi = self._last_value(fut, "oi")
        fut_oi_prev = self._lag_value(fut, "oi", minutes=15)
        return SymbolIntradayContext(
            symbol=symbol,
            as_of=str(as_of),
            minutes_from_open=minutes_from_open,
            spot_ret_5m=self._return_over_minutes(spot, "close", minutes=5),
            spot_ret_15m=self._return_over_minutes(spot, "close", minutes=15),
            spot_ret_from_open=self._return_from_open(spot, "close"),
            spot_rv_15m=self._realized_vol(spot, "close", minutes=15),
            spot_range_15m=self._range_over_minutes(spot, minutes=15),
            spot_rsi_14=self._rsi(spot, "close", periods=14),
            fut_ret_5m=self._return_over_minutes(fut, "close", minutes=5),
            fut_ret_15m=self._return_over_minutes(fut, "close", minutes=15),
            fut_basis_pct=((fut_close - spot_close) / spot_close) if spot_close else 0.0,
            fut_oi_change_15m=((fut_oi - fut_oi_prev) / abs(fut_oi_prev)) if fut_oi_prev else 0.0,
        )

    def _load_series(self, kind: str, symbol: str, trading_date: str) -> pd.DataFrame:
        key = (kind, symbol, trading_date)
        if key in self._cache:
            return self._cache[key]
        year, month, day = trading_date.split("-")
        filename = f"{symbol.lower()}_{'spot' if kind == 'spot_intraday' else 'futures'}.csv"
        patterns = [
            self.data_root / "analytics" / kind / f"year={year}" / f"month={month}" / f"day={day}" / filename,
            *self.data_root.glob(f"**/analytics/{kind}/year={year}/month={month}/day={day}/{filename}"),
        ]
        path = next((candidate for candidate in patterns if Path(candidate).exists()), None)
        if not path:
            self._cache[key] = pd.DataFrame()
            return self._cache[key]
        try:
            frame = pd.read_csv(path)
        except Exception:
            frame = pd.DataFrame()
        if not frame.empty and "timestamp" in frame.columns:
            frame["timestamp"] = pd.to_datetime(frame["timestamp"], errors="coerce")
            frame = frame.dropna(subset=["timestamp"]).sort_values("timestamp").reset_index(drop=True)
        self._cache[key] = frame
        return frame

    def _slice_until(self, frame: pd.DataFrame, as_of: pd.Timestamp) -> pd.DataFrame:
        if frame.empty or "timestamp" not in frame.columns:
            return pd.DataFrame()
        sliced = frame.loc[frame["timestamp"] <= as_of].copy()
        return sliced.reset_index(drop=True)

    def _last_value(self, frame: pd.DataFrame, column: str) -> float:
        if frame.empty or column not in frame.columns:
            return 0.0
        series = pd.to_numeric(frame[column], errors="coerce").dropna()
        return float(series.iloc[-1]) if not series.empty else 0.0

    def _lag_value(self, frame: pd.DataFrame, column: str, minutes: int) -> float:
        if frame.empty or column not in frame.columns or "timestamp" not in frame.columns:
            return 0.0
        cutoff = frame["timestamp"].iloc[-1] - pd.Timedelta(minutes=minutes)
        matched = frame.loc[frame["timestamp"] <= cutoff]
        if matched.empty:
            return 0.0
        series = pd.to_numeric(matched[column], errors="coerce").dropna()
        return float(series.iloc[-1]) if not series.empty else 0.0

    def _return_over_minutes(self, frame: pd.DataFrame, column: str, minutes: int) -> float:
        if frame.empty or column not in frame.columns or "timestamp" not in frame.columns:
            return 0.0
        current = self._last_value(frame, column)
        cutoff = frame["timestamp"].iloc[-1] - pd.Timedelta(minutes=minutes)
        matched = frame.loc[frame["timestamp"] <= cutoff]
        if matched.empty:
            return 0.0
        past = float(pd.to_numeric(matched[column], errors="coerce").dropna().iloc[-1])
        return ((current - past) / past) if past else 0.0

    def _return_from_open(self, frame: pd.DataFrame, column: str) -> float:
        if frame.empty or column not in frame.columns:
            return 0.0
        first = float(pd.to_numeric(frame[column], errors="coerce").dropna().iloc[0])
        last = self._last_value(frame, column)
        return ((last - first) / first) if first else 0.0

    def _realized_vol(self, frame: pd.DataFrame, column: str, minutes: int) -> float:
        if frame.empty or column not in frame.columns or "timestamp" not in frame.columns:
            return 0.0
        cutoff = frame["timestamp"].iloc[-1] - pd.Timedelta(minutes=minutes)
        window = frame.loc[frame["timestamp"] >= cutoff].copy()
        prices = pd.to_numeric(window[column], errors="coerce").dropna()
        if len(prices) < 2:
            return 0.0
        returns = np.log(prices / prices.shift(1)).dropna()
        return float(np.sqrt((returns ** 2).sum()))

    def _range_over_minutes(self, frame: pd.DataFrame, minutes: int) -> float:
        if frame.empty or "timestamp" not in frame.columns:
            return 0.0
        cutoff = frame["timestamp"].iloc[-1] - pd.Timedelta(minutes=minutes)
        window = frame.loc[frame["timestamp"] >= cutoff].copy()
        highs = pd.to_numeric(window.get("high"), errors="coerce").dropna()
        lows = pd.to_numeric(window.get("low"), errors="coerce").dropna()
        close = self._last_value(window, "close")
        if highs.empty or lows.empty or not close:
            return 0.0
        return float((highs.max() - lows.min()) / close)

    def _rsi(self, frame: pd.DataFrame, column: str, periods: int) -> float:
        if frame.empty or column not in frame.columns:
            return 50.0
        prices = pd.to_numeric(frame[column], errors="coerce").dropna()
        if len(prices) < periods + 1:
            return 50.0
        delta = prices.diff().dropna()
        gains = delta.clip(lower=0.0).tail(periods)
        losses = (-delta.clip(upper=0.0)).tail(periods)
        avg_gain = gains.mean()
        avg_loss = losses.mean()
        if avg_loss == 0:
            return 100.0 if avg_gain > 0 else 50.0
        rs = avg_gain / avg_loss
        return float(100.0 - (100.0 / (1.0 + rs)))
