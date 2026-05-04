from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from .storage import initialize_dataset_layout, partitioned_day_dir, write_frame


@dataclass
class EnrichmentBuildResult:
    rates_rows: int
    corporate_action_rows: int


def build_enrichment_tables(
    output_root: Path,
    rates_frame: pd.DataFrame | None = None,
    corporate_actions_frame: pd.DataFrame | None = None,
    storage_format: str = "csv",
) -> EnrichmentBuildResult:
    layout = initialize_dataset_layout(output_root)
    enrichment_root = layout["analytics"] / "enrichments"
    rates_root = enrichment_root / "rates"
    actions_root = enrichment_root / "corporate_actions"
    rates_root.mkdir(parents=True, exist_ok=True)
    actions_root.mkdir(parents=True, exist_ok=True)

    rates_rows = 0
    if rates_frame is not None and not rates_frame.empty:
        normalized_rates = normalize_rates_frame(rates_frame)
        for trading_date, group in normalized_rates.groupby("trading_date"):
            day_dir = partitioned_day_dir(rates_root, trading_date)
            write_frame(group.reset_index(drop=True), day_dir / "rates", storage_format)
            rates_rows += len(group)

    action_rows = 0
    if corporate_actions_frame is not None and not corporate_actions_frame.empty:
        normalized_actions = normalize_corporate_actions_frame(corporate_actions_frame)
        for action_date, group in normalized_actions.groupby("action_date"):
            day_dir = partitioned_day_dir(actions_root, action_date)
            write_frame(group.reset_index(drop=True), day_dir / "corporate_actions", storage_format)
            action_rows += len(group)

    return EnrichmentBuildResult(rates_rows=rates_rows, corporate_action_rows=action_rows)


def normalize_rates_frame(frame: pd.DataFrame) -> pd.DataFrame:
    lower_map = {column.lower(): column for column in frame.columns}
    date_col = _first_present(lower_map, ["trading_date", "date", "as_of", "timestamp"])
    rate_col = _first_present(lower_map, ["rate", "value", "interest_rate", "mibor", "repo_rate"])
    name_col = _first_present(lower_map, ["rate_name", "name", "series", "benchmark"])
    if not date_col or not rate_col:
        raise ValueError("Rates input must contain a date column and a rate/value column.")

    normalized = pd.DataFrame()
    normalized["trading_date"] = pd.to_datetime(frame[date_col], errors="coerce").dt.strftime("%Y-%m-%d")
    normalized["rate_name"] = frame[name_col].astype(str).str.upper().str.strip() if name_col else "DEFAULT"
    normalized["rate"] = pd.to_numeric(frame[rate_col], errors="coerce")
    normalized = normalized.dropna(subset=["trading_date", "rate"])
    return normalized[["trading_date", "rate_name", "rate"]].drop_duplicates().sort_values(["trading_date", "rate_name"])


def normalize_corporate_actions_frame(frame: pd.DataFrame) -> pd.DataFrame:
    lower_map = {column.lower(): column for column in frame.columns}
    symbol_col = _first_present(lower_map, ["symbol", "ticker", "underlying"])
    date_col = _first_present(lower_map, ["action_date", "ex_date", "date", "effective_date"])
    type_col = _first_present(lower_map, ["action_type", "type", "corporate_action"])
    amount_col = _first_present(lower_map, ["amount", "dividend_amount", "cash_amount"])
    yield_col = _first_present(lower_map, ["annualized_dividend_yield", "dividend_yield", "yield"])
    notes_col = _first_present(lower_map, ["notes", "description", "remark"])
    if not symbol_col or not date_col:
        raise ValueError("Corporate actions input must contain symbol and action date columns.")

    normalized = pd.DataFrame()
    normalized["symbol"] = frame[symbol_col].astype(str).str.upper().str.strip()
    normalized["action_date"] = pd.to_datetime(frame[date_col], errors="coerce").dt.strftime("%Y-%m-%d")
    normalized["action_type"] = (
        frame[type_col].astype(str).str.upper().str.strip() if type_col else "DIVIDEND"
    )
    normalized["amount"] = pd.to_numeric(frame[amount_col], errors="coerce").fillna(0.0) if amount_col else 0.0
    normalized["annualized_dividend_yield"] = (
        pd.to_numeric(frame[yield_col], errors="coerce").fillna(0.0) if yield_col else 0.0
    )
    normalized["notes"] = frame[notes_col].astype(str).str.strip() if notes_col else ""
    normalized = normalized.dropna(subset=["symbol", "action_date"])
    return normalized[
        ["action_date", "symbol", "action_type", "amount", "annualized_dividend_yield", "notes"]
    ].drop_duplicates().sort_values(["action_date", "symbol", "action_type"])


