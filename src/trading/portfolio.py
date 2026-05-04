from __future__ import annotations

from dataclasses import dataclass

from .config import Settings
from .models import Signal


@dataclass
class RiskBudget:
    capital_base: float
    target_monthly_return: float
    max_margin_utilization: float
    max_strategy_allocation: float
    max_position_allocation: float
    max_drawdown: float
    max_daily_loss: float
    per_trade_risk: float


def build_risk_budget(settings: Settings) -> RiskBudget:
    capital_base = float(settings.capital.get("capital_base", 10_000_000))
    target_monthly_return = float(settings.capital.get("target_monthly_return", 0.03))
    max_margin_utilization = float(settings.capital.get("max_margin_utilization", 0.55))
    max_strategy_allocation = float(settings.capital.get("max_strategy_allocation", 0.20))
    max_position_allocation = float(settings.capital.get("max_position_allocation", 0.08))
    max_drawdown = float(settings.capital.get("max_portfolio_drawdown", 0.12))
    max_daily_loss = float(settings.capital.get("max_daily_loss_pct", 0.01)) * capital_base
    per_trade_risk = float(settings.capital.get("per_trade_risk_pct", 0.0025)) * capital_base
    return RiskBudget(
        capital_base=capital_base,
        target_monthly_return=target_monthly_return,
        max_margin_utilization=max_margin_utilization,
        max_strategy_allocation=max_strategy_allocation,
        max_position_allocation=max_position_allocation,
        max_drawdown=max_drawdown,
        max_daily_loss=max_daily_loss,
        per_trade_risk=per_trade_risk,
    )


class PortfolioAllocator:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.budget = build_risk_budget(settings)
        self.strategy_exposure: dict[str, float] = {}
        self.total_exposure: float = 0.0

    def allow(self, signal: Signal) -> bool:
        notional = float(signal.features.get("notional", 0.0))
        strategy_limit = self.budget.capital_base * self.budget.max_strategy_allocation
        position_limit = self.budget.capital_base * self.budget.max_position_allocation
        margin_limit = self.budget.capital_base * self.budget.max_margin_utilization
        if notional <= 0:
            return True
        if notional > position_limit:
            return False
        if self.strategy_exposure.get(signal.strategy, 0.0) + notional > strategy_limit:
            return False
        if self.total_exposure + notional > margin_limit:
            return False
        return True

    def register(self, signal: Signal) -> None:
        notional = float(signal.features.get("notional", 0.0))
        self.strategy_exposure[signal.strategy] = self.strategy_exposure.get(signal.strategy, 0.0) + notional
        self.total_exposure += notional
