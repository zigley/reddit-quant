"""Forward (shadow) tracker. Pure computation: no orders, no broker, no paper account.

For every frozen spec that went through dev evaluation, take the config the pre-registered selection rule
already picked (highest train Sharpe, stored in the ledger's dev_evaluation row) and run it on daily bars
that arrived AFTER both the spec's freeze date and the market's data end. Results are appended to a
separate append-only table in ledger/forward.sqlite. The main ledger is opened read-only.

Rules
  * Forward results are informational. They are not a gate and must never be used to pick configs.
  * Indicators need history, so the last WARMUP_BARS stored bars before the forward start warm them up.
    No order is submitted and no equity or metric is computed before the forward start. The run starts flat.
  * Fresh bars come from yfinance into data/forward/<as_of>/<market>/ with their own sha256 manifest.
    data/prices/ and its manifests are never written.
  * Adjusted series can be re-based by new dividends. The stored history is scaled by the ratio of the
    fresh close to the stored close on the market's data-end date before splicing. The ratio is recorded.
  * A bar dated on or after the run date (UTC) is dropped because it may not be complete.
"""
import json
import sqlite3
import subprocess
import time
from pathlib import Path

import numpy as np
import pandas as pd

from . import data as datamod
from . import fastengine, metrics, specs
from .config import ROOT, canonical_json, load_config, resolve_market, sha256_file, sha256_text

DB = ROOT / "ledger" / "forward.sqlite"
FWD_DIR = ROOT / "data" / "forward"
WARMUP_BARS = 400
ENGINE = "fastengine (matches Backtrader engine on 105/105 cross-check runs)"
SCHEMA = """
CREATE TABLE IF NOT EXISTS forward_runs(
  run_id INTEGER PRIMARY KEY AUTOINCREMENT, as_of TEXT, spec_hash TEXT, family_id TEXT, cycle INTEGER,
  market TEXT, template TEXT, params_json TEXT, frozen_at TEXT, forward_start TEXT, last_bar TEXT, n_bars INTEGER,
  metrics_json TEXT, benchmark_json TEXT, data_manifest_hash TEXT, splice_json TEXT, engine TEXT, git_head TEXT,
  label TEXT, created_at TEXT);
"""
LABEL = "shadow forward test, informational only, not a gate, not for selection, no orders"


def connect(path=None):
    p = Path(path) if path else DB
    p.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(p)
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)
    for op in ("UPDATE", "DELETE"):
        con.execute(f"CREATE TRIGGER IF NOT EXISTS forward_runs_no_{op.lower()} BEFORE {op} ON forward_runs "
                    f"BEGIN SELECT RAISE(ABORT, 'forward_runs is append-only'); END;")
    con.commit()
    return con


