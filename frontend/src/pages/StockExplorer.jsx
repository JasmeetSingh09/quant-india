import { useState, useEffect } from 'react'
import { useSearchParams } from 'react-router-dom'
import { useQuery, useMutation } from '@tanstack/react-query'
import ErrorBoundary from '../components/ErrorBoundary'
import AlphaVsFit from '../components/AlphaVsFit'
import FactorChange from '../components/FactorChange'
import ScenarioValuation from '../components/ScenarioValuation'
import {
  getPrice, getMetrics, getAlphaScore, getSentiment, getStockNews,
  searchStocks, explainAlpha, getIntraday, getVolForecast,
  runScreener, getScreenerSectors, getScreenerStatus,
} from '../api'
import Spinner from '../components/Spinner'
import { LoadError, LoadEmpty, StaleNote } from '../components/LoadState'
import { SignalEvidenceNote } from '../components/Evidence'
import SignalHistory from '../components/SignalHistory'
import WhySignal from '../components/WhySignal'
import NotAdvice from '../components/NotAdvice'
import SixFactor from '../components/SixFactor'
import FactorInputs from '../components/FactorInputs'
import EvidencePanel from '../components/EvidencePanel'
import SignalTrackRecord from '../components/SignalTrackRecord'
import StockContext from '../components/StockContext'
import StatCard from '../components/StatCard'
import StockAnalysis from '../components/StockAnalysis'
import { DateRange } from '../components/Dates'
import { Search, TrendingUp, TrendingDown, ArrowLeft, ExternalLink, Filter, LayoutList, LayoutGrid } from 'lucide-react'
import { InfoTip } from '../components/Term'
import { isRefused } from '../factorRefusal'
import { signalLabel, SIGNAL_TITLE, rankBadgeClass, scoreTextClass } from '../signalLabel'
import { LineChart, Line, ResponsiveContainer, Tooltip, XAxis, YAxis, CartesianGrid } from 'recharts'

// ─── helpers ──────────────────────────────────────────────────────────────────
const fmtCap = v => v == null ? 'Not available'
  : v >= 1e12 ? `₹${(v / 1e12).toFixed(2)}L Cr`
  : v >= 1e7  ? `₹${(v / 1e7).toFixed(1)} Cr`
  : `₹${v.toLocaleString('en-IN')}`
const num = (v, d = 1) => {
  if (v == null) return '—'
  const n = Number(v)
  return isNaN(n) ? 'Not available' : n.toFixed(d)
}
const pct = (v, d = 1) => v == null ? 'Not available' : `${(v * 100).toFixed(d)}%`

// ─── SearchBar ────────────────────────────────────────────────────────────────
function SearchBar({ onSelect, placeholder }) {
  const [q, setQ] = useState('')
  const { data, isFetching, isError } = useQuery({
    queryKey: ['search', q],
    queryFn: () => searchStocks(q),
    enabled: q.length > 1,
    staleTime: 10000,
  })
  // No match and a failed search both used to show nothing at all, so typing
  // looked like it did nothing (27 Nov 2026). Only when nothing is listed,
  // though: React Query keeps the last results when a background refetch
  // fails, and the message then sat on top of matches that still work.
  const listed = q.length > 1 && data?.results?.length > 0
  const noResults = q.length > 1 && !isFetching && !listed && (isError || data?.results?.length === 0)
  return (
    <div className="relative">
      <div className="relative">
        <Search size={15} className="absolute left-3 top-1/2 -translate-y-1/2 text-gray-500" />
        <input
          className="input pl-9"
          placeholder={placeholder || 'Search any NSE stock — e.g. HDFC Bank, Reliance, TCS...'}
          value={q}
          onChange={e => setQ(e.target.value)}
        />
      </div>
      {listed && (
        <div className="absolute top-full mt-1 w-full bg-gray-800 border border-gray-700 rounded-lg shadow-xl z-50 overflow-hidden">
          {data.results.slice(0, 8).map(r => (
            <button
              key={r.ticker || r.symbol}
              onClick={() => { onSelect(r.yf_ticker || `${r.symbol}.NS`); setQ('') }}
              className="w-full flex items-center gap-3 px-4 py-2.5 hover:bg-gray-700 text-left transition-colors"
            >
              <span className="font-mono text-green-400 text-sm w-28 shrink-0">{r.symbol || r.ticker}</span>
              <span className="text-sm text-gray-300 truncate">{r.company_name}</span>
              <span className="ml-auto text-xs text-gray-500">{r.exchange}</span>
            </button>
          ))}
        </div>
      )}
      {noResults && (
        <div role="status" className="absolute top-full mt-1 w-full bg-gray-800 border border-gray-700 rounded-lg shadow-xl z-50 px-4 py-2.5 text-sm text-gray-400">
          {isError ? "Search isn't working right now. Try again in a minute." : 'No NSE stocks match that search.'}
        </div>
      )}
    </div>
  )
}

// ─── SentimentBar ─────────────────────────────────────────────────────────────
/**
 * CompanyBrief — lead with the first two sentences of Yahoo's business summary,
 * with the rest one click away.
 *
 * The backend used to hard-truncate this to 300 characters, which cut Reliance
 * mid-word. We now receive the full ~1,800 chars, but a wall of text above the
 * price is worse than useless — so summarise by sentence boundary (never
 * mid-word) and keep the full text available rather than discarding it.
 */
function CompanyBrief({ text }) {
  const [open, setOpen] = useState(false)
  const clean = (text || '').trim()
  // First two sentences, respecting abbreviations like "Ltd." poorly is fine
  // here — worst case the brief is a little longer than two sentences.
  const m = clean.match(/^(.*?[.!?])\s+(.*?[.!?])(\s|$)/)
  const brief = m ? `${m[1]} ${m[2]}` : clean.slice(0, 240)
  const truncated = brief.length < clean.length

  return (
    <div className="mt-3 max-w-3xl">
      <p className="text-sm text-gray-400 leading-relaxed">
        {open || !truncated ? clean : brief}
      </p>
      {truncated && (
        <button
          onClick={() => setOpen(o => !o)}
          className="mt-1 text-xs text-green-400 hover:text-green-300 transition-colors"
        >
          {open ? 'Show less' : 'Read full profile'}
        </button>
      )}
    </div>
  )
}

/**
 * Chart ranges. Intervals are chosen to respect Yahoo's limits — 1m only goes
 * back ~7 days and 5m/15m ~60 days, so the longer ranges step down to hourly,
 * daily and weekly bars rather than silently returning an empty frame.
 */
const CHART_RANGES = [
  { key: '1D', label: '1D', interval: '5m',  period: '1d'  },
  { key: '5D', label: '5D', interval: '15m', period: '5d'  },
  { key: '1M', label: '1M', interval: '1h',  period: '1mo' },
  { key: '3M', label: '3M', interval: '1d',  period: '3mo' },
  { key: '6M', label: '6M', interval: '1d',  period: '6mo' },
  { key: '1Y', label: '1Y', interval: '1d',  period: '1y'  },
  { key: '2Y', label: '2Y', interval: '1wk', period: '2y'  },
  { key: '5Y', label: '5Y', interval: '1wk', period: '5y'  },
]

function SentimentBar({ label, pct: value, color }) {
  return (
    <div>
      <div className="flex justify-between text-xs mb-1">
        <span className="text-gray-400">{label}</span>
        <span style={{ color }}>{value?.toFixed(1)}%</span>
      </div>
      <div className="h-1.5 bg-gray-800 rounded-full">
        <div className="h-full rounded-full" style={{ width: `${value}%`, backgroundColor: color }} />
      </div>
    </div>
  )
}

