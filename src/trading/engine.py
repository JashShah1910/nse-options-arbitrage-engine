from pathlib import Path

from .brokers.base import Broker
from .brokers.paper import PaperBroker
from .brokers.upstox import UpstoxBroker
from .config import Settings
from .feeds.csv_feed import CSVFeed
from .feeds.nse import NSEOptionChainFeed
from .ml import SignalScorer
from .models import MarketSnapshot, OrderBasket, OrderIntent, Signal
from .portfolio import PortfolioAllocator
from .risk import RiskManager
from .signal_selection import filter_and_rank_signals
from .strategies.registry import build_strategies


class TradingEngine:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.scorer = SignalScorer(settings.model)
        self.risk = RiskManager(settings)
        self.portfolio = PortfolioAllocator(settings)
        self.broker = self._build_broker()
        self.feed = self._build_feed()
        self.strategies = build_strategies(settings)

    def _build_broker(self) -> Broker:
        if self.settings.mode == "live":
            return UpstoxBroker(self.settings.broker)
        return PaperBroker()

    def _build_feed(self):
        if self.settings.feed.provider == "nse_http":
            return NSEOptionChainFeed(self.settings.feed)
        return CSVFeed(self.settings.feed)

    def run_once(self, data_path: Path | None = None) -> None:
        snapshot = self.feed.fetch(data_path)
        signals = self._detect_signals(snapshot)
        signals = self.scorer.score(snapshot.option_chain, signals)

        for signal in signals:
            if not self.risk.allow_signal(signal):
                continue
            if not self.portfolio.allow(signal):
                continue

            basket = self._build_basket(signal)
            if self.settings.risk.dry_run:
                print({"dry_run": True, "basket": self._serialize_basket(basket)})
                self.portfolio.register(signal)
                continue

            response = self.broker.place_basket(basket)
            self.risk.register_basket(basket)
            self.portfolio.register(signal)
            print(response)

    def _detect_signals(self, snapshot: MarketSnapshot) -> list[Signal]:
        signals: list[Signal] = []
        for strategy in self.strategies:
            signals.extend(strategy.detect(snapshot))
        ranked = sorted(signals, key=lambda item: item.edge_rupees, reverse=True)
        return filter_and_rank_signals(snapshot.option_chain, ranked, self.settings)

    def _build_basket(self, signal: Signal) -> OrderBasket:
        tag = f"{signal.strategy}:{signal.symbol}:{signal.expiry}:{signal.strike}"
        execution_metadata = {
            "intraday_only": bool(self.settings.risk.intraday_only),
            "allow_overnight_positions": bool(self.settings.risk.allow_overnight_positions),
            "square_off_time": str(self.settings.risk.square_off_time),
        }
        orders = [
            OrderIntent(
                symbol=leg["symbol"],
                exchange=leg.get("exchange", "NSE_FO"),
                side=leg["side"],
                quantity=int(leg["quantity"]),
                order_type=leg.get("order_type", "MARKET"),
                price=float(leg.get("price", 0.0)),
                tag=tag,
                metadata={**execution_metadata, **leg.get("metadata", {})},
            )
            for leg in signal.legs
        ]
        return OrderBasket(signal=signal, orders=orders)

    def _serialize_basket(self, basket: OrderBasket) -> dict:
        return {
            "signal": basket.signal.__dict__,
            "orders": [order.__dict__ for order in basket.orders],
        }
