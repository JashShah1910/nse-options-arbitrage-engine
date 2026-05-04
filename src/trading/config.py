from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml


@dataclass
class RiskSettings:
    stop_after_n_losses: int = 3
    max_daily_loss: float = 5000.0
    dry_run: bool = True
    intraday_only: bool = True
    allow_overnight_positions: bool = False
    square_off_time: str = "15:20"


@dataclass
class BrokerSettings:
    name: str = "paper"
    access_token: str = ""
    base_url: str = ""
    product: str = "D"
    validity: str = "DAY"


@dataclass
class ModelSettings:
    enabled: bool = False
    path: str = "model.joblib"
    min_score: float = 0.55


@dataclass
class FeedSettings:
    provider: str = "csv"
    symbols: list[str] = field(default_factory=list)
    indices: list[str] = field(default_factory=lambda: ["NIFTY", "BANKNIFTY"])
    equities: list[str] = field(default_factory=list)
    instrument_master_path: str = ""
    poll_seconds: int = 5
    request_timeout_seconds: int = 10
    csv_path: str = "sample_snapshot.csv"
    persistence_dir: str = "runtime"
    history_path: str = "runtime/underlying_history.csv"
    historical_dir: str = "historical_data"
    daily_start_dir: str = "data/daily_start"
    enrichment_dir: str = "data/enrichments"


@dataclass
class Settings:
    mode: str
    risk: RiskSettings
    broker: BrokerSettings
    model: ModelSettings
    feed: FeedSettings
    strategies: dict[str, Any]
    capital: dict[str, Any]


def load_settings(path: Path) -> Settings:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    feed_raw = raw.get("feed", {})
    return Settings(
        mode=raw.get("mode", "paper"),
        risk=RiskSettings(**raw.get("risk", {})),
        broker=BrokerSettings(**raw.get("broker", {})),
        model=ModelSettings(**raw.get("model", {})),
        feed=FeedSettings(
            provider=feed_raw.get("provider", "csv"),
            symbols=feed_raw.get("symbols", []),
            indices=feed_raw.get("indices", ["NIFTY", "BANKNIFTY"]),
            equities=feed_raw.get("equities", []),
            instrument_master_path=feed_raw.get("instrument_master_path", ""),
            poll_seconds=int(feed_raw.get("poll_seconds", 5)),
            request_timeout_seconds=int(feed_raw.get("request_timeout_seconds", 10)),
            csv_path=feed_raw.get("csv_path", "sample_snapshot.csv"),
            persistence_dir=feed_raw.get("persistence_dir", "runtime"),
            history_path=feed_raw.get("history_path", "runtime/underlying_history.csv"),
            historical_dir=feed_raw.get("historical_dir", "historical_data"),
            daily_start_dir=feed_raw.get("daily_start_dir", "data/daily_start"),
            enrichment_dir=feed_raw.get("enrichment_dir", "data/enrichments"),
        ),
        strategies=raw.get("strategies", {}),
        capital=raw.get("capital", {}),
    )
