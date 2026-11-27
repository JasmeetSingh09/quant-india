"""
user_write_auth_test.py — no anonymous caller, and no token that fails a check
this server can make, may change stored data; a limit in the server's own
setup never stops a signed-in user saving (wrap-up review, 27 Nov 2026; round 2).

Before, every per-user write route took Depends(current_user_id), which answers
"public" for a caller with no token and "unverified:<sub>" for one whose token
fails verification, and the routes accepted both: any API caller could fill or
empty the shared anonymous watchlist, portfolio and simulations, and a forged
token could write under any "unverified:" id. The JWT audience was decoded
but never checked. Round 1 of the fix also refused every caller the server
could not verify, which on the production image (no `cryptography`, ES256
tokens) would have been every signed-in user.

  1. POLICY: every write route that takes the caller's identity goes through
     require_user_id or require_mail_identity, or is listed here with the
     reason it stores nothing of the caller's; a new user write route on plain
     current_user_id fails, and every gated route is exercised in section 3;
  2. real rows: anonymous and forged callers can neither add to nor remove
     from the shared "public" data; a verified caller's rows land under its id;
     on the production setup (ES256 tokens, no `cryptography`) a signed-in
     user still saves, under the id their reads use (review round 2: the first
     version of this gate refused them all with 503); with nothing configured,
     a user who opted in earlier can still opt out of the alert mail;
  3. every gated route, called for real: no token, a forged, an expired, a
     wrong-audience, a no-audience and a junk token all get 401 with a clear
     detail and the handler never runs; a verified caller reaches it under its
     own id; with no verification configured, a token's raw `sub` reaches it
     (the stopgap, as before) and no token is still a 401;
  4. the server's own limits never refuse a write: a token type it cannot
     check (ES256 without `cryptography`, HS256 without the secret) reaches the
     handler under "unverified:<sub>"; an unreachable key server is a 503 "try
     again"; a bad ES256 token where it CAN be checked is still a 401;
  5. the audience is checked on every path that verifies: ids, the rate
     limiter, admin, product events and mail;
  6. reads did not change: anonymous GETs of the watchlist, portfolio,
     simulations, saved portfolios and preferences, a share link opened with
     no account, and GET /;
  7. account deletion says what is wrong: 401 "Sign in to delete your
     account." / "could not be verified", and 503 "not fully set up ...
     contact support" when the server cannot verify sign-ins, never "Sign in";
     a verified deletion also erases what was saved under "unverified:<sub>";
  8. GET / warns about every kind of token it cannot verify (no
     `cryptography`, no SUPABASE_URL, no secret), never shows a secret, and
     shows no warning only when every kind can be checked; each warning says
     that fixing it hides what those users saved as "unverified:<id>";
  9. backend/.env.example lists every environment variable the backend reads,
     with empty values, and nothing it does not read; it and render.yaml say
     what installing `cryptography` does to saved rows, and .env.example that
     GET / cannot spot a wrong secret.

Offline: temporary SQLite, no network (the key server is replaced), no model.

    cd backend && python tests/user_write_auth_test.py
"""
import base64
import glob
import json
import os
import re
import secrets
import sys
import tempfile
import time
import types

HERE = os.path.dirname(os.path.abspath(__file__))
BACKEND = os.path.join(HERE, "..")
sys.path.insert(0, os.path.join(BACKEND, "modules"))
sys.path.insert(0, BACKEND)
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

TMP = tempfile.mkdtemp(prefix="user_write_auth_")
os.environ["QUANT_DATA_DIR"] = TMP
# "" rather than removed: main.py and most modules call load_dotenv(backend/.env)
# on import, and python-dotenv fills in a missing key but keeps one set to "".
# Removed, DATABASE_URL came back from a local backend/.env and db opened that
# database, where this suite's test rows would land (shown on a copy, 27 Nov
# 2026). db is imported first and checked before any test runs.
os.environ["DATABASE_URL"] = ""
for k in ("ADMIN_TOKEN", "ADMIN_USER_IDS", "SUPABASE_URL"):
    os.environ.pop(k, None)
TEST_SECRET = "user-write-auth-test-secret-" + secrets.token_hex(16)
os.environ["SUPABASE_JWT_SECRET"] = TEST_SECRET     # read by auth at import


class _Stub(types.ModuleType):       # keep main's import offline (no FinBERT, no news fetch)
    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return lambda *a, **k: None


sys.modules["sentiment"] = _Stub("sentiment")
sys.modules["news"] = _Stub("news")

import db                       # noqa: E402  (first: before anything loads backend/.env)
import jwt                      # noqa: E402
import auth                     # noqa: E402
import rate_limit               # noqa: E402
import main as M                # noqa: E402
import simulator                # noqa: E402
import share                    # noqa: E402
import thesis_records           # noqa: E402
import user_prefs               # noqa: E402
import alerts                   # noqa: E402
import watchlist                # noqa: E402
import portfolio_tracker        # noqa: E402
import strategy_version         # noqa: E402
from fastapi import HTTPException            # noqa: E402
from fastapi.routing import APIRoute         # noqa: E402
from fastapi.testclient import TestClient    # noqa: E402

rate_limit.check = lambda request: None      # measure access control, not throttling
client = TestClient(M.app)

