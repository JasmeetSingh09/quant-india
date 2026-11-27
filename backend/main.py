"""
main.py — FastAPI application for the Indian Stock Investor Intelligence Platform.

Endpoints:
  GET  /stock/price              — current price + change
  GET  /stock/metrics            — full financial metrics + health score
  GET  /stock/news               — company-specific news
  GET  /stock/sentiment          — FinBERT sentiment over recent news
  POST /watchlist/add            — add ticker to watchlist
  GET  /watchlist                — get full watchlist with live prices
  DELETE /watchlist/remove       — remove ticker from watchlist
  POST /simulator/backtest       — backtest a portfolio
  GET  /simulator/challenges     — list weekly challenges
  POST /simulator/challenge/submit — submit a challenge answer
  POST /alerts/test              — send a test Gmail alert
  GET  /news/macro               — macro news with causal chain
  GET  /news/market              — market-wide news

Run with: uvicorn main:app --reload --port 8000
"""

import os
import sys
from pathlib import Path
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Query, Depends, Header
from fastapi.middleware.cors import CORSMiddleware
from typing import Optional
from pydantic import BaseModel, Field

load_dotenv(Path(__file__).parent / ".env")
FRONTEND_URL = os.getenv("FRONTEND_URL", "http://localhost:5173")

# When a Render persistent disk is mounted at /app/data, point all state files
# there so they survive redeploys.  Falls back to the app root locally.
DATA_DIR = Path(os.getenv("DATA_DIR", str(Path(__file__).parent / "data")))
DATA_DIR.mkdir(parents=True, exist_ok=True)
os.environ.setdefault("QUANT_DATA_DIR", str(DATA_DIR))

# Ensure modules directory is on the path
sys.path.insert(0, str(Path(__file__).parent / "modules"))

from data_fetcher import get_current_price, get_company_info, search_stock, get_all_nse_tickers, get_intraday_data
from stock_universe import (
    search_stocks, get_stock_by_symbol, get_all_symbols,
    get_universe_stats, ensure_universe_loaded, refresh_nse_stocks, refresh_bse_stocks,
)
from commodities import (
    get_commodity_price, get_all_commodities, get_commodity_history,
    get_commodities_by_category, get_mcx_summary, COMMODITIES,
)
from news import get_stock_news, get_macro_news, get_market_wide_news, start_news_scheduler
from sentiment import score_headline, summarise_sentiment
from watchlist import add_to_watchlist, remove_from_watchlist, get_watchlist
from auth import current_user_id, current_user_email   # per-user data (returns 'public'/None when anonymous)
from auth import require_user_id   # writes the caller's own data: never anonymous or a failed check (27 Nov 2026)
from auth import require_admin   # owner-only actions; fails closed when no admin is configured
from auth import require_mail_identity   # sends mail / stores an address: verified + confirmed only
from auth import events_allowed   # product events: verified + 18+ confirmed only (V4-02, 19 Nov 2026)
from alerts import send_test_alert, send_multi_signal_alert, start_alert_scheduler, run_watchlist_alert_check
from alpha_model import compute_alpha_score, scan_alpha, retrain_weights, explain_signal, top_picks, warm_top_picks
from prediction_tracker import snapshot as log_predictions_snapshot, evaluate as evaluate_predictions
from portfolio_optimizer import (
    mean_variance_optimize, black_litterman_optimize,
    efficient_frontier, optimize_with_alpha_views,
    hierarchical_risk_parity, risk_decomposition,
    equal_risk_contribution, maximum_diversification, min_cvar_optimize,
)
from regime_detector import detect_regime
from monte_carlo import simulate as mc_simulate, compare_methods as mc_compare
from black_scholes import black_scholes as bs_price, implied_volatility as bs_iv, payoff_curve as bs_payoff
from momentum_backtest import momentum_backtest as run_momentum_backtest, low_vol_backtest as run_low_vol_backtest
from seasonality import seasonality_analysis
from garch_vol import forecast_vol as garch_forecast, test_vs_naive as garch_test
from screener import screen as run_screen, get_sectors, get_screener_status, ensure_screener_cache, build_screener_cache
from portfolio_tracker import add_holding, remove_holding, get_portfolio
from calculators import sip_calculator, lumpsum_calculator, capital_gains_tax
from overfitting import analyze_ticker as deflated_sharpe_ticker
from risk_management import recommend_position, kelly_fraction, vol_target_weight
from pairs_trading import find_cointegrated_pairs, analyze_pair, backtest_pair
from fama_french import factor_regression, build_factors
from research import (
    sentiment_alpha_study, momentum_study, mean_reversion_study,
    correlation_study, macro_sector_signal_study, full_research_report,
)
from metrics import get_full_metrics, peer_comparison, dupont_analysis, financial_health_score
from simulator import (
    backtest, compare_scenarios,
    start_simulation, get_simulation_pnl, get_simulation_history,
    list_simulations, delete_simulation, add_position, remove_position,
    get_challenges, submit_challenge,
    save_portfolio, load_portfolio, list_portfolios,
)

app = FastAPI(
    title="Indian Stock Investor Intelligence Platform",
    description="AI-powered NSE stock analysis with news, sentiment, alerts, and backtesting.",
    version="1.0.0",
)

_ALLOWED_ORIGINS = list(filter(None, [
    FRONTEND_URL,
    "http://localhost:5173",
    "http://localhost:4173",   # vite preview
    "http://localhost:3000",
]))

app.add_middleware(
    CORSMiddleware,
    # No cookies/credentials → any origin is fine for CORS. CORS is NOT access
    # control: owner-only routes use Depends(require_admin), user data is read
    # with Depends(current_user_id) and written with Depends(require_user_id)
    # (access-control audit, 2026-10-17; wrap-up review, 27 Nov 2026).
    # This avoids fragile exact-URL matching with Vercel's production + preview URLs.
    # (FRONTEND_URL is still honoured above for documentation/clarity.)
    allow_origins=["*"],
    allow_origin_regex=r"https://.*\.vercel\.app",
    allow_methods=["*"],
    allow_headers=["*"],
    allow_credentials=False,
)


@app.middleware("http")
async def _rate_limit(request, call_next):
    """
    Keep one caller from exhausting the instance for everyone else.

    Deliberately fails OPEN: if the limiter itself errors, the request is served.
    A bug in the throttle must never become an outage — that would be a worse
    version of the problem it exists to prevent.
    """
    try:
        from rate_limit import check
        hit = check(request)
        # check() is async (token verification runs off the event loop, Codex
        # review R1); tests may swap in a plain function.
        if hasattr(hit, "__await__"):
            hit = await hit
        if hit:
            from fastapi.responses import JSONResponse
            # This middleware runs outside CORSMiddleware (registered after
            # it), so a 429 answered here never got CORS headers and browsers
            # reported a CORS failure instead of "Too many requests" (18 Nov
            # 2026). Same policy as CORSMiddleware above: any origin, no
            # credentials.
            return JSONResponse(
                status_code=429,
                content={"detail": hit["detail"]},
                headers={"Retry-After": str(hit["retry_after"]),
                         "Access-Control-Allow-Origin": "*",
                         "Access-Control-Expose-Headers": "Retry-After"})
    except Exception as e:
        # Still fails open, but no longer silently: a limiter that has stopped
        # working should be visible in the logs (access-control audit, 2026-10-17).
        print(f"[rate_limit] WARNING: limiter failed, request served unthrottled: "
              f"{type(e).__name__}")
    return await call_next(request)


def _start_picks_scheduler():
    """Refresh the Top Picks cache every 6h, matching its TTL.

    A full scan of the 30-stock universe costs ~25 min on Render (FinBERT +
    throttled Yahoo), so a short interval would leave the instance scanning
    almost continuously and risk an OOM restart. The factors are daily-frequency
    data, so 6h loses nothing.
    """
    try:
        from datetime import datetime as _dt0, timedelta as _td0
        from apscheduler.schedulers.background import BackgroundScheduler
        sched = BackgroundScheduler(daemon=True)
        # next_run_time matters more than the interval here. An APScheduler
        # interval job first fires AFTER one interval, so with no start time
        # Top Picks stayed cold for six hours after every deploy or restart —
        # and a cold call rescores thirty stocks live through Yahoo and FinBERT,
        # which is the 30-60 seconds the page's own loading message apologises
        # for. Warming a minute after boot means the first visitor finds it
        # ready instead of paying for it.
        sched.add_job(warm_top_picks, "interval", hours=6, id="warm_top_picks",
                      replace_existing=True,
                      next_run_time=_dt0.now() + _td0(seconds=60))

        # The dashboard's track-record panel took eighteen seconds: ~14,000
        # logged predictions re-graded against a price history for 2,600
        # tickers, recomputed on every page load even though the answer only
        # changes when a scan logs a new snapshot. It is cached now, and warmed
        # here just inside the cache TTL so the cache is never cold when a
        # visitor arrives — the server pays the cost on a timer instead of a
        # user paying it on arrival.
        def _warm_track():
            # Every horizon the UI offers, not just the default. The cache is
            # keyed on min_days because a different horizon is a different
            # question, so warming only 21 left the other three buttons cold —
            # switching horizon then paid the full recomputation and the panel
            # sat on a spinner for six seconds. These are the four the dashboard
            # actually renders.
            try:
                for horizon in (21, 14, 7, 3):
                    evaluate_predictions(min_days=horizon)
            except Exception as _e:
                print(f"[warm] track record: {type(_e).__name__}")

        sched.add_job(_warm_track, "interval", minutes=25, id="warm_track",
                      replace_existing=True,
                      next_run_time=_dt0.now() + _td0(seconds=25))

        def _warm_regime():
            try:
                from regime_detector import detect_regime
                detect_regime()
            except Exception as _e:
                print(f"[warm] regime: {type(_e).__name__}")

        sched.add_job(_warm_regime, "interval", minutes=25, id="warm_regime",
                      replace_existing=True,
                      next_run_time=_dt0.now() + _td0(seconds=40))

        def _warm_integrity():
            try:
                from integrity_evidence import warm
                warm()
            except Exception as _e:
                print(f"[warm] integrity: {type(_e).__name__}")

        # The audit behind this takes ~22 seconds. Warmed on a timer so the
        # evidence layer is instant on a page load rather than blocking one.
        sched.add_job(_warm_integrity, "interval", hours=6, id="warm_integrity",
                      replace_existing=True,
                      next_run_time=_dt0.now() + _td0(minutes=2))
        # NSE publishes bhavcopy after the close; a daily pull keeps the
        # independent fallback fresh without anyone remembering to.
        from bhavcopy import fetch_day
        sched.add_job(fetch_day, "cron", hour=20, id="bhavcopy_daily")
        # ...and a second pass that repairs what the nightly cron missed.
        # The cron above fires once and does not retry, so any single failure —
        # a restart, a blip, a late publish — dropped that trading day for good;
        # bhavcopy_resume did not catch it either, because it only extends
        # history backwards and calls itself complete once it reaches the floor.
        # Production lost Monday 2026-09-07 in exactly that gap. This looks at
        # the recent window instead, and costs one query when it is intact.
        from bhavcopy import backfill_recent
        sched.add_job(backfill_recent, "interval", hours=6,
                      id="bhavcopy_recent", replace_existing=True,
                      next_run_time=_dt0.now() + _td0(minutes=3))
        # Keep the history build alive. Two lessons are baked in here.
        #
        # The first attempt called asyncio.get_event_loop() from inside this
        # sync function. There is no current loop in a scheduler context, so it
        # raised, the bare except swallowed it, and the resume never ran once —
        # a silent no-op that looked exactly like a working feature.
        #
        # The second lesson is that a startup-only resume would not have helped
        # anyway. The backfill died three times TODAY without any restart:
        # under load, when a rebuild competed for the database, and once for no
        # visible reason. A job that only recovers at boot cannot recover from
        # that. So this polls.
        #
        # resume_if_incomplete already returns early when a run is in progress
        # or when history reaches the archive floor, so a poll costs one query
        # and the interval can be short without being wasteful.
        # Imported locally: main.py has no module-level datetime, and relying
        # on one that is not there would raise NameError into the outer bare
        # except — reintroducing the exact silent failure this block exists to
        # remove.
        from datetime import datetime as _dt, timedelta as _td
        from bhavcopy import resume_if_incomplete
        sched.add_job(resume_if_incomplete, "interval", minutes=15,
                      id="bhavcopy_resume", replace_existing=True,
                      next_run_time=_dt.now() + _td(seconds=45))

        # The screener cache has the identical failure mode: built once at
        # startup, and if that build loses a race the stocks page renders empty
        # until a human notices and triggers a refresh. It did exactly that
        # today. Same treatment — check periodically, rebuild only if empty.
        def _ensure_screener():
            try:
                st = get_screener_status() or {}
                if not st.get("cached_stocks"):
                    build_screener_cache()
            except Exception:
                pass

        # The universe scan had no recurring guard — start_scan ran once at
        # startup and that was the entire cadence. Production went nine days
        # without a completed cycle because a pass takes hours and the instance
        # does not stay up that long. Factor history cannot be backfilled, so
        # every one of those days is gone. Same guard as the two below it,
        # added after the same failure.
        from universe_scan import resume_if_incomplete as _resume_scan

        def _ensure_scan():
            try:
                r = _resume_scan()
                if r.get("action") == "started":
                    print(f"[scan] resumed cycle {r.get('cycle')} "
                          f"({r.get('already_scored')} already scored)")
            except Exception as _e:
                print(f"[scan] resume guard failed: {type(_e).__name__}")

        sched.add_job(_ensure_scan, "interval", minutes=10,
                      id="scan_resume", replace_existing=True,
                      next_run_time=_dt.now() + _td(seconds=120))

        # The dashboard's leaderboard and tiered picks are served from
        # swr_cache, which only fills on first request. After a restart that
        # first visitor waited 40-110 s (2026-09-21, measured on production).
        # Fill both shortly after boot instead, with the same keys the
        # dashboard asks for, so no visitor pays for the restart.
        def _warm_dashboard():
            from swr_cache import cached
            try:
                from universe_scan import top_by_tier
                cached("universe_top:10", 300, lambda: top_by_tier(n=10))
            except Exception as _e:
                print(f"[warm] universe top: {type(_e).__name__}")
            try:
                from leaderboard import top_simulations
                cached("leaderboard:5", 300, lambda: top_simulations(n=5))
            except Exception as _e:
                print(f"[warm] leaderboard: {type(_e).__name__}")

        sched.add_job(_warm_dashboard, "date", id="warm_dashboard",
                      replace_existing=True,
                      run_date=_dt.now() + _td(seconds=100))
        # And keep them fresh. The cache only refreshed when someone asked, so
        # the first visitor after a quiet spell got the old answer however old
        # it was: on 16 Nov the picks still served the 29 Oct cycle (bug hunt
        # V4-05). Asking every 30 minutes makes any stale entry refresh in the
        # background, so a served answer is at most ~30 minutes behind the
        # last scan, at the cost of one recompute per half hour.
        sched.add_job(_warm_dashboard, "interval", minutes=30, id="refresh_dashboard",
                      replace_existing=True,
                      next_run_time=_dt.now() + _td(minutes=30))

        sched.add_job(_ensure_screener, "interval", minutes=20,
                      id="screener_guard", replace_existing=True,
                      next_run_time=_dt.now() + _td(seconds=90))
        sched.start()
    except Exception:
        pass


