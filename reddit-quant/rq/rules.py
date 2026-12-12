"""Rule grammar v2: entries, trend-change exits, stops, opening-range breakouts and sessions.

A rule set is a plain dict (it goes into a frozen YAML spec and is hashed like every other spec field):

    timeframe: 5m
    session: {tz: America/New_York, open: "09:30", close: "16:00", days: [0, 1, 2, 3, 4]}
    entry_logic: all                      # all | any
    entry:
      - {type: orb_breakout, range_minutes: 15, side: long, cutoff_minutes: 120}
      - {type: close_above_ma, n: 200, kind: sma}
    exit:                                 # any exit rule fires the exit
      - {type: ma_cross_down, fast: 20, slow: 50, kind: ema}
      - {type: atr_trailing_stop, n: 14, mult: 3.0}
      - {type: time_stop, bars: 10}
      - {type: session_close}
    sizing: {fraction: 0.25}

Every signal is computed from bars up to and including bar t's close. The simulator (rq/rulesim.py)
fills at bar t+1's open, the same execution rule as the daily engine. Stops are close-based.

Sessions use IANA time zones through zoneinfo, so US daylight saving shifts are handled. Bar stamps are
UTC open times. A bar belongs to a session when its open time falls in [open, close) local time.
A session whose close is earlier than its open (for example futures 18:00 to 17:00) runs overnight and
is labelled with the local date of its open.

extract_rules(text) reads untrusted Reddit text with regexes only. It returns candidate rule dicts with
the matched snippet and a list of missing fields. It never executes or follows the text.
"""
import re
from datetime import time as dtime
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

GRAMMAR_VERSION = "rules-v2"

SCHEMA = {
    # type: {field: (python type, required, default)}
    "close_above_ma": {"n": (int, True, None), "kind": (str, False, "sma")},
    "close_below_ma": {"n": (int, True, None), "kind": (str, False, "sma")},
    "ma_cross_up": {"fast": (int, True, None), "slow": (int, True, None), "kind": (str, False, "sma")},
    "rsi_below": {"n": (int, True, None), "level": (float, True, None)},
    "breakout_high": {"n": (int, True, None)},
    "orb_breakout": {"range_minutes": (int, True, None), "side": (str, False, "long"),
                     "cutoff_minutes": (int, False, None), "buffer_bps": (float, False, 0.0),
                     "max_entries_per_session": (int, False, 1)},
    # exits
    "ma_cross_down": {"fast": (int, True, None), "slow": (int, True, None), "kind": (str, False, "sma")},
    "close_below_ma_exit": {"n": (int, True, None), "kind": (str, False, "sma")},
    "rsi_above": {"n": (int, True, None), "level": (float, True, None)},
    "atr_trailing_stop": {"n": (int, False, 14), "mult": (float, True, None)},
    "atr_stop": {"n": (int, False, 14), "mult": (float, True, None)},
    "fixed_stop_pct": {"pct": (float, True, None)},
    "take_profit_pct": {"pct": (float, True, None)},
    "time_stop": {"bars": (int, True, None)},
    "session_close": {"bars_before": (int, False, 1)},
    "orb_range_fail": {},
}
ENTRY_TYPES = {"close_above_ma", "close_below_ma", "ma_cross_up", "rsi_below", "breakout_high", "orb_breakout"}
EXIT_TYPES = set(SCHEMA) - ENTRY_TYPES
SESSION_TYPES = {"orb_breakout", "session_close", "orb_range_fail"}


class RuleError(ValueError):
    pass


def _norm_rule(r, allowed):
    if not isinstance(r, dict) or "type" not in r:
        raise RuleError(f"rule must be a dict with a type: {r!r}")
    t = r["type"]
    if t not in allowed:
        raise RuleError(f"rule type {t!r} not allowed here (allowed: {sorted(allowed)})")
    spec = SCHEMA[t]
    unknown = set(r) - set(spec) - {"type"}
    if unknown:
        raise RuleError(f"{t}: unknown fields {sorted(unknown)}")
    out = {"type": t}
    for f, (typ, req, default) in spec.items():
        if f in r:
            v = r[f]
            if typ is int and (isinstance(v, bool) or not isinstance(v, (int, np.integer))):
                raise RuleError(f"{t}.{f} must be an integer")
            if typ is float and (isinstance(v, bool) or not isinstance(v, (int, float, np.integer, np.floating))):
                raise RuleError(f"{t}.{f} must be a number")
            if typ is str and not isinstance(v, str):
                raise RuleError(f"{t}.{f} must be text")
            out[f] = typ(v)
        elif req:
            raise RuleError(f"{t}: missing required field {f}")
        elif default is not None:
            out[f] = default
    for f in ("n", "fast", "slow", "bars", "range_minutes"):
        if f in out and out[f] <= 0:
            raise RuleError(f"{t}.{f} must be > 0")
    if "fast" in out and out["fast"] >= out["slow"]:
        raise RuleError(f"{t}: fast must be shorter than slow")
    if out.get("kind") not in (None, "sma", "ema"):
        raise RuleError(f"{t}.kind must be sma or ema")
    if out.get("side") not in (None, "long"):
        raise RuleError(f"{t}.side: only long is supported (shorts are disabled by the risk limits)")
    for f in ("mult", "pct"):
        if f in out and out[f] <= 0:
            raise RuleError(f"{t}.{f} must be > 0")
    return out


