from __future__ import annotations

from ..models import MarketSnapshot, Signal
from .base import StrategyDetector
from .common import option_mid, parse_days_to_expiry


class CalendarStrategy(StrategyDetector):
    def detect(self, snapshot: MarketSnapshot) -> list[Signal]:
        df = snapshot.option_chain.copy()
        if df.empty or "iv" not in df.columns:
            return []

        df["days_to_expiry"] = parse_days_to_expiry(df["expiry"], snapshot.as_of)
        df["mid"] = df.apply(option_mid, axis=1)
        min_gap = float(self.settings.strategies.get("calendar", {}).get("min_iv_gap", 2.0))
        min_days_gap = float(self.settings.strategies.get("calendar", {}).get("min_days_gap", 5.0))
        signals: list[Signal] = []

        for (symbol, strike, option_type), group in df.groupby(["symbol", "strike", "option_type"]):
            group = group.sort_values("days_to_expiry")
            rows = group.to_dict(orient="records")
            for near, far in zip(rows, rows[1:]):
                tenor_gap = float(far["days_to_expiry"]) - float(near["days_to_expiry"])
                iv_gap = float(far.get("iv", 0.0)) - float(near.get("iv", 0.0))
                if tenor_gap < min_days_gap or abs(iv_gap) < min_gap:
                    continue
                if iv_gap > 0:
                    side = "SELL_FAR_BUY_NEAR"
                    legs = [
                        {"symbol": far["contract_symbol"], "side": "SELL", "quantity": int(far.get("lot_size", 1)), "price": float(far["mid"]), "asset_type": "OPTION"},
                        {"symbol": near["contract_symbol"], "side": "BUY", "quantity": int(near.get("lot_size", 1)), "price": float(near["mid"]), "asset_type": "OPTION"},
                    ]
                    reason = "Far expiry IV is rich versus near expiry."
                else:
                    side = "BUY_FAR_SELL_NEAR"
                    legs = [
                        {"symbol": far["contract_symbol"], "side": "BUY", "quantity": int(far.get("lot_size", 1)), "price": float(far["mid"]), "asset_type": "OPTION"},
                        {"symbol": near["contract_symbol"], "side": "SELL", "quantity": int(near.get("lot_size", 1)), "price": float(near["mid"]), "asset_type": "OPTION"},
                    ]
                    reason = "Far expiry IV is cheap versus near expiry."
                signals.append(
                    Signal(
                        strategy="calendar_spread",
                        symbol=str(symbol),
                        expiry=str(far["expiry"]),
                        strike=float(strike),
                        edge_rupees=abs(float(iv_gap)),
                        side=side,
                        reason=reason,
                        features={
                            "edge": abs(float(iv_gap)),
                            "tenor_gap": tenor_gap,
                            "near_iv": float(near.get("iv", 0.0)),
                            "far_iv": float(far.get("iv", 0.0)),
                            "notional": float(far.get("underlying_price", 0.0)) * float(far.get("lot_size", 1)),
                        },
                        legs=legs,
                    )
                )
        return signals
