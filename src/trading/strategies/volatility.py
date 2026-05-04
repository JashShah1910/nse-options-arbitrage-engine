from __future__ import annotations

from ..models import MarketSnapshot, Signal
from .base import StrategyDetector
from .common import atm_rows, realized_vol


class VolatilityArbitrageStrategy(StrategyDetector):
    def detect(self, snapshot: MarketSnapshot) -> list[Signal]:
        df = snapshot.option_chain.copy()
        if df.empty or "iv" not in df.columns:
            return []

        min_gap = float(self.settings.strategies.get("volatility", {}).get("min_iv_realized_gap", 4.0))
        signals: list[Signal] = []
        atm = atm_rows(df)
        for (symbol, expiry), group in atm.groupby(["symbol", "expiry"]):
            if set(group["option_type"]) != {"CE", "PE"}:
                continue
            call_row = group.loc[group["option_type"] == "CE"].iloc[0]
            put_row = group.loc[group["option_type"] == "PE"].iloc[0]
            atm_iv = (float(call_row.get("iv", 0.0)) + float(put_row.get("iv", 0.0))) / 2.0
            rv = realized_vol(snapshot.history, str(symbol))
            if rv is None or abs(atm_iv - rv) < min_gap:
                continue
            sell_vol = atm_iv > rv
            order_side = "SELL" if sell_vol else "BUY"
            signals.append(
                Signal(
                    strategy="volatility_arbitrage",
                    symbol=str(symbol),
                    expiry=str(expiry),
                    strike=float(call_row["strike"]),
                    edge_rupees=abs(atm_iv - rv),
                    side="SHORT_STRADDLE" if sell_vol else "LONG_STRADDLE",
                    reason="ATM implied volatility diverges from realized volatility.",
                    features={"edge": abs(atm_iv - rv), "atm_iv": atm_iv, "realized_vol": rv, "notional": float(call_row["underlying_price"])},
                    legs=[
                        {"symbol": call_row["contract_symbol"], "side": order_side, "quantity": int(call_row.get("lot_size", 1)), "price": float(call_row.get("ltp", 0.0)), "asset_type": "OPTION"},
                        {"symbol": put_row["contract_symbol"], "side": order_side, "quantity": int(put_row.get("lot_size", 1)), "price": float(put_row.get("ltp", 0.0)), "asset_type": "OPTION"},
                    ],
                )
            )
        return signals
