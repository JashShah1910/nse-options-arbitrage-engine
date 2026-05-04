from abc import ABC, abstractmethod
from pathlib import Path

from ..models import MarketSnapshot


class MarketDataFeed(ABC):
    @abstractmethod
    def fetch(self, data_path: Path | None = None) -> MarketSnapshot:
        raise NotImplementedError
