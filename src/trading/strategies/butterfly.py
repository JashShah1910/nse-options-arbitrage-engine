from __future__ import annotations

from ..models import MarketSnapshot, Signal
from .base import StrategyDetector
from .common import option_mid


class ButterflyCondorStrategy(StrategyDetector):
    def detect(self, snapshot: MarketSnapshot) -> list[Signal]:
        df = snapshot.option_chain.copy()
        if df.empty:
            return []
        df["mid"] = df.apply(option_mid, axis=1)
        config = self.settings.strategies.get("butterfly", {})
        enable_butterfly = bool(config.get("enable_butterfly", True))
        enable_condor = bool(config.get("enable_condor", True))
        signals: list[Signal] = []
        if enable_butterfly:
            signals.extend(self._butterflies(df))
        if enable_condor:
            signals.extend(self._condors(df))
        return signals

    def _butterflies(self, df):
        min_edge = float(self.settings.strategies.get("butterfly", {}).get("min_convexity_edge", 2.0))
        signals: list[Signal] = []
        for (symbol, expiry, option_type), group in df.groupby(["symbol", "expiry", "option_type"]):
            group = group.sort_values("strike").reset_index(drop=True)
            for i in range(1, len(group) - 1):
                left = group.iloc[i - 1]
                center = group.iloc[i]
                right = group.iloc[i + 1]
                if not (float(center["strike"]) - float(left["strike"]) == float(right["strike"]) - float(center["strike"])):
                    continue
                convexity = (2.0 * float(center["mid"])) - float(left["mid"]) - float(right["mid"])
                if abs(convexity) < min_edge:
                    continue
                if convexity > 0:
                    side = "LONG_WINGS_SHORT_BODY"
                    legs = [
                        {"symbol": left["contract_symbol"], "side": "BUY", "quantity": int(left.get("lot_size", 1)), "price": float(left["mid"]), "asset_type": "OPTION"},
                        {"symbol": center["contract_symbol"], "side": "SELL", "quantity": int(center.get("lot_size", 1)) * 2, "price": float(center["mid"]), "asset_type": "OPTION"},
                        {"symbol": right["contract_symbol"], "side": "BUY", "quantity": int(right.get("lot_size", 1)), "price": float(right["mid"]), "asset_type": "OPTION"},
                    ]
                else:
                    side = "SHORT_WINGS_LONG_BODY"
                    legs = [
                        {"symbol": left["contract_symbol"], "side": "SELL", "quantity": int(left.get("lot_size", 1)), "price": float(left["mid"]), "asset_type": "OPTION"},
                        {"symbol": center["contract_symbol"], "side": "BUY", "quantity": int(center.get("lot_size", 1)) * 2, "price": float(center["mid"]), "asset_type": "OPTION"},
                        {"symbol": right["contract_symbol"], "side": "SELL", "quantity": int(right.get("lot_size", 1)), "price": float(right["mid"]), "asset_type": "OPTION"},
                    ]
                signals.append(
                    Signal(
                        strategy="butterfly",
                        symbol=str(symbol),
                        expiry=str(expiry),
                        strike=float(center["strike"]),
                        edge_rupees=abs(float(convexity)),
                        side=side,
                        reason="Smile convexity deviates from neighboring strikes.",
                        features={"edge": abs(float(convexity)), "notional": float(center.get("underlying_price", 0.0))},
                        legs=legs,
                    )
                )
        return signals

    def _condors(self, df):
        min_edge = float(self.settings.strategies.get("condor", {}).get("min_edge_rupees", 2.0))
        signals: list[Signal] = []
        for (symbol, expiry, option_type), group in df.groupby(["symbol", "expiry", "option_type"]):
            group = group.sort_values("strike").reset_index(drop=True)
            for i in range(len(group) - 3):
                legs_df = group.iloc[i : i + 4]
                widths = legs_df["strike"].diff().dropna().tolist()
                if len(set(round(float(w), 6) for w in widths)) != 1:
                    continue
                debit = float(legs_df.iloc[0]["mid"]) - float(legs_df.iloc[1]["mid"]) - float(legs_df.iloc[2]["mid"]) + float(legs_df.iloc[3]["mid"])
                if abs(debit) < min_edge:
                    continue
                side = "LONG_CONDOR" if debit < 0 else "SHORT_CONDOR"
                multiplier = 1 if debit < 0 else -1
                legs = []
                for idx, row in legs_df.iterrows():
                    default_side = "BUY" if idx in (legs_df.index[0], legs_df.index[-1]) else "SELL"
                    side_value = default_side if multiplier == 1 else ("SELL" if default_side == "BUY" else "BUY")
                    legs.append({"symbol": row["contract_symbol"], "side": side_value, "quantity": int(row.get("lot_size", 1)), "price": float(row["mid"]), "asset_type": "OPTION"})
                signals.append(
                    Signal(
                        strategy="condor",
                        symbol=str(symbol),
                        expiry=str(expiry),
                        strike=float(legs_df.iloc[1]["strike"]),
                        edge_rupees=abs(float(debit)),
                        side=side,
                        reason="Four-strike wing pricing is inconsistent with adjacent verticals.",
                        features={"edge": abs(float(debit)), "notional": float(legs_df.iloc[1].get("underlying_price", 0.0))},
                        legs=legs,
                    )
                )
        return signals
