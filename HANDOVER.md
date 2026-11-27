# Handover: Quant India

Written for Jasmeet, 27 Nov 2026. This says what you own, where it lives, how to change it, and what is still open.

## What you have
Quant India is a stock research site for the Indian market (NSE). It shows live prices, scores stocks on four factors (momentum, quality, value, sentiment), reads news sentiment, and has portfolio tools, a paper-trading simulator and calculators. It also shows honestly which signals have and have not been tested. See `README.md` for features and how to run it.

## Accounts you own
Keep every login in your own password manager. Nothing here should depend on anyone else.

| Service | What it is used for |
|---|---|
| GitHub | Holds the code. Pushing to `main` triggers both deploys |
| Vercel | Hosts the website (the `frontend` folder) |
| Render | Hosts the backend (the `backend` folder, Docker, Standard plan because the sentiment model needs 2 GB of memory) |
| Supabase | Sign-up and sign-in. Can also hold the database if `DATABASE_URL` is set |
| Domain registrar | Owns `quantindia.app`; its DNS points at Vercel |
| NewsAPI | Free key for the news fallback |
| Gmail (optional) | Sends alert emails using an app password |

## Where it is hosted
- Website: `https://www.quantindia.app` on Vercel.
- Backend: a Render web service named `quant-india-backend`.
- Settings (secrets) live in the Render and Vercel dashboards, under Environment. The names are listed in `README.md`. The values are not in the code.

## How to update it
1. Change the code on your computer. Run it with `START.bat` (starts both servers) or the steps in `README.md`.
2. Check the frontend builds: `cd frontend && npm run build`. Run the backend tests: `cd backend && python tests/run_ci.py`.
3. Commit and push to `main`. Render and Vercel redeploy by themselves.
4. If you change an environment variable, change it in the Render or Vercel dashboard, then redeploy.
5. Database changes live in `docs/sql/`. Run them in the Supabase SQL editor. Check whether `2026-10-29_launch_hardening.sql` was applied to your live project.

## Known issues
Nothing here is urgent for a demo. In order of importance:
1. **Fixed on a review branch, not yet live:** account deletion used to trust a sign-in token if the server was missing its Supabase settings. It now refuses instead. Make sure `SUPABASE_URL` and `SUPABASE_JWT_SECRET` are set on Render, or deletion stays switched off.
2. **Tickers with `&` break** (for example M&M, Mahindra & Mahindra). The frontend does not encode the ticker in the URL (`frontend/src/api.js`), so the wrong stock loads. Fix: wrap tickers in `encodeURIComponent`.
3. **News and Commodities pages go blank** if the data fails to load or is empty. They need an error message and a "nothing to show" message (`News.jsx`, `Commodities.jsx`).
4. `backend/.env.example` does not list the sign-in and database variable names. Add them so a new deploy is not misconfigured.
5. Someone who is not signed in and calls the API directly shares one anonymous watchlist. The app hides these tools behind sign-in, and no personal data is kept there.
6. When account deletion is refused because of server settings, the message says "Sign in", which is misleading.
7. The Supabase URL and publishable key are written in `frontend/src/supabaseClient.js` as a fallback. The key is meant to be public, but changing the env vars will not fully take effect while the fallback exists.
8. Render's disk resets on redeploy unless you add a persistent disk or set `DATABASE_URL`.
9. The first request after the backend sleeps takes 30 to 60 seconds.
10. Market data comes from yfinance and can be delayed or partial. Not for live trading.

## Next steps
- Fix items 2 to 4 above (small, and each can have a test).
- Run the pre-registered net-of-costs momentum test (`docs/PREREG_MOMENTUM_NET_OF_COSTS_DRAFT_2026-10-15.md`) once you approve it, then update the Landing page claim that currently says "before trading costs".
- Decide on the SEBI consultation point raised in `docs/LAUNCH_READINESS_REVIEW_2026-10-29.md` before promoting the site.
- Move the database to Supabase Postgres (`DATABASE_URL`) so watchlists survive redeploys.