PASS, FAIL = [], []


def ok(cond, label, detail=""):
    (PASS if cond else FAIL).append(label)
    print(f"  [{'ok  ' if cond else 'FAIL'}] {label}" + (f"  {detail}" if detail else ""))


# The assert that stood here checked only db._SQLITE_PATH, which db also sets
# when it is on Postgres, so it would have let the suite run there. This stops
# before any row is written.
ok(not db.IS_POSTGRES and str(db._SQLITE_PATH).startswith(TMP),
   "db is this suite's temporary SQLite, not a database named by DATABASE_URL or backend/.env",
   f"{db.backend_name()}: {db._SQLITE_PATH}")
if FAIL:
    print(f"passed {len(PASS)}, failed {len(FAIL)}")
    sys.exit("Stopped before any check could write its test rows to that database.")


ME = "aaaaaaaa-1111-4111-8111-111111111111"       # a verified user in this test
REF = auth.REFUSALS


def token(sub, secret=TEST_SECRET, exp_in=600, aud="authenticated", **claims):
    c = {"sub": sub, "exp": int(time.time()) + exp_in, **claims}
    if aud is not None:
        c["aud"] = aud
    return jwt.encode(c, secret, algorithm="HS256")


def bearer(t):
    return {"Authorization": "Bearer " + t}


def _b64(raw):
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def es256_shaped(sub):
    """A token that SAYS it is ES256, with a junk signature. Whether this server
    can check that kind of token at all is what decides 401 against 503."""
    head = _b64(json.dumps({"alg": "ES256", "typ": "JWT", "kid": "test-key"}).encode())
    body = _b64(json.dumps({"sub": sub, "aud": "authenticated",
                            "exp": int(time.time()) + 600}).encode())
    return f"{head}.{body}.{_b64(b'x' * 64)}"


def detail(r):
    try:
        return r.json().get("detail")
    except Exception:
        return r.text[:120]


def count(table, user_id):
    conn = db.get_conn()
    try:
        return conn.execute(f"SELECT COUNT(*) FROM {table} WHERE user_id = ?", (user_id,)).fetchone()[0]
    finally:
        conn.close()


class _KeyServer:
    """Stands in for PyJWKClient, so no check ever reaches the network."""
    def __init__(self, error):
        self.error = error

    def get_signing_key_from_jwt(self, token):
        raise self.error


# Every route behind require_user_id: (method, route path, concrete path, JSON
# body, query params, the function the handler hands the work to).
WRITES = [
    ("POST", "/theses", "/theses", {"ticker": "TCS.NS"}, None, "create"),
    ("POST", "/theses/{thesis_id}/revisions", "/theses/1/revisions", {"what_changed": "x"}, None, "revise"),
    ("POST", "/theses/{thesis_id}/close", "/theses/1/close", {"reason": "x"}, None, "close"),
    ("DELETE", "/theses/{thesis_id}", "/theses/1", None, None, "delete"),
    ("POST", "/watchlist/add", "/watchlist/add", {"ticker": "INFY.NS", "price_alert_pct": 5}, None,
     "add_to_watchlist"),
    ("DELETE", "/watchlist/remove", "/watchlist/remove", None, {"ticker": "INFY.NS"}, "remove_from_watchlist"),
    ("POST", "/simulator/realtime/start", "/simulator/realtime/start",
     {"name": "s1", "holdings": {"TCS.NS": 100}}, None, "start_simulation"),
    ("POST", "/simulator/realtime/{name}/add", "/simulator/realtime/s1/add",
     {"ticker": "INFY.NS", "amount": 1000}, None, "add_position"),
    ("POST", "/simulator/realtime/{name}/remove", "/simulator/realtime/s1/remove",
     {"ticker": "INFY.NS"}, None, "remove_position"),
    ("DELETE", "/simulator/realtime/{name}", "/simulator/realtime/s1", None, None, "delete_simulation"),
    ("POST", "/simulator/realtime/{name}/deposit", "/simulator/realtime/s1/deposit", {"amount": 100}, None,
     "deposit"),
    ("POST", "/simulator/realtime/{name}/withdraw", "/simulator/realtime/s1/withdraw", {"amount": 100}, None,
     "withdraw"),
    ("POST", "/simulator/realtime/{name}/buy", "/simulator/realtime/s1/buy",
     {"ticker": "INFY.NS", "amount": 100}, None, "buy_from_cash"),
    ("POST", "/simulator/portfolio/save", "/simulator/portfolio/save",
     {"name": "p1", "holdings": {"TCS.NS": 100}}, None, "save_portfolio"),
    ("POST", "/portfolio/add", "/portfolio/add", {"ticker": "TCS.NS", "quantity": 1, "buy_price": 100}, None,
     "add_holding"),
    ("DELETE", "/portfolio/remove", "/portfolio/remove", None, {"id": 1}, "remove_holding"),
    ("POST", "/share/create", "/share/create", {"sim_name": "s1"}, None, "create_share"),
    ("POST", "/share/revoke", "/share/revoke", {"sim_name": "s1"}, None, "revoke_share"),
    ("DELETE", "/me/alert-pref", "/me/alert-pref", None, None, "alert_opt_out"),
    ("DELETE", "/me/email-pref", "/me/email-pref", None, None, "opt_out"),
]

