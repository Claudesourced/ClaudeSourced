"""
V-Bottom Shockwave Strategy
============================
Detects: Sharp V-bottom → Consolidation under SMA cloud →
         Cloud compression → Breakout & cloud flip → Rally to mean

Uses KGC2 cloud logic: SMA 50 / SMA 100

State machine:
  0 = SCANNING      → looking for steep drop + V-bottom
  1 = V_DETECTED    → bounce from low confirmed
  2 = CONSOLIDATING → range compression under cloud
  3 = READY         → breakout conditions approaching
  4 = IN_TRADE      → position open, managing exit
"""

import numpy as np
import pandas as pd


class VBottomShockwave:
    """
    V-Bottom Shockwave pattern detector and strategy.

    Can be used standalone or integrated into the existing backtester
    framework by wrapping with BaseStrategy interface.
    """

    def __init__(
        self,
        short_sma: int = 50,
        long_sma: int = 100,
        mean_sma: int = 200,
        # V-bottom params
        v_drop_pct: float = 15.0,
        v_drop_bars: int = 30,
        v_bounce_pct: float = 8.0,
        v_bounce_bars: int = 15,
        v_symmetry: float = 0.3,
        # Consolidation params
        consol_min_bars: int = 10,
        consol_max_bars: int = 80,
        cloud_compress_pct: float = 3.0,
        atr_decline_pct: float = 20.0,
        # Entry params
        entry_mode: str = "early",   # "early", "confirmed", "aggressive"
        vol_confirm: bool = True,
        vol_mult: float = 1.2,
        # Risk params
        sl_mode: str = "consolidation",  # "consolidation", "v_bottom", "atr"
        sl_atr_mult: float = 2.0,
        tp_mode: str = "mean",           # "mean", "measured", "rr"
        tp_rr: float = 3.0,
    ):
        self.short_sma = short_sma
        self.long_sma = long_sma
        self.mean_sma = mean_sma
        self.v_drop_pct = v_drop_pct
        self.v_drop_bars = v_drop_bars
        self.v_bounce_pct = v_bounce_pct
        self.v_bounce_bars = v_bounce_bars
        self.v_symmetry = v_symmetry
        self.consol_min_bars = consol_min_bars
        self.consol_max_bars = consol_max_bars
        self.cloud_compress_pct = cloud_compress_pct
        self.atr_decline_pct = atr_decline_pct
        self.entry_mode = entry_mode
        self.vol_confirm = vol_confirm
        self.vol_mult = vol_mult
        self.sl_mode = sl_mode
        self.sl_atr_mult = sl_atr_mult
        self.tp_mode = tp_mode
        self.tp_rr = tp_rr

    def compute_indicators(self, df: pd.DataFrame) -> pd.DataFrame:
        """Add all required indicators to the dataframe."""
        d = df.copy()

        # KGC2 Cloud
        d["sma_short"] = d["close"].rolling(self.short_sma).mean()
        d["sma_long"] = d["close"].rolling(self.long_sma).mean()
        d["sma_200"] = d["close"].rolling(self.mean_sma).mean()

        # Cloud state
        d["cloud_bull"] = d["sma_short"] > d["sma_long"]
        d["cloud_bear"] = d["sma_short"] < d["sma_long"]
        d["cloud_gap"] = (d["sma_short"] - d["sma_long"]).abs()
        d["cloud_gap_pct"] = d["cloud_gap"] / d["close"] * 100

        # ATR
        hl = d["high"] - d["low"]
        hc = (d["high"] - d["close"].shift()).abs()
        lc = (d["low"] - d["close"].shift()).abs()
        tr = pd.concat([hl, hc, lc], axis=1).max(axis=1)
        d["atr"] = tr.rolling(14).mean()

        # Volume average
        d["vol_avg"] = d["volume"].rolling(20).mean()

        # Rolling high (for drop detection)
        d["rolling_high"] = d["high"].rolling(self.v_drop_bars).max()

        # SMA slopes
        d["sma_short_slope"] = d["sma_short"] - d["sma_short"].shift(5)

        return d

    def detect_signals(self, df: pd.DataFrame) -> pd.DataFrame:
        """
        Run the state machine across all bars.
        Returns df with added columns: state, signal, v_low, consol_low, etc.
        """
        d = self.compute_indicators(df)

        n = len(d)
        states = np.zeros(n, dtype=int)
        signals = [""] * n
        v_lows = np.full(n, np.nan)
        v_low_bars = np.full(n, np.nan)
        v_highs = np.full(n, np.nan)
        consol_lows = np.full(n, np.nan)
        consol_highs = np.full(n, np.nan)
        consol_starts = np.full(n, np.nan)
        atr_at_vs = np.full(n, np.nan)
        entry_prices = np.full(n, np.nan)
        stop_prices = np.full(n, np.nan)
        target_prices = np.full(n, np.nan)

        # State variables
        state = 0
        v_low = np.nan
        v_low_idx = 0
        v_high_before = np.nan
        consol_low = np.nan
        consol_high = np.nan
        consol_start_idx = 0
        atr_at_v = np.nan
        entry_price = np.nan
        stop_price = np.nan
        target_price = np.nan

        close = d["close"].values
        high = d["high"].values
        low = d["low"].values
        volume = d["volume"].values
        sma_s = d["sma_short"].values
        sma_l = d["sma_long"].values
        sma200 = d["sma_200"].values
        cloud_b = d["cloud_bull"].values
        cloud_br = d["cloud_bear"].values
        cloud_gp = d["cloud_gap_pct"].values
        atr = d["atr"].values
        vol_avg = d["vol_avg"].values
        roll_hi = d["rolling_high"].values
        sma_s_slope = d["sma_short_slope"].values

        for i in range(max(self.long_sma, self.v_drop_bars) + 10, n):
            prev_state = state

            # ── STATE 0: SCANNING ──
            if state == 0:
                if np.isnan(roll_hi[i]) or np.isnan(atr[i]):
                    pass
                else:
                    drop_pct = (roll_hi[i] - low[i]) / roll_hi[i] * 100
                    if drop_pct >= self.v_drop_pct and cloud_br[i]:
                        v_low = low[i]
                        v_low_idx = i
                        v_high_before = roll_hi[i]
                        atr_at_v = atr[i]
                        state = 1
                        signals[i] = "V_DETECTED"

            # ── STATE 1: V_DETECTED ──
            elif state == 1:
                if low[i] < v_low:
                    v_low = low[i]
                    v_low_idx = i

                bars_since = i - v_low_idx
                bounce_pct = (close[i] - v_low) / v_low * 100 if v_low > 0 else 0

                if bounce_pct >= self.v_bounce_pct and 2 <= bars_since <= self.v_bounce_bars:
                    drop_speed = (v_high_before - v_low) / self.v_drop_bars if self.v_drop_bars > 0 else 0
                    bounce_speed = (close[i] - v_low) / bars_since if bars_since > 0 else 0

                    if bounce_speed >= drop_speed * self.v_symmetry:
                        consol_start_idx = i
                        consol_low = v_low
                        consol_high = close[i]
                        state = 2
                        signals[i] = "CONSOL_START"

                if bars_since > self.v_bounce_bars * 2:
                    state = 0

            # ── STATE 2: CONSOLIDATING ──
            elif state == 2:
                if low[i] < consol_low:
                    consol_low = low[i]
                if high[i] > consol_high:
                    consol_high = high[i]

                bars_in = i - consol_start_idx
                atr_declined = atr[i] < atr_at_v * (1.0 - self.atr_decline_pct / 100.0)
                cloud_narrow = cloud_gp[i] < self.cloud_compress_pct

                # Check cloud compression: compare current gap to gap 10 bars ago
                prev_gap = cloud_gp[max(0, i - 10)]
                cloud_compressing = cloud_gp[i] < prev_gap * 0.7 if prev_gap > 0 else False

                if bars_in >= self.consol_min_bars:
                    if (cloud_narrow or cloud_compressing) and atr_declined:
                        state = 3
                        signals[i] = "READY"

                    # SMA50 flattening and turning up
                    elif not np.isnan(sma_s_slope[i]) and sma_s_slope[i] > 0 and close[i] > sma_s[i]:
                        prev_slope_abs = abs(sma_s_slope[max(0, i - 10)]) if not np.isnan(sma_s_slope[max(0, i - 10)]) else 1
                        if abs(sma_s_slope[i]) < prev_slope_abs * 0.5:
                            state = 3
                            signals[i] = "READY"

                if bars_in > self.consol_max_bars:
                    state = 0

                if low[i] < v_low * 0.95:
                    state = 0

            # ── STATE 3: READY ──
            elif state == 3:
                vol_ok = not self.vol_confirm or volume[i] > vol_avg[i] * self.vol_mult
                trigger = False

                if self.entry_mode == "aggressive":
                    trigger = close[i] > sma_s[i] or close[i] > consol_high * 0.98
                elif self.entry_mode == "early":
                    trigger = close[i] > sma_s[i] and close[i] > close[i - 1]
                elif self.entry_mode == "confirmed":
                    trigger = cloud_b[i] and close[i] > sma_l[i]

                if trigger and vol_ok:
                    # Stop loss
                    if self.sl_mode == "consolidation":
                        stop_price = consol_low * 0.99
                    elif self.sl_mode == "v_bottom":
                        stop_price = v_low * 0.99
                    else:
                        stop_price = close[i] - atr[i] * self.sl_atr_mult

                    # Take profit
                    if self.tp_mode == "mean":
                        target_price = sma200[i] if not np.isnan(sma200[i]) else close[i] * 1.3
                    elif self.tp_mode == "measured":
                        v_depth = v_high_before - v_low
                        target_price = close[i] + v_depth
                    else:
                        risk = close[i] - stop_price
                        target_price = close[i] + risk * self.tp_rr

                    if target_price > close[i] * 1.03:
                        entry_price = close[i]
                        state = 4
                        signals[i] = "ENTRY"

                bars_in = i - consol_start_idx
                if bars_in > self.consol_max_bars:
                    state = 0
                if low[i] < v_low * 0.95:
                    state = 0

            # ── STATE 4: IN_TRADE ──
            elif state == 4:
                # Check stop
                if low[i] <= stop_price:
                    state = 0
                    signals[i] = "STOPPED"
                    entry_price = np.nan
                # Check target
                elif high[i] >= target_price:
                    state = 0
                    signals[i] = "TARGET_HIT"
                    entry_price = np.nan
                else:
                    # Trail stop on cloud flip
                    if cloud_b[i]:
                        new_stop = sma_s[i] - atr[i] * 0.5
                        if new_stop > stop_price:
                            stop_price = new_stop

            # Record state
            states[i] = state
            v_lows[i] = v_low
            consol_lows[i] = consol_low
            consol_highs[i] = consol_high
            entry_prices[i] = entry_price if state == 4 else np.nan
            stop_prices[i] = stop_price if state >= 3 else np.nan
            target_prices[i] = target_price if state >= 3 else np.nan

        d["state"] = states
        d["signal"] = signals
        d["v_low"] = v_lows
        d["consol_low"] = consol_lows
        d["consol_high"] = consol_highs
        d["entry_price"] = entry_prices
        d["stop_price"] = stop_prices
        d["target_price"] = target_prices

        return d

    def get_trades(self, df: pd.DataFrame) -> list[dict]:
        """Extract completed trades from signal detection."""
        d = self.detect_signals(df)
        trades = []
        entry = None

        for i, row in d.iterrows():
            if row["signal"] == "ENTRY":
                entry = {
                    "entry_date": i,
                    "entry_price": row["close"],
                    "stop": row["stop_price"],
                    "target": row["target_price"],
                    "v_low": row["v_low"],
                }
            elif row["signal"] in ("STOPPED", "TARGET_HIT") and entry is not None:
                exit_price = entry["stop"] if row["signal"] == "STOPPED" else entry["target"]
                pnl_pct = (exit_price - entry["entry_price"]) / entry["entry_price"] * 100

                trades.append({
                    "entry_date": entry["entry_date"],
                    "exit_date": i,
                    "entry_price": entry["entry_price"],
                    "exit_price": exit_price,
                    "pnl_pct": pnl_pct,
                    "result": row["signal"],
                    "stop": entry["stop"],
                    "target": entry["target"],
                    "v_low": entry["v_low"],
                    "bars_held": (i - entry["entry_date"]).days if hasattr(i, "days") else 0,
                })
                entry = None

        return trades

    def summary(self, trades: list[dict]) -> dict:
        """Compute performance summary from trades."""
        if not trades:
            return {"total_trades": 0}

        wins = [t for t in trades if t["pnl_pct"] > 0]
        losses = [t for t in trades if t["pnl_pct"] <= 0]

        total_pnl = sum(t["pnl_pct"] for t in trades)
        avg_win = np.mean([t["pnl_pct"] for t in wins]) if wins else 0
        avg_loss = np.mean([t["pnl_pct"] for t in losses]) if losses else 0

        return {
            "total_trades": len(trades),
            "wins": len(wins),
            "losses": len(losses),
            "win_rate": len(wins) / len(trades) * 100,
            "total_pnl_pct": total_pnl,
            "avg_win_pct": avg_win,
            "avg_loss_pct": avg_loss,
            "profit_factor": abs(sum(t["pnl_pct"] for t in wins) / sum(t["pnl_pct"] for t in losses)) if losses and sum(t["pnl_pct"] for t in losses) != 0 else float("inf"),
            "best_trade": max(t["pnl_pct"] for t in trades),
            "worst_trade": min(t["pnl_pct"] for t in trades),
        }


