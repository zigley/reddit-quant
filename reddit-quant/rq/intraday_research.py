"""Intraday research adapter (cycle 5 onward). Research only: no broker, no orders, no paper account.

Puts rules-v2 rule sets (rq/rules.py) on point-in-time intraday bars (rq/intraday.py, Binance public archive,
sha256 verified) and simulates them with rq/rulesim.py, the engine of record for intraday trials. A separate
Backtrader implementation (rq/orb_bt.py) cross-checks a seeded sample of configs and every gate-passing config.

Portfolio construction (pre-registered in config.yaml, cycle5 block)
  * Each symbol trades its own sleeve: initial capital / number of symbols. Sleeves never borrow from each other.
  * A position is SLEEVE_FRACTION of the sleeve's equity at the signal close. With two symbols and 0.5 that is
    about 25% of total equity, the max_position_concentration limit. Gross exposure stays at or below 1.0.
  * Portfolio equity on each bar is the sum of the sleeve equities on one common bar index (bars both symbols
    have; a bar missing for either symbol is dropped and counted in the data note).

Metrics
  * Strategy equity is sampled at the last 5m bar of each UTC calendar day. Returns, Sharpe, drawdown, DSR,
    bootstrap and PBO all use these daily returns with 365 periods per year, the same as the daily crypto market,
    so the D1-D10 gates read the same kind of number. The strategy is flat outside the New York session, so no
    overnight risk is hidden by the daily sampling.
  * Trades keep full UTC timestamps in the artifacts. For segment filtering their exit date is the UTC date.
"""
import json
import sqlite3
import time
from itertools import product
from multiprocessing import Pool
from pathlib import Path

import numpy as np
import pandas as pd

from . import intraday, ledger, metrics, orb_bt, overfit, rules as R, rulesim, specs
from .config import ROOT, canonical_json, gates_hash, primary_benchmark, sha256_text, trading_days

TEMPLATE = "orb_ny_long_atr_trail"
GRID = {"range_minutes": [5, 15, 30, 45, 60], "atr_mult": [1.5, 2.0, 2.5, 3.0, 3.5]}
DEFAULT = {"range_minutes": 30, "atr_mult": 2.5}
SESSION = {"tz": "America/New_York", "open": "09:30", "close": "16:00", "days": [0, 1, 2, 3, 4]}
ATR_N = 14
SLEEVE_FRACTION = 0.5
RULES_TEXT = ("New York session long opening-range breakout on 5m bars. Session 09:30 to 16:00 America/New_York, "
              "Monday to Friday, DST handled by IANA tz. The opening range is the high of the session bars that open "
              "in the first range_minutes. Enter long at the next 5m open when a bar closes above that high, at most "
              "once per session, only while at least 2 session bars remain. Exit at the next open when a close is "
              "below an ATR(14) trailing stop (starts at entry price - atr_mult x ATR at the signal bar, then ratchets "
              "up to close - atr_mult x ATR after each close that does not breach it), or on the second-to-last "
              "session bar so the exit fills by the last session bar open (flat every night).")
ENGINE_NAME = "rulesim"
ENGINE_VERSION = "1.0.0"
CROSSCHECK_SAMPLE = 3
TOL_EQUITY_REL = 1e-9
TOL_TRADE_PNL = 1e-6


class EngineDivergence(SystemExit):
    pass


def engine_info():
    """Engine identity: rulesim.py and rules.py, plus the source of the portfolio wrapper (rule_set, simulate).
    Evaluation and reporting code is not part of the engine hash."""
    import hashlib
    import inspect
    h = hashlib.sha256()
    for f in ("rulesim.py", "rules.py"):
        h.update((Path(__file__).parent / f).read_bytes())
    for fn in (rule_set, simulate):
        h.update(inspect.getsource(fn).encode())
    return {"name": ENGINE_NAME, "version": ENGINE_VERSION, "grammar": R.GRAMMAR_VERSION,
            "source_sha256": h.hexdigest(),
            "covers": ["rq/rulesim.py", "rq/rules.py", "intraday_research.rule_set", "intraday_research.simulate"]}