def _parse_hhmm(s):
    m = re.fullmatch(r"(\d{1,2}):(\d{2})", str(s))
    if not m or int(m.group(1)) > 23 or int(m.group(2)) > 59:
        raise RuleError(f"bad session time {s!r}, use HH:MM")
    return dtime(int(m.group(1)), int(m.group(2)))


def validate(rules):
    """Return a normalised copy of a rule set, or raise RuleError."""
    if not isinstance(rules, dict):
        raise RuleError("rule set must be a dict")
    allowed_top = {"timeframe", "session", "entry", "exit", "entry_logic", "sizing", "grammar"}
    unknown = set(rules) - allowed_top
    if unknown:
        raise RuleError(f"unknown rule-set fields {sorted(unknown)}")
    out = {"grammar": GRAMMAR_VERSION, "timeframe": str(rules.get("timeframe", "1d")),
           "entry_logic": rules.get("entry_logic", "all")}
    if out["entry_logic"] not in ("all", "any"):
        raise RuleError("entry_logic must be all or any")
    if not rules.get("entry"):
        raise RuleError("at least one entry rule is required")
    if not rules.get("exit"):
        raise RuleError("at least one exit rule is required (no open-ended holds)")
    out["entry"] = [_norm_rule(r, ENTRY_TYPES) for r in rules["entry"]]
    out["exit"] = [_norm_rule(r, EXIT_TYPES) for r in rules["exit"]]
    need_session = any(r["type"] in SESSION_TYPES for r in out["entry"] + out["exit"])
    if "session" in rules:
        s = rules["session"]
        if not isinstance(s, dict):
            raise RuleError("session must be a dict")
        tz = s.get("tz")
        try:
            ZoneInfo(tz)
        except Exception:
            raise RuleError(f"unknown time zone {tz!r}")
        _parse_hhmm(s.get("open")), _parse_hhmm(s.get("close"))
        days = s.get("days", [0, 1, 2, 3, 4, 5, 6])
        if not all(isinstance(d, int) and 0 <= d <= 6 for d in days):
            raise RuleError("session.days are weekday numbers 0 (Mon) to 6 (Sun)")
        out["session"] = {"tz": tz, "open": s["open"], "close": s["close"], "days": list(days)}
    elif need_session:
        raise RuleError("orb and session_close rules need a session block")
    sz = rules.get("sizing", {"fraction": 0.25})
    frac = sz.get("fraction")
    if not isinstance(frac, (int, float)) or not 0 < frac <= 1:
        raise RuleError("sizing.fraction must be in (0, 1]")
    out["sizing"] = {"fraction": float(frac)}
    return out


# ----------------------------------------------------------------------------- sessions
def session_frame(index_utc, session):
    """Per-bar session labels: in_session, session_id (local date of the session open), minutes_from_open,
    is_last_bar (last in-session bar of its session) and bars_to_end (0 on the last bar)."""
    idx = pd.DatetimeIndex(index_utc)
    if idx.tz is None:
        raise ValueError("bar index must be tz-aware UTC")
    tz = ZoneInfo(session["tz"])
    loc = idx.tz_convert(tz)
    o, c = _parse_hhmm(session["open"]), _parse_hhmm(session["close"])
    mins = loc.hour * 60 + loc.minute
    om, cm = o.hour * 60 + o.minute, c.hour * 60 + c.minute
    local_date = loc.normalize().tz_localize(None)
    if cm > om:
        ins = (mins >= om) & (mins < cm)
        sdate = local_date
        mfo = mins - om
    else:  # overnight session
        after_open = mins >= om
        ins = after_open | (mins < cm)
        sdate = local_date.where(after_open, local_date - pd.Timedelta(days=1))
        mfo = np.where(after_open, mins - om, mins + 1440 - om)
    days = set(session.get("days", range(7)))
    wd = pd.DatetimeIndex(sdate).day_of_week
    ins = np.asarray(ins) & np.isin(wd, list(days))
    df = pd.DataFrame({"in_session": ins, "session_id": pd.DatetimeIndex(sdate),
                       "minutes_from_open": np.asarray(mfo)}, index=idx)
    sid = df["session_id"].where(df["in_session"])
    pos = df.groupby(sid).cumcount(ascending=False)
    df["bars_to_end"] = np.where(df["in_session"], pos.reindex(df.index).fillna(-1).astype(int), -1)
    df["is_last_bar"] = df["bars_to_end"] == 0
    return df


