# End-to-End Workflow Summary

This document explains how the current NSE F&O research and execution scaffold works, what data it uses, what it does not yet assume, and what files are needed from your side.

## 1. Trading style currently configured

- Trading style: `intraday only`
- Carry-forward positions: `not allowed`
- Overnight positions: `not allowed`
- Intended square-off policy: `same day before market close`
- Current default square-off time in config: `15:20`

The current config now reflects this:
- `risk.intraday_only: true`
- `risk.allow_overnight_positions: false`
- `risk.square_off_time: "15:20"`

At the moment, the engine is best described as:
- signal detection
- basket generation
- broker-routing scaffold
- backtest/research pipeline

It is not yet a full live intraday OMS with persistent position monitoring and automated exchange-time square-off jobs. That can be added, but the strategy and data side are now aligned with your intraday-only requirement.

The project now includes a first square-off command:

```bash
python square_off_intraday.py --config config.yaml --segment NSE_FO
```

In dry-run mode it reports what would be closed. In live mode it asks the broker to exit open intraday positions for the chosen segment.

## 2. Do we need only futures data?

No. We need both futures data and options data.

### Futures data is needed for:
- basis and carry logic
- daily futures close and OI
- futures-versus-spot comparisons
- daily start-of-day reference snapshots
- risk and notional estimation for futures legs

### Options data is needed for:
- put-call parity
- synthetic future pricing
- box spreads
- calendar spreads
- butterfly and condor structures
- volatility and IV-based signals
- most ML feature generation
- realistic options backtests

So the short answer is:
- futures data alone is not enough
- options data is essential for most strategies

## 3. Do we need weekly and monthly expiries?

Yes.

Because your strategy set includes index options and intraday arbitrage structures, we should ingest:
- weekly expiries for index options such as `NIFTY` and `BANKNIFTY`
- monthly expiries for index and stock options

Why:
- weekly expiries drive a lot of index intraday opportunity
- monthly expiries matter for calendars, carry, and broader structure selection
- intraday strategies still need the full live tradable chain, not only one expiry bucket

Recommended rule:
- for index options: collect weekly and monthly expiries
- for stock options: at minimum monthly expiries, and any weekly expiries if NSE lists them for the relevant period

## 4. Data workflow from start to finish

### A. Reference universe

Used files:
- [fo_mktlots.csv](C:/Users/jashg/OneDrive/Documents/New%20project/data/nse_reference/fo_mktlots.csv)
- [qtyfreeze.csv](C:/Users/jashg/OneDrive/Documents/New%20project/data/nse_reference/qtyfreeze.csv)
- [fo_instrument_master.csv](C:/Users/jashg/OneDrive/Documents/New%20project/data/nse_reference/fo_instrument_master.csv)

Purpose:
- active F&O symbols
- lot sizes
- freeze quantities
- instrument classification such as `FUTIDX`, `OPTIDX`, `FUTSTK`, `OPTSTK`

Command:
```bash
python fetch_nse_reference_data.py --output-dir data\nse_reference
```

### B. Daily start-of-day futures basis

Used files:
- [daily_basis_2026-04-02.csv](C:/Users/jashg/OneDrive/Documents/New%20project/data/daily_start/daily_basis_2026-04-02.csv)

Purpose:
- futures close
- underlying value
- basis
- annualized basis
- open interest
- change in OI

Command:
```bash
python refresh_nse_daily_start.py --date YYYY-MM-DD --instrument-master data\nse_reference\fo_instrument_master.csv --output-dir data\daily_start
```

### C. Historical normalized options dataset

Used files:
- normalized snapshot files under `historical_data/normalized/snapshots/...`

Purpose:
- backtesting
- ML dataset building
- option-manifest generation
- date-versioned F&O universe snapshots

Command:
```bash
python ingest_nse_history.py --input-dir raw_nse_history --output-dir historical_data --storage-format both
```

### D. Date-versioned universe snapshots

Used files:
- `historical_data/analytics/universe/...`

Purpose:
- reduce survivorship bias
- ensure backtests only use symbols actually present on that date

Command:
```bash
python build_universe_snapshots.py --source-dir historical_data --output-dir historical_data --storage-format both
```

### E. Enrichment tables

Used files:
- rates file
- corporate actions file
- output under `historical_data/analytics/enrichments/...`

Purpose:
- date-aware interest rates
- dividend yield inputs
- better carry logic

Command:
```bash
python build_enrichment_tables.py --output-dir historical_data --rates-file rates.csv --corporate-actions-file corporate_actions.csv --storage-format both
```

### F. Reconciliation against daily reports

Used files:
- daily report files such as bhavcopy/open-interest style CSVs
- normalized historical snapshots

Purpose:
- validate contract coverage
- validate aggregate volume/OI
- find missing contracts or mismatched fields