def engine_record():
    import backtrader as bt
    import hashlib
    return {"of_record": engine_info(),
            "cross_check_reference": {"name": "backtrader-orb", "version": bt.__version__,
                                      "source_sha256": hashlib.sha256((Path(__file__).parent / "orb_bt.py").read_bytes()).hexdigest()}}


def grid_configs():
    return [{"range_minutes": r, "atr_mult": m} for r, m in product(GRID["range_minutes"], GRID["atr_mult"])]


def rule_set(params):
    return R.validate({
        "timeframe": "5m", "session": SESSION, "entry_logic": "all",
        "entry": [{"type": "orb_breakout", "range_minutes": int(params["range_minutes"]), "side": "long",
                   "max_entries_per_session": 1}],
        "exit": [{"type": "atr_trailing_stop", "n": ATR_N, "mult": float(params["atr_mult"])},
                 {"type": "session_close", "bars_before": 1}],
        "sizing": {"fraction": SLEEVE_FRACTION}})


def ptag(params):
    return "_".join(f"{k}-{v}" for k, v in sorted(params.items()))


def dev_end(cm):
    return cm["splits"]["validation"][1]


def _end_ts(day):
    return pd.Timestamp(day, tz="UTC") + pd.Timedelta(hours=23, minutes=59, seconds=59)


# ----------------------------------------------------------------------------- data
def manifest_info(cm):
    """sha256 of the per-file Binance checksums used by this market, plus a verify of every cached zip."""
    m = json.loads(intraday.MANIFEST.read_text())
    iv = cm["timeframe"]
    a, b = pd.Period(cm["data"]["start"][:7], "M"), pd.Period(cm["data"]["end"][:7], "M")
    files = {}
    for sym in cm["universe"]:
        bad = intraday.verify_cache(sym, iv)
        if bad:
            raise SystemExit(f"cached zips changed since manifest: {bad[:5]}")
        for k, rec in m["files"].items():
            s, v, ym = k.split("/")
            if s == sym and v == iv and a <= pd.Period(ym, "M") <= b and not rec.get("missing"):
                files[k] = rec["sha256"]
    return {"manifest_hash": sha256_text(canonical_json(files)), "n_files": len(files),
            "source": "data.binance.vision spot monthly klines (sha256 checked against Binance CHECKSUM files)"}


def load_bars(cm, end=None):
    """Aligned bars for the universe from data.start to the end day (inclusive, UTC). Dev runs pass the
    validation end, so the locked final window is never read."""
    iv = cm["timeframe"]
    end = end or cm["data"]["end"]
    et = _end_ts(end)
    raw = {}
    for sym in cm["universe"]:
        df = intraday.load(sym, iv, start=cm["data"]["start"], end=et.tz_localize(None))
        if df.index.duplicated().any():
            raise SystemExit(f"{sym}: duplicate bar stamps")
        if len(df) and df.index.max() > et:
            raise SystemExit(f"{sym}: bars past {end}")
        raw[sym] = df[["Open", "High", "Low", "Close", "Volume"]]
    idx = None
    for df in raw.values():
        idx = df.index if idx is None else idx.intersection(df.index)
    out = {s: df.loc[idx] for s, df in raw.items()}
    note = {s: int(len(df) - len(idx)) for s, df in raw.items()}
    return out, {"common_bars": int(len(idx)), "dropped_unaligned_bars": note,
                 "first": str(idx.min()), "last": str(idx.max())}


def daily_closes(bars):
    """Daily close per symbol (last 5m close of each UTC day), tz-naive index. Used for passive benchmarks."""
    return {s: pd.DataFrame({"Close": df["Close"].resample("1D").last().dropna()}).tz_localize(None)
            for s, df in bars.items()}


