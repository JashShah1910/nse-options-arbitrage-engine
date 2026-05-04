from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from .universe import discover_snapshot_files


@dataclass
class ReconciliationResult:
    summary_rows: int
    detail_rows: int


ALIASES = {
    "symbol": ["symbol", "fh_symbol", "underlying", "underlying_symbol", "tradingsymbol"],
    "expiry": ["expiry", "fh_expiry_dt", "expiry_date", "expirydate"],
    "strike": ["strike", "fh_strike_price", "strike_price", "strikeprice"],
    "option_type": ["option_type", "fh_option_type", "optiontype", "type", "cp_type"],
    "ltp": ["ltp", "close", "closing_price", "settle_price", "fh_closing_price", "last_price"],
    "volume": ["volume", "tot_traded_qty", "fh_tot_traded_qty", "contracts", "totaltradedvolume"],
    "oi": ["oi", "open_interest", "fh_open_int", "openinterest"],
    "instrument_type": ["instrument_type", "fh_instrument", "instrument", "segment_type"],
}


def reconcile_reports(
    data_dir: Path,
    report_dir: Path,
    output_dir: Path,
) -> ReconciliationResult:
    output_dir.mkdir(parents=True, exist_ok=True)
    snapshots = _load_normalized_daily_snapshots(data_dir)
    reports = _load_report_frames(report_dir)

    summaries: list[dict] = []
    details: list[dict] = []
    for trading_date, normalized in snapshots.items():
        report = reports.get(trading_date)
        if report is None or report.empty:
            summaries.append(
                {
                    "trading_date": trading_date,
                    "normalized_rows": len(normalized),
                    "report_rows": 0,
                    "matched_rows": 0,
                    "missing_in_report": len(normalized),
                    "missing_in_normalized": 0,
                    "normalized_volume": float(pd.to_numeric(normalized.get("volume", 0.0), errors="coerce").fillna(0.0).sum()),
                    "report_volume": 0.0,
                    "normalized_oi": float(pd.to_numeric(normalized.get("oi", 0.0), errors="coerce").fillna(0.0).sum()),
                    "report_oi": 0.0,
                }
            )
            continue

        left = _contract_key_frame(normalized, source="normalized")
        right = _contract_key_frame(report, source="report")
        merged = left.merge(
            right,
            on=["symbol", "expiry", "strike", "option_type"],
            how="outer",
            suffixes=("_normalized", "_report"),
            indicator=True,
        )

        merged["ltp_diff"] = merged["ltp_normalized"].fillna(0.0) - merged["ltp_report"].fillna(0.0)
        merged["volume_diff"] = merged["volume_normalized"].fillna(0.0) - merged["volume_report"].fillna(0.0)
        merged["oi_diff"] = merged["oi_normalized"].fillna(0.0) - merged["oi_report"].fillna(0.0)
        merged["trading_date"] = trading_date

        summaries.append(
            {
                "trading_date": trading_date,
                "normalized_rows": len(left),
                "report_rows": len(right),
                "matched_rows": int((merged["_merge"] == "both").sum()),
                "missing_in_report": int((merged["_merge"] == "left_only").sum()),
                "missing_in_normalized": int((merged["_merge"] == "right_only").sum()),
                "normalized_volume": float(left["volume_normalized"].sum()),
                "report_volume": float(right["volume_report"].sum()),
                "normalized_oi": float(left["oi_normalized"].sum()),
                "report_oi": float(right["oi_report"].sum()),
            }
        )
        details.extend(merged.to_dict(orient="records"))

    summary_frame = pd.DataFrame(summaries).sort_values("trading_date")
    detail_frame = pd.DataFrame(details)
    summary_frame.to_csv(output_dir / "reconciliation_summary.csv", index=False)
    detail_frame.to_csv(output_dir / "reconciliation_details.csv", index=False)
    return ReconciliationResult(summary_rows=len(summary_frame), detail_rows=len(detail_frame))


def _load_normalized_daily_snapshots(data_dir: Path) -> dict[str, pd.DataFrame]:
    snapshots: dict[str, pd.DataFrame] = {}
    for path in discover_snapshot_files(data_dir):
        try:
            frame = pd.read_csv(path)
        except Exception:
            continue
        if frame.empty or "timestamp" not in frame.columns:
            continue
        trading_date = str(pd.to_datetime(frame["timestamp"].iloc[0], errors="coerce").date())
        if trading_date == "NaT":
            continue
        snapshots[trading_date] = frame
    return snapshots


