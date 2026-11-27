import { useState } from 'react'
import usePersistentState from '../usePersistentState'
import { useMutation } from '@tanstack/react-query'
import { runMVO, runBL, getFrontier, autoOptimize, runHRP, runRiskParity, runMaxDiversification, runMinCVaR, runRegimeAdaptive } from '../api'
import BlackLitterman from '../components/BlackLitterman'
import Spinner from '../components/Spinner'
import PortfolioCoach from '../components/PortfolioCoach'
import { ScatterChart, Scatter, XAxis, YAxis, Tooltip, ResponsiveContainer, CartesianGrid, ReferenceDot, LineChart, Line } from 'recharts'
import { Plus, Trash2 } from 'lucide-react'
import { InfoTip } from '../components/Term'
import Explainer from '../components/Explainer'
import Methodology from '../components/Methodology'
import { horizonLabel } from '../horizonLabel'

const DEFAULT_TICKERS = ['HDFCBANK.NS','TCS.NS','RELIANCE.NS','INFY.NS','HINDUNILVR.NS','SBIN.NS']

function TickerList({ tickers, setTickers }) {
  const [t, setT] = useState('')
  const add = () => {
    if (!t) return
    const clean = t.toUpperCase().endsWith('.NS') ? t.toUpperCase() : `${t.toUpperCase()}.NS`
    setTickers(prev => [...new Set([...prev, clean])])
    setT('')
  }
  return (
    <div>
      <div className="flex gap-2 mb-2">
        <input className="input" placeholder="Add ticker" value={t} onChange={e => setT(e.target.value)} onKeyDown={e => e.key==='Enter'&&add()} />
        <button onClick={add} className="btn-ghost" aria-label="Add ticker"><Plus size={14} aria-hidden="true"/></button>
      </div>
      <div className="flex flex-wrap gap-2">
        {tickers.map(t => (
          <span key={t} className="flex items-center gap-1 px-2 py-1 bg-gray-800 rounded text-xs font-mono text-green-400">
            {t.replace('.NS','')}
            <button onClick={() => setTickers(p => p.filter(x => x!==t))} className="hover:text-red-400 ml-1">×</button>
          </span>
        ))}
      </div>
    </div>
  )
}

function WeightBar({ ticker, weight, sub, explain }) {
  return (
    <div className="py-1.5">
      <div className="flex items-center gap-3">
        <span className="font-mono text-green-400 text-sm w-28 shrink-0">{ticker.replace('.NS','')}</span>
        <div className="flex-1 h-2 bg-gray-800 rounded-full">
          <div className="h-full bg-green-500 rounded-full transition-all" style={{ width: `${weight}%` }} />
        </div>
        {sub && <span className="text-[11px] text-gray-500 w-16 text-right">{sub}</span>}
        <span className="text-sm font-bold w-12 text-right">{weight}%</span>
      </div>
      {/* WHY this weight — grounded in the optimiser's real inputs, not a guess */}
      {explain && <p className="text-[11px] text-gray-500 mt-0.5 ml-[7.75rem] leading-snug">{explain}</p>}
    </div>
  )
}

