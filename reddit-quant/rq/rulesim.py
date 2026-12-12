"""Single-symbol bar simulator for rules-v2 rule sets (rq/rules.py). Long only. Research only.

Execution, the same as the daily engine:
  * Signals at the close of bar t. Market fills at the open of bar t+1+delay_bars.
  * Percentage slippage per side on the open (buy capped at the bar high, sell floored at the bar low)
    and percentage commission per side on fill value.
  * Stops and targets are evaluated on closes and exit at the next open, so gaps can overshoot them.
  * Size = sizing.fraction x equity at the signal close / signal close, cut to what cash can pay.

Exit rule semantics (any one fires the exit):
  ma_cross_down        fast MA crosses below slow MA on this bar (a fresh cross, not just fast < slow)
  close_below_ma_exit  close < MA(n)
  rsi_above            RSI(n) > level
  atr_stop             close < entry price - mult x ATR(n) at the signal bar (fixed)
  atr_trailing_stop    level starts at entry price - mult x ATR(signal bar); after each close that does not
                       breach it, level = max(level, close - mult x ATR(n)). Exit when a close is below level.
  fixed_stop_pct       close < entry x (1 - pct/100)
  take_profit_pct      close > entry x (1 + pct/100)
  time_stop            bars held >= bars (the fill bar counts as 1, as in the daily engine)
  session_close        bars_to_end <= bars_before, so the exit fills inside the session. Also exits a bar
                       found outside the session while holding.
  orb_range_fail       close < the session's opening-range low
"""
import numpy as np
import pandas as pd

from . import rules as R

BARS_PER_YEAR = {"1m": 525600, "5m": 105120, "15m": 35040, "30m": 17520, "1h": 8760, "4h": 2190, "1d": 365}


