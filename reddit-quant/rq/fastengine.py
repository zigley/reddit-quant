"""Fast engine for parameter sweeps.

Same rules as rq/engine.py (Backtrader), reimplemented without Backtrader's per-bar object overhead:
  * Indicators are computed once per array with numpy, using Backtrader's own formulas
    (fsum SMA, Wilder smoothing seeded with an SMA, population StdDev via sqrt(|E[x^2]-E[x]^2|),
    RSI_Safe zero-division rules, ATR from true range).
  * Portfolio accounting stays a bar loop because sizing depends on equity (path dependent).
    It mirrors Backtrader's BackBroker: submit-time cash check at the creation (close) price,
    market fills at the next open with percentage slippage capped at the bar high/low, percentage
    commission on fill value, and the real-fill cash check that rejects a buy the cash cannot cover.
  * Signals at the close of bar t, fills at the open of bar t+1, optional extra delay bars.
  * trade_start (optional): indicators use all bars, but no order is submitted before trade_start
    and equity is only recorded from trade_start. The forward tracker uses this so earlier bars only
    warm up indicators.

run_backtest_fast returns the same dict as engine.run_backtest (equity, gross, trades, orders, n_rejected),
so metrics.segment_metrics works unchanged. tests/test_fastengine.py and `python -m rq crosscheck`
compare the two engines trade by trade.
"""
import math

import numpy as np
import pandas as pd

from .engine import LOGIC, TEMPLATES

ENGINE_NAME = "fastengine"
ENGINE_VERSION = "1.0.0"   # bump when trade or accounting logic changes; source_sha256 pins the exact file


def engine_info():
    """Name, version and sha256 of this source file. Written into every new ledger row the gated path makes."""
    import hashlib
    from pathlib import Path
    src = Path(__file__).read_bytes()
    return {"name": ENGINE_NAME, "version": ENGINE_VERSION, "source_sha256": hashlib.sha256(src).hexdigest()}

# ----------------------------------------------------------------------------- indicators
NAN = float("nan")


def sma(x, n):
    """Backtrader Average.once: fsum over the window / n. NaN before the window is full."""
    x = np.asarray(x, dtype=float)
    out = np.full(len(x), NAN)
    lst = x.tolist()
    first = _first_valid(x)
    for i in range(first + n - 1, len(x)):
        out[i] = math.fsum(lst[i - n + 1:i + 1]) / n
    return out


def _first_valid(x):
    ok = np.where(~np.isnan(x))[0]
    return int(ok[0]) if len(ok) else len(x)


def smma(x, n):
    """Backtrader SmoothedMovingAverage: SMA seed over the first n valid values, then Wilder smoothing."""
    x = np.asarray(x, dtype=float)
    out = np.full(len(x), NAN)
    first = _first_valid(x)
    s = first + n - 1
    if s >= len(x):
        return out
    out[s] = math.fsum(x[first:s + 1].tolist()) / n
    alpha = 1.0 / n
    alpha1 = 1.0 - alpha
    prev = out[s]
    xl = x.tolist()
    for i in range(s + 1, len(x)):
        prev = prev * alpha1 + xl[i] * alpha
        out[i] = prev
    return out


def true_range(h, l, c):
    h, l, c = (np.asarray(a, dtype=float) for a in (h, l, c))
    pc = np.concatenate([[NAN], c[:-1]])
    th = np.maximum(h, pc)
    tl = np.minimum(l, pc)
    tr = th - tl
    tr[0] = NAN
    return tr


def atr(h, l, c, n=14):
    return smma(true_range(h, l, c), n)


def rsi_safe(c, n):
    c = np.asarray(c, dtype=float)
    d = np.concatenate([[NAN], c[1:] - c[:-1]])
    up = np.where(np.isnan(d), NAN, np.maximum(d, 0.0))
    dn = np.where(np.isnan(d), NAN, np.maximum(-d, 0.0))
    mu, md = smma(up, n), smma(dn, n)
    out = np.full(len(c), NAN)
    for i in range(len(c)):
        a, b = mu[i], md[i]
        if math.isnan(a) or math.isnan(b):
            continue
        if b == 0.0:
            rs = 1.0 if a == 0.0 else float("inf")   # RSI_Safe: 0/0 -> RSI 50, x/0 -> RSI 100
        else:
            rs = a / b
        out[i] = 100.0 - 100.0 / (1.0 + rs)
    return out


