"""
run_ci.py — the gate every push has to pass.

    cd backend
    python tests/run_ci.py                 # the suites listed in SUITES
    python tests/run_ci.py --manifest m.json   # another list (used by the self-test)

A suite fails the gate if ANY of these is true, and the reason is printed:

  1. it exits non-zero, or runs past its time limit;
  2. it prints a failure count above zero, whatever its exit code;
  3. it prints fewer checks than its floor, or no count at all;
  4. it tried to reach the network.

Rules 2 and 3 exist because of this week. A suite once printed a check mark the
Windows console could not encode and exited 1 while passing; another passed
while forty of its checks asserted nothing, because a cache made them vacuous.
An exit code alone would have waved the second one through. A floor on the
check count does not prove each check is meaningful, but a suite that silently
stops running most of its checks can no longer pass.

Rule 4 is enforced, not trusted: tests/ci/sitecustomize.py refuses every
outside connection and records the attempt.
"""

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
BACKEND = os.path.dirname(HERE)
NETBLOCK = os.path.join(HERE, "ci")

# (file in tests/, minimum checks it must report, time limit in seconds)
# A floor of 0 means the suite prints no count and is judged on exit code and
# network use alone. Raise a floor when a suite gains checks; lowering one is a
# decision to accept that fewer things are being verified, so say why.
#
# Floors are the counts measured on 2026-09-11 in a clean checkout with the
# network blocked. What is NOT here, and why, is in tests/CI_SUITES.md.
SUITES = [
    ("test_core_properties.py",          81215, 600),
    ("test_new_algorithms_stress.py",    87174, 600),   # +1: db is SQLite, 27 Nov 2026
    ("data_integrity_test.py",             113, 300),
    ("corporate_action_audit_test.py",      66, 120),
    ("bhavcopy_history_test.py",            51, 120),
    ("pit_validation_e2e.py",               65, 300),
    ("corporate_actions_test.py",           58, 120),
    ("parse_subject_test.py",               54, 120),
    ("strategy_version_test.py",            48, 120),
    ("isin_split_diagnostic_test.py",       47, 120),
    ("metric_applicability_test.py",        44, 120),
    ("a5_gate_test.py",                     41, 120),
    ("a5_adjusted_series_test.py",          40, 120),
    ("factor_provenance_test.py",           39, 120),
    ("news_matching_test.py",               77, 120),
    ("piotroski_availability_test.py",      39, 120),
    ("false_zero_recording_test.py",        35, 120),
    ("bounded_cache_test.py",               36, 120),   # +1: db is SQLite, 27 Nov 2026; the 36 it prints (was 35 on a floor of 34)
    ("integrity_evidence_test.py",          34, 120),
    ("adjusted_prices_test.py",             33, 120),
    ("nse_collection_pause_test.py",        36, 120),
    ("lab_findings_test.py",                28, 120),
    ("cycle_audit_test.py",                 30, 120),
    ("db_batch_insert_test.py",             27, 120),
    ("piotroski_bitmap_test.py",            26, 120),
    ("scan_collection_test.py",             25, 120),
    ("cache_gate_test.py",                  24, 120),
    ("optimizer_properties_test.py",        24, 120),
    ("universe_filter_test.py",             44, 120),
    ("nightly_production_check_test.py",    35, 120),
    ("company_info_retry_test.py",          16, 120),   # +1: db is SQLite, 27 Nov 2026
    ("statement_factors_test.py",           21, 120),
    ("unscoreable_reason_test.py",          13, 120),
    ("risk_metrics_test.py",                18, 120),
    ("adjusted_backtest_test.py",           22, 120),
    ("sqlite_local_test.py",                10, 120),
    ("commodity_units_test.py",             10, 60),
    ("swr_cache_test.py",                   15, 60),
    ("strategy_compare_returns_test.py",     5, 60),
    ("bse_collection_pause_test.py",        15, 60),
    ("glossary_test.py",                    23, 60),
    ("correlation_over_time_test.py",       16, 60),
    ("bhavcopy_gap_test.py",                22, 120),
    ("score_cache_test.py",                 21, 120),
    ("identity_resolution_test.py",         18, 120),
    ("provenance_gap_test.py",              18, 120),
    ("unpriced_holdings_test.py",           18, 120),
    ("closes_history_bound_test.py",        17, 120),
    ("pit_validation_test.py",              16, 120),
    ("production_safety_test.py",           15, 120),
    ("piotroski_invariant_test.py",         12, 120),
    ("pit_identity_ab_test.py",             11, 120),
    ("simulator_fresh_db_test.py",          11, 120),
    ("shadowed_import_test.py",              7, 120),
    ("market_validation_audit.py",          99, 120),
    ("market_risk_test.py",                 17, 60),
    ("stock_compare_test.py",               25, 60),
    ("stock_analysis_test.py",              49, 120),
    ("regime_retired_test.py",              11, 60),
    ("v150_fixes_test.py",                  26, 120),   # +1: db is SQLite, 27 Nov 2026
    ("security_names_test.py",              15, 60),
    ("adjustment_orphan_test.py",            4, 60),
    ("rights_adjustment_test.py",            7, 60),
    ("access_control_test.py",              31, 300),   # +1: db is SQLite, 27 Nov 2026
    ("mail_and_limiter_test.py",            52, 300),   # V4-03/14/16 + Codex R1-R7, 18 Nov 2026; +1: db is SQLite, 27 Nov
    ("alerts_consent_test.py",              74, 300),   # V4-04/R4 + V4-02 + not-advice line + review fixes, 19 Nov 2026; +1: db is SQLite, 27 Nov
    ("account_deletion_test.py",            71, 300),   # + not-configured 503 wording, + 'unverified:<id>' rows, 27 Nov 2026
    ("user_write_auth_test.py",            279, 300),   # write gate + aud check; setup limits never refuse a save; id-change caveats; db is SQLite, 27 Nov 2026
    ("missing_price_test.py",               35, 120),   # no buy-price or fixed-USD/INR stand-ins, 27 Nov 2026
    ("sim_write_bounds_test.py",            21, 300),   # snapshot throttle, challenge size and row cap, dot names, 27 Nov 2026
    ("explicit_null_fields_test.py",        17, 300),   # a field that defaults to None takes null (Methods tab 422), 27 Nov 2026
    ("memory_release_test.py",               5,  60),
    ("scan_completeness_test.py",           11, 120),
    ("sentiment_zero_weight_test.py",        9, 120),   # +1: db is SQLite, 27 Nov 2026
    ("sector_map_spec_test.py",             15, 60),
    ("finbert_pin_test.py",                 13, 60),
    ("reparse_external_test.py",             4, 60),
    ("v160_low_risk_test.py",               10, 120),
    ("price_signals_test.py",               11, 600),
    ("thesis_records_test.py",              40, 60),
]
# run_ci_selftest.py is not listed: the workflow runs it as its own step first,
# so a gate that can no longer fail is reported before any suite is trusted.