# ----------------------------------------------------------------------------- simulation
def simulate(cm, bars, params, cost_mult=1.0, delay_bars=0, keep_intraday=False):
    rules = rule_set(params)
    comm = cm["costs"]["commission_perc"] * cost_mult
    slip = cm["costs"]["slippage_perc"] * cost_mult
    per = float(cm["initial_capital"]) / len(bars)
    eq = gross_val = None
    trades, orders = [], []
    for sym, df in bars.items():
        r = rulesim.simulate(df, rules, comm, slip, initial_capital=per, delay_bars=delay_bars, symbol=sym)
        e = r["equity"]
        g = r["gross"] * e
        eq = e if eq is None else eq + e
        gross_val = g if gross_val is None else gross_val + g
        trades += r["trades"]
        orders += r["orders"]
    trades.sort(key=lambda t: (t["exit_date"], t["data"]))
    eq_d = eq.resample("1D").last().dropna().tz_localize(None)
    gross_d = (gross_val / eq).resample("1D").mean().dropna().tz_localize(None)
    tr_m = [{**t, "exit_ts": t["exit_date"], "entry_ts": t["entry_date"],
             "exit_date": t["exit_date"][:10], "entry_date": t["entry_date"][:10]} for t in trades]
    od_m = [{**o, "date": o["date"][:10]} for o in orders]
    out = {"equity": eq_d, "gross": gross_d, "trades": tr_m, "orders": od_m, "n_rejected": 0}
    if keep_intraday:
        out["equity_intraday"] = eq
    return out


def segment_block(cm, r):
    td = trading_days(cm)
    out = {"engine": engine_info()}
    for name in ("train", "validation"):
        a, b = cm["splits"][name]
        out[name] = metrics.segment_metrics(r["equity"], r["trades"], r["orders"], r["gross"], a, b, td=td)
    out["dev"] = metrics.segment_metrics(r["equity"], r["trades"], r["orders"], r["gross"],
                                         cm["splits"]["train"][0], dev_end(cm), td=td)
    for k in ("train", "validation", "dev"):
        if "trades" in out[k]:
            a, b = (cm["splits"][k] if k != "dev" else (cm["splits"]["train"][0], dev_end(cm)))
            rets = [t["ret"] for t in r["trades"] if a <= t["exit_date"] <= b]
            out[k]["expectancy_ret"] = float(np.mean(rets)) if rets else 0.0
    return out


_BARS = {}


def _worker_init(cm):
    _BARS["dev"], _ = load_bars(cm, end=dev_end(cm))


def _trial(args):
    cm, params, art_dir, cost_mult, delay, tag = args
    t0 = time.time()
    bars = _BARS["dev"]
    r = simulate(cm, bars, params, cost_mult, delay)
    out = segment_block(cm, r)
    Path(art_dir).mkdir(parents=True, exist_ok=True)
    path = Path(art_dir) / f"{tag}.csv"
    pd.DataFrame({"equity": r["equity"], "gross": r["gross"]}).to_csv(path)
    with open(Path(art_dir) / f"{tag}_trades.json", "w") as f:
        json.dump(r["trades"], f)
    return params, out, str(path), time.time() - t0


def run_trials(cm, con, cycle, spec, procs=4):
    fam = spec["family_id"]
    grid = grid_configs()
    if ledger.trial_count(con, fam) > 0:
        raise SystemExit(f"trials already exist for {fam}")
    if len(grid) > cm["research_budget"]["max_trials_per_family"]:
        raise SystemExit("grid exceeds trial budget")
    art = ROOT / "artifacts" / f"cycle{cycle:03d}" / fam / "trials"
    jobs = [(cm, p, str(art), 1.0, 0, ptag(p)) for p in grid]
    load_bars(cm, end=dev_end(cm))   # fail fast here, not inside pool workers
    with Pool(procs, initializer=_worker_init, initargs=(cm,)) as pool:
        for params, out, path, wall in pool.imap_unordered(_trial, jobs):
            ledger.add_trial(con, cycle, fam, spec["spec_hash"], params, "dev", out,
                             str(Path(path).relative_to(ROOT)), wall)
    return len(grid)


def load_trials(con, cycle, fam, spec_hash):
    rows = con.execute("SELECT * FROM trials WHERE cycle=? AND family_id=? AND spec_hash=? AND segment='dev'",
                       (cycle, fam, spec_hash)).fetchall()
    return [{"params": json.loads(r["params_json"]), "metrics": json.loads(r["metrics_json"]),
             "path": r["artifact_path"]} for r in rows]


def dev_returns(path):
    df = pd.read_csv(ROOT / path, index_col=0, parse_dates=True)
    return df["equity"].pct_change().dropna()


