# Handover: Quant India

Written for Jasmeet on 27 Nov 2026, and updated the same day once the second wrap-up pass was live. It says who holds which account, where everything lives, how to change it, what the wrap-up changed, and what is still open.

## What you have
Quant India is a stock research site for the Indian market (NSE). It shows live prices, scores stocks on four factors (momentum, quality, value, sentiment), reads news sentiment, and has portfolio tools, a paper-trading simulator and calculators. It also shows honestly which signals have and have not been tested. See `README.md` for features and how to run it, and `AGENTS.md` for the rules every AI agent working on it follows.

## Accounts: who holds what
Seeraj is the owner (`AGENTS.md`). He holds the hosting accounts, and dashboard actions and setting values are his. Merging or pushing to `main` deploys to production, so it needs his go-ahead. Secret values never go in the code, a chat or a document: only their names are written down, in `backend/.env.example` and `frontend/.env.example`.

| Service | What it is used for | Who holds it |
|---|---|---|
| GitHub | Holds the code and runs CI. Pushing to `main` triggers both deploys | Jasmeet: the repository is on his account. Merging to `main` needs Seeraj's go-ahead |
| Render | Hosts the backend (the `backend` folder, Docker, Standard plan because the sentiment model needs 2 GB of memory). Its Environment holds the backend settings | Seeraj |
| Vercel | Hosts the website (the `frontend` folder) | Seeraj |
| Supabase | Sign-up and sign-in, and the production database (Postgres, through `DATABASE_URL`) | Seeraj |
| Domain registrar | Owns `quantindia.app`; its DNS points at Vercel | Not recorded in the repo. Ask Seeraj and note it here |
| NewsAPI (optional) | The fallback news source: news comes from RSS feeds, and NewsAPI is tried only when they return nothing | Not recorded in the repo. The key, if used, goes in Render's Environment |
| Gmail (optional) | Sends alert e-mails using an app password | Not recorded in the repo. The address and app password, if used, go in Render's Environment |

## Where it is hosted
- Website: `https://www.quantindia.app` on Vercel.
- Backend: a Render web service named `quant-india-backend`, at `https://quant-india.onrender.com`.
- Database: Supabase Postgres in production (`DATABASE_URL`), so saved data survives redeploys. Without `DATABASE_URL` the backend falls back to a SQLite file, which on Render only survives a redeploy on the persistent disk in `render.yaml`.
- Settings (secrets) live in the Render and Vercel dashboards, under Environment. The names, with a comment for each, are in `backend/.env.example` and `frontend/.env.example`, and in the tables in `README.md`. Secret values are never in the code. The public Supabase URL and publishable key are, by design: they are the fallback in `frontend/src/supabaseClient.js` (Known issues, item 11). `render.yaml` names most backend variables, but not `DATABASE_URL`, `SUPABASE_ANON_KEY`, `ADMIN_TOKEN` or `ADMIN_USER_IDS`, so a backend set up from scratch gets those by hand (without `DATABASE_URL` it uses its own SQLite file, not the production data). With neither `SUPABASE_URL` nor `SUPABASE_JWT_SECRET` set, e-mail and account deletion are refused.

## How to update it
1. Change the code on your computer. Run it with the steps under "Local setup" in `README.md` (a Python 3.12 venv that includes PyTorch, which the backend needs to start), or with `START.bat` (starts both servers). `START.bat` runs whichever `python` comes first on the PATH, so start it from a terminal where that venv is active, not by double-clicking it as its header suggests.
2. Test it. Everything runs offline.
   - Backend, on Python 3.12 (`README.md` explains why): `cd backend && python tests/run_ci_selftest.py && python tests/run_ci.py`. All 80 suites must pass. A new test file goes into `SUITES` in `backend/tests/run_ci.py`.
   - The tests are kept off the production database. The gate starts every suite with `PYTHON_DOTENV_DISABLED=1` (so `backend/.env` is not read) and an empty `DATABASE_URL`, and the suites that import `main` set `DATABASE_URL` to empty themselves and refuse to run on Postgres (`backend/tests/CI_SUITES.md` says why). Still, never put the production `DATABASE_URL` in a local `backend/.env`: set it in the terminal only when you mean to reach production.
   - Frontend: `cd frontend && npm install && npm test && npm run build`. Two of the tests import axios, so `npm install` comes first.
   - CI runs the same on every push.
