#!/usr/bin/env python
"""Cycle 5 runner: crypto_intraday NY-session long opening-range breakout. Research only. No orders of any kind.

Stages, each committed separately:
  freeze    check the pinned crypto_intraday gates_hash, freeze the family spec (YAML + sha256), commit
  trials    25 configs on train+validation bars only (rulesim, engine of record), then the seeded Backtrader
            cross-check on 3 sampled configs (dev bars). Any mismatch stops the cycle.
  dev       robustness evaluation, gates D1-D10 (research.dev_gates, unchanged), plus an informational
            per-config gate screen (not used for selection)
  final     only for a spec that passed every dev gate: freeze candidate, commit, open the final window once
  report    reports/cycle_005.md and the scorecard
  forward   add the spec to the shadow forward tracker (no orders)

Usage: python run_cycle5.py --stage freeze|trials|dev|final|report|forward
"""
import argparse
import json
import subprocess

import numpy as np
import pandas as pd

from rq import champion, intraday_research as IR, ledger, metrics, overfit, research, scorecard, specs, validation
from rq.config import ROOT, gates_hash, load_config, resolve_market, trading_days

CYCLE = 5
MARKET = "crypto_intraday"
FAM = "crypto_intraday.orb_ny_long"
ART = ROOT / "artifacts" / "cycle005"
SPEC = ROOT / "specs" / f"{FAM}_v1.yaml"


def git(*args):
    r = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True)
    print("git", " ".join(args[:2]), "->", (r.stdout or r.stderr).strip().splitlines()[:1])


def commit(msg):
    git("add", "-A")
    git("commit", "-m", msg)


def market():
    cfg = load_config()
    if cfg.get("cycle5", {}).get("markets") != [MARKET]:
        raise SystemExit("cycle5 block is not pre-registered in config.yaml")
    return cfg, resolve_market(cfg, MARKET)


def pinned_hash(cm):
    reg = json.loads((ROOT / "rq" / "gate_registry.json").read_text())
    pin = reg["markets"].get(MARKET, {}).get("gates_hash")
    gh = gates_hash(cm)
    if pin != gh:
        raise SystemExit(f"crypto_intraday gates_hash {gh[:12]} does not match the pinned value {str(pin)[:12]}")
    return gh


def stage_freeze(cfg, cm, con):
    if SPEC.exists():
        raise SystemExit(f"{FAM} already frozen")
    gh = pinned_hash(cm)
    if con.execute("SELECT COUNT(*) c FROM trials WHERE family_id=?", (FAM,)).fetchone()["c"]:
        raise SystemExit("trials exist before freeze")
    manifest = IR.manifest_info(cm)
    ids = [dict(r) for r in con.execute(
        "SELECT idea_id, source_url, publication_date, source_says_json FROM ideas WHERE family_id='opening_range_breakout' "
        "AND duplicate_of IS NULL ORDER BY testability_score DESC LIMIT 10")]
    refs = [{"idea_id": i["idea_id"], "url": i["source_url"], "published": i["publication_date"],
             "author_params_as_extracted": json.loads(i["source_says_json"] or "{}").get("params")} for i in ids]
    extra = {"cycle": CYCLE, "source_ideas": refs,
             "dsr_accounting": {"gate_n": 25, "pooled_crypto_daily_prior_trials": cfg["cycle5"]["pooled_dsr_n"]["crypto_daily_prior"],
                                "note": "D2 uses N = 25. Pooled DSR with every crypto daily trial is reported, not gated."},
             "crosscheck": {"reference": "rq/orb_bt.py (Backtrader)", "sample_size": IR.CROSSCHECK_SAMPLE,
                            "sample_seed": "first 16 hex digits of this spec hash",
                            "tolerances": {"equity_rel": IR.TOL_EQUITY_REL, "trade_pnl_abs": IR.TOL_TRADE_PNL,
                                           "trade_list": "exact"}},
             "pre_trial_engine_check": "synthetic random-walk bars only (tests/test_intraday_research.py). "
                                       "No backtest of this rule set ran on real bars before this freeze."}
    content = IR.spec_content(cm, FAM, manifest, extra)
    assert content["gates_hash"] == gh and content["n_configs"] == 25
    s = specs._freeze(con, content)
    print("frozen", FAM, "spec_hash", s["spec_hash"], "gates_hash", gh)
    return s


