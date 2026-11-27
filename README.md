# Quant India

A full-stack NSE stock intelligence platform. Combines live market data, quantitative alpha scoring, news sentiment analysis, and portfolio tools in a single dark-mode dashboard.

**Correctness tests:** the quantitative models are covered by **~168,000 property/edge-case
assertions** (currently passing) — put-call parity, optimiser weight constraints,
Black-Litterman view responsiveness, HRP clustering behaviour, Monte Carlo
percentile ordering, and more. These check that the implementations compute what they claim;
they do not show that any signal predicts returns (see the app's Evidence panel and the research
write-ups for that). The suites are deterministic and offline:

```bash
cd backend
python tests/test_core_properties.py         # ~81,000 assertions
python tests/test_new_algorithms_stress.py   # ~87,000 assertions
python tests/run_ci_selftest.py              # proves the gate below can still fail
python tests/run_ci.py                       # the whole backend gate: 80 suites, ~171,000 checks, about 5 min
```

`tests/test_modules_integration.py` (import safety and integration) is not offline, so it is
not in that list or in the gate: it makes two network calls, and it loads the real FinBERT
model, so it needs PyTorch (see [Local setup](#2-backend)) and downloads the model the first
time. `backend/tests/CI_SUITES.md` lists it with the other suites that reach the network.

Run the backend tests on **Python 3.12**, the version in `backend/Dockerfile` and CI. The
pinned `numpy==1.26.4` has no wheel for newer versions (it will not install on 3.14), so make a
3.12 virtual environment as in [Local setup](#2-backend) and add `httpx`, which FastAPI's test
client needs. `run_ci.py` blocks the network itself, so no suite calls Yahoo, NSE, Supabase or a
news API. Its list of suites is `SUITES` in `backend/tests/run_ci.py`; a new test file must be
added there.

The frontend has offline tests too (plain `node --test`, no test framework): the URL-encoding
guard that keeps tickers such as `M&M.NS` in one piece (`src/lib/query.test.js`,
`src/api.urls.test.js`), a check of `frontend/.env.example` (`src/env.example.test.js`), and the
portfolio-weight helper (`src/lib/portfolioWeights.test.js`). `src/api.urls.test.js` and
`src/lib/portfolioWeights.test.js` import axios, so run `npm install` first.

```bash
cd frontend
npm install       # first: two of the tests import axios
npm test          # offline node tests
npm run build     # checks that it compiles
```

`npm test` needs Node 22.15 or newer to run every test. On older Node, the part of
`src/api.urls.test.js` that loads the real `api.js` is skipped, with a note saying why. CI runs
the backend gate, `npm test` and the build on every push.

See **[VALIDATION.md](VALIDATION.md)** for each model's formulation, how it was
validated, its assumptions, and its known limitations — and
**[RESEARCH_momentum.md](RESEARCH_momentum.md)** for an honest backtest write-up
(where correcting a look-ahead flaw erased half the measured edge).

---

## Features

| Section | What it does |
|---|---|
| **Dashboard** | Live Nifty 50 prices, MCX commodities, market news, top picks (alpha model), market-risk reading, and prediction track record |
| **Stocks** | Screener table across the NSE universe with P/E / ROE / market cap / sector filters — click any row for full analysis |
| **Stock Detail** | Company intro, 52-week range, intraday chart, full valuation & balance sheet metrics, 4-factor score (fixed, hand-set weights) with each factor's contribution shown, GARCH volatility forecast, news sentiment |
| **Compare** | 2 to 6 stocks side by side: growth of ₹100, drawdowns, value, quality, risk and the model's view. No row names a winner |
| **Theses** | Your own notes on why you hold a view on a stock, with the triggers that would prove it wrong, for a later review. The app never suggests or rates a thesis |
| **My Stocks** | Personal watchlist with live prices and P&L |
| **Simulator** | Paper-trade against real NSE prices (realtime) or replay historical data |
| **Portfolio Lab** | Mean-variance optimisation, Black-Litterman, HRP, efficient frontier |
| **Markets** | MCX commodities, macro news, market-risk reading (the earlier HMM regime model failed its test and is retired) |
| **Calculators** | SIP, lumpsum, STCG/LTCG tax |
| **Advanced** | Kept apart from the main list, in three groups: Does the model work? (Validation, Methods, Signals, Backtest), Risk & diversification (Risk, Correlation, Factors) and Market patterns (Pairs, Seasonality, Options). Signals was the Research page (`/research` now opens Advanced): sentiment-alpha, momentum, mean-reversion and diversification studies |

### Alpha model
Ranks NSE stocks on four quantitative factors — **momentum**, **quality**, **value**, and **sentiment** — then explains each signal with a Fama-French reality check. Only momentum has been tested so far; see [RESEARCH_momentum.md](RESEARCH_momentum.md).

---

## Tech stack

**Backend** — Python 3.12, FastAPI, yfinance, FinBERT (sentiment), GARCH (arch), XGBoost, scipy/statsmodels, APScheduler

**Frontend** — React 18, Vite, Tailwind CSS, Recharts, TanStack Query, React Router v6

---

## Local setup

### Prerequisites
- Python 3.12 (production and CI use it; newer versions cannot install the pinned numpy)
- Node.js 22 (what CI uses; `npm test` needs 22.15 or newer)
- Optional: a free [NewsAPI](https://newsapi.org) key. News comes from RSS feeds; NewsAPI is only the fallback when they return nothing.

### 1. Clone

```bash
git clone https://github.com/YOUR_USERNAME/quant-india.git
cd quant-india
```

### 2. Backend

```bash
cd backend
py -3.12 -m venv venv          # macOS/Linux: python3.12 -m venv venv
venv\Scripts\activate          # macOS/Linux: source venv/bin/activate

pip install -r requirements.txt
pip install torch --index-url https://download.pytorch.org/whl/cpu   # PyTorch, CPU build (see the note below)
pip install httpx              # only needed to run the tests

cp .env.example .env
# Every name is listed there with a comment. Empty means the default, and for
# local development they can all stay empty.
```

> **PyTorch note:** `requirements.txt` leaves PyTorch out on purpose, to avoid the 2 GB CUDA build (the `Dockerfile` installs the CPU build from PyTorch's own index), so install it with the line above. Without it the backend stops at startup with `No module named 'torch'`, because `main.py` loads the FinBERT sentiment model. The backend gate does not need it: CI runs the gate without PyTorch. If you have an NVIDIA GPU, install the CUDA build instead of the CPU one, with the command for your CUDA version from [pytorch.org](https://pytorch.org/get-started/locally/). FinBERT then uses the GPU by itself.

```bash
uvicorn main:app --reload --port 8000
```

Backend is live at `http://localhost:8000`. First startup downloads FinBERT (~420 MB).

### 3. Frontend

```bash
cd frontend
npm install
npm run dev
```

Frontend is live at `http://localhost:5173`. The Vite dev server proxies `/api` to `localhost:8000` automatically. Locally the frontend needs no settings; to set any, copy `frontend/.env.example` to `frontend/.env.local`.

### Environment variables

Names only. Secret values are never in the code. The public Supabase URL and publishable key are, by design: they are the fallback in `frontend/src/supabaseClient.js`. `backend/.env.example` and `frontend/.env.example` list every variable their part of the app reads, with a comment for each.

Backend (`backend/.env`, copied from `backend/.env.example`; in production, set in Render's Environment):

| Variable | Needed | What it does |
|---|---|---|
| `SUPABASE_URL` | Production | Supabase project URL. Verifies ES256/RS256 sign-in tokens (JWKS) and looks up a user's e-mail. ES256/RS256 also needs the `cryptography` package, which `requirements.txt` and the production lock do not install yet |
| `SUPABASE_JWT_SECRET` | Production | The project's legacy JWT secret. Verifies HS256 sign-in tokens |
| `SUPABASE_ANON_KEY` | No | Publishable (anon) key, sent when the backend looks up the caller's own e-mail |
| `DATABASE_URL` | Production | Supabase Postgres connection string (production uses it). Empty: a local SQLite file. Never put the production one in a local `backend/.env`: set it in the terminal only when you mean to reach production |
| `ADMIN_TOKEN` | No | Random secret of 32+ characters for the owner-only routes, sent as the `X-Admin-Token` header |
| `ADMIN_USER_IDS` | No | Comma-separated Supabase user ids whose verified sign-in counts as admin |
| `NEWS_API_KEY` | No | NewsAPI key, for the fallback: news comes from RSS feeds, and NewsAPI is tried only when they return nothing. Empty: no fallback |
| `GMAIL_ADDRESS` | No | Gmail address that sends watchlist alerts and the weekly summary, only to each user's own confirmed, opted-in address |
| `GMAIL_APP_PASSWORD` | No | Gmail app password, not the account password |
| `FRONTEND_URL` | No | The website's URL, listed for CORS. CORS currently allows any origin (the API uses no cookies), so it changes nothing today |
| `NSE_COLLECTION`, `BSE_COLLECTION` | No | Leave empty. They switch on NSE and BSE downloads, which are paused (`AGENTS.md` hard rules 1 and 2) |
| `DATA_DIR` | No | Folder for state files and the SQLite database. Default `backend/data`; `/app/data` on the Render disk. Leave it unset, not empty |

**Sign-in checks.** With neither `SUPABASE_URL` nor `SUPABASE_JWT_SECRET` set (fine for local development), sign-ins are not verified: saving still works, with users told apart by unverified token claims, but e-mail and account deletion are refused. Without a sign-in, saving or changing user data gets a 401. `GET /` shows which kinds of sign-in token the server can verify, with a `warning` for each kind it cannot. A token of a kind it cannot verify still saves, under `unverified:<id>`, and could have been made up by anyone (see Known limitations). On a server people already use:
- Setting or changing either key, or installing `cryptography`, can change a signed-in user's id. What they saved as `unverified:<id>` then stops showing, and nothing moves it across. Moving those rows is the owner's decision, because a forged sign-in could have written some of them.
- `GET /` cannot tell a wrong `SUPABASE_JWT_SECRET` from the right one. With a wrong one, every save by a user with an HS256 sign-in fails with 401 "could not be verified". After setting or changing it, save one stock while signed in.

Frontend (`frontend/.env.local`, copied from `frontend/.env.example`; in production, set in the host's Environment Variables). Vite builds these into the public JavaScript bundle, so never put a secret here:

| Variable | Needed | What it does |
|---|---|---|
| `VITE_API_URL` | Production | URL of the Render backend. Leave it empty only locally, where Vite proxies `/api`. A deployed site without it sends every call to the static host, and pages show "nothing to show" instead of an error |
| `VITE_SUPABASE_URL` | No | Supabase project URL. Empty: the one built into `src/supabaseClient.js` |
| `VITE_SUPABASE_ANON_KEY` | No | Supabase publishable key, public by design. Empty: the built-in one |

Never commit a real `.env` or `.env.local` file. Both are gitignored.

---

## Deployment

[DEPLOY.md](DEPLOY.md) walks through a first-time setup. For how the live site is set up now,
this README and [HANDOVER.md](HANDOVER.md) are the reference.

**Quick summary:**
- Backend → [Render](https://render.com) (Docker, Standard plan — 2 GB RAM needed for FinBERT). Set every backend variable marked "Production" in the table above.
- Frontend → [Vercel](https://vercel.com) (free, auto-detects Vite). Set `VITE_API_URL`.

Pushing to `main` deploys both: Render and Vercel redeploy automatically. So push or merge
to `main` only with the owner's approval, never between 00:02 and 03:00 UTC (05:32–08:30
IST), while the nightly scan runs, and never while a backfill runs (`AGENTS.md` rule 4). After a
deploy, run the read-only checks under "How to check your work" in [AGENTS.md](AGENTS.md), then
save one stock while signed in. Sign-in checks are all clear only when `GET /` shows
`auth.verified: true` and no `auth.warning`: a server with no sign-in keys shows
`verified: false` and no warning. Production shows a warning today (see Known limitations).
See [HANDOVER.md](HANDOVER.md) for who holds which account.

---

## Project structure

```
quant-india/
├── backend/
│   ├── main.py              # FastAPI app, all route definitions
│   ├── requirements.txt
│   ├── Dockerfile
│   ├── .env.example         # every variable the backend reads (names only)
│   ├── tests/               # run_ci.py (the offline gate) and its suites
│   └── modules/
│       ├── alpha_model.py       # 4-factor alpha scoring (fixed weights)
│       ├── metrics.py           # Valuation, Piotroski, DuPont, health score
│       ├── sentiment.py         # FinBERT news sentiment
│       ├── regime_detector.py   # Gaussian HMM market regime (retired: failed its test)
│       ├── garch_vol.py         # GARCH volatility forecasting
│       ├── screener.py          # NSE universe screener
│       ├── portfolio_optimizer.py  # MVO, Black-Litterman, HRP
│       ├── simulator.py         # Paper trading engine
│       ├── news.py / rss_news.py   # news: RSS feeds first, NewsAPI as the fallback
│       └── ...
└── frontend/
    ├── .env.example             # the three VITE_ variables (names only)
    ├── src/
    │   ├── App.jsx              # Routes
    │   ├── api.js               # All Axios calls (query values encoded by lib/query.js)
    │   ├── lib/                 # query.js, portfolioWeights.js and their *.test.js
    │   ├── pages/
    │   │   ├── Dashboard.jsx
    │   │   ├── StockExplorer.jsx   # Stocks list + detail (combined)
    │   │   ├── Compare.jsx
    │   │   ├── Theses.jsx
    │   │   ├── MyStocks.jsx
    │   │   ├── Simulator.jsx
    │   │   ├── PortfolioLab.jsx
    │   │   ├── Advanced.jsx        # Validation, methods, signals, backtest, risk, factors, pairs, options
    │   │   ├── Markets.jsx
    │   │   └── Calculators.jsx
    │   └── components/
    │       ├── Sidebar.jsx
    │       ├── LoadState.jsx       # shared error, empty and "old data" messages
    │       ├── AlphaMeter.jsx
    │       ├── StatCard.jsx
    │       └── ...
    └── vite.config.js
```

---

## Known limitations

- **Storage** — production keeps its data in Supabase Postgres (`DATABASE_URL`), so it survives redeploys. Without `DATABASE_URL` the backend uses a SQLite file, which on Render survives a redeploy only on the persistent disk that `render.yaml` adds.
- **Sign-in checks on the production image** — it does not install `cryptography`, so ES256/RS256 sign-in tokens cannot be verified there yet, and the Supabase project signs with ES256 (its public key list, checked 27 Nov 2026). Until then the server cannot tell a real ES256 sign-in from a made-up one: both can save, under `unverified:<id>`, so anyone who knows a signed-in user's id can read and change what that user saved, and those users cannot delete their account or use e-mail. The fix is the owner's; see Known issues in [HANDOVER.md](HANDOVER.md) before changing it.
- **NSE stock-list download** is paused by rule (`AGENTS.md` rule 1; `backend/modules/nse_access.py`, which `stock_universe.py` checks). Search uses the company names and symbols already stored, including the NSE list saved on 2026-08-21.
- **~30-60 s cold start** after the backend idles (FinBERT reload).
- Prices come from yfinance (delayed ~15 min during market hours), news from RSS feeds with NewsAPI as the fallback. Not for live trading.

---

## Disclaimer

This project is for educational and research purposes only. Nothing here constitutes financial advice. Past model performance does not predict future returns.