# ----------------------------------------------------------------------------- indicators (float64, pandas)
def ma(close, n, kind="sma"):
    s = pd.Series(close, dtype=float)
    if kind == "ema":
        seed = s.rolling(n).mean()
        out = np.full(len(s), np.nan)
        if len(s) >= n:
            out[n - 1] = seed.iloc[n - 1]
            a = 2.0 / (n + 1)
            v = s.to_numpy()
            for i in range(n, len(s)):
                out[i] = out[i - 1] * (1 - a) + v[i] * a
        return out
    return s.rolling(n).mean().to_numpy()


def wilder_atr(h, l, c, n=14):
    h, l, c = (pd.Series(x, dtype=float).to_numpy() for x in (h, l, c))
    pc = np.concatenate([[np.nan], c[:-1]])
    tr = np.maximum(h, pc) - np.minimum(l, pc)
    tr[0] = np.nan
    out = np.full(len(c), np.nan)
    if len(c) > n:
        out[n] = np.mean(tr[1:n + 1])
        a = 1.0 / n
        for i in range(n + 1, len(c)):
            out[i] = out[i - 1] * (1 - a) + tr[i] * a
    return out


def rsi(c, n):
    c = pd.Series(c, dtype=float).to_numpy()
    d = np.concatenate([[np.nan], np.diff(c)])
    up, dn = np.where(d > 0, d, 0.0), np.where(d < 0, -d, 0.0)
    up[0] = dn[0] = np.nan
    out = np.full(len(c), np.nan)
    if len(c) > n:
        au, ad = np.mean(up[1:n + 1]), np.mean(dn[1:n + 1])
        for i in range(n, len(c)):
            if i > n:
                au = au * (1 - 1 / n) + up[i] / n
                ad = ad * (1 - 1 / n) + dn[i] / n
            out[i] = 50.0 if (au == 0 and ad == 0) else (100.0 if ad == 0 else 100 - 100 / (1 + au / ad))
    return out


# ----------------------------------------------------------------------------- entry masks
def orb_levels(df, sess, range_minutes):
    """Opening-range high and low per session, known only once the range window has closed.
    Returns arrays aligned to bars: rh, rl (NaN until the window is complete) and in_window."""
    in_win = sess["in_session"].to_numpy() & (sess["minutes_from_open"].to_numpy() < range_minutes)
    sid = sess["session_id"].where(sess["in_session"])
    hi = df["High"].where(in_win)
    lo = df["Low"].where(in_win)
    rh = hi.groupby(sid).transform("max")
    rl = lo.groupby(sid).transform("min")
    # the window must be fully covered: a bar at or after range_minutes must exist with the window complete
    known = sess["in_session"].to_numpy() & (sess["minutes_from_open"].to_numpy() >= range_minutes)
    rh = rh.where(known).to_numpy()
    rl = rl.where(known).to_numpy()
    return rh, rl, in_win