# POST routes that take the caller's identity but store nothing of theirs.
NOT_STORING = {
    ("POST", "/portfolio/advise"):
        "computes advice; advice_log keeps only a hash of (holdings, id), never either",
    ("POST", "/digest/preview"):
        "builds the caller's weekly digest without sending or saving it",
    ("POST", "/events/track"):
        "answers everyone, stores only for a verified 18+ account (events_allowed)",
}
# Refused in its own words by the handler (account_deletion.refusal); section 7.
OWN_WORDING = {("DELETE", "/me/account")}


def dep_calls(route):
    seen, stack = set(), [route.dependant]
    while stack:
        d = stack.pop()
        if d.call is not None:
            seen.add(d.call)
        stack.extend(d.dependencies)
    return seen


print("\n1. POLICY: EVERY USER WRITE ROUTE GOES THROUGH THE WRITE GATE")
IDENTITY = {auth.current_user_id, auth.current_user_email, auth.require_mail_identity, auth.require_user_id}
STRICT = {auth.require_user_id, auth.require_mail_identity}
routes = [r for r in M.app.routes if isinstance(r, APIRoute)]
writes = [(m, r) for r in routes for m in sorted(r.methods) if m not in ("GET", "HEAD")]
loose, gated = [], set()
for m, r in writes:
    calls = dep_calls(r)
    if not (calls & IDENTITY):
        continue
    key = (m, r.path)
    if auth.require_user_id in calls:
        gated.add(key)
    if not (calls & STRICT) and key not in NOT_STORING and key not in OWN_WORDING:
        loose.append(f"{m} {r.path}")
ok(not loose, "every write route taking the caller's identity goes through the write gate, "
              "or is listed with why it stores nothing", ", ".join(loose))
expected = {(m, rp) for m, rp, *_ in WRITES}
ok(gated == expected, f"the {len(expected)} routes behind require_user_id are exactly the ones exercised below",
   sorted(gated ^ expected))
present = {(m, r.path) for m, r in writes}
ok(set(NOT_STORING) | OWN_WORDING <= present, "every listed exception is a real route",
   sorted((set(NOT_STORING) | OWN_WORDING) - present))
track = next(r for r in routes if r.path == "/events/track")
ok(auth.events_allowed in dep_calls(track), "/events/track stores only through events_allowed")
reads_gated = [r.path for r in routes if "GET" in r.methods and auth.require_user_id in dep_calls(r)]
ok(not reads_gated, "no GET route goes through the write gate: reads behave as before", reads_gated)

print("\n2. REAL ROWS: THE SHARED 'public' DATA CAN NO LONGER BE WRITTEN BY ANY CALLER")
watchlist._init_db()
portfolio_tracker._init_db()
simulator._init_db()
share._init_db()
conn = db.get_conn()
conn.execute("INSERT INTO watchlist (user_id, ticker, added_price, current_price, added_at) "
             "VALUES ('public', 'PUB.NS', 10, 11, '2026-11-01')")
conn.execute("INSERT INTO watchlist (user_id, ticker, added_price, current_price, added_at) "
             "VALUES (?, 'MINE.NS', 10, 11, '2026-11-01')", (ME,))
conn.execute("INSERT INTO portfolio_holdings (user_id, ticker, quantity, buy_price, added_at) "
             "VALUES ('public', 'PUB.NS', 1, 10, '2026-11-01')")
PUB_HOLDING = conn.execute("SELECT id FROM portfolio_holdings WHERE user_id = 'public'").fetchone()[0]
conn.execute("INSERT INTO simulations (user_id, name, initial_value, started_at) VALUES ('public', 'PubSim', 100000, '2026-11-01')")
conn.commit()
conn.close()
forged = bearer(token(ME, secret="forged-" + secrets.token_hex(16)))
save = {"name": "Mine", "holdings": {"TCS.NS": 60, "INFY.NS": 40}}

r = client.post("/simulator/portfolio/save", json=save)
ok(r.status_code == 401 and count("portfolios", "public") == 0,
   "an anonymous save is refused and nothing lands in 'public'", (r.status_code, count("portfolios", "public")))
r = client.post("/simulator/portfolio/save", json=save, headers=forged)
ok(r.status_code == 401 and count("portfolios", f"unverified:{ME}") == 0,
   "a forged token cannot write under 'unverified:<sub>' any more", r.status_code)
r = client.post("/simulator/portfolio/save", json=save, headers=bearer(token(ME)))
ok(r.status_code == 200 and count("portfolios", ME) == 1 and count("portfolios", "public") == 0,
   "a verified save lands under the user's own id", (r.status_code, r.text[:100]))
r = client.delete("/watchlist/remove", params={"ticker": "PUB.NS"})
ok(r.status_code == 401 and count("watchlist", "public") == 1,
   "an anonymous caller cannot empty the shared watchlist", r.status_code)
r = client.delete("/simulator/realtime/PubSim")
ok(r.status_code == 401 and count("simulations", "public") == 1,
   "an anonymous caller cannot delete a shared simulation", r.status_code)
