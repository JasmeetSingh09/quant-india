"""
auth.py — Supabase JWT verification for per-user data.

A FastAPI dependency `current_user_id` reads the `Authorization: Bearer <token>` header,
verifies the Supabase-issued JWT locally (HS256 with the project's JWT secret, or
ES256/RS256 through the project's JWKS), and returns the user's id (the token's `sub`).
With no token it returns the shared sentinel "public"; a token that fails verification
gives "unverified:<sub>". Reads accept both, so anonymous visitors still see the shared
"public" data.

Writes are stricter (wrap-up review, 27 Nov 2026). Every route that stores, changes or
deletes a user's own data takes `require_user_id` instead: 401 for "public" (before, any
API caller could fill or empty the shared anonymous bucket) and for a token this server
could check that failed (forged, expired, wrong audience), 503 while the key server
cannot be reached. A limit in the server's own setup refuses nothing: a token it cannot
check (ES256 without `cryptography`, as on the production image) still saves under its
"unverified:" id, as before. See WRITE_REFUSED.

Setup: set SUPABASE_JWT_SECRET and SUPABASE_URL on the backend (Supabase → Settings →
API). With neither set, users are told apart only by unverified token claims (a
stopgap, kept for local development), and e-mail and account deletion are switched off.
"""

import hmac
import os
import time
from fastapi import Depends, Header, HTTPException
from bounded_cache import BoundedCache

_JWT_SECRET = os.getenv("SUPABASE_JWT_SECRET", "").strip()
PUBLIC_USER = "public"
# The prefix _decode gives a token that failed verification. No verified id
# ever carries it, so such a caller can never address a verified user's rows.
UNVERIFIED_PREFIX = "unverified:"

# Supabase puts aud "authenticated" in every user access token: it is the
# auth server's default audience, given to each account at sign-up, and this
# app never asks for another. The project's anon and service-role keys and
# Storage signed URLs are signed with the same secret but carry no aud. The
# audience was decoded but not checked (verify_aud off) until 27 Nov 2026
# (wrap-up review); now only a user session token is accepted as one. Those
# other tokens have no `sub` either, so no user was ever misnamed by them.
AUDIENCE = "authenticated"

try:
    import jwt  # PyJWT
except Exception:  # pragma: no cover
    jwt = None


_SUPABASE_URL = os.getenv("SUPABASE_URL", "").strip().rstrip("/")
_JWKS_CACHE: dict = {"at": 0.0, "client": None}
_JWKS_TTL = 60 * 60


def _jwks_client():
    """
    PyJWKClient for the project's public keys, so ES256/RS256 tokens verify.

    Supabase migrated projects from a shared HS256 secret to asymmetric JWT
    Signing Keys. A project mid-migration can issue either, so we support both
    rather than assuming — verifying only HS256 would reject every new token and
    silently drop those users back into the shared "public" bucket.
    """
    if not (jwt and _SUPABASE_URL):
        return None
    now = time.time()
    if _JWKS_CACHE["client"] and now - _JWKS_CACHE["at"] < _JWKS_TTL:
        return _JWKS_CACHE["client"]
    try:
        from jwt import PyJWKClient
        # A short timeout (default 30 s): verification sits on request paths,
        # and a slow key server must not hold a worker for half a minute
        # (Codex review R1, 18 Nov 2026).
        try:
            c = PyJWKClient(f"{_SUPABASE_URL}/auth/v1/.well-known/jwks.json",
                            cache_keys=True, lifespan=_JWKS_TTL, timeout=3)
        except TypeError:       # an older PyJWT without the timeout argument
            c = PyJWKClient(f"{_SUPABASE_URL}/auth/v1/.well-known/jwks.json",
                            cache_keys=True, lifespan=_JWKS_TTL)
        _JWKS_CACHE.update(at=now, client=c)
        return c
    except Exception:
        return None


_ASYMMETRIC_ALGS = ("ES256", "RS256")


def _asymmetric_supported() -> bool:
    """
    Whether PyJWT can check ES256/RS256 signatures in this process. It needs the
    `cryptography` package; without it every JWKS check fails, whatever the token.
    The production image does not install it (it is not in
    requirements-production-locked-2026-10-06.txt; checked 27 Nov 2026), so
    there only tokens signed with the HS256 secret can verify. Reported on / so
    that is visible rather than discovered.

    Installing it is not a free fix on a server people already use: ES256 users
    then verify under their bare `sub`, and what they saved as "unverified:<sub>"
    stops showing, with nothing to move it (ID_CHANGE_CAVEAT).
    """
    try:
        from jwt.algorithms import has_crypto
    except Exception:
        return False
    return bool(has_crypto)