def main_ledger_ro():
    con = sqlite3.connect(f"file:{ROOT / 'ledger' / 'ledger.sqlite'}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    return con


def tracked_specs(lcon):
    """Every dev-evaluated family spec with its already-selected params, plus frozen candidate specs."""
    out = []
    rows = lcon.execute("SELECT e.cycle, e.family_id, e.spec_hash, e.params_json, s.path, s.frozen_at, s.kind "
                        "FROM evaluations e JOIN specs s ON s.spec_hash = e.spec_hash "
                        "WHERE e.kind='dev_evaluation' ORDER BY e.eval_id").fetchall()
    for r in rows:
        sp = specs.load_verified_spec(ROOT / r["path"])
        out.append({"cycle": r["cycle"], "family_id": r["family_id"], "spec_hash": r["spec_hash"],
                    "params": json.loads(r["params_json"]), "template": sp["template"],
                    "market": sp.get("market_id", "us_etf"), "frozen_at": r["frozen_at"], "kind": "family"})
    for r in lcon.execute("SELECT spec_hash, family_id, path, frozen_at FROM specs WHERE kind='candidate'"):
        sp = specs.load_verified_spec(ROOT / r["path"])
        out.append({"cycle": sp.get("cycle"), "family_id": r["family_id"] + " (candidate)", "spec_hash": r["spec_hash"],
                    "params": sp["selected_params"], "template": sp["template"], "market": sp.get("market_id", "us_etf"),
                    "frozen_at": r["frozen_at"], "kind": "candidate"})
    return out


def fetch_forward(cm, as_of, lookback_days=25):
    import yfinance as yf
    end_stored = pd.Timestamp(cm["data"]["end"])
    start = (end_stored - pd.Timedelta(days=lookback_days)).strftime("%Y-%m-%d")
    outdir = FWD_DIR / as_of / cm["market_id"]
    outdir.mkdir(parents=True, exist_ok=True)
    files, frames = {}, {}
    for sym in cm["universe"]:
        df = yf.download(sym, start=start, end=as_of, auto_adjust=True, progress=False)
        if isinstance(df.columns, pd.MultiIndex):
            df.columns = df.columns.get_level_values(0)
        if df is None or df.empty:
            raise SystemExit(f"yfinance returned no forward rows for {sym}")
        df = df[["Open", "High", "Low", "Close", "Volume"]].dropna()
        df.index = pd.to_datetime(df.index).tz_localize(None)
        df.index.name = "Date"
        df = df[df.index < pd.Timestamp(as_of)]         # drop a possibly incomplete bar for the run date
        p = outdir / f"{sym}.csv"
        df.to_csv(p, float_format="%.6f")
        frames[sym] = pd.read_csv(p, index_col=0, parse_dates=True)
        files[sym] = {"path": str(p.relative_to(ROOT)), "sha256": sha256_file(p), "rows": len(df),
                      "first": str(df.index.min().date()), "last": str(df.index.max().date())}
    import yfinance
    man = {"source": "yfinance", "yfinance_version": yfinance.__version__, "retrieved_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
           "as_of": as_of, "market_id": cm["market_id"], "files": files}
    man["manifest_hash"] = sha256_text(canonical_json({k: v["sha256"] for k, v in files.items()}))
    (outdir / "manifest.json").write_text(json.dumps(man, indent=2))
    return frames, man


def splice(cm, fresh):
    """Stored history (last WARMUP_BARS bars up to the data end) re-based to the fresh series, then fresh bars."""
    stored = datamod.load_prices(cm, end=cm["data"]["end"])
    end_stored = pd.Timestamp(cm["data"]["end"])
    out, info = {}, {}
    for sym, hist in stored.items():
        f = fresh[sym]
        hist = hist.iloc[-WARMUP_BARS:]
        anchor = hist.index[-1]
        if anchor not in f.index:
            raise SystemExit(f"{sym}: fresh download lacks the anchor date {anchor.date()}")
        ratio = float(f.loc[anchor, "Close"] / hist.loc[anchor, "Close"])
        common = hist.index.intersection(f.index)
        overlap = (f.loc[common, "Close"] / (hist.loc[common, "Close"] * ratio) - 1).abs()
        h = hist.copy()
        for k in ("Open", "High", "Low", "Close"):
            h[k] = h[k] * ratio
        new = f[f.index > end_stored]
        out[sym] = pd.concat([h, new])
        info[sym] = {"rebase_ratio": ratio, "overlap_days": int(len(common)),
                     "overlap_max_rel_diff_after_rebase": float(overlap.max()) if len(overlap) else None,
                     "new_bars": int(len(new))}
    idx = None
    for df in out.values():
        idx = df.index if idx is None else idx.intersection(df.index)
    out = {s: df.loc[idx] for s, df in out.items()}
    return out, info


def git_head():
    r = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True)
    return r.stdout.strip()


def evaluate(cm, prices, spec, forward_start):
    r = fastengine.run_backtest_fast(cm, prices, spec["template"], spec["params"], trade_start=forward_start)
    td = cm.get("metrics", {}).get("trading_days", 252)
    eq = r["equity"]
    rets = eq.pct_change().dropna()
    n = len(eq)
    buys = sum(1 for o in r["orders"] if o["side"] == "buy")
    sells = sum(1 for o in r["orders"] if o["side"] == "sell")
    m = {"n_bars": n, "total_return": float(eq.iloc[-1] / eq.iloc[0] - 1) if n else 0.0,
         "max_dd": metrics.max_drawdown(rets)[0] if len(rets) else 0.0,
         "sharpe_annualised": metrics.sharpe(rets, td) if len(rets) >= 20 else None,
         "closed_trades": len(r["trades"]), "open_positions_at_end": buys - sells,
         "trade_pnls": [t["pnl"] for t in r["trades"]], "n_rejected": r["n_rejected"],
         "note": "Sharpe is left empty below 20 daily returns" if len(rets) < 20 else ""}
    bench = cm.get("primary_benchmark", "SPY")
    b = metrics.passive_returns(prices, bench, eq.index[0], eq.index[-1]) if n else pd.Series(dtype=float)
    bm = {"benchmark": bench, "total_return": float((1 + b.iloc[1:]).prod() - 1) if len(b) > 1 else 0.0}
    return m, bm, eq


