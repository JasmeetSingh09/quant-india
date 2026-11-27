# Deployment Guide — Quant India

For how the live site is set up now, [README.md](README.md) and [HANDOVER.md](HANDOVER.md) are the current reference; this guide walks through a first-time setup.

Deploys as two parts, plus a Supabase project for sign-in and the database:
- **Backend** (FastAPI + FinBERT) → Render (needs ~2 GB RAM → Standard plan, ~$25/mo)
- **Frontend** (React) → Vercel (free)
- **Sign-in and database** → Supabase (sign-up and sign-in, and the production Postgres database)

The code is already committed to git and all config files are ready
(`Dockerfile`, `render.yaml`, `vercel.json`, the two `.env.example` files). Your real `.env`
is gitignored and will NOT be uploaded.

---

## Step 1 — Push to GitHub (5 min)

1. Create a free account at https://github.com
2. Create a new **empty** repository (e.g. `quant-india`). Do NOT add a README.
3. In your terminal, from the project folder, run (replace YOUR_USERNAME):

```bash
git remote add origin https://github.com/YOUR_USERNAME/quant-india.git
git branch -M main
git push -u origin main
```

(GitHub will ask you to log in / paste a personal access token the first time.)

---

## Step 2 — Deploy the Backend on Render (10 min)

1. Sign up at https://render.com (connect your GitHub).
2. **New + → Web Service →** pick your `quant-india` repo.
3. Render auto-detects `render.yaml`. Confirm:
   - Root directory: `backend`
   - Runtime: Docker
   - Plan: **Standard (2 GB)** — required for FinBERT. The free/starter plans
     (512 MB) will crash on model load.
4. Add your settings under **Environment** (these are NOT in the repo; every name is listed,
   with a comment, in `backend/.env.example`):
   - `SUPABASE_URL` = the Supabase project URL (Supabase → Project Settings → API). It
     verifies ES256/RS256 sign-ins, which also needs the `cryptography` package; the
     production image does not install it yet (HANDOVER.md, Known issues, item 1)
   - `SUPABASE_JWT_SECRET` = the project's legacy JWT secret. It verifies HS256 sign-ins
   - `DATABASE_URL` = the Supabase Postgres connection string. Production keeps its data
     there, so it survives redeploys; without it the backend uses a SQLite file
   - `NEWS_API_KEY` = your NewsAPI key (optional: news comes from RSS feeds, and NewsAPI is
     only the fallback)
   - `GMAIL_ADDRESS`, `GMAIL_APP_PASSWORD` (optional, for alerts; mail goes only to each
     user's own confirmed, opted-in address — `GMAIL_RECEIVER` is no longer read)
   - `SUPABASE_ANON_KEY`, `ADMIN_TOKEN`, `ADMIN_USER_IDS` (optional; `render.yaml` names
     neither these nor `DATABASE_URL`, so add them by hand)
   - `FRONTEND_URL` = leave blank for now; fill in after Step 3
5. Click **Create**. First build takes ~10 min (it downloads FinBERT).
6. When live, copy the URL, e.g. `https://quant-india.onrender.com`.
   Test it: open `<that URL>/` — you should see the JSON status message. Its `auth` part
   is all clear only with `"verified": true` and no `"warning"`; with no sign-in keys set it
   shows `"verified": false` and no warning.

---

## Step 3 — Deploy the Frontend on Vercel (5 min)

1. Sign up at https://vercel.com (connect GitHub).
2. **Add New → Project →** pick your `quant-india` repo.
3. Set **Root Directory** to `frontend`.
4. Under **Environment Variables**, add:
   - `VITE_API_URL` = your Render backend URL from Step 2
     (e.g. `https://quant-india.onrender.com`)
   - `VITE_SUPABASE_URL`, `VITE_SUPABASE_ANON_KEY` (optional: without them the site uses
     the project built into `frontend/src/supabaseClient.js`)
5. Click **Deploy**. ~2 min. You get a public URL like
   `https://quant-india.vercel.app` — **this is your shareable link.**

---

## Step 4 — Connect them (CORS) (2 min)

1. Go back to Render → your backend → Environment.
2. Set `FRONTEND_URL` = your Vercel URL (e.g. `https://quant-india.vercel.app`). It is
   listed for CORS, but CORS currently allows any origin (the API uses no cookies), so
   today this changes nothing.
3. Save — Render redeploys automatically.

Done. Your site is live at the Vercel URL, talking to the Render backend.

---

## Known limitations (fine for a demo)

- **Saved data survives redeploys** when `DATABASE_URL` points at Supabase Postgres,
  as in production. Without it the backend uses a SQLite file, which survives a
  redeploy only on the persistent disk that `render.yaml` adds (a free Render
  service cannot have one). News and market data re-fetch either way.
- **First request after idle is slow.** If the backend sleeps, the first hit
  takes ~30-60 s to wake + reload FinBERT.
- **NSE stock-list download is paused** by rule (`AGENTS.md` rule 1); search uses
  the company names and symbols already stored.

---

## Updating the live site later

Any time you change code, run the tests in `README.md` first (the backend gate, then
`npm test` and `npm run build` in `frontend`). Then:
```bash
git add -A
git commit -m "your change"
git push
```
A push to `main` deploys: Render and Vercel both redeploy automatically. So push or
merge to `main` only with the owner's approval, never between 00:02 and 03:00 UTC
(05:32–08:30 IST), while the nightly scan runs, and never while a backfill runs
(`AGENTS.md` rule 4). After the deploy, run the read-only checks under "How to check
your work" in `AGENTS.md` (Step 2 says when `GET /` is all clear), then save one stock
while signed in.
