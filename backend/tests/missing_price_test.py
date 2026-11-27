"""
missing_price_test.py — a price that did not arrive is shown as missing, never
as a made-up one (AGENTS.md rule 7; wrap-up review round 2, 27 Nov 2026).

  1. Portfolio: a holding whose live price fails used to take its buy price,
     so it showed "+0.00%", status "profit", and counted in the totals as if
     the stock had not moved. Now its price, value and P&L are None, its
     status says so, and the totals, allocation and best/worst cover the
     priced holdings only, with `unpriced` naming the ones left out;
  2. Commodities: a failed USD/INR fetch used to return a fixed 84.0, and
     every rupee price was worked out from it and shown as current. Now the
     rate is None and no rupee figure is sent; dollar quotes still are.

Offline: temporary SQLite, prices and Yahoo replaced, no network.

    cd backend && python tests/missing_price_test.py
"""
import inspect
import math
import os
import sys
import tempfile
import types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "modules"))
sys.path.insert(0, os.path.join(HERE, ".."))
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

TMP = tempfile.mkdtemp(prefix="missing_price_")
os.environ["QUANT_DATA_DIR"] = TMP
os.environ.pop("DATABASE_URL", None)

import db                     # noqa: E402
import portfolio_tracker as pt  # noqa: E402
import commodities as cm      # noqa: E402

assert str(db._SQLITE_PATH).startswith(TMP), db._SQLITE_PATH

PASS, FAIL = [], []


def ok(cond, label, detail=""):
    (PASS if cond else FAIL).append(label)
    print(f"  [{'ok  ' if cond else 'FAIL'}] {label}" + (f"  {detail}" if detail else ""))


print("\n1. PORTFOLIO: A HOLDING WITHOUT A LIVE PRICE IS NOT PRICED AT ITS BUY PRICE")
QUOTES = {}
FETCHED = []


def fake_live(ticker):
    FETCHED.append(ticker)
    return QUOTES.get(ticker)


pt._live_price = fake_live
pt._company_name = lambda t: t.replace(".NS", "")
pt._init_db()
conn = db.get_conn()
conn.execute("DELETE FROM portfolio_holdings")
conn.commit()
conn.close()
U = "u-missing-price"
ok(pt.add_holding("AAA.NS", 10, 100, user_id=U).get("status") == "added", "holding AAA added")
ok(pt.add_holding("BBB.NS", 5, 200, user_id=U).get("status") == "added", "holding BBB added")

QUOTES.update({"AAA.NS": 110.0, "BBB.NS": None})          # BBB's quote fails
p = pt.get_portfolio(user_id=U)
by = {h["ticker"]: h for h in p["holdings"]}
b, a = by["BBB.NS"], by["AAA.NS"]
ok(b["current_price"] is None and b["current_value"] is None and b["pnl"] is None
   and b["pnl_pct"] is None, "the failed holding has no price, value or P&L", b)
ok(b["status"] == "price_unavailable" and b["allocation_pct"] is None,
   "  ...its status says so, and it has no allocation", b)
ok(b["buy_price"] == 200 and b["invested"] == 1000, "  ...what is known (buy price, cost) is still shown", b)
ok(p["unpriced"] == ["BBB.NS"] and p["priced_count"] == 1 and p["count"] == 2,
   "the response names the holding left out", {k: p[k] for k in ("unpriced", "priced_count", "count")})
ok(a["current_price"] == 110 and a["pnl"] == 100 and a["pnl_pct"] == 10 and a["allocation_pct"] == 100,
   "the priced holding is unchanged", a)
ok(p["total_invested"] == 1000 and p["total_current_value"] == 1100 and p["total_pnl"] == 100
   and p["total_pnl_pct"] == 10, "the totals cover the priced holding only, like with like",
   {k: p[k] for k in ("total_invested", "total_current_value", "total_pnl", "total_pnl_pct")})
ok(p["best_performer"] == {"ticker": "AAA.NS", "pnl_pct": 10}
   and p["worst_performer"] == {"ticker": "AAA.NS", "pnl_pct": 10},
   "best and worst are chosen from priced holdings", (p["best_performer"], p["worst_performer"]))

for bad in (float("nan"), float("inf"), 0, -5.0, "n/a"):
    QUOTES.update({"AAA.NS": 110.0, "BBB.NS": bad})
    p = pt.get_portfolio(user_id=U)
    ok(p["unpriced"] == ["BBB.NS"], f"a quote of {bad!r} is not a price either", p["unpriced"])

QUOTES.update({"AAA.NS": None, "BBB.NS": None})
p = pt.get_portfolio(user_id=U)
ok(all(p[k] is None for k in ("total_invested", "total_current_value", "total_pnl",
                              "total_pnl_pct", "overall_status")),
   "no live price at all: no total is stated", {k: p[k] for k in ("total_current_value", "overall_status")})