@app.on_event("startup")
async def startup():
    """On startup: load full NSE+BSE universe and start news refresh scheduler."""
    # Never let a diagnostic abort startup: a NameError in auth_status once
    # crash-looped the whole service (Exited with status 3) purely because it
    # was reporting configuration. Reporting must not be able to take the app
    # down.
    try:
        from auth import auth_status
        _a = auth_status()
        if _a.get("warning") or not _a.get("verified"):
            print(f"[auth] WARNING: {_a.get('warning') or _a.get('detail')}")
    except Exception as _e:
        print(f"[auth] WARNING: could not determine auth status: {_e}")

    # Resume/begin the full-universe alpha scan in the background. It writes
    # progress after every stock, so a redeploy mid-scan continues rather than
    # restarting — which matters because this service restarts often and a full
    # pass takes hours. Wrapped: a scan problem must never block startup.
    try:
        from weekly_digest import start_digest_scheduler
        print(f"[digest] {start_digest_scheduler()}")
    except Exception as _e:
        print(f"[digest] WARNING: scheduler not started: {_e}")

    try:
        from data_health import probe
        _h = probe()
        if not _h["healthy"]:
            print(f"[data] WARNING: upstream degraded — {_h['notes']}")
    except Exception as _e:
        print(f"[data] WARNING: health probe failed: {_e}")

    try:
        from universe_scan import start_scan
        print(f"[scan] {start_scan().get('action')}")
    except Exception as _e:
        print(f"[scan] WARNING: could not start universe scan: {_e}")
    import asyncio

    # The stock lists, then the screener cache, in ONE background task. Started
    # as two tasks they wrote the same SQLite file at once: the screener held
    # the write lock while waiting on Yahoo, and the stock list refresh failed
    # with "database is locked" (docs/PHASE2_FINDINGS_2026-09-14.md).
    def _load_local_caches():
        for step in (ensure_universe_loaded, ensure_screener_cache):
            try:
                step()
            except Exception as _e:
                print(f"[startup] {step.__name__} failed: {type(_e).__name__}: {_e}")

    # In the background so startup is not blocked.
    loop = asyncio.get_event_loop()
    loop.run_in_executor(None, _load_local_caches)
    start_news_scheduler()
    start_alert_scheduler(interval_minutes=30)   # auto-check watchlists for alerts
    from prediction_tracker import start_prediction_scheduler, snapshot as _snap
    start_prediction_scheduler()                 # daily auto-log of picks (track record)
    loop.run_in_executor(None, _snap)            # log one snapshot now (non-blocking)
    # Warm the Top Picks cache in the background so the endpoint never blocks on
    # the slow (FinBERT + Yahoo) scan, and refresh it periodically.
    loop.run_in_executor(None, warm_top_picks)
    _start_picks_scheduler()


# ---------------------------------------------------------------------------
# Request / response models
# ---------------------------------------------------------------------------

class WatchlistAddRequest(BaseModel):
    ticker: str
    # Above 0 and finite: a 0% threshold fired on every 30-minute check
    # (V4-04 / R4, 19 Nov 2026). The alerts job refuses one too.
    price_alert_pct: float = Field(5.0, gt=0, allow_inf_nan=False)
    sentiment_alert: bool = True


class SimulationStartRequest(BaseModel):
    name: str
    holdings: dict
    initial_value: float = 100_000

class SimAddRequest(BaseModel):
    ticker: str
    amount: float = 10_000

class BacktestRequest(BaseModel):
    holdings: dict
    start_date: str
    # Optional[...] wherever the default is None: `str = None` accepts a
    # missing key but answers an explicit null with a 422 (see
    # StrategyCompareRequest; tests/explicit_null_fields_test.py, 27 Nov 2026).
    end_date:   Optional[str] = None
    initial_value: float = 100_000

class CompareRequest(BaseModel):
    scenarios: list          # [{name, holdings}, ...]
    start_date: str
    end_date:   Optional[str] = None
    initial_value: float = 100_000


class PortfolioSaveRequest(BaseModel):
    name: str
    holdings: dict


class ChallengeSubmitRequest(BaseModel):
    challenge_id: str
    user_pick:    dict


class MomentumStudyRequest(BaseModel):
    tickers: list
    lookback_months: int = 6
    holding_months:  int = 1
    start_year:      int = 2019

class CorrelationStudyRequest(BaseModel):
    tickers: list
    start_date: Optional[str] = None
    end_date:   Optional[str] = None
    period_months: int = 12

class ScanRequest(BaseModel):
    tickers: list
    weights: Optional[dict] = None

class MVORequest(BaseModel):
    tickers: list
    period_months: int = 24
    target: str = "max_sharpe"
    min_weight: float = 0.0
    max_weight: float = 1.0
    risk_free_pct: float = 6.5     # RBI repo proxy; users can pick G-Sec/custom
    current_weights: Optional[dict] = None   # {ticker: weight%} of the portfolio you hold now
    turnover_lambda: float = 0.0   # >0 penalises trading away from current_weights
    # Capping each STOCK still allows 90% in one sector. This caps the sector.
    max_sector_pct: Optional[float] = None

class BLRequest(BaseModel):
    tickers: list
    sentiment_views: dict = {}   # {ticker: [expected_excess, confidence]}; empty = pure market equilibrium
    period_months: int = 24
    tau: float = 0.05

class FrontierRequest(BaseModel):
    tickers: list
    period_months: int = 24
    n_points: int = 50
    risk_free_pct: float = 6.5

class AlphaViewsRequest(BaseModel):
    tickers: list
    period_months: int = 24
    risk_free_pct: float = 6.5
    tau: float = 0.05              # BL prior uncertainty: lower = trust equilibrium more

class PairsFindRequest(BaseModel):
    tickers: list
    period_months: int = 24

class PairAnalyzeRequest(BaseModel):
    stock_a: str
    stock_b: str
    period_months: int = 12
    entry_z: float = 2.0
    exit_z:  float = 0.5

class PairBacktestRequest(BaseModel):
    stock_a: str
    stock_b: str
    period_months: int = 36
    entry_z: float = 2.0
    exit_z:  float = 0.5

class MonteCarloRequest(BaseModel):
    holdings: dict
    initial_value: float = 100_000
    horizon_days:  int = 252
    n_simulations: int = 10_000
    method: str = "bootstrap"
    # A value the user is aiming at. Answered as a share of simulations, never
    # as the chance of reaching it.
    target_value: Optional[float] = None

class BlackScholesRequest(BaseModel):
    spot:        float
    strike:      float
    days_to_expiry: float = 30      # calendar days; converted to years server-side
    rate_pct:    float = 6.5        # RBI repo-ish default
    vol_pct:     float = 22.0
    option_type: str = "call"

class ImpliedVolRequest(BaseModel):
    market_price: float
    spot:         float
    strike:       float
    days_to_expiry: float = 30
    rate_pct:     float = 6.5
    option_type:  str = "call"

class MacroSignalRequest(BaseModel):
    macro_keyword: str
    sector_ticker: str
    days_back:     int = 365
    forward_days:  int = 5

class MultiSignalAlertRequest(BaseModel):
    ticker: str
    company_name: str
    price_change_pct: float
    current_price: float
    sentiment_label: str
    confidence_pct: float
    headline: str


# ---------------------------------------------------------------------------
# Stock endpoints
# ---------------------------------------------------------------------------

@app.get("/stock/price")
def stock_price(ticker: str = Query(..., description="NSE ticker e.g. RELIANCE.NS")):
    """Get current price, daily change, and volume for an NSE stock."""
    result = get_current_price(ticker)
    if "error" in result:
        raise HTTPException(status_code=404, detail=result["error"])
    return result


@app.get("/stock/intraday")
def stock_intraday(
    ticker: str = Query(..., description="NSE ticker e.g. RELIANCE.NS"),
    interval: str = Query("5m", description="1m | 5m | 15m"),
    period: str = Query("1d", description="1d | 5d | 1mo"),
):
    """
    Intraday price bars for a moving chart. Falls back to daily candles
    if intraday data isn't available (market closed / rate limited).
    Poll this every ~30s on the frontend to make the chart update live.
    """
    result = get_intraday_data(ticker, interval=interval, period=period)
    if "error" in result and not result.get("candles"):
        raise HTTPException(status_code=404, detail=result["error"])
    return result


@app.get("/stock/volatility-forecast")
def stock_volatility_forecast(
    ticker: str = Query(..., description="NSE ticker e.g. RELIANCE.NS"),
    horizon: int = Query(5, description="Days to forecast"),
):
    """
    GARCH(1,1) volatility forecast — predicts upcoming risk by modelling
    volatility clustering. Beats naive trailing-std forecasts (validated OOS).
    """
    result = garch_forecast(ticker, horizon=horizon)
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    return result


# ---------------------------------------------------------------------------
# Thesis records (#4 in docs/PROPOSAL_PRODUCT_ADDITIONS_2026-09-23.md): the
# signed-in user's own reasoning. Every route refuses anonymous visitors, every
# write also refuses a token that fails a check this server can make
# (require_user_id, 27 Nov 2026), and a thesis belonging to someone else reads
# as "not found".
# ---------------------------------------------------------------------------

def _thesis_user(user_id: str) -> str:
    from auth import PUBLIC_USER
    if not user_id or user_id == PUBLIC_USER:
        raise HTTPException(status_code=401, detail="Sign in to keep thesis records.")
    return user_id


def _thesis_call(fn, *args):
    from thesis_records import ThesisError, NotFound
    try:
        return fn(*args)
    except ThesisError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except NotFound as e:
        raise HTTPException(status_code=404, detail=str(e))


@app.post("/theses")
def thesis_create(body: dict, user_id: str = Depends(require_user_id)):
    """Open a thesis: stance, horizon, reasons, bear case and at least one
    'what would make me wrong' trigger."""
    from thesis_records import create
    return _thesis_call(create, _thesis_user(user_id), body)


@app.get("/theses")
def thesis_list(user_id: str = Depends(current_user_id)):
    from thesis_records import list_for
    return {"theses": _thesis_call(list_for, _thesis_user(user_id))}


@app.get("/theses/{thesis_id}")
def thesis_get(thesis_id: int, user_id: str = Depends(current_user_id)):
    """A thesis with every revision and whether its measurable triggers have
    been met. Flags only; nothing is closed automatically."""
    from thesis_records import get
    return _thesis_call(get, _thesis_user(user_id), thesis_id)


@app.post("/theses/{thesis_id}/revisions")
def thesis_revise(thesis_id: int, body: dict, user_id: str = Depends(require_user_id)):
    """Change the view by adding a revision, which must say what changed.
    Earlier revisions are never edited."""
    from thesis_records import revise
    return _thesis_call(revise, _thesis_user(user_id), thesis_id, body)


@app.post("/theses/{thesis_id}/close")
def thesis_close(thesis_id: int, body: dict, user_id: str = Depends(require_user_id)):
    from thesis_records import close
    return _thesis_call(close, _thesis_user(user_id), thesis_id, (body or {}).get("reason"))


@app.delete("/theses/{thesis_id}")
def thesis_delete(thesis_id: int, user_id: str = Depends(require_user_id)):
    """The user's own data: deletes the thesis and all its revisions."""
    from thesis_records import delete
    return _thesis_call(delete, _thesis_user(user_id), thesis_id)


@app.get("/stock/compare")
def stock_compare(
    tickers: str = Query(..., description="2 to 6 comma-separated tickers, e.g. TCS.NS,INFY.NS"),
    period: str = Query("1y", description="6m, 1y, 3y or 5y"),
):
    """Stocks side by side: growth of Rs 100, drawdowns, value, quality, risk
    and the model's view. Read-only. Past risk only; fundamentals are Yahoo's
    current view. Approved: docs/PROPOSAL_PRODUCT_ADDITIONS_2026-09-23.md (#2)."""
    from stock_compare import compare_cached
    r = compare_cached([t for t in tickers.split(",")], period)
    if "error" in r:
        raise HTTPException(status_code=400, detail=r["error"])
    return r


@app.get("/stock/fundamentals-history")
def stock_fundamentals_history(ticker: str = Query(..., description="NSE ticker e.g. TCS.NS")):
    """A stock's last four or five years of results, plus recent quarters: revenue,
    profit, margins, return on equity, debt and cash flow. Read-only. Yahoo's
    latest figures, not point-in-time; a figure Yahoo lacks is null, never 0."""
    from stock_analysis import fundamentals_history_cached
    from stock_compare import normalise
    t = normalise([ticker])
    if not t:
        raise HTTPException(status_code=400, detail="Give a ticker, e.g. TCS.NS")
    r = fundamentals_history_cached(t[0])
    if "error" in r:
        raise HTTPException(status_code=404, detail=r["error"])
    return r


@app.get("/stock/technicals")
def stock_technicals(
    ticker: str = Query(..., description="NSE ticker e.g. TCS.NS"),
    period: str = Query("1y", description="3m, 6m, 1y or 2y"),
):
    """Daily candles with standard indicators (moving averages, Bollinger bands,
    RSI, MACD, ATR, volume) and plain readings of the latest bar. Read-only.
    Descriptive: none of these indicators has been tested by this project, so
    nothing here is a buy or sell signal."""
    from stock_analysis import technicals_cached
    from stock_compare import normalise
    t = normalise([ticker])
    if not t:
        raise HTTPException(status_code=400, detail="Give a ticker, e.g. TCS.NS")
    r = technicals_cached(t[0], period)
    if "error" in r:
        code = 400 if r["error"].startswith("Period") else 404
        raise HTTPException(status_code=code, detail=r["error"])
    return r


@app.get("/stock/metrics")
def stock_metrics(ticker: str = Query(..., description="NSE ticker e.g. RELIANCE.NS")):
    """
    Full financial metrics including P/E, EV/EBITDA, ROE, DuPont analysis,
    Piotroski F-Score, and a 0-100 health score.
    """
    metrics  = get_full_metrics(ticker)
    health   = financial_health_score(ticker)
    dupont   = dupont_analysis(ticker)
    peers    = peer_comparison(ticker)
    # A bank has no cost of goods sold and no working-capital cycle, so gross
    # margin, current ratio and EV/EBITDA are not missing from its page — they
    # do not exist for it. Sent alongside so the UI can say which of the two
    # a dash actually means.
    from metric_applicability import annotate
    return {
        "metrics":   metrics,
        "applicability": annotate(metrics),
        "health":    health,
        "dupont":    dupont,
        "peers":     peers,
    }


@app.get("/stock/news")
def stock_news(
    ticker: str = Query(..., description="NSE ticker e.g. RELIANCE.NS"),
    days_back: int = Query(7, description="How many days of news to fetch"),
):
    """Fetch company-specific news headlines for an NSE ticker."""
    articles = get_stock_news(ticker, days_back=days_back)
    return {"ticker": ticker, "articles": articles, "count": len(articles)}


@app.get("/stock/sentiment")
def stock_sentiment(
    ticker: str = Query(..., description="NSE ticker e.g. RELIANCE.NS"),
    days_back: int = Query(7, description="How many days of news to score"),
):
    """
    Fetch company news and run FinBERT sentiment scoring.
    Returns per-article scores and an overall sentiment summary with trend.
    """
    articles = get_stock_news(ticker, days_back=days_back)
    if not articles:
        return {"ticker": ticker, "error": "No news found", "articles": []}
    summary  = summarise_sentiment(articles)
    return {"ticker": ticker, "summary": summary}


# ---------------------------------------------------------------------------
# Watchlist endpoints
# ---------------------------------------------------------------------------

@app.post("/watchlist/add")
def watchlist_add(req: WatchlistAddRequest, user_id: str = Depends(require_user_id)):
    """Add an NSE ticker to the watchlist with price and sentiment alert settings."""
    result = add_to_watchlist(
        ticker=req.ticker,
        price_alert_pct=req.price_alert_pct,
        sentiment_alert=req.sentiment_alert,
        user_id=user_id,
    )
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    return result