def _load_report_frames(report_dir: Path) -> dict[str, pd.DataFrame]:
    reports: dict[str, pd.DataFrame] = {}
    if not report_dir.exists():
        return reports
    for path in sorted(report_dir.rglob("*.csv")):
        try:
            frame = pd.read_csv(path)
            normalized = _normalize_report_frame(frame)
        except Exception:
            continue
        if normalized.empty:
            continue
        if "trading_date" in normalized.columns:
            trading_date = str(normalized["trading_date"].iloc[0])
        else:
            trading_date = _date_from_filename(path)
        if not trading_date:
            continue
        normalized["trading_date"] = trading_date
        reports[trading_date] = normalized
    return reports


def _normalize_report_frame(frame: pd.DataFrame) -> pd.DataFrame:
    lower_map = {column.lower(): column for column in frame.columns}
    mapping: dict[str, str] = {}
    for target, aliases in ALIASES.items():
        for alias in aliases:
            if alias in lower_map:
                mapping[target] = lower_map[alias]
                break
    if not {"symbol", "expiry"}.issubset(mapping):
        return pd.DataFrame()

    normalized = pd.DataFrame()
    normalized["symbol"] = frame[mapping["symbol"]].astype(str).str.upper().str.strip()
    normalized["expiry"] = _normalize_date_series(frame[mapping["expiry"]])
    normalized["strike"] = pd.to_numeric(frame[mapping["strike"]], errors="coerce") if "strike" in mapping else 0.0
    normalized["option_type"] = (
        frame[mapping["option_type"]].astype(str).str.upper().str.strip()
        if "option_type" in mapping
        else ""
    )
    normalized["ltp"] = pd.to_numeric(frame[mapping["ltp"]], errors="coerce").fillna(0.0) if "ltp" in mapping else 0.0
    normalized["volume"] = pd.to_numeric(frame[mapping["volume"]], errors="coerce").fillna(0.0) if "volume" in mapping else 0.0
    normalized["oi"] = pd.to_numeric(frame[mapping["oi"]], errors="coerce").fillna(0.0) if "oi" in mapping else 0.0
    if "instrument_type" in mapping:
        normalized["instrument_type"] = frame[mapping["instrument_type"]].astype(str).str.upper().str.strip()
    if "trading_date" in lower_map:
        normalized["trading_date"] = pd.to_datetime(frame[lower_map["trading_date"]], errors="coerce").dt.strftime("%Y-%m-%d")
    normalized = normalized.dropna(subset=["symbol", "expiry"])
    return normalized


def _contract_key_frame(frame: pd.DataFrame, source: str) -> pd.DataFrame:
    normalized = pd.DataFrame()
    normalized["symbol"] = frame["symbol"].astype(str).str.upper().str.strip()
    normalized["expiry"] = pd.to_datetime(frame["expiry"], errors="coerce").dt.strftime("%Y-%m-%d")
    normalized["strike"] = pd.to_numeric(frame.get("strike", 0.0), errors="coerce").fillna(0.0)
    normalized["option_type"] = frame.get("option_type", "").astype(str).str.upper().str.strip()
    normalized[f"ltp_{source}"] = pd.to_numeric(frame.get("ltp", 0.0), errors="coerce").fillna(0.0)
    normalized[f"volume_{source}"] = pd.to_numeric(frame.get("volume", 0.0), errors="coerce").fillna(0.0)
    normalized[f"oi_{source}"] = pd.to_numeric(frame.get("oi", 0.0), errors="coerce").fillna(0.0)
    return normalized.drop_duplicates(subset=["symbol", "expiry", "strike", "option_type"], keep="last")


def _date_from_filename(path: Path) -> str | None:
    import re
    text = path.stem
    for pattern in (r"(\d{4}-\d{2}-\d{2})", r"(\d{8})"):
        match = re.search(pattern, text)
        if not match:
            continue
        value = match.group(1)
        parsed = pd.to_datetime(value, errors="coerce")
        if pd.notna(parsed):
            return str(parsed.date())
    return None


def _normalize_date_series(series: pd.Series) -> pd.Series:
    text = series.astype(str).str.strip()
    parsed = pd.to_datetime(text, errors="coerce", format="%Y-%m-%d")
    fallback_mask = parsed.isna()
    if fallback_mask.any():
        for fmt in ("%d-%m-%Y", "%d-%b-%Y", "%Y%m%d", "%d%m%Y"):
            current_mask = parsed.isna()
            if not current_mask.any():
                break
            reparsed = pd.to_datetime(text.loc[current_mask], errors="coerce", format=fmt)
            parsed.loc[current_mask] = reparsed
    return parsed.dt.strftime("%Y-%m-%d")
