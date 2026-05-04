# NSE Multi-Strategy Options Arbitrage Engine

This project is a broker-routed NSE F&O engine with:
- real-time NSE option-chain ingestion via HTTP snapshot adapter
- paper trading by default
- multi-strategy signal detection based on the strategies in your document
- optional ML scoring before order generation
- live broker order routing through a pluggable broker interface
- capital-aware portfolio and risk budgeting

## Project checklist

The current implementation status against the historical-data acquisition plan is tracked in `IMPLEMENTATION_CHECKLIST.md`. Use that file as the working map for what is already built, what is only partial, and what should be done next for the 10-year NSE research pipeline.

## Strategies included

- put-call parity, synthetic forward, and box spreads
- calendar spreads
- butterfly and condor mispricing
- volatility arbitrage using ATM IV vs realized volatility
- dispersion trading using index IV vs weighted constituents
- index vs stock basket basis arbitrage
- dividend/interest carry arbitrage
- statistical arbitrage on configured option-volatility pairs

## Data model

All strategies consume the same normalized option-chain frame:

- `timestamp`
- `symbol`
- `expiry`
- `strike`
- `option_type`
- `contract_symbol`
- `bid`
- `ask`
- `ltp`
- `iv`
- `oi`
- `volume`
- `underlying_price`
- `lot_size`

## Feed options

`feed.provider: csv`
- good for backtests and offline dry-runs

`feed.provider: nse_http`
- fetches option-chain snapshots from NSE website endpoints for indices and equities
- persists snapshots to `runtime/`
- appends underlying price history so vol/stat-arb strategies can warm up over time
- can derive the symbol universe from an instrument master via `feed.instrument_master_path`

Note: the `nse_http` feed uses public NSE website endpoints that can change or throttle. For production execution, a broker or paid market-data feed is safer.

## Capital and risk

The config supports capital-based controls:
- `capital_base`
- `target_monthly_return`
- `max_margin_utilization`
- `max_strategy_allocation`
- `max_position_allocation`
- `max_portfolio_drawdown`
- `max_daily_loss_pct`
- `per_trade_risk_pct`

Print the derived risk budget:

```bash
python optimize_risk.py --config config.yaml
```

## Setup

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy config.example.yaml config.yaml
```

## Run with CSV

```bash
python run_engine.py --config config.yaml --data sample_snapshot.csv
```

## Run with NSE HTTP feed

Set `feed.provider: nse_http` in `config.yaml`, then run:

```bash
python run_engine.py --config config.yaml
```

The feed can also auto-load the latest daily basis snapshot from `feed.daily_start_dir`, so carry and basis strategies can consume official NSE futures basis data each morning.

## Backtest historical data

Place normalized daily or intraday snapshot CSV files into a directory, then run:

```bash
python backtest_engine.py --config config.yaml --data-dir historical_data
```

The current backtester is a walk-forward scaffold, not a full exchange-grade execution simulator. It is useful for research, feature engineering, and parameter comparison once you have a compliant historical dataset on disk.

If your downloaded NSE/vendor CSVs use different column names, normalize them first:

```bash
python ingest_nse_history.py --input-dir raw_nse_history --output-dir historical_data
```

For the `D:\OptionsArbotrage` folder structure with minute-level `NIFTY` and `BANKNIFTY` futures, options, and spot files, use:

```bash
python ingest_optionsarbotrage_data.py --root-dir D:\OptionsArbotrage --output-dir historical_data_optionsarbotrage --storage-format both --symbols NIFTY,BANKNIFTY
```

For a safer large import, run year by year:

```bash
python ingest_optionsarbotrage_by_year.py --root-dir D:\OptionsArbotrage --output-dir historical_data_optionsarbotrage --year-from 2020 --year-to 2024 --storage-format csv --symbols NIFTY,BANKNIFTY
```

Or run month by month:

```bash
python ingest_optionsarbotrage_by_month.py --root-dir D:\OptionsArbotrage --output-dir historical_data_optionsarbotrage --year 2020 --month-from 1 --month-to 1 --storage-format csv --symbols NIFTY,BANKNIFTY
```

To build one daily contract snapshot per trading day for the engine or backtester, pick a market time such as `09:20`:

```bash
python build_intraday_snapshots.py --imported-root historical_data_optionsarbotrage --output-dir historical_data_optionsarbotrage --snapshot-time 09:20 --storage-format csv
```

The importer can also use NSE lot-size history when available:

```bash
python fetch_nse_lot_size_history.py --output-dir historical_data_optionsarbotrage --from 2020-01-01 --to 2024-12-31 --symbols NIFTY,BANKNIFTY
python ingest_optionsarbotrage_by_year.py --root-dir D:\OptionsArbotrage --output-dir historical_data_optionsarbotrage --year-from 2020 --year-to 2024 --storage-format csv --symbols NIFTY,BANKNIFTY --lot-size-dir historical_data_optionsarbotrage
```

Recommended raw-data layout:

```text
raw_nse_history/
  options/
    *.csv
    *.zip
  bhavcopy/
    *.csv
    *.zip
  custom_vendor/
    *.csv
```

The importer now:
- scans folders recursively
- reads `.csv`, `.txt`, and `.zip`
- infers trading dates from common filename patterns
- writes normalized daily snapshot files
- writes an import manifest
- can write `csv`, `parquet`, or both
- uses a structured dataset layout with `raw/`, `normalized/`, `analytics/`, and `manifests/`

Example:

```bash
python ingest_nse_history.py --input-dir raw_nse_history --output-dir historical_data --storage-format both
```

This creates a layout like:

```text
historical_data/
  raw/
  normalized/
    snapshots/
      year=YYYY/
        month=MM/
          day=DD/
  analytics/
  manifests/