@app.get("/watchlist")
def watchlist_get(refresh: bool = Query(True, description="Refresh live prices"),
                  user_id: str = Depends(current_user_id)):
    """Return all watchlist entries with current prices and alert status."""
    return {"watchlist": get_watchlist(refresh_prices=refresh, user_id=user_id)}


@app.delete("/watchlist/remove")
def watchlist_remove(ticker: str = Query(..., description="NSE ticker to remove"),
                     user_id: str = Depends(require_user_id)):
    """Remove a ticker from the watchlist."""
    result = remove_from_watchlist(ticker, user_id=user_id)
    if "error" in result:
        raise HTTPException(status_code=404, detail=result["error"])
    return result


# ---------------------------------------------------------------------------
# Simulator — Real-time (paper trading)
# ---------------------------------------------------------------------------

@app.post("/simulator/realtime/start")
def sim_start(req: SimulationStartRequest, user_id: str = Depends(require_user_id)):
    """
    Start a real-time paper trading simulation.

    Records today's live entry prices for each stock.
    Call GET /simulator/realtime/{name} anytime to see live P&L.

    Body example:
      {"name": "my_hdfc_bet", "holdings": {"HDFCBANK.NS": 60, "TCS.NS": 40}, "initial_value": 100000}
    """
    result = start_simulation(req.name, req.holdings, req.initial_value, user_id=user_id)
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    return result


@app.get("/simulator/realtime/{name}")
def sim_pnl(name: str, user_id: str = Depends(current_user_id)):
    """
    Fetch live P&L for a running simulation.

    Returns per-stock: entry price, current price, ₹ gain/loss, % gain/loss.
    Also returns overall portfolio value and total P&L.
    """
    result = get_simulation_pnl(name, user_id=user_id)
    if "error" in result:
        raise HTTPException(status_code=404, detail=result["error"])
    return result


@app.get("/simulator/realtime/{name}/history")
def sim_history(name: str, user_id: str = Depends(current_user_id)):
    """
    P&L snapshot history for a simulation — use to draw a portfolio value chart.
    A call to the P&L endpoint saves a snapshot, at most one per simulation
    every 5 minutes (simulator.SNAPSHOT_EVERY, 27 Nov 2026).
    """
    result = get_simulation_history(name, user_id=user_id)
    if "error" in result:
        raise HTTPException(status_code=404, detail=result["error"])
    return result


@app.get("/simulator/realtime")
def sim_list(user_id: str = Depends(current_user_id)):
    """List all active real-time simulations."""
    return {"simulations": list_simulations(user_id=user_id)}


@app.post("/simulator/realtime/{name}/add")
def sim_add(name: str, req: SimAddRequest, user_id: str = Depends(require_user_id)):
    """
    Add (buy) a stock into a running simulation at today's live price, funded by
    fresh capital. Body: {"ticker": "INFY.NS", "amount": 10000}
    """
    result = add_position(name, req.ticker, req.amount, user_id=user_id)
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    return result


@app.post("/simulator/realtime/{name}/remove")
def sim_remove(name: str, req: SimAddRequest, user_id: str = Depends(require_user_id)):
    """
    Remove (sell) a stock from a running simulation at today's live price and
    report realized P&L. Body: {"ticker": "INFY.NS"} (amount ignored).
    """
    result = remove_position(name, req.ticker, user_id=user_id)
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    return result


@app.delete("/simulator/realtime/{name}")
def sim_delete(name: str, user_id: str = Depends(require_user_id)):
    """Delete a real-time simulation and all its data."""
    result = delete_simulation(name, user_id=user_id)
    if "error" in result:
        raise HTTPException(status_code=404, detail=result["error"])
    return result


# ---------------------------------------------------------------------------
# Simulator — Historic backtest
# ---------------------------------------------------------------------------

@app.post("/simulator/historic")
def sim_historic(req: BacktestRequest):
    """
    Backtest a portfolio over a historical date range.

    start_date is required (e.g. "2019-01-01").
    Returns CAGR, Sharpe, max drawdown, monthly return heatmap,
    day-by-day chart data, and Nifty 50 comparison.

    Body example:
      {
        "holdings": {"HDFCBANK.NS": 100},
        "start_date": "2019-01-01",
        "end_date": "2022-12-31",
        "initial_value": 100000
      }
    """
    result = backtest(req.holdings, req.start_date, req.end_date, req.initial_value)
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    return result


@app.post("/simulator/compare")
def sim_compare(req: CompareRequest):
    """
    Compare multiple portfolio scenarios on the same historical period.

    Body example:
      {
        "scenarios": [
          {"name": "HDFC only", "holdings": {"HDFCBANK.NS": 100}},
          {"name": "IT mix",    "holdings": {"TCS.NS": 60, "INFY.NS": 40}}
        ],
        "start_date": "2019-01-01",
        "end_date": "2022-12-31"
      }
    """
    result = compare_scenarios(req.scenarios, req.start_date, req.end_date, req.initial_value)
    return result


# ---------------------------------------------------------------------------
# Simulator — Saved portfolios & challenges
# ---------------------------------------------------------------------------

@app.post("/simulator/portfolio/save")
def simulator_portfolio_save(req: PortfolioSaveRequest, user_id: str = Depends(require_user_id)):
    """Save a named portfolio for future backtesting."""
    result = save_portfolio(req.name, req.holdings, user_id=user_id)
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    return result


@app.get("/simulator/portfolio/{name}")
def simulator_portfolio_load(name: str, user_id: str = Depends(current_user_id)):
    """Load a previously saved portfolio."""
    result = load_portfolio(name, user_id=user_id)
    if "error" in result:
        raise HTTPException(status_code=404, detail=result["error"])
    return result


@app.get("/simulator/portfolios")
def simulator_portfolios(user_id: str = Depends(current_user_id)):
    """List all saved portfolios."""
    return {"portfolios": list_portfolios(user_id=user_id)}


@app.get("/simulator/challenges")
def simulator_challenges():
    """Return the 5 active weekly learning challenges."""
    return {"challenges": get_challenges()}


@app.post("/simulator/challenge/submit")
def simulator_challenge_submit(req: ChallengeSubmitRequest):
    """Submit an answer to a weekly challenge."""
    result = submit_challenge(req.challenge_id, req.user_pick)
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    return result


# ---------------------------------------------------------------------------
# News endpoints
# ---------------------------------------------------------------------------

@app.get("/news/macro")
def news_macro(days_back: int = Query(3, description="Days of news to fetch")):
    """
    Fetch macro news (RBI, crude, rupee, FII, inflation) with causal chain
    impact mapped to NSE sectors and stocks.
    """
    articles = get_macro_news(days_back=days_back)
    return {"articles": articles, "count": len(articles)}


@app.get("/news/market")
def news_market(days_back: int = Query(3, description="Days of news to fetch")):
    """Fetch broad Indian market news: Nifty moves, FII/DII, SEBI decisions."""
    articles = get_market_wide_news(days_back=days_back)
    return {"articles": articles, "count": len(articles)}


# ---------------------------------------------------------------------------
# Alert endpoints
# ---------------------------------------------------------------------------

class MailResult(BaseModel):
    """
    What a mail route returns, and nothing else (Codex review R6, 18 Nov 2026):
    whether it was sent, or why not. Never the recipient, never the transport's
    own result, never an SMTP message (those quote addresses).
    """
    sent: bool
    skipped: Optional[str] = None
    n_portfolios: Optional[int] = None


def _mail_result(result: dict) -> MailResult:
    """A transport result -> the public schema; a failure -> a 500 without details."""
    if not isinstance(result, dict) or result.get("error"):
        raise HTTPException(status_code=500,
                            detail="The e-mail could not be sent. Try again later.")
    return MailResult(sent=True)


# The mail routes send only to the caller's own confirmed address, from a token
# that verifies (V4-03; Codex review R2/R3, 18 Nov 2026). Before, an anonymous
# caller had current_user_email = None and send_email fell back to
# GMAIL_RECEIVER, the owner's inbox.
@app.post("/alerts/test", response_model=MailResult)
def alerts_test(me: dict = Depends(require_mail_identity)):
    """Send a test Gmail alert to the signed-in user (verifies credentials)."""
    return _mail_result(send_test_alert(to_email=me["email"]))


@app.post("/alerts/run-check")
def alerts_run_check(_admin: str = Depends(require_admin)):
    """
    Manually trigger the watchlist alert check right now (same logic the
    background scheduler runs every 30 min). Returns what was sent or skipped.
    """
    return {"results": run_watchlist_alert_check()}


@app.post("/alerts/send", response_model=MailResult)
def alerts_send(req: MultiSignalAlertRequest,
                me: dict = Depends(require_mail_identity)):
    """Manually trigger a multi-signal alert email to the signed-in user."""
    result = send_multi_signal_alert(
        ticker=req.ticker,
        company_name=req.company_name,
        price_change_pct=req.price_change_pct,
        current_price=req.current_price,
        sentiment_label=req.sentiment_label,
        confidence_pct=req.confidence_pct,
        headline=req.headline,
        to_email=me["email"],
    )
    return _mail_result(result)


# ---------------------------------------------------------------------------
# Portfolio Tracker (real holdings)
# ---------------------------------------------------------------------------

class HoldingRequest(BaseModel):
    ticker: str
    quantity: float
    buy_price: float

@app.post("/portfolio/add")
def portfolio_add(req: HoldingRequest, user_id: str = Depends(require_user_id)):
    """Add a real holding (ticker, quantity, buy price)."""
    result = add_holding(req.ticker, req.quantity, req.buy_price, user_id=user_id)
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    return result

@app.get("/portfolio")
def portfolio_get(refresh: bool = Query(True), user_id: str = Depends(current_user_id)):
    """Get all holdings with live P&L, allocation, best/worst."""
    return get_portfolio(refresh=refresh, user_id=user_id)

@app.delete("/portfolio/remove")
def portfolio_remove(id: int = Query(..., description="Holding id to remove"),
                     user_id: str = Depends(require_user_id)):
    """Remove a holding by id."""
    result = remove_holding(id, user_id=user_id)
    if "error" in result:
        raise HTTPException(status_code=404, detail=result["error"])
    return result


# ---------------------------------------------------------------------------
# Calculators (SIP / lumpsum / capital-gains tax)
# ---------------------------------------------------------------------------

class SIPRequest(BaseModel):
    monthly_investment: float
    annual_return_pct: float = 12.0
    years: float = 10

class LumpsumRequest(BaseModel):
    principal: float
    annual_return_pct: float = 12.0
    years: float = 10

class TaxRequest(BaseModel):
    buy_price: float
    sell_price: float
    quantity: float
    holding_months: float

@app.post("/calc/sip")
def calc_sip(req: SIPRequest):
    """SIP future-value calculator."""
    r = sip_calculator(req.monthly_investment, req.annual_return_pct, req.years)
    if "error" in r:
        raise HTTPException(status_code=400, detail=r["error"])
    return r

@app.post("/calc/lumpsum")
def calc_lumpsum(req: LumpsumRequest):
    """Lumpsum future-value calculator."""
    r = lumpsum_calculator(req.principal, req.annual_return_pct, req.years)
    if "error" in r:
        raise HTTPException(status_code=400, detail=r["error"])
    return r

@app.post("/calc/tax")
def calc_tax(req: TaxRequest):
    """Indian equity capital-gains tax (STCG/LTCG, post-2024 rules)."""
    r = capital_gains_tax(req.buy_price, req.sell_price, req.quantity, req.holding_months)
    if "error" in r:
        raise HTTPException(status_code=400, detail=r["error"])
    return r


# ---------------------------------------------------------------------------
# Risk Lab — overfitting detection + position sizing (institutional rigor)
# ---------------------------------------------------------------------------

class PositionSizeRequest(BaseModel):
    annual_return_pct: float
    annual_vol_pct: float
    target_vol_pct: float = 15.0
    max_position_pct: float = 100.0

@app.get("/risk/deflated-sharpe")
def risk_deflated_sharpe(
    ticker: str = Query(..., description="NSE ticker e.g. RELIANCE.NS"),
    n_trials: int = Query(1, description="How many strategies were tried (multiple-testing)"),
    years: int = Query(3, description="Lookback years"),
):
    """
    Is this track record real or luck? Probabilistic + Deflated Sharpe Ratio
    (López de Prado). Raise n_trials to see how multiple-testing destroys a
    'good-looking' result.
    """
    r = deflated_sharpe_ticker(ticker, n_trials=n_trials, years=years)
    if "error" in r:
        raise HTTPException(status_code=400, detail=r["error"])
    return r

@app.post("/risk/position-size")
def risk_position_size(req: PositionSizeRequest):
    """
    How much capital to allocate — Kelly criterion + volatility targeting.
    Returns a conservative recommended weight.
    """
    r = recommend_position(req.annual_return_pct, req.annual_vol_pct,
                           req.target_vol_pct, req.max_position_pct)
    if "error" in r:
        raise HTTPException(status_code=400, detail=r["error"])
    return r


class RiskDecompRequest(BaseModel):
    holdings: dict
    period_months: int = 24

@app.post("/risk/decomposition")
def risk_decomposition_endpoint(req: RiskDecompRequest):
    """
    Decompose portfolio volatility into each holding's risk contribution
    (which stock actually drives the risk, vs its capital weight).
    """
    r = risk_decomposition(req.holdings, req.period_months)
    if "error" in r:
        raise HTTPException(status_code=400, detail=r["error"])
    return r


# ---------------------------------------------------------------------------
# Screener
# ---------------------------------------------------------------------------

class ScreenRequest(BaseModel):
    filters: dict = {}
    sort_by: str = "market_cap"
    descending: bool = True
    limit: int = 50

@app.post("/screener")
def screener(req: ScreenRequest):
    """
    Filter the NSE universe by fundamentals.
    filters: {"pe_max":20,"roe_min":15,"market_cap_min":1e11,"sector":"IT"}
    """
    return run_screen(req.filters, req.sort_by, req.descending, req.limit)

@app.get("/screener/sectors")
def screener_sectors():
    """List sectors available for the screener filter."""
    return {"sectors": get_sectors()}

@app.get("/screener/status")
def screener_status():
    """How many stocks are cached + when last refreshed."""
    return get_screener_status()

@app.post("/screener/refresh")
def screener_refresh(_admin: str = Depends(require_admin)):
    """Force-rebuild the screener metrics cache (slow, ~5-10 min)."""
    return build_screener_cache()


# ---------------------------------------------------------------------------
# Stock search & universe
# ---------------------------------------------------------------------------

@app.get("/stock/search")
def stock_search(
    q: str = Query(..., description="Company name or partial ticker e.g. 'reliance', 'hdfc'"),
    exchange: str = Query("NSE", description="NSE | BSE | ALL"),
    limit: int = Query(20, description="Max results"),
):
    """
    Search all NSE + BSE listed stocks by name or symbol.
    Returns company name, exchange, and yfinance ticker ready to use.
    """
    results = search_stocks(q, exchange=exchange, limit=limit)
    return {"query": q, "exchange": exchange, "results": results, "count": len(results)}


@app.get("/stock/universe/stats")
def stock_universe_stats():
    """How many stocks are cached per exchange and when they were last refreshed."""
    return get_universe_stats()


@app.get("/stock/universe/{exchange}")
def stock_universe_list(
    exchange: str,
    page: int = Query(1, ge=1),
    page_size: int = Query(100, le=500),
):
    """
    Paginated list of all cached stocks for an exchange.

    exchange: NSE or BSE
    page: page number (starts at 1)
    page_size: results per page (max 500)
    """
    all_syms = get_all_symbols(exchange.upper())
    start    = (page - 1) * page_size
    end      = start + page_size
    return {
        "exchange":   exchange.upper(),
        "total":      len(all_syms),
        "page":       page,
        "page_size":  page_size,
        "stocks":     all_syms[start:end],
    }