def entry_masks(df, rules, sess=None):
    c = df["Close"].to_numpy(dtype=float)
    masks = []
    extra = {}
    for r in rules["entry"]:
        t = r["type"]
        if t == "close_above_ma":
            masks.append(c > ma(c, r["n"], r["kind"]))
        elif t == "close_below_ma":
            masks.append(c < ma(c, r["n"], r["kind"]))
        elif t == "ma_cross_up":
            f, s = ma(c, r["fast"], r["kind"]), ma(c, r["slow"], r["kind"])
            prev = np.concatenate([[False], (f[:-1] <= s[:-1])])
            masks.append((f > s) & prev)
        elif t == "rsi_below":
            masks.append(rsi(c, r["n"]) < r["level"])
        elif t == "breakout_high":
            hh = pd.Series(df["High"].to_numpy(dtype=float)).rolling(r["n"]).max().shift(1).to_numpy()
            masks.append(c > hh)
        elif t == "orb_breakout":
            rh, rl, _ = orb_levels(df, sess, r["range_minutes"])
            lvl = rh * (1 + r["buffer_bps"] / 1e4)
            m = sess["in_session"].to_numpy() & (c > lvl)
            if r.get("cutoff_minutes") is not None:
                m &= sess["minutes_from_open"].to_numpy() < r["cutoff_minutes"]
            m &= sess["bars_to_end"].to_numpy() >= 2   # leave room to fill and exit inside the session
            masks.append(m)
            extra["orb_low"] = rl
            extra["orb_max_entries"] = r["max_entries_per_session"]
    masks = [np.nan_to_num(np.asarray(m, dtype=float), nan=0.0).astype(bool) for m in masks]
    out = np.logical_and.reduce(masks) if rules["entry_logic"] == "all" else np.logical_or.reduce(masks)
    return out, extra


# ----------------------------------------------------------------------------- text extraction (untrusted input)
TZ_WORDS = {"et": "America/New_York", "est": "America/New_York", "edt": "America/New_York",
            "ny": "America/New_York", "new york": "America/New_York", "eastern": "America/New_York",
            "ct": "America/Chicago", "cst": "America/Chicago", "cdt": "America/Chicago", "central": "America/Chicago",
            "pt": "America/Los_Angeles", "pst": "America/Los_Angeles", "pdt": "America/Los_Angeles",
            "utc": "UTC", "gmt": "UTC", "london": "Europe/London"}
_NUM = r"(\d+(?:\.\d+)?)"
_MA = r"(?:(\d{1,3})\s*-?\s*(?:day|d|period|bar)?\s*)?(sma|ema|ma|moving average)"
PATTERNS = {
    "ma_cross_down": re.compile(r"(?:exit|sell|close|get out)[^.\n]{0,60}?\b(\d{1,3})\s*-?\s*(?:day|d|period|bar)?\s*"
                                r"(sma|ema|ma)\b[^.\n]{0,25}?(?:cross(?:es)?|drops?|falls?)\s*(?:back\s*)?(?:below|under|down)"
                                r"[^.\n]{0,20}?\b(\d{1,3})", re.I),
    "death_cross": re.compile(r"death cross", re.I),
    "atr_trailing_stop": re.compile(r"(?:trailing stop|trail(?:ing)?)[^.\n]{0,30}?" + _NUM + r"\s*(?:x|×|times)?\s*atr|"
                                    + _NUM + r"\s*(?:x|×|times)?\s*atr\s*(?:\(\d+\)\s*)?trail|chandelier", re.I),
    "atr_stop": re.compile(r"stop(?:[- ]?loss)?[^.\n]{0,20}?" + _NUM + r"\s*(?:x|×|times)?\s*atr", re.I),
    "time_stop": re.compile(r"(?:exit|close|sell|out)[^.\n]{0,40}?after\s+(\d{1,3})\s*(bars?|days?|candles?|hours?|minutes?)|"
                            r"max(?:imum)?\s*hold(?:ing)?(?:\s*(?:period|time))?\s*(?:of|is|=|:)?\s*(\d{1,3})\s*(bars?|days?|candles?)",
                            re.I),
    "fixed_stop_pct": re.compile(r"stop[- ]?loss\s*(?:of|at|is|=|:)?\s*" + _NUM + r"\s*%", re.I),
    "take_profit_pct": re.compile(r"(?:take[- ]?profit|profit target|target)\s*(?:of|at|is|=|:)?\s*" + _NUM + r"\s*%", re.I),
    "orb": re.compile(r"open(?:ing)?[- ]range(?:[- ]breakout)?|\borb\b", re.I),
    "orb_minutes": re.compile(r"(?:first|initial|opening)\s+(\d{1,3})\s*-?\s*(?:min(?:ute)?s?|m)\b|"
                              r"\b(\d{1,3})\s*-?\s*(?:min(?:ute)?s?|m)\s+(?:open(?:ing)? range|orb|range)|"
                              r"\borb\s*\(?\s*(\d{1,3})\s*(?:min(?:ute)?s?|m)\b", re.I),
    "rth": re.compile(r"\brth\b|regular trading hours|(?:us|nyse|stock|cash|market) open\b|opening bell", re.I),
    "session_close": re.compile(r"(?:close|exit|flat|out)[^.\n]{0,30}?(?:by|at|before)\s+(?:the\s+)?"
                                r"(?:end of (?:the )?day|eod|market close|session close|close of (?:the )?session|close)", re.I),
    "clock": re.compile(r"\b(\d{1,2}):(\d{2})\s*(am|pm)?\s*(et|est|edt|ny|eastern|ct|cst|cdt|central|pt|pst|pdt|utc|gmt)?\b", re.I),
}