def rolling_max(x, n):
    x = np.asarray(x, dtype=float)
    out = np.full(len(x), NAN)
    if len(x) >= n:
        out[n - 1:] = np.lib.stride_tricks.sliding_window_view(x, n).max(axis=1)
    return out


def rolling_min(x, n):
    x = np.asarray(x, dtype=float)
    out = np.full(len(x), NAN)
    if len(x) >= n:
        out[n - 1:] = np.lib.stride_tricks.sliding_window_view(x, n).min(axis=1)
    return out


def bollinger(c, n, dev):
    c = np.asarray(c, dtype=float)
    mid = sma(c, n)
    meansq = sma(np.power(c, 2), n)
    sd = np.power(np.abs(meansq - np.power(mid, 2)), 0.5)
    k = dev * sd
    return mid, mid + k, mid - k


def shift(x, k=1):
    """Value k bars ago (Backtrader line[-k])."""
    out = np.full(len(x), NAN)
    out[k:] = x[:-k]
    return out


# ----------------------------------------------------------------------------- engine
class _Cache:
    """Per price-set indicator cache, so a 25-config sweep computes each SMA or ATR once."""

    def __init__(self, O, H, L, C):
        self.O, self.H, self.L, self.C = O, H, L, C
        self.store = {}

    def get(self, key, fn):
        if key not in self.store:
            self.store[key] = np.column_stack([fn(j) for j in range(self.C.shape[1])])
        return self.store[key]


def _indicators(T, tp, cache):
    O, H, L, C = cache.O, cache.H, cache.L, cache.C
    I = {"atr": cache.get(("atr", 14), lambda j: atr(H[:, j], L[:, j], C[:, j], 14))}
    minp = [15]
    if T == "rsi_meanrev":
        n, tn = int(tp["rsi_n"]), int(tp["trend_n"])
        I["rsi"] = cache.get(("rsi", n), lambda j: rsi_safe(C[:, j], n))
        I["trend"] = cache.get(("sma", tn), lambda j: sma(C[:, j], tn))
        minp += [n + 1, tn]
    elif T == "ibs_meanrev":
        tn = int(tp["trend_n"])
        I["trend"] = cache.get(("sma", tn), lambda j: sma(C[:, j], tn))
        minp += [tn]
    elif T == "sma_cross":
        f, s = int(tp["fast_n"]), int(tp["slow_n"])
        I["fast"] = cache.get(("sma", f), lambda j: sma(C[:, j], f))
        I["slow"] = cache.get(("sma", s), lambda j: sma(C[:, j], s))
        minp += [f, s]
    elif T == "donchian_breakout":
        e, x = int(tp["entry_n"]), int(tp["exit_n"])
        I["hh"] = cache.get(("hh", e), lambda j: rolling_max(H[:, j], e))
        I["ll"] = cache.get(("ll", x), lambda j: rolling_min(L[:, j], x))
        minp += [e, x]
    elif T == "bollinger_meanrev":
        n, dv, tn = int(tp["bb_n"]), float(tp["bb_std"]), int(tp["trend_n"])
        I["bb_mid"] = cache.get(("bbmid", n), lambda j: sma(C[:, j], n))
        sd = cache.get(("bbsd", n), lambda j: np.power(np.abs(sma(np.power(C[:, j], 2), n)
                                                             - np.power(sma(C[:, j], n), 2)), 0.5))
        I["bb_bot"] = I["bb_mid"] - dv * sd
        I["trend"] = cache.get(("sma", tn), lambda j: sma(C[:, j], tn))
        minp += [n, tn]
    elif T == "xs_momentum":
        lb = int(tp["lookback"])
        minp += [lb + 1]
    else:
        raise ValueError(f"fast engine has no template {T}")
    return I, max(minp)


