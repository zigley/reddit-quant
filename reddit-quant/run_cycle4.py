#!/usr/bin/env python
"""Cycle 4 runner. Research and paper only. Live trading is disabled in code.

Stages, each committed separately:
  discover  Reddit access attempt with the committed reddit config (logged to access_log)
  freeze    freeze the pre-registered family spec (config.yaml cycle4 block)
  trials    25 configs per family, train+validation only
  dev       robustness evaluation and dev gates (honest DSR N for the lead family)
  final     candidate freeze and commit, then one final-test access per surviving spec
  report    scorecard and section-13 report

Usage: python run_cycle4.py --stage all
"""
import argparse
import json
import subprocess
import time

from rq import champion, data as datamod, engine, ledger, metrics, reddit_scraper, research, rule_parser, scorecard, specs
from rq.config import ROOT, load_config, primary_benchmark, resolve_market, trading_days

CYCLE = 4
STYLE_RERUN = False
ART = ROOT / "artifacts" / "cycle004"


def git(*args):
    r = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True)
    print("git", " ".join(args[:2]), "->", (r.stdout or r.stderr).strip().splitlines()[:1])


def commit(msg):
    git("add", "-A")
    git("commit", "-m", msg)


def fam_cfgs(cfg):
    out = []
    for f in cfg["cycle4"]["families"]:
        out.append((f, resolve_market(cfg, f["market"])))
    return out


def spec_path(fid, version="v1"):
    return ROOT / "specs" / f"{fid}_{version}.yaml"


def stage_discover(cfg, con):
    ART.mkdir(parents=True, exist_ok=True)
    before = con.execute("SELECT COUNT(*) c, MAX(created_date) mx FROM raw_posts").fetchone()
    note = {"posts_before": before["c"], "latest_post_before": before["mx"]}
    try:
        res = reddit_scraper.run_scrape(cfg, con, CYCLE)
        note["scrape"] = res
    except SystemExit as e:
        note["scrape"] = {"failed": str(e)}
    after = con.execute("SELECT COUNT(*) c FROM raw_posts").fetchone()["c"]
    note["posts_after"] = after
    note["new_posts"] = after - before["c"]
    note["access_log"] = [dict(r) for r in con.execute(
        "SELECT method,target,status,detail,created_at FROM access_log WHERE cycle=? ORDER BY id", (CYCLE,))]
    # Ranking per market, recomputed from the ledger ideas (unchanged when no new posts arrived)
    note["ranking"] = {}
    for mid in cfg["cycle4"]["markets"]:
        cm = resolve_market(cfg, mid)
        ranking, auto, hits = rule_parser.rank_families_for_market(con, cm.get("idea_match") or {}, 5)
        note["ranking"][mid] = ranking
    json.dump(note, open(ART / "discovery.json", "w"), indent=2, default=str)
    print(json.dumps({k: v for k, v in note.items() if k not in ("access_log", "ranking")}, default=str))
    return note


def stage_freeze(cfg, con):
    frozen = []
    for f, cm in fam_cfgs(cfg):
        if spec_path(f["family_id"]).exists():
            raise SystemExit(f"{f['family_id']} already frozen")
        manifest = datamod.verify_manifest(cm)
        ids = [dict(i) for i in con.execute(
            "SELECT idea_id, source_url, publication_date, source_says_json FROM ideas "
            "WHERE family_id=? AND duplicate_of IS NULL ORDER BY testability_score DESC LIMIT 10", (f["idea_family"],))]
        refs = [{"idea_id": i["idea_id"], "url": i["source_url"], "published": i["publication_date"],
                 "author_params_as_extracted": json.loads(i["source_says_json"]).get("params")} for i in ids]
        prior = []
        for pf in f["prior_trials_from"]:
            for r in con.execute("SELECT DISTINCT spec_hash, cycle FROM trials WHERE family_id=? AND segment='dev'", (pf,)):
                n = con.execute("SELECT COUNT(*) c FROM trials WHERE family_id=? AND spec_hash=?", (pf, r["spec_hash"])).fetchone()["c"]
                prior.append({"family_id": pf, "spec_hash": r["spec_hash"], "cycle": r["cycle"], "n_trials": n})
        extra = {"cycle": CYCLE,
                 "dsr_accounting": {"gate_n": f["dsr_n"], "prior_trials": prior,
                                    "pooled_market_n_all_time": cfg["cycle4"]["pooled_dsr_n"][f["market"]],
                                    "note": "N counts earlier trials of the same idea on the same market and splits"}}
        if prior:
            extra["lineage"] = {"parent_family": prior[0]["family_id"], "parent_spec_hash": prior[0]["spec_hash"],
                                "designed_after_seeing_parent_results": True}
        s = specs.freeze_family_spec(cm, con, f["family_id"], f["template"], engine.TEMPLATES, refs, manifest, extra=extra)
        assert s["n_configs"] == 25
        frozen.append(s)
        print("frozen", s["family_id"], s["spec_hash"][:12], s["gates_hash"][:12])
    return frozen