def _verify(token: str, key, algorithms: list) -> dict:
    """The one place a signature, the expiry and the audience are checked."""
    return jwt.decode(token, key, algorithms=algorithms, audience=AUDIENCE)


def _decode_payload(token: str) -> dict | None:
    """Verify against the legacy HS256 secret first, then the project's JWKS."""
    if not (jwt and token):
        return None

    if _JWT_SECRET:
        try:
            return _verify(token, _JWT_SECRET, ["HS256"])
        except Exception:
            pass      # may simply be an asymmetric token — try JWKS below

    client = _jwks_client()
    if client:
        try:
            key = client.get_signing_key_from_jwt(token).key
            return _verify(token, key, list(_ASYMMETRIC_ALGS))
        except Exception:
            return None
    return None


def verify_status(token: str) -> tuple[str, dict | None]:
    """
    Like _decode_payload, but says WHY there is no payload, for the rate
    limiter (Codex review R1, 18 Nov 2026):
      ("ok", payload)        the token verified
      ("invalid", None)      it did not (bad signature, expired, not a JWT)
      ("unavailable", None)  it could not be checked (key server unreachable)
    """
    if not (jwt and token):
        return ("invalid", None)
    if _JWT_SECRET:
        try:
            return ("ok", _verify(token, _JWT_SECRET, ["HS256"]))
        except Exception:
            pass
    client = _jwks_client()
    if not client:
        return ("invalid", None)
    try:
        key = client.get_signing_key_from_jwt(token).key
    except Exception as e:
        # PyJWKClientConnectionError: the key set could not be fetched.
        if type(e).__name__ == "PyJWKClientConnectionError":
            return ("unavailable", None)
        return ("invalid", None)
    try:
        return ("ok", _verify(token, key, list(_ASYMMETRIC_ALGS)))
    except Exception:
        return ("invalid", None)


def _unverified_sub(token: str) -> str | None:
    """
    Read `sub` WITHOUT checking the signature.

    Only used when SUPABASE_JWT_SECRET is unset. Without it every signed-in user
    collapsed to the shared "public" id, which meant they all read and wrote the
    same watchlist, portfolio and simulations — one user could see another's
    data. Separating on the unverified `sub` fixes that immediately.

    This is NOT a security boundary: an unverified token can be forged, so a
    determined attacker could still address someone else's rows. It is strictly
    better than co-mingling everyone by default, and it is a stopgap — set
    SUPABASE_JWT_SECRET to get real verification.
    """
    if not (jwt and token):
        return None
    try:
        payload = jwt.decode(token, options={"verify_signature": False})
        return payload.get("sub")
    except Exception:
        return None


def _verification_configured() -> bool:
    return bool(jwt and (_JWT_SECRET or _SUPABASE_URL))


def _decode(token: str) -> str | None:
    payload = _decode_payload(token)
    if payload:
        return payload.get("sub")

    sub = _unverified_sub(token)
    if not sub:
        return None

    if not _verification_configured():
        # Nothing is configured — documented stopgap, separate on the raw sub.
        return sub

    # Verification IS configured but this token failed it. Returning "public"
    # here would drop every such user back into one shared bucket — the exact
    # privacy bug we are fixing. Namespacing keeps them separated AND means a
    # forged token can never address a verified user's rows, since no verified
    # id ever carries this prefix.
    return f"{UNVERIFIED_PREFIX}{sub}"


def _bearer(authorization: str | None) -> str | None:
    if authorization and authorization.lower().startswith("bearer "):
        return authorization.split(" ", 1)[1].strip()
    return None


def current_user_id(authorization: str | None = Header(default=None)) -> str:
    """FastAPI dependency → the signed-in user's id, or 'public' if anonymous
    ('unverified:<sub>' for a token that fails verification). For READS only;
    a route that writes the caller's data takes require_user_id.

    Usage:
        @app.get("/watchlist")
        def get_watchlist(user_id: str = Depends(current_user_id)):
            ...
    """
    uid = _decode(_bearer(authorization))
    return uid or PUBLIC_USER