# ----------------------------------------------------------------------------- cross-check
def compare(a, b):
    """a = Backtrader reference (one symbol), b = rulesim (one symbol)."""
    ka = [(t["entry_date"], t["exit_date"], t["bars"]) for t in a["trades"]]
    kb = [(t["entry_date"], t["exit_date"], t["bars"]) for t in b["trades"]]
    pnl = float(max((abs(x["pnl"] - y["pnl"]) for x, y in zip(a["trades"], b["trades"])), default=0.0))
    ea = a["equity"]
    eb = b["equity"].reindex(ea.index)
    rel = float(np.nanmax(np.abs(ea.values / eb.values - 1))) if len(ea) else 0.0
    return {"trades_bt": len(ka), "trades_rulesim": len(kb), "same_trade_list": ka == kb,
            "max_trade_pnl_abs_diff": pnl, "equity_bars_compared": int(len(ea)), "max_equity_rel_diff": rel,
            "match": bool(ka == kb and pnl <= TOL_TRADE_PNL and rel <= TOL_EQUITY_REL and not eb.isna().any())}


def crosscheck(cm, con, cycle, spec, params_list, variants, bars, reason):
    rows = []
    per = float(cm["initial_capital"]) / len(bars)
    for p in params_list:
        rules = rule_set(p)
        for name, cmult, dl in variants:
            comm = cm["costs"]["commission_perc"] * cmult
            slip = cm["costs"]["slippage_perc"] * cmult
            for sym, df in bars.items():
                t0 = time.time()
                a = orb_bt.run(df, p, comm, slip, per, SESSION, delay_bars=dl, frac=SLEEVE_FRACTION, atr_n=ATR_N,
                               symbol=sym)
                t1 = time.time()
                b = rulesim.simulate(df, rules, comm, slip, initial_capital=per, delay_bars=dl, symbol=sym)
                c = compare(a, b)
                c.update({"params": p, "variant": name, "symbol": sym, "bt_s": t1 - t0, "rulesim_s": time.time() - t1})
                rows.append(c)
    ok = all(r["match"] for r in rows)
    first = next(iter(bars.values())).index
    res = {"reason": reason, "engines": engine_record(), "all_match": ok, "n_runs": len(rows),
           "bars": {"first": str(first.min()), "last": str(first.max())},
           "tolerances": {"equity_rel": TOL_EQUITY_REL, "trade_pnl_abs": TOL_TRADE_PNL, "trade_list": "exact"},
           "max_equity_rel_diff": max(r["max_equity_rel_diff"] for r in rows),
           "max_trade_pnl_abs_diff": max(r["max_trade_pnl_abs_diff"] for r in rows),
           "trades_compared": sum(r["trades_bt"] for r in rows), "rows": rows}
    if con is not None:
        ledger.add_evaluation(con, cycle, spec["family_id"], spec["spec_hash"], "engine_crosscheck",
                              {"reason": reason, "configs": params_list}, res)
    if not ok:
        bad = [(r["params"], r["variant"], r["symbol"]) for r in rows if not r["match"]]
        raise EngineDivergence(f"ENGINE DIVERGENCE ({reason}): rulesim and Backtrader disagree on {bad}. Cycle stopped.")
    return res


def crosscheck_sample(spec_hash, k=CROSSCHECK_SAMPLE):
    import random
    grid = grid_configs()
    rng = random.Random(int(spec_hash[:16], 16))
    return [grid[i] for i in sorted(rng.sample(range(len(grid)), k))]