ok(p["best_performer"] is None and p["worst_performer"] is None and p["priced_count"] == 0,
   "  ...and no best or worst")

FETCHED.clear()
QUOTES.update({"AAA.NS": 110.0, "BBB.NS": 210.0})
p = pt.get_portfolio(refresh=False, user_id=U)
ok(not FETCHED and sorted(p["unpriced"]) == ["AAA.NS", "BBB.NS"]
   and all(h["current_price"] is None for h in p["holdings"]),
   "refresh=False fetches nothing, so it claims no current price either", (FETCHED, p["unpriced"]))

p = pt.get_portfolio(user_id=U)
ok(p["unpriced"] == [] and p["total_current_value"] == 10 * 110 + 5 * 210 and p["overall_status"] == "profit",
   "with every price in, the totals are the whole portfolio", p["total_current_value"])

p = pt.get_portfolio(user_id="nobody-here")
ok(p["count"] == 0 and p["unpriced"] == [] and p["total_invested"] == 0 and p["total_pnl"] == 0,
   "an empty portfolio still reads as empty, not as unknown", {k: p[k] for k in ("count", "total_pnl")})
src = inspect.getsource(pt.get_portfolio)
ok("live = buy" not in src and "else buy" not in src, "no buy-price fallback is left in get_portfolio")


print("\n2. COMMODITIES: NO USD/INR RATE MEANS NO RUPEE PRICES, NOT A FIXED 84")
STATE = {"rate": None}


class _Ticker:
    def __init__(self, ticker):
        self.ticker = ticker

    @property
    def fast_info(self):
        if self.ticker == cm.USDINR_TICKER:
            if isinstance(STATE["rate"], Exception):
                raise STATE["rate"]
            return types.SimpleNamespace(last_price=STATE["rate"])
        return types.SimpleNamespace(last_price=2000.0, previous_close=1990.0)


cm.yf = types.SimpleNamespace(Ticker=_Ticker)

for rate in (RuntimeError("rate feed down"), None, float("nan"), 0.0, -1.0):
    STATE["rate"] = rate
    ok(cm._get_usd_inr() is None, f"a USD/INR fetch giving {rate!r} gives no rate", cm._get_usd_inr())
STATE["rate"] = 83.456
ok(cm._get_usd_inr() == 83.46, "a real rate comes through, rounded to 2 dp", cm._get_usd_inr())
ok("84" not in inspect.getsource(cm._get_usd_inr).split('"""')[-1],
   "no fixed fallback rate is left in _get_usd_inr")

STATE["rate"] = RuntimeError("rate feed down")
g = cm.get_commodity_price("gold")
ok(g.get("usd_inr_rate") is None and "price_inr" not in g and "india" not in g,
   "one commodity: rate null, no rupee price, no India estimate", {k: g.get(k) for k in ("usd_inr_rate", "price_inr")})
ok(isinstance(g.get("price"), float) and g.get("unit") == "USD/10g", "  ...the dollar quote is still there", g.get("price"))
allc = cm.get_all_commodities()
entries = [e for cat in allc["categories"].values() for e in cat]
ok(allc["usd_inr_rate"] is None and entries and not any("price_inr" in e or "india" in e for e in entries),
   "all commodities: rate null and no rupee figure anywhere", allc["usd_inr_rate"])
energy = cm.get_commodities_by_category("energy")
ok(energy and not any("price_inr" in e for e in energy), "by category: no rupee figure")
mcx = cm.get_mcx_summary()
ok(mcx["usd_inr_rate"] is None and mcx["commodities"]
   and all(c["price_inr"] is None and isinstance(c["price_usd"], float) for c in mcx["commodities"]),
   "dashboard summary: price_inr null, price_usd kept", mcx["usd_inr_rate"])

STATE["rate"] = 83.5
g = cm.get_commodity_price("gold")
ok(g.get("usd_inr_rate") == 83.5 and math.isclose(g["price_inr"], round(g["price"] * 83.5, 2))
   and g.get("india", {}).get("india_est_inr_per_10g"),
   "with a rate, rupee prices and the India estimate are worked out from it", g.get("price_inr"))
mcx = cm.get_mcx_summary()
ok(all(math.isclose(c["price_inr"], round(c["price_usd"] * 83.5, 2)) for c in mcx["commodities"]),
   "  ...and the dashboard summary converts at that rate")
etf = cm.get_commodity_price("gold_etf_india")
ok("usd_inr_rate" not in etf and "price_inr" not in etf, "rupee-quoted ETFs need no rate at all")

print("\n" + "=" * 60)
print(f"passed {len(PASS)}, failed {len(FAIL)}")
for f in FAIL:
    print(f"  FAILED: {f}")
sys.exit(1 if FAIL else 0)
