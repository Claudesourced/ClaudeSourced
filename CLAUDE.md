# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Development Commands

```bash
# Install dependencies
cd backend
pip install -r requirements.txt

# Run Streamlit dashboard (primary UI, port 8501)
streamlit run backend/app.py

# CLI analysis scripts
python run_analyze.py TSLA                      # Unified long+short verdict
python run_analyze_long.py GOOG                 # Deep-dive long analysis
python run_analyze_short.py SNAP                # Deep-dive short analysis
python run_scan.py META                         # Raw indicator dump (no verdict)

# Backtesting
python run_backtest.py --ticker TSLA --period 3y   # Single-ticker backtest
python run_backtest_multi.py GOOG MSFT NVDA        # Multi-ticker comparison

# Specialized evaluation scripts
python run_1h_tune.py TSLA                      # 1-hour timeframe tuning
python run_gate_analysis.py GOOG                # Signal funnel analysis
python run_fib_adx_eval.py NVDA                 # Fibonacci/ADX evaluation
```

There is no formal test or lint framework. The devcontainer (Python 3.11) auto-runs `streamlit run backend/app.py`.

## Architecture

### Data Flow

```
User (Streamlit UI or CLI)
  → Decision Engine (analysis/decision_engine.py)
    → Fetches OHLCV (backtester/data.py → yfinance, 8-hour pickle cache)
    → Resolves Asset Profile (analysis/asset_profiles.py)
    → Runs LongSignalStrategy (strategies/long_signal_strategy.py)
      → Computes indicators (backtester/indicators.py, pure pandas/numpy)
    → Scores long (0-16) and short (0-10)
    → Calculates base rates, earnings context, macro regime
    → Returns structured verdict dict
  → Rendered by CLI script or Streamlit page
```

### Core Module Responsibilities

- **`analysis/decision_engine.py`** — Central orchestrator. `analyze(ticker, horizon_td)` returns verdict, scores, risk/reward, base rates, macro context, and chart data.
- **`analysis/asset_profiles.py`** — 5 built-in profiles (`_growth`, `_highvol`, `_smallvol`, `_metals`, `_etf`) with per-ticker overrides. Resolution: user override → TICKER_MAP → DEFAULT_PROFILE (`_growth`).
- **`analysis/supabase_db.py`** — Persistence layer for custom profiles, ticker overrides, watchlists, saved strategies. Falls back to local JSON if Supabase is unconfigured.
- **`strategies/long_signal_strategy.py`** — v4.3 scoring: 16 points across trend/momentum/volume/VWAP/quality/price-structure/ADX/Fibonacci.
- **`strategies/base.py`** — Abstract `BaseStrategy` (prepare/entry_signal/exit_signal/get_stops).
- **`strategies/pine_generator.py`** — Generates TradingView Pine Script v6 from templates.
- **`backtester/engine.py`** — Bar-by-bar simulator. Indicators vectorized, order logic looped. No look-ahead bias (signal at bar[i], fill at close[i]).
- **`backtester/indicators.py`** — Pure pandas/numpy indicators (RSI, MACD, ATR, EMA, SMA, VWAP, Fibonacci, ADX). Mirrored to Pine Script `ta.*` functions for consistency.
- **`backtester/metrics.py`** — Sharpe, CAGR, max drawdown, win rate.
- **`backtester/data.py`** — yfinance fetching with `.cache/ohlcv/` pickle caching (8-hour TTL).
- **`app.py`** — Streamlit dashboard with 3 pages: Dashboard (watchlist + analysis), Profiles (built-in/custom/overrides), Generator (Pine Script creation + library).

### Key Design Decisions

- **Indicator implementations are hand-rolled in pandas/numpy** (no TA-Lib) specifically to mirror Pine Script `ta.*` functions exactly. When modifying indicators, ensure Python and Pine Script versions stay in sync.
- **Vectorized + loop hybrid backtester**: indicators pre-computed as DataFrame columns (fast), then a sequential bar loop handles order fills and stop tracking (correct).
- **Workspace isolation** via 8-character URL token (`?w=TOKEN`). Each workspace has its own profiles, overrides, watchlist, and strategies. No login required.
- **Supabase tables**: `custom_profiles`, `ticker_overrides`, `watchlist`, `saved_strategies` — all workspace-scoped. Local JSON fallback in `backend/data/`.

## Pine Script Files

Located at `backend/pinescript/`. All are Pine Script **v6**. The generator (`pine_generator.py`) outputs v6 syntax. When editing Pine scripts, maintain v6 compatibility (e.g., `input.int()` not `input()`).

## Configuration

- **Supabase credentials**: `~/.streamlit/secrets.toml` (optional — app works without it via local fallback)
- **Dev server**: `.claude/launch.json` — Streamlit on port 8501
- **Git hooks**: `.claude/settings.json` — auto-commit + push on file edits with message `"auto: checkpoint"`
