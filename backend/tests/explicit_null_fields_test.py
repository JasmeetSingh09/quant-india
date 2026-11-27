"""
explicit_null_fields_test.py — a request field that may be left out may also
be sent as null (wrap-up review round 3, 27 Nov 2026).

pydantic v2 reads `current_weights: dict = None` as "a dict, which you may
leave out": an explicit null is refused with a 422 before the route runs, and
axios sends a null key as written. The project hit this three times:

  - AdviseRequest.max_loss_pct, typed Optional[float] since;
  - MVORequest.current_weights, 16 Nov 2026: Markowitz failed at the default
    turnover penalty of 0 (Optimizer.jsx has left the key out since);
  - StrategyCompareRequest.current_weights, 27 Nov 2026: Advanced > Methods
    sent current_weights null when a holding had no live price, so the whole
    comparison failed ("current_weights: Input should be a valid dictionary")
    instead of leaving out only the "Your portfolio" row.

  1. POST /strategy/compare with each body the Methods tab can send for the
     saved Portfolio: current_weights null (a holding unpriced, as sent before
     this fix), left out (as sent since), and today's weights. The real
     compare() runs on fixed returns, so the "Your portfolio" row is checked,
     not assumed;
  2. every request model in main.py: each field that defaults to None accepts
     an explicit null, so the next one cannot repeat the trap unnoticed.

Offline: returns and optimisers replaced, rate limiter off, no network.

    cd backend && python tests/explicit_null_fields_test.py
"""
import os
import sys
import tempfile
import types
from typing import Annotated

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
BACKEND = os.path.join(HERE, "..")
sys.path.insert(0, os.path.join(BACKEND, "modules"))
sys.path.insert(0, BACKEND)
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

TMP = tempfile.mkdtemp(prefix="explicit_null_")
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

import db                         # noqa: E402
import rate_limit                 # noqa: E402
import main as M                  # noqa: E402
import portfolio_optimizer as po  # noqa: E402
import strategy_compare as sc     # noqa: E402
from fastapi.testclient import TestClient                      # noqa: E402
from pydantic import BaseModel, TypeAdapter, ValidationError   # noqa: E402

assert str(db._SQLITE_PATH).startswith(TMP), db._SQLITE_PATH
rate_limit.check = lambda request: None
client = TestClient(M.app)

PASS, FAIL = [], []


def ok(cond, label, detail=""):
    (PASS if cond else FAIL).append(label)
    print(f"  [{'ok  ' if cond else 'FAIL'}] {label}" + (f"  {detail}" if detail else ""))


# Fixed prices for the three holdings and the Nifty, as log returns, which is
# what portfolio_optimizer._get_returns gives. compare() imports these at call
# time, so replacing them on the module is enough.
TICKERS = ["INFY.NS", "TCS.NS", "HDFCBANK.NS"]
rng = np.random.default_rng(20261127)
N = 300
idx = pd.bdate_range("2024-01-01", periods=N + 1)
prices = pd.DataFrame(
    {t: 100 * np.cumprod(1 + rng.normal(mu, 0.015, N + 1))
     for t, mu in zip(TICKERS, (0.0008, 0.0005, 0.0003))},
    index=idx)
nifty = pd.DataFrame({"^NSEI": 100 * np.cumprod(1 + rng.normal(0.0004, 0.01, N + 1))},
                     index=idx)


def fake_get_returns(tickers, start, end):
    src = nifty if list(tickers) == ["^NSEI"] else prices[[t for t in tickers if t in prices]]
    return np.log(src / src.shift(1)).dropna()


po._get_returns = fake_get_returns
po.mean_variance_optimize = lambda *a, **k: {"error": "not under test"}
po.black_litterman_optimize = lambda *a, **k: {}

# What the route handed to compare(): the real compare() still runs.
CALLS = []
_real_compare = sc.compare


def spy_compare(*a, **k):
    CALLS.append(k.get("current_weights", "<not passed>"))
    return _real_compare(*a, **k)


sc.compare = spy_compare


def post(body):
    CALLS.clear()
    r = client.post("/strategy/compare", json=body)
    try:
        return r.status_code, r.json()
    except Exception:
        return r.status_code, None


def rows(data):
    return [s.get("strategy") for s in (data or {}).get("strategies", [])]


print("\n1. POST /strategy/compare: A PORTFOLIO WITH AN UNPRICED HOLDING IS STILL COMPARED")
# The body the Methods tab sent before this fix when HDFCBANK's quote failed,
# as captured from axios in review round 3.
code, data = post({"tickers": TICKERS, "current_weights": None})
ok(code == 200, "current_weights null is answered (it was a 422 'Input should be a valid dictionary')",
   f"{code} {data if code != 200 else ''}")