r = client.delete("/portfolio/remove", params={"id": PUB_HOLDING})
ok(r.status_code == 401 and count("portfolio_holdings", "public") == 1,
   "an anonymous caller cannot delete a shared holding", r.status_code)
r = client.delete("/watchlist/remove", params={"ticker": "MINE.NS"}, headers=forged)
ok(r.status_code == 401 and count("watchlist", ME) == 1, "a forged token naming the user removes nothing",
   r.status_code)
r = client.delete("/watchlist/remove", params={"ticker": "MINE.NS"}, headers=bearer(token(ME)))
ok(r.status_code == 200 and count("watchlist", ME) == 0, "the verified user removes their own row",
   (r.status_code, r.text[:100]))

# The production setup (review round 2, 27 Nov 2026): both variables set, no
# `cryptography` in the image, and a project that can issue ES256 tokens. The
# first version of this gate answered every such save with 503, for everyone.
saved = (auth._SUPABASE_URL, auth._jwks_client, auth._asymmetric_supported)
try:
    auth._SUPABASE_URL = "https://example.invalid"
    auth._jwks_client = lambda: _KeyServer(jwt.PyJWKClientError("no key for this token"))
    auth._asymmetric_supported = lambda: False
    es = bearer(es256_shaped(ME))
    ok(auth.current_user_id(es["Authorization"]) == f"unverified:{ME}",
       "production setup: an ES256 sign-in reads as 'unverified:<sub>' here (as before this branch)")
    r = client.post("/simulator/portfolio/save", json=save, headers=es)
    ok(r.status_code == 200 and count("portfolios", f"unverified:{ME}") == 1,
       "production setup: that signed-in user can still save", (r.status_code, r.text[:120]))
    r = client.get("/simulator/portfolios", headers=es)
    ok(r.status_code == 200 and [p.get("name") for p in r.json().get("portfolios", [])] == ["Mine"],
       "  ...and reads it back: the save lands under the id their reads use", (r.status_code, r.text[:120]))
    r = client.delete("/watchlist/remove", params={"ticker": "PUB.NS"}, headers=es)
    ok(count("watchlist", "public") == 1, "  ...and still cannot touch the shared 'public' data", r.status_code)
finally:
    auth._SUPABASE_URL, auth._jwks_client, auth._asymmetric_supported = saved

# Nothing configured, and a user who opted in to alerts while the server still
# verified tokens: the 30-minute job keeps mailing alert_recipients() whatever
# the setup, so the opt-out must keep working (it answered 503 in round 1).
user_prefs.alert_opt_in(ME, "me@example.com")
saved = (auth._JWT_SECRET, auth._SUPABASE_URL)
try:
    auth._JWT_SECRET, auth._SUPABASE_URL = "", ""
    raw = bearer(token(ME, secret="the-real-project-secret-" + secrets.token_hex(16)))
    r = client.get("/me/alert-pref", headers=raw)
    ok(r.status_code == 200 and r.json().get("alerts") is True,
       "nothing configured: an earlier opt-in still reads as on", (r.status_code, r.text[:80]))
    r = client.delete("/me/alert-pref")
    ok(r.status_code == 401 and ME in [u for u, _ in user_prefs.alert_recipients()],
       "  ...an opt-out with no sign-in at all is refused (401) and changes nothing", r.status_code)
    r = client.delete("/me/alert-pref", headers=raw)
    ok(r.status_code == 200 and ME not in [u for u, _ in user_prefs.alert_recipients()],
       "  ...the user's own opt-out works and the job no longer mails them", (r.status_code, r.text[:80]))
    r = client.get("/me/alert-pref", headers=raw)
    ok(r.status_code == 200 and r.json().get("alerts") is False, "  ...and the setting reads as off", r.text[:80])
finally:
    auth._JWT_SECRET, auth._SUPABASE_URL = saved

print("\n3. EVERY GATED ROUTE: 401 FOR BAD CALLERS, THROUGH FOR A VERIFIED ONE")
CALLS = []


def _recorder(name, uid_at):
    def fake(*a, **k):
        CALLS.append((name, k.get("user_id") if uid_at == "kw" else a[0]))
        return {"status": "ok", "recorded": name}
    return fake


# The work each handler would do is replaced by a recorder (prices, the news
# model and real deletions are not what is under test); the recorder proves
# whether the handler ran, and for whom.
for mod, fn, uid_at in [
        (M, "add_to_watchlist", "kw"), (M, "remove_from_watchlist", "kw"),
        (M, "start_simulation", "kw"), (M, "add_position", "kw"), (M, "remove_position", "kw"),
        (M, "delete_simulation", "kw"), (M, "save_portfolio", "kw"),
        (M, "add_holding", "kw"), (M, "remove_holding", "kw"),
        (simulator, "deposit", "kw"), (simulator, "withdraw", "kw"), (simulator, "buy_from_cash", "kw"),
        (thesis_records, "create", "pos"), (thesis_records, "revise", "pos"),
        (thesis_records, "close", "pos"), (thesis_records, "delete", "pos"),
        (share, "create_share", "kw"), (share, "revoke_share", "kw"),
        (user_prefs, "alert_opt_out", "pos"), (user_prefs, "opt_out", "pos"),
        (alerts, "forget_user", "pos")]:
    setattr(mod, fn, _recorder(fn, uid_at))