# Why a caller may not change stored data, as (HTTP status, detail): one table,
# so every write route says the same thing for the same cause (wrap-up review,
# 27 Nov 2026). 401 when the caller can fix it by signing in; 503 when the
# server is the cause, where "sign in again" would only send people in circles.
REFUSALS = {
    "anonymous": (401, "Sign in to save or change your data."),
    "check_unavailable": (503, "Your sign-in could not be checked just now. "
                               "Please try again in a minute."),
    "unverified": (401, "Your sign-in could not be verified. Sign out, sign in "
                        "again and retry."),
}

# The identity problems that stop a write: no sign-in at all, a token this
# server could check that failed, and a key server that cannot be reached just
# now (a write then would land under "unverified:<sub>", out of the user's
# sight once the check works again).
#
# The other two are limits of this server's own setup, which the caller cannot
# fix and the server cannot tell apart from a real user:
#   "not_configured"  neither SUPABASE_URL nor SUPABASE_JWT_SECRET is set (local
#                     development, or a deploy that forgot them): every caller
#                     is told apart by the token's unverified `sub`, the
#                     documented stopgap;
#   "cannot_check"    e.g. an ES256 token on a server without `cryptography`.
#                     That is the production image (no `cryptography` in
#                     requirements-production-locked-2026-10-06.txt), and the
#                     project moved to asymmetric signing keys in August, so it
#                     can issue ES256 tokens (ca8d078): every signed-in user
#                     there may be "unverified:<sub>".
# This branch first refused both with a 503, which would have stopped every save
# for every user on deploy (review round 2, 27 Nov 2026). Their writes go where
# they always went, to the same id their reads use; GET / names the gap
# (auth.warning), and account deletion and e-mail stay closed to them.
WRITE_REFUSED = ("anonymous", "unverified", "check_unavailable")


def _checkable_here(token: str) -> bool:
    """
    Could this server verify a token signed the way this one says it is?

    False means a failed check says nothing about the token: an HS256 token
    with no secret configured, or an ES256/RS256 one with no SUPABASE_URL or no
    `cryptography` (see _asymmetric_supported). That is the server's setup to
    fix, never the caller's sign-in: writes still go through under the
    "unverified:" id (WRITE_REFUSED), and account deletion says it is
    unavailable (503) instead of "sign in again".
    """
    try:
        alg = jwt.get_unverified_header(token).get("alg")
    except Exception:
        return True                 # not even a JWT: an invalid token
    if alg == "HS256":
        return bool(_JWT_SECRET)
    if alg in _ASYMMETRIC_ALGS:
        return bool(_SUPABASE_URL) and _asymmetric_supported()
    return True                     # an algorithm never accepted: invalid


def identity_problem(user_id, authorization=None) -> str | None:
    """
    Why this caller is not a verified, signed-in user, or None when they are.
    `authorization` (the raw header, optional) only refines WHY an "unverified:"
    id failed; it never makes a caller acceptable.

      "anonymous"          no sign-in at all ("public"), whatever the setup
      "not_configured"     this server verifies nothing; every id is a raw `sub`
      "cannot_check"       a kind of token this server cannot verify
      "check_unavailable"  the key server could not be reached just now
      "unverified"         a token this server could check, and it failed

    Each caller decides which of these it refuses: writes (WRITE_REFUSED) only
    the ones the caller is the cause of; account deletion, which also erases
    the sign-in record, every one of them (account_deletion.refusal).
    """
    if not isinstance(user_id, str) or not user_id or user_id == PUBLIC_USER:
        return "anonymous"
    if not _verification_configured():
        return "not_configured"
    if user_id.startswith(UNVERIFIED_PREFIX):
        token = _bearer(authorization) if isinstance(authorization, str) else None
        if token:
            if not _checkable_here(token):
                return "cannot_check"
            if verify_status(token)[0] == "unavailable":
                return "check_unavailable"
        return "unverified"
    return None


def require_user_id(user_id: str = Depends(current_user_id),
                    authorization: str | None = Header(default=None)) -> str:
    """
    FastAPI dependency for every route that stores, changes or deletes the
    caller's own data (watchlist, portfolio, simulations, saved portfolios,
    theses, share links, e-mail and alert opt-outs). Returns the caller's id,
    the same one its reads use; raises with REFUSALS' status and detail for
    the problems in WRITE_REFUSED.

    current_user_id still answers reads, so the anonymous "public" data stays
    readable; it just can no longer be written by any API caller, and a token
    this server can check but that fails (a forged one, say) can no longer
    write under an "unverified:" id (wrap-up review, 27 Nov 2026). The
    frontend only offers these actions to signed-in users.

    An opt-out goes through on "not_configured" like any other write: the mail
    jobs keep mailing earlier opt-ins whatever the setup, so refusing the
    opt-out there left people unable to stop it. At worst a forged token
    unsubscribes somebody.
    """
    problem = identity_problem(user_id, authorization)
    if problem in WRITE_REFUSED:
        status, detail = REFUSALS[problem]
        raise HTTPException(status_code=status, detail=detail)
    return user_id