3. Merging or pushing to `main` deploys both sites. Do it only with Seeraj's go-ahead, and never between 00:02 and 03:00 UTC (05:32–08:30 IST), while the nightly scan runs, or while a backfill runs (`AGENTS.md` rule 4).
4. After a deploy, run the read-only checks in `AGENTS.md` ("How to check your work"): `GET /strategy/drift/v1.4` gives the live commit, `GET /strategy/drift/v1.6.0` must show no behavioural drift, `GET /health/caches` gives memory (keep it under about 1.6 GB at idle), and `GET /` shows the `auth` part. Sign-in checks are all clear only when `auth.verified` is `true` and there is no `auth.warning`: a server with no sign-in keys shows `verified: false` and no warning, and production today shows `verified: true` with a warning (Known issues, item 1). Then save one stock while signed in, which `GET /` cannot stand in for (Known issues, item 2).
5. If an environment variable needs changing, ask Seeraj to change it in the Render or Vercel dashboard, then redeploy. Read the sign-in notes in `backend/.env.example` first if it is `SUPABASE_URL` or `SUPABASE_JWT_SECRET`.
6. Database changes live in `docs/sql/`. They are run in the Supabase SQL editor. The launch-hardening script `2026-10-29_launch_hardening.sql` is applied on the live project (checked 27 Nov 2026).

## Wrap-up changes (27 Nov 2026)
Two passes, both on 27 Nov 2026, and both live.

**First pass: commit `de21fed`.** Account deletion now refuses, instead of trusting an unchecked sign-in, when the server has no sign-in verification set up. This handover was added, and `README.md` was updated.

**Second pass: commit `7604085`, pushed to `main` at 07:02 UTC on 27 Nov 2026.** Its commit message lists only the frontend work (LoadState, the `.env.example` test, `portfolioWeights`, `query`), but the backend changes below are in it too. The read-only checks after the deploy passed: CI on `7604085`, Render serving `7604085`, no behavioural drift on v1.6.0, memory at 1,256.6 MB, `GET /` with `auth.verified: true` (and the warning in Known issues, item 1), and Vercel serving the new frontend. A signed-in save has not been tried yet (Next steps, item 2). The pass covers every finding the first pass left open, plus what three review rounds found:

- **Tickers with symbols load the right stock.** Values in API addresses are now encoded (`frontend/src/lib/query.js`, used throughout `frontend/src/api.js`), so `M&M.NS` (Mahindra & Mahindra) stays one ticker instead of turning into `M`. Values inside an address path, such as commodity keys and thesis ids, are encoded too. One side effect: an optional value that is not set is now left out instead of being sent as the word "undefined" or "null".
- **Pages say when something fails.** News and Commodities (on Markets), the stock page, My Stocks, the Simulator, Portfolio Lab, the Signals tab, the Dashboard, Pairs, Risk, Theses, the landing page and the score, signal and evidence panels now show an error with a Try again button, a "nothing to show" message, or a note that the figures on screen are old, instead of a blank panel. The shared pieces are in `frontend/src/components/LoadState.jsx`. The Signals tab also no longer shows the previous study's result after you switch studies.
- **No invented numbers when a price is missing** (`AGENTS.md` rule 7). A holding without a live price shows "No live price" and is left out of the portfolio totals, instead of being valued at its buy price (`backend/modules/portfolio_tracker.py`). When the USD/INR rate cannot be fetched, rupee prices of international commodities are left out instead of using a fixed rate of 84 (`backend/modules/commodities.py`). The Methods comparison (Advanced) leaves out its "Your portfolio" row when a holding has no price, instead of counting that holding as 0%. India ETFs on Markets now show ₹, not $.
- **Saving without a sign-in is refused.** The 20 routes that save or change a user's data (watchlist, portfolio, simulator, theses, share links, e-mail opt-outs) answer 401 "Sign in to save or change your data." to a caller who is not signed in, instead of writing to one shared anonymous account. A sign-in the server can check but that fails (forged, expired or for the wrong audience) gets a 401, and if the sign-in key server cannot be reached, a 503. A kind of sign-in token the server cannot check still saves, as before, under `unverified:<id>`, and the server cannot tell whether such a token is real. On the production server that means ES256 and RS256 tokens until `cryptography` is installed: anyone can make one up, with no account, and save (see Known issues, item 1).
- **Sign-in tokens are checked for their audience** (`authenticated`, which every Supabase user token carries), in `backend/modules/auth.py`.
- **Account deletion explains itself.** It says when the server is not set up to verify sign-ins (503), and says "Sign in to delete your account." only when you are not signed in. It now also deletes what was saved under `unverified:<id>`.
- **`GET /` reports sign-in checks honestly.** It shows a `warning` for each kind of sign-in token the server cannot verify, and what that means for users.
- **Simulator limits.** The value chart saves at most one point per simulation every 5 minutes (it used to save one on every view). The names `.` and `..` are refused, because a browser drops them from the address, so such a simulation could never be opened. Weekly-challenge answers are capped at 1,000 characters and 20,000 stored answers.
- **The server accepts "no value" (`null`)** for 9 optional request fields in `backend/main.py`, such as the Methods comparison's current weights.
- **Settings lists.** `backend/.env.example` lists every variable the backend reads, with a comment each. `frontend/.env.example` is new. `render.yaml` now names `SUPABASE_URL` and `SUPABASE_JWT_SECRET`.
- **Tests.** The frontend has 35 offline tests (`npm test`), which CI now runs before the build. New backend suites: `user_write_auth_test.py` (278 checks), `missing_price_test.py` (35), `sim_write_bounds_test.py` (21) and `explicit_null_fields_test.py` (17). `account_deletion_test.py` grew from 42 to 71 checks. The backend gate went from 76 suites and 170,590 checks to 80 suites and 170,970 checks, all passing.

**Follow-up, the same day.** The docs were corrected (this file, `README.md`, `DEPLOY.md`, `backend/tests/CI_SUITES.md`), and the backend tests can no longer reach a production database through a local `backend/.env` (How to update it, step 2).

## Known issues
In order of importance. Item 1 is urgent; nothing else is urgent for a demo.
1. **The production server cannot verify sign-ins, so signed-in users' saved data is open to anyone who knows their id.** The Supabase project signs sign-in tokens with ES256: commit `ca8d078` (12 Aug 2026) records its move to asymmetric signing keys, and its public key list (JWKS), checked on 27 Nov 2026, holds exactly one key, an EC P-256 (ES256) key. Verifying ES256 needs the `cryptography` package, which neither `backend/requirements.txt` nor the hash-pinned production lock installs, so `GET /` warns that ES256/RS256 tokens cannot be verified. A token the server cannot check still saves, under `unverified:<id>`, and the server cannot tell a real one from a made-up one. So every user who signs in this way (almost certainly every signed-in user, though no real sign-in has been tested):
   - cannot delete their account (a 503 saying the server cannot check this kind of sign-in yet);
   - cannot use e-mail alerts (401 "Sign in to use e-mail."), so task 5 of the CP5 user test (an e-mail alert) fails too;
   - has saved data that anyone who knows their id can read and change, with a made-up token for that id and no account.

   That was already so before the wrap-up, but since the second pass `GET /` says it to anyone who looks, and these docs say it too. The fix is Seeraj's (Next steps, item 1): add `cryptography` to the production lock and redeploy. That changes these users' id from `unverified:<id>` to `<id>`, so what they saved stops showing unless the rows are moved. Some of those rows could have been planted with a forged token, so whether to move each user's rows is his decision.