// ─── 52-week range bar ────────────────────────────────────────────────────────
// A plain track and a marker (18 Nov 2026). The red-to-green fill read as a
// verdict on where the price sits; the range is a fact, not a signal.
function WeekRange({ low, high, current }) {
  if (!low || !high || !current) return null
  const pct = Math.min(100, Math.max(0, ((current - low) / (high - low)) * 100))
  return (
    <div>
      <div className="flex justify-between text-xs text-gray-400 mb-2">
        <span>52W Low <span className="text-gray-200 font-mono">₹{num(low, 0)}</span></span>
        <span>52W High <span className="text-gray-200 font-mono">₹{num(high, 0)}</span></span>
      </div>
      <div className="h-1.5 bg-gray-800 rounded-full relative">
        <div
          className="absolute top-1/2 -translate-y-1/2 w-3 h-3 rounded-full bg-white border-2 border-gray-900 shadow"
          style={{ left: `calc(${pct}% - 6px)` }}
        />
      </div>
      <p className="text-xs text-gray-400 mt-2">
        Current at <span className="text-gray-200 font-mono">{pct.toFixed(0)}%</span> of 52-week range
      </p>
    </div>
  )
}

/**
 * ModelReading — the one score on the page, beside the price (18 Nov 2026).
 * It was the second of three scores (−4.73 here, a red "−5 / 100" in Why this
 * signal, −1.5 in the five-factor view), in the middle of a column of
 * fundamentals. Same data, same words, same evidence line: it now leads, and
 * the five-factor view below is the labelled research view.
 */
function ModelReading({ alpha, ticker, explain }) {
  const score = alpha.alpha_score
  const clamped = Math.max(-100, Math.min(100, score ?? 0))
  const pos = ((clamped + 100) / 200) * 100
  return (
    <div className="card flex-1 flex flex-col gap-5">
      <div className="flex items-start justify-between gap-3">
        <h2 className="font-semibold text-base text-white">
          Alpha Score<InfoTip k="alpha_score" />
        </h2>
        {alpha.signal && (
          <span className={rankBadgeClass(alpha.signal)} title={SIGNAL_TITLE}>{signalLabel(alpha.signal)}</span>
        )}
      </div>

      {/* Score beside its factors on a tablet; above them, on one line with
          its scale, beside the price (1024+), so the reading is about as tall
          as the price card and chart next to it. */}
      <div className="grid gap-6 sm:grid-cols-[minmax(0,11rem)_minmax(0,1fr)] lg:grid-cols-1">
        <div className="lg:flex lg:items-end lg:gap-8">
          <p className={`font-mono font-medium text-[30px] leading-none tabular-nums ${scoreTextClass(score)}`}>
            {score > 0 ? '+' : ''}{score}
          </p>
          <div className="mt-4 lg:mt-0 lg:flex-1">
            <div className="h-1.5 bg-gray-800 rounded-full relative">
              <span className="absolute inset-y-0 left-1/2 w-px bg-gray-600" />
              <span className="absolute top-1/2 -translate-y-1/2 w-1 h-3 rounded-sm bg-gray-200"
                    style={{ left: `calc(${pos}% - 2px)` }} />
            </div>
            <div className="flex justify-between mt-2 text-xs text-gray-400">
              <span>−100 Lower</span>
              <span>Higher +100</span>
            </div>
          </div>
        </div>

        <div className="space-y-3 min-w-0">
          {Object.entries(alpha.contributions || {}).map(([factor, contrib]) => isRefused(alpha.factors?.[factor]) ? (
            // Not measured is not zero: say so, and why, instead of "0.0 pts".
            <div key={factor}>
              <div className="flex justify-between gap-3 text-sm mb-1">
                <span className="text-gray-200 capitalize">{factor}<InfoTip k={factor} /></span>
                <span className="text-xs text-gray-400">not measured</span>
              </div>
              <div className="h-1.5 bg-gray-800/50 rounded-full" />
              <p className="text-xs text-gray-400 mt-1">
                {alpha.factors[factor].reason}. Adds nothing to the score.
              </p>
            </div>
          ) : (
            <div key={factor}>
              <div className="flex items-baseline justify-between gap-3 mb-1.5">
                <span className="min-w-0 text-sm">
                  <span className="text-gray-200 capitalize">{factor}</span><InfoTip k={factor} />
                  <span className="ml-2 text-xs text-gray-400">{alpha.factors?.[factor]?.interpretation}</span>
                </span>
                <span className={`shrink-0 font-mono text-sm tabular-nums ${scoreTextClass(contrib)}`}>
                  {contrib > 0 ? '+' : ''}{contrib?.toFixed(1)} pts
                </span>
              </div>
              {/* From the middle: right in sky for a positive contribution,
                  left in slate for a negative one (signalLabel.js colours). */}
              <div className="h-1.5 bg-gray-800 rounded-full relative overflow-hidden">
                <span className={`bar-grow absolute inset-y-0 rounded-full ${contrib >= 0 ? 'left-1/2 bg-sky-400 origin-left' : 'right-1/2 bg-slate-500 origin-right'}`}
                      style={{ width: `${Math.min(50, Math.abs(contrib))}%` }} />
              </div>
              {/* Momentum skips the latest month by design. Without saying so, a stock
                  that just fell (SBIN, Oct 2026) looks wrongly ranked. */}
              {factor === 'momentum' && alpha.factors?.momentum?.skipped_month_return_pct != null && (
                <SkippedMonth m={alpha.factors.momentum} />
              )}
            </div>
          ))}
        </div>
      </div>

      {/* How this label has actually done. A signal shown without
          its record invites the reader to supply one, and the one
          they supply is always better than the truth. */}
      <ErrorBoundary name="signal track record">
        <SignalTrackRecord signal={alpha.signal} />
      </ErrorBoundary>

      {/* What is known about whether the score predicts anything, in the
          same eyeline as the score. */}
      <SignalEvidenceNote />

      <div className="mt-auto flex items-center justify-between gap-3 pt-3 border-t border-gray-800">
        <p className="text-xs text-gray-400">
          Data coverage: <span className="font-mono text-gray-200">{(alpha.confidence * 100)?.toFixed(0)}%</span>
        </p>
        <button
          onClick={() => explain.mutate(ticker)}
          disabled={explain.isPending}
          className="btn-ghost text-sm"
        >
          {explain.isPending ? 'Analysing (30-60s)…' : 'Why this signal?'}
        </button>
      </div>
    </div>
  )
}

// ─── Balance Sheet card ───────────────────────────────────────────────────────
function BalanceItem({ label, value, highlight }) {
  return (
    <div className="flex flex-col gap-0.5">
      <p className="text-[11px] text-gray-500">{label}</p>
      <p className={`text-sm font-mono font-semibold ${highlight || 'text-gray-200'}`}>{value ?? 'Not available'}</p>
    </div>
  )
}