def spec():
    return specs.load_verified_spec(SPEC)


def stage_trials(cfg, cm, con, procs):
    s = spec()
    if IR.load_trials(con, CYCLE, FAM, s["spec_hash"]):
        raise SystemExit("trials already exist")
    n = IR.run_trials(cm, con, CYCLE, s, procs=procs)
    print("trials", n)
    bars, note = IR.load_bars(cm, end=IR.dev_end(cm))
    ART.mkdir(parents=True, exist_ok=True)
    (ART / "dev_bars.json").write_text(json.dumps(note, indent=1))
    res = IR.crosscheck(cm, con, CYCLE, s, IR.crosscheck_sample(s["spec_hash"]), [("base", 1.0, 0)], bars,
                        "seeded sample after trials, dev bars")
    print("crosscheck", {k: res[k] for k in ("all_match", "n_runs", "trades_compared", "max_equity_rel_diff",
                                             "max_trade_pnl_abs_diff")})


def _crypto_daily_pooled(cfg, con):
    cmd = resolve_market(cfg, "crypto")
    a, b = cmd["splits"]["train"][0], cmd["splits"]["validation"][1]
    out = [metrics.sharpe(research.dev_returns(r["artifact_path"]).loc[a:b], 1)
           for r in con.execute("SELECT artifact_path FROM trials WHERE segment='dev' AND family_id LIKE 'crypto.%'")]
    assert len(out) == cfg["cycle5"]["pooled_dsr_n"]["crypto_daily_prior"], len(out)
    return out


def per_config_screen(cm, s, trials, bars, res):
    """Informational: the per-config parts of D1-D10 applied to every config. Not a gate, not used for selection.
    D3 (PBO) is one number for the whole grid, so it is the same for every config."""
    td = trading_days(cm)
    ov = cm["overfitting"]
    a0, b0 = cm["splits"]["train"][0], IR.dev_end(cm)
    g = cm["risk_limits"]["max_drawdown"]
    bv = res["bench_validation"]
    bench = res["primary_benchmark"]
    bmax = max(bv[bench]["sharpe"], bv["EW"]["sharpe"])
    trial_sr = [metrics.sharpe(IR.dev_returns(t["path"]).loc[a0:b0], 1) for t in trials]
    by = {IR.ptag(t["params"]): t for t in trials}
    rows = []
    for t in sorted(trials, key=lambda t: (t["params"]["range_minutes"], t["params"]["atr_mult"])):
        p = t["params"]
        m = t["metrics"]
        r = IR.dev_returns(t["path"]).loc[a0:b0]
        dsr = overfit.deflated_sharpe(r.values, len(trials), trial_sr, td=td)["dsr"]
        lo, hi = overfit.stationary_bootstrap_sharpe_ci(r.values, ov["bootstrap"]["mean_block_len"],
                                                       ov["bootstrap"]["n_resamples"], ov["bootstrap"]["seed"],
                                                       ov["bootstrap"]["ci"], td=td)
        st = {}
        for name, cmult, dl in [("cost_2x", 2.0, 0), ("delay_1", 1.0, ov["delay_bars"])]:
            st[name] = IR.segment_block(cm, IR.simulate(cm, bars, p, cmult, dl))["validation"]["sharpe"]
        tr = json.load(open(ROOT / t["path"].replace(".csv", "_trades.json")))
        dev_tr = [x for x in tr if a0 <= x["exit_date"] <= b0]
        top = overfit.pnl_after_removing_top(dev_tr, ov["top_trades_removed"])
        nb = [by[IR.ptag(q)]["metrics"]["train"]["sharpe"] for q in overfit.grid_neighbours(p, s["grid"])]
        med = float(np.median(nb))
        ts = m["train"]["sharpe"]
        gates = {"D1": m["validation"]["sharpe"] > 0, "D2": dsr >= 0.95, "D3": res["pbo"]["pbo"] <= 0.5, "D4": lo > 0,
                 "D5": abs(m["train"]["max_dd"]) <= g and abs(m["validation"]["max_dd"]) <= g,
                 "D6": st["cost_2x"] > 0, "D7": st["delay_1"] > 0, "D8": top > 0,
                 "D9": med > 0 and med >= 0.5 * ts, "D10": m["validation"]["sharpe"] > bmax}
        rows.append({"params": p, "train_sharpe": ts, "val_sharpe": m["validation"]["sharpe"],
                     "dev_total_return": m["dev"]["total_return"], "dev_max_dd": m["dev"]["max_dd"],
                     "val_total_return": m["validation"]["total_return"], "val_max_dd": m["validation"]["max_dd"],
                     "dev_trades": m["dev"]["trades"], "dev_win_rate": m["dev"]["win_rate"],
                     "dev_expectancy_ret": m["dev"].get("expectancy_ret"), "dsr": dsr, "boot_lo": lo, "boot_hi": hi,
                     "val_sharpe_cost_2x": st["cost_2x"], "val_sharpe_delay_1": st["delay_1"],
                     "pnl_after_top5": top, "neighbour_median_train_sharpe": med, "gates": gates,
                     "passes_all": all(gates.values())})
    counts = {k: sum(r["gates"][k] for r in rows) for k in rows[0]["gates"]}
    return {"label": "informational per-config screen, not a gate, not used for selection", "rows": rows,
            "pass_counts": counts, "configs_passing_all": sum(r["passes_all"] for r in rows)}