@app.post("/stock/universe/refresh")
def stock_universe_refresh(exchange: str = Query("NSE", description="NSE | BSE | ALL"),
                           _admin: str = Depends(require_admin)):
    """Force-refresh the stock universe from NSE/BSE. Normally auto-refreshed daily."""
    results = {}
    if exchange.upper() in ("NSE", "ALL"):
        results["nse"] = refresh_nse_stocks(force=True)
    if exchange.upper() in ("BSE", "ALL"):
        results["bse"] = refresh_bse_stocks(force=True)
    return results


# ---------------------------------------------------------------------------
# Commodities
# ---------------------------------------------------------------------------

@app.get("/commodities")
def commodities_all():
    """
    Live prices for all commodities (gold, silver, crude, gas, metals, agri)
    grouped by category, with USD/INR rate and INR equivalent prices.
    """
    return get_all_commodities()


@app.get("/commodities/mcx")
def commodities_mcx():
    """Dashboard-style MCX summary: gold, silver, crude WTI, Brent, gas, copper, aluminium."""
    return get_mcx_summary()


@app.get("/commodities/{commodity_key}")
def commodity_single(commodity_key: str):
    """
    Get current price for a single commodity.

    commodity_key: gold | silver | crude_wti | crude_brent | natural_gas |
                   copper | aluminium | platinum | palladium | wheat | soybean |
                   cotton | gold_etf_india | silver_etf_india | oil_etf_india
    """
    result = get_commodity_price(commodity_key)
    if "error" in result:
        raise HTTPException(status_code=404, detail=result["error"])
    return result


@app.get("/commodities/{commodity_key}/history")
def commodity_history(
    commodity_key: str,
    period: str = Query("1mo", description="1d | 5d | 1mo | 3mo | 6mo | 1y | 2y | 5y"),
):
    """Historical OHLCV data for a commodity."""
    result = get_commodity_history(commodity_key, period=period)
    if "error" in result:
        raise HTTPException(status_code=404, detail=result["error"])
    return result


@app.get("/commodities/category/{category}")
def commodity_category(category: str):
    """
    Prices for all commodities in a category.

    category: precious_metals | energy | base_metals | agricultural | india_etf
    """
    return get_commodities_by_category(category)


# ---------------------------------------------------------------------------
# Alpha Model — the four-factor score (V1)
# ---------------------------------------------------------------------------

@app.get("/alpha/score")
def alpha_score(ticker: str = Query(..., description="NSE ticker e.g. HDFCBANK.NS")):
    """
    Compute the four-factor alpha score (V1) for a stock.

    Combines four factors into a single -100 to +100 score:
      Sentiment (25%) — decay-weighted FinBERT on recent headlines
      Momentum  (35%) — the stock's own 12-1 return, volatility-adjusted
      Quality   (25%) — Piotroski F-Score + ROE + FCF yield
      Value     (15%) — P/E and P/B Z-score vs sector peers

    Returns score, signal (BUY/SELL/NEUTRAL), per-factor breakdown,
    and factor contributions in points.
    """
    result = compute_alpha_score(ticker)
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    return result


@app.get("/alpha/explain")
def alpha_explain(
    ticker: str = Query(..., description="NSE ticker e.g. HDFCBANK.NS"),
    factor_check: bool = Query(True, description="Run Fama-French validation (slower)"),
):
    """
    Fully-reasoned recommendation: WHY buy or sell this stock.

    Returns the alpha signal, a plain-English list of reasons (which factors
    drive it), and a Fama-French reality check — is the stock's track record
    genuine alpha, or just exposure to market/size/value factors?

    Slower (~30-60s) because of the factor regression. Set factor_check=false to skip.
    """
    result = explain_signal(ticker, run_factor_check=factor_check)
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    return result


@app.post("/alpha/scan")
def alpha_scan(req: ScanRequest):
    """
    Score and rank a list of tickers by alpha score.

    Use to screen a sector — e.g. pass all IT stocks and see which ranks highest.
    Body: {"tickers": ["TCS.NS", "INFY.NS", "WIPRO.NS", "HCLTECH.NS"]}
    """
    return {"rankings": scan_alpha(req.tickers, weights=req.weights)}


class AdviseRequest(BaseModel):
    holdings: dict
    initial_value: float = 100000
    horizon_months: int = 12
    # Optional[...] is required: `float = None` declares a float that merely
    # defaults to None, so sending an explicit null 422s instead of meaning
    # "no loss limit set".
    max_loss_pct: Optional[float] = None
    # When the caller knows how the portfolio is actually doing, the coach can
    # compare it to the index. Optional because not every caller has a live
    # return to hand — and a missing return means the comparison is skipped
    # rather than computed against zero.
    current_return_pct: Optional[float] = None
    # Which module is asking. Each one gets the findings that apply to it: an
    # optimizer designing a portfolio has no realised return to benchmark or tax.
    focus: str = "live"
    days_held: Optional[int] = None


@app.post("/portfolio/advise")
def portfolio_advise(req: AdviseRequest, user_id: str = Depends(current_user_id)):
    """
    What to fix in a portfolio, grounded in the alpha model, measured risk and
    simulated downside. Every suggestion cites the number that triggered it.
    """
    from portfolio_advisor import advise
    result = advise(req.holdings, initial_value=req.initial_value,
                    horizon_months=req.horizon_months, max_loss_pct=req.max_loss_pct,
                    current_return_pct=req.current_return_pct, user_id=user_id,
                    focus=req.focus, days_held=req.days_held)
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    return result


@app.get("/benchmark")
def benchmark_return(days: int = 365):
    """Nifty 50 over a window — the free alternative every portfolio competes with."""
    from benchmark import index_return
    r = index_return(days)
    if r is None:
        raise HTTPException(status_code=503, detail="Index data unavailable right now.")
    return r


class TaxRequest(BaseModel):
    positions: list = []
    invested: Optional[float] = None
    current_value: Optional[float] = None
    days_held: Optional[int] = None


@app.post("/tax/after-tax")
def tax_after_tax(req: TaxRequest):
    """
    What the gain is worth after Indian capital gains tax.

    Short-term 20%, long-term 12.5% above the Rs 1.25 lakh exemption. Indicative
    only — it does not model loss set-off, surcharge, cess or anyone's other
    income, and says so in the response rather than in fine print.
    """
    from tax import portfolio_after_tax, after_tax
    if req.positions:
        r = portfolio_after_tax(req.positions)
    elif req.invested is not None and req.current_value is not None:
        r = after_tax(req.invested, req.current_value, days_held=req.days_held)
    else:
        raise HTTPException(status_code=400,
                            detail="Send either `positions` or invested + current_value.")
    if "error" in r:
        raise HTTPException(status_code=400, detail=r["error"])
    return r


@app.get("/liquidity/{ticker}")
def liquidity_check(ticker: str):
    """Whether a signal on this stock is something you could actually act on."""
    from liquidity import assess, label
    a = assess(ticker)
    a["daily_value_label"] = label(a.get("daily_value"))
    return a


class StabilityRequest(BaseModel):
    tickers: list
    target: str = "max_sharpe"
    max_weight: float = 1.0
    period_months: int = 24
    trials: int = 40


@app.post("/optimizer/stability")
def optimizer_stability_check(req: StabilityRequest):
    """
    How much do the "optimal" weights depend on estimates nobody can pin down?

    Re-optimises with expected returns jittered inside their own standard error.
    A corner solution is reported as pinned rather than stable — an unconstrained
    optimiser that puts everything in one name does not move under perturbation,
    and calling that robustness would be the most misleading thing here.
    """
    from optimizer_stability import stability
    r = stability(req.tickers, target=req.target, max_weight=req.max_weight,
                  period_months=req.period_months, trials=req.trials)
    if "error" in r:
        raise HTTPException(status_code=400, detail=r["error"])
    return r


class CashRequest(BaseModel):
    amount: float


class BuyRequest(BaseModel):
    ticker: str
    amount: float


@app.post("/simulator/realtime/{name}/deposit")
def sim_deposit(name: str, req: CashRequest, user_id: str = Depends(require_user_id)):
    """Pay cash into a simulation. It sits uninvested until it buys something."""
    from simulator import deposit
    r = deposit(name, req.amount, user_id=user_id)
    if "error" in r:
        raise HTTPException(status_code=400, detail=r["error"])
    return r


@app.post("/simulator/realtime/{name}/withdraw")
def sim_withdraw(name: str, req: CashRequest, user_id: str = Depends(require_user_id)):
    """Take cash out — only cash that is actually there."""
    from simulator import withdraw
    r = withdraw(name, req.amount, user_id=user_id)
    if "error" in r:
        raise HTTPException(status_code=400, detail=r["error"])
    return r


@app.post("/simulator/realtime/{name}/buy")
def sim_buy_from_cash(name: str, req: BuyRequest, user_id: str = Depends(require_user_id)):
    """
    Buy with money already in the simulation, refusing to overspend.

    Distinct from /add, which deposits fresh capital. This is the realistic
    path: a fixed pot where every purchase competes with every other for it.
    """
    from simulator import buy_from_cash
    r = buy_from_cash(name, req.ticker.strip().upper(), req.amount, user_id=user_id)
    if "error" in r:
        raise HTTPException(status_code=400, detail=r["error"])
    return r


@app.get("/survivorship")
def survivorship_report(as_of: str = Query(None, description="YYYY-MM-DD")):
    """
    How many listed companies have since vanished — the size of the bias.

    Built from NSE's own daily files, each of which names exactly who traded
    that day, including firms that later delisted. Depth is bounded by how much
    history is stored, and the response says how much that is.
    """
    from survivorship import measure_bias, coverage
    cov = coverage()
    if not as_of:
        as_of = cov.get("earliest") or ""
    if not as_of:
        return {"measured": False, "coverage": cov,
                "note": "No point-in-time history stored yet."}
    return measure_bias(as_of)


@app.get("/execution/preview")
def execution_preview(ticker: str = Query(...), amount: float = Query(..., gt=0)):
    """
    What this trade would cost before you place it — itemised charges plus an
    estimated price impact scaled by the stock's own daily turnover.
    """
    from execution import cost_breakdown, market_status
    r = cost_breakdown(ticker.strip().upper(), amount, side="buy")
    if "error" in r:
        raise HTTPException(status_code=400, detail=r["error"])
    r["market"] = market_status()
    return r


class FixRequest(BaseModel):
    holdings: dict
    initial_value: float = 100000
    horizon_months: int = 12


@app.post("/portfolio/suggest-fix")
def portfolio_suggest_fix(req: FixRequest):
    """
    A concrete allocation and a like-for-like before/after.

    Structure only — it caps concentration and sector overlap and redistributes
    across what is already held. It does not pick stocks, because picking is a
    forecast and the track record does not support making one. The switching
    cost is reported as prominently as the benefit.
    """
    from portfolio_fix import suggest
    r = suggest(req.holdings, initial_value=req.initial_value,
                horizon_months=req.horizon_months)
    if "error" in r:
        raise HTTPException(status_code=400, detail=r["error"])
    return r


@app.get("/alpha/v2")
def alpha_v2_score(ticker: str = Query(..., description="NSE ticker e.g. TCS.NS")):
    """
    Six-factor score, its plain-language explanation, and the four-factor score
    beside it.

    Both models run so the track record can eventually say which is better.
    Neither has been shown to work yet, and shipping the bigger one on the
    grounds that it sounds more advanced would be the opposite of that.
    """
    from alpha_v2 import compute_v2, explain, WEIGHTS_V2, WEIGHT_NOTES
    r = compute_v2(ticker.strip().upper())
    if "error" in r:
        raise HTTPException(status_code=400, detail=r["error"])
    r["explanation"] = explain(r)
    r["weight_reasons"] = WEIGHT_NOTES

    # Opportunistic capture. The nightly scan runs the four-factor model, so
    # growth and low_risk are only ever computed here — if this path does not
    # write them down, those two factors have no history at all. One row per
    # stock per day, so refreshing a page does not manufacture observations.
    try:
        from factor_history import record as _fh
        _fh(r.get("ticker") or ticker.strip().upper(), "v2",
            alpha_score=r.get("alpha_score"), factors=r.get("factors"),
            price=r.get("price"))
    except Exception:
        pass
    return r


@app.get("/alpha/compare")
def alpha_compare(ticker: str = Query(...)):
    """Four-factor against six-factor, side by side, for one stock."""
    from alpha_v2 import compute_v2
    from alpha_model import compute_alpha_score, MODEL_VERSION
    v1 = compute_alpha_score(ticker.strip().upper())
    if "error" in v1:
        raise HTTPException(status_code=400, detail=v1["error"])
    v2 = compute_v2(ticker.strip().upper(), v1_result=v1)
    return {
        "ticker": ticker.strip().upper(),
        "v1": {"model_version": MODEL_VERSION, "alpha_score": v1.get("alpha_score"),
               "signal": v1.get("signal"), "factors": list(v1.get("weights_used") or {})},
        "v2": {"model_version": v2.get("model_version"), "alpha_score": v2.get("alpha_score"),
               "signal": v2.get("signal"), "factors": list(v2.get("weights_used") or {})},
        "disagreement": v2.get("disagreement"),
        "note": ("Neither combined score has been tested against future returns; "
                 "only momentum, one factor of each, has. This comparison exists so the "
                 "track record can eventually settle it, not to imply the "
                 "six-factor model is better. A difference between two scores is "
                 "not evidence that either one predicts anything."),
    }


class FitRequest(BaseModel):
    ticker: str
    holdings: dict
    add_pct: float = 10.0


@app.post("/portfolio/fit")
def portfolio_fit_check(req: FitRequest):
    """
    Does this stock belong in THIS portfolio — separate from whether it is a
    good stock. Attractiveness is a prediction; fit is arithmetic.
    """
    from portfolio_fit import fit
    r = fit(req.ticker, req.holdings, add_pct=req.add_pct)
    if "error" in r:
        raise HTTPException(status_code=400, detail=r["error"])
    return r


@app.get("/validation/walk-forward")
def validation_walk_forward(horizon_days: int = Query(21, ge=5, le=90),
                            top_n: int = Query(5, ge=2, le=15)):
    """
    Out-of-sample momentum test on non-overlapping windows.

    Momentum only, and the response explains why: it is the one factor
    computable from prices alone, so a past ranking can be rebuilt exactly as it
    looked then. Testing the others would require ranking the past with today's
    fundamentals.
    """
    from walk_forward import run
    r = run(horizon_days=horizon_days, top_n=top_n)
    if "error" in r:
        raise HTTPException(status_code=400, detail=r["error"])
    return r


REGIME_RETIRED = ("Retired 2026-10-05. The Bull/Bear/Sideways regime model this route depends on failed its "
                  "pre-registered test (docs/REGIME_DETECTOR_RESULT_2026-09-28.md): its labels follow single days. "
                  "A Markov-switching replacement was also tested and not shipped "
                  "(docs/MARKOV_REGIME_RESULT_2026-10-05.md). The app's tested regime signal is /market-risk.")


@app.get("/regime/weights")
def regime_weight_proposal(regime: str = Query(None)):
    """Retired: re-weighted factors by a regime label that failed its test. See /market-risk."""
    raise HTTPException(status_code=410, detail=REGIME_RETIRED)


@app.get("/anomaly/{ticker}")
def anomaly_check(ticker: str):
    """Unusual behaviour for this stock against its own history. Not a signal."""
    from anomaly import detect
    return detect(ticker)


# Registered before /events/{ticker}: FastAPI matches in order, and the ticker
# route used to answer "/events/funnel" as the company events for "FUNNEL", so
# the pilot scorecard could never be read (V4-14, 18 Nov 2026). Owner-only:
# with a pilot of a few classmates even aggregate usage can identify someone.
@app.get("/events/funnel")
def events_funnel(days: int = Query(42, ge=1, le=365),
                  _admin: str = Depends(require_admin)):
    """Pilot scorecard, including % who changed an allocation after simulating."""
    from analytics import funnel
    return funnel(days=days)