_COUNT_PATTERNS = [
    # (regex, group for checks, group for failures)
    # "TOTAL CHECKS: N" and named totals such as "MARKET-VALIDATION CHECKS: 99",
    # each followed by "FAILURES: M".
    (re.compile(r"(?:TOTAL|[A-Z][A-Z-]*) CHECKS:\s*([\d,]+)\s*\n?\s*FAILURES:\s*([\d,]+)",
                re.I), 1, 2),
    (re.compile(r"TOTAL:\s*([\d,]+)\s+FAILURES:\s*([\d,]+)", re.I), 1, 2),
    (re.compile(r"passed\s+([\d,]+),\s*failed\s+([\d,]+)", re.I), 1, 2),
]
_FAILURES_ONLY = re.compile(r"FAILURES:\s*([\d,]+)", re.I)


def _int(s):
    return int(s.replace(",", ""))


def parse_counts(text):
    """(checks, failures) from the LAST summary a suite printed; None if absent."""
    best = None
    for rx, gc, gf in _COUNT_PATTERNS:
        for m in rx.finditer(text):
            if best is None or m.start() >= best[0]:
                best = (m.start(), _int(m.group(gc)), _int(m.group(gf)))
    if best:
        return best[1], best[2]
    m = list(_FAILURES_ONLY.finditer(text))
    return (None, _int(m[-1].group(1))) if m else (None, None)


def judge(rc, text, net_events, min_checks, timed_out=False):
    """Every reason this run fails the gate. Empty list means it passes."""
    reasons = []
    if timed_out:
        reasons.append("ran past its time limit")
    elif rc != 0:
        reasons.append(f"exited {rc}")
    checks, failures = parse_counts(text)
    if failures:
        reasons.append(f"reported {failures} failure(s)")
    if min_checks:
        if checks is None:
            reasons.append(f"printed no check count (floor {min_checks:,})")
        elif checks < min_checks:
            reasons.append(f"ran {checks:,} checks, below its floor of {min_checks:,}")
    hosts = sorted({e.split(":", 1)[1] for e in net_events if ":" in e})
    if hosts:
        reasons.append("tried to reach the network: " + ", ".join(hosts[:4]))
    return reasons, checks, failures