BAD_CALLERS = [
    ("no token", {}, REF["anonymous"]),
    ("a forged token", forged, REF["unverified"]),
    ("an expired token", bearer(token(ME, exp_in=-60)), REF["unverified"]),
    ("a token for another audience", bearer(token(ME, aud="anon")), REF["unverified"]),
    ("a token with no audience", bearer(token(ME, aud=None)), REF["unverified"]),
    ("a bearer value that is not a JWT", {"Authorization": "Bearer not-a-jwt-just-some-text"}, REF["anonymous"]),
]
for method, route_path, path, body, params, fn in WRITES:
    for who, hdr, (status, text) in BAD_CALLERS:
        CALLS.clear()
        r = client.request(method, path, json=body, params=params, headers=hdr)
        ok(r.status_code == status and detail(r) == text and not CALLS,
           f"{method} {route_path}: {who} -> {status}, handler not run",
           (r.status_code, detail(r), CALLS))
    CALLS.clear()
    r = client.request(method, path, json=body, params=params, headers=bearer(token(ME)))
    ok(r.status_code == 200 and (fn, ME) in CALLS and all(uid == ME for _, uid in CALLS),
       f"{method} {route_path}: a verified caller gets through, under its own id",
       (r.status_code, CALLS, r.text[:100]))

saved = (auth._JWT_SECRET, auth._SUPABASE_URL)
try:
    # Nothing configured (local development, or a deploy that forgot both
    # variables): the documented stopgap. Round 1 answered every write with
    # 503 here, so nobody could save locally and nobody could opt out of mail.
    auth._JWT_SECRET, auth._SUPABASE_URL = "", ""
    any_secret = bearer(token(ME, secret="any-" + secrets.token_hex(16)))
    for method, route_path, path, body, params, fn in WRITES:
        CALLS.clear()
        r = client.request(method, path, json=body, params=params, headers=any_secret)
        ok(r.status_code == 200 and (fn, ME) in CALLS and all(uid == ME for _, uid in CALLS),
           f"{method} {route_path}: no verification configured -> the token's raw sub gets through (stopgap)",
           (r.status_code, detail(r), CALLS))
        CALLS.clear()
        r = client.request(method, path, json=body, params=params)
        ok(r.status_code == 401 and detail(r) == REF["anonymous"][1] and not CALLS,
           f"{method} {route_path}: no verification configured, no token -> still 401",
           (r.status_code, detail(r), CALLS))
finally:
    auth._JWT_SECRET, auth._SUPABASE_URL = saved
ok(set(REF) == set(auth.WRITE_REFUSED), "REFUSALS words exactly the problems that stop a write",
   sorted(set(REF) ^ set(auth.WRITE_REFUSED)))
ok(all(s == 401 for k, (s, _) in REF.items() if k in ("anonymous", "unverified"))
   and all(s == 503 for k, (s, _) in REF.items() if k not in ("anonymous", "unverified")),
   "401 only where signing in can fix it; 503 where the server is the cause")
ok("not_configured" not in auth.WRITE_REFUSED and "cannot_check" not in auth.WRITE_REFUSED,
   "a limit in the server's own setup never refuses a write")

print("\n4. THE SERVER'S OWN LIMITS NEVER REFUSE A WRITE")
from jwt.algorithms import has_crypto   # noqa: E402
ok(auth._asymmetric_supported() == bool(has_crypto),
   "ES256/RS256 support is read from PyJWT itself (it needs the cryptography package)")
saved = (auth._JWT_SECRET, auth._SUPABASE_URL, auth._jwks_client, auth._asymmetric_supported)
SAVE = ("POST", "/simulator/portfolio/save", save)


def call_save(hdr):
    CALLS.clear()
    return client.request(SAVE[0], SAVE[1], json=SAVE[2], headers=hdr)


try:
    auth._SUPABASE_URL = "https://example.invalid"
    auth._jwks_client = lambda: _KeyServer(jwt.PyJWKClientError("no key for this token"))
    auth._asymmetric_supported = lambda: False
    r = call_save(bearer(es256_shaped(ME)))
    ok(r.status_code == 200 and CALLS == [("save_portfolio", f"unverified:{ME}")],
       "an ES256 token on a server without cryptography -> saved under 'unverified:<sub>', as before",
       (r.status_code, detail(r), CALLS))
    for method, route_path, path, body, params, fn in WRITES:
        CALLS.clear()
        r = client.request(method, path, json=body, params=params, headers=bearer(es256_shaped(ME)))
        ok(r.status_code == 200 and (fn, f"unverified:{ME}") in CALLS,
           f"{method} {route_path}: production setup (ES256, no cryptography) -> reaches the handler",
           (r.status_code, detail(r), CALLS))
    auth._asymmetric_supported = lambda: True
    r = call_save(bearer(es256_shaped(ME)))
    ok(r.status_code == 401 and detail(r) == REF["unverified"][1] and not CALLS,
       "the same bad ES256 token where it CAN be checked -> 401", (r.status_code, detail(r)))
    auth._jwks_client = lambda: _KeyServer(jwt.PyJWKClientConnectionError("key server down"))
    r = call_save(bearer(es256_shaped(ME)))
    ok(r.status_code == 503 and detail(r) == REF["check_unavailable"][1] and not CALLS,
       "an unreachable key server -> 503 'try again', not 'sign in again'", (r.status_code, detail(r)))
    auth._JWT_SECRET = ""
    auth._jwks_client = lambda: _KeyServer(jwt.PyJWKClientError("no key for this token"))
    r = call_save(bearer(token(ME)))
    ok(r.status_code == 200 and CALLS == [("save_portfolio", f"unverified:{ME}")],
       "an HS256 token on a server without the HS256 secret -> saved under 'unverified:<sub>'",
       (r.status_code, detail(r), CALLS))
