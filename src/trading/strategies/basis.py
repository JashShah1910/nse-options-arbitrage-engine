from __future__ import annotations

import pandas as pd

from ..enrichments import latest_dividend_yield, latest_rate_value
from ..models import MarketSnapshot, Signal
from .base import StrategyDetector
from .common import discount_factor, parse_days_to_expiry


class BasisAndCarryStrategy(StrategyDetector):
    def detect(self, snapshot: MarketSnapshot) -> list[Signal]:
        df = snapshot.option_chain.copy()
        if df.empty:
            return []
        signals = self._index_vs_stock(snapshot, df)
        signals.extend(self._carry(snapshot, df))
        return signals

    def _index_vs_stock(self, snapshot: MarketSnapshot, df: pd.DataFrame) -> list[Signal]:
        config = self.settings.strategies.get("index_vs_stock", {})
        baskets = config.get("baskets", [])
        futures_prices = self._futures_price_map(snapshot, config.get("futures_prices", {}))
        min_edge = float(config.get("min_edge_rupees", 10.0))
        signals: list[Signal] = []
        for basket in baskets:
            index_symbol = basket["index_symbol"]
            future_symbol = basket["future_symbol"]
            future_price = float(futures_prices.get(future_symbol, 0.0))
            if not future_price:
                continue
            basket_spot = 0.0
            legs = [{"symbol": future_symbol, "side": "SELL", "quantity": int(basket.get("future_quantity", 1)), "price": future_price, "asset_type": "FUTURE"}]
            for component in basket["components"]:
                comp_df = df.loc[df["symbol"] == component["symbol"]]
                if comp_df.empty:
                    basket_spot = 0.0
                    break
                spot = float(comp_df["underlying_price"].iloc[0])
                basket_spot += spot * float(component["weight"])
                legs.append({"symbol": component["symbol"], "side": "BUY", "quantity": int(component.get("quantity", 1)), "exchange": "NSE_EQ", "price": spot, "asset_type": "EQUITY"})
            edge = future_price - basket_spot
            if basket_spot and abs(edge) > min_edge:
                if edge < 0:
                    legs[0]["side"] = "BUY"
                    for leg in legs[1:]:
                        leg["side"] = "SELL"
                signals.append(
                    Signal(
                        strategy="index_vs_stock",
                        symbol=index_symbol,
                        expiry=str(config.get("expiry", "")),
                        strike=None,
                        edge_rupees=abs(edge),
                        side="SELL_INDEX_FUT_BUY_BASKET" if edge > 0 else "BUY_INDEX_FUT_SELL_BASKET",
                        reason="Configured future price deviates from weighted cash basket.",
                        features={"edge": abs(edge), "future_price": future_price, "basket_spot": basket_spot, "notional": basket_spot},
                        legs=legs,
                    )
                )
        return signals

    def _carry(self, snapshot: MarketSnapshot, df: pd.DataFrame) -> list[Signal]:
        config = self.settings.strategies.get("carry", {})
        futures_prices = self._futures_price_map(snapshot, config.get("futures_prices", {}))
        dividend_yields = config.get("dividend_yields", {})
        min_edge = float(config.get("min_edge_rupees", 5.0))
        if not futures_prices:
            return []
        spot_by_symbol = df.groupby("symbol")["underlying_price"].first().to_dict()
        expiries = self._expiry_map(snapshot, df)
        days = parse_days_to_expiry(pd.Series(expiries), snapshot.as_of).to_dict()
        signals: list[Signal] = []
        for symbol, future_price in futures_prices.items():
            spot = float(spot_by_symbol.get(symbol, 0.0))
            if not spot:
                continue
            rate = latest_rate_value(snapshot.rates, float(config.get("risk_free_rate", 0.065)))
            div_yield = latest_dividend_yield(
                snapshot.corporate_actions,
                symbol,
                float(dividend_yields.get(symbol, 0.0)),
            )
            fair = spot / discount_factor(rate - div_yield, float(days.get(symbol, 0.0)))
            edge = float(future_price) - fair
            if abs(edge) < min_edge:
                continue
            signals.append(
                Signal(
                    strategy="dividend_interest_carry",
                    symbol=str(symbol),
                    expiry=str(expiries.get(symbol, "")),
                    strike=None,
                    edge_rupees=abs(edge),
                    side="SELL_FUT_BUY_SPOT" if edge > 0 else "BUY_FUT_SELL_SPOT",
                    reason="Future price differs from carry-adjusted fair value.",
                    features={
                        "edge": abs(edge),
                        "future_price": float(future_price),
                        "fair_value": fair,
                        "notional": spot,
                        "rate": rate,
                        "dividend_yield": div_yield,
                    },
                    legs=[
                        {"symbol": self._future_leg_symbol(snapshot, symbol), "side": "SELL" if edge > 0 else "BUY", "quantity": 1, "price": float(future_price), "asset_type": "FUTURE"},
                        {"symbol": symbol, "side": "BUY" if edge > 0 else "SELL", "quantity": 1, "exchange": "NSE_EQ", "price": spot, "asset_type": "EQUITY"},
                    ],
                )
            )
        return signals

    def _futures_price_map(self, snapshot: MarketSnapshot, configured: dict) -> dict[str, float]:
        mapping: dict[str, float] = {}
        for key, value in configured.items():
            mapping[str(key).strip().upper()] = float(value)
        if not snapshot.futures.empty:
            for row in snapshot.futures.to_dict(orient="records"):
                symbol = str(row.get("symbol", "")).strip().upper()
                if not symbol:
                    continue
                mapping[symbol] = float(row.get("future_close", 0.0) or 0.0)
                mapping[f"{symbol}_FUT"] = float(row.get("future_close", 0.0) or 0.0)
        return mapping

    def _expiry_map(self, snapshot: MarketSnapshot, df: pd.DataFrame) -> dict:
        expiries = df.groupby("symbol")["expiry"].first().to_dict()
        if not snapshot.futures.empty:
            for row in snapshot.futures.to_dict(orient="records"):
                symbol = str(row.get("symbol", "")).strip().upper()
                expiry = row.get("expiry")
                if symbol and expiry:
                    expiries[symbol] = expiry
        return expiries

    def _future_leg_symbol(self, snapshot: MarketSnapshot, symbol: str) -> str:
        if not snapshot.futures.empty:
            matched = snapshot.futures.loc[snapshot.futures["symbol"].astype(str).str.upper() == str(symbol).upper()]
            if not matched.empty:
                return f"{symbol}_{matched.iloc[0]['expiry']}_FUT"
        return f"{symbol}_FUT"
