from __future__ import annotations

import pandas as pd

from ..models import MarketSnapshot, Signal
from .base import StrategyDetector
from .common import discount_factor, option_mid, parse_days_to_expiry


class ParityAndBoxStrategy(StrategyDetector):
    def detect(self, snapshot: MarketSnapshot) -> list[Signal]:
        df = snapshot.option_chain.copy()
        if df.empty:
            return []

        pair_df = self._build_pairs(df, snapshot.as_of)
        parity_config = self.settings.strategies.get("parity", {})
        min_edge = float(parity_config.get("min_edge_rupees", 3.0))
        enable_conversion_reversal = bool(parity_config.get("enable_conversion_reversal", True))
        enable_synthetic_forward = bool(parity_config.get("enable_synthetic_forward", True))
        enable_box_spread = bool(parity_config.get("enable_box_spread", True))
        signals = self._detect_parity(
            pair_df,
            min_edge,
            enable_conversion_reversal=enable_conversion_reversal,
            enable_synthetic_forward=enable_synthetic_forward,
        )
        if enable_box_spread:
            signals.extend(self._detect_box(pair_df, min_edge))
        return signals

    def _build_pairs(self, df: pd.DataFrame, as_of: str) -> pd.DataFrame:
        df = df.copy()
        df["days_to_expiry"] = parse_days_to_expiry(df["expiry"], as_of)
        df["mid"] = df.apply(option_mid, axis=1)
        if "risk_free_rate" in df.columns:
            df["rate"] = pd.to_numeric(df["risk_free_rate"], errors="coerce").fillna(0.065)
        else:
            df["rate"] = 0.065

        ce = (
            df.loc[df["option_type"] == "CE"]
            .rename(columns={"bid": "call_bid", "ask": "call_ask", "mid": "call_mid", "contract_symbol": "call_symbol"})
            .drop(columns=["option_type"])
        )
        pe = (
            df.loc[df["option_type"] == "PE"]
            .rename(columns={"bid": "put_bid", "ask": "put_ask", "mid": "put_mid", "contract_symbol": "put_symbol"})
            .drop(columns=["option_type"])
        )

        keys = ["timestamp", "symbol", "expiry", "strike", "underlying_price", "days_to_expiry", "lot_size", "rate"]
        return ce.merge(pe, on=keys, how="inner")

    def _detect_parity(
        self,
        pair_df: pd.DataFrame,
        min_edge: float,
        enable_conversion_reversal: bool,
        enable_synthetic_forward: bool,
    ) -> list[Signal]:
        signals: list[Signal] = []
        for row in pair_df.to_dict(orient="records"):
            pv_strike = float(row["strike"]) * discount_factor(float(row["rate"]), float(row["days_to_expiry"]))
            synthetic_long = float(row["call_ask"]) - float(row["put_bid"]) + pv_strike
            synthetic_short = float(row["call_bid"]) - float(row["put_ask"]) + pv_strike
            spot = float(row["underlying_price"])
            conversion_edge = synthetic_short - spot
            reversal_edge = spot - synthetic_long
            base_features = {
                "days_to_expiry": float(row["days_to_expiry"]),
                "spread_cost": (float(row["call_ask"]) - float(row["call_bid"])) + (float(row["put_ask"]) - float(row["put_bid"])),
                "notional": float(row["lot_size"]) * spot,
            }

            if enable_conversion_reversal and conversion_edge > min_edge:
                signals.append(
                    Signal(
                        strategy="conversion_reversal",
                        symbol=str(row["symbol"]),
                        expiry=str(row["expiry"]),
                        strike=float(row["strike"]),
                        edge_rupees=float(conversion_edge),
                        side="SELL_SYNTH_BUY_SPOT",
                        reason="Synthetic short is richer than spot.",
                        features={**base_features, "edge": float(conversion_edge)},
                        legs=[
                            {"symbol": row["call_symbol"], "side": "SELL", "quantity": int(row["lot_size"]), "price": float(row["call_mid"]), "asset_type": "OPTION"},
                            {"symbol": row["put_symbol"], "side": "BUY", "quantity": int(row["lot_size"]), "price": float(row["put_mid"]), "asset_type": "OPTION"},
                        ],
                    )
                )

            if enable_synthetic_forward and reversal_edge > min_edge:
                signals.append(
                    Signal(
                        strategy="synthetic_forward",
                        symbol=str(row["symbol"]),
                        expiry=str(row["expiry"]),
                        strike=float(row["strike"]),
                        edge_rupees=float(reversal_edge),
                        side="BUY_SYNTH_SELL_SPOT",
                        reason="Synthetic long is cheaper than spot.",
                        features={**base_features, "edge": float(reversal_edge)},
                        legs=[
                            {"symbol": row["call_symbol"], "side": "BUY", "quantity": int(row["lot_size"]), "price": float(row["call_mid"]), "asset_type": "OPTION"},
                            {"symbol": row["put_symbol"], "side": "SELL", "quantity": int(row["lot_size"]), "price": float(row["put_mid"]), "asset_type": "OPTION"},
                        ],
                    )
                )
        return signals

    def _detect_box(self, pair_df: pd.DataFrame, min_edge: float) -> list[Signal]:
        signals: list[Signal] = []
        for (symbol, expiry), group in pair_df.sort_values("strike").groupby(["symbol", "expiry"]):
            rows = group.to_dict(orient="records")
            for low, high in zip(rows, rows[1:]):
                width = float(high["strike"]) - float(low["strike"])
                if width <= 0:
                    continue
                fair_value = width * discount_factor(float(low["rate"]), float(low["days_to_expiry"]))
                long_box_cost = float(low["call_ask"]) - float(low["put_bid"]) - float(high["call_bid"]) + float(high["put_ask"])
                short_box_credit = float(low["call_bid"]) - float(low["put_ask"]) - float(high["call_ask"]) + float(high["put_bid"])
                if fair_value - long_box_cost > min_edge:
                    signals.append(
                        Signal(
                            strategy="box_spread",
                            symbol=str(symbol),
                            expiry=str(expiry),
                            strike=float(low["strike"]),
                            edge_rupees=float(fair_value - long_box_cost),
                            side="LONG_BOX",
                            reason="Long box debit is below discounted strike differential.",
                            features={"edge": float(fair_value - long_box_cost), "notional": width * float(low["lot_size"])},
                            legs=[
                                {"symbol": low["call_symbol"], "side": "BUY", "quantity": int(low["lot_size"]), "price": float(low["call_mid"]), "asset_type": "OPTION"},
                                {"symbol": low["put_symbol"], "side": "SELL", "quantity": int(low["lot_size"]), "price": float(low["put_mid"]), "asset_type": "OPTION"},
                                {"symbol": high["call_symbol"], "side": "SELL", "quantity": int(low["lot_size"]), "price": float(high["call_mid"]), "asset_type": "OPTION"},
                                {"symbol": high["put_symbol"], "side": "BUY", "quantity": int(low["lot_size"]), "price": float(high["put_mid"]), "asset_type": "OPTION"},
                            ],
                        )
                    )
                if short_box_credit - fair_value > min_edge:
                    signals.append(
                        Signal(
                            strategy="box_spread",
                            symbol=str(symbol),
                            expiry=str(expiry),
                            strike=float(low["strike"]),
                            edge_rupees=float(short_box_credit - fair_value),
                            side="SHORT_BOX",
                            reason="Short box credit is above discounted strike differential.",
                            features={"edge": float(short_box_credit - fair_value), "notional": width * float(low["lot_size"])},
                            legs=[
                                {"symbol": low["call_symbol"], "side": "SELL", "quantity": int(low["lot_size"]), "price": float(low["call_mid"]), "asset_type": "OPTION"},
                                {"symbol": low["put_symbol"], "side": "BUY", "quantity": int(low["lot_size"]), "price": float(low["put_mid"]), "asset_type": "OPTION"},
                                {"symbol": high["call_symbol"], "side": "BUY", "quantity": int(low["lot_size"]), "price": float(high["call_mid"]), "asset_type": "OPTION"},
                                {"symbol": high["put_symbol"], "side": "SELL", "quantity": int(low["lot_size"]), "price": float(high["put_mid"]), "asset_type": "OPTION"},
                            ],
                        )
                    )
        return signals
