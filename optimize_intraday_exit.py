from __future__ import annotations

from copy import deepcopy
from itertools import product
from pathlib import Path
import argparse

import pandas as pd

from src.trading.backtest import Backtester
from src.trading.config import load_settings


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", required=True)
    parser.add_argument("--data-root", required=True)
    parser.add_argument("--artifacts-dir", required=True)
    parser.add_argument("--min-train-months", type=int, default=2)
    parser.add_argument("--entry-time", default="auto")
    parser.add_argument("--exit-time", default="auto")
    parser.add_argument("--profit-targets", default="150,250,350")
    parser.add_argument("--stop-losses", default="120,180,240")
    parser.add_argument("--edge-captures", default="0.25,0.35,0.5")
    parser.add_argument("--hold-minutes", default="0,5,10")
    parser.add_argument("--step-minutes", default="5")
    parser.add_argument("--output", default="intraday_exit_optimization.csv")
    args = parser.parse_args()

    base_settings = load_settings(Path(args.config))
    month_dirs = discover_month_dirs(Path(args.data_root))
    if len(month_dirs) <= args.min_train_months:
        raise ValueError("Not enough month directories for exit optimization.")

    profit_targets = parse_float_list(args.profit_targets)
    stop_losses = parse_float_list(args.stop_losses)
    edge_captures = parse_float_list(args.edge_captures)
    hold_minutes = [int(value) for value in parse_float_list(args.hold_minutes)]
    step_minutes = [int(value) for value in parse_float_list(args.step_minutes)]

    rows: list[dict] = []
    for profit_target, stop_loss, edge_capture, hold_minute, step_minute in product(
        profit_targets,
        stop_losses,
        edge_captures,
        hold_minutes,
        step_minutes,
    ):
        settings = deepcopy(base_settings)
        selection = settings.strategies.setdefault("selection", {})
        selection["dynamic_exit_enabled"] = True
        selection["dynamic_profit_target_rupees"] = float(profit_target)
        selection["dynamic_stop_loss_rupees"] = float(stop_loss)
        selection["dynamic_edge_capture_ratio"] = float(edge_capture)
        selection["dynamic_min_hold_minutes"] = int(hold_minute)
        selection["dynamic_exit_step_minutes"] = int(step_minute)

        month_rows: list[dict] = []
        for idx in range(args.min_train_months, len(month_dirs)):
            label, data_dir = month_dirs[idx]
            model_path = Path(args.artifacts_dir) / f"model_{label.replace('=', '_').replace('/', '_')}.joblib"
            if not model_path.exists():
                continue
            settings.model.enabled = True
            settings.model.path = str(model_path)
            result = Backtester(settings).run_intraday_directory(
                data_dir,
                entry_time=args.entry_time,
                exit_time=args.exit_time,
            )
            month_rows.append(
                {
                    "test_month": label,
                    "trades": result.trades,
                    "total_pnl": result.total_pnl,
                    "total_charges": result.total_charges,
                    "max_drawdown": result.max_drawdown,
                    "win_rate": result.win_rate,
                }
            )

        if not month_rows:
            continue
        month_frame = pd.DataFrame(month_rows)
        rows.append(
            {
                "profit_target": profit_target,
                "stop_loss": stop_loss,
                "edge_capture_ratio": edge_capture,
                "min_hold_minutes": hold_minute,
                "step_minutes": step_minute,
                "months_tested": len(month_frame),
                "total_trades": int(month_frame["trades"].sum()),
                "total_pnl": float(month_frame["total_pnl"].sum()),
                "total_charges": float(month_frame["total_charges"].sum()),
                "avg_monthly_pnl": float(month_frame["total_pnl"].mean()),
                "avg_win_rate": float(month_frame["win_rate"].mean()),
                "worst_drawdown": float(month_frame["max_drawdown"].max()),
            }
        )
        print(
            "tested "
            f"target={profit_target} stop={stop_loss} edge={edge_capture} hold={hold_minute} "
            f"pnl={rows[-1]['total_pnl']:.2f} trades={rows[-1]['total_trades']}"
        )

    summary = pd.DataFrame(rows).sort_values(["total_pnl", "avg_win_rate"], ascending=[False, False])
    summary.to_csv(Path(args.output), index=False)
    print(f"saved {args.output} rows={len(summary)}")


def discover_month_dirs(data_root: Path) -> list[tuple[str, Path]]:
    months: list[tuple[str, Path]] = []
    for year_dir in sorted(data_root.glob("year=*")):
        for month_dir in sorted(year_dir.glob("month=*")):
            if (month_dir / "normalized" / "snapshots").exists():
                months.append((f"{year_dir.name}/{month_dir.name}", month_dir))
    return months


def parse_float_list(value: str) -> list[float]:
    return [float(item.strip()) for item in str(value).split(",") if item.strip()]


if __name__ == "__main__":
    main()
