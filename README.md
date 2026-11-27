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
python tests/test_modules_integration.py     # import-safety + integration
python tests/run_ci.py                       # the whole backend suite (52 suites)
```

The frontend has no test script. `cd frontend && npm run build` checks that it compiles.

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
| **My Stocks** | Personal watchlist with live prices and P&L |
| **Simulator** | Paper-trade against real NSE prices (realtime) or replay historical data |
| **Portfolio Lab** | Mean-variance optimisation, Black-Litterman, HRP, efficient frontier |
| **Research** | Sentiment-alpha backtest, mean-reversion, momentum studies, pairs trading |
| **Markets** | MCX commodities, macro news, market-risk reading (the earlier HMM regime model failed its test and is retired) |
| **Calculators** | SIP, lumpsum, STCG/LTCG tax |

### Alpha model
Ranks NSE stocks on four quantitative factors — **momentum**, **quality**, **value**, and **sentiment** — then explains each signal with a Fama-French reality check. Only momentum has been tested so far; see [RESEARCH_momentum.md](RESEARCH_momentum.md).

---

## Tech stack

**Backend** — Python 3.11, FastAPI, yfinance, FinBERT (sentiment), GARCH (arch), XGBoost, scipy/statsmodels, APScheduler

**Frontend** — React 18, Vite, Tailwind CSS, Recharts, TanStack Query, React Router v6

---

## Local setup

### Prerequisites
- Python 3.11+
- Node.js 18+
- A free [NewsAPI](https://newsapi.org) key

### 1. Clone

```bash
git clone https://github.com/YOUR_USERNAME/quant-india.git
cd quant-india
```

### 2. Backend

```bash
cd backend
python -m venv venv
# Windows:
venv\Scripts\activate
# macOS/Linux:
source venv/bin/activate

pip install -r requirements.txt

cp .env.example .env
# Edit .env and add your NEWS_API_KEY (names only listed below)
```

> **GPU note:** `requirements.txt` installs the CPU build of PyTorch. If you have an NVIDIA GPU, replace the `torch` line with:
> ```
> pip install torch --index-url https://download.pytorch.org/whl/cu124
> ```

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

Frontend is live at `http://localhost:5173`. The Vite dev server proxies `/api` to `localhost:8000` automatically.

### Environment variables

Backend (`backend/.env`, copy from `backend/.env.example`; set on Render in production):

| Variable | Required | Description |
|---|---|---|
| `NEWS_API_KEY` | Yes | [newsapi.org](https://newsapi.org) free key |
| `GMAIL_ADDRESS` | No | Gmail address that sends alerts |
| `GMAIL_APP_PASSWORD` | No | Gmail app password (not your main password) |
| `FRONTEND_URL` / `BACKEND_URL` | No | Set in production for CORS and email links |
| `SUPABASE_URL` | Production | Your Supabase project URL. Needed so the backend can verify sign-in tokens. Without it, account deletion is switched off on purpose. |
| `SUPABASE_JWT_SECRET` | Production | Supabase JWT secret (Project Settings, API) used to verify sign-in tokens |
| `DATABASE_URL` | No | Supabase Postgres connection string. If empty, the app uses a local SQLite file |
| `ADMIN_TOKEN` | No | Secret that protects the admin and maintenance endpoints |
| `ADMIN_USER_IDS` | No | Comma-separated user ids allowed to use admin endpoints |

Frontend (`frontend/.env`, or Vercel Environment Variables):

| Variable | Required | Description |
|---|---|---|
| `VITE_API_URL` | Production | URL of the Render backend (blank locally: Vite proxies `/api`) |
| `VITE_SUPABASE_URL` | No | Supabase project URL (a built-in fallback exists) |
| `VITE_SUPABASE_ANON_KEY` | No | Supabase publishable key (a built-in fallback exists) |

Never commit a real `.env` file. It is gitignored.

---

## Deployment

Full step-by-step in [DEPLOY.md](DEPLOY.md).

**Quick summary:**
- Backend → [Render](https://render.com) (Docker, Standard plan — 2 GB RAM needed for FinBERT)
- Frontend → [Vercel](https://vercel.com) (free, auto-detects Vite)

After a change: commit it, push to `main`, and Render and Vercel redeploy
automatically. See [HANDOVER.md](HANDOVER.md) for who owns which account.

---

## Project structure

```
quant-india/
├── backend/
│   ├── main.py              # FastAPI app, all route definitions
│   ├── requirements.txt
│   ├── Dockerfile
│   ├── .env.example
│   └── modules/
│       ├── alpha_model.py       # 4-factor alpha scoring (fixed weights)
│       ├── metrics.py           # Valuation, Piotroski, DuPont, health score
│       ├── sentiment.py         # FinBERT news sentiment
│       ├── regime_detector.py   # Gaussian HMM market regime (retired: failed its test)
│       ├── garch_vol.py         # GARCH volatility forecasting
│       ├── screener.py          # NSE universe screener
│       ├── portfolio_optimizer.py  # MVO, Black-Litterman, HRP
│       ├── simulator.py         # Paper trading engine
│       ├── news.py / rss_news.py   # NewsAPI + RSS feed aggregation
│       └── ...
└── frontend/
    ├── src/
    │   ├── App.jsx              # Routes
    │   ├── api.js               # All Axios calls
    │   ├── pages/
    │   │   ├── Dashboard.jsx
    │   │   ├── StockExplorer.jsx   # Stocks list + detail (combined)
    │   │   ├── MyStocks.jsx
    │   │   ├── Simulator.jsx
    │   │   ├── PortfolioLab.jsx
    │   │   ├── QuantResearch.jsx
    │   │   ├── Markets.jsx
    │   │   └── Calculators.jsx
    │   └── components/
    │       ├── Sidebar.jsx
    │       ├── AlphaMeter.jsx
    │       ├── StatCard.jsx
    │       └── ...
    └── vite.config.js
```

---

## Known limitations

- **Ephemeral storage on Render** — watchlist and saved simulations reset on redeploy. Add a persistent disk to fix.
- **NSE stock-list download** may be blocked from some cloud IPs; a built-in fallback covers the major stocks.
- **~30-60 s cold start** after the backend idles (FinBERT reload). Top Picks specifically warns about this.
- Data is sourced from yfinance (delayed ~15 min during market hours) and NewsAPI. Not for live trading.

---

## Disclaimer

This project is for educational and research purposes only. Nothing here constitutes financial advice. Past model performance does not predict future returns.