finally:
    auth._JWT_SECRET, auth._SUPABASE_URL, auth._jwks_client, auth._asymmetric_supported = saved
ok(auth.identity_problem(f"unverified:{ME}", "Bearer " + token(ME, secret="forged-" + secrets.token_hex(16)))
   == "unverified"
   and auth.identity_problem(ME) is None and auth.identity_problem("public") == "anonymous",
   "identity_problem: verified passes, forged is unverified, no token is anonymous")
saved = (auth._JWT_SECRET, auth._SUPABASE_URL)
try:
    auth._JWT_SECRET, auth._SUPABASE_URL = "", ""
    ok(auth.identity_problem("public") == "anonymous" and auth.identity_problem(ME) == "not_configured",
       "identity_problem: no sign-in is 'anonymous' even with nothing configured")
finally:
    auth._JWT_SECRET, auth._SUPABASE_URL = saved

print("\n5. THE AUDIENCE IS CHECKED ON EVERY PATH THAT VERIFIES")
ok(auth._decode(token(ME)) == ME, "aud 'authenticated' verifies")
ok(auth._decode(token(ME, aud=["authenticated", "other"])) == ME, "a list that contains it verifies")
ok(auth._decode(token(ME, aud=None)) == f"unverified:{ME}", "no aud never verifies")
ok(auth._decode(token(ME, aud="anon")) == f"unverified:{ME}", "another audience never verifies")
anon_key = jwt.encode({"iss": "supabase", "role": "anon", "exp": int(time.time()) + 600},
                      TEST_SECRET, algorithm="HS256")
ok(auth.current_user_id("Bearer " + anon_key) == "public",
   "a project-key-shaped token (no sub, no aud) is simply anonymous")
ok(auth.verify_status(token(ME, aud=None)) == ("invalid", None)
   and auth.verify_status(token(ME))[0] == "ok", "the rate limiter's check applies it too")
adult = {"user_metadata": {"age_18_confirmed": True}}
ok(not auth.events_allowed("Bearer " + token(ME, aud=None, **adult))
   and auth.events_allowed("Bearer " + token(ME, **adult)), "product events need it")
os.environ["ADMIN_USER_IDS"] = ME
try:
    try:
        auth.require_admin("Bearer " + token(ME, aud=None), None)
        ok(False, "admin by sign-in needs it")
    except HTTPException as e:
        ok(e.status_code == 403 and auth.require_admin("Bearer " + token(ME), None) == f"admin:{ME}",
           "admin by sign-in needs it", e.status_code)
finally:
    os.environ.pop("ADMIN_USER_IDS", None)
try:
    auth.require_mail_identity("Bearer " + token(ME, aud=None))
    ok(False, "mail identity needs it")
except HTTPException as e:
    ok(e.status_code == 401, "mail identity needs it", e.status_code)
src = open(auth.__file__, encoding="utf-8").read()
ok(not re.search(r"""["']verify_aud["']\s*:\s*False""", src), "verify_aud is no longer switched off anywhere")

print("\n6. READS DID NOT CHANGE")
real_pnl = simulator.get_simulation_pnl
simulator.get_simulation_pnl = lambda name, user_id="public": {
    "positions": [{"ticker": "TCS.NS", "allocation_pct": 100, "pnl_pct": 1.5}],
    "total_pnl_pct": 1.5, "started_at": "2026-11-01T00:00:00"}
conn = db.get_conn()
conn.execute("INSERT INTO shared_portfolios (token, user_id, sim_name, created_at) VALUES (?,?,?,?)",
             ("tok-public-read", ME, "s1", "2026-11-01T00:00:00"))
conn.commit()
conn.close()
try:
    r = client.get("/watchlist", params={"refresh": "false"})
    ok(r.status_code == 200 and [w.get("ticker") for w in r.json()["watchlist"]] == ["PUB.NS"],
       "anonymous GET /watchlist still shows the shared list", r.text[:120])
    r = client.get("/watchlist", params={"refresh": "false"}, headers=forged)
    ok(r.status_code == 200, "a caller whose token fails can still read (its own namespace)", r.status_code)
    for path, params in (("/portfolio", {"refresh": "false"}), ("/simulator/realtime", None),
                         ("/simulator/portfolios", None), ("/me/email-pref", None), ("/me/alert-pref", None)):
        r = client.get(path, params=params)
        ok(r.status_code == 200, f"anonymous GET {path} still answers", (r.status_code, r.text[:80]))
    r = client.get("/share/tok-public-read")
    ok(r.status_code == 200 and r.json().get("n_positions") == 1,
       "a share link opens with no account (the token is the credential)", (r.status_code, r.text[:100]))
    r = client.get("/")
    ok(r.status_code == 200 and r.json()["auth"].get("audience") == "authenticated",
       "GET / answers and names the audience it checks", r.text[:160])