# ----------------------------------------------------------------------------- dev evaluation (same tests as research.evaluate_dev)
def evaluate_dev(cm, con, cycle, spec, trials, bars, pooled_trial_sharpes):
    from .research import select_best
    fam = spec["family_id"]
    sel = select_best(trials)
    params = sel["params"]
    ov = cm["overfitting"]
    td = trading_days(cm)
    a0, b0 = cm["splits"]["train"][0], dev_end(cm)
    art = ROOT / "artifacts" / f"cycle{cycle:03d}" / fam / "robustness"
    art.mkdir(parents=True, exist_ok=True)
    res = {"selected_params": params, "selected_trial_metrics": sel["metrics"], "engines": engine_record()}
    stress = {}
    for name, cmult, dl in [("cost_2x", 2.0, 0), ("cost_3x", 3.0, 0), ("delay_1", 1.0, ov["delay_bars"])]:
        r = simulate(cm, bars, params, cmult, dl)
        out = segment_block(cm, r)
        path = art / f"{ptag(params)}_{name}.csv"
        pd.DataFrame({"equity": r["equity"], "gross": r["gross"]}).to_csv(path)
        with open(art / f"{ptag(params)}_{name}_trades.json", "w") as f:
            json.dump(r["trades"], f)
        stress[name] = out
        ledger.add_evaluation(con, cycle, fam, spec["spec_hash"], name, params, out, str(path.relative_to(ROOT)))
    res["stress"] = stress
    r_dev = dev_returns(sel["path"]).loc[a0:b0]
    trial_sr = [metrics.sharpe(dev_returns(t["path"]).loc[a0:b0], 1) for t in trials]
    res["dsr"] = overfit.deflated_sharpe(r_dev.values, len(trials), trial_sr, td=td)
    pooled = list(pooled_trial_sharpes) + trial_sr
    res["dsr_conservative"] = overfit.deflated_sharpe(r_dev.values, len(pooled), pooled, td=td)
    res["dsr_conservative_note"] = ("pooled N counts every crypto daily dev trial ever run (cycles 2 to 4) plus "
                                    "these 25, each Sharpe on its own daily returns")
    lo, hi = overfit.stationary_bootstrap_sharpe_ci(r_dev.values, ov["bootstrap"]["mean_block_len"],
                                                   ov["bootstrap"]["n_resamples"], ov["bootstrap"]["seed"],
                                                   ov["bootstrap"]["ci"], td=td)
    res["bootstrap_ci"] = {"lo": lo, "hi": hi, "sharpe": metrics.sharpe(r_dev.values, td)}
    mat = pd.concat([dev_returns(t["path"]).loc[a0:b0].rename(ptag(t["params"])) for t in trials], axis=1).dropna()
    res["pbo"] = overfit.pbo_cscv(mat.values, ov["pbo_partitions"])
    nb = overfit.grid_neighbours(params, spec["grid"])
    by = {ptag(t["params"]): t for t in trials}
    nb_sh = [by[ptag(p)]["metrics"]["train"]["sharpe"] for p in nb if ptag(p) in by]
    res["neighbours"] = {"n": len(nb_sh), "train_sharpes": nb_sh, "median": float(np.median(nb_sh)) if nb_sh else 0.0,
                         "selected_train_sharpe": sel["metrics"]["train"]["sharpe"]}
    trades = json.load(open(ROOT / sel["path"].replace(".csv", "_trades.json")))
    dev_tr = [t for t in trades if a0 <= t["exit_date"] <= b0]
    res["top_trades"] = {"n_trades": len(dev_tr), "pnl": float(sum(t["pnl"] for t in dev_tr)),
                         "pnl_after_removing_top": overfit.pnl_after_removing_top(dev_tr, ov["top_trades_removed"]),
                         "k": ov["top_trades_removed"]}
    daily = daily_closes(bars)
    bench = primary_benchmark(cm)
    res["primary_benchmark"] = bench
    for seg_name in ("validation", "train"):
        a, b = cm["splits"][seg_name]
        res[f"bench_{seg_name}"] = {bench: metrics.passive_metrics(daily, bench, a, b, td=td),
                                    "EW": metrics.passive_metrics(daily, "EW", a, b, td=td)}
    d = by.get(ptag(spec["textbook_default_baseline"]))
    res["family_baseline"] = {"params": spec["textbook_default_baseline"],
                              "validation": d["metrics"]["validation"] if d else None,
                              "train": d["metrics"]["train"] if d else None}
    path = art / "dev_evaluation.json"
    path.write_text(json.dumps(res, indent=2, default=str))
    ledger.add_evaluation(con, cycle, fam, spec["spec_hash"], "dev_evaluation", params, res, str(path.relative_to(ROOT)))
    return res, sel