export default function Optimizer() {
  const [tab, setTab]       = usePersistentState('opt.tab', 'mvo')
  const [tickers, setTickers] = usePersistentState('opt.tickers', DEFAULT_TICKERS)
  // Amount and horizon are only used by the coach below — the optimisers
  // themselves solve for weights, not rupees — but the downside it reports
  // is meaningless without both.
  const [amount, setAmount]   = usePersistentState('opt.amount', 100000)
  const [months, setMonths]   = usePersistentState('opt.months', 12)
  const [target, setTarget]   = usePersistentState('opt.target', 'max_sharpe')
  const [maxWeight, setMaxWeight] = usePersistentState('opt.maxWeight', 35)   // cap per stock (%) to force diversification
  // Risk-free rate feeds EVERY Sharpe figure — it's a real assumption, so it's
  // selectable rather than hardcoded. Presets are static reference values, not
  // live yields.
  const [riskFree, setRiskFree] = usePersistentState('opt.riskFree', 6.5)
  const [tau, setTau]           = usePersistentState('opt.tau', 0.05)   // BL prior uncertainty
  const [turnoverLambda, setTurnoverLambda] = usePersistentState('opt.turnover', 0)   // L1 turnover penalty

  const mvoMut     = useMutation({ mutationFn: runMVO })
  const blMut      = useMutation({ mutationFn: data => runBL({ ...data, tickers }) })
  const frontierMut= useMutation({ mutationFn: getFrontier })
  const autoMut    = useMutation({ mutationFn: autoOptimize })
  const hrpMut     = useMutation({ mutationFn: runHRP })
  const rpMut      = useMutation({ mutationFn: runRiskParity })
  const mdMut      = useMutation({ mutationFn: runMaxDiversification })
  const cvarMut    = useMutation({ mutationFn: runMinCVaR })
  const regimeMut  = useMutation({ mutationFn: runRegimeAdaptive })

  const run = () => {
    const rf = { risk_free_pct: Number(riskFree) }
    if (tab === 'mvo') {
      // Turnover discipline: penalise straying from an equal-weight starting
      // point (the neutral no-information prior). lambda 0 = ignore.
      const eq = 100 / tickers.length
      // Omit current_weights when unused rather than sending null: MVORequest
      // types it `dict = None`, and pydantic rejects an explicit null (422), so
      // Markowitz failed at the default penalty of 0 (found 16 Nov 2026).
      const current_weights = turnoverLambda > 0 ? Object.fromEntries(tickers.map(t => [t, eq])) : undefined
      mvoMut.mutate({ tickers, target, max_weight: maxWeight / 100, ...rf,
                      ...(current_weights ? { current_weights } : {}),
                      turnover_lambda: Number(turnoverLambda) })
    }
    if (tab === 'hrp')      hrpMut.mutate({ tickers, ...rf })
    if (tab === 'frontier') frontierMut.mutate({ tickers, n_points: 50, ...rf })
    if (tab === 'auto')     autoMut.mutate({ tickers, ...rf, tau: Number(tau) })
    if (tab === 'riskparity') rpMut.mutate({ tickers, ...rf })
    if (tab === 'maxdiv')     mdMut.mutate({ tickers, ...rf })
    if (tab === 'mincvar')    cvarMut.mutate({ tickers, ...rf })
    if (tab === 'regime')     regimeMut.mutate({ tickers, ...rf })
  }

  const isLoading = mvoMut.isPending || blMut.isPending || frontierMut.isPending || autoMut.isPending || hrpMut.isPending || rpMut.isPending || mdMut.isPending || cvarMut.isPending || regimeMut.isPending
  // No run's failure was shown anywhere (27 Nov 2026): the spinner stopped and
  // the results stayed empty, so a rejected ticker list, a timeout or a
  // sign-in problem all looked like the button doing nothing. Named as in the
  // algorithm list; each stays until that algorithm is run again, like its result.
  const runs = [
    ['Markowitz (classic)', mvoMut], ['Smart Diversify (HRP)', hrpMut], ['Risk Parity (ERC)', rpMut],
    ['Max Diversification', mdMut], ['Min Tail-Risk (CVaR)', cvarMut], ['Risk-Aware (HRP)', regimeMut],
    ['Risk-vs-Return Map', frontierMut], ['AI-Guided Mix', autoMut],
  ]
  const mvoResult     = mvoMut.data
  const frontierResult= frontierMut.data
  const autoResult    = autoMut.data
  const hrpResult     = hrpMut.data
  const rpResult      = rpMut.data
  const mdResult      = mdMut.data
  const cvarResult    = cvarMut.data
  const regimeResult  = regimeMut.data

  return (
    <div className="p-4 sm:p-6 space-y-6">
      <h1 className="text-2xl font-bold">Portfolio Optimizer</h1>

      <div className="space-y-6">
        {/* Setup runs across the page: stocks | algorithm | settings. Until 16 Nov
            2026 it was a tall left column beside a results area that stays empty
            until Run, which left most of the screen blank. Below 1280px the three
            parts stack full width (18 Nov 2026: as two columns at 768/1024 the
            settings ran ~270px longer than the stocks, leaving a hole under
            "How much are you investing?"); the settings split into two columns. */}
        <div className="card grid grid-cols-1 xl:grid-cols-12 gap-6 items-start">
          <div className="xl:col-span-3">
            <label className="label">Tickers</label>
            <TickerList tickers={tickers} setTickers={setTickers} />
          {/* Amount and horizon: the optimisers solve for weights, not rupees, but
              the coach below needs both for its downside figures. Moved here from
              a separate "Your plan" card (16 Nov 2026) so the setup reads as one row. */}
          <div className="grid grid-cols-2 xl:grid-cols-1 gap-4 mt-5">
              <div>
                <label className="label">How much are you investing?</label>
                <input type="number" min="1000" step="1000" className="input" aria-label="How much are you investing?"
                       value={amount} onChange={e => setAmount(Number(e.target.value))} />
                <p className="text-[11px] text-gray-600 mt-1">
                  ₹{Math.round(amount).toLocaleString('en-IN')}
                </p>
              </div>
              <div>
                <label className="label">For how long?</label>
                <input type="range" min="3" max="60" step="3" className="w-full" aria-label="For how long?"
                       value={months} onChange={e => setMonths(Number(e.target.value))} />
                <p className="text-[11px] text-gray-600 mt-1">
                  {horizonLabel(months)}
                </p>
              </div>
          </div>
          </div>

          <div className="xl:col-span-5">
            <label className="label">Algorithm</label>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
              {[
                ['mvo',      'Markowitz (classic)',     'Best return for the risk — but can pile into one stock'],
                ['hrp',      'Smart Diversify (HRP)',   'Hierarchical Risk Parity (Lopez de Prado, 2016): clusters stocks that move together, then splits risk between the clusters. It never inverts the covariance matrix, so it avoids the extreme weights a Sharpe optimiser produces from tiny differences in estimated return.'],
                ['riskparity','Risk Parity (ERC)',      'Each holding contributes equal RISK, not equal money (2010)'],
                ['maxdiv',   'Max Diversification',     'Maximises the diversification ratio (Choueifaty 2008)'],
                ['mincvar',  'Min Tail-Risk (CVaR)',    'Minimises loss in the worst 5% of days, not just variance'],
                ['regime',   'Risk-Aware (HRP)',        'HRP, with the current market-risk reading shown alongside'],
                ['frontier', 'Risk-vs-Return Map',      'Shows every best risk/return combo on a curve'],
                ['auto',     'AI-Guided Mix',           'Uses news sentiment to tilt the portfolio'],
              ].map(([v, l, d]) => (
                <label key={v} title={d} className={`flex items-start gap-3 p-3 rounded-lg cursor-pointer transition-colors h-full ${
                  tab===v ? 'bg-green-900/20 border border-green-700' : 'bg-gray-800 hover:bg-gray-750 border border-transparent'
                }`}>
                  <input type="radio" checked={tab===v} onChange={() => setTab(v)} className="mt-0.5 accent-green-500" />
                  <div>
                    <p className="text-sm font-medium">{l}</p>
                    {/* Three lines: two cut "…equal mone…" at 1440 (18 Nov 2026).
                        The long HRP note still folds; its full text is the title. */}
                    <p className="text-xs text-gray-500 line-clamp-3">{d}</p>
                  </div>
                </label>
              ))}
            </div>
          </div>

          <div className="xl:col-span-4 space-y-5 md:space-y-0 md:grid md:grid-cols-2 md:gap-x-6 md:gap-y-5 md:items-start xl:block xl:space-y-5">
          {tab === 'mvo' && (
            <>
              <div>
                <label className="label">Objective</label>
                <select className="input" aria-label="Objective" value={target} onChange={e => setTarget(e.target.value)}>
                  <option value="max_sharpe">Maximise Sharpe Ratio</option>
                  <option value="min_variance">Minimise Variance</option>
                  <option value="max_return">Maximise Return</option>
                </select>
              </div>
              {target === 'max_return' && (
                <div className="border border-yellow-700/50 bg-yellow-950/30 rounded-lg p-2.5">
                  <p className="text-xs text-yellow-300">⚠ "Maximise Return" concentrates.</p>
                  <p className="text-[11px] text-yellow-300/70 mt-1">
                    Maximising return is a linear objective, so the answer is always a single
                    stock — whichever rose most in the past window (capped only by the slider
                    below). It uses PAST returns, not a forecast, so this is just "buy last
                    year's winner" with no diversification. Prefer <b>Maximise Sharpe</b>, or
                    <b> Black-Litterman</b> to express a real return view.
                  </p>
                </div>
              )}
              <div>
                <label className="label">Max weight per stock: {maxWeight}%</label>
                <input type="range" min="10" max="100" step="5" aria-label="Max weight per stock" value={maxWeight}
                       onChange={e => setMaxWeight(Number(e.target.value))}
                       className="w-full accent-green-500" />
                <p className="text-xs text-gray-500 mt-1">
                  Lower = more diversified. 100% lets it concentrate in one stock.
                </p>
              </div>
              <div>
                <label className="label">Trading discipline (turnover penalty): {Number(turnoverLambda).toFixed(2)}</label>
                <input type="range" min="0" max="1" step="0.05" aria-label="Trading discipline (turnover penalty)" value={turnoverLambda}
                       onChange={e => setTurnoverLambda(Number(e.target.value))}
                       className="w-full accent-green-500" />
                <p className="text-xs text-gray-500 mt-1">
                  An L1 penalty on moving away from an equal-weight start. <b>0</b> = ignore
                  costs (may churn on noise); <b>higher</b> = only trade when the gain beats
                  the cost, so weights stay steadier.
                </p>
              </div>
            </>
          )}

          {/* Risk-free rate — feeds every Sharpe number */}
          <div>
            <label className="label">Risk-free rate</label>
            <div className="flex gap-2">
              <select className="input flex-1" aria-label="Risk-free rate" value={[6.5, 6.87].includes(Number(riskFree)) ? String(riskFree) : 'custom'}
                      onChange={e => e.target.value !== 'custom' && setRiskFree(Number(e.target.value))}>
                <option value="6.5">RBI repo</option>
                <option value="6.87">10-yr G-Sec</option>
                <option value="custom">Custom…</option>
              </select>
              <input type="number" step="0.1" min="0" max="20" className="input w-20" aria-label="Risk-free rate"
                     value={riskFree} onChange={e => setRiskFree(e.target.value)} />
            </div>
            {/* Show the actual values, so if these are ever fetched live the UI
                shape doesn't change — only the source and the "as of" line. */}
            <div className="mt-1.5 text-[11px] text-gray-500 space-y-0.5">
              <div className="flex justify-between"><span>RBI repo</span><span className="font-mono">6.50%</span></div>
              <div className="flex justify-between"><span>10-yr G-Sec</span><span className="font-mono">6.87%</span></div>
              <div className="flex justify-between text-gray-600">
                <span>Source</span><span>static reference · not live</span>
              </div>
            </div>
            <p className="text-xs text-gray-500 mt-1">Used in every Sharpe ratio.</p>
          </div>

          {/* Tau — only meaningful for the Black-Litterman pipeline */}
          {tab === 'auto' && (
            <div>
              <label className="label">How much to trust the AI's views</label>
              <input type="range" min="0.01" max="0.10" step="0.01" aria-label="How much to trust the AI's views" value={tau}
                     onChange={e => setTau(Number(e.target.value))}
                     className="w-full accent-green-500" />
              <div className="flex justify-between text-[11px] text-gray-500 -mt-0.5">
                <span>← Trust the market</span>
                <span className="font-mono text-gray-400">τ = {Number(tau).toFixed(2)}</span>
                <span>Trust the views →</span>
              </div>
              <p className="text-xs text-gray-500 mt-1.5">
                Black-Litterman blends the market's equilibrium returns with the
                sentiment views. Slide right and the views move expected returns further.
              </p>
            </div>
          )}

          <button onClick={run} disabled={isLoading || tickers.length < 2} className="btn-primary w-full">
            {isLoading ? 'Optimising...' : 'Run Optimiser'}
          </button>
        </div>
        </div>

        {/* Results */}
        <div className="space-y-4">
          {isLoading && <div className="card"><Spinner /></div>}
          {runs.filter(([, m]) => m.isError).map(([name, m]) => (
            <p key={name} className="banner-error" role="alert">
              {name} couldn't run: {String(m.error)}
            </p>
          ))}

          {/* Warn if any ticker was dropped for lack of price data (e.g. an
              invalid symbol like ADANI.NS — the Adani group trades as
              ADANIENT.NS / ADANIPORTS.NS / etc). */}
          {(() => {
            const excluded = [
              ...(mvoResult?.excluded_tickers || []),
              ...(hrpResult?.excluded_tickers || []),
              ...(frontierResult?.excluded_tickers || []),
              ...(autoResult?.bl_result?.excluded_tickers || []),
              ...(rpResult?.excluded_tickers || []),
              ...(mdResult?.excluded_tickers || []),
              ...(cvarResult?.excluded_tickers || []),
              ...(regimeResult?.excluded_tickers || []),
            ]
            const uniq = [...new Set(excluded)]
            return uniq.length ? (
              <div className="card border border-yellow-700/50 bg-yellow-950/30 text-sm text-yellow-300">
                ⚠ Excluded (no price data — check the symbol): {uniq.map(t => t.replace('.NS','')).join(', ')}.
                These were left out of the optimisation.
              </div>
            ) : null
          })()}

          {/* MVO result */}
          {mvoResult && !mvoResult.error && (
            <div className="space-y-4">
              <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
                {[
                  ['Historical avg return', `${mvoResult.expected_annual_return_pct}%`, null],
                  ['Historical volatility', `${mvoResult.expected_annual_vol_pct}%`, 'volatility'],
                  ['Sharpe Ratio',    mvoResult.expected_sharpe, 'sharpe'],
                  ['Better than equal-split', `${mvoResult.vs_equal_weight?.sharpe_improvement > 0 ? '+' : ''}${mvoResult.vs_equal_weight?.sharpe_improvement}`, 'sharpe'],
                ].map(([l,v,tip]) => (
                  <div key={l} className="card-sm">
                    <p className="stat-label">{l}{tip && <InfoTip k={tip} />}</p>
                    <p className="stat-value">{v}</p>
                  </div>
                ))}
              </div>
              <div className="card">
                <h3 className="font-semibold mb-3">Optimised Weights<span className="block text-[11px] font-normal text-green-400/80 mt-0.5">Optimised for: {target === 'max_sharpe' ? 'Maximise Sharpe Ratio' : target === 'min_variance' ? 'Minimise Variance' : target}</span>
                  <span className="block text-[11px] font-normal text-gray-500 mt-0.5">
                    Optimal for this objective under these estimates — not a universally
                    best portfolio. Change the window or the objective and these move.
                  </span>
                </h3>
                {Object.entries(mvoResult.optimal_pct || {})
                  .sort(([,a],[,b]) => b-a)
                  .map(([t,w]) => <WeightBar key={t} ticker={t} weight={w} explain={mvoResult.explanations?.[t]} />)}
                <Explainer>
                  <p><b>What we just did:</b> we found the best mix of these stocks — the split that
                    gives the most return for the least bumpiness (risk).</p>
                  <p><b>The numbers:</b> each % is how much of your money to put in that stock. A higher
                    "Sharpe ratio" means a better return-for-risk trade-off. We compared it to a plain
                    equal split to show the improvement.</p>
                  <p className="text-yellow-300/90"><b>Important — what "Historical avg return" means here:</b> it's
                    the stock's <i>past average return</i> over this period, not a forecast. So if a stock
                    recently fell, its "expected return" can be <i>negative</i> — Markowitz naively assumes
                    fallen stocks keep falling. That's the famous weakness of this method. For sensible,
                    market-based expected returns, use <b>Black-Litterman</b> instead.</p>
                  <p className="text-gray-400">Tip: lower the "max weight per stock" slider to force more
                    diversification if it piles too much into one name.</p>
                </Explainer>
              </div>
            </div>
          )}

          {/* HRP result */}
          {hrpResult && !hrpResult.error && (
            <div className="space-y-4">
              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
                {[
                  ['Historical avg return', `${hrpResult.expected_annual_return_pct}%`, null],
                  ['Historical volatility', `${hrpResult.expected_annual_vol_pct}%`, 'volatility'],
                  ['Sharpe Ratio',    hrpResult.expected_sharpe, 'sharpe'],
                ].map(([l,v,tip]) => (
                  <div key={l} className="card-sm">
                    <p className="stat-label">{l}{tip && <InfoTip k={tip} />}</p>
                    <p className="stat-value">{v}</p>
                  </div>
                ))}
              </div>
              <div className="card">
                <h3 className="font-semibold mb-1">HRP Weights <span className="text-xs text-gray-500 font-normal ml-2">López de Prado 2016 — clustering, no matrix inversion</span></h3>
                <p className="text-xs text-gray-500 mb-3">Cluster order: {hrpResult.cluster_order?.map(t=>t.replace('.NS','')).join(' → ')}</p>
                {Object.entries(hrpResult.optimal_pct || {})
                  .sort(([,a],[,b]) => b-a)
                  .map(([t,w]) => <WeightBar key={t} ticker={t} weight={w} explain={hrpResult.explanations?.[t]} />)}
                <div className="mt-3 p-3 bg-gray-800 rounded-lg">
                  <p className="text-xs text-gray-300">{hrpResult.interpretation}</p>
                </div>
                <p className="text-xs text-yellow-300/80 mt-2">Note: "Historical avg return" is the past average
                  over this period (not a forecast) — it can be negative if these stocks recently fell.
                  Use Black-Litterman for market-based expected returns.</p>
              </div>
            </div>
          )}

          {/* Risk Parity (ERC) result */}
          {rpResult && !rpResult.error && (
            <div className="space-y-4">
              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
                {[['Historical avg return', `${rpResult.expected_annual_return_pct}%`, null],
                  ['Historical volatility', `${rpResult.expected_annual_vol_pct}%`, 'volatility'],
                  ['Sharpe Ratio', rpResult.expected_sharpe, 'sharpe']].map(([l,v,tip]) => (
                  <div key={l} className="card-sm"><p className="stat-label">{l}{tip && <InfoTip k={tip}/>}</p><p className="stat-value">{v}</p></div>
                ))}
              </div>
              <div className="card">
                <h3 className="font-semibold mb-1">Risk Parity Weights <span className="text-xs text-gray-500 font-normal ml-2">Equal Risk Contribution (Maillard 2010)</span></h3>
                <p className="text-xs text-gray-500 mb-3">Each holding's risk contribution is equalised (shown in %).</p>
                {Object.entries(rpResult.optimal_pct || {}).sort(([,a],[,b])=>b-a).map(([t,w]) => (
                  <WeightBar key={t} ticker={t} weight={w}
                    sub={rpResult.risk_contribution_pct?.[t] != null ? `risk ${rpResult.risk_contribution_pct[t]}%` : undefined}
                    explain={rpResult.explanations?.[t]} />
                ))}
                <div className="mt-3 p-3 bg-gray-800 rounded-lg"><p className="text-xs text-gray-300">{rpResult.interpretation}</p></div>
                <p className="text-xs text-yellow-300/80 mt-2">Note: Risk Parity uses only the
                  covariance matrix — it never looks at returns. "Historical avg return" here is the past
                  average over this period (not a forecast) and can be negative if these stocks fell;
                  it is a description, not something this algorithm optimised for.</p>
              </div>
            </div>
          )}

          {/* Max Diversification result */}
          {mdResult && !mdResult.error && (
            <div className="space-y-4">
              <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
                {[['Historical avg return', `${mdResult.expected_annual_return_pct}%`, null],
                  ['Historical volatility', `${mdResult.expected_annual_vol_pct}%`, 'volatility'],
                  ['Sharpe Ratio', mdResult.expected_sharpe, 'sharpe'],
                  ['Diversification Ratio', mdResult.diversification_ratio, null]].map(([l,v,tip]) => (
                  <div key={l} className="card-sm"><p className="stat-label">{l}{tip && <InfoTip k={tip}/>}</p><p className="stat-value">{v}</p></div>
                ))}
              </div>
              <div className="card">
                <h3 className="font-semibold mb-1">Max Diversification Weights <span className="text-xs text-gray-500 font-normal ml-2">Choueifaty & Coignard 2008</span></h3>
                {Object.entries(mdResult.optimal_pct || {}).sort(([,a],[,b])=>b-a).map(([t,w]) => <WeightBar key={t} ticker={t} weight={w} explain={mdResult.explanations?.[t]} />)}
                <div className="mt-3 p-3 bg-gray-800 rounded-lg"><p className="text-xs text-gray-300">{mdResult.interpretation}</p></div>
                <p className="text-xs text-yellow-300/80 mt-2">Note: Max Diversification uses only the
                  covariance matrix — it never looks at returns. "Historical avg return" here is the past
                  average over this period (not a forecast) and can be negative if these stocks fell;
                  it is a description, not something this algorithm optimised for. Use Black-Litterman
                  for market-based expected returns.</p>
              </div>
            </div>
          )}

          {/* Min-CVaR result */}
          {cvarResult && !cvarResult.error && (
            <div className="space-y-4">
              <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
                {[['Historical avg return', `${cvarResult.expected_annual_return_pct}%`, null],
                  ['Daily VaR', `${cvarResult.var_daily_pct}%`, 'volatility'],
                  ['Daily CVaR', `${cvarResult.cvar_daily_pct}%`, null],
                  ['Sharpe', cvarResult.expected_sharpe, 'sharpe']].map(([l,v,tip]) => (
                  <div key={l} className="card-sm"><p className="stat-label">{l}{tip && <InfoTip k={tip}/>}</p>
                    <p className={`stat-value ${l.includes('CVaR')||l.includes('VaR') ? 'text-red-400' : ''}`}>{v}</p></div>
                ))}
              </div>
              <div className="card">
                <h3 className="font-semibold mb-1">Min Tail-Risk Weights <span className="text-xs text-gray-500 font-normal ml-2">Minimum-CVaR · Rockafellar-Uryasev 2000</span></h3>
                {Object.entries(cvarResult.optimal_pct || {}).sort(([,a],[,b])=>b-a).map(([t,w]) => <WeightBar key={t} ticker={t} weight={w} explain={cvarResult.explanations?.[t]} />)}
                <div className="mt-3 p-3 bg-gray-800 rounded-lg"><p className="text-xs text-gray-300">{cvarResult.interpretation}</p></div>
              </div>
            </div>
          )}

          {/* Risk-aware (HRP) result. This tab used to switch optimiser on the
              regime label; a test found that label followed single days, so it
              now always uses HRP and shows market risk for information only. */}
          {regimeResult && !regimeResult.error && (
            <div className="space-y-4">
              <div className="card-sm flex items-center justify-between">
                <div>
                  <p className="stat-label">Market regime now</p>
                  {regimeResult.market_risk ? (
                    <p className={`text-lg font-bold ${regimeResult.market_risk.state === 'Elevated' ? 'text-amber-400' : 'text-slate-300'}`}>
                      {regimeResult.market_risk.state === 'Elevated' ? 'Volatile' : 'Calm'}
                      <span className="text-xs text-gray-500 font-normal ml-2">
                        20-day volatility {regimeResult.market_risk.volatility_20d_pct}% vs typical {regimeResult.market_risk.typical_volatility_pct}%
                      </span>
                    </p>
                  ) : <p className="text-sm text-gray-500">unavailable</p>}
                </div>
                <div className="text-right">
                  <p className="stat-label">Optimiser</p>
                  <p className="text-sm font-semibold text-white">{regimeResult.chosen_optimizer}</p>
                </div>
              </div>
              <p className="text-xs text-gray-400">{regimeResult.regime_rationale}</p>
              <div className="card">
                <h3 className="font-semibold mb-1">Weights <span className="text-xs text-gray-500 font-normal ml-2">via {regimeResult.chosen_optimizer}</span></h3>
                {Object.entries(regimeResult.optimal_pct || {}).sort(([,a],[,b])=>b-a).map(([t,w]) => <WeightBar key={t} ticker={t} weight={w} explain={regimeResult.explanations?.[t]} />)}
              </div>
            </div>
          )}

          {/* Frontier */}
          {frontierResult && !frontierResult.error && (
            <div className="card">
              <h3 className="font-semibold mb-4">Efficient Frontier</h3>
              <ResponsiveContainer width="100%" height={300}>
                <ScatterChart>
                  <CartesianGrid strokeDasharray="3 3" stroke="#1f2937" />
                  <XAxis dataKey="vol_pct" name="Volatility %" unit="%" tick={{ fontSize:10, fill:'#6b7280' }} label={{ value:'Annual Volatility %', position:'insideBottom', offset:-5, fill:'#6b7280', fontSize:10 }} />
                  <YAxis dataKey="return_pct" name="Return %" unit="%" tick={{ fontSize:10, fill:'#6b7280' }} label={{ value:'Annual Return %', angle:-90, position:'insideLeft', fill:'#6b7280', fontSize:10 }} />
                  <Tooltip cursor={{ strokeDasharray:'3 3' }} contentStyle={{ background:'#111827', border:'1px solid #374151', borderRadius:'8px' }}
                    formatter={(v, n) => [`${v?.toFixed(2)}%`, n]} />
                  <Scatter data={frontierResult.frontier} fill="#22c55e" opacity={0.7} />
                  {frontierResult.tangency_portfolio && (
                    <ReferenceDot x={frontierResult.tangency_portfolio.vol_pct} y={frontierResult.tangency_portfolio.return_pct}
                      r={6} fill="#f59e0b" label={{ value:'Max Sharpe', fill:'#f59e0b', fontSize:10 }} />
                  )}
                  {frontierResult.equal_weight_portfolio && (
                    <ReferenceDot x={frontierResult.equal_weight_portfolio.vol_pct} y={frontierResult.equal_weight_portfolio.return_pct}
                      r={6} fill="#6b7280" label={{ value:'Equal Weight', fill:'#9ca3af', fontSize:10 }} />
                  )}
                </ScatterChart>
              </ResponsiveContainer>
            </div>
          )}

          {/* Auto BL result */}
          {autoResult && !autoResult.error && (
            <div className="space-y-4">
              <div className="card">
                <h3 className="font-semibold mb-1">Alpha Scores → Black-Litterman Weights</h3>
                <p className="text-xs text-gray-500 mb-4">FinBERT sentiment views automatically converted to portfolio weights</p>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-6">
                  <div>
                    <p className="text-xs text-gray-500 mb-2 uppercase tracking-wider">Alpha Scores</p>
                    {Object.entries(autoResult.alpha_scores || {}).sort(([,a],[,b])=>b-a).map(([t,s]) => (
                      <div key={t} className="flex justify-between items-center py-1.5 border-b border-gray-800">
                        <span className="font-mono text-sm">{t.replace('.NS','')}</span>
                        <span className={`font-bold text-sm ${s>0?'text-green-400':'text-red-400'}`}>{s>0?'+':''}{s?.toFixed(1)}</span>
                      </div>
                    ))}
                  </div>
                  <div>
                    <p className="text-xs text-gray-500 mb-2 uppercase tracking-wider">BL Weights</p>
                    {Object.entries(autoResult.bl_result?.bl_pct || {}).sort(([,a],[,b])=>b-a).map(([t,w]) => (
                      <WeightBar key={t} ticker={t} weight={w} />
                    ))}
                  </div>
                </div>
              </div>

              {/* The chain behind those weights: equilibrium, views, posterior.
                  The optimiser has always returned all three; the page was
                  showing only the last one, which is the part that makes
                  Black-Litterman look like every other box that emits
                  percentages. */}
              <BlackLitterman bl={autoResult.bl_result} />
            </div>
          )}
        </div>
      </div>

      <PortfolioCoach
          focus="design"
        holdings={Object.fromEntries(tickers.map(t => [t, 100 / (tickers.length || 1)]))}
        initialValue={amount}
        horizonMonths={months}
        onApply={w => setTickers(Object.keys(w))}
      />
      <Methodology tool="optimizer" />
    </div>
  )
}