# ─── Quick test helper ───────────────────────────────────────────
def run_backtest(ticker: str = "TSLA", period: str = "3y"):
    """Quick standalone backtest."""
    try:
        import yfinance as yf
        df = yf.download(ticker, period=period, interval="1d")
        if df.empty:
            print(f"No data for {ticker}")
            return

        strat = VBottomShockwave(entry_mode="early")
        trades = strat.get_trades(df)
        stats = strat.summary(trades)

        print(f"\n{'='*50}")
        print(f"V-Bottom Shockwave Backtest: {ticker} ({period})")
        print(f"{'='*50}")
        for k, v in stats.items():
            if isinstance(v, float):
                print(f"  {k:20s}: {v:>8.2f}")
            else:
                print(f"  {k:20s}: {v:>8}")

        if trades:
            print(f"\n{'─'*50}")
            print(f"  {'Entry':12s} {'Exit':12s} {'Entry$':>8s} {'Exit$':>8s} {'P&L%':>7s} {'Result':>12s}")
            for t in trades:
                ed = str(t["entry_date"])[:10]
                xd = str(t["exit_date"])[:10]
                print(f"  {ed:12s} {xd:12s} {t['entry_price']:>8.2f} {t['exit_price']:>8.2f} {t['pnl_pct']:>+7.1f}% {t['result']:>12s}")

    except ImportError:
        print("Install yfinance: pip install yfinance")


if __name__ == "__main__":
    import sys
    ticker = sys.argv[1] if len(sys.argv) > 1 else "TSLA"
    period = sys.argv[2] if len(sys.argv) > 2 else "3y"
    run_backtest(ticker, period)
