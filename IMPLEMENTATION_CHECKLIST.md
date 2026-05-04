# NSE Historical F&O Implementation Checklist

This checklist translates the recommendations from `Historical NSE F&O Data Acquisition Plan.docx` into concrete project work items for this codebase.

Status meanings:
- `Done`: implemented in the current repo
- `Partial`: scaffolded, but needs refinement before long-horizon production research
- `Pending`: not implemented yet

## 1. Source and acquisition layer

| Area | Status | Current implementation | Next action |
|---|---|---|---|
| Official NSE F&O instrument universe | Done | `fetch_nse_reference_data.py`, `src/trading/nse_reference.py`, `data/nse_reference/fo_instrument_master.csv` | Refresh daily or weekly before market-open jobs |
| Official NSE futures daily-start basis and OI snapshot | Done | `refresh_nse_daily_start.py`, `src/trading/nse_historical_api.py`, `data/daily_start/` | Wire into scheduled morning refresh |
| Official NSE futures historical downloader | Done | `fetch_nse_fo_history.py`, `src/trading/nse_history_pipeline.py` | Run over long windows once full storage layout is finalized |
| Official NSE options historical downloader | Done | `fetch_nse_fo_history.py` can use `--option-manifest`, `--manifest-source-dir`, or `--manifest-report-dir`; `make_option_manifest.py` supports real historical inputs | Expand selection heuristics once full daily report history is available |
| Daily bhavcopy and open-interest reconciliation | Done | `reconcile_nse_reports.py`, `src/trading/reconciliation.py` generate summary/detail reports against daily report files | Point the reconciler at real NSE report folders when they arrive |
| Vendor fallback path | Partial | Importer supports generic CSV/TXT/ZIP and schema normalization | Add vendor-specific parsers once the actual files arrive |
| Web scraping fallback | Deferred | Not on the main path | Keep disabled unless a compliant use case appears |

## 2. Canonical data model

| Area | Status | Current implementation | Next action |
|---|---|---|---|
| Normalized option snapshot schema | Done | `src/trading/history_importer.py`, `src/trading/models.py` | Extend with quote-depth fields if vendor data includes them |
| Underlying, futures, and options separated logically | Partial | Options are normalized separately; daily futures basis is a separate file | Promote this into a formal raw/normalized/analytics data lake layout |
| Active F&O universe by date | Done | `build_universe_snapshots.py`, `src/trading/universe.py`, `analytics/universe/year=YYYY/month=MM/day=DD/` | Enrich further with exchange or broker identifiers when available |
| Contract metadata enrichment | Partial | Lot size and freeze quantity are carried in the NSE reference bundle | Add exchange token/instrument identifiers when broker or vendor master files are available |
| Interest-rate enrichment | Done | `build_enrichment_tables.py`, `src/trading/enrichments.py`, `analytics/enrichments/rates/` | Populate with real RBI/MIBOR history when available |
| Dividend and corporate-action enrichment | Done | `build_enrichment_tables.py`, `src/trading/enrichments.py`, `analytics/enrichments/corporate_actions/` | Populate with real NSE/BSE corporate-action histories |
| Implied-volatility storage | Partial | `iv` exists in normalized schema; strategy and ML paths can consume it | Add computed IV generation when historical raw files do not provide IV |

## 3. Storage and engineering

| Area | Status | Current implementation | Next action |
|---|---|---|---|
| CSV-based normalized history | Done | `ingest_nse_history.py`, `historical_data/` workflow | Keep as the simplest interchange format |
| Raw and normalized retention | Partial | Raw futures/options downloads are saved in `data/fo_history/...`; normalized option snapshots are derived | Define a strict directory convention for raw, normalized, and feature-ready layers |
| Columnar storage such as Parquet | Done | `src/trading/storage.py`, `ingest_nse_history.py`, `fetch_nse_fo_history.py` now support `csv`, `parquet`, or both | Use `--storage-format both` for large historical loads |
| Partitioning by date/symbol/expiry | Partial | Normalized snapshots are partitioned by `year/month/day`; raw NSE futures/options are partitioned by instrument and symbol | Extend analytics outputs with the same partitioning discipline |
| Data quality checks | Partial | Importer skips unreadable files; daily basis run records failures | Add row-count, null-rate, duplicate, and exchange-total validation reports |
| Timezone handling | Partial | Timestamps are normalized and the doc plan assumes Asia/Kolkata | Make timezone conversion explicit and consistent in import and backtest paths |

## 4. Research, backtesting, and P&L realism

