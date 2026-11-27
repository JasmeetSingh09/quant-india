"""
sim_write_bounds_test.py — what an anonymous caller can make the simulator
store is bounded (wrap-up review round 2, 27 Nov 2026).

  1. a P&L read saves a value-chart snapshot at most once per simulation per
     simulator.SNAPSHOT_EVERY. Every caller of get_simulation_pnl saves one,
     and GET /simulator/realtime/{name} needs no sign-in, so polling it grew
     sim_snapshots without bound, the shared "public" simulations included;
  2. a weekly-challenge answer (public by design) is stored only up to
     CHALLENGE_PICK_MAX_CHARS; the request body had no limit at all; and at
     most CHALLENGE_ENTRIES_MAX answers are kept, past which one is still
     marked but not stored;
  3. a simulation cannot be named "." or "..": a browser resolves those out of
     the URL, so it could be listed but never opened, shared or deleted.

Offline: temporary SQLite, live prices replaced, no network, no model.

    cd backend && python tests/sim_write_bounds_test.py
"""
import os
import sys
import tempfile
import types
from datetime import datetime, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
BACKEND = os.path.join(HERE, "..")
sys.path.insert(0, os.path.join(BACKEND, "modules"))
sys.path.insert(0, BACKEND)
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

TMP = tempfile.mkdtemp(prefix="sim_write_bounds_")
os.environ["QUANT_DATA_DIR"] = TMP
for k in ("DATABASE_URL", "ADMIN_TOKEN", "ADMIN_USER_IDS", "SUPABASE_URL", "SUPABASE_JWT_SECRET"):
    os.environ.pop(k, None)


class _Stub(types.ModuleType):       # keep main's import offline (no FinBERT, no news fetch)
    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return lambda *a, **k: None


sys.modules["sentiment"] = _Stub("sentiment")
sys.modules["news"] = _Stub("news")

import db                       # noqa: E402
import simulator as S           # noqa: E402
import rate_limit               # noqa: E402
import main as M                # noqa: E402
from fastapi.testclient import TestClient   # noqa: E402

assert str(db._SQLITE_PATH).startswith(TMP), db._SQLITE_PATH
rate_limit.check = lambda request: None
client = TestClient(M.app)

# Prices, splits and dividends are not under test: fixed, offline answers.
S._live_price = lambda t: 110.0
S._split_factor_since = lambda t, d: 1.0
S._dividends_since = lambda t, d, u: 0.0

PASS, FAIL = [], []


def ok(cond, label, detail=""):
    (PASS if cond else FAIL).append(label)
    print(f"  [{'ok  ' if cond else 'FAIL'}] {label}" + (f"  {detail}" if detail else ""))


def snapshots(name, user_id):
    conn = db.get_conn()
    try:
        return conn.execute("SELECT COUNT(*) FROM sim_snapshots WHERE sim_name = ? AND user_id = ?",
                            (name, user_id)).fetchone()[0]
    finally:
        conn.close()


def age_snapshots(name, user_id, by):
    """Move every stored snapshot of one simulation `by` into the past, in the
    database and in the module's record of the last one saved."""
    conn = db.get_conn()
    try:
        rows = conn.execute("SELECT id, snapshot_at FROM sim_snapshots WHERE sim_name = ? AND user_id = ?",
                            (name, user_id)).fetchall()
        for rid, at in rows:
            conn.execute("UPDATE sim_snapshots SET snapshot_at = ? WHERE id = ?",
                         ((datetime.fromisoformat(at) - by).isoformat(), rid))
        conn.commit()
    finally:
        conn.close()
    last = S._LAST_SNAPSHOT.get((user_id, name))
    if last is not None:
        S._LAST_SNAPSHOT[(user_id, name)] = last - by


S._init_db()
conn = db.get_conn()
for uid, name in (("public", "PubSim"), ("someone", "Mine")):
    conn.execute("INSERT INTO simulations (user_id, name, initial_value, started_at) VALUES (?, ?, 100000, ?)",
                 (uid, name, "2026-11-01T09:15:00"))
    conn.execute("INSERT INTO sim_positions (user_id, sim_name, ticker, company_name, allocation_pct, units, "
                 "entry_price, entry_value, entry_date) VALUES (?, ?, 'TCS.NS', 'TCS', 100, 909.09, 110, 100000, "
                 "'2026-11-01')", (uid, name))
conn.commit()
conn.close()

print("\n1. A P&L READ SAVES AT MOST ONE SNAPSHOT PER SIMULATION PER WINDOW")
ok(S.SNAPSHOT_EVERY == timedelta(minutes=5), "the window is 5 minutes", S.SNAPSHOT_EVERY)
for _ in range(20):
    r = client.get("/simulator/realtime/PubSim")
ok(r.status_code == 200 and snapshots("PubSim", "public") == 1,
   "20 anonymous polls of a shared 'public' simulation add one snapshot, not 20",
   (r.status_code, snapshots("PubSim", "public")))
ok(r.json().get("total_value") is not None or r.json().get("total_pnl_pct") is not None,
   "  ...and every poll still answers with the live P&L", list(r.json())[:6])
