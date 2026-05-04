from dataclasses import dataclass, field
from typing import List

import pandas as pd


@dataclass
class Signal:
    strategy: str
    symbol: str
    expiry: str
    strike: float | None
    edge_rupees: float
    side: str
    legs: List[dict] = field(default_factory=list)
    features: dict = field(default_factory=dict)
    ml_score: float = 1.0
    reason: str = ""


@dataclass
class OrderIntent:
    symbol: str
    exchange: str
    side: str
    quantity: int
    order_type: str
    price: float = 0.0
    tag: str = ""
    metadata: dict = field(default_factory=dict)


@dataclass
class OrderBasket:
    signal: Signal
    orders: List[OrderIntent]


@dataclass
class MarketSnapshot:
    as_of: str
    option_chain: pd.DataFrame
    futures: pd.DataFrame = field(default_factory=pd.DataFrame)
    basket_spot: pd.DataFrame = field(default_factory=pd.DataFrame)
    history: pd.DataFrame = field(default_factory=pd.DataFrame)
    rates: pd.DataFrame = field(default_factory=pd.DataFrame)
    corporate_actions: pd.DataFrame = field(default_factory=pd.DataFrame)