```

Build date-versioned F&O universe snapshots from normalized history:

```bash
python build_universe_snapshots.py --source-dir historical_data --output-dir historical_data --storage-format both
```

These snapshots are saved under `analytics/universe/year=YYYY/month=MM/day=DD/` and are used by the backtest and ML dataset builders to reduce survivorship bias.

Build historical rates and corporate-action enrichment tables:

```bash
python build_enrichment_tables.py --output-dir historical_data --rates-file rates.csv --corporate-actions-file corporate_actions.csv --storage-format both
```

Expected input shapes:

- `rates.csv`
  - `trading_date`
  - `rate_name`
  - `rate`
- `corporate_actions.csv`
  - `action_date`
  - `symbol`
  - `action_type`
  - `amount`
  - `annualized_dividend_yield`
  - `notes`

These are saved under `analytics/enrichments/` and are loaded automatically by the carry strategy, the backtester, and the ML dataset builder.

Reconcile normalized history against exchange-style daily reports:

```bash
python reconcile_nse_reports.py --data-dir historical_data --report-dir data\nse_daily --output-dir historical_data\analytics\reconciliation
```

This writes:
- `reconciliation_summary.csv`
- `reconciliation_details.csv`

The reconciler is schema-tolerant and compares per-contract coverage plus aggregate volume and OI.

## Charges

The backtester now applies a structured India charge model instead of a flat fee ratio. It includes:
- brokerage per order
- exchange transaction charges
- SEBI turnover fee
- stamp duty
- STT
- GST on brokerage plus exchange and SEBI fees

The default rates are configurable under `capital.charges` in `config.yaml`. Brokerage is broker-specific, so adjust that field to match your account.

## ML workflow

- build labeled training data from historical snapshots and realized outcomes
- train a classifier with `train_model.py`
- enable the model in `config.yaml`
- run walk-forward backtests and refresh labels periodically

Build a labeled dataset from normalized history:

```bash
python build_training_data.py --config config.yaml --data-dir historical_data --output training_data.csv --horizon 5 --decay-threshold 0.3
```

Then train:

```bash
python train_model.py --data training_data.csv --output model.joblib
```

The current auto-labeler is based on forward edge convergence:
- `target = 1` when the same signal’s edge decays enough within the lookahead horizon
- `target = 0` otherwise

That makes it suitable for mean-reversion/arbitrage-style signals and gives us a clean starting point for walk-forward model improvement.

## NSE daily-start pipeline

Refresh the official active F&O instrument master:

```bash
python fetch_nse_reference_data.py --output-dir data\nse_reference
```

Build the daily basis snapshot from the official NSE historical FO API:

```bash
python refresh_nse_daily_start.py --date 2026-04-02 --instrument-master data\nse_reference\fo_instrument_master.csv --output-dir data\daily_start
```

This writes a daily futures basis file with futures close, underlying value, basis, annualized basis, open interest, and change in OI.

## NSE historical FO downloads

Download futures history for the active F&O universe:

```bash
python fetch_nse_fo_history.py --instrument-master data\nse_reference\fo_instrument_master.csv --from 2026-01-01 --to 2026-04-02 --output-dir data\fo_history --symbol-limit 20 --storage-format both
```

Create an option manifest from a normalized option snapshot:

```bash
python make_option_manifest.py --source sample_snapshot.csv --output option_manifest.csv --symbols NIFTY,BANKNIFTY
```

Build a real option manifest from historical normalized files:

```bash
python make_option_manifest.py --source-dir historical_data --output option_manifest.csv --instrument-master data\nse_reference\fo_instrument_master.csv --from 2026-04-01 --to 2026-04-30
```

Or build it directly from exchange-style daily report files:

```bash
python make_option_manifest.py --report-dir data\nse_daily --output option_manifest.csv --instrument-master data\nse_reference\fo_instrument_master.csv --from 2026-04-01 --to 2026-04-30
```

Then download option contract history and normalize it into daily snapshots:

```bash
python fetch_nse_fo_history.py --instrument-master data\nse_reference\fo_instrument_master.csv --from 2026-01-01 --to 2026-04-02 --output-dir data\fo_history --option-manifest option_manifest.csv --storage-format both
```

You can also skip the manual manifest file and let the downloader build it from real data:

```bash
python fetch_nse_fo_history.py --instrument-master data\nse_reference\fo_instrument_master.csv --from 2026-04-01 --to 2026-04-30 --output-dir data\fo_history --manifest-source-dir historical_data --storage-format both
```

This is intended as supervised signal filtering, not uncontrolled self-modifying execution logic.

## Live execution

Retail users do not place orders directly to NSE. The engine generates broker-routed baskets and currently includes an Upstox-style adapter in `src/trading/brokers/upstox.py`. For another broker, implement `src/trading/brokers/base.py`.

## Intraday square-off

The project now includes an intraday square-off scaffold for no-overnight workflows:

```bash
python square_off_intraday.py --config config.yaml --segment NSE_FO
```

Behavior:
- checks `risk.intraday_only`
- checks `risk.allow_overnight_positions`
- checks `risk.square_off_time`
- fetches current open positions from the broker
- in dry-run mode, prints what would be squared off
- in live mode, sends a broker exit request

With Upstox, this uses the documented positions and exit APIs:
- [Get Positions](https://upstox.com/developer/api-documentation/get-positions/)
- [Exit All Positions](https://upstox.com/developer/api-documentation/exit-all-positions/)