S.get_simulation_pnl("Mine", user_id="someone")
S.get_simulation_pnl("Mine", user_id="someone")
ok(snapshots("Mine", "someone") == 1, "the window is per simulation: another one gets its own first snapshot")
age_snapshots("PubSim", "public", timedelta(minutes=6))
client.get("/simulator/realtime/PubSim")
client.get("/simulator/realtime/PubSim")
ok(snapshots("PubSim", "public") == 2, "once the window has passed, the next read saves the next point",
   snapshots("PubSim", "public"))
age_snapshots("PubSim", "public", timedelta(minutes=4))
client.get("/simulator/realtime/PubSim")
ok(snapshots("PubSim", "public") == 2, "  ...and not before (4 minutes is inside the window)",
   snapshots("PubSim", "public"))
r = client.get("/simulator/realtime/PubSim/history")
ok(r.status_code == 200 and len(r.json().get("snapshots", [])) == 2, "the value chart reads the saved points",
   (r.status_code, r.text[:120]))
S._LAST_SNAPSHOT.clear()                 # as after a restart: only the stored stamps are known
client.get("/simulator/realtime/PubSim")
ok(snapshots("PubSim", "public") == 2, "after a restart the stored stamp still holds the window",
   snapshots("PubSim", "public"))
conn = db.get_conn()
conn.execute("INSERT INTO sim_snapshots (user_id, sim_name, snapshot_at, total_value, pnl_pct) "
             "VALUES ('public', 'PubSim', 'not-a-date', 1, 0)")
conn.commit()
conn.close()
S._LAST_SNAPSHOT.clear()
before = snapshots("PubSim", "public")
S.get_simulation_pnl("PubSim", user_id="public")
ok(snapshots("PubSim", "public") == before + 1, "an unreadable stored stamp never stops the chart")
S.get_simulation_pnl("PubSim", user_id="public")
ok(snapshots("PubSim", "public") == before + 1, "  ...and the window holds again from the point just saved")
ok(S.delete_simulation("Mine", user_id="someone").get("status") == "deleted"
   and ("someone", "Mine") not in S._LAST_SNAPSHOT,
   "deleting a simulation forgets its window, so a new one of that name charts at once")

print("\n2. A CHALLENGE ANSWER IS STORED ONLY UP TO A SANE SIZE, AND ONLY SO MANY")


def entries():
    conn = db.get_conn()
    try:
        return conn.execute("SELECT COUNT(*) FROM challenge_entries").fetchone()[0]
    finally:
        conn.close()


n0 = entries()
r = client.post("/simulator/challenge/submit", json={"challenge_id": "macro_event", "user_pick": {"sector": "IT"}})
ok(r.status_code == 200 and entries() == n0 + 1, "a real answer is still stored and answered", (r.status_code, r.text[:100]))
big = {"sector": "x" * (S.CHALLENGE_PICK_MAX_CHARS + 1)}
r = client.post("/simulator/challenge/submit", json={"challenge_id": "macro_event", "user_pick": big})
ok(r.status_code == 400 and "too long" in r.json().get("detail", "") and entries() == n0 + 1,
   "an oversized answer is refused (400) and nothing is stored", (r.status_code, r.text[:100]))
r = client.post("/simulator/challenge/submit", json={"challenge_id": "nope", "user_pick": {"sector": "IT"}})
ok(r.status_code == 400 and entries() == n0 + 1, "an unknown challenge still stores nothing", r.status_code)

# The row cap: a script looping this route used to grow the table without end.
ok(S.CHALLENGE_ENTRIES_MAX >= 10_000, "the cap leaves room for years of real answers", S.CHALLENGE_ENTRIES_MAX)
_cap = S.CHALLENGE_ENTRIES_MAX
try:
    S.CHALLENGE_ENTRIES_MAX = entries() + 2
    stored = []
    for _ in range(5):
        r = client.post("/simulator/challenge/submit", json={"challenge_id": "macro_event", "user_pick": {"sector": "IT"}})
        stored.append((r.status_code, r.json().get("stored"), bool(r.json().get("feedback", {}).get("message"))))
    ok(entries() == S.CHALLENGE_ENTRIES_MAX, "five answers against room for two: two are kept, no more",
       (entries(), S.CHALLENGE_ENTRIES_MAX))
    ok(stored == [(200, True, True)] * 2 + [(200, False, True)] * 3,
       "  ...and every one is still answered, saying whether it was kept", stored)
finally:
    S.CHALLENGE_ENTRIES_MAX = _cap

print("\n3. A SIMULATION CANNOT BE NAMED '.' OR '..'")
for bad in (".", "..", " .. "):
    r = S.start_simulation(bad, {"TCS.NS": 100})
    ok("'.' or '..'" in r.get("error", ""), f"start_simulation({bad!r}) is refused", r)
r = S.start_simulation("...", {"NOT_A_TICKER": 100})
ok("Unsupported ticker" in r.get("error", ""), "'...' is an ordinary name (the check stops only dot segments)", r)

print("\n" + "=" * 60)
print(f"passed {len(PASS)}, failed {len(FAIL)}")
for f in FAIL:
    print(f"  FAILED: {f}")
sys.exit(1 if FAIL else 0)
