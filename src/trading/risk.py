from .config import Settings
from .models import OrderBasket, Signal
from .portfolio import build_risk_budget


class RiskManager:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.budget = build_risk_budget(settings)
        self.realized_pnl = 0.0
        self.loss_streak = 0
        self.open_positions = 0

    def allow_signal(self, signal: Signal) -> bool:
        min_score = float(self.settings.model.min_score)
        max_open_positions = int(self.settings.capital.get("max_open_positions", 5))
        max_notional = min(
            float(self.settings.capital.get("max_notional_per_trade", 5_000_000)),
            self.budget.capital_base * self.budget.max_position_allocation,
        )
        notional = float(signal.features.get("notional", 0.0))

        if signal.ml_score < min_score:
            return False
        if self.open_positions >= max_open_positions:
            return False
        if notional and notional > max_notional:
            return False
        daily_loss_limit = min(abs(self.settings.risk.max_daily_loss), self.budget.max_daily_loss)
        if self.realized_pnl <= -daily_loss_limit:
            return False
        if self.loss_streak >= self.settings.risk.stop_after_n_losses:
            return False
        return True

    def register_basket(self, _: OrderBasket) -> None:
        self.open_positions += 1
