import numpy as np
import pandas as pd

FEATURE_COLUMNS = [
    "parity_gap_long",
    "parity_gap_short",
    "future_vs_synth_long",
    "future_vs_synth_short",
    "spread_cost",
    "days_to_expiry",
    "moneyness",
    "annualized_edge",
]


def build_feature_frame(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()

    discount = np.exp(-out["risk_free_rate"].fillna(0.0) * out["days_to_expiry"] / 365.0)
    pv_strike = out["strike"] * discount

    synth_long = out["call_ask"] - out["put_bid"] + pv_strike
    synth_short = out["call_bid"] - out["put_ask"] + pv_strike

    out["parity_gap_long"] = out["underlying_price"] - synth_long
    out["parity_gap_short"] = synth_short - out["underlying_price"]
    out["future_vs_synth_long"] = out["futures_price"] - synth_long
    out["future_vs_synth_short"] = synth_short - out["futures_price"]
    out["spread_cost"] = (out["call_ask"] - out["call_bid"]) + (out["put_ask"] - out["put_bid"])
    out["moneyness"] = (out["underlying_price"] - out["strike"]) / out["underlying_price"].replace(0, np.nan)
    out["annualized_edge"] = (
        np.maximum(out["future_vs_synth_long"], out["future_vs_synth_short"]) / out["underlying_price"]
    ) * (365.0 / out["days_to_expiry"].clip(lower=1))

    return out.fillna(0.0)
