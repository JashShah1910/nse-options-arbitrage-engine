from __future__ import annotations

from collections import defaultdict

import pandas as pd

from .models import Signal


def filter_and_rank_signals(
    snapshot: pd.DataFrame,
    signals: list[Signal],
    settings,
) -> list[Signal]:
    if not signals:
        return []

    selection = settings.strategies.get("selection", {})
    min_leg_oi = float(selection.get("min_leg_oi", 0.0))
    min_leg_volume = float(selection.get("min_leg_volume", 0.0))
    max_avg_spread_pct = float(selection.get("max_avg_spread_pct", 1.0))
    max_moneyness_pct = float(selection.get("max_moneyness_pct", 1.0))
    max_spot_rv_15m = float(selection.get("max_spot_rv_15m", 0.0))
    max_abs_spot_ret_15m = float(selection.get("max_abs_spot_ret_15m", 0.0))
    min_minutes_from_open = float(selection.get("min_minutes_from_open", 0.0))
    max_per_symbol = int(selection.get("max_signals_per_symbol", 0))
    max_per_strategy = int(selection.get("max_signals_per_strategy", 0))
    max_total = int(selection.get("max_total_signals", 0))

    snapshot_map = _build_contract_map(snapshot)
    ranked: list[tuple[float, Signal]] = []
    for signal in signals:
        metrics = _signal_metrics(signal, snapshot_map)
        if metrics is None:
            continue
        if min_leg_oi and metrics["min_oi"] < min_leg_oi:
            continue
        if min_leg_volume and metrics["min_volume"] < min_leg_volume:
            continue
        if max_avg_spread_pct and metrics["avg_spread_pct"] > max_avg_spread_pct:
            continue
        if max_moneyness_pct and metrics["moneyness_pct"] > max_moneyness_pct:
            continue
        if max_spot_rv_15m and metrics["spot_rv_15m"] > max_spot_rv_15m:
            continue
        if max_abs_spot_ret_15m and abs(metrics["spot_ret_15m"]) > max_abs_spot_ret_15m:
            continue
        if min_minutes_from_open and metrics["minutes_from_open"] < min_minutes_from_open:
            continue
        signal.features = {**signal.features, **metrics}
        rank_score = (
            float(signal.edge_rupees)
            * max(float(signal.ml_score), 0.01)
            / max(0.01, 1.0 + float(metrics["avg_spread_pct"]) * 100.0)
        )
        ranked.append((rank_score, signal))

    ranked.sort(key=lambda item: item[0], reverse=True)
    selected: list[Signal] = []
    by_symbol: dict[str, int] = defaultdict(int)
    by_strategy: dict[str, int] = defaultdict(int)
    for _, signal in ranked:
        if max_per_symbol and by_symbol[signal.symbol] >= max_per_symbol:
            continue
        if max_per_strategy and by_strategy[signal.strategy] >= max_per_strategy:
            continue
        selected.append(signal)
        by_symbol[signal.symbol] += 1
        by_strategy[signal.strategy] += 1
        if max_total and len(selected) >= max_total:
            break
    return selected


def _build_contract_map(snapshot: pd.DataFrame) -> dict[str, dict]:
    if snapshot.empty or "contract_symbol" not in snapshot.columns:
        return {}
    latest = (
        snapshot.assign(contract_symbol=snapshot["contract_symbol"].astype(str).str.upper())
        .sort_values("timestamp")
        .drop_duplicates(subset=["contract_symbol"], keep="last")
    )
    return {str(row["contract_symbol"]).upper(): row for _, row in latest.iterrows()}


def _signal_metrics(signal: Signal, snapshot_map: dict[str, dict]) -> dict[str, float] | None:
    spreads: list[float] = []
    volumes: list[float] = []
    ois: list[float] = []
    moneyness: list[float] = []
    underlying_values: list[float] = []
    leg_count = 0
    for leg in signal.legs:
        contract_symbol = str(leg.get("symbol", "")).upper()
        row = snapshot_map.get(contract_symbol)
        if row is None:
            return None
        bid = _to_float(row.get("bid", row.get("ltp", 0.0)))
        ask = _to_float(row.get("ask", row.get("ltp", bid)))
        mid = _to_float(row.get("ltp", (bid + ask) / 2.0))
        spread_pct = (max(ask - bid, 0.0) / mid) if mid > 0 else 0.0
        underlying_price = _to_float(row.get("underlying_price", 0.0))
        strike = _to_float(row.get("strike", signal.strike or 0.0))
        spreads.append(spread_pct)
        volumes.append(_to_float(row.get("volume", 0.0)))
        ois.append(_to_float(row.get("oi", 0.0)))
        if underlying_price > 0 and strike > 0:
            moneyness.append(abs(strike - underlying_price) / underlying_price)
        underlying_values.append(underlying_price)
        leg_count += 1
    if leg_count == 0:
        return None
    return {
        "avg_spread_pct": float(sum(spreads) / len(spreads)) if spreads else 0.0,
        "min_volume": float(min(volumes)) if volumes else 0.0,
        "min_oi": float(min(ois)) if ois else 0.0,
        "moneyness_pct": float(sum(moneyness) / len(moneyness)) if moneyness else 0.0,
        "underlying_price_mean": float(sum(underlying_values) / len(underlying_values)) if underlying_values else 0.0,
        "leg_count": float(leg_count),
        "minutes_from_open": _row_metric(snapshot_map, signal, "minutes_from_open"),
        "spot_ret_5m": _row_metric(snapshot_map, signal, "spot_ret_5m"),
        "spot_ret_15m": _row_metric(snapshot_map, signal, "spot_ret_15m"),
        "spot_ret_from_open": _row_metric(snapshot_map, signal, "spot_ret_from_open"),
        "spot_rv_15m": _row_metric(snapshot_map, signal, "spot_rv_15m"),
        "spot_range_15m": _row_metric(snapshot_map, signal, "spot_range_15m"),
        "spot_rsi_14": _row_metric(snapshot_map, signal, "spot_rsi_14"),
        "fut_ret_5m": _row_metric(snapshot_map, signal, "fut_ret_5m"),
        "fut_ret_15m": _row_metric(snapshot_map, signal, "fut_ret_15m"),
        "fut_basis_pct": _row_metric(snapshot_map, signal, "fut_basis_pct"),
        "fut_oi_change_15m": _row_metric(snapshot_map, signal, "fut_oi_change_15m"),
    }


def _to_float(value) -> float:
    try:
        return float(value)
    except Exception:
        return 0.0


def _row_metric(snapshot_map: dict[str, dict], signal: Signal, column: str) -> float:
    for leg in signal.legs:
        row = snapshot_map.get(str(leg.get("symbol", "")).upper())
        if row is not None and column in row:
            return _to_float(row.get(column, 0.0))
    return 0.0
