from abc import ABC, abstractmethod

from ..config import Settings
from ..models import MarketSnapshot, Signal


class StrategyDetector(ABC):
    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    @abstractmethod
    def detect(self, snapshot: MarketSnapshot) -> list[Signal]:
        raise NotImplementedError
