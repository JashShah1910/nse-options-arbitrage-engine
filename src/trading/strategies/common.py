from __future__ import annotations

import math

import pandas as pd


def option_mid(row: pd.Series) -> float:
    bid = float(row.get("bid", 0.0) or 0.0)
    ask = float(row.get("ask", 0.0) or 0.0)
    ltp = float(row.get("ltp", 0.0) or 0.0)
    if bid > 0 and ask > 0:
        return (bid + ask) / 2.0
    return ltp


def discount_factor(rate: float, days: float) -> float:
    return math.exp(-rate * max(days, 0.0) / 365.0)


def parse_days_to_expiry(expiry_series: pd.Series, as_of: str) -> pd.Series:
    expiry = pd.to_datetime(expiry_series, errors="coerce")
    now = pd.to_datetime(as_of, errors="coerce")
    return ((expiry - now).dt.total_seconds() / 86400.0).clip(lower=0.0)


def atm_rows(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty:
        return df
    rows = []
    for (_, _, _), group in df.groupby(["symbol", "expiry", "option_type"]):
        reference = float(group["underlying_price"].iloc[0])
        idx = (group["strike"] - reference).abs().idxmin()
        rows.append(df.loc[idx])
    return pd.DataFrame(rows)


def realized_vol(history: pd.DataFrame, symbol: str, window: int = 20) -> float | None:
    if history.empty:
        return None
    series = history.loc[history["symbol"] == symbol].copy()
    if len(series) < window + 1:
        return None
    series["close"] = pd.to_numeric(series["close"], errors="coerce")
    returns = series["close"].pct_change().dropna()
    if len(returns) < window:
        return None
    return float(returns.tail(window).std() * (252**0.5) * 100.0)
