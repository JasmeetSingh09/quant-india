import { useState } from 'react'
import { useMutation, useQuery } from '@tanstack/react-query'
import { compareStrategies, getPortfolio } from '../api'
import { compareBody, portfolioBasket } from '../lib/portfolioWeights'
import { LoadError } from './LoadState'
import Spinner from './Spinner'
import { InfoTip } from './Term'

/**
 * StrategyCompare — three construction methods, no winner named.
 *
 * The table deliberately omits a "best" column. Ranking strategies by past
 * return is the most reliable way to pick the one that disappoints next: the
 * highest return is usually the one that took the most risk, traded the most,
 * or was luckiest, and none of those repeat on demand.
 *
 * So return sits beside the things that explain it — volatility, drawdown,
 * turnover and the cost of that turnover — and the reader does the ranking with
 * everything in view.
 */
const num = (v, d = 2) => v == null ? '—' : Number(v).toFixed(d)
const names = tickers => tickers.map(t => String(t).replace('.NS', '')).join(', ')

export default function StrategyCompare({ tickers: propTickers, currentWeights: propWeights }) {
  const run = useMutation({ mutationFn: compareStrategies })

  // Mounted as a bare tab with no props, so it sources the portfolio itself.
  // Props still win when something else wants to compare a different basket.
  const { data: pf, isLoading: pfLoading, isError: pfFailed, error: pfError,
          refetch: pfRefetch, isFetching: pfFetching } = useQuery({
    queryKey: ['portfolio'], queryFn: getPortfolio, enabled: !propTickers,
  })
  // A failed load read as an empty portfolio: "Needs at least 3 holdings ...
  // (has 0)" (review round 2, 27 Nov 2026).
  const pfMissing = !propTickers && pfFailed && !pf
  // A holding with no live price has current_value null. It used to go out as
  // 0% (null / total is 0), so "Your portfolio" measured a portfolio the user
  // does not hold; now no current weights are sent, the server leaves that row
  // out, and the note below names the holding (review round 2, 27 Nov 2026).
  // compareBody leaves the key out rather than sending null, which the server
  // refused with a 422 for the whole comparison (review round 3).
  const basket = portfolioBasket(propTickers ? null : pf)
  const tickers = propTickers || basket.tickers
  const currentWeights = propWeights || basket.weights
  const unpriced = propTickers || propWeights ? [] : basket.unpriced
  // The holdings that had no price when Compare was pressed, for the results.
  const [leftOut, setLeftOut] = useState([])

  const enough = (tickers || []).length >= 3

  return (
    <div className="card space-y-3">
      <div className="flex items-baseline justify-between gap-3 flex-wrap">
        <h2 className="font-semibold text-sm">How would other methods have built this?</h2>
        <span className="text-[11px] text-gray-500">same period · same costs</span>
      </div>

      {!run.data && (
        <>
          <p className="text-xs text-gray-400 leading-relaxed">
            Equal weight, mean-variance and Black-Litterman on the same holdings,
            measured identically. Equal weight is the baseline the others have to
            beat to justify their estimates.
          </p>
          {/* Which holdings, named. "Your holdings" is ambiguous the moment a
              paper simulation is running with a different set — and the
              Simulator is a separate store, so the two genuinely differ. A
              comparison that does not say what it compared invites the reader
              to assume the wrong basket. */}
          <div className="text-[11px] text-gray-500 leading-relaxed">
            {propTickers
              ? <>Comparing the <span className="text-gray-300">basket passed in</span> by this page.</>
              : <>Comparing your <span className="text-gray-300">saved Portfolio</span> — not
                 the Simulator, which keeps its own separate positions.</>}
            {tickers?.length > 0 && (
              <div className="mt-1 font-mono text-gray-400 break-words">
                {tickers.map(t => String(t).replace('.NS', '')).join(' · ')}
              </div>
            )}
            {unpriced.length > 0 && (
              <p className="mt-1 text-amber-400">
                No live price for {names(unpriced)} just now, so today&apos;s weights are
                unknown. The &quot;Your portfolio&quot; row will be left out rather than
                count {unpriced.length === 1 ? 'it' : 'them'} as 0%.
              </p>
            )}
          </div>
          {pfMissing ? (
            <LoadError error={pfError} onRetry={pfRefetch} retrying={pfFetching}>
              Couldn&apos;t load your saved Portfolio, so there is nothing to compare yet.
            </LoadError>
          ) : (
            <button onClick={() => {
                      setLeftOut(currentWeights ? [] : unpriced)
                      run.mutate(compareBody(tickers, currentWeights))
                    }}
                    disabled={run.isPending || pfLoading || !enough}
                    className="btn-ghost text-xs">
              {run.isPending ? 'Measuring…'
                : pfLoading ? 'Loading your saved Portfolio…'
                : enough ? `Compare methods on these ${tickers.length}`
                : `Needs at least 3 different stocks in your saved Portfolio (has ${tickers?.length || 0})`}
            </button>
          )}
        </>
      )}

      {run.isPending && <Spinner size="sm" />}
      {run.isError && <p className="banner-error text-xs">{String(run.error)}</p>}

      {run.data && (
        <>
          {leftOut.length > 0 && (
            <p className="text-[11px] text-amber-400 leading-relaxed">
              No &quot;Your portfolio&quot; row: {names(leftOut)} had no live price, so
              today&apos;s weights were unknown.
            </p>
          )}
          <div className="table-wrap">
            <table className="w-full text-sm min-w-[44rem]">
              <thead>
                <tr className="text-[11px] uppercase tracking-wide text-gray-500">
                  <th className="text-left py-1">Method</th>
                  <th className="text-right py-1">CAGR<InfoTip k="cagr" /></th>
                  <th className="text-right py-1">Vol<InfoTip k="volatility" /></th>
                  <th className="text-right py-1">Sharpe<InfoTip k="sharpe" /></th>
                  <th className="text-right py-1">Sortino<InfoTip k="sortino" /></th>
                  <th className="text-right py-1">Max fall<InfoTip k="max_drawdown" /></th>
                  <th className="text-right py-1">Turnover</th>
                  <th className="text-right py-1">Cost</th>
                  <th className="text-right py-1">vs Nifty</th>
                </tr>
              </thead>
              <tbody>
                {run.data.strategies.map(s => (
                  <tr key={s.strategy} className="border-t border-gray-800">
                    <td className="py-1.5 font-medium" title={s.why}>{s.strategy}</td>
                    <td className={`py-1.5 text-right font-mono ${
                      (s.cagr_pct ?? 0) >= 0 ? 'text-green-400' : 'text-red-400'}`}>
                      {num(s.cagr_pct)}%
                    </td>
                    <td className="py-1.5 text-right font-mono text-gray-400">{num(s.volatility_pct)}%</td>
                    <td className="py-1.5 text-right font-mono text-gray-300">{num(s.sharpe, 2)}</td>
                    <td className="py-1.5 text-right font-mono text-gray-300">{num(s.sortino, 2)}</td>
                    <td className="py-1.5 text-right font-mono text-red-400">{num(s.max_drawdown_pct)}%</td>
                    <td className="py-1.5 text-right font-mono text-gray-400">{num(s.turnover_pct, 0)}%</td>
                    <td className="py-1.5 text-right font-mono text-gray-500">{num(s.cost_of_turnover_pct, 2)}%</td>
                    <td className={`py-1.5 text-right font-mono ${
                      (s.excess_vs_nifty_pct ?? 0) >= 0 ? 'text-green-400' : 'text-red-400'}`}>
                      {s.excess_vs_nifty_pct == null ? '—' : `${num(s.excess_vs_nifty_pct)}%`}
                    </td>
                  </tr>
                ))}
                {run.data.benchmark && (
                  <tr className="border-t border-gray-700">
                    <td className="py-1.5 text-gray-500">Nifty 50</td>
                    <td className="py-1.5 text-right font-mono text-gray-500">
                      {num(run.data.benchmark.cagr_pct)}%
                    </td>
                    <td className="py-1.5 text-right font-mono text-gray-500">
                      {num(run.data.benchmark.volatility_pct)}%
                    </td>
                    <td className="py-1.5 text-right font-mono text-gray-500">
                      {num(run.data.benchmark.sharpe, 2)}
                    </td>
                    <td colSpan={5}></td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>

          {/* The refusal, stated where a "winner" column would otherwise sit. */}
          <p className="text-xs text-amber-200/85 border-l-2 border-amber-700/70 pl-2.5 leading-relaxed">
            {run.data.no_winner_named}
          </p>

          <div className="space-y-1">
            {run.data.strategies.map(s => (
              <p key={s.strategy} className="text-[11px] text-gray-500 leading-relaxed">
                <b className="text-gray-400">{s.strategy}:</b> {s.why}
              </p>
            ))}
          </div>

          <p className="text-[10px] text-gray-600 leading-relaxed">
            {run.data.period} · {run.data.limits}
          </p>
        </>
      )}
    </div>
  )
}