def current_user_email(authorization: str | None = Header(default=None)) -> str | None:
    """FastAPI dependency → the signed-in user's email (from the JWT), or None
    if anonymous. Used to route alert emails to the logged-in user."""
    token = _bearer(authorization)
    payload = _decode_payload(token)
    # The address is where alert and digest mail is sent, so it must come from a
    # token that verified. The unverified fallback is kept only for a server with
    # no verification configured at all (the same stopgap as _decode); it used to
    # apply whenever the HS256 secret alone was unset, so with JWKS configured a
    # forged token could choose the recipient (audit F8, 2026-10-17).
    if payload is None and not _verification_configured() and jwt and token:
        try:
            payload = jwt.decode(token, options={"verify_signature": False})
        except Exception:
            payload = None
    if not payload:
        return None

    email = _email_from_claims(payload)
    if email:
        return email

    # The token verified but carried no address. Supabase does not always put
    # `email` in the JWT — it depends on the signing key and how the account was
    # created — so ask the auth server, using the caller's own token as the
    # credential. No service key, and a user can only ever fetch themselves.
    return _email_from_supabase(token)


class _MailIdentity(dict):
    """{"user_id": ..., "email": ...} for a verified caller with a confirmed address."""


def _auth_user(token: str) -> dict | None:
    """
    The caller's own Supabase user record (GET /auth/v1/user, with their token
    as the credential). Separate so tests can replace the network call.
    """
    if not (_SUPABASE_URL and token):
        return None
    try:
        import requests
        headers = {"Authorization": f"Bearer {token}",
                   "apikey": os.getenv("SUPABASE_ANON_KEY", "").strip() or token}
        r = requests.get(f"{_SUPABASE_URL}/auth/v1/user", headers=headers, timeout=6)
        if r.status_code == 200:
            body = r.json()
            return body if isinstance(body, dict) else None
    except Exception:
        return None
    return None


_CONFIRMED_CACHE = BoundedCache(500, "auth._CONFIRMED_CACHE")


def _confirmed_account_email(token: str, sub: str) -> str | None:
    """
    The account's own address, only if the account confirmed it.

    From the auth server's user record (`email` + `email_confirmed_at`), never
    from user_metadata or preferred_username: those the user can set to anyone's
    address (Codex review R3, 18 Nov 2026). The record must be the same user the
    token names. Cached briefly so one mail route call is one lookup.
    """
    key = token[-32:]
    hit = _CONFIRMED_CACHE.get(key)
    now = time.time()
    if hit and now - hit[0] < 300:
        return hit[1]
    email = None
    user = _auth_user(token)
    if user and user.get("id") == sub:
        addr = user.get("email")
        if (isinstance(addr, str) and "@" in addr
                and (user.get("email_confirmed_at") or user.get("confirmed_at"))):
            email = addr.strip()
    _CONFIRMED_CACHE[key] = (now, email)
    return email


def require_mail_identity(authorization: str | None = Header(default=None)) -> dict:
    """
    FastAPI dependency for every route that SENDS mail or STORES an address
    (/alerts/test, /alerts/send, /digest/send, POST /me/email-pref).

    Strict, unlike current_user_email (Codex review R2/R3, 18 Nov 2026):
      * the token must verify — never the unverified-claims stopgap, whatever
        the server's configuration; with no verification configured these
        routes are closed;
      * the address is the account's own confirmed e-mail from the auth server;
        an account without one gets no mail.
    """
    if not _verification_configured():
        raise HTTPException(status_code=503,
                            detail="E-mail is not available: sign-in verification is not configured.")
    token = _bearer(authorization)
    payload = _decode_payload(token) if token else None
    sub = payload.get("sub") if payload else None
    if not sub:
        raise HTTPException(status_code=401, detail="Sign in to use e-mail.")
    email = _confirmed_account_email(token, sub)
    if not email:
        raise HTTPException(status_code=403,
                            detail="Confirm your account's e-mail address to receive mail.")
    return _MailIdentity(user_id=sub, email=email)


