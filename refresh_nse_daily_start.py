from __future__ import annotations

from datetime import datetime
from pathlib import Path
import argparse

import pandas as pd

from src.trading.nse_historical_api import ContractQuery, NSEHistoricalFOClient


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--date", required=True, help="Trading date in YYYY-MM-DD")
    parser.add_argument("--instrument-master", required=True)
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--limit", type=int, default=0, help="Optional symbol limit for testing")
    args = parser.parse_args()

    trading_day = datetime.strptime(args.date, "%Y-%m-%d").date()
    instrument_master = pd.read_csv(args.instrument_master)
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    client = NSEHistoricalFOClient()
    futures_master = instrument_master.loc[instrument_master["INSTRUMENT_TYPE"].isin(["FUTIDX", "FUTSTK"])].copy()
    if "ACTIVE_FNO" in futures_master.columns:
        futures_master = futures_master.loc[futures_master["ACTIVE_FNO"] == True].copy()
    if "LOT_SIZE" in futures_master.columns:
        futures_master = futures_master.loc[pd.to_numeric(futures_master["LOT_SIZE"], errors="coerce").fillna(0) > 0].copy()
    futures_master = futures_master.drop_duplicates(subset=["SYMBOL", "INSTRUMENT_TYPE"])
    if args.limit:
        futures_master = futures_master.head(args.limit)

    basis_rows = []
    failures = []
    for row in futures_master.to_dict(orient="records"):
        symbol = str(row["SYMBOL"]).strip().upper()
        instrument_type = str(row["INSTRUMENT_TYPE"]).strip().upper()
        expiry_info = client.nearest_expiry(instrument_type, symbol, trading_day)
        if not expiry_info:
            failures.append({"symbol": symbol, "reason": "no_expiry"})
            continue
        year, expiry = expiry_info
        query = ContractQuery(
            instrument_type=instrument_type,
            symbol=symbol,
            year=year,
            expiry_date=expiry,
        )
        try:
            history = client.contract_history(query, trading_day, trading_day)
        except Exception as exc:
            failures.append({"symbol": symbol, "reason": str(exc)})
            continue
        if history.empty:
            failures.append({"symbol": symbol, "reason": "empty_history"})
            continue

        latest = history.iloc[0]
        underlying = float(latest.get("FH_UNDERLYING_VALUE", 0.0) or 0.0)
        close_price = float(latest.get("FH_CLOSING_PRICE", 0.0) or 0.0)
        open_interest = float(latest.get("FH_OPEN_INT", 0.0) or 0.0)
        change_in_oi = float(latest.get("FH_CHANGE_IN_OI", 0.0) or 0.0)
        basis = close_price - underlying if underlying else 0.0
        days_to_expiry = (datetime.strptime(expiry, "%d-%b-%Y").date() - trading_day).days
        annualized_basis = (basis / underlying) * (365.0 / max(days_to_expiry, 1)) if underlying else 0.0

        basis_rows.append(
            {
                "timestamp": trading_day.isoformat(),
                "symbol": symbol,
                "instrument_type": instrument_type,
                "expiry": datetime.strptime(expiry, "%d-%b-%Y").strftime("%Y-%m-%d"),
                "lot_size": float(row.get("LOT_SIZE", 0.0) or 0.0),
                "underlying_price": underlying,
                "future_close": close_price,
                "basis_rupees": basis,
                "annualized_basis": annualized_basis,
                "open_interest": open_interest,
                "change_in_oi": change_in_oi,
                "freeze_qty": float(row.get("VOL_FRZ_QTY", 0.0) or 0.0),
            }
        )

    basis_df = pd.DataFrame(basis_rows).sort_values(["instrument_type", "symbol"]).reset_index(drop=True)
    basis_path = output_dir / f"daily_basis_{trading_day.isoformat()}.csv"
    basis_df.to_csv(basis_path, index=False)
    print(f"saved {basis_path} rows={len(basis_df)}")

    failures_df = pd.DataFrame(failures)
    failures_path = output_dir / f"daily_basis_failures_{trading_day.isoformat()}.csv"
    failures_df.to_csv(failures_path, index=False)
    print(f"saved {failures_path} rows={len(failures_df)}")


if __name__ == "__main__":
    main()