Command:
```bash
python reconcile_nse_reports.py --data-dir historical_data --report-dir data\nse_daily --output-dir historical_data\analytics\reconciliation
```

### G. Real option manifest generation

Used inputs:
- normalized historical snapshots, or
- exchange-style daily report files

Purpose:
- generate actual option download targets by symbol, expiry, type, and strike
- use official NSE expiry canonicalization before download

Commands:
```bash
python make_option_manifest.py --source-dir historical_data --output option_manifest.csv --instrument-master data\nse_reference\fo_instrument_master.csv --from 2026-04-01 --to 2026-04-30 --canonicalize-expiries
```

or

```bash
python make_option_manifest.py --report-dir data\nse_daily --output option_manifest.csv --instrument-master data\nse_reference\fo_instrument_master.csv --from 2026-04-01 --to 2026-04-30 --canonicalize-expiries
```

### H. Historical FO download

Purpose:
- futures history download
- option history download
- normalized options output for research

Commands:
```bash
python fetch_nse_fo_history.py --instrument-master data\nse_reference\fo_instrument_master.csv --from 2026-04-01 --to 2026-04-30 --output-dir data\fo_history --option-manifest option_manifest.csv --storage-format both
```

or auto-build manifest from real files:

```bash
python fetch_nse_fo_history.py --instrument-master data\nse_reference\fo_instrument_master.csv --from 2026-04-01 --to 2026-04-30 --output-dir data\fo_history --manifest-source-dir historical_data --storage-format both
```

### I. ML training and backtest

Commands:
```bash
python build_training_data.py --config config.yaml --data-dir historical_data --output training_data.csv --horizon 5 --decay-threshold 0.3
python train_model.py --data training_data.csv --output model.joblib
python backtest_engine.py --config config.yaml --data-dir historical_data
```

### J. Live or paper signal run

Commands:
```bash
python run_engine.py --config config.yaml
```

or:

```bash
python run_engine.py --config config.yaml --data sample_snapshot.csv
```

## 5. What input files are needed from your side?

The main files I need from you are:

### Required
- historical options files
- historical futures files
- daily report files if you get them
- one broker instrument master when we wire live trading

### Strongly recommended
- rates history file
- corporate actions file
- your broker charge structure
- actual broker symbol-token mapping

## 6. Minimum file types I would like you to collect

### Historical options data

Best case:
- daily contract-wise options history
- or daily option-chain snapshots
- weekly and monthly expiries
- index options and stock options

Columns we want:
- trading date or timestamp
- symbol
- expiry
- strike
- option type
- close or LTP
- volume
- OI
- underlying value
- lot size if available

### Historical futures data

Columns we want:
- trading date
- symbol
- expiry
- close
- volume
- OI
- underlying value
- lot size if available

### Daily report files

Useful if available:
- derivatives bhavcopy
- open interest report
- any contract-wise settlement report

What I mean by "daily report files":

- These are exchange-style day-level files published for a trading date.
- They are not tick files and not live option-chain snapshots.
- They usually contain one row per contract for that day, with fields such as:
  - symbol
  - expiry
  - strike
  - option type
  - close or settlement price
  - traded quantity or volume
  - open interest
  - instrument type

Why they matter:
- We use them to validate imported historical data.
- They help us confirm whether the contracts in our normalized dataset actually match exchange-published daily totals.
- They are especially useful for reconciliation when vendor files or self-built snapshots may miss contracts.

What they are not used for:
- They are not enough for live intraday signal generation by themselves.
- They are not a replacement for full options history if we want strategy backtests across weekly and monthly expiries.

Examples of daily report use in this project:
- manifest generation from report folders
- reconciliation of normalized history against exchange-side totals
- identifying missing contracts or mismatched OI/volume

### Rates file

Columns:
- `trading_date`
- `rate_name`
- `rate`

### Corporate actions file

Columns:
- `action_date`
- `symbol`
- `action_type`
- `amount`
- `annualized_dividend_yield`
- `notes`

## 7. What the code currently assumes

- strategy research is exchange-first, not scraping-first
- live orders must be broker-routed
- intraday-only behavior is the intended policy
- most strategy alpha comes from options data, not futures data alone
- historical data quality must be validated, not trusted blindly

## 8. What I still need from you later

- actual historical NSE files
- broker name and broker API details
- broker product code for intraday orders
- exact brokerage plan
- whether live trading should start with only index options or also stock options
- whether you want all weekly expiries or only the nearest one or two for live intraday execution

## 9. Recommended first live scope

For a safe production rollout, I recommend starting with:
- `NIFTY` weekly and monthly options
- `BANKNIFTY` weekly and monthly options
- intraday only
- paper mode first
- then broker-routed live mode after symbol/token mapping is finished

That keeps the live scope manageable while still covering the richest intraday options universe.
