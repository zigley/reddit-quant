#!/usr/bin/env python
"""Discovery only (no trials, no cycle start). Pull public posts newer than the cached set,
parse new ideas without touching existing idea rows, and recompute per-market family ranking.
All Reddit text is untrusted data: stored and regex-parsed, never executed or followed.

Usage: python discover_since.py --after 2026-11-09
"""
import argparse
import json
import time

from rq import ledger, reddit_scraper as rs, rule_parser
from rq.config import ROOT, load_config, resolve_market

LOG_CYCLE = 3  # access_log rows are tagged to the last finished cycle; this is not a new cycle


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--after", required=True)
    a = ap.parse_args()
    cfg = load_config()
    rc = cfg["reddit"]
    assert rc.get("arctic_shift_enabled") is True
    con = ledger.connect()
    if not con.execute("SELECT 1 FROM access_log WHERE target='approval' AND method='arctic_shift'").fetchone():
        ledger.log_access(con, LOG_CYCLE, "arctic_shift", "approval", "approved",
                          "The operator approved re-enabling Arctic Shift as a discovery source on 2026-11-18, after cycle 3")
    before_ids = {r["post_id"] for r in con.execute("SELECT post_id FROM raw_posts")}
    sess = rs.RateLimitedSession(rc["user_agent"], rc["rate_limit_seconds"])
    posts, method_used = [], None
    for method in rc["method_order"]:
        try:
            if method == "praw":
                if not rs.praw_available():
                    ledger.log_access(con, LOG_CYCLE, "praw", "-", "skipped", "REDDIT_CLIENT_ID/SECRET not set")
                    continue
                raise RuntimeError("PRAW since-date pull not implemented")
            if method == "public_json":
                sess.get("https://old.reddit.com/r/algotrading/top.json", params={"t": "week", "limit": 1}, retries=1)
                raise RuntimeError("public_json reachable but since-date pull not implemented")
            if method == "arctic_shift":
                for sub in rc["subreddits"]:
                    try:
                        got = rs.fetch_arctic_since(cfg, sess, sub, a.after)
                    except Exception as e:
                        ledger.log_access(con, LOG_CYCLE, "arctic_shift", f"posts:{sub}", "error", repr(e))
                        continue
                    ledger.log_access(con, LOG_CYCLE, "arctic_shift", f"posts:{sub}", "ok", f"{len(got)} rows after {a.after}")
                    posts += got
                method_used = method
                break
        except rs.Blocked as e:
            ledger.log_access(con, LOG_CYCLE, method, "posts", "blocked", e)
        except Exception as e:
            ledger.log_access(con, LOG_CYCLE, method, "posts", "error", repr(e))
    if not method_used:
        raise SystemExit("No Reddit access method worked")
    uniq = {p["post_id"]: p for p in posts}
    new = [p for p in uniq.values() if p["post_id"] not in before_ids]
    drop = {"score": 0, "short": 0, "removed": 0}
    cand = []
    for p in new:
        if p["selftext"] in ("[removed]", "[deleted]"):
            drop["removed"] += 1
        elif len(p["selftext"]) < rc["min_selftext_chars"]:
            drop["short"] += 1
        elif p["score"] < rc["min_score"]:
            drop["score"] += 1
        else:
            cand.append(p)
    cand.sort(key=lambda p: -p["score"])
    comments, errors = [], []
    for p in cand[: rc["max_posts_for_comments"]]:
        try:
            comments += rs.fetch_arctic_comments(cfg, sess, p)
        except Exception as e:
            errors.append(f"comments:{p['post_id']}: {e!r}")
            ledger.log_access(con, LOG_CYCLE, "arctic_shift", f"comments:{p['post_id']}", "error", repr(e))
    rs.store(con, cand, comments)
    out = ROOT / "data" / "reddit"
    stamp = time.strftime("%Y%m%d")
    with open(out / f"posts_since_{a.after}_{stamp}.jsonl", "w") as f:
        for p in sorted(uniq.values(), key=lambda p: p["created_utc"]):
            f.write(json.dumps(p) + "\n")
    with open(out / f"comments_since_{a.after}_{stamp}.jsonl", "w") as f:
        for c in comments:
            f.write(json.dumps(c) + "\n")
    n_ideas_before = con.execute("SELECT COUNT(*) c FROM ideas").fetchone()["c"]
    stats = rule_parser.build_ideas(con, LOG_CYCLE, post_ids=[p["post_id"] for p in cand])
    n_ideas_after = con.execute("SELECT COUNT(*) c FROM ideas").fetchone()["c"]
    ids = ["RQ-" + p["post_id"] for p in cand]
    new_ideas = [dict(r) for r in con.execute(
        f"SELECT idea_id, family_id, summary, source_url, publication_date, claimed_market, claimed_timeframe, "
        f"testability_score, duplicate_of, missing_or_ambiguous, source_says_json, flags_json FROM ideas "
        f"WHERE idea_id IN ({','.join('?' * len(ids))}) ORDER BY testability_score DESC", ids)] if ids else []
    tested = {r["family_id"] for r in con.execute("SELECT DISTINCT family_id FROM trials")}
    ranking = {}
    for mid in ("crypto", "futures"):
        cm = resolve_market(cfg, mid)
        rk, _, hits = rule_parser.rank_families_for_market(con, cm.get("idea_match") or {}, 5)
        hit_ids = {h["idea_id"] for h in hits}
        for r in rk:
            r["tested_in_market"] = sorted(f for f in tested if f.startswith(mid + ".") and
                                           f.split(".", 1)[1].split("_v")[0] == r["family_id"])
            r["new_ideas_matching_market"] = sum(1 for i in new_ideas if i["family_id"] == r["family_id"]
                                                 and i["idea_id"] in hit_ids and not i["duplicate_of"])
        ranking[mid] = rk
    dates = sorted(p["created_date"] for p in uniq.values())
    summary = {"after": a.after, "requests": sess.n_requests, "rows": len(posts), "unique": len(uniq),
               "new_vs_cache": len(new), "dropped": drop, "kept": len(cand), "comments": len(comments),
               "comment_errors": errors, "date_range": [dates[0], dates[-1]] if dates else None,
               "per_sub": {s: sum(1 for p in uniq.values() if p["subreddit"].lower() == s.lower()) for s in rc["subreddits"]},
               "parse_stats": stats, "ideas_before": n_ideas_before, "ideas_after": n_ideas_after,
               "new_ideas": new_ideas, "ranking": ranking}
    art = ROOT / "artifacts" / "discovery_20261118"
    art.mkdir(parents=True, exist_ok=True)
    json.dump(summary, open(art / "summary.json", "w"), indent=2, default=str)
    print(json.dumps({k: v for k, v in summary.items() if k not in ("new_ideas", "ranking")}, default=str, indent=1))


if __name__ == "__main__":
    main()