def simulate(df, rules, commission_perc, slippage_perc, initial_capital=10000.0, delay_bars=0,
             trade_start=None, symbol="SYM"):
    rules = R.validate(rules)
    n = len(df)
    O, H, L, C = (df[k].to_numpy(dtype=float) for k in ("Open", "High", "Low", "Close"))
    sess = R.session_frame(df.index, rules["session"]) if "session" in rules else None
    entry_sig, extra = R.entry_masks(df, rules, sess)
    ex = rules["exit"]
    pre = {}
    for k, r in enumerate(ex):
        t = r["type"]
        if t == "ma_cross_down":
            f, s = R.ma(C, r["fast"], r["kind"]), R.ma(C, r["slow"], r["kind"])
            prev = np.concatenate([[False], f[:-1] >= s[:-1]])
            pre[k] = np.nan_to_num((f < s) & prev, nan=0).astype(bool)
        elif t == "close_below_ma_exit":
            pre[k] = C < R.ma(C, r["n"], r["kind"])
        elif t == "rsi_above":
            pre[k] = R.rsi(C, r["n"]) > r["level"]
        elif t in ("atr_stop", "atr_trailing_stop"):
            pre[k] = R.wilder_atr(H, L, C, r["n"])
    atr_for_entry = None
    for k, r in enumerate(ex):
        if r["type"] in ("atr_stop", "atr_trailing_stop"):
            atr_for_entry = pre[k]
            break
    if sess is not None:
        in_sess = sess["in_session"].to_numpy()
        bte = sess["bars_to_end"].to_numpy()
        sid = sess["session_id"].to_numpy()
    orb_low = extra.get("orb_low")
    max_per_sess = extra.get("orb_max_entries")
    frac = rules["sizing"]["fraction"]
    ts_i = 0
    if trade_start is not None:
        ts = pd.Timestamp(trade_start)
        if df.index.tz is not None and ts.tzinfo is None:
            ts = ts.tz_localize("UTC")
        ts_i = int(df.index.searchsorted(ts, side="left"))
    cash = float(initial_capital)
    size = 0.0
    entry_px = 0.0
    entry_i = -1
    entry_comm = 0.0
    trail = None
    atr_sig = np.nan
    pend = None            # (fill_bar, side, size_or_None, reason, signal_bar)
    entries_in_sess = {}
    eq = np.empty(n)
    gross = np.empty(n)
    trades, orders = [], []
    for i in range(n):
        # fills at this bar's open
        if pend is not None and pend[0] == i:
            _, side, want, reason, sbar = pend
            pend = None
            if side == "buy" and size == 0:
                p = O[i] * (1 + slippage_perc)
                p = min(p, H[i])
                sz = want
                cost = sz * p * (1 + commission_perc)
                if cost > cash:
                    sz = cash / (p * (1 + commission_perc))
                if sz * p >= 1.0:
                    cm = sz * p * commission_perc
                    cash -= sz * p + cm
                    size, entry_px, entry_i, entry_comm = sz, p, i, cm
                    stop_mult = next((r["mult"] for r in ex if r["type"] in ("atr_stop", "atr_trailing_stop")), None)
                    trail = entry_px - stop_mult * atr_sig if stop_mult is not None and np.isfinite(atr_sig) else None
                    orders.append({"date": str(df.index[i]), "data": symbol, "side": "buy", "size": sz, "price": p,
                                   "value": sz * p, "comm": cm})
            elif side == "sell" and size > 0:
                p = max(O[i] * (1 - slippage_perc), L[i])
                cm = size * p * commission_perc
                cash += size * p - cm
                pnl = size * (p - entry_px) - entry_comm - cm
                trades.append({"data": symbol, "entry_date": str(df.index[entry_i]), "exit_date": str(df.index[i]),
                               "pnl": float(pnl), "ret": float(pnl / (size * entry_px)), "bars": int(i - entry_i),
                               "exit_reason": reason})
                orders.append({"date": str(df.index[i]), "data": symbol, "side": "sell", "size": -size, "price": p,
                               "value": size * p, "comm": cm})
                size = 0.0
                trail = None
        eq[i] = cash + size * C[i]
        gross[i] = size * C[i] / eq[i] if eq[i] > 0 else 0.0
        if i < ts_i or pend is not None:
            continue
        fill_at = i + 1 + int(delay_bars)
        if fill_at >= n:
            continue
        c = C[i]
        if size > 0:
            reason = None
            held = i - entry_i + 1
            for k, r in enumerate(ex):
                t = r["type"]
                if t in ("ma_cross_down", "close_below_ma_exit", "rsi_above") and pre[k][i]:
                    reason = t
                elif t == "atr_stop" and np.isfinite(atr_sig) and c < entry_px - r["mult"] * atr_sig:
                    reason = t
                elif t == "atr_trailing_stop" and trail is not None:
                    if c < trail:
                        reason = t
                    elif np.isfinite(pre[k][i]):
                        trail = max(trail, c - r["mult"] * pre[k][i])
                elif t == "fixed_stop_pct" and c < entry_px * (1 - r["pct"] / 100):
                    reason = t
                elif t == "take_profit_pct" and c > entry_px * (1 + r["pct"] / 100):
                    reason = t
                elif t == "time_stop" and held >= r["bars"]:
                    reason = t
                elif t == "session_close" and (not in_sess[i] or bte[i] <= r["bars_before"]):
                    reason = t
                elif t == "orb_range_fail" and orb_low is not None and np.isfinite(orb_low[i]) and c < orb_low[i]:
                    reason = t
                if reason:
                    break
            if reason:
                pend = (fill_at, "sell", None, reason, i)
        elif entry_sig[i]:
            if sess is not None and not in_sess[i]:
                continue
            atr_sig = atr_for_entry[i] if atr_for_entry is not None else np.nan
            if atr_for_entry is not None and not np.isfinite(atr_sig):
                continue
            if sess is not None and max_per_sess is not None:
                key = sid[i]
                if entries_in_sess.get(key, 0) >= max_per_sess:
                    continue
                entries_in_sess[key] = entries_in_sess.get(key, 0) + 1
            want = frac * eq[i] / c
            pend = (fill_at, "buy", want, "entry", i)
    idx = df.index
    s = slice(ts_i, n)
    return {"equity": pd.Series(eq[s], index=idx[s]), "gross": pd.Series(gross[s], index=idx[s]),
            "trades": trades, "orders": orders, "n_rejected": 0}


def summary(res, periods_per_year):
    """Compact stats: return, max drawdown, Sharpe, win rate, expectancy per trade, trade count."""
    eq = res["equity"]
    r = eq.pct_change().dropna()
    tr = res["trades"]
    pnl = np.array([t["ret"] for t in tr], dtype=float)
    dd = (eq / eq.cummax() - 1).min() if len(eq) else 0.0
    sh = float(r.mean() / r.std(ddof=1) * np.sqrt(periods_per_year)) if len(r) > 1 and r.std(ddof=1) > 0 else 0.0
    return {"total_return": float(eq.iloc[-1] / eq.iloc[0] - 1) if len(eq) else 0.0, "max_dd": float(dd),
            "sharpe": sh, "trades": int(len(tr)), "win_rate": float((pnl > 0).mean()) if len(pnl) else 0.0,
            "expectancy_ret": float(pnl.mean()) if len(pnl) else 0.0,
            "exit_reasons": pd.Series([t["exit_reason"] for t in tr]).value_counts().to_dict() if tr else {}}
