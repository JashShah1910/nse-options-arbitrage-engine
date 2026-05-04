from abc import ABC, abstractmethod

from ..models import OrderBasket


class Broker(ABC):
    @abstractmethod
    def place_basket(self, basket: OrderBasket) -> dict:
        raise NotImplementedError

    @abstractmethod
    def get_open_positions(self) -> list[dict]:
        raise NotImplementedError

    @abstractmethod
    def exit_open_positions(self, segment: str | None = None, tag: str | None = None) -> dict:
        raise NotImplementedError
