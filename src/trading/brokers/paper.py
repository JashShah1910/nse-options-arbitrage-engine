from datetime import datetime

from .base import Broker
from ..models import OrderBasket


class PaperBroker(Broker):
    def __init__(self) -> None:
        self.paper_positions: list[dict] = []

    def place_basket(self, basket: OrderBasket) -> dict:
        for order in basket.orders:
            self.paper_positions.append(
                {
                    "timestamp": datetime.utcnow().isoformat(),
                    "symbol": order.symbol,
                    "exchange": order.exchange,
                    "quantity": order.quantity,
                    "side": order.side,
                    "tag": order.tag,
                    "metadata": order.metadata,
                }
            )
        return {
            "mode": "paper",
            "timestamp": datetime.utcnow().isoformat(),
            "strategy": basket.signal.strategy,
            "orders": [order.__dict__ for order in basket.orders],
        }

    def get_open_positions(self) -> list[dict]:
        return list(self.paper_positions)

    def exit_open_positions(self, segment: str | None = None, tag: str | None = None) -> dict:
        positions = list(self.paper_positions)
        self.paper_positions.clear()
        return {
            "mode": "paper",
            "timestamp": datetime.utcnow().isoformat(),
            "action": "exit_open_positions",
            "segment": segment,
            "tag": tag,
            "positions_closed": len(positions),
            "positions": positions,
        }