def load_frozen(cfg):
    return [(f, cm, specs.load_verified_spec(spec_path(f["family_id"]))) for f, cm in fam_cfgs(cfg)]


def stage_trials(cfg, con, procs):
    for f, cm, s in load_frozen(cfg):
        if research.load_trials(con, CYCLE, s["family_id"], s["spec_hash"]):
            raise SystemExit(f"trials already exist for {s['family_id']}")
        t0 = time.time()
        research.run_trials(cm, con, CYCLE, s, procs=procs)
        print("trials", s["family_id"], f"{time.time() - t0:.0f}s")


def _dev_sr(cm, path):
    return metrics.sharpe(research.dev_returns(path).loc[cm["splits"]["train"][0]: cm["splits"]["validation"][1]], 1)


def stage_dev(cfg, con):
    rows = load_frozen(cfg)
    survivors = []
    for f, cm, s in rows:
        fam = s["family_id"]
        trials = research.load_trials(con, CYCLE, fam, s["spec_hash"])
        assert len(trials) == 25, (fam, len(trials))
        # pooled: every dev trial ever run on this market (all cycles, all families)
        pooled = []
        for r in con.execute("SELECT family_id, artifact_path FROM trials WHERE segment='dev' AND family_id LIKE ?",
                             (f["market"] + ".%",)):
            pooled.append(_dev_sr(cm, r["artifact_path"]))
        assert len(pooled) == cfg["cycle4"]["pooled_dsr_n"][f["market"]], (f["market"], len(pooled))
        prior = []
        for pf in f["prior_trials_from"]:
            for r in con.execute("SELECT artifact_path FROM trials WHERE family_id=? AND segment='dev'", (pf,)):
                prior.append(_dev_sr(cm, r["artifact_path"]))
        prices = datamod.load_prices(cm, end=research.dev_end(cm))
        res, sel = research.evaluate_dev(cm, con, CYCLE, s, trials, pooled, prices, prior_trial_sharpes=prior or None)
        assert res["dsr"]["n_trials"] == f["dsr_n"], (fam, res["dsr"]["n_trials"])
        gates = research.dev_gates(cm, res)
        for g, ok, det in gates:
            ledger.add_gate(con, CYCLE, fam, s["spec_hash"], "dev", g, ok, det)
        failed = [f"{g} ({det})" for g, ok, det in gates if not ok]
        ev = f"artifacts/cycle004/{fam}/robustness/dev_evaluation.json"
        if failed:
            champion.reject(con, CYCLE, fam, s["spec_hash"], failed, ev)
        else:
            survivors.append(fam)
        print(fam, "PASS" if not failed else "FAIL", [g for g, ok, _ in gates if not ok])
    json.dump({"survivors": survivors}, open(ART / "dev_survivors.json", "w"))
    return survivors


def stage_final(cfg, con):
    surv = json.load(open(ART / "dev_survivors.json"))["survivors"]
    if not surv:
        print("no dev survivors, no final test opened")
        return
    for f, cm, s in load_frozen(cfg):
        if s["family_id"] not in surv:
            continue
        ev = con.execute("SELECT result_json FROM evaluations WHERE cycle=? AND family_id=? AND kind='dev_evaluation'",
                         (CYCLE, s["family_id"])).fetchone()
        res = json.loads(ev["result_json"])
        sel_train = res["selected_trial_metrics"]["train"]["sharpe"]
        cand = specs.freeze_candidate_spec(cm, con, s, res["selected_params"],
                                           {"selection": "highest train net Sharpe", "train_sharpe": sel_train})
        commit(f"Cycle 4: freeze candidate {s['family_id']} before final test")
        out = research.final_test(cm, con, CYCLE, cand)
        gates = research.final_gates(cm, out)
        for g, ok, det in gates:
            ledger.add_gate(con, CYCLE, s["family_id"], cand["spec_hash"], "final", g, ok, det)
        failed = [f"{g} ({det})" for g, ok, det in gates if not ok]
        evp = f"artifacts/cycle004/{s['family_id']}/final/final_evaluation.json"
        if failed:
            champion.reject(con, CYCLE, s["family_id"], cand["spec_hash"], failed, evp)
        else:
            champion.consider_for_champion(con, CYCLE, s["family_id"], cand["spec_hash"], out["base"]["sharpe"], evp)
        print("final", s["family_id"], [(g, ok, det) for g, ok, det in gates])


