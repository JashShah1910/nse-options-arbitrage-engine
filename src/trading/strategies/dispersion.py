from __future__ import annotations

from ..models import MarketSnapshot, Signal
from .base import StrategyDetector
from .common import atm_rows


class DispersionStrategy(StrategyDetector):
    def detect(self, snapshot: MarketSnapshot) -> list[Signal]:
        config = self.settings.strategies.get("dispersion", {})
        df = atm_rows(snapshot.option_chain.copy())
        if df.empty:
            return []
        index_symbol = config.get("index_symbol") or self._infer_index_symbol(df)
        components = config.get("components") or self._infer_components(df, index_symbol)
        if not index_symbol or not components:
            return []

        index_df = df.loc[df["symbol"] == index_symbol]
        if index_df.empty or set(index_df["option_type"]) != {"CE", "PE"}:
            return []

        index_iv = float(index_df["iv"].mean())
        basket_iv = 0.0
        basket_rows: list[dict] = []
        for component in components:
            symbol = component["symbol"]
            weight = float(component["weight"])
            comp_df = df.loc[df["symbol"] == symbol]
            if comp_df.empty:
                return []
            basket_iv += float(comp_df["iv"].mean()) * weight
            basket_rows.append({"rows": comp_df, "weight": weight})

        edge = abs(index_iv - basket_iv)
        min_gap = float(config.get("min_iv_gap", 3.0))
        if edge < min_gap:
            return []

        sell_index = index_iv > basket_iv
        index_side = "SELL" if sell_index else "BUY"
        component_side = "BUY" if sell_index else "SELL"
        legs = []
        for _, row in index_df.iterrows():
            legs.append({"symbol": row["contract_symbol"], "side": index_side, "quantity": int(row.get("lot_size", 1)), "price": float(row.get("ltp", 0.0)), "asset_type": "OPTION"})
        for basket_row in basket_rows:
            weight = basket_row["weight"]
            for _, row in basket_row["rows"].iterrows():
                qty = max(1, int(float(row.get("lot_size", 1)) * weight))
                legs.append({"symbol": row["contract_symbol"], "side": component_side, "quantity": qty, "price": float(row.get("ltp", 0.0)), "asset_type": "OPTION"})

        return [
            Signal(
                strategy="dispersion",
                symbol=index_symbol,
                expiry=str(index_df["expiry"].iloc[0]),
                strike=None,
                edge_rupees=edge,
                side="SELL_INDEX_BUY_COMPONENTS" if sell_index else "BUY_INDEX_SELL_COMPONENTS",
                reason="Index ATM volatility diverges from weighted constituent volatility.",
                features={"edge": edge, "index_iv": index_iv, "basket_iv": basket_iv, "notional": float(index_df["underlying_price"].iloc[0])},
                legs=legs,
            )
        ]

    def _infer_index_symbol(self, df):
        candidates = [symbol for symbol in df["symbol"].unique() if "NIFTY" in str(symbol).upper()]
        return candidates[0] if candidates else None

    def _infer_components(self, df, index_symbol):
        non_index = (
            df.loc[df["symbol"] != index_symbol]
            .groupby("symbol")["oi"]
            .sum()
            .sort_values(ascending=False)
            .head(2)
            .index.tolist()
        )
        if len(non_index) < 2:
            return []
        weight = 1.0 / len(non_index)
        return [{"symbol": symbol, "weight": weight} for symbol in non_index]
