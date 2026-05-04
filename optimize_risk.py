from pathlib import Path
import argparse

from src.trading.config import load_settings
from src.trading.portfolio import build_risk_budget


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", required=True)
    args = parser.parse_args()

    settings = load_settings(Path(args.config))
    budget = build_risk_budget(settings)
    print(
        {
            "capital_base": budget.capital_base,
            "target_monthly_return": budget.target_monthly_return,
            "max_margin_utilization": budget.max_margin_utilization,
            "max_strategy_allocation": budget.max_strategy_allocation,
            "max_position_allocation": budget.max_position_allocation,
            "max_drawdown": budget.max_drawdown,
            "max_daily_loss": budget.max_daily_loss,
            "per_trade_risk": budget.per_trade_risk,
        }
    )


if __name__ == "__main__":
    main()
