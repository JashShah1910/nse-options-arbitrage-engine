from __future__ import annotations

from ..models import MarketSnapshot, Signal
from .base import StrategyDetector
from .common import atm_rows


class StatisticalArbitrageStrategy(StrategyDetector):
    def detect(self, snapshot: MarketSnapshot) -> list[Signal]:
        config = self.settings.strategies.get("stat_arb", {})
        df = atm_rows(snapshot.option_chain.copy())
        if df.empty:
            return []
        pairs = config.get("pairs") or self._infer_pairs(df)
        if not pairs:
            return []
        iv_map = {symbol: float(group["iv"].mean()) for symbol, group in df.groupby("symbol")}
        signals: list[Signal] = []
        threshold = float(config.get("min_zscore", 1.5))
        for pair in pairs:
            left = pair["left"]
            right = pair["right"]
            mean_spread = float(pair.get("mean_spread", 0.0))
            std_spread = float(pair.get("std_spread", 1.0))
            if left not in iv_map or right not in iv_map or std_spread == 0:
                continue
            spread = iv_map[left] - iv_map[right]
            zscore = (spread - mean_spread) / std_spread
            if abs(zscore) < threshold:
                continue
            buy_symbol = right if zscore > 0 else left
            sell_symbol = left if zscore > 0 else right
            legs = []
            for _, row in df.loc[df["symbol"] == buy_symbol].iterrows():
                legs.append({"symbol": row["contract_symbol"], "side": "BUY", "quantity": int(row.get("lot_size", 1)), "price": float(row.get("ltp", 0.0)), "asset_type": "OPTION"})
            for _, row in df.loc[df["symbol"] == sell_symbol].iterrows():
                legs.append({"symbol": row["contract_symbol"], "side": "SELL", "quantity": int(row.get("lot_size", 1)), "price": float(row.get("ltp", 0.0)), "asset_type": "OPTION"})
            signals.append(
                Signal(
                    strategy="statistical_arbitrage",
                    symbol=f"{left}-{right}",
                    expiry=str(df.loc[df["symbol"] == buy_symbol, "expiry"].iloc[0]),
                    strike=None,
                    edge_rupees=abs(zscore),
                    side="BUY_CHEAP_IV_SELL_RICH_IV",
                    reason="Relative ATM volatility spread exceeds configured z-score threshold.",
                    features={"edge": abs(zscore), "spread": spread, "zscore": zscore, "notional": float(df.loc[df["symbol"] == buy_symbol, "underlying_price"].iloc[0])},
                    legs=legs,
                )
            )
        return signals

    def _infer_pairs(self, df):
        symbols = (
            df.groupby("symbol")["oi"]
            .sum()
            .sort_values(ascending=False)
            .index.tolist()
        )
        non_index = [symbol for symbol in symbols if "NIFTY" not in str(symbol).upper()]
        if len(non_index) < 2:
            return []
        return [{"left": non_index[0], "right": non_index[1], "mean_spread": 0.0, "std_spread": 1.0}]
