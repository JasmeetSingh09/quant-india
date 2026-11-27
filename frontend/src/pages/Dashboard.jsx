import { useState, useEffect } from 'react'
import { useQuery } from '@tanstack/react-query'
import { getMCX, getMarketRisk, getMarketNews, getPrice, getPredictionTrack, getBenchmark } from '../api'
import Spinner from '../components/Spinner'
import { LoadError } from '../components/LoadState'
import Explainer from '../components/Explainer'
import CapTierPicks from '../components/CapTierPicks'
import Leaderboard from '../components/Leaderboard'
import EmailOptIn from '../components/EmailOptIn'
import NotAdvice from '../components/NotAdvice'
import { TrendingUp, TrendingDown, ArrowUpRight, ArrowDownRight, RefreshCw, History } from 'lucide-react'
import { Link, useNavigate } from 'react-router-dom'
import ErrorBoundary from '../components/ErrorBoundary'
import { DateText } from '../components/Dates'
import Term from '../components/Term'
import { signalLabel, SIGNAL_TITLE, rankBadgeClass, scoreTextClass } from '../signalLabel'

const NIFTY_STOCKS = ['RELIANCE.NS','TCS.NS','HDFCBANK.NS','INFY.NS','ICICIBANK.NS']

const FACTORS = [
  ['momentum',  'Momentum'],
  ['quality',   'Quality'],
  ['value',     'Value'],
  ['sentiment', 'Sentiment'],
]

function dominant(contrib = {}) {
  const e = Object.entries(contrib)
  if (!e.length) return null
  return e.reduce((a, b) => (Math.abs(b[1]) > Math.abs(a[1]) ? b : a))
}

function PickCard({ r, buy }) {
  const name = r.ticker.replace('.NS', '')
  const score = r.alpha_score
  const dom = dominant(r.contributions)
  return (
    <div className={`rounded-xl border p-3.5 bg-gray-900/60 ${buy ? 'border-sky-800/40' : 'border-slate-700/40'}`}>
      <div className="flex items-center justify-between mb-1.5">
        <div className="flex items-center gap-1.5">
          {buy
            ? <ArrowUpRight className="text-sky-400 shrink-0" size={15} />
            : <ArrowDownRight className="text-slate-500 shrink-0" size={15} />}
          <span className="font-mono font-bold text-sm">{name}</span>
        </div>
        <span className={`text-base font-bold font-mono ${scoreTextClass(score)}`}>
          {score > 0 ? '+' : ''}{score?.toFixed(0)}
        </span>
      </div>
      <div className="flex items-center justify-between text-[11px] mb-2">
        <span className={rankBadgeClass(r.signal)} title={SIGNAL_TITLE}>{signalLabel(r.signal)}</span>
        <span className="text-gray-500" title="How much of the model's input data was available for this stock — not the chance the signal is right.">{Math.round((r.confidence || 0) * 100)}% data</span>
      </div>
      <div className="space-y-1">
        {FACTORS.map(([k, label]) => {
          const v = r.contributions?.[k] ?? 0
          const pos = v >= 0
          const w = Math.min(Math.abs(v) * 2, 100)
          return (
            <div key={k} className="flex items-center gap-2 text-[10px]">
              <span className="w-14 text-gray-500 shrink-0">{label}</span>
              <div className="flex-1 h-1 bg-gray-800 rounded-full overflow-hidden">
                <div className={`h-full ${pos ? 'bg-green-500' : 'bg-red-500'}`} style={{ width: `${w}%` }} />
              </div>
              <span className={`w-8 text-right font-mono shrink-0 ${pos ? 'text-green-400' : 'text-red-400'}`}>
                {pos ? '+' : ''}{v.toFixed(0)}
              </span>
            </div>
          )
        })}
      </div>
      {dom && (
        <p className="mt-1.5 text-[10px] text-gray-600">
          Driven by <span className="text-gray-400">{dom[0]}</span>
        </p>
      )}
    </div>
  )
}

// Loading placeholders hold each block at its measured loaded height (18 Nov
// 2026, mid phone): the page used to grow as every panel filled in, a layout
// shift of 0.70-0.87 (live 1.24-1.47) that moved Top picks under the reader.
// Heights: 390 / 640 / 768 / 1024 / 1280+ px, measured on the built page.
const HOLD = {
  strip:   'h-[87px] sm:h-[95px] lg:h-[111px] xl:h-[95px]',
  commod:  'min-h-[500px] sm:min-h-[508px] lg:min-h-0',
  news:    'min-h-[640px] sm:min-h-[610px]',
  regime:  'min-h-[410px] sm:min-h-[307px] md:min-h-[257px] xl:min-h-[191px]',
}
function Holding({ className = '' }) {
  return <div aria-busy="true" className={`card ${className}`} />
}