@app.get("/events/{ticker}")
def events_check(ticker: str):
    """Recent news and any imminent results. Context, not a score."""
    from events import detect
    return detect(ticker)


class CorrelationOverTimeRequest(BaseModel):
    tickers: list
    months: int = 36


class StrategyCompareRequest(BaseModel):
    tickers: list
    # Optional: Advanced > Methods sent current_weights null whenever a holding
    # had no live price, and `dict = None` answered that with a 422 ("Input
    # should be a valid dictionary"), so no method was compared at all instead
    # of compare() leaving out only the "Your portfolio" row (review round 3,
    # 27 Nov 2026). The page now leaves the key out too; null means the same.
    current_weights: Optional[dict] = None
    initial_value: float = 100000


class ShockCompareRequest(BaseModel):
    current: dict
    proposed: dict
    kind: str = "market"
    magnitude_pct: float = -20.0
    target: Optional[str] = None
    initial_value: float = 100000


@app.post("/portfolio/shock/compare")
def portfolio_shock_compare(req: ShockCompareRequest):
    """
    The same event applied to what you hold and to what was suggested.

    The coach can say a change improves structure. This says whether it
    actually costs you less in the fall it is supposed to protect against —
    which is not the same question, and sometimes has the opposite answer.
    """
    from portfolio_shock import compare
    r = compare(req.current, req.proposed, kind=req.kind,
                magnitude_pct=req.magnitude_pct, target=req.target,
                initial_value=req.initial_value)
    if "error" in r:
        raise HTTPException(status_code=400, detail=r["error"])
    return r


class ShockRequest(BaseModel):
    holdings: dict
    kind: str = "market"
    magnitude_pct: float = -20.0
    target: Optional[str] = None
    cash_pct: float = 0.0
    initial_value: float = 100000


class MultiShockRequest(BaseModel):
    holdings: dict
    shocks: list
    cash_pct: float = 0.0
    initial_value: float = 100000


@app.post("/portfolio/shock/multi")
def portfolio_multi_shock(req: MultiShockRequest):
    """Several things going wrong at once, which is what actually happens."""
    from portfolio_shock import multi_shock
    r = multi_shock(req.holdings, req.shocks, cash_pct=req.cash_pct,
                    initial_value=req.initial_value)
    if "error" in r:
        raise HTTPException(status_code=400, detail=r["error"])
    return r


class ModelCompareRequest(BaseModel):
    tickers: list


@app.post("/models/compare")
def models_compare(req: ModelCompareRequest):
    """
    Four-factor against six-factor against portfolio-aware, on what can
    actually be measured — which does not include performance.
    """
    from model_comparison import compare
    r = compare(req.tickers)
    if "error" in r:
        raise HTTPException(status_code=400, detail=r["error"])
    return r


@app.get("/stock/scenarios")
def stock_scenarios(ticker: str = Query(...),
                    years: int = Query(3, ge=1, le=10),
                    base_growth_pct: float = Query(None),
                    base_multiple: float = Query(None),
                    bull_growth_pct: float = Query(None),
                    bull_multiple: float = Query(None),
                    bear_growth_pct: float = Query(None),
                    bear_multiple: float = Query(None)):
    """
    Bull, base and bear from explicit assumptions — or an explicit refusal when
    the inputs a valuation needs do not exist.

    Never returns a scenario built on a substituted zero.
    """
    from scenario_valuation import scenarios
    return scenarios(ticker, years=years,
                     base_growth_pct=base_growth_pct, base_multiple=base_multiple,
                     bull_growth_pct=bull_growth_pct, bull_multiple=bull_multiple,
                     bear_growth_pct=bear_growth_pct, bear_multiple=bear_multiple)


@app.get("/validation/market-wide")
def market_wide_validation(min_days: int = Query(21, ge=3, le=252)):
    """
    Stratified validation of the live forward track record.

    Reports raw, independent and effective sample sizes separately, broken down
    by market-cap bucket, sector and signal bucket. Refuses to call anything
    validated on coverage it does not have.
    """
    from market_validation import validate
    return validate(min_days=min_days)


@app.get("/identity/transitions")
def identity_transitions():
    """Ticker changes derived from ISIN — which renames are the same company."""
    from security_identity import transitions
    return transitions()


@app.get("/identity/delistings")
def identity_delistings():
    """
    Securities that genuinely stopped trading, as opposed to changing label.

    Counting symbols inflates this by every rename.
    """
    from security_identity import true_delistings
    return true_delistings()


@app.get("/identity/coverage")
def identity_coverage():
    """How much stored history carries an ISIN yet."""
    from security_identity import coverage
    return coverage()


@app.get("/identity/resolved")
def identity_resolved():
    """
    Symbols and ISINs collapsed into continuing securities.

    An ISIN that changes under a stable ticker is the mirror of a rename, and
    counting either one naively books a live company as a total loss.
    """
    from security_identity import resolve
    out = resolve()
    # The full map is thousands of entries and nothing reads it over HTTP.
    out.pop("canonical", None)
    return out


@app.get("/backtest/full-pit")
def backtest_full_pit(top_fraction: float = Query(0.2, ge=0.05, le=0.5)):
    """
    Frozen v1.0 momentum on the FULL point-in-time universe, priced from the
    exchange's own files so companies that delisted are present while they
    existed. Compared against the same code restricted to survivors.
    """
    from pit_backtest import compare
    r = compare(top_fraction=top_fraction)
    if "error" in r:
        raise HTTPException(status_code=400, detail=r["error"])
    return r


class RetractRequest(BaseModel):
    version: str
    reason: str


@app.post("/strategy/retract")
def strategy_retract(req: RetractRequest, _admin: str = Depends(require_admin)):
    """
    Withdraw a frozen version without deleting it.

    For a record that is wrong in a way overwriting cannot fix — notes that
    claim something the stored spec does not contain, for instance.
    """
    from strategy_version import retract
    r = retract(req.version, req.reason)
    if not r.get("retracted"):
        raise HTTPException(status_code=400, detail=r.get("reason"))
    return r


@app.get("/scan/health")
def scan_health_report():
    """
    Did the collector actually collect?

    Factor history cannot be backfilled, so a day the scan failed to complete
    is research data that no later effort recovers. This measures completion
    from the stored rows rather than from the status column, which is set when
    the worker pool drains whether or not anything scored.
    """
    from scan_health import report
    return report()


@app.get("/research/momentum-variants")
def research_momentum_variants(min_turnover: float = Query(1e7, ge=0)):
    """
    The pre-registered 12-1 vs 12-0 comparison, plus two robustness variants.

    Read-only research. Changes no model parameter; the hypotheses and the
    decision rule were committed before this could be run.
    """
    from momentum_variants import run
    r = run(min_turnover=min_turnover)
    if not r.get("available"):
        raise HTTPException(status_code=400, detail=r.get("reason"))
    return r


@app.get("/scan/cycle-audit")
def scan_cycle_audit(cycle: str = Query(None)):
    """
    Data-integrity report for one completed scan cycle.

    Read-only. Defaults to the most recent completed pass, because auditing a
    scan still in flight measures a moving target and reports its
    incompleteness as a fault.
    """
    from cycle_audit import audit
    # Returned, not raised. A failing audit should say why in its own body —
    # an HTTP error tells the reader neither what broke nor whether the cycle
    # was sound.
    return audit(cycle=cycle)


@app.get("/scan/provenance-gap")
def scan_provenance_gap(cycle: str = Query(...)):
    """
    Why an observation has no complete provenance, by factor and input.

    Read-only diagnostic. `raw_inputs_available` is a strict flag — every
    factor that scored must also have stored all of its inputs — so a rate
    below 100% may be honest (a stock with no news, no peers) or may be a
    capture defect. This separates the two by querying the rows rather than
    inferring from a coverage percentage.
    """
    from provenance_gap import report
    return report(cycle)


@app.post("/actions/backfill")
def actions_backfill(start_year: int = Query(2011, ge=2000, le=2030),
                     start_month: int = Query(7, ge=1, le=12),
                     _admin: str = Depends(require_admin)):
    """
    Walk NSE's corporate-action feed from the given month to now.

    Defaults to 2011-07, the month bhavcopy began carrying ISIN — before that
    the identity pipeline has nothing to key on, so a deeper walk would collect
    actions that cannot be joined to a price series.

    Runs in the background: roughly 180 monthly requests paced at 1.2s outlives
    any HTTP request. Poll /actions/coverage. Writes only to corporate_actions,
    which nothing else reads yet.
    """
    from corporate_actions import backfill_async
    return backfill_async(start_year, start_month)


@app.get("/actions/coverage")
def actions_coverage():
    """What the corporate-action archive holds, and any run in progress."""
    from corporate_actions import coverage, backfill_status
    out = coverage()
    out["backfill"] = backfill_status()
    return out


@app.get("/actions/continuity")
def actions_continuity(isin: str = Query(...), ex_date: str = Query(...)):
    """
    Does the adjusted price series go continuous across a known action?

    The trust gate for the adjustment layer, runnable against real securities.
    Returns the raw jump, the adjusted jump and the ratio between them rather
    than a pass/fail with the threshold hidden inside, so the caller judges.
    """
    from adjusted_prices import continuity_check
    return continuity_check(isin.strip().upper(), ex_date.strip())


@app.get("/scan/piotroski-availability")
def scan_piotroski_availability(cycle: str = Query(None)):
    """
    What the fundamental source actually supplied, per cycle.

    Read-only diagnostic over rows already stored. An F-score of 3 does not say
    whether six conditions were tested and failed or six could not be tested at
    all; this reports which of the eight declared inputs were present, so the
    two can be told apart. Defaults to the most recent cycle carrying a
    presence set — observations recorded before that capture shipped have none
    and cannot be given any.
    """
    from piotroski_availability import availability
    return availability(cycle)


@app.get("/scan/stalls")
def scan_health_stalls(cycle: str = Query(None)):
    """Gaps in the write stream — where the scanner was not running."""
    from scan_health import stalls
    return stalls(cycle=cycle)


@app.get("/strategy/compare-versions")
def strategy_compare_versions(a: str = Query(...), b: str = Query(...)):
    """
    What differs between two frozen versions, split into behavioural changes
    and metadata changes.

    Lets "V1.1 is behaviourally identical to V1.0" be checked rather than
    taken on the word of a notes field.
    """
    from strategy_version import compare_versions
    r = compare_versions(a, b)
    if not r.get("found"):
        raise HTTPException(status_code=404,
                            detail=f"No frozen version named {r.get('missing')}.")
    return r


@app.get("/validation/a5-gate")
def validation_a5_gate(required: int = Query(199, ge=1, le=5000)):
    """
    Can the archive support the pre-registered momentum validation?

    Counts only. No return, no Sharpe, no p-value — the stopping rule has to be
    evaluated before a performance number exists, because once one is on the
    screen it is too late to decide the sample was too small.

    Reports raw observations, unique securities, unique formation dates and
    effective sample size as four separate numbers, because conflating them is
    how an underpowered test gets reported as a finding.
    """
    from a5_gate import gate
    r = gate(required=required)
    if not r.get("available"):
        raise HTTPException(status_code=400, detail=r.get("reason"))
    return r


@app.get("/validation/pit")
def validation_pit(min_turnover: float = Query(1e7, ge=0),
                   buckets: int = Query(5, ge=3, le=10),
                   from_month: Optional[str] = Query(None, pattern=r"^\d{4}-(0[1-9]|1[0-2])$")):
    """
    Track A: validation of the factors the point-in-time archive can actually
    reconstruct — momentum and low_risk — across horizons, regimes and
    liquidity, with Track B listing what cannot be tested and why.

    from_month (YYYY-MM) restricts formation months to that month onward; omit
    it for the full archive.

    This is price-observable validation, NOT full V1/V2 validation.
    """
    from pit_validation import validate
    r = validate(min_turnover=min_turnover, n_buckets=buckets, from_month=from_month)
    if "error" in r:
        raise HTTPException(status_code=400, detail=r["error"])
    return r


@app.get("/validation/price-signals")
def validation_price_signals():
    """
    Factor test 4 (docs/PREREG_FACTOR_TEST4_PRICE_SIGNALS_2026-10-06.md): do short-term
    reversal and nearness to the 52-week high add anything beyond momentum? Same machinery
    as /validation/pit; run once, with defaults, as the prereg requires.
    """
    from price_signals import validate_signals
    r = validate_signals()
    if "error" in r:
        raise HTTPException(status_code=400, detail=r["error"])
    return r


@app.get("/backtest/identity-ab")
def backtest_identity_ab(top_fraction: float = Query(0.2, ge=0.05, le=0.5)):
    """
    Frozen v1.0 run three ways — keyed on ticker, on ISIN, and on resolved
    identity — with everything else held constant.

    The difference between the columns is the cost of the identity bug, not a
    finding about the strategy.
    """
    from pit_backtest import identity_ab
    r = identity_ab(top_fraction=top_fraction)
    if "error" in r:
        raise HTTPException(status_code=400, detail=r["error"])
    return r


@app.get("/backtest/pit-comparison")
def backtest_pit_comparison(start: str = Query("2024-01-01"),
                            fraction: float = Query(0.2, ge=0.05, le=0.5)):
    """
    The experiment: the same frozen strategy run on today's survivors and on
    the point-in-time universe, over the same window.

    Only the eligible SET differs. Momentum definition, weights, rebalance
    dates and cost model are identical, so the difference is survivorship and
    nothing else.
    """
    from momentum_backtest import momentum_backtest, BROAD_UNIVERSE

    def _run(pit):
        r = momentum_backtest(universe=BROAD_UNIVERSE, start=start,
                              top_fraction=fraction, pit_membership=pit)
        if "error" in r:
            return {"error": r["error"]}
        st, b = r["strategy_stats"], r["benchmark_stats"]
        return {"cagr_pct": st["cagr_pct"], "vol_pct": st["vol_pct"],
                "sharpe": st["sharpe"], "sortino": st.get("sortino"),
                "max_drawdown_pct": st["max_drawdown_pct"],
                "hit_rate_pct": st["hit_rate_pct"], "months": st["n_months"],
                "benchmark_cagr_pct": b["cagr_pct"],
                "excess_vs_nifty_pct": r.get("excess_cagr_pct"),
                "avg_listed_at_rebalance": r.get("avg_listed_at_rebalance"),
                "integrity": (r.get("integrity") or {}).get("mode")}

    contaminated = _run(False)
    clean = _run(True)

    diff = None
    if "error" not in contaminated and "error" not in clean:
        a = contaminated.get("excess_vs_nifty_pct")
        b2 = clean.get("excess_vs_nifty_pct")
        if a is not None and b2 is not None:
            diff = round(b2 - a, 2)

    return {
        "period_start": start,
        "contaminated": {**contaminated,
                         "label": "RESEARCH ONLY - SURVIVORSHIP BIAS",
                         "universe": "today's listed set projected backwards"},
        "clean": {**clean,
                  "label": "POINT-IN-TIME universe membership",
                  "universe": "the exchange's own symbol list for each date"},
        "survivorship_cost_pct": diff,
        "what_it_means": (
            "The difference is how much of the apparent performance came from "
            "only ever holding companies that survived to today. It is not a "
            "measure of skill in either direction."
            if diff is not None else
            "Could not be computed for this window."),
        "still_limited": (
            "Point-in-time membership fixes WHICH companies were investable. It "
            "does not give point-in-time fundamentals, so quality, value, growth "
            "and sentiment remain untestable regardless of this window."),
    }