def run(as_of=None, markets=None, log=print, db=None):
    cfg = load_config()
    as_of = as_of or pd.Timestamp.now(tz="UTC").strftime("%Y-%m-%d")
    lcon = main_ledger_ro()
    todo = tracked_specs(lcon)
    if markets:
        todo = [s for s in todo if s["market"] in markets]
    fcon = connect(db)
    head = git_head()
    by_market = {}
    for s in todo:
        by_market.setdefault(s["market"], []).append(s)
    results = []
    for mk, items in by_market.items():
        cm = resolve_market(cfg, None if mk == "us_etf" else mk)
        if cm.get("timeframe", "1d") != "1d":
            results += run_intraday(cm, items, as_of, fcon, head, log)
            continue
        fresh, man = fetch_forward(cm, as_of)
        prices, info = splice(cm, fresh)
        end_stored = pd.Timestamp(cm["data"]["end"])
        for s in items:
            frozen_day = pd.Timestamp(s["frozen_at"][:10])
            start_after = max(end_stored, frozen_day)
            later = prices[next(iter(prices))].index
            later = later[later > start_after]
            if len(later) == 0:
                log(f"{s['family_id']}: no bars after {start_after.date()} yet")
                continue
            fstart = later[0]
            m, bm, eq = evaluate(cm, prices, s, fstart)
            fcon.execute("INSERT INTO forward_runs(as_of,spec_hash,family_id,cycle,market,template,params_json,frozen_at,"
                         "forward_start,last_bar,n_bars,metrics_json,benchmark_json,data_manifest_hash,splice_json,engine,"
                         "git_head,label,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                         (as_of, s["spec_hash"], s["family_id"], s["cycle"], mk, s["template"],
                          json.dumps(s["params"], sort_keys=True), s["frozen_at"], str(fstart.date()),
                          str(eq.index[-1].date()), m["n_bars"], json.dumps(m), json.dumps(bm), man["manifest_hash"],
                          json.dumps(info), ENGINE, head, LABEL, time.strftime("%Y-%m-%dT%H:%M:%S%z")))
            fcon.commit()
            results.append({**s, "forward_start": str(fstart.date()), "last_bar": str(eq.index[-1].date()), **m,
                            "bench_return": bm["total_return"], "benchmark": bm["benchmark"]})
    return results