function PriceTag({ ticker }) {
  const { data, isLoading } = useQuery({
    queryKey: ['price', ticker],
    queryFn: () => getPrice(ticker),
    // only poll while the delayed feed is active (stops ~15 min after market close)
    refetchInterval: q => (q.state.data?.feed_active ? 60000 : false),
  })
  if (isLoading) return (
    <div className={`card-sm ${HOLD.strip} animate-pulse bg-gray-800/40`} />
  )
  const pos = (data?.change_pct ?? 0) >= 0
  // No price, no change: a green "+0.00%" under a dash read as a flat day (V4-10).
  const known = data?.price != null && data?.change_pct != null
  return (
    <div className="card-sm">
      <p className="text-xs text-gray-500">{ticker.replace('.NS', '')}</p>
      <p className="text-lg font-bold font-mono leading-tight mt-0.5">
        {data?.price != null ? `₹${data.price.toLocaleString('en-IN')}` : '—'}
      </p>
      {known ? (
        <p className={`text-xs font-medium flex items-center gap-1 mt-1 ${pos ? 'text-green-400' : 'text-red-400'}`}>
          {pos ? <TrendingUp size={11} /> : <TrendingDown size={11} />}
          {pos ? '+' : ''}{data.change_pct.toFixed(2)}%
        </p>
      ) : <p className="text-xs text-gray-400 mt-1">—</p>}
    </div>
  )
}

// The index itself, first in the row of its holdings. Index points, not rupees:
// a ₹ sign on 23,346 would read as a price someone could pay.
function NiftyIndexCard() {
  const { data, isLoading } = useQuery({
    queryKey: ['price', '^NSEI'],
    queryFn: () => getPrice('^NSEI'),
    refetchInterval: q => (q.state.data?.feed_active ? 60000 : false),
  })
  if (isLoading) return (
    <div className={`card-sm ${HOLD.strip} animate-pulse bg-gray-800/40`} />
  )
  const pos = (data?.change_pct ?? 0) >= 0
  const known = data?.price != null && data?.change_pct != null
  return (
    <div className="card-sm border border-green-900/40">
      <p className="text-xs text-gray-400 font-semibold">NIFTY 50</p>
      <p className="text-lg font-bold font-mono leading-tight mt-0.5">
        {data?.price != null ? data.price.toLocaleString('en-IN', { maximumFractionDigits: 2 }) : '—'}
      </p>
      {known ? (
        <p className={`text-xs font-medium flex items-center gap-1 mt-1 ${pos ? 'text-green-400' : 'text-red-400'}`}>
          {pos ? <TrendingUp size={11} /> : <TrendingDown size={11} />}
          {data?.change != null && `${pos ? '+' : ''}${data.change.toFixed(2)} `}
          ({pos ? '+' : ''}{data.change_pct.toFixed(2)}%)
        </p>
      ) : <p className="text-xs text-gray-400 mt-1">—</p>}
    </div>
  )
}

function CommodityRow({ c }) {
  const up = c.change_pct >= 0
  return (
    <div className="flex items-center justify-between py-2.5 border-b border-gray-800 last:border-0">
      <div>
        <p className="text-sm font-medium">{c.name}</p>
        <p className="text-xs text-gray-500">{c.unit}</p>
      </div>
      <div className="text-right">
        {/* price_inr is null when the USD/INR rate could not be fetched (the
            server used to convert at a fixed 84.0; 27 Nov 2026): show the
            dollar quote instead of a bare "₹". */}
        <p className="text-sm font-mono font-semibold">
          {c.price_inr != null ? `₹${c.price_inr.toLocaleString('en-IN')}`
            : c.price_usd != null ? `$${Number(c.price_usd).toFixed(2)}` : '—'}
        </p>
        <p className={`text-xs font-medium ${up ? 'text-green-400' : 'text-red-400'}`}>
          {up ? '+' : ''}{c.change_pct?.toFixed(2)}%
        </p>
      </div>
    </div>
  )
}