@app.get("/factors/universe-sensitivity")
def factor_universe_sensitivity(start: str = Query("2019-01-01"),
                                fraction: float = Query(0.2, ge=0.05, le=0.5)):
    """
    How much of momentum's apparent edge is a methodology choice.

    The most important thing the backtest can report, and it is not a return.
    Very heavy: four full backtests over ~200 names.
    """
    from factor_strategies import universe_sensitivity
    return universe_sensitivity(start=start, fraction=fraction)


@app.get("/factors/strategies")
def factor_strategy_comparison(start: str = Query("2019-01-01"),
                               fraction: float = Query(0.2, ge=0.05, le=0.5)):
    """
    Every factor strategy that can be backtested without look-ahead, plus an
    explicit list of the ones that cannot and why. Heavy: downloads a universe.
    """
    from factor_strategies import compare
    return compare(start=start, fraction=fraction)


@app.get("/evidence/integrity")
def evidence_integrity(refresh: bool = Query(False)):
    """
    The machinery axis: is the app computing what it claims to compute?

    Deliberately separate from /factors/evidence, which answers whether a factor
    PREDICTS returns. That question is unresolved for all six factors and stays
    that way until at least 2029, so an evidence layer built on it alone is the
    same colour on every stock every day and stops being read. This axis has
    answers today.

    Every claim is measured at request time from stored rows. Claims resting
    only on a test having passed are absent: that is a statement about process,
    not a measurement.
    """
    from integrity_evidence import integrity
    return integrity(refresh=refresh)


@app.get("/factors/evidence")
def factor_evidence_table(full: bool = Query(False)):
    """
    What is actually known about each factor, one row each.

    `full=true` runs the walk-forward test and is slow; the default returns the
    table with momentum's row unpopulated, which is enough to render the page.
    """
    from factor_evidence import evidence
    return evidence(run_walk_forward=full)


@app.get("/factors/history")
def factor_history_read(ticker: str = Query(...), model: str = Query(None),
                        limit: int = Query(90, ge=2, le=400)):
    """Recorded factor scores over time for one stock."""
    from factor_history import history
    return {"ticker": ticker.strip().upper(),
            "history": history(ticker, model=model, limit=limit)}


@app.get("/factors/change")
def factor_change_read(ticker: str = Query(...), days: int = Query(30, ge=2, le=365),
                       model: str = Query(None)):
    """
    What moved over the window, and what did not.

    Describes change. Makes no claim that a change predicts anything — that
    question needs walk-forward evidence this does not have.
    """
    from factor_history import change
    return change(ticker.strip().upper(), days=days, model=model)


@app.get("/factors/divergence")
def factor_divergence_read(ticker: str = Query(...),
                           days: int = Query(30, ge=2, le=365),
                           model: str = Query(None)):
    """
    Places where different parts of the story disagree.

    Observations, not opportunities. Nothing here has been tested against
    future returns.
    """
    from factor_history import divergences
    return divergences(ticker.strip().upper(), days=days, model=model)


class FreezeRequest(BaseModel):
    version: str
    notes: Optional[str] = None


@app.post("/strategy/freeze")
def strategy_freeze(req: FreezeRequest, _admin: str = Depends(require_admin)):
    """
    Record the complete strategy specification under a version name.

    Refuses to overwrite. Changing anything means minting a new version, which
    leaves the old one to be compared against.
    """
    from strategy_version import freeze
    return freeze(req.version, req.notes)


@app.get("/strategy/versions")
def strategy_versions():
    from strategy_version import listing
    return listing()


@app.get("/strategy/version/{version}")
def strategy_version_get(version: str):
    from strategy_version import get
    return get(version)


@app.get("/strategy/drift/{version}")
def strategy_drift(version: str):
    """Has the live configuration moved away from a frozen version?"""
    from strategy_version import drift
    return drift(version)


@app.get("/factors/correlations")
def factor_correlations():
    """
    Pairwise correlation of the factor scores across the scored universe.

    Audit infrastructure: six factors with distinct names may still be fewer
    distinct signals. If two correlate highly, their stated weights do not mean
    what they appear to mean, because the pair is carrying one signal at their
    combined weight.
    """
    from factor_correlation import matrix
    return matrix()


@app.get("/factors/inputs")
def factors_inputs(ticker: str = Query(...), cycle: str = Query(None)):
    """
    Everything stored behind one stock's observation: the inputs each factor
    actually read, which ones were missing, the peers a valuation was compared
    against and the articles a sentiment score was built from.

    The scan has been capturing this since provenance shipped — seventy thousand
    input rows and counting — and until now nothing served it. A user could see
    that quality scored 0.42 and had no way to learn that three of the eight
    Piotroski conditions could not be tested at all. A score with an unknown
    denominator is not explainable, however precise it looks.
    """
    from factor_provenance import inputs_for
    r = inputs_for(ticker.strip().upper(), cycle)
    if not r.get("available"):
        raise HTTPException(status_code=404, detail=r.get("reason",
                                                          "no observation stored"))
    return r


@app.get("/factors/coverage")
def factor_history_coverage():
    """How much history exists — the honest answer to 'why is this empty'."""
    from factor_history import coverage
    return coverage()


@app.post("/portfolio/shock")
def portfolio_shock_scenario(req: ShockRequest):
    """
    One specific event, and where the damage lands in this portfolio.

    Answers "where would this hurt me", never "will this happen" — no
    probability is attached to any scenario, because none is estimated.
    """
    from portfolio_shock import shock
    r = shock(req.holdings, kind=req.kind, magnitude_pct=req.magnitude_pct,
              target=req.target, cash_pct=req.cash_pct,
              initial_value=req.initial_value)
    if "error" in r:
        raise HTTPException(status_code=400, detail=r["error"])
    return r


@app.post("/portfolio/shock/presets")
def portfolio_shock_presets(req: ShockRequest):
    """The scenarios that make sense for THIS portfolio."""
    from portfolio_shock import presets_for
    return {"presets": presets_for(req.holdings)}


@app.post("/portfolio/correlation-over-time")
def portfolio_correlation_over_time(req: CorrelationOverTimeRequest):
    """
    Does diversification hold up when the market falls? Rolling 12-month
    correlation of the holdings, and calm months versus months the Nifty 50
    fell 5% or more. Compute-only; writes nothing.

    Spec: docs/PROPOSAL_PRODUCT_ADDITIONS_2026-09-23.md (#1).
    """
    from correlation_time import correlation_over_time
    from swr_cache import cached
    tickers = sorted({str(t).strip().upper() for t in (req.tickers or []) if str(t).strip()})
    months = max(12, min(int(req.months or 36), 120))
    # The same holdings and window give the same answer for everyone, and it
    # changes at most once a day, so it is shared and refreshed in the background.
    r = cached(f"corr_time:{','.join(tickers)}:{months}", 900,
               lambda: correlation_over_time(tickers, months))
    if "error" in r:
        raise HTTPException(status_code=400, detail=r["error"])
    return r


@app.post("/strategy/compare")
def strategy_comparison(req: StrategyCompareRequest):
    """
    Equal weight vs mean-variance vs Black-Litterman, measured identically.

    Deliberately names no winner. The highest past return is usually the one
    that took the most risk, traded the most, or was luckiest, and none of
    those repeat on demand.
    """
    from strategy_compare import compare
    r = compare(req.tickers, initial_value=req.initial_value,
                current_weights=req.current_weights)
    if "error" in r:
        raise HTTPException(status_code=400, detail=r["error"])
    return r


@app.get("/methodology")
def methodology_all():
    """
    What every major tool computes, on what data, under what assumptions, and
    what must NOT be concluded from it. Public and deliberately unflattering.
    """
    from methodology import all_tools
    return all_tools()


@app.get("/methodology/{tool}")
def methodology_one(tool: str):
    from methodology import for_tool
    r = for_tool(tool)
    if not r:
        raise HTTPException(status_code=404, detail=f"No methodology recorded for '{tool}'.")
    return r


@app.get("/advice/effectiveness")
def advice_effectiveness():
    """
    Whether the coach's own advice has been shown to help yet.

    Public and deliberately unflattering: it reports "not enough data" until
    there genuinely is enough, rather than quoting a number built on a handful
    of rows.
    """
    from advice_log import effectiveness
    return effectiveness()


class WhatIfRequest(BaseModel):
    holdings: dict
    initial_value: float = 100000
    horizon_months: int = 12
    max_weight_pct: Optional[float] = None
    new_holdings: Optional[dict] = None


@app.post("/portfolio/what-if")
def portfolio_what_if(req: WhatIfRequest):
    """Measure the user's OWN tweak — cap concentration, change horizon."""
    from portfolio_scenarios import what_if
    result = what_if(req.holdings, initial_value=req.initial_value,
                     horizon_months=req.horizon_months,
                     max_weight_pct=req.max_weight_pct,
                     new_holdings=req.new_holdings)
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    return result


@app.post("/portfolio/scenarios")
def portfolio_scenarios_ep(req: AdviseRequest):
    """
    Concrete "what if" options with the exact weights to apply, so the user can
    tweak and re-run the optimiser or simulator on the changed portfolio.
    Reports the change in BOTH return and downside — most improvements are
    trades, and showing only the upside would misrepresent them.
    """
    from portfolio_scenarios import scenarios
    result = scenarios(req.holdings, initial_value=req.initial_value,
                       horizon_months=req.horizon_months)
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    return result


@app.post("/simulator/seed-demos")
def simulator_seed_demos(days_back: int = Query(30, ge=1, le=365),
                         replace: bool = Query(False),
                         _admin: str = Depends(require_admin)):
    """Create the example portfolios shown on the leaderboard. Idempotent
    unless `replace` is set. Entries are priced from real history `days_back`
    ago so each example has genuine performance immediately."""
    from leaderboard import seed_demos
    return seed_demos(days_back=days_back, replace=replace)


class TrackEventRequest(BaseModel):
    event: str
    props: Optional[dict] = None


@app.post("/events/track")
def events_track(req: TrackEventRequest, user_id: str = Depends(current_user_id),
                 allowed: bool = Depends(events_allowed)):
    """Record one product event. Fire-and-forget: never fails the caller.

    Only for a verified account that confirmed it is 18 or older at sign-up
    (V4-02, 19 Nov 2026); anything else is answered but not stored."""
    if not allowed:
        return {"ok": False, "recorded": False}
    from analytics import track
    return track(req.event, user_id=user_id, **(req.props or {}))


@app.post("/predictions/seal")
def predictions_seal(_admin: str = Depends(require_admin)):
    """Seal any unsealed days into the tamper-evident chain. Idempotent."""
    from integrity import seal
    return seal()


@app.get("/predictions/integrity")
def predictions_integrity():
    """Recompute the chain and report whether the track record has been edited."""
    from integrity import verify
    return verify()


@app.post("/bhavcopy/fetch")
def bhavcopy_fetch(days: int = Query(1, ge=1, le=30), _admin: str = Depends(require_admin)):
    """Pull NSE's own end-of-day file(s) — the independent second source."""
    from bhavcopy import fetch_day, backfill
    return fetch_day() if days == 1 else backfill(days)


@app.post("/bhavcopy/backfill")
def bhavcopy_backfill(days: int = Query(30, ge=1, le=1200), _admin: str = Depends(require_admin)):
    """
    Build real history in the background. Thirty days of files outlives any HTTP
    request, so this starts the work and returns; progress shows in /coverage.
    """
    from bhavcopy import backfill_async
    return backfill_async(days)


@app.post("/bhavcopy/backfill-range")
def bhavcopy_backfill_range(start: str = Query(..., description="YYYY-MM-DD"),
                            end: str = Query(..., description="YYYY-MM-DD"),
                            _admin: str = Depends(require_admin)):
    """
    Fill an explicit date range in the background.

    /bhavcopy/backfill counts days back from today and caps at 1200, which
    cannot say "the twelve years before what we already have". The scheduled
    resume walks backwards on its own; this exists so the walk can be driven and
    checked rather than only waited on.
    """
    from bhavcopy import backfill_range_async
    return backfill_range_async(start, end)


@app.get("/bhavcopy/coverage")
def bhavcopy_coverage():
    from bhavcopy import coverage, backfill_status
    c = coverage()
    c["backfill"] = backfill_status()
    return c


@app.get("/health/data-integrity")
def health_data_integrity(domain: str = Query(None)):
    """
    What is actually in the data, counted rather than assumed.

    Read-only. Every finding reports what it EXAMINED next to what it found,
    and both come from the same query, so a verdict cannot drift away from the
    sample that produced it. "6.6M rows checked" has to be checkable, and the
    only way to make it checkable is to print the row count beside the result.

    There is deliberately no single "data health score". A duplicate row and an
    undated article are not the same unit, and averaging them would invent a
    number that hides which half is broken.

    `domain` runs one of prices / identity / news / missing_data. Omit it for
    all four. The price and identity domains each scan the whole archive, so
    the full report is not instant.
    """
    import data_integrity as DIx
    if domain:
        fn = {"prices": DIx.price_integrity,
              "continuity": DIx.continuity_integrity,
              "identity": DIx.identity_integrity,
              "fundamentals_pit": DIx.fundamentals_pit_integrity,
              "news": DIx.news_integrity,
              "missing_data": DIx.missing_data_audit,
              "scan_failures": DIx.scan_failures}.get(domain)
        if not fn:
            return {"error": f"unknown domain {domain!r}",
                    "domains": ["prices", "continuity", "identity",
                                "fundamentals_pit", "news", "missing_data",
                                "scan_failures"]}
        return fn()
    return DIx.audit()


@app.get("/health/isin-split-diagnostic")
def health_isin_split_diagnostic(symbols: str = Query(None),
                                 max_symbols: int = Query(12, ge=1, le=60)):
    """
    Read-only. One question and nothing else:

    when a corporate action mints a new ISIN, does the adjustment layer still
    reach the historical prices that need correcting?

    It reproduces the resolver and the join exactly as
    `pit_validation._apply_adjustment` performs them, and classifies each ISIN
    transition A (correctly linked) / B (action exists, unlinked) / C (linked to
    the wrong security) / D (no adjustment required) / E (cannot determine).

    D and E are real answers. An ISIN can change without the price moving, and
    an action that was stored but never parsed leaves the question genuinely
    open. Neither is a defect and neither is a shrug.

    Nothing here writes, recomputes a score, or changes the adjustment layer.
    """
    import isin_split_diagnostic as ISD
    syms = [s.strip() for s in (symbols or "").split(",") if s.strip()]
    return ISD.diagnose(symbols=syms or None, max_symbols=max_symbols)


@app.get("/health/resolver-ambiguous")
def health_resolver_ambiguous():
    """
    Read-only. Every ISIN transition the resolver REFUSED to link.

    Wherever it merged, Step 3A showed an action filed under either ISIN
    reaches the prices. Where it declined, an action on one side cannot reach
    prices on the other, by construction -- so this is the only population in
    which a genuinely unlinked adjustment can hide.

    Identity is judged on the ISIN itself: characters 0-6 name the issuing
    company, so INE927D01010 and INE927D01028 are two securities of one issuer
    while a different prefix means a different company sharing a recycled
    ticker. That evidence depends on neither the resolver nor the (empty)
    universe table.

    E is returned as E. No merge is forced to make it disappear.
    """
    import isin_split_diagnostic as ISD
    return ISD.ambiguous_transitions()