def run_intraday(cm, items, as_of, fcon, head, log=print):
    """Intraday specs (crypto_intraday). Fresh bars come from the Binance public monthly archive, sha256 checked,
    into the same verified cache. A month is only published after it ends, so the newest bars lag by up to a
    month. The run starts flat at the first bar that opens after both the market data end and the freeze day."""
    from . import intraday, intraday_research as IR, rulesim
    iv = cm["timeframe"]
    end_stored = pd.Timestamp(cm["data"]["end"], tz="UTC") + pd.Timedelta(days=1)
    as_of_ts = pd.Timestamp(as_of, tz="UTC")
    start_ym = str(pd.Period(cm["data"]["end"][:7], "M"))
    end_ym = str((pd.Period(as_of[:7], "M") - 1))
    for sym in cm["universe"]:
        try:
            intraday.fetch_range(sym, iv, start_ym, end_ym, log=log)
        except Exception as e:
            log(f"{sym}: forward fetch failed ({type(e).__name__}), using cached bars only")
    out = []
    for s in items:
        frozen_next_day = pd.Timestamp(s["frozen_at"][:10], tz="UTC") + pd.Timedelta(days=1)
        start_after = max(end_stored, frozen_next_day)
        warm = start_after - pd.Timedelta(days=3)
        raw = {}
        for sym in cm["universe"]:
            try:
                df = intraday.load(sym, iv, start=warm.tz_localize(None), end=None, as_of=as_of_ts)
            except ValueError:          # no cached month overlaps the forward window yet
                df = pd.DataFrame(columns=["Open", "High", "Low", "Close", "Volume"],
                                  index=pd.DatetimeIndex([], tz="UTC"))
            raw[sym] = df[["Open", "High", "Low", "Close", "Volume"]]
        idx = None
        for df in raw.values():
            idx = df.index if idx is None else idx.intersection(df.index)
        later = idx[idx >= start_after]
        if len(later) == 0:
            log(f"{s['family_id']}: no {iv} bars on or after {start_after.date()} yet (archive month not published)")
            out.append({**s, "forward_start": str(start_after.date()), "last_bar": "none yet", "n_bars": 0,
                        "total_return": 0.0, "max_dd": 0.0, "closed_trades": 0, "open_positions_at_end": 0,
                        "bench_return": 0.0, "benchmark": cm.get("primary_benchmark"), "pending": True})
            continue
        rules = IR.rule_set(s["params"])
        per = float(cm["initial_capital"]) / len(raw)
        eq, trades = None, []
        for sym, df in raw.items():
            r = rulesim.simulate(df.loc[idx], rules, cm["costs"]["commission_perc"], cm["costs"]["slippage_perc"],
                                 initial_capital=per, trade_start=later[0], symbol=sym)
            eq = r["equity"] if eq is None else eq + r["equity"]
            trades += r["trades"]
        rets = eq.resample("1D").last().pct_change().dropna()
        m = {"n_bars": int(len(eq)), "total_return": float(eq.iloc[-1] / eq.iloc[0] - 1),
             "max_dd": metrics.max_drawdown(rets)[0] if len(rets) else 0.0,
             "sharpe_annualised": metrics.sharpe(rets, 365) if len(rets) >= 20 else None,
             "closed_trades": len(trades), "open_positions_at_end": 0, "trade_pnls": [t["pnl"] for t in trades]}
        b = raw[cm["primary_benchmark"]]["Close"].loc[later]
        bm = {"benchmark": cm["primary_benchmark"], "total_return": float(b.iloc[-1] / b.iloc[0] - 1)}
        fcon.execute("INSERT INTO forward_runs(as_of,spec_hash,family_id,cycle,market,template,params_json,frozen_at,"
                     "forward_start,last_bar,n_bars,metrics_json,benchmark_json,data_manifest_hash,splice_json,engine,"
                     "git_head,label,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                     (as_of, s["spec_hash"], s["family_id"], s["cycle"], cm["market_id"], s["template"],
                      json.dumps(s["params"], sort_keys=True), s["frozen_at"], str(later[0]), str(eq.index[-1]),
                      m["n_bars"], json.dumps(m), json.dumps(bm), IR.manifest_info(cm)["manifest_hash"], "{}",
                      json.dumps(IR.engine_info()), head, LABEL, time.strftime("%Y-%m-%dT%H:%M:%S%z")))
        fcon.commit()
        out.append({**s, "forward_start": str(later[0]), "last_bar": str(eq.index[-1]), **m,
                    "bench_return": bm["total_return"], "benchmark": bm["benchmark"]})
    return out


def report(results, as_of):
    lines = [f"# Forward (shadow) tracker, as of {as_of}", "",
             "Pure computation on bars that arrived after each spec's freeze date and the market's data end. "
             "No orders. Informational only. Not a gate and not for picking configs. Each spec starts flat.", "",
             "| Family | Cycle | Params | Forward start | Last bar | Bars | Return | Max DD | Closed trades | Open at end | Benchmark return |",
             "|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in results:
        p = ", ".join(f"{k}={v}" for k, v in sorted(r["params"].items()))
        if r.get("pending"):
            lines.append(f"| {r['family_id']} | {r['cycle']} | {p} | {r['forward_start']} | none yet | 0 | n/a | n/a | 0 | 0 | "
                         f"{r['benchmark']} n/a |")
            continue
        lines.append(f"| {r['family_id']} | {r['cycle']} | {p} | {r['forward_start']} | {r['last_bar']} | {r['n_bars']} | "
                     f"{r['total_return']:.2%} | {r['max_dd']:.2%} | {r['closed_trades']} | {r['open_positions_at_end']} | "
                     f"{r['benchmark']} {r['bench_return']:.2%} |")
    lines += ["", "Sharpe is not shown. Under 20 daily returns it says nothing. "
              "A crypto spec needs about 180 forward bars before its forward record means much."]
    return "\n".join(lines) + "\n"