def stage_dev(cfg, cm, con):
    s = spec()
    trials = IR.load_trials(con, CYCLE, FAM, s["spec_hash"])
    assert len(trials) == 25, len(trials)
    bars, _ = IR.load_bars(cm, end=IR.dev_end(cm))
    pooled = _crypto_daily_pooled(cfg, con)
    res, sel = IR.evaluate_dev(cm, con, CYCLE, s, trials, bars, pooled)
    assert res["dsr"]["n_trials"] == 25
    gates = research.dev_gates(cm, res)
    for g, ok, det in gates:
        ledger.add_gate(con, CYCLE, FAM, s["spec_hash"], "dev", g, ok, det)
    failed = [f"{g} ({det})" for g, ok, det in gates if not ok]
    ev = "artifacts/cycle005/" + FAM + "/robustness/dev_evaluation.json"
    if failed:
        champion.reject(con, CYCLE, FAM, s["spec_hash"], failed, ev)
    screen = per_config_screen(cm, s, trials, bars, res)
    ledger.add_evaluation(con, CYCLE, FAM, s["spec_hash"], "per_config_gate_screen", {}, screen,
                          "artifacts/cycle005/per_config_gate_screen.json")
    ART.mkdir(parents=True, exist_ok=True)
    (ART / "per_config_gate_screen.json").write_text(json.dumps(screen, indent=1, default=str))
    (ART / "dev_survivors.json").write_text(json.dumps({"survivors": [] if failed else [FAM]}))
    print(FAM, "PASS" if not failed else "FAIL", [g for g, ok, _ in gates if not ok])
    print("per-config pass counts", screen["pass_counts"], "all:", screen["configs_passing_all"])


def stage_final(cfg, cm, con):
    surv = json.loads((ART / "dev_survivors.json").read_text())["survivors"]
    if not surv:
        print("no dev survivors, final window NOT opened")
        return None
    s = spec()
    ev = con.execute("SELECT result_json FROM evaluations WHERE cycle=? AND family_id=? AND kind='dev_evaluation'",
                     (CYCLE, FAM)).fetchone()
    res = json.loads(ev["result_json"])
    cand = specs.freeze_candidate_spec(cm, con, s, res["selected_params"],
                                       {"selection": "highest train net Sharpe",
                                        "train_sharpe": res["selected_trial_metrics"]["train"]["sharpe"]})
    commit("Cycle 5: freeze candidate before final test")
    bars, _ = IR.load_bars(cm, end=IR.dev_end(cm))
    out = IR.final_test(cm, con, CYCLE, cand, bars)
    gates = research.final_gates(cm, out)
    for g, ok, det in gates:
        ledger.add_gate(con, CYCLE, FAM, cand["spec_hash"], "final", g, ok, det)
    failed = [f"{g} ({det})" for g, ok, det in gates if not ok]
    evp = f"artifacts/cycle005/{FAM}/final/final_evaluation.json"
    if failed:
        champion.reject(con, CYCLE, FAM, cand["spec_hash"], failed, evp)
    else:
        champion.consider_for_champion(con, CYCLE, FAM, cand["spec_hash"], out["base"]["sharpe"], evp)
    print("final", gates)
    return out