@app.get("/health/corporate-action-audit")
def health_corporate_action_audit(part: str = Query("taxonomy"),
                                  symbol: str = Query(None),
                                  ex_date: str = Query(None),
                                  confirm: str = Query(""),
                                  authorization: Optional[str] = Header(default=None),
                                  x_admin_token: Optional[str] = Header(default=None)):
    """
    Read-only, except part=apply. What the unparsed corporate actions actually are.

    `parsed = 0` means the subject line was not recognised, NOT that the action
    is inert -- an Annual General Meeting is unparsed and harmless, a bonus in
    an unexpected format is unparsed and a defect, and both are in the same
    population. This separates them using the raw subject text, which is
    already stored, so nothing has to be refetched.

    part=taxonomy   the whole population, bucketed
    part=event      one event taken apart (needs symbol and ex_date)
    part=boundaries the three indeterminate transitions from Step 3B

    Every part except `apply` is read-only. part=apply writes the reparse (additive
    inserts only) and needs administrator access; the confirm token alone guards
    against accidents, not people (audit F5, 2026-10-17).
    """
    import corporate_action_audit as CAA
    if part == "event":
        if not symbol or not ex_date:
            return {"error": "part=event needs symbol and ex_date"}
        return CAA.event_reconstruction(symbol, ex_date)
    if part == "boundaries":
        return CAA.boundary_reconstruction()
    if part == "missed":
        return CAA.missed_actions()
    if part == "dryrun":
        return CAA.reparse_dry_run()
    if part == "postwrite":
        return CAA.post_write_verify()
    if part == "apply":
        require_admin(authorization, x_admin_token)
        # The only writing path in this endpoint. It refuses without the token,
        # and every insert is ON CONFLICT DO NOTHING, so an existing corporate
        # action cannot be altered by it under any circumstance.
        return CAA.reparse_apply(confirm=confirm)
    return CAA.taxonomy()


@app.get("/health/nse-collection")
def health_nse_collection():
    """
    Is this app currently collecting from NSE?

    A written Non-Commercial User permission request went to NSE Data and
    Analytics on 2026-09-08 stating that collection has been paused pending
    their response. This endpoint is how that claim can be checked from
    outside rather than taken on trust.

    Stored data is unaffected and still served: the request concerned
    collection and retention going forward.
    """
    from nse_access import status
    return status()


@app.get("/health/caches")
def health_caches():
    """
    What the in-memory caches are holding, and what the bound is doing.

    These were unbounded dicts. A pass over the exchange put an entry per stock
    into each and nothing ever removed one, so memory tracked the size of the
    universe rather than the size of the working set. They are LRU-bounded now,
    and this is how that is checked from outside rather than assumed.

    Read `evictions` against `hit_rate_pct`: evictions climbing while the hit
    rate falls means a ceiling set below the working set, which costs refetches.
    Evictions climbing with the hit rate steady is the bound doing its job.
    """
    try:
        from bounded_cache import registry
        rows = registry()
    except Exception as e:
        return {"available": False, "error": f"{type(e).__name__}: {e}"}
    # psutil is not a declared dependency, so the import itself has to be
    # inside the guard -- an ImportError here would 500 the health endpoint,
    # which is a poor way for a health endpoint to behave.
    try:
        import psutil
        rss_mb = round(psutil.Process().memory_info().rss / 1e6, 1)
    except Exception:
        rss_mb = None
    return {
        "available": True,
        "rss_mb": rss_mb,
        "caches": rows,
        "total_entries": sum(r["entries"] for r in rows),
        "total_capacity": sum(r["maxsize"] for r in rows),
        "at_ceiling": [f"{r['module']}.{r['attr']}" for r in rows if r["full"]],
        "note": ("Entries, not bytes. Byte accounting would need a deep sizer on "
                 "every write, which costs more than it saves; per-entry cost is "
                 "measured once and folded into each limit."),
    }


@app.get("/health/data")
def health_data():
    """Is the upstream data source actually working right now?"""
    from data_health import probe
    return probe()


@app.get("/health/data/history")
def health_data_history(days: int = Query(14, ge=1, le=90)):
    """Recent probes, so degradation reads as a trend not a bad moment."""
    from data_health import history
    return history(days=days)


class ShareRequest(BaseModel):
    sim_name: str


@app.post("/share/create")
def share_create(req: ShareRequest, user_id: str = Depends(require_user_id)):
    """Publish one simulation as a public read-only link. Opt-in, revocable."""
    from share import create_share
    r = create_share(req.sim_name, user_id=user_id)
    if "error" in r:
        raise HTTPException(status_code=404, detail=r["error"])
    return r


@app.post("/share/revoke")
def share_revoke(req: ShareRequest, user_id: str = Depends(require_user_id)):
    from share import revoke_share
    return revoke_share(req.sim_name, user_id=user_id)


@app.get("/share/{token}")
def share_read(token: str):
    """Public — the token is the credential. Exposes holdings, weights and
    returns; never the owner, their email or any rupee amount."""
    from share import get_shared
    r = get_shared(token)
    if "error" in r:
        raise HTTPException(status_code=404, detail=r["error"])
    return r


@app.get("/me/email-pref")
def me_email_pref(user_id: str = Depends(current_user_id)):
    """Has this user opted in to the weekly summary?"""
    from user_prefs import get_pref
    return get_pref(user_id)


@app.post("/me/email-pref")
def me_email_opt_in(me: dict = Depends(require_mail_identity)):
    """Opt in. The address is the account's own confirmed e-mail from a token
    that verifies, never the request body or user-editable metadata, so nobody
    can subscribe somebody else (Codex review R2/R3, 18 Nov 2026)."""
    from user_prefs import opt_in
    r = opt_in(me["user_id"], me["email"])
    if "error" in r:
        raise HTTPException(status_code=400, detail=r["error"])
    return r


@app.get("/me/alert-pref")
def me_alert_pref(user_id: str = Depends(current_user_id)):
    """Has this user opted in to watchlist price alerts by e-mail?"""
    from user_prefs import get_alert_pref
    return get_alert_pref(user_id)


@app.post("/me/alert-pref")
def me_alert_opt_in(me: dict = Depends(require_mail_identity)):
    """Opt in to watchlist alerts (V4-04 / R4, 19 Nov 2026). Same rule as the
    weekly summary: the address is the account's own confirmed e-mail from a
    verified token. The alerts job mails only users with this row, about their
    own watchlist."""
    from user_prefs import alert_opt_in
    r = alert_opt_in(me["user_id"], me["email"])
    if "error" in r:
        raise HTTPException(status_code=400, detail=r["error"])
    return r


@app.delete("/me/alert-pref")
def me_alert_opt_out(user_id: str = Depends(require_user_id)):
    """Opt out of watchlist alerts — deletes the stored address and the
    alert history (which stocks were last alerted; review fix, 19 Nov 2026)."""
    from user_prefs import alert_opt_out
    r = alert_opt_out(user_id)
    try:
        from alerts import forget_user
        forget_user(user_id)
    except Exception:
        pass
    return r


@app.delete("/me/email-pref")
def me_email_opt_out(user_id: str = Depends(require_user_id)):
    """Opt out — deletes the address rather than flagging it."""
    from user_prefs import opt_out
    return opt_out(user_id)


@app.delete("/me/account")
def me_delete_account(body: dict, user_id: str = Depends(current_user_id),
                      authorization: Optional[str] = Header(default=None)):
    """Erase the signed-in user's data and sign-in record (DPDP right to erasure).
    The body must be {"confirm": "DELETE"}, so a stray request cannot do it.

    Refused like every other write (account_deletion.refusal, same causes as
    require_user_id) but in its own words, e.g. "account deletion is
    unavailable" with 503 when the server cannot verify sign-ins, instead of a
    401 "Sign in" that no sign-in can fix (wrap-up review, 27 Nov 2026)."""
    from account_deletion import delete_account
    if (body or {}).get("confirm") != "DELETE":
        raise HTTPException(status_code=400, detail='Send {"confirm": "DELETE"} to delete your account.')
    r = delete_account(user_id, authorization=authorization)
    if "error" in r:
        raise HTTPException(status_code=r.get("status", 401), detail=r["error"])
    return r


@app.post("/digest/run-now")
def digest_run_now(_admin: str = Depends(require_admin)):
    """Run the weekly pass immediately — for testing the schedule, not a blast."""
    from weekly_digest import send_all_digests
    return send_all_digests()


@app.post("/digest/preview")
def digest_preview(user_id: str = Depends(current_user_id)):
    """Build this user's weekly digest WITHOUT sending it."""
    from weekly_digest import build_digest
    return build_digest(user_id)


@app.post("/digest/send", response_model=MailResult)
def digest_send(me: dict = Depends(require_mail_identity)):
    """Send this user's weekly digest to their own address. Skips when there is
    nothing worth saying — a weekly 'no change' trains people to ignore us."""
    from weekly_digest import send_digest
    result = send_digest(me["user_id"], to_email=me["email"]) or {}
    if "skip" in result:
        return MailResult(sent=False, skipped=str(result.get("skip"))[:200])
    # send_digest nests the transport result under "result" (with its "to");
    # only the outcome leaves this route.
    transport = result.get("result") or {}
    if not result.get("sent") or transport.get("error"):
        raise HTTPException(status_code=500,
                            detail="The e-mail could not be sent. Try again later.")
    return MailResult(sent=True, n_portfolios=result.get("n_portfolios"))


@app.get("/simulator/leaderboard")
def simulator_leaderboard(n: int = Query(5, ge=1, le=20)):
    """
    Top paper portfolios by return, anonymised.

    Deliberately returns no names, no holdings and no identities — with a pilot
    of a few classmates, either would identify the person immediately.
    """
    # Marks every active paper portfolio to market (~10.7 s on production).
    # Anonymised and identical for every visitor, so it is served from memory
    # and refreshed in the background at most every five minutes.
    from leaderboard import top_simulations
    from swr_cache import cached
    return cached(f"leaderboard:{n}", 300, lambda: top_simulations(n=n))


class BuildPortfolioRequest(BaseModel):
    amount: float = 100000
    horizon_months: int = 12
    max_loss_pct: float = 20.0
    n_stocks: int = 5
    risk: str = "balanced"


@app.post("/portfolio/build")
def portfolio_build(req: BuildPortfolioRequest):
    """
    Turn five beginner answers into a concrete portfolio, and say plainly
    whether its downside fits the loss limit they stated.
    """
    from portfolio_builder import build_portfolio
    result = build_portfolio(
        amount=req.amount, horizon_months=req.horizon_months,
        max_loss_pct=req.max_loss_pct, n_stocks=req.n_stocks, risk=req.risk)
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    return result


@app.get("/alpha/universe/top")
def alpha_universe_top(n: int = Query(10, ge=1, le=50)):
    """
    Top `n` names per cap tier from the full-universe scan.

    Always serves the last completed results. A scan in progress is invisible
    here by design — users should never see a "scanning" state.
    """
    # Same answer for every visitor until the next scan completes, so it is
    # served from memory and refreshed in the background (was ~3 s a load).
    from universe_scan import top_by_tier
    from swr_cache import cached
    return cached(f"universe_top:{n}", 300, lambda: top_by_tier(n=n))


@app.get("/alpha/universe/status")
def alpha_universe_status():
    """Progress of the background universe scan (for you, not the UI)."""
    from universe_scan import get_state
    return get_state()


@app.post("/alpha/universe/scan")
def alpha_universe_scan(force: bool = Query(False), _admin: str = Depends(require_admin)):
    """Start the background scan. No-op if one is already running."""
    from universe_scan import start_scan
    return start_scan(force=force)


@app.get("/alpha/signal-history")
def alpha_signal_history(ticker: str = Query(...), limit: int = Query(30, ge=1, le=200)):
    """This stock's stored signal over time — today, yesterday, 5 days ago."""
    from universe_scan import get_signal_history
    return {"ticker": ticker.strip().upper(),
            "history": get_signal_history(ticker, limit=limit)}


@app.get("/alpha/top-picks")
def alpha_top_picks():
    """
    Scan the curated universe and return the top buys / avoids by factor score.
    Honest framing: a screen, not advice. Cached 30 min.
    """
    return top_picks()


@app.post("/predictions/snapshot")
def predictions_snapshot(_admin: str = Depends(require_admin)):
    """Log today's alpha picks (ticker, score, signal, price) to grade later."""
    return log_predictions_snapshot()


@app.get("/predictions/track")
def predictions_track(min_days: int = 7):
    """Honest scorecard: how have past logged picks performed vs the Nifty?"""
    return evaluate_predictions(min_days=min_days)


@app.get("/alpha/regime-adjusted")
def alpha_regime_adjusted(ticker: str = Query(...)):
    """Retired: adjusted the alpha score by a regime label that failed its test. See /market-risk."""
    raise HTTPException(status_code=410, detail=REGIME_RETIRED)


@app.post("/alpha/retrain")
def alpha_retrain(
    tickers: list = None,
    start_date: str = Query("2019-01-01"),
    end_date:   str = Query("2022-12-31"),
    _admin: str = Depends(require_admin),
):
    """
    Refit factor weights using OLS regression on historical NSE data.
    Returns fitted coefficients, R², t-statistics, and suggested new weights.
    """
    default_tickers = [
        "TCS.NS", "INFY.NS", "HDFCBANK.NS", "RELIANCE.NS",
        "ICICIBANK.NS", "SBIN.NS", "HINDUNILVR.NS", "MARUTI.NS",
        "SUNPHARMA.NS", "BHARTIARTL.NS",
    ]
    result = retrain_weights(tickers or default_tickers, start_date, end_date)
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    return result


# ---------------------------------------------------------------------------
# Portfolio Optimizer — MVO + Black-Litterman + Efficient Frontier
# ---------------------------------------------------------------------------

@app.post("/optimizer/mvo")
def optimizer_mvo(req: MVORequest):
    """
    Mean-Variance Optimisation (Markowitz 1952).

    Finds portfolio weights that maximise Sharpe ratio (or minimise variance).
    Returns optimal weights, expected return, volatility, and Sharpe.
    Compares against equal-weight baseline.

    Body: {"tickers": ["HDFCBANK.NS","TCS.NS","RELIANCE.NS"], "target": "max_sharpe"}
    """
    result = mean_variance_optimize(
        req.tickers, period_months=req.period_months,
        target=req.target, min_weight=req.min_weight, max_weight=req.max_weight,
        risk_free_pct=req.risk_free_pct,
        current_weights=req.current_weights, turnover_lambda=req.turnover_lambda,
                                  max_sector_pct=req.max_sector_pct,
    )
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    return result


@app.post("/optimizer/black-litterman")
def optimizer_bl(req: BLRequest):
    """
    Black-Litterman optimiser with FinBERT sentiment views (He & Litterman 1999).

    Inject your sentiment views as Bayesian priors that shift equilibrium weights.
    High-confidence positive views increase allocation; negative views decrease it.

    sentiment_views format: {ticker: [expected_excess_return, confidence]}
    e.g. {"HDFCBANK.NS": [0.04, 0.8]}  means +4% excess return, 80% confident.

    Body:
      {
        "tickers": ["HDFCBANK.NS","TCS.NS","RELIANCE.NS"],
        "sentiment_views": {"HDFCBANK.NS": [0.04, 0.8], "TCS.NS": [-0.02, 0.7]}
      }
    """
    views = {k: tuple(v) for k, v in req.sentiment_views.items()}
    result = black_litterman_optimize(req.tickers, views, period_months=req.period_months, tau=req.tau)
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    return result


@app.post("/optimizer/frontier")
def optimizer_frontier(req: FrontierRequest):
    """
    Trace the full efficient frontier for a set of NSE stocks.

    Returns 50 (risk, return) combinations plus tangency portfolio,
    min-variance portfolio, and equal-weight position for comparison.
    Use the frontier array to draw the classic Markowitz curve.
    """
    result = efficient_frontier(req.tickers, period_months=req.period_months, n_points=req.n_points,
                                risk_free_pct=req.risk_free_pct)
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    return result


