from ..config import Settings
from .base import StrategyDetector
from .basis import BasisAndCarryStrategy
from .butterfly import ButterflyCondorStrategy
from .calendar import CalendarStrategy
from .dispersion import DispersionStrategy
from .parity import ParityAndBoxStrategy
from .stat_arb import StatisticalArbitrageStrategy
from .volatility import VolatilityArbitrageStrategy


def build_strategies(settings: Settings) -> list[StrategyDetector]:
    enabled = set(settings.strategies.get("enabled", []))
    mapping = {
        "parity": ParityAndBoxStrategy,
        "calendar": CalendarStrategy,
        "butterfly": ButterflyCondorStrategy,
        "volatility": VolatilityArbitrageStrategy,
        "dispersion": DispersionStrategy,
        "basis": BasisAndCarryStrategy,
        "stat_arb": StatisticalArbitrageStrategy,
    }
    detectors: list[StrategyDetector] = []
    for name, cls in mapping.items():
        if not enabled or name in enabled:
            detectors.append(cls(settings))
    return detectors
