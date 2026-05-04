from pathlib import Path
from typing import List

import joblib
import pandas as pd

from .config import ModelSettings
from .models import Signal


class SignalScorer:
    def __init__(self, settings: ModelSettings) -> None:
        self.settings = settings
        self.model = None
        if settings.enabled and Path(settings.path).exists():
            self.model = joblib.load(settings.path)

    def score(self, _: pd.DataFrame, signals: List[Signal]) -> List[Signal]:
        if not self.model or not signals:
            return signals

        for signal in signals:
            if not signal.features:
                continue
            X = pd.DataFrame([signal.features])
            feature_names = list(getattr(self.model, "feature_names_in_", []))
            for column in feature_names:
                if column not in X.columns:
                    X[column] = 0.0
            if feature_names:
                X = X.reindex(columns=feature_names, fill_value=0.0)
            if hasattr(self.model, "predict_proba"):
                signal.ml_score = float(self.model.predict_proba(X)[0][1])
            else:
                signal.ml_score = float(self.model.predict(X)[0])

        return signals