// ─── Stock Box Card (grid view) ───────────────────────────────────────────────
function StockBoxCard({ r, onSelect }) {
  const up = (r.change_pct ?? 0) >= 0
  const roePct = r.roe != null ? (r.roe * 100).toFixed(1) : null
  const marginPct = r.profit_margin != null ? (r.profit_margin * 100).toFixed(1) : null

  // sector → short colour pill
  const sectorColor = {
    'Financial Services': 'bg-blue-950/60 text-blue-300 border-blue-800/40',
    'Technology':         'bg-slate-800/70 text-slate-300 border-slate-600/40',
    'Energy':             'bg-orange-950/60 text-orange-300 border-orange-800/40',
    'Healthcare':         'bg-pink-950/60 text-pink-300 border-pink-800/40',
    'Consumer Cyclical':  'bg-yellow-950/60 text-yellow-300 border-yellow-800/40',
    'Consumer Defensive': 'bg-teal-950/60 text-teal-300 border-teal-800/40',
    'Industrials':        'bg-gray-800/80 text-gray-300 border-gray-600/40',
    'Basic Materials':    'bg-lime-950/60 text-lime-300 border-lime-800/40',
    'Utilities':          'bg-cyan-950/60 text-cyan-300 border-cyan-800/40',
    'Real Estate':        'bg-rose-950/60 text-rose-300 border-rose-800/40',
    'Communication Services': 'bg-stone-800/70 text-stone-300 border-stone-600/40',
  }
  const pill = sectorColor[r.sector] || 'bg-gray-800/60 text-gray-400 border-gray-700/40'

  return (
    <button
      onClick={() => onSelect(r.ticker)}
      className="group text-left w-full rounded-xl border border-gray-800 bg-gray-900/50
                 hover:border-green-700/60 hover:bg-gray-900/80 transition-all duration-150
                 p-4 flex flex-col gap-3 focus:outline-none focus:ring-1 focus:ring-green-600"
    >
      {/* Top row: ticker + price */}
      <div className="flex items-start justify-between">
        <div>
          <p className="font-mono font-bold text-base text-green-400 group-hover:text-green-300 transition-colors leading-none">
            {r.ticker.replace('.NS', '')}
          </p>
          <p className="text-xs text-gray-500 mt-1 leading-snug line-clamp-1">{r.company_name}</p>
        </div>
        <div className="text-right shrink-0 ml-2">
          <p className="font-mono font-bold text-sm text-gray-100">
            {r.price ? `₹${num(r.price, 0)}` : 'Not available'}
          </p>
          {r.change_pct != null && (
            <p className={`text-xs font-medium mt-0.5 flex items-center justify-end gap-0.5 ${up ? 'text-green-400' : 'text-red-400'}`}>
              {up ? <TrendingUp size={10} /> : <TrendingDown size={10} />}
              {up ? '+' : ''}{r.change_pct.toFixed(2)}%
            </p>
          )}
        </div>
      </div>

      {/* Sector pill */}
      {r.sector && (
        <span className={`self-start text-[10px] font-medium px-2 py-0.5 rounded-full border ${pill}`}>
          {r.sector.replace(/_/g, ' ')}
        </span>
      )}

      {/* Key metrics grid */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2 text-center">
        <div className="rounded-lg bg-gray-800/50 px-2 py-1.5">
          <p className="text-[10px] text-gray-500 mb-0.5">Mkt Cap</p>
          <p className="text-xs font-mono font-semibold text-gray-200">{fmtCap(r.market_cap)}</p>
        </div>
        <div className="rounded-lg bg-gray-800/50 px-2 py-1.5">
          <p className="text-[10px] text-gray-500 mb-0.5">P/E</p>
          <p className="text-xs font-mono font-semibold text-gray-200">{num(r.pe_ratio)}</p>
        </div>
        <div className="rounded-lg bg-gray-800/50 px-2 py-1.5">
          <p className="text-[10px] text-gray-500 mb-0.5">ROE %</p>
          <p className={`text-xs font-mono font-semibold ${roePct != null ? (Number(roePct) >= 15 ? 'text-green-400' : 'text-gray-200') : 'text-gray-500'}`}>
            {roePct != null ? `${roePct}%` : 'Not available'}
          </p>
        </div>
        <div className="rounded-lg bg-gray-800/50 px-2 py-1.5">
          <p className="text-[10px] text-gray-500 mb-0.5">Margin</p>
          <p className="text-xs font-mono font-semibold text-gray-200">
            {marginPct != null ? `${marginPct}%` : 'Not available'}
          </p>
        </div>
        <div className="rounded-lg bg-gray-800/50 px-2 py-1.5">
          <p className="text-[10px] text-gray-500 mb-0.5">Rev Gr</p>
          <p className={`text-xs font-mono font-semibold ${r.revenue_growth != null ? (r.revenue_growth >= 0 ? 'text-green-400' : 'text-red-400') : 'text-gray-500'}`}>
            {r.revenue_growth != null ? `${(r.revenue_growth * 100).toFixed(1)}%` : 'Not available'}
          </p>
        </div>
        <div className="rounded-lg bg-gray-800/50 px-2 py-1.5">
          <p className="text-[10px] text-gray-500 mb-0.5">Div %</p>
          <p className="text-xs font-mono font-semibold text-gray-200">{num(r.dividend_yield, 2)}</p>
        </div>
      </div>
    </button>
  )
}

// ═════════════════════════════════════════════════════════════════════════════
// STOCKS LIST (screener with list / box toggle)
// ═════════════════════════════════════════════════════════════════════════════
function StocksList({ onSelect }) {
  const [f, setF]         = useState({ pe_max: '', roe_min: '', market_cap_min: '', sector: '' })
  const [sortBy, setSortBy]   = useState('market_cap')
  const [viewMode, setViewMode] = useState('list')   // 'list' | 'box'
  const set = (k, v) => setF(p => ({ ...p, [k]: v }))

  const { data: sectors } = useQuery({ queryKey: ['scrSectors'], queryFn: getScreenerSectors })
  const { data: status }  = useQuery({ queryKey: ['scrStatus'],  queryFn: getScreenerStatus })
  const scr = useMutation({ mutationFn: runScreener })

  const run = (overrideSortBy) => {
    const sb = overrideSortBy ?? sortBy
    const filters = {}
    if (f.pe_max)         filters.pe_max = Number(f.pe_max)
    if (f.roe_min)        filters.roe_min = Number(f.roe_min)
    if (f.market_cap_min) filters.market_cap_min = Number(f.market_cap_min) * 1e7
    if (f.sector)         filters.sector = f.sector
    scr.mutate({ filters, sort_by: sb, descending: true, limit: 50 })
  }

  useEffect(() => { run() }, [])  // eslint-disable-line react-hooks/exhaustive-deps

  const rows = scr.data?.results || []

  return (
    <div className="p-4 sm:p-6 space-y-5">

      {/* Header */}
      <div className="flex items-start justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold">Stocks</h1>
          <p className="text-gray-400 text-sm mt-0.5">
            NSE universe — filter by fundamentals, click any stock to open full analysis.
            {status && <span className="text-gray-600"> · {status.cached_stocks} cached</span>}
          </p>
        </div>
        {/* View toggle */}
        <div className="flex items-center gap-1 shrink-0 bg-gray-800/70 rounded-lg p-1 border border-gray-700/60">
          <button
            onClick={() => setViewMode('list')}
            title="List view"
            className={`flex items-center gap-1.5 px-3 py-1.5 rounded-md text-xs font-medium transition-all ${
              viewMode === 'list'
                ? 'bg-gray-700 text-gray-100 shadow-sm'
                : 'text-gray-500 hover:text-gray-300'
            }`}
          >
            <LayoutList size={14} /> List
          </button>
          <button
            onClick={() => setViewMode('box')}
            title="Box view"
            className={`flex items-center gap-1.5 px-3 py-1.5 rounded-md text-xs font-medium transition-all ${
              viewMode === 'box'
                ? 'bg-gray-700 text-gray-100 shadow-sm'
                : 'text-gray-500 hover:text-gray-300'
            }`}
          >
            <LayoutGrid size={14} /> Boxes
          </button>
        </div>
      </div>

      {/* Search */}
      <SearchBar
        onSelect={onSelect}
        placeholder="Jump directly to any stock — e.g. Reliance, HDFC Bank, TCS..."
      />

      {/* Filters */}
      <div className="card grid grid-cols-1 sm:grid-cols-2 md:grid-cols-5 gap-3 items-end">
        <div>
          <label className="label">Max P/E</label>
          <input className="input" type="number" placeholder="e.g. 25" value={f.pe_max}
            onChange={e => set('pe_max', e.target.value)} />
        </div>
        <div>
          <label className="label">Min ROE %</label>
          <input className="input" type="number" placeholder="e.g. 15" value={f.roe_min}
            onChange={e => set('roe_min', e.target.value)} />
        </div>
        <div>
          <label className="label">Min Mkt Cap (₹ Cr)</label>
          <input className="input" type="number" placeholder="e.g. 50000" value={f.market_cap_min}
            onChange={e => set('market_cap_min', e.target.value)} />
        </div>
        <div>
          <label className="label">Sector</label>
          <select className="input" value={f.sector} onChange={e => set('sector', e.target.value)}>
            <option value="">All sectors</option>
            {(sectors?.sectors || []).map(s => (
              <option key={s} value={s}>{s.replace(/_/g, ' ')}</option>
            ))}
          </select>
        </div>
        <button className="btn-primary h-[42px]" onClick={run} disabled={scr.isPending}>
          {scr.isPending ? 'Screening…' : 'Run Screen'}
        </button>
      </div>

      {/* Sort row + result count */}
      <div className="flex items-center justify-between gap-3 flex-wrap">
        <div className="flex items-center gap-2 text-xs text-gray-400">
          <Filter size={12} className="text-gray-600 shrink-0" /> Sort by:
          {[['market_cap','Market Cap'],['pe_ratio','P/E'],['roe','ROE'],['revenue_growth','Rev Growth'],['dividend_yield','Div Yield']].map(([v, l]) => (
            <button key={v} onClick={() => { setSortBy(v); run(v) }}
              className={`px-2.5 py-1 rounded-md transition-colors ${sortBy === v ? 'bg-green-700 text-white' : 'bg-gray-800 hover:bg-gray-700 text-gray-300'}`}>
              {l}
            </button>
          ))}
        </div>
        {rows.length > 0 && (
          <p className="text-xs text-gray-600 shrink-0">{scr.data?.count} matches</p>
        )}
      </div>

      {/* Results. Idle counts as loading: the first screen runs from an effect,
          after the first paint, which otherwise showed "No stocks match these
          filters" for a frame before any search had run. */}
      {scr.isPending || scr.isIdle ? (
        <div className="card py-12"><Spinner /></div>
      ) : scr.isError ? (
        <div className="card">
          <p className="text-red-400 text-sm">{String(scr.error)}</p>
        </div>
      ) : viewMode === 'list' ? (
        /* ── LIST VIEW ── */
        <div className="card overflow-x-auto">
          <div className="table-wrap">
            <table className="w-full min-w-[34rem] text-sm">
            <thead>
              <tr className="text-gray-500 text-xs border-b border-gray-800">
                <th className="text-left py-2.5 pr-4">Stock</th>
                <th className="text-left">Sector</th>
                <th className="text-right">Price</th>
                <th className="text-right">Mkt Cap</th>
                <th className="text-right">P/E</th>
                <th className="text-right">ROE %</th>
                <th className="text-right">Margin %</th>
                <th className="text-right">Rev Gr %</th>
                <th className="text-right">Div %</th>
              </tr>
            </thead>
            <tbody>
              {rows.map(r => (
                <tr
                  key={r.ticker}
                  onClick={() => onSelect(r.ticker)}
                  className="border-b border-gray-800 last:border-0 hover:bg-gray-800/50 cursor-pointer transition-colors group"
                >
                  <td className="py-2.5 pr-4">
                    <span className="font-mono text-green-400 group-hover:text-green-300 font-medium">
                      {r.ticker.replace('.NS', '')}
                    </span>
                    <span className="text-gray-500 text-xs block">{r.company_name}</span>
                  </td>
                  <td className="text-gray-400 text-xs">{r.sector?.replace(/_/g, ' ')}</td>
                  <td className="text-right font-mono">{r.price ? `₹${num(r.price, 0)}` : 'Not available'}</td>
                  <td className="text-right font-mono text-gray-300">{fmtCap(r.market_cap)}</td>
                  <td className="text-right font-mono">{num(r.pe_ratio)}</td>
                  <td className="text-right font-mono text-green-400">{num(r.roe)}</td>
                  <td className="text-right font-mono">{num(r.profit_margin)}</td>
                  <td className="text-right font-mono">{num(r.revenue_growth)}</td>
                  <td className="text-right font-mono">{num(r.dividend_yield, 2)}</td>
                </tr>
              ))}
              {rows.length === 0 && (
                <tr>
                  <td colSpan="9" className="text-center text-gray-500 py-10">
                    No stocks match these filters.
                  </td>
                </tr>
              )}
            </tbody>
            </table>
          </div>
        </div>
      ) : (
        /* ── BOX VIEW ── */
        rows.length === 0 ? (
          <div className="card text-center py-10 text-gray-500 text-sm">
            No stocks match these filters.
          </div>
        ) : (
          <div className="grid grid-cols-1 sm:grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 xl:grid-cols-5 gap-3">
            {rows.map(r => (
              <StockBoxCard key={r.ticker} r={r} onSelect={onSelect} />
            ))}
          </div>
        )
      )}
    </div>
  )
}

// ═════════════════════════════════════════════════════════════════════════════
// DETAIL VIEW
// ═════════════════════════════════════════════════════════════════════════════
/**
 * SkippedMonth — what the momentum score measured, and the recent month it leaves out.
 *
 * Momentum is the 12-1 return: twelve months ago to one month ago. The latest month is
 * skipped by design (it tends to reverse, and this is the design that passed the
 * 2011-2026 test), so a stock can rank high on momentum just after falling.
 */
function SkippedMonth({ m }) {
  const sk = m.skipped_month_return_pct
  const signed = v => `${v >= 0 ? '+' : ''}${Number(v).toFixed(1)}%`
  return (
    <p className="text-xs text-gray-500 mt-1 leading-relaxed">
      Measured <DateRange from={m.window_from} to={m.window_to} />: {signed(m.mom_12_1_pct)}.{' '}
      <span className={sk < 0 ? 'text-amber-300/90' : 'text-gray-400'}>
        The latest month (<DateRange from={m.window_to} to={m.latest_close_date} />, {signed(sk)}) is not counted
      </span>{' '}
      by design: the most recent month tends to reverse, and this is the version that passed the
      2011–2026 test. It enters the score as the window moves forward.
    </p>
  )
}

function StockDetail({ ticker, onBack }) {
  const explain = useMutation({ mutationFn: explainAlpha })

  // Each query's failure is read as well as its loading flag (27 Nov 2026).
  // Reading only the flag meant a failed price fetch blanked everything below
  // the title, and the score, sentiment, headlines and chart each vanished
  // without a word when theirs failed.
  const priceQ   = useQuery({ queryKey: ['price',   ticker], queryFn: () => getPrice(ticker),      enabled: !!ticker, refetchInterval: (q) => (q.state.data?.feed_active ? 30000 : false) })
  const metricsQ = useQuery({ queryKey: ['metrics', ticker], queryFn: () => getMetrics(ticker),    enabled: !!ticker, staleTime: 300000 })
  const alphaQ   = useQuery({ queryKey: ['alpha',   ticker], queryFn: () => getAlphaScore(ticker), enabled: !!ticker, staleTime: 120000 })
  const sentQ    = useQuery({ queryKey: ['sent',    ticker], queryFn: () => getSentiment(ticker),  enabled: !!ticker, staleTime: 120000 })
  const newsQ    = useQuery({ queryKey: ['news',    ticker], queryFn: () => getStockNews(ticker),  enabled: !!ticker, staleTime: 60000 })
  const { data: price,   isLoading: priceLoading }   = priceQ
  const { data: metrics, isLoading: metricsLoading } = metricsQ
  const { data: alpha,   isLoading: alphaLoading }   = alphaQ
  const { data: sent,    isLoading: sentLoading }    = sentQ
  const { data: newsD,   isLoading: newsLoading }    = newsQ
  const [range, setRange] = useState('1D')
  const { interval, period } = CHART_RANGES.find(r => r.key === range) || CHART_RANGES[0]
  const intradayQ = useQuery({
    queryKey: ['intraday', ticker, range],
    queryFn: () => getIntraday(ticker, interval, period),
    enabled: !!ticker,
    // Only the intraday ranges move during the session; polling a 1-year daily
    // chart every 30s just burns Yahoo quota for a bar that changes once a day.
    refetchInterval: q =>
      (q.state.data && price?.feed_active && ['1D', '5D'].includes(range)) ? 30000 : false,
  })
  const intraday   = intradayQ.data
  const hasCandles = intraday?.candles?.length > 0
  const { data: vol } = useQuery({
    queryKey: ['vol', ticker],
    queryFn: () => getVolForecast(ticker),
    enabled: !!ticker,
    staleTime: 300000,
  })

  const pos = (price?.change_pct ?? 0) >= 0
  const m   = metrics?.metrics || {}
  const h   = metrics?.health  || {}
  const s   = sent?.summary    || {}

  // A bank has no cost of goods sold and no working-capital cycle, so gross
  // margin and the current ratio are not missing from its page — they do not
  // exist for it. The server decides which, and why; this only renders it.
  const appl     = metrics?.applicability || {}
  const naReason = appl.not_applicable || {}
  const naShort  = appl.company_kind === 'bank'      ? 'not meaningful for a bank'
                 : appl.company_kind === 'financial' ? 'not meaningful for a lender'
                 : null

  // Percentages, without the truthiness bug. `x ? fmt(x) : null` renders a
  // genuine 0 as a dash, which is how a real zero came to look like a data gap.
  const pct = v => (v === null || v === undefined ? null : `${(v * 100).toFixed(1)}%`)

  return (
    <div className="p-4 sm:p-6 space-y-6">

      {/* Back + title row */}
      <div className="flex items-center gap-4">
        <button
          onClick={onBack}
          className="flex items-center gap-1.5 text-sm text-gray-400 hover:text-gray-100 transition-colors"
        >
          <ArrowLeft size={15} /> Stocks
        </button>
        <span className="text-gray-700">/</span>
        <span className="font-mono font-medium text-gray-200">{ticker.replace('.NS', '')}</span>
        {m.company_name && <span className="text-gray-400 text-sm">{m.company_name}</span>}
      </div>

      {/* Company intro */}
      {!metricsLoading && m.company_name && (
        <div className="card space-y-4">
          {/* Phones: the profile takes the full width and the four figures
              sit under it as a 2×2 grid (18 Nov 2026: the text ran in a
              ≈190px column beside them). */}
          <div className="flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between sm:gap-6">
            <div className="flex-1 min-w-0">
              <div className="flex items-center gap-3 flex-wrap">
                <h1 className="text-xl font-bold">{m.company_name}</h1>
                <span className="font-mono text-gray-200 text-sm font-medium bg-gray-800 border border-gray-700 px-2 py-0.5 rounded">
                  {ticker.replace('.NS', '')}
                </span>
              </div>
              <div className="flex items-center gap-2 mt-1.5 flex-wrap">
                {m.sector && (
                  <span className="text-xs px-2 py-0.5 rounded-full bg-blue-950/50 border border-blue-800/40 text-blue-300">
                    {m.sector}
                  </span>
                )}
                {m.industry && (
                  <span className="text-xs text-gray-500">{m.industry}</span>
                )}
              </div>
              {m.description && <CompanyBrief text={m.description} />}
            </div>
            <div className="shrink-0 grid grid-cols-2 gap-3 sm:text-right">
              {m.market_cap_fmt && (
                <div>
                  <p className="text-xs text-gray-500">Market Cap</p>
                  <p className="text-base sm:text-lg font-semibold font-mono">{m.market_cap_fmt}</p>
                </div>
              )}
              {m.beta != null && (
                <div>
                  <p className="text-xs text-gray-500">Beta</p>
                  <p className="text-base sm:text-lg font-semibold font-mono">{num(m.beta, 2)}</p>
                </div>
              )}
              {m.employees && (
                <div>
                  <p className="text-xs text-gray-500">Employees</p>
                  <p className="text-base sm:text-lg font-semibold font-mono">{m.employees?.toLocaleString('en-IN')}</p>
                </div>
              )}
              {m.dividend_yield && (
                <div>
                  <p className="text-xs text-gray-500">Div Yield</p>
                  {/* dividend_yield is already a PERCENT from the backend — do NOT
                      use pct(), which multiplies by 100 (that showed 0.32% as 33%). */}
                  <p className="text-base sm:text-lg font-semibold font-mono text-green-400">{Number(m.dividend_yield).toFixed(2)}%</p>
                </div>
              )}
            </div>
          </div>

          {/* Website */}
          {m.website && (
            <a
              href={m.website}
              target="_blank"
              rel="noreferrer"
              className="inline-flex items-center gap-1.5 text-xs text-gray-500 hover:text-green-400 transition-colors"
            >
              <ExternalLink size={11} /> {m.website.replace(/^https?:\/\//, '')}
            </a>
          )}
        </div>
      )}

      {/* Price header. Everything below waits on the price, so when it fails
          say so here rather than leave the page empty under its title. */}
      {priceLoading ? <Spinner /> : priceQ.isError && !price ? (
        <LoadError error={priceQ.error} onRetry={priceQ.refetch} retrying={priceQ.isFetching}>
          {/* Neutral words: the reason under it may be lasting (a 404 for an
              unknown symbol), and "try again in a minute" then misled. */}
          Couldn't load the price for {ticker.replace('.NS', '')}.
        </LoadError>
      ) : price && (
        <>
          {/* Price and the model's reading of it, side by side from 1024px,
              with the price chart under the price. The price card is as tall
              as its content (18 Nov 2026: stretched to the reading's height it
              had an empty foot); the chart takes the rest of the column.
              Phones: price, reading, chart. */}
          <div className="grid gap-6 lg:grid-cols-2 lg:grid-rows-[auto_1fr]">
            <div className="card space-y-5 lg:col-start-1 lg:row-start-1">
              <div>
                <p className="text-gray-400 text-xs uppercase tracking-wider mb-1">Current Price</p>
                <p className="text-4xl font-medium font-mono tabular-nums text-white">
                  ₹{price.price?.toLocaleString('en-IN', { minimumFractionDigits: 2 })}
                </p>
                <div className={`flex items-center gap-2 mt-1 ${pos ? 'text-green-400' : 'text-red-400'}`}>
                  {pos ? <TrendingUp size={16} /> : <TrendingDown size={16} />}
                  <span className="font-semibold font-mono">{pos ? '+' : ''}{price.change?.toFixed(2)}</span>
                  <span className="font-mono">({pos ? '+' : ''}{price.change_pct?.toFixed(2)}%)</span>
                  <span className="text-gray-400 text-sm">today</span>
                </div>
                {/* Polled every 30s in market hours; a failed poll keeps the old quote. */}
                {priceQ.isError && (
                  <StaleNote className="mt-2" onRetry={priceQ.refetch} retrying={priceQ.isFetching}>
                    Couldn't refresh the price just now. This is the last one that loaded.
                  </StaleNote>
                )}
              </div>
              {(m.pe_ratio || m.price_to_book || m.total_revenue_fmt) && (
                <dl className="flex flex-wrap gap-x-8 gap-y-3">
                  {m.pe_ratio && <div><dt className="text-xs text-gray-400">P/E</dt><dd className="font-mono text-gray-200">{num(m.pe_ratio)}</dd></div>}
                  {m.price_to_book && <div><dt className="text-xs text-gray-400">P/B</dt><dd className="font-mono text-gray-200">{num(m.price_to_book, 2)}</dd></div>}
                  {m.total_revenue_fmt && <div><dt className="text-xs text-gray-400">Revenue</dt><dd className="font-mono text-gray-200">{m.total_revenue_fmt}</dd></div>}
                </dl>
              )}
              {(m.week_52_low || m.week_52_high) && (
                <div className="pt-4 border-t border-gray-800">
                  <WeekRange low={m.week_52_low} high={m.week_52_high} current={price?.price} />
                </div>
              )}
            </div>

            <div className="min-w-0 flex flex-col gap-3 lg:col-start-2 lg:row-start-1 lg:row-span-2">
              {alphaLoading ? <div className="card"><Spinner size="sm" /></div> : alphaQ.isError && !alpha ? (
                // The server refuses a stock it cannot score with a reason
                // (shown under this line); a timeout reads the same way.
                <LoadError error={alphaQ.error} onRetry={alphaQ.refetch} retrying={alphaQ.isFetching}>
                  The model's score isn't available for this stock right now.
                </LoadError>
              ) : alpha && !alpha.error && (
                <ModelReading alpha={alpha} ticker={ticker} explain={explain} />
              )}
              {explain.data && explain.data.ticker === ticker && (
                <div className="card space-y-3">
                  <div>
                    <p className="text-xs text-gray-500 uppercase tracking-wider">Verdict</p>
                    <p className="text-sm text-gray-200 mt-1 leading-relaxed">{explain.data.verdict}</p>
                  </div>
                  <div>
                    <p className="text-xs text-gray-500 uppercase tracking-wider mb-1">Reasons</p>
                    <div className="space-y-1.5">
                      {explain.data.reasons?.map((r, i) => (
                        <div key={i} className="flex gap-2 text-xs">
                          <span className={r.direction === 'positive' ? 'text-sky-300' : 'text-slate-400'}>
                            {r.direction === 'positive' ? '▲' : '▼'}
                          </span>
                          <span className="text-gray-300 leading-snug">{r.text}</span>
                        </div>
                      ))}
                    </div>
                  </div>
                  {explain.data.factor_validation && (
                    <div className={`p-3 rounded-lg border text-xs leading-relaxed ${
                      explain.data.factor_validation.status === 'confirmed' ? 'border-green-700 bg-green-900/20 text-green-200' :
                      explain.data.factor_validation.status === 'warning'   ? 'border-red-700 bg-red-900/20 text-red-200' :
                      'border-gray-700 bg-gray-800 text-gray-300'
                    }`}>
                      <p className="font-semibold mb-1">Fama-French reality check</p>
                      {explain.data.factor_validation.text}
                    </div>
                  )}
                </div>
              )}
              {explain.isError && (
                <p className="text-xs text-red-400">{String(explain.error)}</p>
              )}
            </div>

          {/* Price chart — intraday through multi-year. The card and its range
              buttons now stay while a range loads or fails (27 Nov 2026): it was
              drawn only once candles arrived, so a range that failed took the
              buttons with it and left no way to pick another. */}
            <div className="card flex flex-col lg:col-start-1 lg:row-start-2">
              <div className="flex flex-wrap items-center gap-2 mb-3">
                <div className="flex items-center gap-1 overflow-x-auto scrollbar-none">
                  {CHART_RANGES.map(r => (
                    <button
                      key={r.key}
                      onClick={() => setRange(r.key)}
                      className={`shrink-0 px-2.5 py-1 rounded text-xs font-medium transition-colors ${
                        range === r.key
                          ? 'bg-green-700 text-white'
                          : 'bg-gray-800 hover:bg-gray-700 text-gray-300'
                      }`}
                    >
                      {r.label}
                    </button>
                  ))}
                </div>
              </div>
              {!hasCandles ? (
                intradayQ.isLoading ? <Spinner size="sm" />
                : intradayQ.isError ? (
                  <LoadError error={intradayQ.error} onRetry={intradayQ.refetch} retrying={intradayQ.isFetching}>
                    Couldn't load the {range} price chart right now. Try again, or pick another range.
                  </LoadError>
                ) : <LoadEmpty>No price history for this range.</LoadEmpty>
              ) : (<>
              {/* Title and feed status each stay whole: side by side when they
                  fit, else on two clean lines (18 Nov 2026: at 1024 they broke
                  into fragments). */}
              <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1 mb-2">
                <h2 className="font-semibold text-sm whitespace-nowrap">
                  Price Chart{' '}
                  <span className="text-xs text-gray-500 font-normal">
                    ({intraday.resolution}{price?.market_open && ['1D','5D'].includes(range) ? ' · updates every 30s' : ''})
                  </span>
                </h2>
                {price?.market_open ? (
                  <span className="text-xs text-gray-500 whitespace-nowrap">
                    <span className="inline-block w-1.5 h-1.5 bg-green-400 rounded-full animate-pulse mr-1" />
                    live · {intraday.fetched_at} · ~15 min delayed
                  </span>
                ) : (
                  <span className="text-xs text-gray-500 whitespace-nowrap">
                    <span className="inline-block w-1.5 h-1.5 bg-gray-500 rounded-full mr-1" />
                    Market closed · showing last close
                  </span>
                )}
              </div>
              {/* Fills what the Alpha Score leaves beside it: 220px on phones,
                  at least 160px beside the reading, so the two columns end
                  together without a tall chart opening a gap in the reading. */}
              <div className="flex-1 min-h-[220px] lg:min-h-[160px]">
              <ResponsiveContainer width="100%" height="100%">
                <LineChart data={intraday.candles}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#1f2937" />
                  <XAxis dataKey="time" stroke="#6b7280" fontSize={9} minTickGap={50}
                    tickFormatter={t => t.split(' ')[1] || t} />
                  <YAxis stroke="#6b7280" fontSize={10} domain={['auto', 'auto']}
                    tickFormatter={v => `₹${v}`} />
                  <Tooltip
                    contentStyle={{ background: '#111827', border: '1px solid #374151', borderRadius: 8 }}
                    formatter={v => [`₹${v}`, 'Price']}
                  />
                  <Line type="monotone" dataKey="price" stroke={pos ? '#22c55e' : '#ef4444'}
                    dot={false} strokeWidth={1.5} />
                </LineChart>
              </ResponsiveContainer>
              </div>
              </>)}
            </div>
          </div>

          {/* Results over the years, and price indicators. Both describe;
              neither recommends. */}
          <ErrorBoundary name="fundamentals and technicals"><StockAnalysis ticker={ticker} /></ErrorBoundary>

          {/* Balance sheet strip */}
          {(m.total_revenue_fmt || m.ebitda_fmt || m.total_debt_fmt || m.cash_fmt || m.free_cashflow_fmt) && (
            <div className="card">
              <h2 className="text-xs font-semibold text-gray-400 uppercase tracking-wider mb-4">
                Balance Sheet Snapshot
              </h2>
              {/* Phones: a 2-column grid without the column rules (they drew an
                  indented border down a single stacked column). */}
              <div className="grid grid-cols-2 sm:grid-cols-5 gap-4 sm:divide-x sm:divide-gray-800">
                <BalanceItem label="Total Revenue"  value={m.total_revenue_fmt}  />
                <div className="sm:pl-4"><BalanceItem label="EBITDA"         value={m.ebitda_fmt}         /></div>
                <div className="sm:pl-4"><BalanceItem label="Total Debt"     value={m.total_debt_fmt}     /></div>
                <div className="sm:pl-4"><BalanceItem label="Cash & Equiv."  value={m.cash_fmt}           /></div>
                <div className="sm:pl-4"><BalanceItem label="Free Cash Flow" value={m.free_cashflow_fmt}  /></div>
              </div>
              {(m.revenue_growth != null || m.earnings_growth != null) && (
                <div className="flex gap-6 mt-4 pt-3 border-t border-gray-800 text-xs">
                  {m.revenue_growth != null && (
                    <div>
                      <span className="text-gray-500">Revenue Growth </span>
                      <span className={`font-mono font-semibold ${m.revenue_growth >= 0 ? 'text-green-400' : 'text-red-400'}`}>
                        {m.revenue_growth >= 0 ? '+' : ''}{pct(m.revenue_growth)}
                      </span>
                    </div>
                  )}
                  {m.earnings_growth != null && (
                    <div>
                      <span className="text-gray-500">Earnings Growth </span>
                      <span className={`font-mono font-semibold ${m.earnings_growth >= 0 ? 'text-green-400' : 'text-red-400'}`}>
                        {m.earnings_growth >= 0 ? '+' : ''}{pct(m.earnings_growth)}
                      </span>
                    </div>
                  )}
                </div>
              )}
            </div>
          )}

          {/* Overview: three short summaries side by side. Until 16 Nov 2026 the
              middle column also held every analysis panel, so it ran about three
              times longer than Valuation and News and left two empty columns. */}
          <div className="grid grid-cols-1 md:grid-cols-2 gap-6 items-start">

            {/* Column 1 — Valuation & Health */}
            <div className="space-y-3">
              <h2 className="font-semibold text-sm text-gray-400 uppercase tracking-wider">Valuation</h2>
              {/* Without this, a failed fetch showed every ratio below as "Not
                  available", as if the company had no figures. */}
              {metricsQ.isError && !metrics && (
                <LoadError error={metricsQ.error} onRetry={metricsQ.refetch} retrying={metricsQ.isFetching}>
                  Couldn't load this company's figures right now. Try again in a minute.
                </LoadError>
              )}
              {/* Two columns on phones too: one tile per row ran the 14 ratios
                  ~1,100px down a 390 screen (18 Nov 2026). Values size to their
                  tile (.stat-value, cqi). */}
              <div className="grid grid-cols-2 gap-2">
                {[
                  // `pct` is a helper rather than `x ? ... : null` on purpose:
                  // a truthiness check treats a real 0 as absent, which is how
                  // SBIN's gross margin of exactly 0.0 came to render as a dash.
                  ['P/E Ratio',      m.pe_ratio?.toFixed(1),        'pe_ratio',   'pe_ratio'],
                  ['Forward P/E',    m.forward_pe?.toFixed(1),       'pe_ratio',  'forward_pe'],
                  ['PEG Ratio',      m.peg_ratio?.toFixed(2),        null,        'peg_ratio'],
                  ['EV/EBITDA',      m.ev_ebitda?.toFixed(1),        'ev_ebitda', 'ev_ebitda'],
                  ['P/B Ratio',      m.price_to_book?.toFixed(2),    null,        'price_to_book'],
                  ['EV',             m.enterprise_value_fmt || null, null,        null],
                  ['ROE',            pct(m.roe),                     'roe',       'roe'],
                  ['ROA',            pct(m.roa),                     'roa',       'roa'],
                  ['Gross Margin',   pct(m.gross_margin),            null,        'gross_margin'],
                  ['Op. Margin',     pct(m.operating_margin),        null,        'operating_margin'],
                  ['Profit Margin',  pct(m.profit_margin),           'profit_margin', 'profit_margin'],
                  ['D/E Ratio',      m.debt_to_equity?.toFixed(2),   'debt_to_equity', 'debt_to_equity'],
                  ['Current Ratio',  m.current_ratio?.toFixed(2),    null,        'current_ratio'],
                  ['Quick Ratio',    m.quick_ratio?.toFixed(2),      null,        'quick_ratio'],
                ].map(([l, v, tip, key], i) => (
                  <StatCard key={l} label={l} value={v} tip={tip} tipAlign={i % 2 ? 'end' : 'start'}
                            na={key ? naReason[key] : null} naShort={naShort} />
                ))}
              </div>

              {/* Financial health */}
              {h.health_score != null && (
                <div className="card-sm">
                  <div className="flex justify-between items-center">
                    <p className="text-sm font-medium">Financial Health</p>
                    <span className={`text-2xl font-bold font-mono ${
                      h.grade === 'A' ? 'text-green-400' :
                      h.grade === 'B' ? 'text-blue-400' :
                      h.grade === 'C' ? 'text-yellow-400' : 'text-red-400'
                    }`}>{h.grade}</span>
                  </div>
                  <div className="mt-2 h-2 bg-gray-800 rounded-full">
                    <div className="h-full bg-green-500 rounded-full" style={{ width: `${h.health_score}%` }} />
                  </div>
                  <p className="text-xs text-gray-500 mt-1">{h.health_score}/100</p>
                </div>
              )}

              {/* GARCH volatility */}
              {vol?.forecast_annual_vol_pct != null && (
                <div className="card-sm">
                  <div className="flex justify-between items-center">
                    <p className="text-sm font-medium">
                      Risk Forecast <span className="text-xs text-gray-500 font-normal">GARCH</span>
                    </p>
                    <span className="text-2xl font-bold font-mono text-yellow-400">
                      {vol.forecast_annual_vol_pct}%
                    </span>
                  </div>
                  <p className="text-xs text-gray-500 mt-1">
                    Expected annual volatility · daily {vol.current_daily_vol_pct}%
                  </p>
                </div>
              )}
            </div>

            {/* Column 2 — Sentiment & News (the score moved up beside the price) */}
            <div className="space-y-3">
              <h2 className="font-semibold text-sm text-gray-400 uppercase tracking-wider">News Sentiment</h2>
              {/* A failure and "no articles" both left the heading over nothing.
                  The server answers "No news found" when there is nothing to score. */}
              {sentLoading ? <Spinner size="sm" /> : !(s.total_articles > 0) ? (
                sentQ.isError ? (
                  <LoadError error={sentQ.error} onRetry={sentQ.refetch} retrying={sentQ.isFetching}>
                    Couldn't load news sentiment right now. Try again in a minute.
                  </LoadError>
                ) : <LoadEmpty>No recent news to score for this stock.</LoadEmpty>
              ) : (
                <div className="card space-y-4">
                  <div>
                    <p className="text-xs text-gray-500 mb-1">Overall</p>
                    <span className={`text-lg font-bold capitalize ${
                      s.overall_sentiment === 'positive' ? 'text-green-400' :
                      s.overall_sentiment === 'negative' ? 'text-red-400' : 'text-gray-400'
                    }`}>{s.overall_sentiment}</span>
                    <span className="text-xs text-gray-500 ml-2">({s.total_articles} articles)</span>
                  </div>
                  <div className="space-y-2">
                    <SentimentBar label="Positive" pct={s.positive_pct} color="#22c55e" />
                    <SentimentBar label="Neutral"  pct={s.neutral_pct}  color="#6b7280" />
                    <SentimentBar label="Negative" pct={s.negative_pct} color="#ef4444" />
                  </div>
                  <div>
                    <p className="text-xs text-gray-500">Trend</p>
                    <p className={`text-sm font-medium capitalize mt-0.5 ${
                      s.trend === 'improving' ? 'text-green-400' :
                      s.trend === 'worsening' ? 'text-red-400' : 'text-gray-400'
                    }`}>{s.trend}</p>
                  </div>
                  {s.most_negative_headline && (
                    <div>
                      <p className="text-xs text-gray-500">Most negative headline</p>
                      <p className="text-xs text-red-300 mt-0.5 leading-relaxed">"{s.most_negative_headline}"</p>
                    </div>
                  )}
                </div>
              )}

              <h2 className="font-semibold text-sm text-gray-400 uppercase tracking-wider pt-2">Latest Headlines</h2>
              {newsLoading ? <Spinner size="sm" /> : !newsD?.articles?.length ? (
                newsQ.isError ? (
                  <LoadError error={newsQ.error} onRetry={newsQ.refetch} retrying={newsQ.isFetching}>
                    Couldn't load headlines right now. Try again in a minute.
                  </LoadError>
                ) : <LoadEmpty>No recent headlines for this stock.</LoadEmpty>
              ) : (
                <div className="space-y-2">
                  {newsD.articles.slice(0, 5).map((a, i) => (
                    <a key={i} href={a.url} target="_blank" rel="noreferrer"
                      className="block card-sm hover:border-gray-600 transition-colors">
                      <p className="text-xs text-gray-300 leading-snug">{a.title}</p>
                      <p className="text-xs text-gray-600 mt-1">
                        {a.source} · {a.published_minutes_ago}m ago
                      </p>
                    </a>
                  ))}
                </div>
              )}
            </div>
          </div>

          {/* Analysis: two columns grouped by question on wide screens, one
              column below 1280px where the tables need the width. Left is the
              signal (its history, context, reasons, evidence); right is the
              factors behind it. Fixed groups, not CSS columns: auto-flow left
              RELIANCE at 2,476px vs 1,845px (16 Nov 2026), because the large
              panels cannot split; these groups came out within about 150px. */}
          <div className="space-y-3">
            <h2 className="font-semibold text-sm text-gray-400 uppercase tracking-wider">Signal analysis</h2>
            <NotAdvice />
            <div className="grid grid-cols-1 xl:grid-cols-2 gap-6 items-start">
              <div className="space-y-6 min-w-0">
                {/* Renders nothing until the universe scan has recorded this
                    ticker, so a stock the scan has not reached yet simply shows
                    no history rather than an empty placeholder. */}
                {/* One boundary per panel, each named. A page-level catch tells you
                    the page broke; these tell you WHICH panel, which is the
                    difference between a fix and a search. */}
                <ErrorBoundary name="signal history"><SignalHistory ticker={ticker} /></ErrorBoundary>
                <ErrorBoundary name="what's happening"><StockContext ticker={ticker} /></ErrorBoundary>
                <ErrorBoundary name="why this signal"><WhySignal ticker={ticker} /></ErrorBoundary>
                {/* Two questions, kept apart: is the arithmetic sound, and
                    does the signal predict. Only the first has answers. */}
                <ErrorBoundary name="evidence"><EvidencePanel /></ErrorBoundary>
              </div>
              <div className="space-y-6 min-w-0">
                <ErrorBoundary name="what's changing"><FactorChange ticker={ticker} /></ErrorBoundary>
                <ErrorBoundary name="alpha vs fit"><AlphaVsFit ticker={ticker} /></ErrorBoundary>
                <ErrorBoundary name="six-factor view"><SixFactor ticker={ticker} /></ErrorBoundary>
                {/* What the model actually read, and what it could not. The
                    scan has recorded this all along and nothing displayed it. */}
                <ErrorBoundary name="factor inputs"><FactorInputs ticker={ticker} /></ErrorBoundary>
                <ErrorBoundary name="bull base bear"><ScenarioValuation ticker={ticker} /></ErrorBoundary>
              </div>
            </div>
          </div>
        </>
      )}
    </div>
  )
}

// ═════════════════════════════════════════════════════════════════════════════
// MAIN EXPORT — routes between list & detail
// ═════════════════════════════════════════════════════════════════════════════
// A bare symbol in the address ("?ticker=RELIANCE") is an NSE symbol: Yahoo
// reads "RELIANCE" as nothing (the page showed "Unknown · ₹0.00") and "INFY" as
// the US listing (prices in dollars). Same rule the simulator and the
// optimiser already use when a ticker is typed (18 Nov 2026).
export function nseTicker(t) {
  const s = (t || '').trim().toUpperCase()
  if (!s) return ''
  return (s.endsWith('.NS') || s.endsWith('.BO') || s.includes('=') || s.startsWith('^')) ? s : `${s}.NS`
}

export default function StockExplorer() {
  const [searchParams, setSearchParams] = useSearchParams()
  const [ticker, setTicker] = useState(nseTicker(searchParams.get('ticker')))

  const selectTicker = (t) => {
    const full = nseTicker(t)
    if (!full) return
    setTicker(full)
    setSearchParams({ ticker: full }, { replace: true })
  }

  const goBack = () => {
    setTicker('')
    setSearchParams({}, { replace: true })
  }

  // Follow URL changes (deep-links from dashboard, etc.)
  useEffect(() => {
    const p = nseTicker(searchParams.get('ticker'))
    if (p && p !== ticker) setTicker(p)
    if (!p && ticker) setTicker('')
  }, [searchParams])

  // The two halves of this page, each named. The inner panels already carry
  // their own boundaries, but everything outside them — the metrics header,
  // the price chart, the financials, the sentiment block — fell straight
  // through to the route boundary, whose message says only "page". That is how
  // the last report arrived: "stocks page blanked out", with no way to tell
  // whether the list or the detail view did it.
  if (ticker) {
    return (
      <ErrorBoundary name="stock detail" key={ticker}>
        <StockDetail ticker={ticker} onBack={goBack} />
      </ErrorBoundary>
    )
  }
  return (
    <ErrorBoundary name="stock list">
      <StocksList onSelect={selectTicker} />
    </ErrorBoundary>
  )
}
