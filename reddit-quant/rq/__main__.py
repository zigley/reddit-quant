"""One-command entry points. Research only. Nothing here places, routes or simulates live orders.

  python -m rq test                     run the pytest suite
  python -m rq run-cycle --dry-run      preflight: config, gate hashes, manifests, spec hashes, ledger locks,
                                        final-window state, trial budgets. Never runs trials.
  python -m rq crosscheck               fast engine vs Backtrader on the fixed sample (dev bars only)
  python -m rq bench                    time a 25-config sweep: Backtrader path vs fast engine (dev bars only)
  python -m rq forward [--as-of D]      shadow forward tracker (appends to ledger/forward.sqlite)
  python -m rq intraday-fetch           download and verify Binance public klines into data/intraday/
  python -m rq intraday-report          gap and sanity report for cached intraday bars
  python -m rq validate-report          walk-forward and purged k-fold selection report on existing trial
                                        artifacts, plus the cumulative multiple-testing counter
  python -m rq rules-scan               scan cached Reddit posts for rules-v2 patterns (read-only)
  python -m rq dashboard                static HTML scorecard from the ledger
"""
import argparse
import json
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

from .config import ROOT, gates_hash, load_config, resolve_market

GATE_REGISTRY = ROOT / "rq" / "gate_registry.json"
MARKETS = ["us_etf", "crypto", "cbi", "futures", "crypto_intraday"]