@app.post("/optimizer/hrp")
def optimizer_hrp(req: FrontierRequest):
    """
    Hierarchical Risk Parity (López de Prado 2016).

    Modern alternative to Markowitz that uses correlation clustering instead
    of matrix inversion. Produces diversified, robust weights that hold up
    better out-of-sample. No expected-return estimates needed.

    Body: {"tickers": ["HDFCBANK.NS","TCS.NS","RELIANCE.NS","INFY.NS"]}
    """
    result = hierarchical_risk_parity(req.tickers, period_months=req.period_months,
                                      risk_free_pct=req.risk_free_pct)
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    return result


@app.post("/optimizer/regime-adaptive")
def optimizer_regime_adaptive(req: FrontierRequest):
    """
    Uses Hierarchical Risk Parity, and shows the current market-risk reading.

    This used to pick Markowitz, Min-CVaR or HRP from the HMM regime label. A
    pre-registered test (docs/REGIME_DETECTOR_RESULT_2026-09-28.md) found that
    label tracked single days (median run 1 day), so the chosen optimiser could
    change every day for no reason. By owner decision (2026-09-28) it uses HRP,
    which needs no return forecast, until a test shows that switching on a
    measured signal helps. The market-risk reading is shown for information; it
    does not choose anything. Path kept so saved links keep working.
    """
    from market_risk import market_risk
    result = hierarchical_risk_parity(req.tickers, period_months=req.period_months,
                                      risk_free_pct=req.risk_free_pct)
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    risk = market_risk()
    result["market_risk"] = None if "error" in risk else {
        k: risk.get(k) for k in ("state", "as_of", "volatility_20d_pct", "typical_volatility_pct", "meaning")}
    result["chosen_optimizer"] = "Hierarchical Risk Parity"
    result["regime_rationale"] = (
        "Uses Hierarchical Risk Parity, which needs no return forecast. This page used to switch "
        "optimiser on a market-regime label, but a test found that label followed single days, so "
        "the choice changed for no reason. The market-risk reading is shown for information only.")
    return result


@app.get("/market-risk")
def market_risk_current():
    """Is the Nifty's recent volatility above or below its one-year typical level?
    A tested risk reading, not a forecast of direction."""
    from market_risk import market_risk
    r = market_risk()
    if "error" in r:
        raise HTTPException(status_code=503, detail=r["error"])
    return r


@app.post("/optimizer/risk-parity")
def optimizer_risk_parity(req: FrontierRequest):
    """Equal Risk Contribution (Risk Parity): every holding contributes equal risk."""
    result = equal_risk_contribution(req.tickers, period_months=req.period_months,
                                     risk_free_pct=req.risk_free_pct)
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    return result


@app.post("/optimizer/max-diversification")
def optimizer_max_diversification(req: FrontierRequest):
    """Maximum Diversification portfolio (Choueifaty & Coignard 2008)."""
    result = maximum_diversification(req.tickers, period_months=req.period_months,
                                     risk_free_pct=req.risk_free_pct)
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    return result


@app.post("/optimizer/min-cvar")
def optimizer_min_cvar(req: FrontierRequest):
    """Minimum-CVaR (Expected Shortfall) portfolio — optimises the crash tail."""
    result = min_cvar_optimize(req.tickers, period_months=req.period_months,
                               risk_free_pct=req.risk_free_pct)
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    return result


@app.post("/optimizer/auto")
def optimizer_auto(req: AlphaViewsRequest):
    """
    Full pipeline: Alpha scores → Black-Litterman → Optimal weights.

    Automatically computes alpha scores for all tickers, converts them
    to BL views, and runs the optimiser. No manual view input needed.

    Body: {"tickers": ["HDFCBANK.NS","TCS.NS","RELIANCE.NS","INFY.NS"]}
    """
    result = optimize_with_alpha_views(req.tickers, period_months=req.period_months,
                                       risk_free_pct=req.risk_free_pct, tau=req.tau)
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    return result


# ---------------------------------------------------------------------------
# Pairs Trading / Statistical Arbitrage
# ---------------------------------------------------------------------------

@app.post("/pairs/find")
def pairs_find(req: PairsFindRequest):
    """
    Scan a list of tickers for cointegrated pairs (suitable for pairs trading).
    Returns pairs ranked by cointegration p-value (lower = stronger).

    Body: {"tickers": ["HDFCBANK.NS","ICICIBANK.NS","SBIN.NS","AXISBANK.NS"]}
    """
    result = find_cointegrated_pairs(req.tickers, period_months=req.period_months)
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    return result


@app.post("/pairs/analyze")
def pairs_analyze(req: PairAnalyzeRequest):
    """
    Analyse one pair: hedge ratio, cointegration, z-score, half-life, and the
    current trading signal (long/short/flat).

    Body: {"stock_a": "HDFCBANK.NS", "stock_b": "ICICIBANK.NS"}
    """
    result = analyze_pair(req.stock_a, req.stock_b, req.period_months, req.entry_z, req.exit_z)
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    return result


@app.post("/pairs/backtest")
def pairs_backtest(req: PairBacktestRequest):
    """
    Backtest a market-neutral pairs trading strategy on two stocks.
    Returns return, Sharpe, drawdown, number of trades, and equity curve.
    """
    result = backtest_pair(req.stock_a, req.stock_b, req.period_months, req.entry_z, req.exit_z)
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    return result


# ---------------------------------------------------------------------------
# Fama-French 3-factor model
# ---------------------------------------------------------------------------

@app.get("/factors/regression")
def factors_regression(
    ticker: str = Query(..., description="NSE ticker e.g. HDFCBANK.NS"),
    period_months: int = Query(36, description="Lookback window"),
):
    """
    Fama-French 3-factor regression for a stock.

    Decomposes the stock's return into alpha + market/size/value factor
    exposures, with t-stats and p-values. Tells you whether the stock has
    genuine alpha or is just factor exposure.
    """
    result = factor_regression(ticker, period_months=period_months)
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    return result


# ---------------------------------------------------------------------------
# Monte Carlo simulation
# ---------------------------------------------------------------------------

@app.post("/montecarlo/simulate")
def montecarlo_simulate(req: MonteCarloRequest):
    """
    Run a Monte Carlo simulation of a portfolio's future value.

    Methods: "normal" | "t" (fat-tailed) | "bootstrap" (historical resampling).
    Returns outcome percentiles, probability of loss, fan-chart bands,
    and a histogram of final values.

    Body: {"holdings": {"HDFCBANK.NS": 50, "TCS.NS": 50}, "method": "bootstrap"}
    """
    result = mc_simulate(
        req.holdings, req.initial_value, req.horizon_days,
        req.n_simulations, method=req.method,
        target_value=req.target_value,
    )
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    return result


@app.post("/montecarlo/compare")
def montecarlo_compare(req: MonteCarloRequest):
    """
    Run all three Monte Carlo methods on the same portfolio and compare.
    Reveals how much the Normal distribution understates NSE crash risk
    vs fat-tailed and bootstrap methods.
    """
    result = mc_compare(req.holdings, req.initial_value, req.horizon_days, req.n_simulations)
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    return result


# ---------------------------------------------------------------------------
# Options Lab — Black-Scholes
# ---------------------------------------------------------------------------

@app.post("/options/black-scholes")
def options_black_scholes(req: BlackScholesRequest):
    """
    Price a European option (Black-Scholes-Merton) with Greeks, risk-neutral
    probability of finishing ITM, and a payoff-at-expiry curve for plotting.
    """
    t_years = max(req.days_to_expiry, 0) / 365.0
    result = bs_price(req.spot, req.strike, t_years, req.rate_pct, req.vol_pct, req.option_type)
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    result["days_to_expiry"] = req.days_to_expiry
    result["payoff"] = bs_payoff(req.strike, result["price"], req.option_type, req.spot)
    return result


@app.post("/options/implied-vol")
def options_implied_vol(req: ImpliedVolRequest):
    """Back out the implied volatility from an observed option market price."""
    t_years = max(req.days_to_expiry, 0) / 365.0
    result = bs_iv(req.market_price, req.spot, req.strike, t_years, req.rate_pct, req.option_type)
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    return result


_BACKTEST_CACHE: dict = {}

@app.get("/research/momentum-backtest")
def research_momentum_backtest(
    start: str = Query("2019-01-01", description="Backtest start date"),
    top_fraction: float = Query(0.2, description="Hold top X of universe by momentum"),
):
    """
    Honest walk-forward backtest of the 12-1 momentum factor vs the Nifty:
    no look-ahead, transaction costs included, with a significance t-test.
    Heavy (downloads a full universe), so cached ~6 hours.
    """
    import time
    key = f"{start}:{top_fraction}"
    hit = _BACKTEST_CACHE.get(key)
    if hit and time.time() - hit[0] < 6 * 3600:
        return hit[1]
    result = run_momentum_backtest(start=start, top_fraction=top_fraction)
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    _BACKTEST_CACHE[key] = (time.time(), result)
    return result


@app.get("/research/low-vol-backtest")
def research_low_vol_backtest(
    start: str = Query("2019-01-01"),
    bottom_fraction: float = Query(0.2, description="Hold lowest-vol X of the universe"),
):
    """Honest walk-forward backtest of the low-volatility anomaly vs the Nifty. Cached ~6h."""
    import time
    key = f"lv:{start}:{bottom_fraction}"
    hit = _BACKTEST_CACHE.get(key)
    if hit and time.time() - hit[0] < 6 * 3600:
        return hit[1]
    result = run_low_vol_backtest(start=start, bottom_fraction=bottom_fraction)
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    _BACKTEST_CACHE[key] = (time.time(), result)
    return result


@app.get("/research/seasonality")
def research_seasonality(
    ticker: str = Query("^NSEI", description="Index/stock; default Nifty 50"),
    years: int = Query(20, description="Years of history"),
):
    """Monthly calendar-effect (seasonality) analysis with significance and caveats."""
    import time
    key = f"seas:{ticker}:{years}"
    hit = _BACKTEST_CACHE.get(key)
    if hit and time.time() - hit[0] < 6 * 3600:
        return hit[1]
    result = seasonality_analysis(ticker, years)
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    _BACKTEST_CACHE[key] = (time.time(), result)
    return result


@app.get("/options/autofill")
def options_autofill(ticker: str = Query(..., description="NSE ticker, e.g. RELIANCE.NS")):
    """
    Pre-fill Black-Scholes inputs from a real NSE stock: live spot price and
    annualised historical volatility (a proxy — reliable NSE options-implied
    vol isn't freely available). Strike defaults to the nearest round spot.
    """
    import numpy as np
    try:
        import yfinance as yf
        tk = ticker.upper().strip()
        if not tk.endswith(".NS"):
            tk += ".NS"
        hist = yf.download(tk, period="6mo", progress=False, auto_adjust=True, timeout=15)
        close = hist["Close"].squeeze().dropna()
        if len(close) < 20:
            raise HTTPException(status_code=404, detail=f"No price data for {tk}")
        spot = float(close.iloc[-1])
        daily = close.pct_change().dropna()
        ann_vol = float(daily.std() * np.sqrt(252) * 100)
        # nearest sensible round strike
        step = 10 if spot < 500 else (50 if spot < 2000 else 100)
        strike = round(spot / step) * step
        return {"ticker": tk, "spot": round(spot, 2), "strike": strike,
                "vol_pct": round(ann_vol, 2), "vol_basis": "6-month historical (annualised)"}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


# ---------------------------------------------------------------------------
# Regime Detector
# ---------------------------------------------------------------------------

@app.get("/regime")
def regime_current(
    ticker: str = Query("^NSEI", description="Index ticker (default: Nifty 50)"),
    lookback_days: int = Query(252, description="Days of history to fit HMM on"),
):
    """
    Research record only: the 3-state Gaussian HMM that failed its pre-registered test.

    Its labels follow single days (docs/REGIME_DETECTOR_RESULT_2026-09-28.md), so the
    app does not show it and nothing uses its weight adjustments. Kept so the result
    can be reproduced. The app's tested regime signal is /market-risk.
    """
    result = detect_regime(ticker, lookback_days=lookback_days)
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    return result


# ---------------------------------------------------------------------------
# Research / Signal studies
# ---------------------------------------------------------------------------

@app.get("/research/sentiment-alpha")
def research_sentiment_alpha(
    ticker: str = Query(..., description="NSE ticker e.g. HDFCBANK.NS"),
    days_back: int = Query(120, description="How far back to look for news"),
):
    """
    STUDY: Does negative FinBERT sentiment predict negative next-day/week returns?

    Tests on real NSE price data + news headlines.
    Returns signal strength, win rate, t-statistic, and p-value.
    A p-value < 0.05 means the signal is statistically significant.
    """
    result = sentiment_alpha_study(ticker, days_back=days_back, forward_windows=[1, 5, 10])
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    return result


@app.post("/research/momentum")
def research_momentum(req: MomentumStudyRequest):
    """
    STUDY: Do past NSE winners keep winning? (Momentum factor)

    Ranks provided tickers by trailing N-month return each month,
    long top third vs bottom third, measures next-month spread.
    Returns t-test result and monthly win rate.

    Body: {"tickers": ["TCS.NS","INFY.NS","HDFCBANK.NS",...], "lookback_months": 6}
    """
    result = momentum_study(
        req.tickers, req.lookback_months, req.holding_months, req.start_year
    )
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    return result


@app.get("/research/mean-reversion")
def research_mean_reversion(
    ticker: str = Query(..., description="NSE ticker"),
    threshold_pct: float = Query(3.0, description="Shock size to test e.g. 3.0 = ±3%"),
    forward_days:  int   = Query(5,   description="Days to measure reversal over"),
):
    """
    STUDY: Do large single-day moves in NSE stocks reverse within 5 days?

    Finds every day with abs(return) > threshold%, measures next N-day return.
    Tells you whether mean reversion is real and significant for this stock.
    """
    result = mean_reversion_study(ticker, threshold_pct, forward_days)
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    return result


@app.post("/research/correlation")
def research_correlation(req: CorrelationStudyRequest):
    """
    STUDY: Which stock combinations actually diversify risk?

    Returns pairwise correlation matrix, best/worst diversifier pairs,
    and how much volatility combining these stocks removes vs holding individually.

    Body: {"tickers": ["TCS.NS","HDFCBANK.NS","HINDUNILVR.NS",...]}
    """
    result = correlation_study(req.tickers, req.start_date, req.end_date, req.period_months)
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    return result


@app.post("/research/macro-signal")
def research_macro_signal(req: MacroSignalRequest):
    """
    STUDY: Does a macro news keyword predict sector returns?

    Example: does 'crude oil surge' in headlines predict negative BPCL/IndiGo returns?
    Tests on real news + price data with t-test significance.

    Body: {"macro_keyword": "crude oil", "sector_ticker": "INDIGO.NS"}
    """
    result = macro_sector_signal_study(
        req.macro_keyword, req.sector_ticker, req.days_back, req.forward_days
    )
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    return result


@app.get("/research/full-report")
def research_full_report(ticker: str = Query(..., description="NSE ticker")):
    """
    Run all research studies for a single stock and return a unified report.
    Includes sentiment alpha, mean reversion, and Sharpe vs benchmark.
    Takes 30-60 seconds.
    """
    result = full_research_report(ticker)
    return result


# ---------------------------------------------------------------------------
# Health check
# ---------------------------------------------------------------------------

@app.get("/")
def root():
    try:
        from auth import auth_status
        _auth = auth_status()
    except Exception as e:
        _auth = {"verified": False, "detail": f"auth status unavailable: {e}"}
    return {
        "service": "Indian Stock Investor Intelligence Platform",
        "status":  "running",
        "docs":    "/docs",
        # Surfaced so a deploy missing SUPABASE_JWT_SECRET is visible rather
        # than silently falling back to weaker per-user separation.
        "auth":    _auth,
    }


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)