finally:
    simulator.get_simulation_pnl = real_pnl

print("\n7. ACCOUNT DELETION SAYS WHAT IS WRONG")
CONFIRM = {"confirm": "DELETE"}
r = client.request("DELETE", "/me/account", json=CONFIRM)
ok(r.status_code == 401 and detail(r) == "Sign in to delete your account.", "anonymous: 401, sign in",
   (r.status_code, detail(r)))
r = client.request("DELETE", "/me/account", json=CONFIRM, headers=forged)
ok(r.status_code == 401 and detail(r) == REF["unverified"][1], "forged: 401, could not be verified",
   (r.status_code, detail(r)))
saved = (auth._JWT_SECRET, auth._SUPABASE_URL, auth._jwks_client, auth._asymmetric_supported)
try:
    auth._JWT_SECRET, auth._SUPABASE_URL = "", ""
    r = client.request("DELETE", "/me/account", json=CONFIRM, headers=bearer(token(ME)))
    d = detail(r) or ""
    ok(r.status_code == 503 and "unavailable" in d and "not fully set up" in d
       and "contact support" in d and "Sign in" not in d,
       "no verification configured: 503 'unavailable ... not fully set up ... contact support'",
       (r.status_code, d))
    auth._JWT_SECRET, auth._SUPABASE_URL = saved[0], "https://example.invalid"
    auth._jwks_client = lambda: _KeyServer(jwt.PyJWKClientError("no key for this token"))
    auth._asymmetric_supported = lambda: False
    r = client.request("DELETE", "/me/account", json=CONFIRM, headers=bearer(es256_shaped(ME)))
    d = detail(r) or ""
    ok(r.status_code == 503 and d.startswith("Account deletion is unavailable") and "Sign in" not in d,
       "a token type the server cannot check: 503 in deletion's own words", (r.status_code, d))
finally:
    auth._JWT_SECRET, auth._SUPABASE_URL, auth._jwks_client, auth._asymmetric_supported = saved

# What a user saved while their token could not be verified sits under
# "unverified:<sub>". Once it verifies, their erasure must reach those rows
# too: it used to report "deleted" and leave them (review round 2).
GONE = "dddddddd-4444-4444-8444-444444444444"
conn = db.get_conn()
for uid in (GONE, f"unverified:{GONE}", ME, f"unverified:{ME}"):
    conn.execute("INSERT INTO watchlist (user_id, ticker, added_price, current_price, added_at) "
                 "VALUES (?, 'OLD.NS', 10, 11, '2026-11-01')", (uid,))
    conn.execute("INSERT INTO portfolio_holdings (user_id, ticker, quantity, buy_price, added_at) "
                 "VALUES (?, 'OLD.NS', 5, 10, '2026-11-01')", (uid,))
conn.commit()
conn.close()
r = client.request("DELETE", "/me/account", json=CONFIRM, headers=bearer(token(GONE)))
ok(r.status_code == 200 and r.json().get("status") == "deleted"
   and r.json()["rows_deleted"].get("watchlist") == 2 and r.json()["rows_deleted"].get("portfolio_holdings") == 2,
   "a verified deletion counts the rows under both ids", (r.status_code, r.text[:160]))
ok(all(count(t, u) == 0 for t in ("watchlist", "portfolio_holdings") for u in (GONE, f"unverified:{GONE}")),
   "  ...and none of them remain, the 'unverified:<sub>' ones included")
ok(all(count(t, u) >= 1 for t in ("watchlist", "portfolio_holdings") for u in (ME, f"unverified:{ME}")),
   "  ...while another user's rows, in either namespace, are untouched")