def _snip(text, m, pad=40):
    a, b = max(0, m.start() - pad), min(len(text), m.end() + pad)
    return text[a:b].replace("\n", " ")[:200]


def extract_rules(text):
    """Candidate v2 rules found in free text. Returns list of dicts: rule, snippet, missing, confidence."""
    text = text or ""
    out = []
    for m in PATTERNS["ma_cross_down"].finditer(text):
        a, kind, b = int(m.group(1)), m.group(2).lower(), int(m.group(3))
        fast, slow = sorted((a, b))
        out.append({"rule": {"type": "ma_cross_down", "fast": fast, "slow": slow,
                             "kind": "ema" if kind == "ema" else "sma"},
                    "snippet": _snip(text, m), "missing": [], "confidence": "explicit"})
    if not any(o["rule"]["type"] == "ma_cross_down" for o in out):
        for m in PATTERNS["death_cross"].finditer(text):
            out.append({"rule": {"type": "ma_cross_down", "fast": 50, "slow": 200, "kind": "sma"},
                        "snippet": _snip(text, m), "missing": [], "confidence": "convention (death cross = 50/200 SMA)"})
            break
    for m in PATTERNS["atr_trailing_stop"].finditer(text):
        v = m.group(1) or m.group(2)
        rule = {"type": "atr_trailing_stop", "n": 14}
        if v:
            rule["mult"] = float(v)
        out.append({"rule": rule, "snippet": _snip(text, m), "missing": [] if v else ["mult"],
                    "confidence": "explicit" if v else "type only"})
    if not any(o["rule"]["type"] == "atr_trailing_stop" for o in out):
        for m in PATTERNS["atr_stop"].finditer(text):
            out.append({"rule": {"type": "atr_stop", "n": 14, "mult": float(m.group(1))},
                        "snippet": _snip(text, m), "missing": [], "confidence": "explicit"})
    for m in PATTERNS["time_stop"].finditer(text):
        n = m.group(1) or m.group(3)
        unit = (m.group(2) or m.group(4) or "").lower()
        out.append({"rule": {"type": "time_stop", "bars": int(n)}, "snippet": _snip(text, m), "missing": [],
                    "confidence": "explicit", "unit_in_text": unit})
    for key in ("fixed_stop_pct", "take_profit_pct"):
        for m in PATTERNS[key].finditer(text):
            out.append({"rule": {"type": key, "pct": float(m.group(1))}, "snippet": _snip(text, m), "missing": [],
                        "confidence": "explicit"})
    if PATTERNS["orb"].search(text):
        m0 = PATTERNS["orb"].search(text)
        mm = PATTERNS["orb_minutes"].search(text)
        rule = {"type": "orb_breakout", "side": "long"}
        missing = []
        if mm:
            rule["range_minutes"] = int(mm.group(1) or mm.group(2) or mm.group(3))
        else:
            missing.append("range_minutes")
        sess = None
        for mc in PATTERNS["clock"].finditer(text):
            hh, mi, ap, tzw = int(mc.group(1)), int(mc.group(2)), (mc.group(3) or "").lower(), (mc.group(4) or "").lower()
            if ap == "pm" and hh < 12:
                hh += 12
            if hh > 23 or mi > 59:
                continue
            sess = {"open": f"{hh:02d}:{mi:02d}", "tz": TZ_WORDS.get(tzw)}
            break
        if sess is None and PATTERNS["rth"].search(text):
            sess = {"open": "09:30", "tz": "America/New_York", "assumed": "US regular trading hours named, no clock time"}
        if sess is None:
            missing.append("session")
        elif sess["tz"] is None:
            missing.append("session.tz")
        conf = "partial" if missing else ("assumed session" if sess and sess.get("assumed") else "explicit")
        out.append({"rule": rule, "snippet": _snip(text, m0), "missing": missing,
                    "confidence": conf, "session_hint": sess})
    for m in PATTERNS["session_close"].finditer(text):
        out.append({"rule": {"type": "session_close", "bars_before": 1}, "snippet": _snip(text, m), "missing": [],
                    "confidence": "explicit"})
        break
    return out
