import { useQuery } from '@tanstack/react-query'
import { getAlphaScore, getSignalHistory, getPredictionTrack } from '../api'
import Spinner from './Spinner'
import { PanelError } from './LoadState'
import { EvidenceBadge } from './Evidence'
import { signalLabel, rankBadgeClass, scoreTextClass } from '../signalLabel'
import { isRefused } from '../factorRefusal'
import { DateText } from './Dates'

/**
 * WhySignal — everything behind a BUY or SELL badge, on one screen.
 *
 * A badge on its own asks to be trusted. This panel exists so it can be
 * checked instead: what the score is and what it is not, how complete the
 * inputs were, which factor actually drove it, over what horizon, and how
 * signals like it have performed — including when that record is too thin to
 * mean anything.
 *
 * Every number here is one the model already computed. Nothing is generated
 * prose: if a figure is unavailable it is left out rather than filled in.
 */

// Each factor's contribution is weight x score x 100, and the weights are not
// equal. Momentum can reach +/-35 while value tops out at +/-15, so the bars
// are scaled per factor — a chart whose rows share a length but not a scale
// invites exactly the wrong comparison.
const FACTOR_MAX = { momentum: 35, sentiment: 25, quality: 25, value: 15 }
const FACTOR_LABEL = { momentum: 'Momentum', quality: 'Quality',
                       value: 'Value', sentiment: 'Sentiment' }

const pct = v => v == null ? '—' : `${v > 0 ? '+' : ''}${Number(v).toFixed(2)}%`