def run_suite(path, min_checks, timeout, cwd=BACKEND):
    with tempfile.TemporaryDirectory() as tmp:
        netlog = os.path.join(tmp, "net.log")
        env = dict(os.environ)
        for k in list(env):
            if re.match(r"^(DATABASE_URL|SUPABASE.*|PG(HOST|USER|PASSWORD|DATABASE))$", k):
                env.pop(k)                       # never a production database from CI
        # ...and never one from backend/.env. main.py and 20 modules call
        # load_dotenv(backend/.env) on import, and python-dotenv fills in any key
        # that is missing, so removing DATABASE_URL above did not keep it out. On
        # 27 Nov 2026, on a copy whose backend/.env named a Postgres server, 9 of
        # the 80 suites opened db on it through this gate. Four write test rows
        # through the API (user_write_auth, access_control, mail_and_limiter,
        # alerts_consent), v150_fixes inserts bhavcopy_eod rows, and
        # test_new_algorithms_stress passed anyway. GitHub CI has no .env; a
        # laptop may. PYTHON_DOTENV_DISABLED=1 turns every load_dotenv into a
        # no-op (python-dotenv 1.2.4, the version the production lock pins,
        # honours it). DATABASE_URL="" covers a python-dotenv that does not:
        # load_dotenv never replaces a key that is set, even to "", and db.py
        # reads "" as SQLite. run_ci_selftest.py checks both reach every suite.
        env["PYTHON_DOTENV_DISABLED"] = "1"
        env["DATABASE_URL"] = ""
        env["PYTHONPATH"] = NETBLOCK + os.pathsep + env.get("PYTHONPATH", "")
        env["CI_NET_LOG"] = netlog
        env["PYTHONIOENCODING"] = "utf-8"
        # Each suite gets its own temp dir and its own SQLite data dir. Suites
        # name their scratch databases after themselves under TEMP, and several
        # modules write to the app database, so sharing either would let one
        # suite's leftovers decide whether the next one passes.
        for k in ("TEMP", "TMP", "TMPDIR"):
            env[k] = tmp
        env["QUANT_DATA_DIR"] = env["DATA_DIR"] = os.path.join(tmp, "data")
        t0 = time.time()
        timed_out = False
        try:
            p = subprocess.run([sys.executable, "-u", path], cwd=cwd, env=env,
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                               timeout=timeout)
            rc, out = p.returncode, p.stdout
        except subprocess.TimeoutExpired as e:
            rc, out, timed_out = None, e.stdout or b"", True
        text = out.decode("utf-8", "replace")
        events = open(netlog, encoding="utf-8").read().split() if os.path.exists(netlog) else []
    reasons, checks, failures = judge(rc, text, events, min_checks, timed_out)
    return {"suite": os.path.basename(path), "ok": not reasons, "reasons": reasons,
            "checks": checks, "failures": failures, "seconds": round(time.time() - t0, 1),
            "tail": text[-2500:]}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", help="JSON list of [path, min_checks, timeout]")
    args = ap.parse_args(argv)
    if args.manifest:
        with open(args.manifest, encoding="utf-8") as fh:
            suites = [tuple(s) for s in json.load(fh)]
    else:
        suites = [(os.path.join("tests", f), n, t) for f, n, t in SUITES]
    if not suites:
        print("No suites listed. A gate with nothing in it passes everything, so this fails.")
        return 1

    results = []
    for path, floor, limit in suites:
        r = run_suite(path, floor, limit)
        results.append(r)
        mark = "PASS" if r["ok"] else "FAIL"
        count = f"{r['checks']:,} checks" if r["checks"] is not None else "no count"
        print(f"[{mark}] {r['suite']:<38} {count:>16}  {r['seconds']:>6}s"
              + ("" if r["ok"] else "  <- " + "; ".join(r["reasons"])), flush=True)

    failed = [r for r in results if not r["ok"]]
    total = sum(r["checks"] or 0 for r in results)
    print(f"\n{len(results) - len(failed)} of {len(results)} suites passed; "
          f"{total:,} checks counted.")
    for r in failed:
        print(f"\n----- {r['suite']}: {'; '.join(r['reasons'])} -----\n{r['tail']}")
        # Also as a GitHub annotation. A run's log needs a sign-in to read, but
        # its annotations are public, so the failing suite and its last lines
        # can be read without one (CI was red for days in Nov 2026 with nobody
        # able to see why).
        if os.environ.get("GITHUB_ACTIONS"):
            last = "\n".join(str(r["tail"]).strip().splitlines()[-15:])
            msg = f"{'; '.join(r['reasons'])}\n{last}"
            msg = msg.replace("%", "%25").replace("\r", "").replace("\n", "%0A")
            print(f"::error title={r['suite']} failed::{msg}", flush=True)

    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as fh:
            fh.write("| Suite | Result | Checks | Seconds |\n|---|---|---:|---:|\n")
            for r in results:
                res = "pass" if r["ok"] else "**FAIL** — " + "; ".join(r["reasons"])
                fh.write(f"| {r['suite']} | {res} | "
                         f"{r['checks'] if r['checks'] is not None else '—'} | {r['seconds']} |\n")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