# 18+ confirmation (V4-02, decided 19 Nov 2026). Sign-up stores this flag in
# the new account's Supabase user_metadata (frontend AuthContext.signUp), so
# no database column or live change is needed. Existing accounts were not
# backfilled; they simply have no flag. It is the user's own statement, which
# is exactly what it records, so user_metadata (user-editable) is the right
# place for it — unlike the e-mail address above, nothing is sent on its word.
AGE_FLAG = "age_18_confirmed"


def adult_confirmed_claims(payload: dict | None) -> bool:
    """True only when a verified token's user_metadata carries the flag."""
    meta = (payload or {}).get("user_metadata") or {}
    return isinstance(meta, dict) and meta.get(AGE_FLAG) is True


def events_allowed(authorization: str | None = Header(default=None)) -> bool:
    """
    FastAPI dependency for /events/track: product events are recorded only for
    a signed-in account whose token VERIFIES and which confirmed it is 18 or
    older at sign-up. Anonymous, unverified and unconfirmed callers: nothing is
    stored (fails closed when verification is not configured).
    """
    token = _bearer(authorization)
    payload = _decode_payload(token) if token else None
    return bool(payload and payload.get("sub") and adult_confirmed_claims(payload))


def _email_from_claims(payload: dict) -> str | None:
    """Where Supabase actually puts the address, in the order it tends to."""
    for value in (payload.get("email"),
                  (payload.get("user_metadata") or {}).get("email"),
                  (payload.get("app_metadata") or {}).get("email"),
                  payload.get("preferred_username")):
        if isinstance(value, str) and "@" in value:
            return value.strip()
    return None


_EMAIL_CACHE = BoundedCache(500, "auth._EMAIL_CACHE")


def _email_from_supabase(token: str) -> str | None:
    """
    GET /auth/v1/user with the caller's token. Cached for a few minutes because
    this sits on a request dependency and must not add a network hop per call.
    """
    if not (_SUPABASE_URL and token):
        return None
    key = token[-32:]
    hit = _EMAIL_CACHE.get(key)
    now = time.time()
    if hit and now - hit[0] < 600:
        return hit[1]

    email = None
    try:
        import requests
        headers = {"Authorization": f"Bearer {token}"}
        anon = os.getenv("SUPABASE_ANON_KEY", "").strip()
        # Supabase's gateway wants an apikey; the user's own JWT is accepted as
        # one when no anon key is configured.
        headers["apikey"] = anon or token
        r = requests.get(f"{_SUPABASE_URL}/auth/v1/user", headers=headers, timeout=6)
        if r.status_code == 200:
            body = r.json()
            email = _email_from_claims(body if isinstance(body, dict) else {})
    except Exception:
        email = None

    _EMAIL_CACHE[key] = (now, email)
    return email


ADMIN_TOKEN_MIN_LEN = 32


def _admin_token() -> str:
    """ADMIN_TOKEN, if set and long enough to be a secret rather than a word."""
    t = os.getenv("ADMIN_TOKEN", "").strip()
    return t if len(t) >= ADMIN_TOKEN_MIN_LEN else ""


def _admin_user_ids() -> set:
    return {x.strip() for x in os.getenv("ADMIN_USER_IDS", "").split(",") if x.strip()}


def admin_configured() -> bool:
    return bool(_admin_token() or _admin_user_ids())


def require_admin(authorization: str | None = Header(default=None),
                  x_admin_token: str | None = Header(default=None)) -> str:
    """
    FastAPI dependency for actions only the owner may take: freezing or
    retracting a strategy version, sealing the track record, mailing every user,
    starting the heavy background jobs, writing corporate actions.

    Admin is either a token that VERIFIES and whose `sub` is in ADMIN_USER_IDS,
    or an X-Admin-Token header equal to ADMIN_TOKEN (constant-time comparison).
    The unverified-`sub` stopgap never grants admin.

    Fails closed: with neither variable set every admin route is refused, so a
    deploy that forgets the configuration is locked, not open. Settings are read
    per request, so a change in the environment needs no code change.
    """
    token, ids = _admin_token(), _admin_user_ids()
    if not (token or ids):
        raise HTTPException(status_code=403,
                            detail="Admin actions are not configured on this server.")
    if token and x_admin_token and hmac.compare_digest(
            x_admin_token.strip().encode(), token.encode()):
        return "admin:token"
    if ids:
        payload = _decode_payload(_bearer(authorization))
        sub = payload.get("sub") if payload else None
        if sub and sub in ids:
            return f"admin:{sub}"
    raise HTTPException(status_code=403, detail="This action needs administrator access.")


