"""
account_deletion_test.py — DELETE /me/account erases one user and nobody else.

  1. every table that holds a user_id column is covered by USER_TABLES, so a
     new per-user table that nobody added to the deletion fails here;
  2. a signed-in user's rows go in every table, including thesis revisions
     reached through their theses; another user's identical rows stay; so do
     the rows the user saved under "unverified:<id>" while their sign-in could
     not be verified (review round 2, 27 Nov 2026), and nobody else's;
  3. anonymous ('public') and unverified callers cannot delete anything (401),
     a server with no token verification refuses everyone and says it is the
     cause (503, never "Sign in"), and the route refuses without
     {"confirm": "DELETE"};
  4. the Postgres cursor wrapper exposes rowcount (its absence made opt-out,
     share revoke and watchlist/holding removal return 500 after saving).

Offline: temporary SQLite, no network.

    cd backend && python tests/account_deletion_test.py
"""
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "modules"))
sys.path.insert(0, os.path.join(HERE, ".."))
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

TMP = tempfile.mkdtemp(prefix="account_deletion_")
os.environ["QUANT_DATA_DIR"] = TMP
os.environ.pop("DATABASE_URL", None)

PASS = FAIL = 0


def ok(cond, label, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  PASS  {label}")
    else:
        FAIL += 1
        print(f"  FAIL  {label}  {detail}")


import db                                   # noqa: E402
import account_deletion as ad               # noqa: E402
import auth                                 # noqa: E402

# Deletion now refuses unless token verification is configured (27 Nov 2026).
# Offline there is no SUPABASE_URL / SUPABASE_JWT_SECRET, so stand it in here;
# section 3 checks the refusal with it switched off.
_real_verification_configured = auth._verification_configured
auth._verification_configured = lambda: True

A, B = "11111111-aaaa-4aaa-8aaa-111111111111", "22222222-bbbb-4bbb-8bbb-222222222222"

# db copies an existing local database into the data dir once, so the temp
# file may already hold these tables. Reset them -- only ever inside TMP.
assert str(db._SQLITE_PATH).startswith(TMP), db._SQLITE_PATH
conn = db.get_conn()
for table, _ in ad.USER_TABLES:
    conn.execute(f"DROP TABLE IF EXISTS {table}")
    if table == "thesis_revisions":
        conn.execute("CREATE TABLE thesis_revisions (id INTEGER PRIMARY KEY, thesis_id INTEGER, reasons TEXT)")
    elif table == "theses":
        conn.execute("CREATE TABLE theses (id INTEGER PRIMARY KEY, user_id TEXT, ticker TEXT)")
    else:
        conn.execute(f"CREATE TABLE {table} (id INTEGER PRIMARY KEY, user_id TEXT, v TEXT)")
for uid, tid in ((A, 1), (B, 2)):
    conn.execute("INSERT INTO theses (id, user_id, ticker) VALUES (?, ?, 'TCS')", (tid, uid))
    conn.execute("INSERT INTO thesis_revisions (thesis_id, reasons) VALUES (?, 'r1')", (tid,))
    conn.execute("INSERT INTO thesis_revisions (thesis_id, reasons) VALUES (?, 'r2')", (tid,))
    for table, _ in ad.USER_TABLES:
        if table not in ("theses", "thesis_revisions"):
            conn.execute(f"INSERT INTO {table} (user_id, v) VALUES (?, 'x')", (uid,))
conn.commit()
conn.close()

# The alerts job's per-user history lives in the server's local SQLite file,
# outside USER_TABLES (19 Nov 2026). Seed one row each for A and B.
import alerts                               # noqa: E402
assert str(alerts._DB_PATH).startswith(TMP), alerts._DB_PATH
alerts._init_alert_log()
for uid in (A, B):
    alerts._mark_alerted(uid, "INFY.NS")


def _alert_rows(uid):
    import sqlite3
    c = sqlite3.connect(alerts._DB_PATH)
    try:
        return c.execute("SELECT COUNT(*) FROM alert_log_user WHERE user_id = ?", (uid,)).fetchone()[0]
    finally:
        c.close()


print("\n1. COVERAGE: every per-user table is in the deletion")
# The production schema's user_id tables (Supabase, 2026-10-29). A new one must
# be added both here and to USER_TABLES.
PROD_USER_ID_TABLES = {"portfolio_holdings", "portfolios", "product_events", "shared_portfolios",
                       "sim_positions", "sim_snapshots", "simulations", "theses",
                       "user_emails", "watchlist",
                       # created by user_prefs at runtime from the 19 Nov 2026 alerts opt-in
                       "alert_emails"}
covered = {t for t, _ in ad.USER_TABLES}
ok(PROD_USER_ID_TABLES <= covered, "all production user_id tables are deleted",
   str(PROD_USER_ID_TABLES - covered))
ok("thesis_revisions" in covered, "thesis revisions (linked by thesis_id) are deleted")

print("\n2. ONE USER IS ERASED, THE OTHER IS UNTOUCHED")
r = ad.delete_account(A)
ok(r.get("status") == "deleted", "delete_account returns deleted", str(r))
ok(r["rows_deleted"].get("thesis_revisions") == 2, "both of A's thesis revisions deleted", str(r))
conn = db.get_conn()
for table, where in ad.USER_TABLES:
    a_left = conn.execute(f"SELECT COUNT(*) FROM {table} WHERE {where}", (A,)).fetchone()[0]
    b_left = conn.execute(f"SELECT COUNT(*) FROM {table} WHERE {where}", (B,)).fetchone()[0]
    ok(a_left == 0, f"{table}: none of A's rows remain", str(a_left))
    ok(b_left >= 1, f"{table}: B's rows remain", str(b_left))
conn.close()
ok(r["rows_deleted"].get("alert_log_user") == 1 and _alert_rows(A) == 0,
   "A's alert history (local alert_log_user) is deleted", str(r["rows_deleted"].get("alert_log_user")))
ok(_alert_rows(B) == 1, "B's alert history remains")

# A user's saves while their token could not be verified are keyed
# "unverified:<id>" (auth._decode): on the production image, possibly every
# ES256 sign-in until `cryptography` is installed. The erasure used to report
# "deleted" and leave every one of them (wrap-up review round 2, 27 Nov 2026).
C = "33333333-cccc-4ccc-8ccc-333333333333"
C_UNV, B_UNV = f"unverified:{C}", f"unverified:{B}"
conn = db.get_conn()
conn.execute("INSERT INTO theses (id, user_id, ticker) VALUES (3, ?, 'INFY')", (C_UNV,))
conn.execute("INSERT INTO thesis_revisions (thesis_id, reasons) VALUES (3, 'r1')")
conn.execute("INSERT INTO theses (id, user_id, ticker) VALUES (4, ?, 'INFY')", (B_UNV,))
conn.execute("INSERT INTO thesis_revisions (thesis_id, reasons) VALUES (4, 'r1')")
for table, _ in ad.USER_TABLES:
    if table not in ("theses", "thesis_revisions"):
        for uid in (C, C_UNV, B_UNV):
            conn.execute(f"INSERT INTO {table} (user_id, v) VALUES (?, 'x')", (uid,))
conn.commit()
conn.close()
r = ad.delete_account(C)
ok(r.get("status") == "deleted" and r["rows_deleted"].get("watchlist") == 2
   and r["rows_deleted"].get("thesis_revisions") == 1,
   "the counts include what was saved under 'unverified:<id>'", str(r))
conn = db.get_conn()
for table, where in ad.USER_TABLES:
    c_left = sum(conn.execute(f"SELECT COUNT(*) FROM {table} WHERE {where}", (u,)).fetchone()[0]
                 for u in (C, C_UNV))
    other = conn.execute(f"SELECT COUNT(*) FROM {table} WHERE {where}", (B_UNV,)).fetchone()[0]
    ok(c_left == 0, f"{table}: none of C's rows remain, 'unverified:' ones included", str(c_left))
    ok(other >= 1, f"{table}: another user's 'unverified:' rows remain", str(other))
conn.close()

print("\n3. ANONYMOUS, UNVERIFIED AND UNCONFIRMED CALLS ARE REFUSED")
for uid in ("public", f"unverified:{B}", ""):
    ok("error" in ad.delete_account(uid), f"delete_account({uid!r}) refused")
r = ad.delete_account("public")
ok(r.get("status") == 401 and r.get("error") == "Sign in to delete your account.",
   "an anonymous caller is told to sign in (401)", str(r))
r = ad.delete_account(f"unverified:{B}")
ok(r.get("status") == 401 and "could not be verified" in r.get("error", ""),
   "an unverified sign-in is told it could not be verified (401)", str(r))
# Without verification the id is the token's UNVERIFIED sub, so a forged token
# could name B. Deletion must fail closed then, and say the server is the cause:
# it used to say "Sign in to delete your account." (wrap-up review, 27 Nov 2026).
auth._verification_configured = lambda: False
r = ad.delete_account(B)
ok("error" in r, "delete_account(B) refused while verification is not configured")
ok(r.get("status") == 503 and "not fully set up" in r.get("error", "")
   and "contact support" in r.get("error", "") and "Sign in" not in r.get("error", ""),
   "  ...as 503 'not fully set up ... contact support', not 'Sign in'", str(r))
auth._verification_configured = _real_verification_configured
ok(ad.deletable(B) == _real_verification_configured(),
   "deletable() follows the real verification setting")
auth._verification_configured = lambda: True
conn = db.get_conn()
ok(conn.execute("SELECT COUNT(*) FROM watchlist WHERE user_id = ?", (B,)).fetchone()[0] == 1,
   "B still intact after refused calls")
conn.close()

from fastapi import HTTPException            # noqa: E402
import types                                  # noqa: E402


class _Stub(types.ModuleType):               # keep main's import offline (no FinBERT, no network)
    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return lambda *a, **k: None


sys.modules["sentiment"] = _Stub("sentiment")
sys.modules["news"] = _Stub("news")
try:
    import main
    route = main.me_delete_account
    for body in ({}, {"confirm": "delete"}, None):
        try:
            route(body, user_id=B, authorization=None)
            ok(False, f"route refuses body {body!r}")
        except HTTPException as e:
            ok(e.status_code == 400, f"route refuses body {body!r} with 400", str(e.status_code))
    try:
        route({"confirm": "DELETE"}, user_id="public", authorization=None)
        ok(False, "route refuses anonymous caller")
    except HTTPException as e:
        ok(e.status_code == 401, "route refuses anonymous caller with 401", str(e.status_code))
    auth._verification_configured = lambda: False
    try:
        route({"confirm": "DELETE"}, user_id=B, authorization=None)
        ok(False, "route refuses while verification is not configured")
    except HTTPException as e:
        ok(e.status_code == 503 and "not fully set up" in str(e.detail),
           "route refuses while verification is not configured with 503 and the server as the cause",
           f"{e.status_code} {e.detail}")
    finally:
        auth._verification_configured = lambda: True
except ImportError as e:
    ok(False, "main imports offline", str(e))

print("\n4. POSTGRES CURSOR WRAPPER HAS rowcount")
ok(isinstance(getattr(db._PgCursor, "rowcount", None), property), "_PgCursor.rowcount is a property")


class _Cur:
    rowcount = 3
ok(db._PgCursor(_Cur(), None).rowcount == 3, "_PgCursor.rowcount passes the driver's value through")

print(f"\nTOTAL: {PASS + FAIL}  FAILURES: {FAIL}")
sys.exit(1 if FAIL else 0)