def load_enrichments(enrichment_root: Path, as_of: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    enrichment_root = resolve_enrichment_root(enrichment_root)
    trading_date = str(pd.to_datetime(as_of, errors="coerce").date())
    rates = load_latest_rates(enrichment_root / "rates", trading_date)
    actions = load_corporate_actions(enrichment_root / "corporate_actions", trading_date)
    return rates, actions


def resolve_enrichment_root(path: Path) -> Path:
    direct = path
    nested = path / "analytics" / "enrichments"
    if (direct / "rates").exists() or (direct / "corporate_actions").exists():
        return direct
    if nested.exists():
        return nested
    return direct


def load_latest_rates(rates_root: Path, trading_date: str) -> pd.DataFrame:
    return _load_latest_partitioned_frame(rates_root, trading_date, "rates")


def load_corporate_actions(actions_root: Path, trading_date: str) -> pd.DataFrame:
    if not actions_root.exists():
        return pd.DataFrame()
    partitions = []
    for path in actions_root.rglob("corporate_actions.csv"):
        partitions.append(path)
    for path in actions_root.rglob("corporate_actions.parquet"):
        partitions.append(path)
    frames = []
    for path in sorted(partitions):
        part_date = _date_from_partition_path(path)
        if not part_date or part_date > trading_date:
            continue
        frame = _read_partition_frame(path)
        if not frame.empty:
            frames.append(frame)
    if not frames:
        return pd.DataFrame()
    combined = pd.concat(frames, ignore_index=True)
    return combined.sort_values(["action_date", "symbol"]).reset_index(drop=True)


def latest_rate_value(rates: pd.DataFrame, default: float, rate_name: str = "DEFAULT") -> float:
    if rates.empty or "rate" not in rates.columns:
        return float(default)
    named = rates.loc[rates["rate_name"].astype(str).str.upper() == str(rate_name).upper()]
    target = named if not named.empty else rates
    return float(pd.to_numeric(target["rate"], errors="coerce").dropna().iloc[-1]) if not target.empty else float(default)


def latest_dividend_yield(corporate_actions: pd.DataFrame, symbol: str, default: float = 0.0) -> float:
    if corporate_actions.empty or "symbol" not in corporate_actions.columns:
        return float(default)
    matched = corporate_actions.loc[
        corporate_actions["symbol"].astype(str).str.upper() == str(symbol).upper()
    ]
    if matched.empty or "annualized_dividend_yield" not in matched.columns:
        return float(default)
    values = pd.to_numeric(matched["annualized_dividend_yield"], errors="coerce").dropna()
    return float(values.iloc[-1]) if not values.empty else float(default)


def _load_latest_partitioned_frame(root: Path, trading_date: str, stem: str) -> pd.DataFrame:
    if not root.exists():
        return pd.DataFrame()
    partitions = []
    for path in root.rglob(f"{stem}.csv"):
        partitions.append(path)
    for path in root.rglob(f"{stem}.parquet"):
        partitions.append(path)
    dated = []
    for path in partitions:
        part_date = _date_from_partition_path(path)
        if part_date and part_date <= trading_date:
            dated.append((part_date, path))
    if not dated:
        return pd.DataFrame()
    _, latest_path = sorted(dated, key=lambda item: item[0])[-1]
    return _read_partition_frame(latest_path)


def _date_from_partition_path(path: Path) -> str | None:
    year = month = day = None
    for part in path.parts:
        if part.startswith("year="):
            year = part.split("=", 1)[1]
        elif part.startswith("month="):
            month = part.split("=", 1)[1]
        elif part.startswith("day="):
            day = part.split("=", 1)[1]
    if year and month and day:
        return f"{year}-{month}-{day}"
    return None


def _read_partition_frame(path: Path) -> pd.DataFrame:
    if path.suffix.lower() == ".parquet":
        return pd.read_parquet(path)
    return pd.read_csv(path)


def _first_present(lower_map: dict[str, str], names: list[str]) -> str | None:
    for name in names:
        if name in lower_map:
            return lower_map[name]
    return None