export default function WhySignal({ ticker }) {
  const { data: alpha, isLoading, isError, error, refetch, isFetching } = useQuery({
    queryKey: ['alphaScore', ticker],
    queryFn: () => getAlphaScore(ticker),
    staleTime: 15 * 60 * 1000,
    retry: false,
  })
  const { data: hist } = useQuery({
    queryKey: ['signalHistory', ticker],
    queryFn: () => getSignalHistory(ticker, 30),
    staleTime: 15 * 60 * 1000,
    retry: false,
  })
  // The horizon here MUST match the one the signal advertises, or the record
  // shown under the badge answers a different question than the badge asks.
  const { data: track } = useQuery({
    queryKey: ['predTrack', 21],
    queryFn: () => getPredictionTrack(21),
    staleTime: 30 * 60 * 1000,
    retry: false,
  })

  if (isLoading) return <div className="card"><Spinner size="sm" /></div>
  if (isError && !alpha) {
    return (
      <PanelError title="Why this signal?" error={error} onRetry={refetch} retrying={isFetching}>
        Couldn&apos;t load what drives this signal.
      </PanelError>
    )
  }
  if (!alpha || alpha.error) return null

  const contrib = alpha.contributions || {}
  // A factor the model could not measure sorts last and is never "the driver".
  const refused = k => isRefused(alpha.factors?.[k])
  const entries = Object.entries(contrib)
    .filter(([, v]) => v != null)
    .sort((a, b) => (refused(a[0]) - refused(b[0])) || (Math.abs(b[1]) - Math.abs(a[1])))
  const driver = entries.find(([k]) => !refused(k))
  const buy = (alpha.alpha_score ?? 0) > 0
  const horizon = alpha.horizon_days ?? 21

  const side = buy ? track?.scorecard?.by_signal?.buy : track?.scorecard?.by_signal?.sell
  const indep = track?.scorecard?.independence
  // /alpha/signal-history returns {ticker, history: [...]}, not a bare array.
  // `hist || []` therefore handed back the OBJECT, and .slice on an object threw
  // "(a || []).slice is not a function" — killing this panel on every stock.
  // SignalHistory.jsx reads the same endpoint correctly; only this one did not.
  // Both shapes are accepted so a cached older response cannot bring it back.
  const rows = (Array.isArray(hist) ? hist : (hist?.history ?? [])).slice(0, 4)

  return (
    <div className="card space-y-4">
      <div className="flex items-baseline justify-between gap-3 flex-wrap">
        <h2 className="font-semibold">Why this signal?</h2>
        <span className="text-[11px] text-gray-500 uppercase tracking-wide">
          {horizon}-day horizon
        </span>
      </div>

      {/* The decision, stated before the numbers that produced it. */}
      <div className="flex items-center gap-3 flex-wrap">
        <span className="text-[10px] uppercase tracking-widest text-gray-500">Current signal</span>
        {/* His rank colours (signalLabel.js), not buy-green / sell-red: a
            "Middle" stock was drawn as a red sell badge (18 Nov 2026). */}
        <span className={rankBadgeClass(alpha.signal)}>
          {signalLabel(alpha.signal)}
        </span>
        <span className="text-xs text-gray-500">over {horizon} trading days</span>
      </div>

      {/* The same warning the six-factor panel carries. A signal shown without
          it reads as a tested recommendation, which this is not. */}
      <p className="text-xs text-amber-200/90 leading-relaxed">
        <b>Experimental.</b> The combined score has not been shown to predict
        returns. Momentum, 35% of it, passed pre-registered point-in-time tests,
        but not among the largest, most liquid stocks. Quality, value and
        sentiment have not been tested as we compute them.
      </p>

      {/* What the score is, stated with what it is not. */}
      <p className="text-[10px] uppercase tracking-widest text-gray-500">Model context</p>
      {/* One tile: the score itself is the Alpha Score panel beside the price,
          so a second "−5 / 100" here was a third score on the page. */}
      <div>
        <div className="card-sm">
          <p className="stat-label">{alpha.confidence_label || 'Data coverage'}</p>
          <p className="stat-value text-gray-200">
            {Math.round((alpha.confidence || 0) * 100)}%
          </p>
          <p className="text-[11px] text-gray-500 mt-1">
            How complete the inputs were — not the odds of being right.
          </p>
        </div>
      </div>

      {/* Which factor actually drove it. */}
      <div>
        <div className="flex items-baseline justify-between gap-2 mb-2">
          <p className="text-[11px] uppercase tracking-wide text-gray-500">Factor contributions</p>
          {driver && (
            <p className="text-[11px] text-gray-400">
              Driven by <span className="text-gray-200">{FACTOR_LABEL[driver[0]] || driver[0]}</span>
            </p>
          )}
        </div>
        <div className="space-y-1.5">
          {entries.map(([k, v]) => {
            const max = FACTOR_MAX[k] || 25
            if (refused(k)) {
              return (
                <div key={k} className="flex items-center gap-2 text-xs">
                  <span className="w-20 shrink-0 text-gray-500">{FACTOR_LABEL[k] || k}</span>
                  <span className="flex-1 text-[11px] text-gray-500 italic">
                    Not measured: {alpha.factors[k].reason}. Adds nothing to the score.
                  </span>
                </div>
              )
            }
            const w = Math.min(Math.abs(v) / max * 100, 100)
            const up = v >= 0
            return (
              <div key={k} className="flex flex-wrap sm:flex-nowrap items-center gap-x-2 gap-y-1 text-xs">
                <span className="w-20 shrink-0 text-gray-500">{FACTOR_LABEL[k] || k}</span>
                <div className="flex-1 h-2 bg-gray-800 rounded-sm overflow-hidden flex">
                  <div className="w-1/2 flex justify-end">
                    {!up && <div className="bg-slate-500 h-full" style={{ width: `${w}%` }} />}
                  </div>
                  <div className="w-1/2">
                    {up && <div className="bg-sky-400 h-full" style={{ width: `${w}%` }} />}
                  </div>
                </div>
                <span className={`w-14 text-right font-mono shrink-0 ${scoreTextClass(v)}`}>
                  {up ? '+' : ''}{Number(v).toFixed(1)}
                </span>
                <span className="w-12 text-right text-gray-600 shrink-0 text-[10px]">±{max}</span>
                {/* Without this a contribution reads as a measured, validated
                    quantity. Momentum is the only one that has been tested at
                    all, and it did not come back significant. */}
                <span className="shrink-0 basis-full pl-[5.5rem] sm:basis-auto sm:pl-0"><EvidenceBadge factor={k} /></span>
              </div>
            )
          })}
        </div>
        <p className="text-[10px] text-gray-600 mt-1.5">
          Each bar is scaled to its own maximum, because the factor weights differ.
        </p>
      </div>

      {/* This stock's own recent signals. */}
      {rows.length > 1 && (
        <div>
          <p className="text-[11px] uppercase tracking-wide text-gray-500 mb-1.5">
            This stock's recent signals
          </p>
          <div className="flex flex-wrap gap-2">
            {rows.map((h, i) => (
              <span key={i} className="text-[11px] text-gray-400 bg-gray-900/60 border border-gray-800 rounded px-2 py-1">
                <span className="font-mono whitespace-nowrap">{h.date}</span> · <span className={scoreTextClass(h.alpha_score)}>
                  {h.alpha_score >= 0 ? '+' : ''}{h.alpha_score?.toFixed(0)}
                </span>
                {h.since_pct != null && <span className="text-gray-500"> · since {pct(h.since_pct)}</span>}
              </span>
            ))}
          </div>
        </div>
      )}

      {/* How signals of this kind have actually done — including when the
          answer is that we cannot tell yet. */}
      {side && (
        <div>
          <p className="text-[10px] uppercase tracking-widest text-gray-500 mb-1.5">
            Historical track record — {buy ? 'higher-ranked' : 'lower-ranked'} stocks
          </p>
          {/* Labelled as history, deliberately. A hit rate sitting under a live
              badge is read as the odds for THIS call unless it is named as the
              past, which it is not and cannot be. */}
          <p className="text-[10px] text-gray-600 mb-1.5">
            How signals like this one have done before. Not the probability that
            today's call is right.
          </p>
          <div className="table-wrap">
            <table className="w-full text-sm">
              <tbody>
                <tr className="border-b border-gray-800">
                  <td className="py-1 text-gray-500">Observations</td>
                  <td className="py-1 text-right font-mono">{side.signals}</td>
                </tr>
                <tr className="border-b border-gray-800">
                  <td className="py-1 text-gray-500">
                    Hit rate <span className="text-gray-600 text-xs">(share that {side.hit_means})</span>
                  </td>
                  <td className={`py-1 text-right font-mono ${
                    side.hit_rate_pct >= 55 ? 'text-green-400'
                    : side.hit_rate_pct >= 45 ? 'text-gray-200' : 'text-red-400'}`}>
                    {side.hit_rate_pct}%
                    {side.significance && (
                      <span className="block text-[10px] text-gray-500 font-normal">
                        95% CI {side.significance.ci95_low_pct}–{side.significance.ci95_high_pct}%
                        {!side.significance.significant_at_5pct && ' · not significant'}
                      </span>
                    )}
                  </td>
                </tr>
                <tr className="border-b border-gray-800">
                  <td className="py-1 text-gray-500">Average return</td>
                  <td className="py-1 text-right font-mono">{pct(side.avg_return_pct)}</td>
                </tr>
                <tr className="border-b border-gray-800">
                  <td className="py-1 text-gray-500">Median return</td>
                  <td className="py-1 text-right font-mono">{pct(side.median_return_pct)}</td>
                </tr>
                <tr>
                  <td className="py-1 text-gray-500">Average excess vs Nifty</td>
                  <td className="py-1 text-right font-mono">{pct(side.avg_excess_vs_nifty_pct)}</td>
                </tr>
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* The limitation, next to the numbers rather than in a footnote. */}
      {indep?.note && (
        <p className="text-xs text-amber-200/85 leading-relaxed">
          <b>Methodology:</b> <DateText text={indep.note} />
        </p>
      )}

      <p className="text-[11px] text-gray-600 leading-relaxed">
        {alpha.horizon_note ||
          `This signal applies to the stated ${horizon}-day horizon and is not a long-term investment recommendation.`}
      </p>
      <p className="text-[11px] text-gray-600 leading-relaxed">
        {/* Neutral wording, no instruction (19 Nov 2026). The backend's
            action_note ("read it as avoid or reduce") belongs to the frozen
            v1.6.0 output, so it is left there and not shown. */}
        {buy
          ? 'The model expects outperformance over this horizon.'
          : 'The model expects underperformance over this horizon. It does not model short selling.'}
        {' '}Signal model only. Not financial advice.
      </p>
    </div>
  )
}