def auth_enabled() -> bool:
    return bool(_JWT_SECRET and jwt)


# Said with every warning below, because each warning points at a fix (set the
# secret or SUPABASE_URL, install `cryptography`) that changes those users' id:
# their tokens then verify, _decode returns the bare `sub`, and the rows saved
# under "unverified:<sub>" stop showing. Nothing migrates them, on purpose: a
# token that could not be checked may have been forged, so which of those rows
# to move is the owner's call (review round 2, 27 Nov 2026). Account deletion
# already erases both ids (account_deletion.delete_account).
ID_CHANGE_CAVEAT = (
    " Once this server can verify their token, they get their plain id, and what "
    "they saved as 'unverified:<id>' stops showing for them: nothing moves it "
    "across. Whether to move it is the owner's decision, since a token that "
    "could not be checked may have been forged.")


def auth_status() -> dict:
    """Surfaced on / so a misconfigured deploy is visible instead of silent.
    `admin_configured` is a yes/no only; no admin setting's value is ever shown."""
    return {**_auth_status(), "admin_configured": admin_configured()}


def _auth_status() -> dict:
    if not jwt:
        return {"verified": False,
                "detail": "PyJWT not installed — users cannot be told apart"}
    if not (_JWT_SECRET or _SUPABASE_URL):
        # Names only, never values — enough to catch a typo'd or unsaved key
        # without ever exposing the secret itself.
        seen = sorted(k for k in os.environ if "SUPA" in k.upper())
        return {"verified": False,
                "detail": "Neither SUPABASE_JWT_SECRET nor SUPABASE_URL is set — "
                          "users are separated by unverified token claims, which "
                          "is a stopgap, not a security boundary. Saving still "
                          "works that way; e-mail and account deletion are "
                          "refused until one is set. Once one is set, a user whose "
                          "kind of token it cannot verify is kept apart as "
                          "'unverified:<id>', and what they saved before stops "
                          "showing for them.",
                "supabase_env_keys_present": seen,
                "hint": ("No SUPABASE* variable reached the process. Check the key "
                         "spelling in Render and that the change was saved and "
                         "redeployed.") if not seen else
                        f"Found {seen} — check spelling against SUPABASE_JWT_SECRET "
                        "and SUPABASE_URL."}
    # A warning for each kind of sign-in token this server cannot verify. The
    # project can issue either kind (ca8d078), so both gaps are named: until
    # 27 Nov 2026 only the missing `cryptography` was, and a server with the
    # HS256 secret but no SUPABASE_URL showed no warning at all while no ES256
    # token could verify (wrap-up review round 2). "No auth.warning on GET /"
    # therefore means every kind of Supabase token can be checked here.
    modes, warnings = [], []
    if _JWT_SECRET:
        modes.append("HS256 (legacy secret)")
    else:
        warnings.append("HS256 sign-in tokens cannot be verified on this server: "
                        "SUPABASE_JWT_SECRET is not set.")
    if _SUPABASE_URL:
        if not _asymmetric_supported():
            # A JWKS client can be built without `cryptography`, so this used to
            # read "ES256/RS256 (JWKS)" while no such token could verify.
            modes.append("ES256/RS256 (JWKS): cannot verify, 'cryptography' is not installed")
            warnings.append("ES256/RS256 sign-in tokens cannot be verified on this server: "
                            "PyJWT needs the 'cryptography' package, which is not installed.")
        else:
            modes.append("ES256/RS256 (JWKS)" if _jwks_client() else "JWKS unreachable")
    else:
        warnings.append("ES256/RS256 sign-in tokens cannot be verified on this server: "
                        "SUPABASE_URL is not set.")
    out = {"verified": bool(_JWT_SECRET) or (bool(_SUPABASE_URL) and _asymmetric_supported()),
           "modes": modes, "audience": AUDIENCE,
           "detail": "Tokens failing verification are namespaced 'unverified:' and can "
                     "never address a verified user's data. One this server could check "
                     "cannot save anything; one it cannot check still saves under that "
                     "id, but cannot delete the account or use e-mail."}
    if warnings:
        out["warning"] = " ".join(warnings) + (
            " Users signed in with such a token are kept apart as 'unverified:<id>': "
            "they can still save, but cannot delete their account or use e-mail."
            + ID_CHANGE_CAVEAT)
    return out