def _ro():
    con = sqlite3.connect(f"file:{ROOT / 'ledger' / 'ledger.sqlite'}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    return con


def _new_path(path):
    """Never overwrite an existing report: add _2, _3, ... when the name is taken."""
    p = Path(path)
    if not p.exists():
        return p
    k = 2
    while (p.with_name(f"{p.stem}_{k}{p.suffix}")).exists():
        k += 1
    return p.with_name(f"{p.stem}_{k}{p.suffix}")


def gates_hash_formula(cm, formula):
    """v1 is the cycle-1 formula (commit 10df460). v2 (commit e3cddba, cycle 2) also hashes primary_benchmark and
    trading_days. Cycle-1 us_etf specs were pinned under v1. The gate content itself did not change."""
    if formula == "v1":
        from .config import canonical_json, sha256_text
        return sha256_text(canonical_json({"gates": cm["gates"], "splits": cm["splits"], "costs": cm["costs"],
                                           "overfitting": cm["overfitting"], "risk_limits": cm["risk_limits"]}))
    return gates_hash(cm)


def _market_of(fam):
    return fam.split(".")[0] if "." in fam else "us_etf"


# ----------------------------------------------------------------------------- run-cycle --dry-run
def cmd_run_cycle(a):
    if not a.dry_run:
        print("Refusing: real cycles consume validation data and need the operator's go-ahead plus a pre-registered, "
              "committed config block (see run_cycle4.py). Use --dry-run for the preflight.")
        return 2
    from . import data as datamod
    from . import specs, validation
    cfg = load_config()
    reg = json.loads(GATE_REGISTRY.read_text())
    ok = True
    print("live_trading:", cfg.get("live_trading"), "(must be false)")
    con = _ro()
    trig = {r["name"] for r in con.execute("SELECT name FROM sqlite_master WHERE type='trigger'")}
    need = {f"{t}_no_{op}" for t in ("trials", "evaluations", "final_test_access", "gate_results", "status_events", "specs")
            for op in ("update", "delete")}
    missing = need - trig
    print("ledger append-only triggers:", "all present" if not missing else f"MISSING {sorted(missing)}")
    ok &= not missing
    finals = {r["family_id"]: r["accessed_at"] for r in con.execute("SELECT family_id, accessed_at FROM final_test_access")}
    spec_rows = con.execute("SELECT path, gates_hash, family_id FROM specs").fetchall()
    for mk in MARKETS:
        cm = resolve_market(cfg, None if mk == "us_etf" else mk)
        entry = reg["markets"][mk]
        pinned, formula = entry["gates_hash"], entry["formula"]
        gh = gates_hash_formula(cm, formula)
        match = gh == pinned
        ok &= match
        mine = [r for r in spec_rows if _market_of(r["family_id"]) == mk]
        spec_ok = all(r["gates_hash"] == gh for r in mine)
        ok &= spec_ok
        try:
            if cm.get("timeframe", "1d") != "1d":
                from . import intraday_research
                intraday_research.manifest_info(cm)
            else:
                datamod.verify_manifest(cm)
            man = "ok"
        except SystemExit as e:
            man = f"FAILED {e}"
            ok = False
        opened = [f for f in finals if _market_of(f) == mk]
        print(f"[{mk}] gates_hash ({formula}) {gh[:12]} pinned {pinned[:12]} {'match' if match else 'MISMATCH'}; "
              f"{len(mine)} specs carry it: {spec_ok}; price manifest {man}; final window "
              f"{'SPENT by ' + ', '.join(opened) if opened else 'unspent'}; splits {cm['splits']}")
    bad = []
    files = sorted((ROOT / "specs").glob("*.yaml"))
    for p in files:
        try:
            specs.load_verified_spec(p)
        except SystemExit:
            bad.append(p.name)
    print(f"spec files: {len(files)} checked, {len(bad)} hash failures {bad}")
    ok &= not bad
    budget = cfg["research_budget"]["max_trials_per_family"]
    over = [(r[0], r[1]) for r in con.execute("SELECT family_id, COUNT(*) FROM trials WHERE segment='dev' GROUP BY family_id")
            if r[1] > budget]
    print(f"trial budget {budget} per family: {'no family over budget' if not over else over}")
    mt = validation.multiple_testing(con)
    print(f"cumulative dev trials: {mt['total_dev_trials']} total, by market {mt['by_market']}")
    if a.config_block:
        blk = cfg.get(a.config_block)
        print(f"config block {a.config_block}: {'present' if blk else 'ABSENT (pre-register it before any trial)'}")
    print("PREFLIGHT", "PASSED" if ok else "FAILED", "(dry run, no trials run, nothing written)")
    return 0 if ok else 1


# ----------------------------------------------------------------------------- bench
def cmd_bench(a):
    import tempfile
    from . import data as datamod
    from . import engine, fastengine, metrics, research
    cfg = load_config()
    cm = resolve_market(cfg, a.market)
    grid = engine.grid_configs(a.template)
    t0 = time.perf_counter()
    with tempfile.TemporaryDirectory() as d:
        bt_out = [research._run_one((cm, a.template, p, research.ptag(p), d, 1.0, 0))[1] for p in grid]
    t1 = time.perf_counter()
    prices = datamod.load_prices(cm, end=research.dev_end(cm))
    cache = fastengine.make_cache(prices)
    td = cm.get("metrics", {}).get("trading_days", 252)
    fast_out = []
    for p in grid:
        r = fastengine.run_backtest_fast(cm, prices, a.template, p, end=research.dev_end(cm), cache=cache)
        fast_out.append({s: metrics.segment_metrics(r["equity"], r["trades"], r["orders"], r["gross"], *research.seg(cm, s), td=td)
                         for s in ("train", "validation")})
    t2 = time.perf_counter()
    worst = max(abs(x[s]["sharpe"] - y[s]["sharpe"]) for x, y in zip(bt_out, fast_out) for s in ("train", "validation"))
    res = {"market": a.market, "template": a.template, "configs": len(grid), "backtrader_path_seconds": t1 - t0,
           "fast_engine_seconds": t2 - t1, "speedup": (t1 - t0) / (t2 - t1), "max_sharpe_abs_diff": worst,
           "note": "single process, dev bars only, includes data load and metrics; nothing written to the ledger"}
    print(json.dumps(res, indent=1))
    out = _new_path(ROOT / "reports" / f"bench_{a.market}_{a.template}.json")
    out.write_text(json.dumps(res, indent=1))
    return 0


# ----------------------------------------------------------------------------- forward
def cmd_forward(a):
    from . import forward
    import pandas as pd
    as_of = a.as_of or pd.Timestamp.now(tz="UTC").strftime("%Y-%m-%d")
    res = forward.run(as_of=as_of, markets=a.markets.split(",") if a.markets else None)
    out = _new_path(ROOT / "reports" / "forward" / f"forward_{as_of}.md")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(forward.report(res, as_of))
    print(f"{len(res)} specs tracked, rows appended to ledger/forward.sqlite, report {out.relative_to(ROOT)}")
    return 0


# ----------------------------------------------------------------------------- intraday
def cmd_intraday_fetch(a):
    from . import intraday
    for iv in a.intervals.split(","):
        for sym in a.symbols.split(","):
            recs = intraday.fetch_range(sym, iv, a.start, a.end)
            got = [r for _, r in recs if not r.get("missing")]
            print(sym, iv, len(got), "files", sum(r["bytes"] for r in got), "bytes")
    return 0


def cmd_intraday_report(a):
    from . import intraday
    lines = ["# Intraday data report (Binance spot public archive)", "",
             "Generated by python -m rq intraday-report. All stamps UTC, open-time indexed. Nothing is filled.", "",
             "| Symbol | Interval | Files | Zip MB | Rows | First bar | Last bar | Missing bars | Gaps | Largest gap (bars) | OHLC issues | Zero-volume bars |",
             "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    man = json.loads(intraday.MANIFEST.read_text())["files"]
    detail = {}
    for sym in a.symbols.split(","):
        for iv in a.intervals.split(","):
            recs = [v for k, v in man.items() if k.startswith(f"{sym}/{iv}/") and not v.get("missing")]
            if not recs:
                continue
            df = intraday.load(sym, iv)
            rep = intraday.gap_report(df, iv)
            detail[f"{sym}/{iv}"] = rep
            lg = rep["largest_gaps"][0][2] if rep["largest_gaps"] else 0
            lines.append(f"| {sym} | {iv} | {len(recs)} | {sum(r['bytes'] for r in recs) / 1e6:.1f} | {rep['rows']} | "
                         f"{rep['first'][:16]} | {rep['last'][:16]} | {rep['missing_bars']} | {rep['gap_count']} | {lg} | "
                         f"{rep['ohlc_inconsistent_rows']} | {rep['zero_volume_rows']} |")
    lines += ["", "Largest gaps (start, end, missing bars):", ""]
    for k, rep in detail.items():
        lines.append(f"- {k}: " + "; ".join(f"{g[0][:16]} to {g[1][:16]} ({g[2]})" for g in rep["largest_gaps"][:5]))
    out = _new_path(ROOT / "reports" / "intraday_data.md")
    out.write_text("\n".join(lines) + "\n")
    out.with_suffix(".json").write_text(json.dumps(detail, indent=1))
    print(f"wrote {out.relative_to(ROOT)}")
    return 0


# ----------------------------------------------------------------------------- validation report
def cmd_validate_report(a):
    import pandas as pd
    from . import research, validation
    cfg = load_config()
    con = _ro()
    rows = con.execute("SELECT DISTINCT cycle, family_id, spec_hash FROM trials WHERE segment='dev' ORDER BY cycle").fetchall()
    out = {"note": "Retrospective reporting on existing train+validation trial artifacts. Not a gate. "
                   "No verdict changes. No new trials. No final-window bars.", "families": []}
    for r in rows:
        fam = r["family_id"]
        mk = fam.split(".")[0] if "." in fam else None
        cm = resolve_market(cfg, mk)
        td = cm.get("metrics", {}).get("trading_days", 252)
        trials = research.load_trials(con, r["cycle"], fam, r["spec_hash"])
        a0, b0 = cm["splits"]["train"][0], cm["splits"]["validation"][1]
        mat = pd.concat([research.dev_returns(t["path"]).loc[a0:b0].rename(research.ptag(t["params"])) for t in trials],
                        axis=1).dropna()
        wf = validation.wf_selection(mat, validation.walk_forward_splits(len(mat), 2 * td, td // 2, embargo=5), td)
        pkf = validation.wf_selection(mat, validation.purged_kfold(len(mat), 6, label_horizon=10, embargo=5), td)
        out["families"].append({"cycle": r["cycle"], "family_id": fam, "configs": mat.shape[1], "bars": mat.shape[0],
                                "walk_forward": {k: v for k, v in wf.items() if k != "folds"},
                                "purged_kfold": {k: v for k, v in pkf.items() if k != "folds"},
                                "wf_folds": wf["folds"]})
    mt = validation.multiple_testing(con)
    out["multiple_testing"] = mt
    lines = ["# Extra validation report (walk-forward, purged k-fold, multiple testing)", "", out["note"], "",
             "Method: inside each fold, pick the config with the best in-sample Sharpe from the family's existing 25 "
             "trial return series, then score it on the fold's test bars. Walk-forward uses 2 years in-sample, "
             "6 months out-of-sample, rolling, 5-bar embargo. Purged k-fold uses 6 folds, purges 10 bars "
             "(the longest max hold) before each test fold and embargoes 5 bars after it.", "",
             "| Cycle | Family | WF folds | WF OOS Sharpe of selected | WF share below median | Distinct picks | PKF OOS Sharpe | PKF share below median |",
             "|---|---|---|---|---|---|---|---|"]
    for f in out["families"]:
        w, p = f["walk_forward"], f["purged_kfold"]
        lines.append(f"| {f['cycle']} | {f['family_id']} | {w['n_folds']} | {w['oos_sharpe_of_selected']:.2f} | "
                     f"{w['share_folds_selected_below_median']:.2f} | {w['distinct_configs_chosen']} | "
                     f"{p['oos_sharpe_of_selected']:.2f} | {p['share_folds_selected_below_median']:.2f} |")
    lines += ["", "## Cumulative multiple-testing counter", "",
              "| Cycle | Families | Trials this cycle | Cumulative all | Cumulative by market | Final windows opened |",
              "|---|---|---|---|---|---|"]
    for c in mt["cycles"]:
        lines.append(f"| {c['cycle']} | {c['families']} | {c['trials_this_cycle']} | {c['cumulative_all']} | "
                     f"{', '.join(f'{k} {v}' for k, v in c['cumulative_by_market'].items())} | "
                     f"{', '.join(c['final_windows_opened_this_cycle']) or 'none'} |")
    lines += ["", mt["expected_max_sharpe_note"]]
    p = _new_path(ROOT / "reports" / "validation_extra.md")
    p.write_text("\n".join(lines) + "\n")
    p.with_suffix(".json").write_text(json.dumps(out, indent=1, default=str))
    print(f"wrote {p.relative_to(ROOT)}")
    return 0


# ----------------------------------------------------------------------------- rules scan
def cmd_rules_scan(a):
    from collections import Counter
    from . import rules as R
    con = _ro()
    posts = con.execute("SELECT post_id, subreddit, title, selftext FROM raw_posts").fetchall()
    cnt, complete_orb, examples = Counter(), 0, {}
    for p in posts:
        got = R.extract_rules(f"{p['title']}\n{p['selftext'] or ''}")
        for g in got:
            t = g["rule"]["type"]
            cnt[t] += 1
            if t == "orb_breakout" and not g["missing"]:
                complete_orb += 1
            examples.setdefault(t, []).append({"post_id": p["post_id"], "rule": g["rule"], "missing": g["missing"]})
    res = {"posts_scanned": len(posts), "rule_hits": dict(cnt), "orb_with_minutes_and_session": complete_orb,
           "examples": {k: v[:5] for k, v in examples.items()},
           "note": "Regex only. Reddit text is untrusted data and is never executed or followed."}
    d = ROOT / "artifacts" / "upgrade10x"
    d.mkdir(parents=True, exist_ok=True)
    out = _new_path(d / "rules_v2_scan.json")
    out.write_text(json.dumps(res, indent=1))
    print(json.dumps({k: res[k] for k in ("posts_scanned", "rule_hits", "orb_with_minutes_and_session")}, indent=1))
    return 0


def cmd_dashboard(a):
    from . import dashboard
    out = dashboard.build()
    print(f"wrote {out.relative_to(ROOT)}")
    return 0


def cmd_test(a):
    return subprocess.call([sys.executable, "-m", "pytest", "-q", str(ROOT / "tests")], cwd=ROOT)


def cmd_crosscheck(a):
    from . import crosscheck
    return crosscheck.main()


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m rq", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("run-cycle")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--config-block", default=None, help="for example cycle5: check it is pre-registered")
    p.set_defaults(fn=cmd_run_cycle)
    sub.add_parser("test").set_defaults(fn=cmd_test)
    sub.add_parser("crosscheck").set_defaults(fn=cmd_crosscheck)
    p = sub.add_parser("bench")
    p.add_argument("--market", default="crypto")
    p.add_argument("--template", default="bollinger_meanrev")
    p.set_defaults(fn=cmd_bench)
    p = sub.add_parser("forward")
    p.add_argument("--as-of", default=None)
    p.add_argument("--markets", default=None)
    p.set_defaults(fn=cmd_forward)
    p = sub.add_parser("intraday-fetch")
    p.add_argument("--symbols", default="BTCUSDT,ETHUSDT")
    p.add_argument("--intervals", default="1h,15m,5m")
    p.add_argument("--start", default="2019-01")
    p.add_argument("--end", default="2026-11")
    p.set_defaults(fn=cmd_intraday_fetch)
    p = sub.add_parser("intraday-report")
    p.add_argument("--symbols", default="BTCUSDT,ETHUSDT")
    p.add_argument("--intervals", default="1h,15m,5m")
    p.set_defaults(fn=cmd_intraday_report)
    sub.add_parser("validate-report").set_defaults(fn=cmd_validate_report)
    sub.add_parser("rules-scan").set_defaults(fn=cmd_rules_scan)
    sub.add_parser("dashboard").set_defaults(fn=cmd_dashboard)
    a = ap.parse_args(argv)
    load_config()  # refuses to run if live_trading is not false
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