def stage_forward(cfg, cm, con):
    from rq import forward
    as_of = pd.Timestamp.now(tz="UTC").strftime("%Y-%m-%d")
    res = forward.run(as_of=as_of, markets=[MARKET])
    print("forward rows", len(res))


def _f(x, nd=2):
    return "n/a" if x is None else f"{x:.{nd}f}"


def _p(x, nd=1):
    return "n/a" if x is None else f"{x * 100:.{nd}f}%"


def stage_report(cfg, cm, con):
    s = spec()
    d = json.loads((ROOT / "artifacts/cycle005" / FAM / "robustness/dev_evaluation.json").read_text())
    scr = json.loads((ART / "per_config_gate_screen.json").read_text())
    xc = [json.loads(r["result_json"]) for r in con.execute(
        "SELECT result_json FROM evaluations WHERE cycle=? AND kind='engine_crosscheck' ORDER BY eval_id", (CYCLE,))]
    gates = [dict(r) for r in con.execute("SELECT gate, passed, detail FROM gate_results WHERE cycle=? AND family_id=? "
                                          "AND stage='dev' ORDER BY id", (CYCLE, FAM))]
    finals = con.execute("SELECT COUNT(*) c FROM final_test_access WHERE cycle=?", (CYCLE,)).fetchone()["c"]
    status = con.execute("SELECT status, reason FROM status_events WHERE cycle=? AND family_id=? ORDER BY id DESC LIMIT 1",
                         (CYCLE, FAM)).fetchone()
    mt = validation.multiple_testing(con)
    (ROOT / "reports" / "multiple_testing_cycle005.json").write_text(json.dumps(mt, indent=1))
    bars = json.loads((ART / "dev_bars.json").read_text())
    sel = d["selected_trial_metrics"]
    sp = d["selected_params"]
    bv = d["bench_validation"]
    st = d["stress"]
    A = []
    a = A.append
    a("# Cycle 005 report: crypto intraday NY-session opening-range breakout")
    a("")
    a("Research only. No orders of any kind. Nothing here is trade advice. Labels: tested = computed by the code in this "
      "repo on the stated bars, estimated = a rough figure not run as its own test, idea = untested.")
    a("")
    a("## Verdict")
    a("")
    a(f"No strategy met the acceptance criteria. The selected config failed {sum(1 for g in gates if not g['passed'])} of 10 dev gates. "
      f"No config in the grid passed all 10 in the per-config screen. The locked final window was not opened "
      f"(final-test accesses this cycle: {finals}). Status: {status['status'] if status else 'n/a'}. Verdict: drop. (tested)")
    a("")
    a("## Hypothesis")
    a("")
    a("If US cash-equity traders and US-hours news move crypto, a break above the first minutes' range after the "
      "New York open might carry on for the rest of the session. A long-only ORB with an ATR trailing stop, flat by the "
      "session close, would then earn more than its costs. Falsifiable: validation Sharpe above 0 and above BTC "
      "buy-and-hold after costs, and every D1-D10 gate passes.")
    a("")
    a("## Design (pre-registered and frozen before any trial)")
    a("")
    a(f"- Spec {FAM} v1, spec_hash {s['spec_hash']}. File specs/{FAM}_v1.yaml (read-only).")
    a(f"- Gates: crypto_intraday gates_hash {s['gates_hash']}, pinned in rq/gate_registry.json before trials. "
      "Same D1-D10 and F1-F6 gates and thresholds as crypto. The hash differs from crypto only through the benchmark "
      "symbol (BTCUSDT instead of BTC-USD). Checked in code.")
    a("- Data: Binance spot 5m klines for BTCUSDT and ETHUSDT, public archive, every zip checked against Binance's sha256. "
      f"Dev bars {bars['first']} to {bars['last']} UTC, {bars['common_bars']:,} common bars, 0 dropped for alignment. "
      f"Data manifest hash {s['data_manifest_hash'][:16]}. Dev runs load bars only up to 2023-12-31 23:59 UTC.")
    a("- Session: 09:30 to 16:00 America/New_York, Monday to Friday, IANA zone so DST shifts are handled (tested in "
      "tests/test_intraday_research.py). US market holidays are not removed (crypto trades on them).")
    a("- Entry: long at the next 5m open after a 5m close above the opening-range high. At most one entry per symbol per "
      "session, and only while at least 2 session bars remain.")
    a("- Exits: ATR(14) trailing stop on closes (starts at entry minus atr_mult x ATR, ratchets up), or session close "
      "(signal on the second-to-last session bar, fill at the last session bar open). Flat every night.")
    a("- Grid: range_minutes 5, 15, 30, 45, 60 x atr_mult 1.5, 2.0, 2.5, 3.0, 3.5. 25 configs. Default (30, 2.5).")
    a("- Sizing: each symbol trades its own half of the 10,000 USD paper capital. A position is 50% of its sleeve, about "
      "25% of total equity (the concentration limit). Risk to the stop is far below the 2% limit at these ATR sizes (estimated).")
    a("- Execution: signals at bar close, fills at the next bar open. Costs per fill, the same as the daily crypto cycles: "
      "10 bps commission and 10 bps slippage per side. Binance's published regular-user spot taker fee is 0.1000%, so "
      "the commission matches it. The slippage figure is conservative for BTC and ETH (estimated). Costs are per fill, so "
      "they do not shrink with the bar length. A round trip costs about 40 bps.")
    a("- Splits: the daily crypto splits. Train 2018-09-01 to 2021-12-31 (data starts 2019-01-01), validation 2022-01-01 to "
      "2023-12-31, locked final 2024-01-01 to 2026-11-09.")
    a("- Metrics: equity sampled at the last 5m bar of each UTC day, 365 periods per year, the same as daily crypto.")
    a("- Engine of record: rq/rulesim.py. Cross-check: an independent Backtrader version (rq/orb_bt.py).")
    a("")
    a("## Engine cross-check (tested)")
    a("")
    for r in xc:
        cfgs = ", ".join(sorted({IR.ptag(x["params"]) for x in r["rows"]}))
        a(f"- {r['reason']}: {r['n_runs']} runs, {'all match' if r['all_match'] else 'MISMATCH'}, {r['trades_compared']:,} trades "
          f"compared, max equity relative difference {r['max_equity_rel_diff']:.1e}, max trade PnL difference "
          f"{r['max_trade_pnl_abs_diff']:.1e} USD. Configs: {cfgs}.")
    a("- Before the freeze the engines were compared on synthetic random-walk bars only, so no real-bar result was seen "
      "before the spec was frozen.")
    a("")
    a("## Scorecard (tested, base costs unless stated)")
    a("")
    a(f"Selected config (highest train Sharpe, the pre-registered rule): range_minutes {sp['range_minutes']}, atr_mult {sp['atr_mult']}.")
    a("")
    a("| Segment | Return | Max DD | Sharpe | Trades | Win rate | Expectancy per trade | Profit factor |")
    a("|---|---|---|---|---|---|---|---|")
    for k, lbl in (("train", "Train 2019-01 to 2021-12"), ("validation", "Validation 2022-01 to 2023-12"), ("dev", "Train + validation")):
        m = sel[k]
        a(f"| {lbl} | {_p(m['total_return'])} | {_p(m['max_dd'])} | {_f(m['sharpe'])} | {m['trades']} | {_p(m['win_rate'])} | "
          f"{_p(m['expectancy_ret'], 2)} | {_f(m['profit_factor'])} |")
    a("")
    a(f"- Validation Sharpe {_f(sel['validation']['sharpe'])}. BTCUSDT buy-and-hold {_f(bv['BTCUSDT']['sharpe'])}, "
      f"equal-weight BTC and ETH {_f(bv['EW']['sharpe'])}.")
    a(f"- DSR {d['dsr']['dsr']:.2e} with N = {d['dsr']['n_trials']} (needs 0.95). Pooled with all {d['dsr_conservative']['n_trials'] - 25} "
      f"earlier crypto daily trials, N = {d['dsr_conservative']['n_trials']}: {d['dsr_conservative']['dsr']:.2e}.")
    a(f"- PBO {d['pbo']['pbo']:.4f} over {d['pbo']['n_combinations']:,} CSCV splits. Low PBO here only means the ranking of "
      "configs is stable. Every config loses money, so a stable ranking is not good news.")
    a(f"- Uncertainty: 95% stationary-bootstrap CI of the train+validation Sharpe is [{_f(d['bootstrap_ci']['lo'])}, "
      f"{_f(d['bootstrap_ci']['hi'])}]. The whole interval is below zero.")
    a(f"- Stress, validation Sharpe: 2x costs {_f(st['cost_2x']['validation']['sharpe'])}, 3x costs "
      f"{_f(st['cost_3x']['validation']['sharpe'])}, 1-bar extra delay {_f(st['delay_1']['validation']['sharpe'])}.")
    tt = d["top_trades"]
    a(f"- Top-5 winners removed: train+validation PnL {tt['pnl']:,.0f} USD becomes {tt['pnl_after_removing_top']:,.0f} USD ({tt['n_trades']} trades).")
    nb = d["neighbours"]
    a(f"- Neighbours: median train Sharpe of the {nb['n']} adjacent configs {_f(nb['median'])} vs selected {_f(nb['selected_train_sharpe'])}.")
    fb = d["family_baseline"]
    a(f"- Textbook default (30, 2.5): train Sharpe {_f(fb['train']['sharpe'])}, validation Sharpe {_f(fb['validation']['sharpe'])}.")
    a(f"- Turnover: about {sel['validation']['annual_turnover']:.0f}x equity per year in validation. Cost drag is the "
      "main story. A net loss of about 0.2% per trade with about 0.4% of round-trip costs suggests a small positive "
      "gross move per trade, roughly +0.2% (estimated from the arithmetic, not tested as its own run, and not enough to pay the costs).")
    a("")
    a("## Dev gates for the selected config (tested)")
    a("")
    a("| Gate | Result | Detail |")
    a("|---|---|---|")
    for g in gates:
        a(f"| {g['gate']} | {'pass' if g['passed'] else 'FAIL'} | {g['detail'].replace(';', ',')} |")
    a("")
    a("## Configs passing each gate (informational per-config screen, tested)")
    a("")
    a("The gates formally apply only to the selected config. This screen applies the same per-config tests to all 25 "
      "configs so you can see that no other config would have passed either. It is not a gate and was not used for selection.")
    a("")
    a("| Gate | D1 | D2 | D3 | D4 | D5 | D6 | D7 | D8 | D9 | D10 | All 10 |")
    a("|---|---|---|---|---|---|---|---|---|---|---|---|")
    pc = scr["pass_counts"]
    a("| Configs passing (of 25) | " + " | ".join(str(pc[f"D{i}"]) for i in range(1, 11)) + f" | {scr['configs_passing_all']} |")
    a("")
    a("D3 (PBO) is one number for the whole grid, so it passes for all 25 or for none.")
    a("")
    a("| Range min | ATR mult | Train Sharpe | Val Sharpe | Dev return | Dev max DD | Dev trades | Win rate | Expectancy | Boot CI | Val Sharpe 2x cost | Val Sharpe delay | Verdict |")
    a("|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    for r in scr["rows"]:
        p = r["params"]
        a(f"| {p['range_minutes']} | {p['atr_mult']} | {_f(r['train_sharpe'])} | {_f(r['val_sharpe'])} | {_p(r['dev_total_return'])} | "
          f"{_p(r['dev_max_dd'])} | {r['dev_trades']} | {_p(r['dev_win_rate'])} | {_p(r['dev_expectancy_ret'], 2)} | "
          f"[{_f(r['boot_lo'])}, {_f(r['boot_hi'])}] | {_f(r['val_sharpe_cost_2x'])} | {_f(r['val_sharpe_delay_1'])} | "
          f"{'pass' if r['passes_all'] else 'drop'} |")
    a("")
    a("## Final window")
    a("")
    a("Not opened. No config passed every dev gate. The crypto_intraday final window (2024-01-01 to 2026-11-09) stays unspent.")
    a("")
    a("## Multiple testing (tested, from the ledger)")
    a("")
    a(f"- Cumulative dev trials: {mt['total_dev_trials']} in total. By market: "
      + ", ".join(f"{k} {v}" for k, v in mt["by_market"].items()) + ". Snapshot: reports/multiple_testing_cycle005.json.")
    a("")
    a("## Forward tracker")
    a("")
    a("The spec is now in the shadow forward tracker (rq/forward.py, intraday branch). Forward bars start 2026-12-13. "
      "Binance publishes a monthly archive after the month ends, so the first forward bars can arrive in early January 2027. "
      "First run: reports/forward/forward_2026-12-12_crypto_intraday.md (no bars yet). No scheduler is configured.")
    a("")
    a("## Caveats")
    a("")
    a("- Single venue (Binance spot). Slippage is a flat assumption, not modelled from order books.")
    a("- The session labels know how many session bars remain, which uses the bar calendar. A data gap near the close "
      "could shift the session-close exit by a bar. 0 bars were dropped for alignment in the dev range.")
    a("- Crypto splits were used for model choice in cycles 2 to 4 (daily). This is a new market and timeframe, but the "
      "same calendar years.")
    a("- The trials stage includes one harness fix made after the freeze and before any trial ran: the bar loader passed a "
      "tz-aware end time that the archive reader rejects. The first attempt failed before any bar was simulated "
      "(log kept at logs/cycle5_trials_attempt1_failed_before_any_trial.log). The engine code and its hash in the spec did not change.")
    a("")
    a("## Jargon")
    a("")
    a("- Opening-range breakout (ORB): buy when price breaks above the high of the first minutes of a session.")
    a("- PBO: the chance that the config that looked best in-sample is below the median out of sample.")
    a("")
    a("## Next steps (idea)")
    a("")
    a("- Drop this ORB family on crypto at these costs. If you want, a maker-only (limit order) variant could be a new, "
      "separately frozen spec. It needs a fill model for missed limit orders first.")
    a("- Wait for fresh forward bars before reading anything into the forward tracker.")
    p = ROOT / "reports" / "cycle_005.md"
    if p.exists():
        raise SystemExit("reports/cycle_005.md exists. Not overwriting.")
    p.write_text("\n".join(A) + "\n")
    scorecard.write_scorecard(con, CYCLE)
    con.execute("UPDATE cycles SET finished_at=?, notes=? WHERE cycle=?", (ledger.now(), json.dumps({"report": str(p)}), CYCLE))
    con.commit()
    print("report", p)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage", required=True, choices=["freeze", "trials", "dev", "final", "report", "forward"])
    ap.add_argument("--procs", type=int, default=4)
    a = ap.parse_args()
    cfg, cm = market()
    con = ledger.connect()
    con.execute("INSERT OR IGNORE INTO cycles(cycle,started_at) VALUES(?,?)", (CYCLE, ledger.now()))
    con.commit()
    if a.stage == "freeze":
        stage_freeze(cfg, cm, con)
        commit("Cycle 5: pin crypto_intraday gates_hash and freeze the ORB family spec before any trial")
    elif a.stage == "trials":
        pinned_hash(cm)
        stage_trials(cfg, cm, con, a.procs)
        commit("Cycle 5: trial batch results (train+validation) and Backtrader cross-check sample")
    elif a.stage == "dev":
        pinned_hash(cm)
        stage_dev(cfg, cm, con)
        commit("Cycle 5: dev evaluation, gates and per-config screen")
    elif a.stage == "final":
        pinned_hash(cm)
        stage_final(cfg, cm, con)
    elif a.stage == "report":
        stage_report(cfg, cm, con)
    elif a.stage == "forward":
        stage_forward(cfg, cm, con)


if __name__ == "__main__":
    main()