function NewsCard({ article }) {
  const mins = article.published_minutes_ago
  const timeStr = mins == null ? '' : mins < 60 ? `${mins}m ago` : `${Math.floor(mins / 60)}h ago`
  return (
    <a href={article.url} target="_blank" rel="noreferrer"
      className="block p-3 rounded-lg hover:bg-gray-800 transition-colors border border-transparent hover:border-gray-700">
      <p className="text-sm font-medium leading-snug line-clamp-2">{article.title}</p>
      <div className="flex items-center gap-2 mt-1.5">
        <span className="text-xs text-gray-500">{article.source}</span>
        <span className="text-gray-700">·</span>
        <span className="text-xs text-gray-500">{timeStr}</span>
        {article.macro_impacts?.length > 0 && (
          <span className="badge-yellow ml-auto">Macro Impact</span>
        )}
      </div>
    </a>
  )
}

function TrackRecord() {
  const navigate = useNavigate()
  // Defaults to 21 because that is the horizon every signal card advertises.
  // It defaulted to 3, so a card badged "21d" sat directly above a record
  // measuring a completely different question — the shortest window flatters
  // the sample count, which is exactly the wrong thing to optimise for here.
  const [days, setDays] = useState(21)
  // Cap tier filter and a row budget. The 3-day horizon matures nearly every
  // logged pick, so the table rendered thousands of rows into a dashboard
  // panel — slow to paint and impossible to read. Neither is a data problem;
  // both are the page showing everything it has because nobody told it not to.
  const [tier, setTier] = useState('all')
  const [visible, setVisible] = useState(25)
  const { data, isLoading, isError, error, refetch, isFetching } = useQuery({
    queryKey: ['predTrack', days],
    queryFn: () => getPredictionTrack(days),
    staleTime: 10 * 60 * 1000,
  })
  // A new horizon or tier is a new list; keeping a scrolled-open budget would
  // dump hundreds of rows the moment someone switched.
  useEffect(() => { setVisible(25) }, [days, tier])

  const sc = data?.scorecard
  const rawPreds = data?.predictions || []
  // The model re-logs a snapshot daily, so each stock appears once per snapshot
  // date. Every row is now measured over the SAME fixed horizon, so "longest
  // held" no longer distinguishes them — keep the most recent snapshot instead.
  const preds = Object.values(rawPreds.reduce((acc, r) => {
    const cur = acc[r.ticker]
    if (!cur || (r.date ?? '') > (cur.date ?? '')) acc[r.ticker] = r
    return acc
  }, {}))
  // Filter, then sort, then budget — in that order, so "top 25" means the top
  // 25 of what you asked for rather than whatever survived a filter applied to
  // an already-truncated list.
  const tierCounts = preds.reduce((acc, r) => {
    const t = r.cap_tier || 'unknown'
    acc[t] = (acc[t] || 0) + 1
    return acc
  }, {})
  const filtered = tier === 'all' ? preds : preds.filter(r => (r.cap_tier || 'unknown') === tier)
  const sorted = filtered.slice().sort((a, b) => (b.forward_return_pct ?? 0) - (a.forward_return_pct ?? 0))
  const shown = sorted.slice(0, visible)

  const pct = v => v == null ? '—' : `${v > 0 ? '+' : ''}${v.toFixed(2)}%`
  const col = v => v == null ? 'text-gray-400' : v >= 0 ? 'text-green-400' : 'text-red-400'
  // Direction-aware. A negative excess return is BAD for a BUY and GOOD for a
  // SELL — the stock underperformed the index, which is what the SELL called.
  // Painting it red either way says "bad" about the model being right, which is
  // the same mistake as scoring a SELL by whether the stock went up.
  const colFor = (v, wantsDown) =>
    v == null ? 'text-gray-400'
      : (wantsDown ? v <= 0 : v >= 0) ? 'text-green-400' : 'text-red-400'

  return (
    <div className="card space-y-4">
      <div className="flex items-center justify-between flex-wrap gap-2">
        <h2 className="font-semibold flex items-center gap-2">
          <History size={18} className="text-blue-400" /> Track Record — did past picks actually work?
        </h2>
        <div className="flex items-center gap-1 text-xs">
          {/* Exact horizon now, not a minimum: each pick is priced N days after
              it was logged, so the three buttons really are three horizons. */}
          <span className="text-gray-500 mr-1">Horizon</span>
          {[3, 7, 14, 21].map(d => (
            <button key={d} onClick={() => setDays(d)}
              aria-pressed={days === d}
              className={`px-2 py-1 rounded ${days === d ? 'bg-green-700 text-white' : 'bg-gray-800 hover:bg-gray-700 text-gray-300'}`}>
              {d}d
            </button>
          ))}
        </div>
      </div>

      {/* A failed fetch fell through to "No matured predictions in this window
          yet", which told the reader the record was empty when it had simply
          not loaded (27 Nov 2026). */}
      {isLoading ? <Spinner size="sm" /> : isError && !data ? (
        <LoadError error={error} onRetry={refetch} retrying={isFetching}>
          Couldn't load the track record right now. Try again in a minute.
        </LoadError>
      ) : !sc ? (
        <div className="space-y-2">
          <p className="text-sm text-gray-500">{data?.status || 'No matured predictions in this window yet — check back as the record accrues.'}</p>
          {data?.days_of_history != null && (
            <p className="text-xs text-gray-600">
              {data.total_logged} logged · {data.distinct_days} distinct day(s) · {data.days_of_history} day(s) of history · DB: {data.db_backend}
            </p>
          )}
          {data?.diagnostic && (
            <div className="text-xs text-yellow-300 border border-yellow-700/40 bg-yellow-950/20 rounded-lg p-2.5">
              ⚠ {data.diagnostic}
            </div>
          )}
        </div>
      ) : (
        <>
          {/* Each side is scored on its own terms. A SELL is right when the
              stock FALLS, so colouring its average with the same rule as a BUY
              would paint a failed SELL green. The hit rate sits beside every
              average because a mean alone cannot tell 51% wins from 90% wins,
              and those are completely different signals. */}
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            {[['BUY', sc.by_signal?.buy, 'rose'], ['SELL', sc.by_signal?.sell, 'fell']].map(
              ([side, d, want]) => !d ? null : (
              <div key={side} className="card-sm">
                <div className="flex items-baseline justify-between gap-2">
                  <p className="stat-label">{signalLabel(side)} signals</p>
                  <span className="text-[11px] text-gray-500">{d.signals} signals</span>
                </div>
                <div className="grid grid-cols-2 gap-x-3 gap-y-1 mt-2">
                  <div>
                    <p className="text-[11px] text-gray-500">Hit rate</p>
                    <p className={`text-base font-medium ${
                      d.hit_rate_pct >= 55 ? 'text-green-400/90'
                      : d.hit_rate_pct >= 45 ? 'text-gray-300' : 'text-red-400/90'}`}>
                      {d.hit_rate_pct}%
                    </p>
                    {/* The uncertainty is set at the same weight as the number,
                        so "53.8%" cannot be scanned as accuracy on its own. */}
                    {d.significance && !d.significance.significant_at_5pct && (
                      <p className="text-[11px] text-amber-300/80 font-medium">
                        Very uncertain · {d.signals} signals
                      </p>
                    )}
                    <p className="text-[10px] text-gray-600">share that {want}</p>
                    {d.significance && (
                      <p className="text-[10px] text-gray-500 mt-0.5"
                         title={d.significance.plain}>
                        95% CI {d.significance.ci95_low_pct}–{d.significance.ci95_high_pct}%
                        {' · '}
                        <span className={d.significance.significant_at_5pct
                          ? 'text-green-400' : 'text-gray-500'}>
                          {d.significance.significant_at_5pct
                            ? `p=${d.significance.p_value}` : 'not significant'}
                        </span>
                      </p>
                    )}
                  </div>
                  <div>
                    <p className="text-[11px] text-gray-500">Avg return</p>
                    <p className="text-lg font-semibold text-gray-200">{pct(d.avg_return_pct)}</p>
                    <p className="text-[10px] text-gray-600">median {pct(d.median_return_pct)}</p>
                  </div>
                  <div className="col-span-2 pt-1 border-t border-gray-800">
                    <p className="text-[11px] text-gray-500">
                      vs Nifty <span className={colFor(d.avg_excess_vs_nifty_pct, want === 'fell')}
                        title={want === 'fell'
                          ? 'For a SELL, underperforming the index is the signal being right.'
                          : 'For a BUY, beating the index is the signal being right.'}>
                        {pct(d.avg_excess_vs_nifty_pct)}</span>
                      <span className="text-gray-600"> · best {pct(d.best_pct)} · worst {pct(d.worst_pct)}</span>
                    </p>
                  </div>
                </div>
              </div>
            ))}
          </div>

          {sc.by_signal?.note && (
            <p className="text-[11px] text-gray-500 leading-relaxed"><DateText text={sc.by_signal.note} /></p>
          )}

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div className="card-sm">
              <p className="stat-label">BUY − SELL spread<span className="text-gray-600"> (edge)</span></p>
              <p className={`stat-value ${col(sc.buy_minus_sell_pct)}`}>{pct(sc.buy_minus_sell_pct)}</p>
            </div>
            <div className="card-sm">
              <p className="stat-label">Avg excess vs Nifty</p>
              <p className={`stat-value ${col(sc.avg_excess_vs_nifty_pct)}`}>{pct(sc.avg_excess_vs_nifty_pct)}</p>
            </div>
          </div>

          {/* Picks are logged daily, so consecutive observations of one stock
              share almost all of their measurement window. Printing the raw
              count invites the reader to hear that many independent bets. */}
          {/* The honest sample, beside the full one. Shown together because the
              interesting thing is how far they disagree — when they do, the
              overlap was doing the work. */}
          {sc.independent_sample?.by_signal && (
            <div className="rounded-lg border border-gray-700 bg-gray-900/40 p-3">
              <p className="text-[11px] uppercase tracking-wide text-amber-400/90 mb-1">
                Preliminary — {sc.independent_sample.observations} independent windows
              </p>
              <p className="text-[11px] text-amber-200/70 mb-2 leading-relaxed">
                Too little independent data to say whether the model has predictive
                skill. Read the percentages below as noisy, not as accuracy.
              </p>
              <div className="grid grid-cols-2 gap-3">
                {[['BUY', sc.independent_sample.by_signal.buy, 'rose'],
                  ['SELL', sc.independent_sample.by_signal.sell, 'fell']].map(
                  ([side, d, want]) => !d ? null : (
                  <div key={side}>
                    <p className="text-[11px] text-gray-500">{signalLabel(side)} · {d.signals} signals</p>
                    <p className={`text-lg font-semibold ${
                      d.hit_rate_pct >= 55 ? 'text-green-400'
                      : d.hit_rate_pct >= 45 ? 'text-gray-200' : 'text-red-400'}`}>
                      {d.hit_rate_pct}%
                    </p>
                    <p className="text-[10px] text-gray-600">share that {want}</p>
                  </div>
                ))}
              </div>
              <p className="text-[10px] text-gray-500 mt-2 leading-relaxed">
                <DateText text={sc.independent_sample.note} />
              </p>
            </div>
          )}

          {sc.independence?.overlapping && (
            <div className="rounded-lg p-3 text-xs border border-amber-800/60 bg-amber-900/10 text-amber-200/90 leading-relaxed">
              <b>Sample size:</b> <DateText text={sc.independence.note} />
            </div>
          )}

          <div className={`rounded-lg p-3 text-sm border ${
            (sc.buy_minus_sell_pct ?? 0) > 0 ? 'border-green-800 bg-green-900/15 text-green-300'
                                             : 'border-yellow-800 bg-yellow-900/15 text-yellow-200'}`}>
            <b>Verdict:</b> {sc.verdict}
            <span className="block text-xs text-gray-400 mt-1">
              {days !== 21 && (
                <span className="block text-amber-300/80 mb-1">
                  Showing a {days}-day horizon. Signals are issued on a 21-day view,
                  so this measures a different question than the cards above.
                </span>
              )}
              {sc.independence?.period && (
                <span className="block text-gray-500 mb-1">
                  <DateText text={sc.independence.period} /> · {sc.independence.distinct_stocks} stocks · {days}-day horizon
                </span>
              )}
              {sc.matured_predictions} signal observations
              {sc.independence?.effective_independent_estimate
                ? ` (~${sc.independence.effective_independent_estimate} independent)` : ''}
              {' '}· alpha↔return correlation {sc.alpha_vs_return_correlation ?? '—'}
              {' '}(a value near 0 means the score barely predicts returns — expected on small samples).
            </span>
          </div>

          {/* Cap tier. A model that works only on the largest hundred
              names is a different product from one that works across the
              market, and a pooled table cannot show you which you have. */}
          <div className="flex items-center gap-1 text-xs flex-wrap">
            <span className="text-gray-500 mr-1">Size:</span>
            {[['all', 'All'], ['large', 'Large cap'], ['mid', 'Mid cap'],
              ['small', 'Small cap'], ['unknown', 'Unclassified']].map(([k, label]) => {
              const n = k === 'all' ? preds.length : (tierCounts[k] || 0)
              if (k !== 'all' && n === 0) return null
              return (
                <button key={k} onClick={() => setTier(k)} aria-pressed={tier === k}
                  className={`px-2 py-1 rounded ${tier === k
                    ? 'bg-green-700 text-white'
                    : 'bg-gray-800 hover:bg-gray-700 text-gray-300'}`}>
                  {label} <span className="opacity-60">{n}</span>
                </button>
              )
            })}
          </div>

          {/* From 640px: the table. Below it, one stacked row per pick (18 Nov
              2026): the six columns needed 544px and scrolled sideways inside
              a 358px card, so the returns were off screen on every phone. */}
          <div className="hidden sm:block table-wrap">
            <table className="w-full text-sm">
              <thead>
                <tr className="text-gray-500 text-xs border-b border-gray-800">
                  <th className="text-left py-2">Stock</th>
                  <th className="text-left">Signal</th>
                  <th className="text-right">Actual return</th>
                  <th className="text-right">vs Nifty</th>
                  <th className="text-right">Held</th>
                  <th className="text-right">Logged</th>
                </tr>
              </thead>
              <tbody>
                {shown.map((r, i) => (
                  <tr key={i}
                      onClick={() => navigate(`/stock?ticker=${encodeURIComponent(r.ticker)}`)}
                      className="border-b border-gray-800 last:border-0 hover:bg-gray-800/50 cursor-pointer">
                    <td className="py-1.5 font-mono text-gray-200 hover:underline">{r.ticker.replace('.NS','')}</td>
                    <td><span className={rankBadgeClass(r.signal)} title={SIGNAL_TITLE}>{signalLabel(r.signal)}</span></td>
                    <td className={`text-right font-mono ${col(r.forward_return_pct)}`}>{pct(r.forward_return_pct)}</td>
                    <td className={`text-right font-mono ${col(r.excess_pct)}`}>{pct(r.excess_pct)}</td>
                    <td className="text-right text-gray-400">{r.days_held}d</td>
                    <td className="text-right text-gray-500 text-xs font-mono whitespace-nowrap">{r.date}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <ul className="sm:hidden divide-y divide-gray-800 border-y border-gray-800">
            {shown.map((r, i) => (
              <li key={i}>
                <Link to={`/stock?ticker=${encodeURIComponent(r.ticker)}`}
                      className="grid grid-cols-[minmax(0,1fr)_auto] gap-x-3 gap-y-1.5 py-2.5 text-sm">
                  <span className="font-mono text-gray-200 truncate">{r.ticker.replace('.NS','')}</span>
                  <span className={`${rankBadgeClass(r.signal)} justify-self-end`} title={SIGNAL_TITLE}>{signalLabel(r.signal)}</span>
                  <span className="col-span-2 text-xs text-gray-400">
                    <span className="whitespace-nowrap">Actual return <span className={`font-mono ${col(r.forward_return_pct)}`}>{pct(r.forward_return_pct)}</span></span>
                    {' · '}<span className="whitespace-nowrap">vs Nifty <span className={`font-mono ${col(r.excess_pct)}`}>{pct(r.excess_pct)}</span></span>
                  </span>
                  <span className="col-span-2 text-xs text-gray-400">Held {r.days_held}d · Logged <span className="font-mono whitespace-nowrap">{r.date}</span></span>
                </Link>
              </li>
            ))}
          </ul>

          {/* Row budget. Says how many of how many, so a truncated list never
              reads as the whole record — the count is the honest part. */}
          {sorted.length > 0 && (
            <div className="flex items-center justify-between gap-3 flex-wrap text-xs">
              <span className="text-gray-500">
                Showing {shown.length} of {sorted.length}
                {tier !== 'all' && ` ${tier} cap`} pick{sorted.length === 1 ? '' : 's'}
                {tier !== 'all' && preds.length !== sorted.length
                  && ` (${preds.length} across all sizes)`}
              </span>
              <div className="flex items-center gap-2">
                {visible < sorted.length && (
                  <button onClick={() => setVisible(v => v + 50)} className="btn-ghost text-xs">
                    See more
                  </button>
                )}
                {visible < sorted.length && (
                  <button onClick={() => setVisible(sorted.length)} className="btn-ghost text-xs">
                    Show all {sorted.length}
                  </button>
                )}
                {visible > 25 && (
                  <button onClick={() => setVisible(25)} className="btn-ghost text-xs">
                    Show less
                  </button>
                )}
              </div>
            </div>
          )}

          <p className="text-xs text-gray-600">
            "Actual return" = how the stock moved from the day it was logged until now. A BUY that went up
            (green) or a SELL that went down was "right." One row per stock (its longest-held snapshot); the
            model re-logs daily, so the headline stats above still use every snapshot. Small samples are noisy.
          </p>
        </>
      )}
    </div>
  )
}

/**
 * MarketRiskBanner — how bumpy the market has been, readable at a glance.
 *
 * Replaced the Bull / Bear / Sideways banner (owner approval 2026-09-28). A
 * pre-registered test found that label followed single days: a median run of
 * one day, and 99% of "Bull" days were simply up days, so on 28 Sep 2026 it
 * read "Bull" on a day the Nifty fell 1.56%. This reading was confirmed on
 * four other markets: elevated volatility has tended to stay elevated over the
 * next month. It says nothing about direction, and the banner says so.
 */
export function MarketRiskBanner({ risk, loading, error }) {
  if (loading) return <Holding className={HOLD.regime} />
  if (error || !risk?.state) {
    return <p className="text-xs text-gray-500 text-center py-2">The market-risk reading is unavailable right now.</p>
  }
  const elevated = risk.state === 'Elevated'
  const ring = elevated ? 'border-amber-700/60 bg-amber-900/15' : 'border-slate-700/60 bg-slate-800/30'
  const text = elevated ? 'text-amber-400' : 'text-slate-300'
  const hist = risk.history || []

  return (
    <div className={`card border ${ring} flex flex-col gap-2`}>
      <div className="flex items-center justify-between gap-3 flex-wrap">
        <div className="flex items-baseline gap-3 flex-wrap">
          <span className={`text-xl font-bold tracking-tight ${text}`}>
            <Term k="market_risk">Market regime</Term>: {elevated ? 'VOLATILE' : 'CALM'}
          </span>
          <span className="text-sm text-gray-400 font-mono">
            <span className="whitespace-nowrap">20-day volatility {risk.volatility_20d_pct}%</span>
            {' · '}
            <span className="whitespace-nowrap">typical {risk.typical_volatility_pct}%</span>
          </span>
        </div>
        <span className="text-[11px] text-gray-500 uppercase tracking-wide">
          Nifty 50 · as of {risk.as_of} · {risk.days_in_state} day{risk.days_in_state === 1 ? '' : 's'} in this state
        </span>
      </div>
      <p className="text-xs text-gray-300 leading-relaxed">{risk.meaning}</p>
      {hist.length > 0 && (
        <div className="flex items-end gap-px h-6" aria-label="Market regime over the last 90 trading days">
          {hist.map(h => (
            <span key={h.date} title={`${h.date}: ${h.state === 'Elevated' ? 'Volatile' : 'Calm'}, ${h.volatility_20d_pct}%`}
                  className={`flex-1 rounded-sm ${h.state === 'Elevated' ? 'bg-amber-500/70 h-6' : 'bg-slate-600/60 h-3'}`} />
          ))}
        </div>
      )}
      <p className="text-[11px] text-gray-600 leading-relaxed">
        Last 90 trading days, oldest on the left. Volatile means the last 20 days' volatility is above its
        one-year typical level. Tested on the Nifty and confirmed on Nifty Bank, S&amp;P 500, FTSE 100 and
        Nikkei 225: volatile spells have tended to stay volatile over the next month. Two regime models were
        tested and are not shown: a Bull / Bear label followed single days, and a Markov-switching model
        called high risk almost only in the 2020 crash. It does not forecast direction, and is not a reason
        on its own to buy or sell anything.
      </p>
    </div>
  )
}

/**
 * NiftyLevel — the benchmark's own state, next to its constituents.
 *
 * Showing four individual holdings without the index they belong to leaves the
 * reader to infer the market's direction from a sample of four.
 */
function NiftyLevel() {
  const { data } = useQuery({
    queryKey: ['benchmarkToday'],
    queryFn: () => getBenchmark(5),
    staleTime: 10 * 60 * 1000,
    retry: false,
  })
  if (!data || data.return_pct == null) return null
  const up = data.return_pct >= 0
  // The endpoint reports how many trading days it actually covered; labelling
  // it with the number requested showed "5d" over a ten-day window.
  return (
    <span className="text-xs text-gray-400" title={`${data.from} to ${data.to}`}>
      Nifty 50 ({data.days ?? 5} trading days){' '}
      <span className={`font-mono font-semibold ${up ? 'text-green-400' : 'text-red-400'}`}>
        {up ? '+' : ''}{data.return_pct}%
      </span>
    </span>
  )
}

export default function Dashboard() {
  const { data: mcx,    isLoading: mcxLoading,    isError: mcxError    } = useQuery({ queryKey: ['mcx'],     queryFn: getMCX,        refetchInterval: 120000 })
  const { data: risk,   isLoading: riskLoading,   isError: riskError   } = useQuery({ queryKey: ['marketRisk'], queryFn: getMarketRisk, staleTime: 300000 })
  const { data: news,   isLoading: newsLoading,   isError: newsError   } = useQuery({ queryKey: ['mktNews'], queryFn: getMarketNews, staleTime: 60000 })

  return (
    <div className="p-4 sm:p-6 space-y-6">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold">Market Dashboard</h1>
          <p className="text-gray-400 text-sm mt-0.5">
            {new Date().toLocaleDateString('en-IN', { weekday:'long', year:'numeric', month:'long', day:'numeric' })}
          </p>
          <NotAdvice className="mt-1" />
        </div>
        {risk?.state && !riskLoading && (
          <div className="text-right">
            <p className="text-xs text-gray-500 mb-1">Market regime</p>
            <span className={`inline-block px-2.5 py-1 rounded-full border text-sm font-semibold ${
              risk.state === 'Elevated' ? 'border-amber-700 text-amber-400 bg-amber-900/20'
                                        : 'border-slate-600 text-slate-300 bg-slate-800/40'}`}>
              {risk.state === 'Elevated' ? 'Volatile' : 'Calm'}
            </span>
          </div>
        )}
      </div>

      {/* The dashboard answers three questions in order: what is the market
          doing, what should I look at, and does the model actually work.
          Everything else is context and sits below the fold, because a page
          that shows nine things equally urgently shows nothing. */}

      {/* Market context and the user's own portfolios lead, as requested — the
          two things someone checks first on arriving. The model's own three
          questions follow directly underneath. */}
      <div>
        <div className="flex items-baseline justify-between gap-3 mb-3 flex-wrap">
          <h2 className="text-sm font-semibold text-gray-400 uppercase tracking-wider">Nifty 50 and top holdings</h2>
          <NiftyLevel />
        </div>
        <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-3">
          <NiftyIndexCard />
          {NIFTY_STOCKS.map(t => <PriceTag key={t} ticker={t} />)}
        </div>
      </div>

      {/* Commodities and news sit directly under the market row: asked for on
          the dashboard itself, not behind a "market context" toggle. */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        <div className={`card col-span-1 ${mcxLoading ? HOLD.commod : ''}`}>
          <div className="flex items-center justify-between mb-4">
            <h2 className="font-semibold">Commodities</h2>
            <Link to="/markets" className="text-xs text-green-400 hover:text-green-300">View all →</Link>
          </div>
          {/* The server leaves out any commodity whose quote failed, so a bad
              day at the data source arrives as an empty list, which drew the
              exchange rate over nothing (27 Nov 2026). */}
          {mcxLoading ? <Spinner size="sm" /> : mcxError ? (
            <p className="text-xs text-red-400 py-4 text-center">Could not load commodity data.</p>
          ) : !mcx?.commodities?.length ? (
            <p className="text-xs text-gray-500 py-4 text-center">Commodity prices aren't available right now.</p>
          ) : (
            <>
              {mcx?.usd_inr_rate != null ? (
                <p className="text-xs text-gray-500 mb-3">
                  USD/INR: <span className="text-gray-300 font-mono">{mcx.usd_inr_rate}</span>
                </p>
              ) : (
                <p className="text-xs text-amber-400 mb-3">
                  Couldn&apos;t fetch the USD/INR rate, so prices are in dollars.
                </p>
              )}
              {mcx?.commodities?.map(c => <CommodityRow key={c.key} c={c} />)}
            </>
          )}
        </div>

        <div className={`card lg:col-span-2 ${newsLoading ? HOLD.news : ''}`}>
          <div className="flex items-center justify-between mb-4">
            <h2 className="font-semibold">Market News</h2>
            <Link to="/markets" className="text-xs text-green-400 hover:text-green-300">View all →</Link>
          </div>
          {newsLoading ? <Spinner size="sm" /> : newsError ? (
            <p className="text-xs text-red-400 py-4 text-center">Could not load news.</p>
          ) : !news?.articles?.length ? (
            <p className="text-xs text-gray-500 py-4 text-center">No market news to show right now.</p>
          ) : (
            <div className="space-y-1">
              {news?.articles?.slice(0, 6).map((a, i) => <NewsCard key={i} article={a} />)}
            </div>
          )}
        </div>
      </div>

      <ErrorBoundary name="section"><Leaderboard n={5} /></ErrorBoundary>

      {/* 1. What is the market doing? */}
      <MarketRiskBanner risk={risk} loading={riskLoading} error={riskError} />

      {/* 2. What should I look at? */}
      <ErrorBoundary name="section"><CapTierPicks n={10} /></ErrorBoundary>

      {/* 3. Does the model actually work? Directly under the picks on purpose:
          a signal and its measured track record belong on the same screen. */}
      <ErrorBoundary name="section"><TrackRecord /></ErrorBoundary>

      {/* Asked once, then never again — see the component. */}
      <EmailOptIn />

    </div>
  )
}