print("\n8. GET / WARNS ABOUT EVERY KIND OF TOKEN IT CANNOT VERIFY")
saved = (auth._JWT_SECRET, auth._SUPABASE_URL, auth._jwks_client, auth._asymmetric_supported)
try:
    auth._SUPABASE_URL = "https://example.invalid"
    auth._jwks_client = lambda: None
    auth._asymmetric_supported = lambda: False
    st = auth.auth_status()
    ok("cryptography" in st.get("warning", "") and any("cannot verify" in m for m in st.get("modes", [])),
       "a JWKS that cannot verify (no cryptography) is named, with a warning", st)
    ok("can still save" in st.get("warning", ""), "  ...which says those users can still save", st.get("warning"))
    # The fix it points at moves those users to their plain id, and nothing
    # moves what they saved as "unverified:<id>" (review round 2).
    ok("stops showing" in st.get("warning", "") and "nothing moves it" in st.get("warning", ""),
       "  ...and that once their token verifies, what they saved as 'unverified:<id>' stops showing",
       st.get("warning"))
    ok(st.get("verified") is True, "with the HS256 secret set, HS256 tokens still verify", st.get("verified"))
    ok(TEST_SECRET not in json.dumps(st), "no secret value is shown")
    auth._JWT_SECRET = ""
    st = auth.auth_status()
    ok(st.get("verified") is False, "JWKS alone without cryptography is reported as not verifying", st)
    auth._asymmetric_supported = lambda: True
    auth._jwks_client = lambda: object()
    st = auth.auth_status()
    ok(st.get("verified") is True and "ES256/RS256 (JWKS)" in st.get("modes", [])
       and "SUPABASE_JWT_SECRET" in st.get("warning", "") and "cryptography" not in st.get("warning", ""),
       "JWKS with cryptography but no secret: verifies, and the warning names only the missing secret", st)
    auth._JWT_SECRET = saved[0]
    st = auth.auth_status()
    ok(st.get("verified") is True and "warning" not in st
       and st.get("modes") == ["HS256 (legacy secret)", "ES256/RS256 (JWKS)"],
       "secret, SUPABASE_URL and cryptography: every kind verifies and no warning is shown", st)
    # The setup round 1 missed: the secret alone. GET / said verified, no
    # warning, while every ES256 token was refused (review round 2).
    auth._SUPABASE_URL = ""
    st = auth.auth_status()
    ok(st.get("verified") is True and "SUPABASE_URL" in st.get("warning", "")
       and "ES256" in st.get("warning", ""),
       "the HS256 secret alone: a warning that ES256/RS256 tokens cannot be verified (no SUPABASE_URL)", st)
    ok(TEST_SECRET not in json.dumps(st), "  ...still without showing the secret")
    ok("stops showing" in st.get("warning", ""),
       "  ...with the same note that fixing it hides what those users saved so far", st.get("warning"))
    # Neither set: ids are raw subs. Setting one moves anyone whose kind of
    # token it cannot verify to "unverified:<id>".
    auth._JWT_SECRET = ""
    st = auth.auth_status()
    ok(st.get("verified") is False and "'unverified:<id>'" in st.get("detail", "")
       and "stops showing" in st.get("detail", ""),
       "nothing set: the detail says setting one can hide what some users saved", st.get("detail"))
    ok(TEST_SECRET not in json.dumps(st), "  ...without showing the secret")
finally:
    auth._JWT_SECRET, auth._SUPABASE_URL, auth._jwks_client, auth._asymmetric_supported = saved

print("\n9. backend/.env.example LISTS EVERY VARIABLE THE BACKEND READS")
ENV_READ = re.compile(r"""(?:getenv|environ\.get|environ\.setdefault)\(\s*["']([A-Z][A-Z0-9_]*)["']"""
                      r"""|environ\[\s*["']([A-Z][A-Z0-9_]*)["']\s*\]""")
read = set(strategy_version.COMMIT_ENV_VARS)
for path in [os.path.join(BACKEND, "main.py")] + glob.glob(os.path.join(BACKEND, "modules", "*.py")):
    with open(path, encoding="utf-8") as fh:
        read |= {a or b for a, b in ENV_READ.findall(fh.read())}
example_path = os.path.join(BACKEND, ".env.example")
with open(example_path, encoding="utf-8") as fh:
    example = fh.read()
missing = sorted(n for n in read if not re.search(rf"\b{n}\b", example))
ok(len(read) >= 15 and not missing, f"all {len(read)} variables read by main.py and modules/ are listed", missing)
active = dict(re.findall(r"(?m)^([A-Z][A-Z0-9_]*)=(.*)$", example))
ok(active and all(v == "" for v in active.values()), "every active line has an empty value",
   {k: "(set)" for k, v in active.items() if v})
ok(set(active) <= read, "no active line names a variable nothing reads", sorted(set(active) - read))
ok("DATA_DIR" not in active and "QUANT_DATA_DIR" not in active,
   "the storage paths stay commented (an empty one would mean the current folder)")
from dotenv import dotenv_values   # noqa: E402
parsed = dotenv_values(example_path)
ok(set(parsed) == set(active) and all(v in ("", None) for v in parsed.values()),
   "python-dotenv reads exactly those names, all empty", sorted(parsed))

# Installing `cryptography`, or setting either Supabase key, changes the id of
# users whose token could not be checked, and nothing moves what they saved as
# "unverified:<id>". Each place that tells the operator to make that change
# says so (review round 2, 27 Nov 2026). Comments wrap, so compare as prose.
def _prose(text):
    return re.sub(r"\s+", " ", text.replace("#", " "))


with open(os.path.join(BACKEND, "..", "render.yaml"), encoding="utf-8") as fh:
    render_yaml = fh.read()
for label, text in ((".env.example", _prose(example)), ("render.yaml", _prose(render_yaml))):
    ok("cryptography" in text and "stops showing" in text and "nothing moves" in text,
       f"{label}: where it names `cryptography`, it says what was saved as 'unverified:<id>' stops showing")
ok("cannot tell a wrong secret" in _prose(example) and "save one stock while signed in" in _prose(example),
   ".env.example: GET / cannot spot a wrong SUPABASE_JWT_SECRET, so one signed-in save is the check")

print("\n" + "=" * 60)
print(f"passed {len(PASS)}, failed {len(FAIL)}")
for f in FAIL:
    print(f"  FAILED: {f}")
sys.exit(1 if FAIL else 0)
