from typing import List

import pandas as pd

from .config import Thresholds
from .features import build_feature_frame
from .models import Signal


def detect_signals(df: pd.DataFrame, thresholds: Thresholds) -> List[Signal]:
    feature_df = build_feature_frame(df)
    signals: List[Signal] = []

    for row in feature_df.to_dict(orient="records"):
        if row["future_vs_synth_long"] > thresholds.min_edge_rupees:
            signals.append(
                Signal(
                    strategy="synthetic_long_short_future",
                    symbol=row["symbol"],
                    expiry=row["expiry"],
                    strike=float(row["strike"]),
                    edge_rupees=float(row["future_vs_synth_long"]),
                    side="BUY_SYNTH_SELL_FUT",
                    reason="Futures price above synthetic long cost.",
                )
            )

        if row["future_vs_synth_short"] > thresholds.min_edge_rupees:
            signals.append(
                Signal(
                    strategy="long_future_short_synthetic",
                    symbol=row["symbol"],
                    expiry=row["expiry"],
                    strike=float(row["strike"]),
                    edge_rupees=float(row["future_vs_synth_short"]),
                    side="BUY_FUT_SELL_SYNTH",
                    reason="Synthetic short is richer than futures.",
                )
            )

    return sorted(signals, key=lambda item: item.edge_rupees, reverse=True)
