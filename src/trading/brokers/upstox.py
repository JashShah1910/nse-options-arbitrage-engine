from typing import Dict, List

import requests

from .base import Broker
from ..config import BrokerSettings
from ..models import OrderBasket


class UpstoxBroker(Broker):
    def __init__(self, settings: BrokerSettings) -> None:
        self.settings = settings

    def _headers(self) -> Dict[str, str]:
        return {
            "Accept": "application/json",
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.settings.access_token}",
        }

    def get_open_positions(self) -> list[dict]:
        response = requests.get(
            "https://api.upstox.com/v2/portfolio/short-term-positions",
            headers=self._headers(),
            timeout=10,
        )
        response.raise_for_status()
        payload = response.json()
        return payload.get("data", [])

    def place_basket(self, basket: OrderBasket) -> dict:
        responses: List[dict] = []
        for order in basket.orders:
            instrument_token = order.metadata.get("instrument_token")
            if not instrument_token:
                raise ValueError(f"Missing instrument_token for {order.symbol}")

            payload = {
                "quantity": order.quantity,
                "product": self.settings.product,
                "validity": self.settings.validity,
                "price": order.price,
                "tag": order.tag,
                "instrument_token": instrument_token,
                "order_type": order.order_type,
                "transaction_type": order.side,
                "disclosed_quantity": 0,
                "trigger_price": 0,
                "is_amo": False,
                "slice": False,
            }

            response = requests.post(
                f"{self.settings.base_url}/v3/order/place",
                headers=self._headers(),
                json=payload,
                timeout=10,
            )
            response.raise_for_status()
            responses.append(response.json())

        return {"mode": "live", "responses": responses}

    def exit_open_positions(self, segment: str | None = None, tag: str | None = None) -> dict:
        params: dict[str, str] = {}
        if segment:
            params["segment"] = segment
        if tag:
            params["tag"] = tag
        response = requests.post(
            "https://api.upstox.com/v2/order/positions/exit",
            headers=self._headers(),
            params=params,
            json={},
            timeout=15,
        )
        response.raise_for_status()
        return response.json()
