from pathlib import Path

import pandas as pd

from ..config import FeedSettings
from ..enrichments import load_enrichments
from ..models import MarketSnapshot
from .base import MarketDataFeed
from .support import load_latest_daily_basis


class CSVFeed(MarketDataFeed):
    def __init__(self, settings: FeedSettings) -> None:
        self.settings = settings

    def fetch(self, data_path: Path | None = None) -> MarketSnapshot:
        csv_path = data_path or Path(self.settings.csv_path)
        df = pd.read_csv(csv_path)
        history = self._load_history()
        futures = load_latest_daily_basis(self.settings)
        as_of = str(df["timestamp"].iloc[0]) if "timestamp" in df.columns and not df.empty else ""
        rates, corporate_actions = load_enrichments(Path(self.settings.enrichment_dir), as_of)
        return MarketSnapshot(
            as_of=as_of,
            option_chain=df,
            futures=futures,
            history=history,
            rates=rates,
            corporate_actions=corporate_actions,
        )

    def _load_history(self) -> pd.DataFrame:
        history_path = Path(self.settings.history_path)
        if history_path.exists():
            return pd.read_csv(history_path)
        return pd.DataFrame(columns=["timestamp", "symbol", "close"])