def stage_report(cfg, con):
    ART.mkdir(parents=True, exist_ok=True)
    disc = {"ranking": {}}
    for mid in cfg["cycle4"]["markets"]:
        rk, _, _ = rule_parser.rank_families_for_market(con, resolve_market(cfg, mid).get("idea_match") or {}, 5)
        disc["ranking"][mid] = rk
    json.dump(disc, open(ART / "family_ranking.json", "w"), indent=2, default=str)
    n_posts = con.execute("SELECT COUNT(*) c FROM raw_posts").fetchone()["c"]
    n_com = con.execute("SELECT COUNT(*) c FROM raw_comments").fetchone()["c"]
    ideas = con.execute("SELECT COUNT(*) c, SUM(duplicate_of IS NOT NULL) d FROM ideas").fetchone()
    ctx = {"scrape": {"method": "Arctic Shift (cycle-1 cache plus the 2026-11-18 pull, no new pull this cycle, see F)", "kept_posts": n_posts,
                      "comments": n_com, "unique_posts": n_posts, "requests": 0},
           "parse": {"ideas": ideas["c"], "duplicates": ideas["d"] or 0}, "markets": {}}
    by_market = {}
    for f, cm in fam_cfgs(cfg):
        by_market.setdefault(f["market"], []).append((f, cm))
    for mid, lst in by_market.items():
        cm = lst[0][1]
        manifest = datamod.verify_manifest(cm)
        prices = datamod.load_prices(cm)
        issues = datamod.sanity_checks(prices)
        first = next(iter(prices.values())).index
        fams = [f["family_id"] for f, _ in lst]
        intro = (f"Universe: {', '.join(cm['universe'])}. Splits (pre-registered, same as cycle 2): train {cm['splits']['train'][0]} to "
                 f"{cm['splits']['train'][1]}, validation {cm['splits']['validation'][0]} to {cm['splits']['validation'][1]}, "
                 f"locked final test {cm['splits']['final_test'][0]} to {cm['splits']['final_test'][1]} (never opened before this cycle). "
                 f"Primary benchmark: {primary_benchmark(cm)} buy-and-hold (zero cost), plus equal-weight of the universe. "
                 f"Costs: {int(round(cm['costs']['commission_perc']*10000))} bp commission and "
                 f"{int(round(cm['costs']['slippage_perc']*10000))} bps slippage per side. Annualisation uses {trading_days(cm)} periods per year. "
                 f"Aligned bars: {len(first)} from {first.min().date()} to {first.max().date()}. Data manifest {manifest['manifest_hash'][:16]} (same file as cycles 2 and 3).")
        if issues:
            intro += " Data flags: " + "; ".join(issues) + "."
        ctx["markets"][mid] = {"manifest": manifest, "data_issues": issues, "ranking": disc["ranking"][mid],
                               "chosen": [{"template": f["idea_family"]} for f, _ in lst], "families": fams,
                               "costs": cm["costs"], "splits": cm["splits"], "trading_days": trading_days(cm),
                               "intro": intro}
    ctx["markets_line"] = ("- Market this cycle: crypto only, one family with 25 configs. The crypto locked final window had never been opened. "
                           "The D2 gate uses N = 25 because the grid is the unchanged cycle-1 template. "
                           "The pooled DSR counts every crypto trial ever run, 150 in total, because the family was picked after five crypto families failed.")
    ctx["uncertain_line"] = ("- Uncertain: Reddit rules are mostly incomplete, so the family test is our reading of a textbook Bollinger dip-buy, "
                             "not a copy of one author's exact rule. Crypto splits have been used for model choice in cycles 2 and 3. "
                             "Split choice, costs and all risk limits are provisional.")
    ctx["preface"] = [
        "",
        "## Cycle 4 design",
        "",
        "- The operator approved this cycle on 2026-11-18 at 10:02 AM MT: run cycle 4 now with Bollinger dip-buying on crypto.",
        "- Family: crypto.bollinger_meanrev. Buy when the close drops below the lower Bollinger band while the close is above the 200-day SMA. "
        "Sell when the close gets back above the middle band, after 10 bars, or on a close below entry minus 3 ATR(14). Orders fill at the next open.",
        "- Grid: band length 10, 15, 20, 25 or 30 days, times band width 1.5, 2.0, 2.5, 3.0 or 3.5 standard deviations. "
        "This is the same template and grid the code has had since cycle 1. Nothing was tuned on crypto results.",
        "- Why this family: it is the last untested eligible family in the crypto ranking. The ranking uses the cached posts plus the "
        "2026-11-18 Arctic Shift pull. That pull added no new Bollinger ideas that match crypto.",
        "- Trial count: D2 uses N = 25, as the config states. The choice of family came after five crypto families failed, so the report "
        "also shows the pooled DSR with every crypto trial ever run (N = 150).",
        "- Gates, splits, costs and risk limits match cycles 2 and 3. The spec carries the same crypto gates_hash.",
        "",
    ]
    ctx["next_experiments"] = [
        "Wait for fresh crypto bars. Every crypto split has now been used for model choice in three cycles. A clean test needs bars after "
        "2026-11-09 (at least 6 months) under a new spec version. Falsifiable: Sharpe above 0 and above BTC buy-and-hold after 2x costs.",
        "Extend the rule parser so it can read regime-based exits (for example, exit when a trend or volatility filter flips). "
        "Several new posts describe that idea and no current template covers it.",
        "Add a second daily data vendor for crypto to check data-source sensitivity. Falsifiable: Sharpe within 0.15 of the yfinance result.",
    ]
    n_trials = con.execute("SELECT COUNT(*) c FROM trials WHERE cycle=?", (CYCLE,)).fetchone()["c"]
    wall = con.execute("SELECT COALESCE(SUM(wall_seconds),0) s FROM trials WHERE cycle=?", (CYCLE,)).fetchone()["s"]
    final_n = con.execute("SELECT COUNT(*) c FROM final_test_access WHERE cycle=?", (CYCLE,)).fetchone()["c"]
    inj = con.execute("SELECT COUNT(*) c FROM ideas WHERE flags_json LIKE '%\"injection_like\": [\"%'").fetchone()["c"]
    ctx["audit"] = {
        "Tools actually used": "Python 3.13 venv (backtrader 1.9.78.123, pandas 3.1.1, numpy 2.5.5, scipy 1.18.1, yfinance 1.8.0), SQLite, git.",
        "Reddit access": "No new pull this cycle. Ideas come from the ledger: the cycle-1 Arctic Shift cache plus the 2026-11-18 Arctic Shift pull "
                         "(1,117 posts from 2026-11-09 to 2026-11-18, 227 kept, 88 new ideas). The operator re-enabled Arctic Shift on 2026-11-18. "
                         "Details in artifacts/discovery_20261118/summary.json.",
        "Data": "Same crypto price files and manifest as cycles 2 and 3 (b2459dad8228a9dd), verified by SHA256 before use. No new download.",
        "Total parameter trials this cycle": f"{n_trials} (25 configs, 1 family)",
        "Final-test accesses this cycle": f"{final_n}" + (". The family did not pass every dev gate, so the final window stayed closed." if final_n == 0 else
                                                          ". Opened once for the frozen candidate spec."),
        "Compute": f"{wall:.0f} s summed over the {n_trials} trials, a few minutes end to end.",
        "Posts flagged as injection-like": f"{inj} (kept as data, never followed)",
        "Pre-trial peek": "None. No backtest of this family ran on crypto before the spec was frozen.",
        "Constraints": "Single data vendor, Sharpe rf=0, fractional shares, close-based stops exit at next open, the 2% risk sizing is our reading, "
                       "crypto uses 365-day annualisation.",
        "Monitoring": "None configured. No scheduler is running.",
    }
    scorecard.write_scorecard(con, CYCLE)
    p = scorecard.build_report(cfg, con, CYCLE, ctx)
    # House style for anything the operator reads: no semicolons. Ledger rows keep their original text.
    txt = p.read_text().replace("; ", ", ").replace(": 1 families,", ": 1 family,")
    txt = txt.replace("(pre-registered, same as cycle 2)", "(pre-registered, same as cycles 2 and 3)")
    p.write_text(txt)
    con.execute("UPDATE cycles SET finished_at=?, notes=? WHERE cycle=?", (ledger.now(), json.dumps({"report": str(p)}), CYCLE))
    con.commit()
    commit("Cycle 4: report and scorecard" + (" (style pass)" if (ROOT / "reports" / "cycle_003.md").exists() and STYLE_RERUN else ""))
    print("report:", p)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage", required=True,
                    choices=["discover", "freeze", "trials", "dev", "final", "report", "all"])
    ap.add_argument("--procs", type=int, default=3)
    a = ap.parse_args()
    cfg = load_config()
    con = ledger.connect()
    con.execute("INSERT OR IGNORE INTO cycles(cycle,started_at) VALUES(?,?)", (CYCLE, ledger.now()))
    con.commit()
    st = a.stage
    if st in ("freeze", "all"):
        stage_freeze(cfg, con)
        commit("Cycle 4: freeze family specs before trials")
    if st in ("trials", "all"):
        stage_trials(cfg, con, a.procs)
        commit("Cycle 4: trial batch results (train+validation)")
    if st in ("dev", "all"):
        stage_dev(cfg, con)
        commit("Cycle 4: dev evaluation and gates")
    if st in ("final", "all"):
        stage_final(cfg, con)
    if st in ("report", "all"):
        stage_report(cfg, con)


if __name__ == "__main__":
    main()