| Area | Status | Current implementation | Next action |
|---|---|---|---|
| Walk-forward research backtest scaffold | Done | `backtest_engine.py`, `src/trading/backtest.py` | Upgrade fill logic once richer intraday data arrives |
| India transaction-charge model | Done | `src/trading/charges.py`, `capital.charges` in `config.yaml` | Match brokerage exactly to your broker contract note |
| Margin-aware risk budgeting | Done | `src/trading/portfolio.py`, `src/trading/risk.py`, `optimize_risk.py` | Calibrate to live fills and actual broker margin files |
| Slippage modeling | Partial | `capital.slippage_penalty_bps` exists | Make slippage regime-aware by symbol, liquidity, and time-of-day |
| Survivorship-bias control | Done | Backtest and ML paths can load per-date universe snapshots from `analytics/universe/` | Keep building snapshots from real historical datasets as they arrive |
| Corporate-action adjusted backtests | Partial | Date-aware dividend-yield enrichments now load into carry/backtest/ML paths | Add strike/spot adjustment mechanics for splits, bonuses, and special dividends |
| Exchange report reconciliation | Done | `src/trading/reconciliation.py` compares normalized snapshots against report-side price/volume/OI data | Extend with futures-specific aggregates as real bhavcopy files arrive |

## 5. ML and feature pipeline

| Area | Status | Current implementation | Next action |
|---|---|---|---|
| Signal feature extraction | Done | Strategy-generated `signal.features`, `src/trading/ml_dataset.py` | Expand feature set when deeper history is available |
| Auto-label generation | Done | `build_training_data.py`, `src/trading/ml_dataset.py` | Add alternate labels for carry-hold, spread convergence, and stop-out outcomes |
| Offline model training | Done | `train_model.py`, `src/trading/ml.py` | Add walk-forward retraining windows and model versioning |
| Live ML gating | Done | `model.enabled`, `model.min_score`, `src/trading/engine.py` | Add confidence logging and post-trade attribution |
| Self-learning from production outcomes | Pending | Not yet implemented | Build a reviewed retraining loop, not autonomous self-modifying live behavior |
| Feature store / research dataset versioning | Pending | Not yet implemented | Store feature snapshots and labels per training run |

## 6. Live execution and operational controls

| Area | Status | Current implementation | Next action |
|---|---|---|---|
| Broker-routed paper/live abstraction | Done | `src/trading/brokers/base.py`, `paper.py`, `upstox.py` | Add the broker you will actually use |
| Dynamic universe from exchange reference data | Done | `feed.instrument_master_path`, `src/trading/universe.py` | Extend to broker instrument masters for token mapping |
| Daily start-of-day refresh workflow | Partial | Commands exist for reference refresh and basis refresh | Combine into one morning orchestration command |
| Runtime fallback when NSE blocks requests | Done | `src/trading/feeds/nse.py` falls back to saved snapshots/sample data | Add explicit runtime logging of live vs fallback source |
| Monitoring and audit trail | Partial | Runtime snapshots and raw download files are persisted | Add structured logs for orders, fills, model scores, and rejected signals |

## Priority next build items

1. Add walk-forward model versioning and reviewed retraining, not autonomous live retraining.
2. Add broker/exchange identifiers to universe snapshots for execution mapping.
3. Add strike/spot adjustment logic for splits, bonuses, and special dividends.
4. Extend reconciliation to futures-specific and report-total checks once full NSE daily files arrive.
5. Add liquidity-aware manifest pruning for very large option universes.

## File map

- Reference and acquisition:
  - `fetch_nse_reference_data.py`
  - `fetch_nse_fo_history.py`
  - `refresh_nse_daily_start.py`
  - `src/trading/nse_reference.py`
  - `src/trading/nse_historical_api.py`
  - `src/trading/nse_history_pipeline.py`
- Import and normalization:
  - `ingest_nse_history.py`
  - `src/trading/history_importer.py`
- Research and backtesting:
  - `backtest_engine.py`
  - `src/trading/backtest.py`
  - `src/trading/charges.py`
  - `src/trading/portfolio.py`
  - `src/trading/risk.py`
- ML:
  - `build_training_data.py`
  - `train_model.py`
  - `src/trading/ml_dataset.py`
  - `src/trading/ml.py`
- Live feed and strategy consumption:
  - `run_engine.py`
  - `src/trading/feeds/csv_feed.py`
  - `src/trading/feeds/nse.py`
  - `src/trading/feeds/support.py`
  - `src/trading/strategies/basis.py`