2. **A wrong `SUPABASE_JWT_SECRET` does not show on `GET /`.** It would make every save by a user with an HS256 sign-in fail with 401 "could not be verified". With the project on ES256 (item 1) it may affect nobody, but nobody has tried a signed-in save since the second pass went live: ask Seeraj or Jasmeet to save one stock while signed in, and again after any change to the secret.
3. **The simulator still fills a missing price with the entry price** (`backend/modules/simulator.py`: `get_simulation_pnl` near line 706, and `remove_position` near line 1159, which then books the sale at that price). This feeds the Simulator page, the leaderboard, share links, the weekly summary and the value chart. If the stock has split since it was added, it can even show a gain that never happened. It needs the same "No live price" treatment the portfolio got.
4. **A failed news fetch looks like "no news".** RSS feeds are the main source and NewsAPI is only the fallback (`backend/modules/news.py`, `rss_news.py`). Both swallow their errors (NewsAPI's are only printed in the server log), so the news routes return an empty list and the pages can only say there is nothing to show. An outage of the RSS feeds looks the same unless NewsAPI fills in. An article whose publish time cannot be read shows as "-1m ago".
5. **Links from data feeds are not checked.** News URLs and company websites go straight into links (`pages/News.jsx`, `pages/Dashboard.jsx`, `pages/StockExplorer.jsx`, `components/StockContext.jsx`). React 18 only warns about a `javascript:` link, so allow only `http` and `https` links.
6. On Compare, after a failed comparison, pressing Compare again with the same tickers does nothing until you change something or reload the page.
7. Some older error lines still show the raw reason (for example "timeout of 60000ms exceeded") without a plain-English first line.
8. A simulation already named `.` or `..` cannot be opened or deleted from the app (new ones are refused). It needs a one-off database fix, with Seeraj's approval.
9. `backend/tests/four_factor_oracle_test.py` (not in the gate; `backend/tests/CI_SUITES.md` lists it) fails 3 checks on a known sector-mapping defect (D-01): three stocks are each mapped to two sectors, and Kalyan Jewellers and Edelweiss are valued against steel makers. Fixing it would change scores, so it needs a written proposal and Seeraj's approval first (`AGENTS.md` rule 3).
10. The nightly production check failed on 26 Nov on its data-coverage gate only (company data for 67% of stocks against an 85% line; ROE missing for 36% against a 25% line). Every functional check passed, and earlier nights passed. Watch the next runs; if it keeps failing, look at the fundamentals fetch, not the thresholds.
11. The Supabase URL and publishable key are written in `frontend/src/supabaseClient.js` as a fallback, on purpose. The key is public by design. `VITE_SUPABASE_URL` and `VITE_SUPABASE_ANON_KEY` override them when set; a deploy without those variables runs on the fallback, so keep it.
12. The first request after the backend sleeps takes 30 to 60 seconds.
13. Market data comes from yfinance and can be delayed or partial. Not for live trading.

## Next steps
1. **Seeraj: fix known issue 1, soon.** Add `cryptography` to `backend/requirements.txt` and to the hash-pinned production lock, with what it depends on (a reviewed change, as `backend/Dockerfile` explains; the image installs with `--no-deps`, and its `pip check` names anything missing). Redeploy, outside 00:02–03:00 UTC, and check that `GET /` shows `auth.verified: true` and no `auth.warning`. Then decide whether to move each user's `unverified:<id>` rows to `<id>`: some could have been planted with a forged token, and two rows can clash on the same name or ticker once moved.
2. Save one stock while signed in (Seeraj or Jasmeet). It is the one check after the second pass's deploy not done yet (Known issues, item 2).
3. Fix known issues 3 to 8. Each is small and can have a test.
4. Run the pre-registered net-of-costs momentum test (`docs/PREREG_MOMENTUM_NET_OF_COSTS_DRAFT_2026-10-15.md`) once it is approved, then update the Landing page claim that currently says "before trading costs".
5. Decide on the SEBI consultation point raised in `docs/LAUNCH_READINESS_REVIEW_2026-10-29.md` before promoting the site.
