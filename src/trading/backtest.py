from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

import pandas as pd

from .charges import IndiaChargeModel
from .config import Settings
from .enrichments import load_enrichments
from .intraday_context import IntradayContextLoader
from .ml import SignalScorer
from .portfolio import PortfolioAllocator
from .risk import RiskManager
from .signal_selection import filter_and_rank_signals
from .strategies.registry import build_strategies
from .universe import discover_snapshot_files, filter_snapshot_by_universe, load_universe_snapshot


@dataclass
class BacktestResult:
    trades: int
    total_pnl: float
    total_charges: float
    total_return: float
    monthly_return_estimate: float
    max_drawdown: float
    win_rate: float
    avg_edge: float


@dataclass
class SnapshotPair:
    entry_date: str
    entry_snapshot: pd.DataFrame
    exit_snapshot: pd.DataFrame
    exit_timeline: list[tuple[str, pd.DataFrame]] = field(default_factory=list)


class Backtester:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.strategies = build_strategies(settings)
        self.scorer = SignalScorer(settings.model)
        self.risk = RiskManager(settings)
        self.portfolio = PortfolioAllocator(settings)
        self.charge_model = IndiaChargeModel(settings)
        self._context_loaders: dict[str, IntradayContextLoader] = {}

    def run_directory(self, data_dir: Path) -> BacktestResult:
        files = discover_snapshot_files(data_dir)
        if not files:
            raise FileNotFoundError(f"No CSV files found in {data_dir}")
        universe_root = data_dir / "analytics" / "universe"

        equity_curve: list[float] = [0.0]
        trade_pnls: list[float] = []
        trade_edges: list[float] = []
        total_charges = 0.0
        capital_base = float(self.settings.capital.get("capital_base", 10_000_000))

        from .models import MarketSnapshot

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
            signals = []
            for strategy in self.strategies:
                signals.extend(strategy.detect(snapshot))
            signals = self.scorer.score(df, signals)
            signals = filter_and_rank_signals(df, signals, self.settings)
            for signal in sorted(signals, key=lambda item: item.edge_rupees, reverse=True):
                if not self.risk.allow_signal(signal) or not self.portfolio.allow(signal):
                    continue
                charges = self.charge_model.estimate_for_legs(signal.legs)
                pnl = self._simulate_signal_pnl(signal, charges.total)
                self.risk.realized_pnl += pnl
                self.portfolio.register(signal)
                trade_pnls.append(pnl)
                trade_edges.append(signal.edge_rupees)
                total_charges += charges.total
                equity_curve.append(equity_curve[-1] + pnl)

        total_pnl = sum(trade_pnls)
        total_return = total_pnl / capital_base if capital_base else 0.0
        months = max(1.0, len(files) / 21.0)
        monthly_return_estimate = total_return / months
        wins = sum(1 for pnl in trade_pnls if pnl > 0)
        max_drawdown = self._max_drawdown(equity_curve)
        return BacktestResult(
            trades=len(trade_pnls),
            total_pnl=total_pnl,
            total_charges=total_charges,
            total_return=total_return,
            monthly_return_estimate=monthly_return_estimate,
            max_drawdown=max_drawdown,
            win_rate=(wins / len(trade_pnls)) if trade_pnls else 0.0,
            avg_edge=(sum(trade_edges) / len(trade_edges)) if trade_edges else 0.0,
        )

    def run_intraday_directory(
        self,
        data_dir: Path,
        entry_time: str = "09:20",
        exit_time: str | None = None,
    ) -> BacktestResult:
        day_files = self._discover_day_groups_from_data_dir(data_dir)
        if not day_files:
            raise FileNotFoundError(f"No normalized snapshots found under {data_dir}")
        universe_root = data_dir / "analytics" / "universe"
        enrichment_root = data_dir / "analytics" / "enrichments"
        capital_base = float(self.settings.capital.get("capital_base", 10_000_000))
        square_off_time = exit_time or str(self.settings.risk.square_off_time)

        return self._run_snapshot_pairs(
            day_files=day_files,
            data_root=data_dir,
            universe_root=universe_root,
            enrichment_root=enrichment_root,
            capital_base=capital_base,
            pair_builder=lambda items: self._same_day_snapshot_pairs(items, entry_time=entry_time, exit_time=square_off_time),
        )

    def run_overnight_directory(
        self,
        data_dir: Path,
        entry_time: str = "15:20",
        exit_time: str = "09:20",
        hold_days: int = 1,
    ) -> BacktestResult:
        day_files = self._discover_day_groups_from_data_dir(data_dir)
        if not day_files:
            raise FileNotFoundError(f"No normalized snapshots found under {data_dir}")
        universe_root = data_dir / "analytics" / "universe"
        enrichment_root = data_dir / "analytics" / "enrichments"
        capital_base = float(self.settings.capital.get("capital_base", 10_000_000))

        return self._run_snapshot_pairs(
            day_files=day_files,
            data_root=data_dir,
            universe_root=universe_root,
            enrichment_root=enrichment_root,
            capital_base=capital_base,
            pair_builder=lambda items: self._overnight_snapshot_pairs(
                items,
                entry_time=entry_time,
                exit_time=exit_time,
                hold_days=hold_days,
            ),
        )

    def _run_snapshot_pairs(
        self,
        day_files: list[tuple[str, list[Path]]],
        data_root: Path,
        universe_root: Path,
        enrichment_root: Path,
        capital_base: float,
        pair_builder,
    ) -> BacktestResult:
        equity_curve: list[float] = [0.0]
        trade_pnls: list[float] = []
        trade_edges: list[float] = []
        total_charges = 0.0

        from .models import MarketSnapshot

        snapshot_pairs = pair_builder(day_files)
        for pair in snapshot_pairs:
            entry_date = pair.entry_date
            entry_snapshot = pair.entry_snapshot
            exit_snapshot = pair.exit_snapshot
            if entry_snapshot.empty or exit_snapshot.empty:
                continue
            universe_frame = load_universe_snapshot(universe_root, entry_date)
            entry_snapshot = filter_snapshot_by_universe(entry_snapshot, universe_frame)
            exit_snapshot = filter_snapshot_by_universe(exit_snapshot, universe_frame)
            if entry_snapshot.empty or exit_snapshot.empty:
                continue

            entry_as_of = str(pd.to_datetime(entry_snapshot["timestamp"], errors="coerce").max())
            entry_snapshot = self._enrich_with_intraday_context(data_root, entry_snapshot, entry_as_of)
            rates, corporate_actions = load_enrichments(enrichment_root, entry_as_of)
            snapshot = MarketSnapshot(
                as_of=entry_as_of,
                option_chain=entry_snapshot,
                rates=rates,
                corporate_actions=corporate_actions,
            )
            signals: list = []
            for strategy in self.strategies:
                signals.extend(strategy.detect(snapshot))
            signals = self.scorer.score(entry_snapshot, signals)
            signals = filter_and_rank_signals(entry_snapshot, signals, self.settings)

            for signal in sorted(signals, key=lambda item: item.edge_rupees, reverse=True):
                if not self.risk.allow_signal(signal) or not self.portfolio.allow(signal):
                    continue
                if pair.exit_timeline:
                    pnl, charges_total = self._mark_to_dynamic_exit(signal, entry_snapshot, pair.exit_timeline)
                else:
                    pnl, charges_total = self._mark_to_exit(signal, entry_snapshot, exit_snapshot)
                self.risk.realized_pnl += pnl
                self.portfolio.register(signal)
                trade_pnls.append(pnl)
                trade_edges.append(signal.edge_rupees)
                total_charges += charges_total
                equity_curve.append(equity_curve[-1] + pnl)

        total_pnl = sum(trade_pnls)
        total_return = total_pnl / capital_base if capital_base else 0.0
        months = max(1.0, len(snapshot_pairs) / 21.0)
        monthly_return_estimate = total_return / months
        wins = sum(1 for pnl in trade_pnls if pnl > 0)
        max_drawdown = self._max_drawdown(equity_curve)
        return BacktestResult(
            trades=len(trade_pnls),
            total_pnl=total_pnl,
            total_charges=total_charges,
            total_return=total_return,
            monthly_return_estimate=monthly_return_estimate,
            max_drawdown=max_drawdown,
            win_rate=(wins / len(trade_pnls)) if trade_pnls else 0.0,
            avg_edge=(sum(trade_edges) / len(trade_edges)) if trade_edges else 0.0,
        )

    def _same_day_snapshot_pairs(
        self,
        day_files: list[tuple[str, list[Path]]],
        entry_time: str,
        exit_time: str,
    ) -> list[SnapshotPair]:
        pairs: list[SnapshotPair] = []
        for trading_date, paths in day_files:
            entry_snapshot, exit_snapshot, exit_timeline = self._build_intraday_snapshots(
                paths,
                entry_time=entry_time,
                exit_time=exit_time,
                include_exit_timeline=True,
            )
            pairs.append(SnapshotPair(trading_date, entry_snapshot, exit_snapshot, exit_timeline))
        return pairs

    def _overnight_snapshot_pairs(
        self,
        day_files: list[tuple[str, list[Path]]],
        entry_time: str,
        exit_time: str,
        hold_days: int,
    ) -> list[SnapshotPair]:
        pairs: list[SnapshotPair] = []
        if hold_days < 1:
            hold_days = 1
        for idx, (entry_date, entry_paths) in enumerate(day_files):
            exit_idx = idx + hold_days
            if exit_idx >= len(day_files):
                break
            _, exit_paths = day_files[exit_idx]
            entry_snapshot, _, _ = self._build_intraday_snapshots(entry_paths, entry_time=entry_time, exit_time=entry_time)
            _, exit_snapshot, _ = self._build_intraday_snapshots(exit_paths, entry_time=exit_time, exit_time=exit_time)
            pairs.append(SnapshotPair(entry_date, entry_snapshot, exit_snapshot))
        return pairs

    def _simulate_signal_pnl(self, signal, charges_total: float) -> float:
        edge_capture = float(self.settings.capital.get("edge_capture_ratio", 0.35))
        slippage_penalty = float(self.settings.capital.get("slippage_penalty_bps", 4.0)) / 10_000.0
        notional = float(signal.features.get("notional", 0.0))
        gross = signal.edge_rupees * edge_capture
        cost = notional * slippage_penalty + charges_total
        return gross - cost

    def _mark_to_exit(self, signal, entry_snapshot: pd.DataFrame, exit_snapshot: pd.DataFrame) -> tuple[float, float]:
        return self._mark_to_snapshot(signal, entry_snapshot, exit_snapshot)

    def _mark_to_dynamic_exit(
        self,
        signal,
        entry_snapshot: pd.DataFrame,
        exit_timeline: list[tuple[str, pd.DataFrame]],
    ) -> tuple[float, float]:
        selection = self.settings.strategies.get("selection", {})
        if not bool(selection.get("dynamic_exit_enabled", False)) or not exit_timeline:
            return self._mark_to_snapshot(signal, entry_snapshot, exit_timeline[-1][1] if exit_timeline else entry_snapshot)

        profit_target = float(selection.get("dynamic_profit_target_rupees", 0.0))
        stop_loss = abs(float(selection.get("dynamic_stop_loss_rupees", 0.0)))
        edge_capture_ratio = float(selection.get("dynamic_edge_capture_ratio", 0.0))
        min_hold_minutes = int(selection.get("dynamic_min_hold_minutes", 0))
        entry_ts = pd.to_datetime(entry_snapshot["timestamp"].iloc[0], errors="coerce") if not entry_snapshot.empty else pd.NaT
        edge_target = float(signal.edge_rupees) * edge_capture_ratio if edge_capture_ratio > 0 else 0.0

        last_result = self._mark_to_snapshot(signal, entry_snapshot, exit_timeline[-1][1])
        for exit_as_of, candidate_snapshot in exit_timeline:
            exit_ts = pd.to_datetime(exit_as_of, errors="coerce")
            if pd.notna(entry_ts) and pd.notna(exit_ts) and min_hold_minutes > 0:
                if (exit_ts - entry_ts).total_seconds() < min_hold_minutes * 60:
                    continue
            pnl, charges = self._mark_to_snapshot(signal, entry_snapshot, candidate_snapshot)
            last_result = (pnl, charges)
            if profit_target and pnl >= profit_target:
                return pnl, charges
            if edge_target and pnl >= edge_target:
                return pnl, charges
            if stop_loss and pnl <= -stop_loss:
                return pnl, charges
        return last_result

    def _mark_to_snapshot(self, signal, entry_snapshot: pd.DataFrame, exit_snapshot: pd.DataFrame) -> tuple[float, float]:
        gross_pnl = 0.0
        entry_legs: list[dict] = []
        exit_legs: list[dict] = []

        for leg in signal.legs:
            contract_symbol = str(leg.get("symbol", "")).upper()
            qty = float(leg.get("quantity", 0.0))
            entry_price = self._lookup_leg_price(entry_snapshot, contract_symbol, default=float(leg.get("price", 0.0)))
            exit_price = self._lookup_leg_price(exit_snapshot, contract_symbol, default=entry_price)
            side = str(leg.get("side", "")).upper()
            multiplier = 1.0 if side == "BUY" else -1.0
            gross_pnl += (exit_price - entry_price) * qty * multiplier

            entry_leg = dict(leg)
            entry_leg["price"] = entry_price
            exit_leg = dict(leg)
            exit_leg["price"] = exit_price
            exit_leg["side"] = "SELL" if side == "BUY" else "BUY"
            entry_legs.append(entry_leg)
            exit_legs.append(exit_leg)

        entry_charges = self.charge_model.estimate_for_legs(entry_legs).total
        exit_charges = self.charge_model.estimate_for_legs(exit_legs).total
        total_charges = entry_charges + exit_charges
        return gross_pnl - total_charges, total_charges

    def _lookup_leg_price(self, snapshot: pd.DataFrame, contract_symbol: str, default: float) -> float:
        if snapshot.empty or "contract_symbol" not in snapshot.columns:
            return default
        matched = snapshot.loc[snapshot["contract_symbol"].astype(str).str.upper() == contract_symbol]
        if matched.empty:
            return default
        price_columns = ["ltp", "ask", "bid", "close"]
        for column in price_columns:
            if column in matched.columns:
                prices = pd.to_numeric(matched[column], errors="coerce").dropna()
                if not prices.empty:
                    return float(prices.iloc[-1])
        return default

    def _discover_day_groups(self, normalized_root: Path) -> list[tuple[str, list[Path]]]:
        grouped: dict[str, list[Path]] = {}
        for path in sorted(normalized_root.rglob("*.csv")):
            lowered = {part.lower() for part in path.parts}
            if "raw" in lowered or "manifests" in lowered:
                continue
            trading_date = self._trading_date_from_partition_path(path)
            if not trading_date:
                continue
            grouped.setdefault(trading_date, []).append(path)
        return sorted(grouped.items())

    def _discover_day_groups_from_data_dir(self, data_dir: Path) -> list[tuple[str, list[Path]]]:
        direct_root = data_dir / "normalized" / "snapshots"
        if direct_root.exists():
            return self._discover_day_groups(direct_root)
        grouped: dict[str, list[Path]] = {}
        for normalized_root in data_dir.rglob("normalized"):
            snapshots_root = normalized_root / "snapshots"
            if not snapshots_root.exists():
                continue
            for trading_date, paths in self._discover_day_groups(snapshots_root):
                grouped.setdefault(trading_date, []).extend(paths)
        return sorted((key, sorted(value)) for key, value in grouped.items())

    def _build_intraday_snapshots(
        self,
        paths: Iterable[Path],
        entry_time: str,
        exit_time: str,
        include_exit_timeline: bool = False,
    ) -> tuple[pd.DataFrame, pd.DataFrame, list[tuple[str, pd.DataFrame]]]:
        loaded_frames: list[tuple[str, pd.DataFrame]] = []
        for path in paths:
            try:
                frame = pd.read_csv(path)
            except Exception:
                continue
            if frame.empty or "timestamp" not in frame.columns:
                continue
            frame["timestamp"] = pd.to_datetime(frame["timestamp"], errors="coerce")
            frame = frame.dropna(subset=["timestamp"])
            if frame.empty:
                continue
            trading_date = str(frame["timestamp"].iloc[0].date())
            loaded_frames.append((trading_date, frame))
        if not loaded_frames:
            return pd.DataFrame(), pd.DataFrame(), []

        entry_frames: list[pd.DataFrame] = []
        exit_frames: list[pd.DataFrame] = []
        auto_entry_cutoffs: dict[str, pd.Timestamp] = {}
        if str(entry_time or "").strip().lower() in {"auto", "auto_open", "first_available"}:
            for trading_date in sorted({item[0] for item in loaded_frames}):
                day_frames = [frame for date, frame in loaded_frames if date == trading_date]
                auto_entry_cutoffs[trading_date] = self._resolve_tradeable_entry_timestamp(day_frames, trading_date)

        for trading_date, frame in loaded_frames:
            if trading_date in auto_entry_cutoffs:
                entry_frames.append(self._select_intraday_point(frame, str(auto_entry_cutoffs[trading_date])))
            else:
                entry_frames.append(self._select_entry_point(frame, trading_date, entry_time))
            exit_frames.append(self._select_exit_point(frame, trading_date, exit_time))
        entry_snapshot = pd.concat([frame for frame in entry_frames if not frame.empty], ignore_index=True) if entry_frames else pd.DataFrame()
        exit_snapshot = pd.concat([frame for frame in exit_frames if not frame.empty], ignore_index=True) if exit_frames else pd.DataFrame()
        exit_timeline: list[tuple[str, pd.DataFrame]] = []
        if include_exit_timeline and not entry_snapshot.empty:
            exit_timeline = self._build_exit_timeline(loaded_frames, entry_snapshot, exit_time)
        return entry_snapshot, exit_snapshot, exit_timeline

    def _build_exit_timeline(
        self,
        loaded_frames: list[tuple[str, pd.DataFrame]],
        entry_snapshot: pd.DataFrame,
        exit_time: str,
    ) -> list[tuple[str, pd.DataFrame]]:
        entry_ts = pd.to_datetime(entry_snapshot["timestamp"].iloc[0], errors="coerce")
        if pd.isna(entry_ts):
            return []
        timeline_points: list[pd.Timestamp] = []
        selector_text = str(exit_time or "").strip().lower()
        squareoff_ts = pd.to_datetime(f"{entry_ts.date()} {self.settings.risk.square_off_time}", errors="coerce")
        for _, frame in loaded_frames:
            timestamps = sorted({pd.Timestamp(item) for item in frame["timestamp"].dropna().tolist()})
            for ts in timestamps:
                if ts <= entry_ts:
                    continue
                if selector_text in {"auto", "auto_close", "last_available"} and ts > squareoff_ts:
                    continue
                timeline_points.append(ts)
        unique_points = sorted(set(timeline_points))
        if not unique_points:
            return []
        selection = self.settings.strategies.get("selection", {})
        step_minutes = max(1, int(selection.get("dynamic_exit_step_minutes", 5)))
        sampled_points: list[pd.Timestamp] = []
        last_included: pd.Timestamp | None = None
        for ts in unique_points:
            if last_included is None or (ts - last_included).total_seconds() >= step_minutes * 60:
                sampled_points.append(ts)
                last_included = ts
        if sampled_points[-1] != unique_points[-1]:
            sampled_points.append(unique_points[-1])

        snapshots: list[tuple[str, pd.DataFrame]] = []
        for ts in sampled_points:
            snapshot = pd.concat(
                [self._select_intraday_point(frame, str(ts)) for _, frame in loaded_frames],
                ignore_index=True,
            )
            if snapshot.empty:
                continue
            snapshots.append((str(ts), snapshot))
        return snapshots

    def _enrich_with_intraday_context(self, data_root: Path, snapshot: pd.DataFrame, as_of: str) -> pd.DataFrame:
        root_key = str(Path(data_root).resolve())
        if root_key not in self._context_loaders:
            self._context_loaders[root_key] = IntradayContextLoader(Path(data_root))
        return self._context_loaders[root_key].enrich_snapshot(snapshot, as_of)

    def _select_entry_point(self, frame: pd.DataFrame, trading_date: str, selector: str) -> pd.DataFrame:
        selector_text = str(selector or "").strip().lower()
        if selector_text in {"auto", "auto_open", "first_available"}:
            entry_cutoff = self._resolve_liquid_timestamp(frame, trading_date, mode="open")
            return self._select_intraday_point(frame, str(entry_cutoff))
        return self._select_intraday_point(frame, f"{trading_date} {selector}")

    def _select_exit_point(self, frame: pd.DataFrame, trading_date: str, selector: str) -> pd.DataFrame:
        selector_text = str(selector or "").strip().lower()
        if selector_text in {"auto", "auto_close", "last_available"}:
            exit_cutoff = self._resolve_liquid_timestamp(frame, trading_date, mode="close")
            return self._select_intraday_point(frame, str(exit_cutoff))
        return self._select_intraday_point(frame, f"{trading_date} {selector}")

    def _select_intraday_point(self, frame: pd.DataFrame, cutoff_text: str) -> pd.DataFrame:
        cutoff = pd.to_datetime(cutoff_text, errors="coerce")
        eligible = frame.loc[frame["timestamp"] <= cutoff].copy()
        if eligible.empty:
            eligible = frame.copy()
        return self._select_group_last(eligible)

    def _select_group_last(self, frame: pd.DataFrame) -> pd.DataFrame:
        selected = (
            frame.sort_values("timestamp")
            .groupby(["symbol", "expiry", "strike", "option_type", "contract_symbol"], as_index=False)
            .tail(1)
            .copy()
        )
        if selected.empty:
            return selected
        selected["timestamp"] = selected["timestamp"].dt.strftime("%Y-%m-%d %H:%M:%S")
        return selected.reset_index(drop=True)

    def _resolve_liquid_timestamp(self, frame: pd.DataFrame, trading_date: str, mode: str) -> pd.Timestamp:
        selection = self.settings.strategies.get("selection", {})
        open_buffer = int(selection.get("market_open_buffer_minutes", 0))
        market_open = pd.to_datetime(f"{trading_date} 09:15", errors="coerce") + pd.Timedelta(minutes=open_buffer)
        market_close = pd.to_datetime(f"{trading_date} {self.settings.risk.square_off_time}", errors="coerce")
        contracts_total = max(
            1,
            frame[["symbol", "expiry", "strike", "option_type", "contract_symbol"]].drop_duplicates().shape[0],
        )
        threshold = max(10, int(contracts_total * 0.35))
        coverage = (
            frame.groupby("timestamp")[["contract_symbol"]]
            .count()
            .rename(columns={"contract_symbol": "row_count"})
            .reset_index()
            .sort_values("timestamp")
        )
        if mode == "open":
            eligible = coverage.loc[(coverage["timestamp"] >= market_open) & (coverage["row_count"] >= threshold)]
            if not eligible.empty:
                return pd.Timestamp(eligible["timestamp"].iloc[0])
            fallback = coverage.loc[coverage["timestamp"] >= market_open]
            if not fallback.empty:
                return pd.Timestamp(fallback["timestamp"].iloc[0])
            return pd.Timestamp(frame["timestamp"].min())

        eligible = coverage.loc[(coverage["timestamp"] <= market_close) & (coverage["row_count"] >= threshold)]
        if not eligible.empty:
            return pd.Timestamp(eligible["timestamp"].iloc[-1])
        fallback = coverage.loc[coverage["timestamp"] <= market_close]
        if not fallback.empty:
            return pd.Timestamp(fallback["timestamp"].iloc[-1])
        return pd.Timestamp(frame["timestamp"].max())

    def _resolve_tradeable_entry_timestamp(self, day_frames: list[pd.DataFrame], trading_date: str) -> pd.Timestamp:
        if not day_frames:
            return pd.to_datetime(f"{trading_date} 09:20", errors="coerce")
        selection = self.settings.strategies.get("selection", {})
        open_buffer = int(selection.get("market_open_buffer_minutes", 0))
        eligible_start = pd.to_datetime(f"{trading_date} 09:15", errors="coerce") + pd.Timedelta(minutes=open_buffer)
        timestamps = sorted(
            {
                pd.Timestamp(value)
                for frame in day_frames
                for value in frame["timestamp"].dropna().tolist()
                if pd.Timestamp(value) >= eligible_start
            }
        )
        if not timestamps:
            return self._resolve_liquid_timestamp(day_frames[0], trading_date, mode="open")

        # Earliest timestamp that actually produces a filtered tradeable signal.
        for candidate in timestamps[:60]:
            entry_snapshot = pd.concat(
                [self._select_intraday_point(frame, str(candidate)) for frame in day_frames],
                ignore_index=True,
            )
            if entry_snapshot.empty:
                continue
            from .models import MarketSnapshot

            snapshot = MarketSnapshot(as_of=str(candidate), option_chain=entry_snapshot)
            signals: list = []
            for strategy in self.strategies:
                signals.extend(strategy.detect(snapshot))
            signals = filter_and_rank_signals(entry_snapshot, signals, self.settings)
            if signals:
                return candidate
        return self._resolve_liquid_timestamp(day_frames[0], trading_date, mode="open")

    def _trading_date_from_partition_path(self, path: Path) -> str | None:
        parts = {part.split("=", 1)[0]: part.split("=", 1)[1] for part in path.parts if "=" in part}
        year = parts.get("year")
        month = parts.get("month")
        day = parts.get("day")
        if year and month and day:
            return f"{year}-{month}-{day}"
        return None

    def _max_drawdown(self, curve: list[float]) -> float:
        peak = curve[0]
        worst = 0.0
        for value in curve:
            peak = max(peak, value)
            drawdown = peak - value
            worst = max(worst, drawdown)
        capital_base = float(self.settings.capital.get("capital_base", 10_000_000))
        return worst / capital_base if capital_base else 0.0