def _slip_up(price, high, slip):
    if not slip:
        return price
    p = price * (1 + slip)
    return p if p <= high else high


def _slip_down(price, low, slip):
    if not slip:
        return price
    p = price * (1 - slip)
    return p if p >= low else low


def run_backtest_fast(cfg, prices, template, params, end=None, cost_mult=1.0, delay_bars=0, cash=None,
                      trade_start=None, cache=None):
    if cfg.get("live_trading") is not False:
        raise SystemExit("live_trading must be false")
    syms = list(prices.keys())
    dfs = []
    for s in syms:
        df = prices[s]
        if end is not None:
            df = df.loc[: pd.Timestamp(end)]
        dfs.append(df)
    idx = dfs[0].index
    for s, df in zip(syms, dfs):
        if not df.index.equals(idx):
            raise ValueError(f"{s}: calendars differ; align prices first (data.load_prices does this)")
    if cache is None:
        cache = _Cache(*(np.column_stack([df[k].to_numpy(dtype=float) for df in dfs])
                         for k in ("Open", "High", "Low", "Close")))
    O, H, L, C = cache.O, cache.H, cache.L, cache.C
    n_bars, S = C.shape
    tp = dict(TEMPLATES[template]["fixed"])
    tp.update(params)
    T = LOGIC.get(template, template)
    I, minp = _indicators(T, tp, cache)
    first = minp - 1
    risk = cfg["risk_limits"]
    comm_rate = cfg["costs"]["commission_perc"] * cost_mult
    slip = cfg["costs"]["slippage_perc"] * cost_mult
    stop_atr = float(tp.get("stop_atr", 3.0))
    max_pos = risk["max_concurrent_positions"]
    dates = idx
    ts_i = 0
    if trade_start is not None:
        ts_i = int(np.searchsorted(dates.values, np.datetime64(pd.Timestamp(trade_start)), side="left"))

    cash_bal = float(cash or cfg["initial_capital"])
    pos_size = [0.0] * S
    pos_price = [0.0] * S
    entry = {}          # s -> dict(bar, price, atr)
    entry_atr = {}
    entry_val = {}
    entry_comm = {}
    entry_i = {}
    submitted = []      # orders created this bar: dict(s, buy, size, created_price)
    intents = []        # (due_bar, kind, s, score)
    eq_dates, eq_vals, gross_vals = [], [], []
    orders_log, trades_log = [], []
    n_rejected = 0
    bar = 0
    xs_target = set()

    def value_at(i):
        pv = 0.0
        for j in range(S):
            if pos_size[j]:
                pv += pos_size[j] * C[i, j]
        return cash_bal + pv

    for i in range(n_bars):
        # ---------------- broker: submit-time cash check, then fills at this bar's open
        if submitted:
            c_ps = cash_bal
            accepted = []
            for o in submitted:
                j = o["s"]
                if o["buy"]:
                    v = abs(o["size"]) * o["created_price"]
                    c_ps -= v
                    c_ps -= abs(o["size"]) * comm_rate * o["created_price"]
                else:
                    c_ps += abs(o["size"]) * o["created_price"] + 0.0
                    c_ps -= abs(o["size"]) * comm_rate * o["created_price"]
                if c_ps >= 0.0:
                    accepted.append(o)
                else:
                    n_rejected += 1
            submitted = []
            for o in accepted:
                j = o["s"]
                if o["buy"]:
                    p = _slip_up(O[i, j], H[i, j], slip)
                    sz = o["size"]
                    c_new = cash_bal - abs(sz) * p
                    cm = abs(sz) * comm_rate * p
                    c_new -= cm
                    if c_new < 0.0:
                        n_rejected += 1
                        continue
                    cash_bal = c_new
                    pos_size[j] = sz
                    pos_price[j] = p
                    orders_log.append({"date": str(dates[i].date()), "data": syms[j], "side": "buy", "size": float(sz),
                                       "price": float(p), "value": float(abs(sz) * p), "comm": float(cm),
                                       "bar_open": float(O[i, j])})
                    entry_val[j] = float(abs(sz) * p)
                    entry_comm[j] = cm
                    entry_i[j] = i
                    entry[j] = {"bar": bar, "price": float(p), "atr": entry_atr.get(j)}
                else:
                    p = _slip_down(O[i, j], L[i, j], slip)
                    sz = pos_size[j]
                    pnl = sz * (p - pos_price[j]) * 1.0
                    cash_bal += abs(sz) * pos_price[j] + pnl * True
                    cm = abs(sz) * comm_rate * p
                    cash_bal -= cm
                    orders_log.append({"date": str(dates[i].date()), "data": syms[j], "side": "sell", "size": float(-sz),
                                       "price": float(p), "value": float(abs(sz) * p), "comm": float(cm),
                                       "bar_open": float(O[i, j])})
                    pnlcomm = pnl - (entry_comm.get(j, 0.0) + cm)
                    ev = entry_val.get(j, 0.0)
                    trades_log.append({"data": syms[j], "entry_date": str(dates[entry_i[j]].date()),
                                       "exit_date": str(dates[i].date()), "pnl": float(pnlcomm),
                                       "ret": float(pnlcomm / ev) if ev else 0.0, "bars": int(i - entry_i[j])})
                    pos_size[j] = 0.0
                    pos_price[j] = 0.0
                    entry.pop(j, None)

        if i < first:
            continue
        # ---------------- strategy next()
        bar += 1
        eqv = value_at(i)
        gross_now = sum(abs(pos_size[j]) * C[i, j] for j in range(S) if pos_size[j])
        if i >= ts_i:
            eq_dates.append(dates[i])
            eq_vals.append(float(eqv))
            gross_vals.append(float(gross_now / eqv) if eqv > 0 else 0.0)
        trading = i >= ts_i
        pending = set()          # symbols with an order created this bar
        pend_buy_val = [0.0]

        def submit_entry(j):
            if pos_size[j] > 0 or j in pending:
                return
            n_open = sum(1 for k in range(S) if pos_size[k] > 0 or (k in pending and any(o["s"] == k and o["buy"] for o in submitted)))
            if n_open >= max_pos:
                return
            a = float(I["atr"][i, j])
            c = float(C[i, j])
            stop_dist = stop_atr * a
            if stop_dist <= 0 or c <= 0:
                return
            size_risk = risk["max_risk_per_position"] * eqv / stop_dist
            size_cap = risk["max_position_concentration"] * eqv / c
            room = risk["max_gross_leverage"] * 0.98 * eqv - gross_now - pend_buy_val[0]
            size = min(size_risk, size_cap, room / c)
            if size * c < 1.0:
                return
            entry_atr[j] = a
            submitted.append({"s": j, "buy": True, "size": size, "created_price": c})
            pending.add(j)
            pend_buy_val[0] += abs(size) * c

        def submit_exit(j):
            if pos_size[j] > 0 and j not in pending:
                submitted.append({"s": j, "buy": False, "size": pos_size[j], "created_price": float(C[i, j])})
                pending.add(j)

        def rebalance_bar():
            return bar % int(tp["rebalance_bars"]) == 0

        def entry_signal(j):
            c = C[i, j]
            if T == "rsi_meanrev":
                if I["rsi"][i, j] < tp["rsi_entry"] and c > I["trend"][i, j]:
                    return float(tp["rsi_entry"] - I["rsi"][i, j])
            elif T == "ibs_meanrev":
                rng = H[i, j] - L[i, j]
                ibs = (c - L[i, j]) / rng if rng > 0 else 0.5
                if ibs < tp["ibs_entry"] and c > I["trend"][i, j]:
                    return float(tp["ibs_entry"] - ibs)
            elif T == "sma_cross":
                f, s_ = I["fast"], I["slow"]
                if f[i, j] > s_[i, j] and f[i - 1, j] <= s_[i - 1, j]:
                    return float(f[i, j] / s_[i, j] - 1)
            elif T == "donchian_breakout":
                hh = I["hh"][i - 1, j]
                if c > hh:
                    return float(c / hh - 1)
            elif T == "bollinger_meanrev":
                bot = I["bb_bot"][i, j]
                if c < bot and c > I["trend"][i, j]:
                    a = I["atr"][i, j]
                    return float((bot - c) / a) if a > 0 else 0.0
            elif T == "xs_momentum":
                if j in xs_target:
                    lb = int(tp["lookback"])
                    return float(c / C[i - lb, j] - 1)
            return None

        def exit_signal(j):
            c = C[i, j]
            e = entry.get(j)
            held = bar - e["bar"] if e else 0
            if e and c < e["price"] - stop_atr * e["atr"]:
                return "stop"
            if T == "rsi_meanrev":
                if I["rsi"][i, j] > tp["rsi_exit"]:
                    return "signal"
                if held >= tp["max_hold"]:
                    return "time"
            elif T == "ibs_meanrev":
                if c > H[i - 1, j]:
                    return "signal"
                if held >= tp["max_hold"]:
                    return "time"
            elif T == "sma_cross":
                if I["fast"][i, j] < I["slow"][i, j]:
                    return "signal"
            elif T == "donchian_breakout":
                if c < I["ll"][i - 1, j]:
                    return "signal"
            elif T == "bollinger_meanrev":
                if c > I["bb_mid"][i, j]:
                    return "signal"
                if held >= tp["max_hold"]:
                    return "time"
            elif T == "xs_momentum":
                if j not in xs_target and rebalance_bar():
                    return "signal"
            return None

        if not trading:
            continue
        due = [x for x in intents if x[0] <= bar]
        intents = [x for x in intents if x[0] > bar]
        due.sort(key=lambda x: (x[1] != "exit", -x[3]))
        for _, kind, j, score in due:
            (submit_exit if kind == "exit" else submit_entry)(j)

        if T == "xs_momentum" and rebalance_bar():
            lb, n = int(tp["lookback"]), int(tp["top_n"])
            scores = []
            for j in range(S):
                if i + 1 > lb:
                    scores.append((C[i, j] / C[i - lb, j] - 1, syms[j], j))
            scores.sort(key=lambda x: (-x[0], x[1]))
            xs_target = {j for r, _, j in scores[:n] if r > 0}

        delay = int(delay_bars)

        def emit(kind, j, score):
            if delay <= 0:
                (submit_exit if kind == "exit" else submit_entry)(j)
            else:
                intents.append((bar + delay, kind, j, score))

        def intent_exists(j, kind):
            return any(x[2] == j and x[1] == kind for x in intents)

        for j in range(S):
            if pos_size[j] > 0 and j not in pending and not intent_exists(j, "exit"):
                if exit_signal(j):
                    emit("exit", j, 0.0)
        cands = []
        for j in range(S):
            if pos_size[j] == 0 and j not in pending and not intent_exists(j, "entry"):
                if T == "xs_momentum" and not rebalance_bar():
                    continue
                s_ = entry_signal(j)
                if s_ is not None:
                    cands.append((s_, j))
        cands.sort(key=lambda x: (-x[0], syms[x[1]]))
        for s_, j in cands:
            emit("entry", j, s_)

    eidx = pd.DatetimeIndex(eq_dates)
    return {"equity": pd.Series(eq_vals, index=eidx), "gross": pd.Series(gross_vals, index=eidx),
            "trades": trades_log, "orders": orders_log, "n_rejected": n_rejected}


def make_cache(prices, end=None):
    dfs = [df.loc[: pd.Timestamp(end)] if end is not None else df for df in prices.values()]
    return _Cache(*(np.column_stack([df[k].to_numpy(dtype=float) for df in dfs]) for k in ("Open", "High", "Low", "Close")))