# ----------------------------------------------------------------------------- final test (once per candidate spec)
def final_test(cm, con, cycle, cand_spec, dev_bars):
    cand_spec = specs.load_verified_spec(ROOT / "specs" / f"{cand_spec['family_id']}_{cand_spec['version']}.yaml")
    h = cand_spec["spec_hash"]
    params = cand_spec["selected_params"]
    ov = cm["overfitting"]
    variants = [("base", 1.0, 0), ("cost_2x", 2.0, 0), ("cost_3x", 3.0, 0), ("delay_1", 1.0, ov["delay_bars"])]
    crosscheck(cm, con, cycle, cand_spec, [params], variants, dev_bars,
               "gate-passing config, dev bars, before final window")
    try:
        con.execute("INSERT INTO final_test_access(spec_hash,family_id,accessed_at,cycle,note) VALUES(?,?,?,?,?)",
                    (h, cand_spec["family_id"], ledger.now(), cycle, "final test accessed"))
        con.commit()
    except sqlite3.IntegrityError:
        raise SystemExit(f"Final test already accessed for spec {h[:12]}. Refusing to evaluate again.")
    bars, note = load_bars(cm)
    fa, fb = cm["splits"]["final_test"]
    td = trading_days(cm)
    bench = primary_benchmark(cm)
    art = ROOT / "artifacts" / f"cycle{cycle:03d}" / cand_spec["family_id"] / "final"
    art.mkdir(parents=True, exist_ok=True)
    out = {"params": params, "spec_hash": h, "primary_benchmark": bench, "engines": engine_record(), "bars": note}
    for name, cmult, dl in variants:
        r = simulate(cm, bars, params, cmult, dl)
        m = metrics.segment_metrics(r["equity"], r["trades"], r["orders"], r["gross"], fa, fb, td=td)
        rets = [t["ret"] for t in r["trades"] if fa <= t["exit_date"] <= fb]
        m["expectancy_ret"] = float(np.mean(rets)) if rets else 0.0
        out[name] = m
        pd.DataFrame({"equity": r["equity"], "gross": r["gross"]}).to_csv(art / f"{name}.csv")
        with open(art / f"{name}_trades.json", "w") as f:
            json.dump(r["trades"], f)
        if name == "base":
            rf = r["equity"].pct_change().dropna().loc[fa:fb]
            lo, hi = overfit.stationary_bootstrap_sharpe_ci(rf.values, ov["bootstrap"]["mean_block_len"],
                                                           ov["bootstrap"]["n_resamples"], ov["bootstrap"]["seed"],
                                                           ov["bootstrap"]["ci"], td=td)
            out["bootstrap_ci_info"] = {"lo": lo, "hi": hi, "note": "informational, not a gate"}
    fbars = {s: df.loc[pd.Timestamp(fa, tz="UTC"):] for s, df in bars.items()}
    out["final_window_crosscheck"] = {k: v for k, v in crosscheck(
        cm, con, cycle, cand_spec, [params], variants[:1], fbars, "gate-passing config, final window").items()
        if k != "rows"}
    daily = daily_closes(bars)
    out["bench"] = {bench: metrics.passive_metrics(daily, bench, fa, fb, td=td),
                    "EW": metrics.passive_metrics(daily, "EW", fa, fb, td=td)}
    path = art / "final_evaluation.json"
    path.write_text(json.dumps(out, indent=2, default=str))
    ledger.add_evaluation(con, cycle, cand_spec["family_id"], h, "final_test", params, out, str(path.relative_to(ROOT)))
    return out


def spec_content(cm, family_id, manifest, extra=None):
    content = {
        "kind": "family", "family_id": family_id, "version": "v1", "template": TEMPLATE, "rules": RULES_TEXT,
        "rule_set_template": rule_set(DEFAULT), "grid": GRID, "fixed_params": {"atr_n": ATR_N, "session": SESSION,
        "sleeve_fraction": SLEEVE_FRACTION, "max_entries_per_session": 1, "session_close_bars_before": 1},
        "textbook_default_baseline": DEFAULT, "n_configs": len(grid_configs()),
        "universe": cm["universe"], "timeframe": cm["timeframe"], "risk_limits": cm["risk_limits"],
        "costs": cm["costs"], "execution": cm["execution"], "splits": cm["splits"],
        "selection_rule": cm["selection_rule"], "market_id": cm["market_id"],
        "primary_benchmark": primary_benchmark(cm), "trading_days": trading_days(cm),
        "config_version": cm["config_version"], "gates_hash": gates_hash(cm),
        "data_manifest_hash": manifest["manifest_hash"], "engine_of_record": engine_info(),
        "labels": "retrospective, PROVISIONAL config",
    }
    if extra:
        content.update(extra)
    return content

