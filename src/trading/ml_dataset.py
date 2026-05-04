from __future__ import annotations

from pathlib import Path

import pandas as pd

from .config import Settings
from .enrichments import load_enrichments
from .models import MarketSnapshot, Signal
from .signal_selection import filter_and_rank_signals
from .strategies.registry import build_strategies
from .universe import discover_snapshot_files, filter_snapshot_by_universe, load_universe_snapshot


def build_ml_dataset(
    settings: Settings,
    data_dir: Path,
    horizon: int = 5,
    decay_threshold: float = 0.3,
    label_mode: str = "edge_decay",
    entry_time: str = "09:20",
    exit_time: str = "15:20",
) -> pd.DataFrame:
    if label_mode == "intraday_realized":
        return _build_intraday_realized_dataset(
            settings=settings,
            data_dir=data_dir,
            entry_time=entry_time,
            exit_time=exit_time,
        )

    files = discover_snapshot_files(data_dir)
    if not files:
        raise FileNotFoundError(f"No CSV files found in {data_dir}")

    strategies = build_strategies(settings)
    snapshots: list[tuple[Path, list[Signal]]] = []
    universe_root = data_dir / "analytics" / "universe"
    for path in files:
        df = pd.read_csv(path)
        if df.empty or "timestamp" not in df.columns:
            continue
        trading_date = str(pd.to_datetime(df["timestamp"].iloc[0]).date())
        universe_frame = load_universe_snapshot(universe_root, trading_date)
        df = filter_snapshot_by_universe(df, universe_frame)
        if df.empty:
            continue
        rates, corporate_actions = load_enrichments(data_dir / "analytics" / "enrichments", str(df["timestamp"].iloc[0]))
        snapshot = MarketSnapshot(
            as_of=str(df["timestamp"].iloc[0]),
            option_chain=df,
            rates=rates,
            corporate_actions=corporate_actions,
        )
        signals: list[Signal] = []
        for strategy in strategies:
            signals.extend(strategy.detect(snapshot))
        signals = filter_and_rank_signals(df, signals, settings)
        snapshots.append((path, signals))

    rows: list[dict] = []
    for idx, (_, signals) in enumerate(snapshots):
        future_windows = snapshots[idx + 1 : idx + 1 + horizon]
        future_lookup = _future_signal_lookup(future_windows)
        for signal in signals:
            features = dict(signal.features)
            target, future_edge = _label_signal(signal, future_lookup, decay_threshold)
            rows.append(
                {
                    "strategy": signal.strategy,
                    "symbol": signal.symbol,
                    "expiry": signal.expiry,
                    "strike": signal.strike if signal.strike is not None else -1.0,
                    "side": signal.side,
                    "reason": signal.reason,
                    "target": target,
                    "current_edge": signal.edge_rupees,
                    "future_edge": future_edge,
                    **features,
                }
            )
    return pd.DataFrame(rows)


def _build_intraday_realized_dataset(
    settings: Settings,
    data_dir: Path,
    entry_time: str,
    exit_time: str,
) -> pd.DataFrame:
    from .backtest import Backtester

    normalized_root = data_dir / "normalized" / "snapshots"
    if not normalized_root.exists():
        raise FileNotFoundError(f"No normalized snapshots found in {normalized_root}")

    strategies = build_strategies(settings)
    backtester = Backtester(settings)
    universe_root = data_dir / "analytics" / "universe"
    enrichment_root = data_dir / "analytics" / "enrichments"

    rows: list[dict] = []
    for trading_date, paths in backtester._discover_day_groups(normalized_root):
        entry_snapshot, exit_snapshot, exit_timeline = backtester._build_intraday_snapshots(
            paths,
            entry_time=entry_time,
            exit_time=exit_time,
            include_exit_timeline=True,
        )
        if entry_snapshot.empty or exit_snapshot.empty:
            continue
        universe_frame = load_universe_snapshot(universe_root, trading_date)
        entry_snapshot = filter_snapshot_by_universe(entry_snapshot, universe_frame)
        exit_snapshot = filter_snapshot_by_universe(exit_snapshot, universe_frame)
        if entry_snapshot.empty or exit_snapshot.empty:
            continue
        entry_as_of = str(pd.to_datetime(entry_snapshot["timestamp"], errors="coerce").max())
        exit_as_of = str(pd.to_datetime(exit_snapshot["timestamp"], errors="coerce").max())
        entry_snapshot = backtester._enrich_with_intraday_context(data_dir, entry_snapshot, entry_as_of)
        rates, corporate_actions = load_enrichments(enrichment_root, entry_as_of)
        snapshot = MarketSnapshot(
            as_of=entry_as_of,
            option_chain=entry_snapshot,
            rates=rates,
            corporate_actions=corporate_actions,
        )
        signals: list[Signal] = []
        for strategy in strategies:
            signals.extend(strategy.detect(snapshot))
        signals = filter_and_rank_signals(entry_snapshot, signals, settings)
        for signal in signals:
            if exit_timeline:
                realized_pnl, realized_charges = backtester._mark_to_dynamic_exit(signal, entry_snapshot, exit_timeline)
            else:
                realized_pnl, realized_charges = backtester._mark_to_exit(signal, entry_snapshot, exit_snapshot)
            rows.append(
                {
                    "trading_date": trading_date,
                    "entry_time": entry_as_of,
                    "exit_time": exit_as_of,
                    "strategy": signal.strategy,
                    "symbol": signal.symbol,
                    "expiry": signal.expiry,
                    "strike": signal.strike if signal.strike is not None else -1.0,
                    "side": signal.side,
                    "reason": signal.reason,
                    "target": 1 if realized_pnl > 0 else 0,
                    "current_edge": signal.edge_rupees,
                    "realized_pnl": realized_pnl,
                    "realized_charges": realized_charges,
                    **dict(signal.features),
                }
            )
    return pd.DataFrame(rows)


def _future_signal_lookup(future_windows: list[tuple[Path, list[Signal]]]) -> dict[tuple, list[Signal]]:
    lookup: dict[tuple, list[Signal]] = {}
    for _, signals in future_windows:
        for signal in signals:
            key = _signal_key(signal)
            lookup.setdefault(key, []).append(signal)
    return lookup


def _signal_key(signal: Signal) -> tuple:
    return (
        signal.strategy,
        signal.symbol,
        signal.expiry,
        round(float(signal.strike), 4) if signal.strike is not None else None,
        signal.side,
    )


def _label_signal(signal: Signal, future_lookup: dict[tuple, list[Signal]], decay_threshold: float) -> tuple[int, float]:
    key = _signal_key(signal)
    future_signals = future_lookup.get(key, [])
    if not future_signals:
        return 1, 0.0
    future_edge = min(item.edge_rupees for item in future_signals)
    decay = 1.0 - (future_edge / signal.edge_rupees) if signal.edge_rupees else 0.0
    return (1 if decay >= decay_threshold else 0), future_edge