ok(CALLS == [None], "the route ran and passed current_weights=None to compare()", CALLS)
ok("Equal weight" in rows(data), "the methods are still compared", rows(data))
ok("Your portfolio" not in rows(data), "only the 'Your portfolio' row is left out", rows(data))

# The body the page sends since this fix: the key left out.
code, data = post({"tickers": TICKERS})
ok(code == 200 and CALLS == [None], "current_weights left out: compared, with no weights", f"{code} {CALLS}")
ok("Equal weight" in rows(data) and "Your portfolio" not in rows(data),
   "left out: the same table, with no 'Your portfolio' row", rows(data))

# Every holding priced: today's weights go through and their row is measured.
W = {"INFY.NS": 30.0, "TCS.NS": 20.0, "HDFCBANK.NS": 50.0}
code, data = post({"tickers": TICKERS, "current_weights": W})
ok(code == 200 and CALLS == [W], "today's weights reach compare() as sent", f"{code} {CALLS}")
yours = next((s for s in (data or {}).get("strategies", []) if s.get("strategy") == "Your portfolio"), None)
ok(yours is not None and yours.get("weights_pct") == W, "the 'Your portfolio' row is measured on them",
   yours and yours.get("weights_pct"))

# null is not a way round the type: a list is still refused, before compare().
code, data = post({"tickers": TICKERS, "current_weights": [30, 20, 50]})
ok(code == 422 and CALLS == [], "a list for current_weights is still a 422, and compare() never runs",
   f"{code} {CALLS}")

# The route's own refusal is unchanged: under 3 tickers is a 400 with the reason.
code, data = post({"tickers": TICKERS[:2], "current_weights": None})
ok(code == 400 and "at least 3" in str((data or {}).get("detail", "")),
   "two tickers with null weights: still the route's 400 'Need at least 3 tickers'", f"{code} {data}")

# The 16 Nov 2026 case: Markowitz with current_weights null. main.py imported
# mean_variance_optimize by name, so the route's own reference is replaced.
MVO_CALLS = []


def spy_mvo(tickers, **k):
    MVO_CALLS.append({key: k.get(key, "<not passed>") for key in ("current_weights", "max_sector_pct")})
    return {"optimal_pct": {t: 100 / len(tickers) for t in tickers}}


M.mean_variance_optimize = spy_mvo
r = client.post("/optimizer/mvo", json={"tickers": TICKERS, "current_weights": None, "max_sector_pct": None})
ok(r.status_code == 200 and MVO_CALLS == [{"current_weights": None, "max_sector_pct": None}],
   "POST /optimizer/mvo with current_weights and max_sector_pct null reaches the optimiser as None",
   f"{r.status_code} {MVO_CALLS}")


print("\n2. EVERY REQUEST MODEL IN main.py: A FIELD THAT DEFAULTS TO None ACCEPTS null")
models = sorted((obj for obj in vars(M).values()
                 if isinstance(obj, type) and issubclass(obj, BaseModel)
                 and obj is not BaseModel and obj.__module__ == M.__name__),
                key=lambda c: c.__name__)
checked, refused = [], []
for cls in models:
    for name, info in cls.model_fields.items():
        if info.is_required() or info.default is not None:
            continue
        checked.append(f"{cls.__name__}.{name}")
        # The field's own constraints (Field(..., gt=0) and the like) included,
        # where pydantic can build them outside the model.
        try:
            adapter = TypeAdapter(Annotated[(info.annotation, *info.metadata)]
                                  if info.metadata else info.annotation)
        except Exception:
            adapter = TypeAdapter(info.annotation)
        try:
            adapter.validate_python(None)
        except ValidationError:
            refused.append(f"{cls.__name__}.{name}")
ok(len(models) >= 20, f"the request models in main.py were found ({len(models)})")
for known in ("StrategyCompareRequest.current_weights", "MVORequest.current_weights",
              "AdviseRequest.max_loss_pct"):
    ok(known in checked, f"{known} is among the fields checked")
ok(not refused, f"all {len(checked)} fields that default to None accept an explicit null "
                "(type them Optional[...] = None)", refused)

# Optional does not loosen the type itself: a wrong type is still refused.
try:
    M.StrategyCompareRequest.model_validate({"tickers": TICKERS, "current_weights": "30,20,50"})
    ok(False, "a string for current_weights is refused")
except ValidationError:
    ok(True, "a string for current_weights is refused")

print("\n" + "=" * 60)
print(f"passed {len(PASS)}, failed {len(FAIL)}")
for f in FAIL:
    print(f"  FAILED: {f}")
sys.exit(1 if FAIL else 0)
