"""Backtrader reference for the cycle-5 opening-range breakout rule set. Used only as a cross-check of rq/rulesim.py.

It shares nothing with rulesim except the session labels (rq/rules.session_frame: in_session, minutes from open,
bars to session end, session id), which are fed in as extra data lines. Everything else is computed here on its
own: ATR(14) with Backtrader's indicator, the opening-range high per session, the entry and exit decisions, the
ATR trailing stop, order timing, slippage, commission, trade PnL and equity (Backtrader's broker).
Research only. Nothing here can place an order anywhere.
"""
import math

import backtrader as bt
import numpy as np
import pandas as pd

from . import rules as R


class _Feed(bt.feeds.PandasData):
    lines = ("in_sess", "bte", "mfo", "sid")
    params = (("in_sess", "in_sess"), ("bte", "bte"), ("mfo", "mfo"), ("sid", "sid"), ("openinterest", None))


class ORBStrategy(bt.Strategy):
    params = (("range_minutes", 30), ("mult", 2.5), ("atr_n", 14), ("frac", 0.5), ("delay", 0), ("bars_before", 1),
              ("max_entries", 1), ("symbol", "SYM"))

    def __init__(self):
        self.atr = bt.indicators.ATR(self.data, period=self.p.atr_n)
        self.eq = {}
        self.trades_log = []
        self.cur_sid = None
        self.rh = None
        self.entries = {}
        self.intent = None          # (submit_at_len, side, size, reason)
        self.order = None
        self.trail = None
        self.atr_sig = float("nan")
        self.entry_len = None
        self.reason = None
        self.n = None

    def _eq(self):
        self.eq[len(self.data) - 1] = self.broker.getvalue()

    def prenext(self):
        self._eq()

    def notify_order(self, order):
        if order.status == order.Completed:
            if order.isbuy():
                self.entry_len = len(self.data)
                self.trail = order.executed.price - self.p.mult * self.atr_sig if math.isfinite(self.atr_sig) else None
            else:
                self.trail = None
            self.order = None
        elif order.status in (order.Canceled, order.Margin, order.Rejected):
            raise RuntimeError(f"Backtrader order not filled: {order.getstatusname()}")

    def notify_trade(self, trade):
        if trade.isclosed:
            self.trades_log.append({"data": self.p.symbol,
                                    "entry_date": str(pd.Timestamp(bt.num2date(trade.dtopen)).tz_localize("UTC")),
                                    "exit_date": str(pd.Timestamp(bt.num2date(trade.dtclose)).tz_localize("UTC")),
                                    "pnl": float(trade.pnlcomm), "bars": int(trade.barlen),
                                    "exit_reason": self.reason})

    def next(self):
        d = self.data
        i = len(d) - 1
        if self.n is None:
            self.n = d.buflen()
        self._eq()
        insess = bool(d.in_sess[0])
        sid = int(d.sid[0])
        mfo = float(d.mfo[0])
        # opening range, built from this session's bars that open inside the window
        if insess:
            if sid != self.cur_sid:
                self.cur_sid, self.rh = sid, None
            if mfo < self.p.range_minutes:
                self.rh = d.high[0] if self.rh is None else max(self.rh, d.high[0])
        # a delayed order is submitted now so it fills at the next open
        if self.intent is not None and self.intent[0] == i:
            _, side, size, reason = self.intent
            self.intent = None
            self.order = self.buy(size=size) if side == "buy" else self.close()
            return
        if self.order is not None or self.intent is not None:
            return
        if i + 1 + self.p.delay >= self.n:
            return
        c = d.close[0]
        pos = self.getposition(d).size
        if pos > 0:
            reason = None
            if self.trail is not None:
                if c < self.trail:
                    reason = "atr_trailing_stop"
                elif not math.isnan(self.atr[0]):
                    self.trail = max(self.trail, c - self.p.mult * self.atr[0])
            if reason is None and (not insess or int(d.bte[0]) <= self.p.bars_before):
                reason = "session_close"
            if reason:
                self.reason = reason
                self._send(i, "sell", None, reason)
            return
        if not insess or self.rh is None or mfo < self.p.range_minutes:
            return
        if not (c > self.rh and int(d.bte[0]) >= 2):
            return
        a = self.atr[0]
        if math.isnan(a):
            return
        if self.entries.get(sid, 0) >= self.p.max_entries:
            return
        self.entries[sid] = self.entries.get(sid, 0) + 1
        self.atr_sig = a
        self._send(i, "buy", self.p.frac * self.broker.getvalue() / c, "entry")

    def _send(self, i, side, size, reason):
        if self.p.delay <= 0:
            self.order = self.buy(size=size) if side == "buy" else self.close()
        else:
            self.intent = (i + self.p.delay, side, size, reason)


def run(df, params, commission_perc, slippage_perc, initial_capital, session, delay_bars=0, frac=0.5, atr_n=14,
        symbol="SYM"):
    sess = R.session_frame(df.index, session)
    x = pd.DataFrame({"open": df["Open"].to_numpy(float), "high": df["High"].to_numpy(float),
                      "low": df["Low"].to_numpy(float), "close": df["Close"].to_numpy(float),
                      "volume": df["Volume"].to_numpy(float),
                      "in_sess": sess["in_session"].to_numpy().astype(float),
                      "bte": sess["bars_to_end"].to_numpy().astype(float),
                      "mfo": np.asarray(sess["minutes_from_open"], dtype=float),
                      "sid": (sess["session_id"].to_numpy().astype("datetime64[D]").astype("int64")).astype(float)},
                     index=df.index.tz_convert("UTC").tz_localize(None))
    c = bt.Cerebro(stdstats=False)
    c.broker.set_coc(False)
    c.broker.setcash(initial_capital)
    c.broker.setcommission(commission=commission_perc)
    c.broker.set_slippage_perc(slippage_perc, slip_open=True, slip_limit=True, slip_match=True, slip_out=False)
    c.adddata(_Feed(dataname=x, open="open", high="high", low="low", close="close", volume="volume"), name=symbol)
    c.addstrategy(ORBStrategy, range_minutes=params["range_minutes"], mult=params["atr_mult"], atr_n=atr_n,
                  frac=frac, delay=delay_bars, symbol=symbol)
    s = c.run(runonce=True, preload=True)[0]
    eq = pd.Series(s.eq).sort_index()
    eq.index = df.index[eq.index.to_numpy()]
    return {"equity": eq, "trades": s.trades_log}

