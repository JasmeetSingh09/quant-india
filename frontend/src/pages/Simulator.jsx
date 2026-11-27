import { useState, useEffect } from 'react'
import usePersistentState from '../usePersistentState'
import { useQueries, useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { getPrice, startSimulation, getSimulationPnl, getSimulations, deleteSimulation, runBacktest, getSimHistory, addSimPosition, removeSimPosition } from '../api'
import Spinner from '../components/Spinner'
import { LoadError, StaleNote } from '../components/LoadState'
import PortfolioCoach from '../components/PortfolioCoach'
import ShockLab from '../components/ShockLab'
import ErrorBoundary from '../components/ErrorBoundary'
import { trackEvent, createShare, revokeShare } from '../api'
import StarterHelp from '../components/StarterHelp'
import { AreaChart, Area, XAxis, YAxis, Tooltip, ResponsiveContainer, CartesianGrid, LineChart, Line, Legend, BarChart, Bar, Cell, ReferenceLine } from 'recharts'
import { InfoTip } from '../components/Term'
import { Plus, Trash2, RefreshCw, TrendingUp, TrendingDown, Share2, Check, LineChart as LineChartIcon } from 'lucide-react'
import Methodology from '../components/Methodology'

// Commodities you can add to a simulation (friendly name → yfinance futures ticker)
const COMMODITY_PICKS = [
  { name: 'Gold',   ticker: 'GC=F' },
  { name: 'Silver', ticker: 'SI=F' },
  { name: 'Crude',  ticker: 'CL=F' },
  { name: 'Brent',  ticker: 'BZ=F' },
  { name: 'Nat Gas',ticker: 'NG=F' },
  { name: 'Copper', ticker: 'HG=F' },
]
const COMMODITY_NAME = Object.fromEntries(COMMODITY_PICKS.map(c => [c.ticker, c.name]))
const labelOf = t => COMMODITY_NAME[t] || t.replace('.NS', '')

function HoldingsInput({ holdings, setHoldings, capital = 100000 }) {
  const [ticker, setTicker] = useState('')
  const [pct, setPct] = useState('')
  const total = Object.values(holdings).reduce((a, b) => a + b, 0)

  // Prices for the chosen tickers, so a weight too small to buy one share can
  // be caught here rather than on submit. Cached and shared with every other
  // price lookup, so this adds no fetches of its own.
  const tickers = Object.keys(holdings)
  const priceQs = useQueries({
    queries: tickers.map(t => ({
      queryKey: ['price', t],
      queryFn: () => getPrice(t),
      staleTime: 5 * 60 * 1000,
      retry: false,
    })),
  })
  const priceMap = Object.fromEntries(
    tickers.map((t, i) => [t, priceQs[i]?.data?.price ?? priceQs[i]?.data?.current_price])
  )

  const tooSmall = Object.entries(holdings).map(([t, w]) => {
    const px = Number(priceMap[t])
    if (!px || !capital || !w) return null
    const alloc = Number(capital) * Number(w) / 100
    if (alloc >= px) return null
    return { name: t.replace('.NS', ''), price: Math.round(px),
             pct: Number(w), alloc: Math.round(alloc),
             needPct: Math.ceil(px / Number(capital) * 10000) / 100 }
  }).filter(Boolean)

  const add = () => {
    if (!ticker || !pct) return
    const t = ticker.toUpperCase().endsWith('.NS') ? ticker.toUpperCase() : `${ticker.toUpperCase()}.NS`
    setHoldings(h => ({ ...h, [t]: Number(pct) }))
    setTicker(''); setPct('')
  }
  const addCommodity = (t) => setHoldings(h => ({ ...h, [t]: h[t] || 10 }))

  return (
    <div>
      {/* The stock field gets its own full row below 1280px, so its hint is
          never cut ("Stock e.g. HDFCBAN…" at 390–1024, 18 Nov 2026). */}
      <div className="grid grid-cols-[minmax(0,1fr)_auto] xl:grid-cols-[minmax(0,1fr)_6rem_auto] gap-2 mb-2">
        <input className="input col-span-2 xl:col-span-1" placeholder="Stock e.g. HDFCBANK" value={ticker} onChange={e => setTicker(e.target.value)} />
        <input className="input" type="number" placeholder="%" value={pct} onChange={e => setPct(e.target.value)} min="1" max="100" />
        <button onClick={add} className="btn-primary" aria-label="Add holding"><Plus size={14} aria-hidden="true"/></button>
      </div>
      {/* Commodity quick-add */}
      <div className="flex flex-wrap gap-1.5 mb-2">
        <span className="text-xs text-gray-500 self-center mr-1">Commodities:</span>
        {COMMODITY_PICKS.map(c => (
          <button key={c.ticker} onClick={() => addCommodity(c.ticker)}
            className="px-2 py-0.5 rounded text-xs bg-gray-800 text-amber-300 hover:bg-gray-700 border border-gray-700">
            + {c.name}
          </button>
        ))}
      </div>
      <div className="space-y-1">
        {Object.entries(holdings).map(([t, p]) => (
          <div key={t} className="flex items-center justify-between bg-gray-800 rounded px-3 py-1.5">
            <span className="font-mono text-green-400 text-sm">{labelOf(t)}</span>
            <div className="flex items-center gap-2">
              <input type="number" min="1" max="100" value={p}
                className="w-16 bg-gray-900 border border-gray-700 rounded px-2 py-0.5 text-sm text-right focus:outline-none focus:border-green-500"
                onChange={e => setHoldings(h => ({ ...h, [t]: Number(e.target.value) }))} />
              <span className="text-xs text-gray-500">%</span>
              <button onClick={() => setHoldings(h => { const n={...h}; delete n[t]; return n })}
                className="text-gray-600 hover:text-red-400"><Trash2 size={12}/></button>
            </div>
          </div>
        ))}
        {Object.keys(holdings).length > 0 && (
          <p className={`text-xs mt-1 ${Math.abs(total-100)<0.01?'text-green-400':total>100?'text-red-400':'text-yellow-400'}`}>
            Total: {total.toFixed(1)}% {Math.abs(total-100)<0.01 ? '✓' : total>100 ? '(over 100%)' : '(under 100%)'}
          </p>
        )}

        {/* Caught before Start rather than after. A weight too small to buy one
            whole share used to fail on submit with a message about the ticker,
            which sent people to check a symbol that was never wrong. */}
        {tooSmall.length > 0 && (
          <div className="mt-2 rounded-lg border border-amber-700/70 bg-amber-900/15 p-2.5">
            <p className="text-xs text-amber-200 font-medium">
              {tooSmall.length === 1
                ? `${tooSmall[0].name} needs a bigger share of the money`
                : `${tooSmall.length} holdings need a bigger share of the money`}
            </p>
            <ul className="mt-1 space-y-0.5">
              {tooSmall.map(x => (
                <li key={x.name} className="text-[11px] text-amber-100/80">
                  {x.name} costs ₹{x.price.toLocaleString('en-IN')} a share, but {x.pct}% of
                  ₹{Number(capital).toLocaleString('en-IN')} is only ₹{x.alloc.toLocaleString('en-IN')} —
                  raise it to about <b>{x.needPct}%</b>.
                </li>
              ))}
            </ul>
            <p className="text-[10px] text-amber-200/60 mt-1">
              NSE trades whole shares, so an allocation smaller than one share cannot be bought.
            </p>
          </div>
        )}
      </div>
    </div>
  )
}

function PnlRow({ pos, onRemove, onTopUp, busy }) {
  const up = pos.pnl_inr >= 0
  return (
    <div className="flex items-center justify-between py-2.5 border-b border-gray-800 last:border-0">
      <div>
        <p className="font-mono font-semibold text-sm">{labelOf(pos.ticker)}</p>
        <p className="text-xs text-gray-500">{pos.company_name}</p>
      </div>
      <div className="text-center">
        <p className="text-xs text-gray-500">Entry</p>
        <p className="font-mono text-sm">₹{pos.entry_price?.toLocaleString('en-IN')}</p>
      </div>
      <div className="text-center">
        <p className="text-xs text-gray-500">Current</p>
        <p className="font-mono text-sm">₹{pos.current_price?.toLocaleString('en-IN')}</p>
      </div>
      <div className="text-right">
        <p className={`font-semibold text-sm ${up?'text-green-400':'text-red-400'}`}>
          {up?'+':''}₹{pos.pnl_inr?.toLocaleString('en-IN', { minimumFractionDigits:2, maximumFractionDigits:2 })}
        </p>
        <p className={`text-xs ${up?'text-green-400':'text-red-400'}`}>
          {up?'+':''}{pos.pnl_pct?.toFixed(2)}%
        </p>
      </div>
      <div className="flex items-center gap-1 ml-2">
        {onTopUp && (
          <button onClick={() => onTopUp(pos.ticker)} disabled={busy} title="Buy more (raise this stock's share)"
            className="text-gray-600 hover:text-green-400 disabled:opacity-40">
            <Plus size={14}/>
          </button>
        )}
        {onRemove && (
          <button onClick={() => onRemove(pos.ticker)} disabled={busy} title="Sell & remove from simulation"
            className="text-gray-600 hover:text-red-400 disabled:opacity-40">
            <Trash2 size={13}/>
          </button>
        )}
      </div>
    </div>
  )
}

export default function Simulator() {
  const [storedTab, setTab] = usePersistentState('sim.tab', 'realtime')
  // A tab that no longer exists must not blank the page. The Build tab was
  // removed after shipping, so anyone who had it selected carries 'build' in
  // localStorage — without this guard the whole simulator rendered empty for
  // them, since no branch matched.
  const TABS = ['realtime', 'historic']
  const tab = TABS.includes(storedTab) ? storedTab : 'realtime'
  const qc = useQueryClient()

  // Realtime state — persisted so switching modules never loses your setup
  const [simName, setSimName]     = usePersistentState('sim.simName', '')
  const [rtHoldings, setRtHoldings] = usePersistentState('sim.rtHoldings', {})
  const [rtCapital, setRtCapital] = usePersistentState('sim.rtCapital', 100000)
  const [activeSimName, setActiveSimName] = usePersistentState('sim.activeSimName', '')

  // Historic state — persisted
  const [htHoldings, setHtHoldings] = usePersistentState('sim.htHoldings', {})
  const [startDate, setStartDate] = usePersistentState('sim.startDate', '2019-01-01')
  const [endDate, setEndDate]     = usePersistentState('sim.endDate', '2022-12-31')
  const [htCapital, setHtCapital] = usePersistentState('sim.htCapital', 100000)
  const [btResult, setBtResult]   = usePersistentState('sim.btResult', null)

  const { data: simList, isError: simListError, error: simListErr,
          refetch: refetchSimList, isFetching: simListFetching } = useQuery({ queryKey: ['simList'], queryFn: getSimulations })

  // activeSimName is persisted in localStorage, so it can outlive the simulation
  // it points at (e.g. the row is gone after a redeploy wiped the DB). Left
  // alone it wedges the panel on a sim that will never load — clear it instead.
  useEffect(() => {
    if (!activeSimName || !simList?.simulations) return
    if (!simList.simulations.some(s => s.name === activeSimName)) setActiveSimName('')
  }, [simList, activeSimName])

  const { data: pnlData, isLoading: pnlLoading, isError: pnlError, error: pnlErr,
          isFetching: pnlFetching, refetch: refetchPnl } = useQuery({
    queryKey: ['pnl', activeSimName],
    queryFn: () => getSimulationPnl(activeSimName),
    enabled: !!activeSimName,
    refetchInterval: 60000,
  })
  // P&L history (snapshots) for the value-over-time chart
  const { data: histData, isError: histError } = useQuery({
    queryKey: ['simHist', activeSimName],
    queryFn: () => getSimHistory(activeSimName),
    enabled: !!activeSimName,
    staleTime: 55000,
    refetchInterval: 60000,
  })

  const startMut = useMutation({
    mutationFn: startSimulation,
    onSuccess: (d) => { qc.invalidateQueries(['simList']); setActiveSimName(d.name) },
  })

  // Sharing is opt-in per simulation: the link only exists once the owner asks
  // for it, and the copied URL is the public page, not an API path.
  const [sharedLink, setSharedLink] = useState(null)
  const [sharedSim, setSharedSim] = useState(null)
  const [shareStopped, setShareStopped] = useState(false)
  const shareMut = useMutation({
    mutationFn: createShare,
    onSuccess: (d, simName) => {
      const url = `${window.location.origin}/s/${d.token}`
      setSharedLink(url); setSharedSim(simName); setShareStopped(false)
      // writeText returns a promise that rejects when the browser blocks the
      // clipboard; the link is shown on screen either way.
      try { navigator.clipboard?.writeText(url)?.catch(() => {}) } catch { /* clipboard may be blocked */ }
      trackEvent('portfolio_shared')
    },
  })

  // Stop sharing (19 Nov 2026): the share icon shows the existing link again,
  // and this ends it — the public page then shows nothing.
  const unshareMut = useMutation({
    mutationFn: revokeShare,
    onSuccess: () => { setSharedLink(null); setShareStopped(true) },
  })

  const deleteMut = useMutation({
    mutationFn: deleteSimulation,
    onSuccess: (_, deletedName) => { qc.invalidateQueries(['simList']); if (activeSimName === deletedName) setActiveSimName('') },
  })

  const btMut = useMutation({
    mutationFn: runBacktest,
    onSuccess: d => setBtResult(d),
  })

  // Buy/sell into a RUNNING simulation (books at today's live price)
  const [addTicker, setAddTicker] = useState('')
  const [addAmount, setAddAmount] = useState(10000)
  const addPosMut = useMutation({
    mutationFn: (ticker) => addSimPosition(activeSimName, ticker, Number(addAmount)),
    onSuccess: () => { setAddTicker(''); qc.invalidateQueries(['pnl', activeSimName]); refetchPnl() },
  })
  const removePosMut = useMutation({
    mutationFn: (ticker) => removeSimPosition(activeSimName, ticker),
    onSuccess: () => { qc.invalidateQueries(['pnl', activeSimName]); refetchPnl() },
  })
  const addPos = () => {
    if (!activeSimName || !addTicker || !addAmount) return
    const t = addTicker.toUpperCase()
    const full = (t.endsWith('.NS') || t.includes('=F') || t.startsWith('^') || t.endsWith('.BO')) ? t : `${t}.NS`
    addPosMut.mutate(full)
  }

  return (
    <div className="p-4 sm:p-6 space-y-6">
      <div className="flex items-center gap-4">
        <h1 className="text-2xl font-bold">Simulator</h1>
        <div className="flex bg-gray-800 rounded-lg p-1">
          {TABS.map(t => (
            <button key={t} onClick={() => setTab(t)}
              className={`px-4 py-1.5 rounded text-sm font-medium transition-colors capitalize ${
                tab===t ? 'bg-green-700 text-white' : 'text-gray-400 hover:text-gray-200'
              }`}>{t === 'realtime' ? 'Real-time' : 'Historic'}</button>
          ))}
        </div>
      </div>

      {tab === 'realtime' && (
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-6">
          {/* Start simulation */}
          <div className="card space-y-4">
            <h2 className="font-semibold">Start Paper Trade</h2>
            <div>
              <label className="label">Simulation name</label>
              <input className="input" placeholder="e.g. my_hdfc_bet" value={simName} onChange={e => setSimName(e.target.value)} />
            </div>
            <div>
              <label className="label">Capital (₹)</label>
              <input className="input" type="number" aria-label="Capital (₹)" value={rtCapital} onChange={e => setRtCapital(Number(e.target.value))} />
            </div>
            <div>
              <label className="label">Holdings</label>
              <HoldingsInput holdings={rtHoldings} setHoldings={setRtHoldings} capital={rtCapital} />
            </div>

            {/* Fills the form above — it does not build or start anything. The
                user still edits the weights and presses Start themselves,
                because choosing the weights is the part that teaches. */}
            <div>
              <StarterHelp amount={rtCapital} onFill={setRtHoldings} />
            </div>
            <button
              onClick={() => { trackEvent('simulation_started', { n_stocks: Object.keys(rtHoldings).length })
                               startMut.mutate({ name: simName, holdings: rtHoldings, initial_value: rtCapital }) }}
              disabled={startMut.isPending || !simName || Object.keys(rtHoldings).length === 0}
              className="btn-primary w-full">
              {startMut.isPending ? 'Starting...' : 'Start Simulation'}
            </button>
            {startMut.isError && <p className="text-red-400 text-xs">{String(startMut.error)}</p>}
          </div>

          {/* Active simulations. With none yet, a quiet panel as tall as
              the form beside it rather than a bare heading over nothing
              (18 Nov 2026 review). */}
          <div className="flex flex-col gap-3 min-w-0">
            <h2 className="font-semibold">Active Simulations</h2>
            {/* When the list cannot be read (signed out, API down) the quiet
                panel below still holds the height, and this says why it is
                empty: on its own it read as "you have no simulations" to
                someone who had several (27 Nov 2026). */}
            {simListError && !simList && (
              <LoadError error={simListErr} onRetry={refetchSimList} retrying={simListFetching}>
                Couldn't load your simulations right now. Try again in a minute.
              </LoadError>
            )}
            {!simList?.simulations?.length && (
              <div className="flex-1 min-h-[12rem] rounded-xl border border-dashed border-gray-800 bg-gray-900/30 flex flex-col items-center justify-center gap-2 p-4 text-center">
                <LineChartIcon size={28} className="text-gray-700" aria-hidden="true" />
                {simList && <p className="text-sm text-gray-500">No simulations yet. Start a paper trade to see it here.</p>}
              </div>
            )}
            {simList?.simulations?.map(s => (
              <div key={s.name}
                className={`card-sm cursor-pointer transition-colors ${activeSimName===s.name?'border-green-500':'hover:border-gray-600'}`}
                onClick={() => setActiveSimName(s.name)}>
                <div className="flex justify-between">
                  <span className="font-mono font-semibold text-green-400">{s.name}</span>
                  <div className="flex items-center gap-2 shrink-0">
                  <button onClick={e => { e.stopPropagation(); shareMut.mutate(s.name) }}
                    title="Get a public link to this portfolio"
                    aria-label={`Share ${s.name}`}
                    className="p-1.5 -m-1 rounded text-gray-600 hover:text-green-400"><Share2 size={13}/></button>
                  <button onClick={e => { e.stopPropagation(); deleteMut.mutate(s.name) }}
                    aria-label={`Delete ${s.name}`}
                    className="p-1.5 -m-1 rounded text-gray-600 hover:text-red-400"><Trash2 size={13}/></button>
                  </div>
                </div>
                <p className="text-xs text-gray-500 mt-1">₹{s.initial_value?.toLocaleString('en-IN')} · Started {s.started_at?.slice(0,10)}</p>
              </div>
            ))}

            {sharedLink && (
              <div className="card-sm border-green-800/50 bg-green-950/20">
                <p className="text-xs text-green-400 flex items-center gap-1.5">
                  <Check size={13}/> Public link copied
                </p>
                <p className="text-[11px] text-gray-400 font-mono break-all mt-1">{sharedLink}</p>
                <p className="text-[11px] text-gray-500 mt-1">
                  Anyone with this link sees the holdings and returns — never your
                  name, email or amounts.
                </p>
                <button onClick={() => unshareMut.mutate(sharedSim)} disabled={unshareMut.isPending}
                  className="btn-ghost text-xs mt-2">
                  {unshareMut.isPending ? 'Stopping…' : 'Stop sharing'}
                </button>
                {unshareMut.isError && <p className="text-[11px] text-red-400 mt-1" role="alert">Could not stop sharing. Try again.</p>}
              </div>
            )}
            {shareStopped && !sharedLink && (
              <p className="text-xs text-gray-400" role="status">Sharing stopped. The link no longer opens this portfolio.</p>
            )}
            {shareMut.isError && <p className="banner-error text-xs">{String(shareMut.error)}</p>}
            {/* A failed delete left the row in place with no word of why. */}
            {deleteMut.isError && (
              <p className="banner-error text-xs" role="alert">
                Couldn't delete {deleteMut.variables}: {String(deleteMut.error)}
              </p>
            )}

            {/* P&L display */}
            {activeSimName && (
              <div className="card space-y-4">
                <div className="flex justify-between items-center">
                  <h3 className="font-semibold">{activeSimName}</h3>
                  <button onClick={refetchPnl} className="p-1.5 hover:bg-gray-700 rounded transition-colors">
                    <RefreshCw size={13} className={pnlLoading ? 'animate-spin text-green-400' : 'text-gray-400'} />
                  </button>
                </div>
                {/* Only the loading flag was read, so a failed load left this card
                    as a name over nothing, and a failed one-minute refresh kept
                    showing the old value as the current one (27 Nov 2026). */}
                {pnlLoading ? <Spinner size="sm" /> : pnlError && !pnlData ? (
                  <LoadError error={pnlErr} onRetry={refetchPnl} retrying={pnlFetching}>
                    Couldn't load this simulation's value right now. Try again in a minute.
                  </LoadError>
                ) : pnlData && (
                  <>
                    {pnlError && (
                      <StaleNote onRetry={refetchPnl} retrying={pnlFetching}>
                        Couldn't refresh just now. These values are from the last refresh that worked.
                      </StaleNote>
                    )}
                    <div className="flex gap-4">
                      <div>
                        <p className="text-xs text-gray-500">Portfolio Value</p>
                        <p className="text-xl font-bold font-mono">₹{pnlData.current_value?.toLocaleString('en-IN')}</p>
                      </div>
                      <div>
                        <p className="text-xs text-gray-500">Total P&L</p>
                        <p className={`text-xl font-bold font-mono ${pnlData.total_pnl_inr>=0?'text-green-400':'text-red-400'}`}>
                          {pnlData.total_pnl_inr>=0?'+':''}₹{pnlData.total_pnl_inr?.toLocaleString('en-IN', {minimumFractionDigits:2,maximumFractionDigits:2})}
                        </p>
                        <p className={`text-xs ${pnlData.total_pnl_pct>=0?'text-green-400':'text-red-400'}`}>
                          {pnlData.total_pnl_pct>=0?'+':''}{pnlData.total_pnl_pct?.toFixed(2)}%
                        </p>
                      </div>
                    </div>

                    {/* The API has always split this figure into market movement
                        and dealing costs, and the page threw the split away. On
                        a two-day-old simulation the entire P&L is the cost of
                        opening the positions, which reads as "my stocks lost
                        money" unless it is attributed. */}
                    {pnlData.pnl_breakdown && Math.abs(pnlData.pnl_breakdown.costs_inr) >= 1 && (
                      <p className="text-xs text-gray-400 -mt-1">
                        Of that,{' '}
                        <span className={pnlData.pnl_breakdown.market_inr >= 0
                          ? 'text-green-400' : 'text-red-400'}>
                          &#8377;{Math.abs(pnlData.pnl_breakdown.market_inr).toFixed(0)}
                        </span>
                        {' '}is how your holdings moved and{' '}
                        <span className="text-gray-300">
                          &#8377;{Math.abs(pnlData.pnl_breakdown.costs_inr).toFixed(0)}
                        </span>
                        {' '}is what it cost to buy them.
                      </p>
                    )}

                    {/* Flat is not the same as broken. */}
                    {pnlData.market_note && (
                      <p className="text-xs text-gray-400 border-l-2 border-gray-700 pl-2.5 leading-relaxed">
                        {pnlData.market_note}
                      </p>
                    )}

                    {/* Portfolio value over time — builds as it auto-refreshes */}
                    {histData?.snapshots?.length > 1 ? (
                      <div>
                        <p className="text-xs text-gray-500 mb-1">Portfolio value over time<InfoTip k="backtest" /></p>
                        <ResponsiveContainer width="100%" height={150}>
                          <AreaChart data={histData.snapshots}>
                            <CartesianGrid strokeDasharray="3 3" stroke="#1f2937" />
                            <XAxis dataKey="at" stroke="#6b7280" fontSize={8} minTickGap={40}
                                   tickFormatter={t => (t?.slice(11,16) || t?.slice(5,10))} />
                            <YAxis stroke="#6b7280" fontSize={9} domain={['auto','auto']}
                                   tickFormatter={v => `₹${(v/1000).toFixed(0)}k`} />
                            <Tooltip contentStyle={{background:'#111827',border:'1px solid #374151',borderRadius:8}}
                                     formatter={v => [`₹${v.toLocaleString('en-IN')}`,'Value']} />
                            <ReferenceLine y={pnlData.initial_value} stroke="#6b7280" strokeDasharray="4 4"
                                           label={{value:'start',fill:'#6b7280',fontSize:8}} />
                            <Area type="monotone" dataKey="value"
                                  stroke={pnlData.total_pnl_inr>=0?'#22c55e':'#ef4444'}
                                  fill={pnlData.total_pnl_inr>=0?'#22c55e':'#ef4444'} fillOpacity={0.12} />
                          </AreaChart>
                        </ResponsiveContainer>
                      </div>
                    ) : histError && !histData ? (
                      // A failed history load read as "builds over time", a
                      // chart that would never arrive (27 Nov 2026).
                      <p className="text-xs text-red-400">
                        Couldn't load the value history right now. It tries again every minute.
                      </p>
                    ) : (
                      <p className="text-xs text-gray-600 italic">
                        Value chart builds as the simulation auto-refreshes (every 60s). Check back to watch it grow.
                      </p>
                    )}

                    {/* Per-stock P&L bar chart — immediate */}
                    {pnlData.positions?.length > 0 && (
                      <div>
                        <p className="text-xs text-gray-500 mb-1">Profit / loss by stock</p>
                        <ResponsiveContainer width="100%" height={Math.max(80, pnlData.positions.length * 32)}>
                          <BarChart data={pnlData.positions.map(p => ({ name: labelOf(p.ticker), pnl: p.pnl_inr }))}
                                    layout="vertical" margin={{ left: 10 }}>
                            <CartesianGrid strokeDasharray="3 3" stroke="#1f2937" />
                            <XAxis type="number" stroke="#6b7280" fontSize={9} tickFormatter={v => `₹${(v/1000).toFixed(1)}k`} />
                            <YAxis type="category" dataKey="name" stroke="#6b7280" fontSize={10} width={70} />
                            <Tooltip contentStyle={{background:'#111827',border:'1px solid #374151',borderRadius:8}}
                                     formatter={v => [`₹${v.toLocaleString('en-IN')}`,'P&L']} />
                            <ReferenceLine x={0} stroke="#6b7280" />
                            <Bar dataKey="pnl">
                              {pnlData.positions.map((p,i)=>(<Cell key={i} fill={p.pnl_inr>=0?'#22c55e':'#ef4444'} />))}
                            </Bar>
                          </BarChart>
                        </ResponsiveContainer>
                      </div>
                    )}

                    <div className="divide-y divide-gray-800">
                      {pnlData.positions?.map(p => (
                        <PnlRow key={p.ticker} pos={p}
                          onRemove={removePosMut.mutate} onTopUp={addPosMut.mutate}
                          busy={removePosMut.isPending || addPosMut.isPending} />
                      ))}
                    </div>

                    {/* Buy a stock into THIS running simulation, at today's price */}
                    <div className="border-t border-gray-800 pt-4 space-y-2">
                      <div className="flex items-center gap-2">
                        <Plus size={13} className="text-green-400" />
                        <p className="text-sm font-medium text-gray-200">Buy / top up in this simulation</p>
                        <span className="text-xs text-gray-500">· new stock, or type one you already hold to raise its share</span>
                      </div>
                      <div className="flex gap-2">
                        <input className="input flex-1" placeholder="Stock e.g. INFY"
                          value={addTicker} onChange={e => setAddTicker(e.target.value)}
                          onKeyDown={e => e.key === 'Enter' && addPos()} />
                        <div className="relative">
                          <span className="absolute left-2.5 top-1/2 -translate-y-1/2 text-sm text-gray-500">₹</span>
                          <input className="input w-32 pl-6" type="number" min="1" step="1000" placeholder="amount"
                            value={addAmount} onChange={e => setAddAmount(e.target.value)}
                            onKeyDown={e => e.key === 'Enter' && addPos()} />
                        </div>
                        <button onClick={addPos} disabled={addPosMut.isPending || !addTicker}
                          className="btn-primary flex items-center gap-1 whitespace-nowrap">
                          {addPosMut.isPending ? '...' : <><Plus size={14}/> Buy</>}
                        </button>
                      </div>
                      {/* Commodity quick-add */}
                      <div className="flex flex-wrap gap-1.5">
                        <span className="text-xs text-gray-500 self-center mr-1">Quick add:</span>
                        {COMMODITY_PICKS.map(c => (
                          <button key={c.ticker} disabled={addPosMut.isPending}
                            onClick={() => addPosMut.mutate(c.ticker)}
                            className="px-2 py-0.5 rounded text-xs bg-gray-800 text-amber-300 hover:bg-gray-700 border border-gray-700 disabled:opacity-40">
                            + {c.name}
                          </button>
                        ))}
                      </div>
                      {addPosMut.isError && <p className="text-red-400 text-xs">{String(addPosMut.error?.response?.data?.detail || addPosMut.error)}</p>}
                      {addPosMut.isSuccess && addPosMut.data?.note && <p className="text-green-400 text-xs">✓ {addPosMut.data.note}</p>}
                      {removePosMut.isError && <p className="text-red-400 text-xs">{String(removePosMut.error?.response?.data?.detail || removePosMut.error)}</p>}
                      {removePosMut.isSuccess && removePosMut.data?.note && <p className="text-gray-400 text-xs">↩ {removePosMut.data.note}</p>}
                      <p className="text-[11px] text-gray-600 leading-snug">
                        On any holding: <span className="text-green-500">+</span> buys more (raises its share) · 🗑 sells it,
                        locking in its realized P&amp;L. Other holdings are unaffected.
                      </p>
                    </div>
                  </>
                )}
              </div>
            )}
          </div>
        </div>
      )}

      {tab === 'historic' && (
        <div className="space-y-6">
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-6">
            <div className="card space-y-4">
              <h2 className="font-semibold">Backtest Setup</h2>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                <div>
                  <label className="label">Start date</label>
                  <input className="input" type="date" value={startDate} onChange={e => setStartDate(e.target.value)} />
                </div>
                <div>
                  <label className="label">End date</label>
                  <input className="input" type="date" value={endDate} onChange={e => setEndDate(e.target.value)} />
                </div>
              </div>
              <div>
                <label className="label">Capital (₹)</label>
                <input className="input" type="number" value={htCapital} onChange={e => setHtCapital(Number(e.target.value))} />
              </div>
              <div>
                <label className="label">Holdings</label>
                <HoldingsInput holdings={htHoldings} setHoldings={setHtHoldings} capital={htCapital} />
              </div>
              <button
                onClick={() => btMut.mutate({ holdings: htHoldings, start_date: startDate, end_date: endDate, initial_value: htCapital })}
                disabled={btMut.isPending || Object.keys(htHoldings).length === 0}
                className="btn-primary w-full">
                {btMut.isPending ? 'Running backtest...' : 'Run Backtest'}
              </button>
              {/* A failed run said nothing, and the previous run's figures (kept
                  across reloads) stayed beside it as if they were the answer. */}
              {btMut.isError && (
                <p className="text-red-400 text-xs" role="alert">
                  Couldn't run the backtest: {String(btMut.error)}
                  {btResult && <span className="block mt-0.5">The results shown are from your previous run.</span>}
                </p>
              )}
            </div>

            {/* Metrics */}
            {btResult && (
              <div className="col-span-2 space-y-4">
                <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
                  {[
                    ['Total Return', `${btResult.total_return_pct > 0 ? '+' : ''}${btResult.total_return_pct}%`, btResult.total_return_pct >= 0 ? 'text-green-400' : 'text-red-400', null],
                    ['Yearly growth', `${btResult.cagr_pct}%`, 'text-white', 'cagr'],
                    ['Sharpe', btResult.sharpe_ratio, 'text-white', 'sharpe'],
                    ['Worst drop', `${btResult.max_drawdown_pct}%`, 'text-red-400', 'max_drawdown'],
                    ['Sortino', btResult.sortino_ratio, 'text-white', 'sortino'],
                    ['Calmar', btResult.calmar_ratio, 'text-white', 'calmar'],
                    ['Bad-day loss', `${btResult.var_95_daily_pct}%`, 'text-red-400', 'var95'],
                    ['Up days', `${btResult.win_days_pct}%`, 'text-white', 'win_days'],
                  ].map(([l, v, c, tip]) => (
                    <div key={l} className="card-sm">
                      <p className="stat-label">{l}{tip && <InfoTip k={tip} />}</p>
                      <p className={`stat-value ${c}`}>{v ?? '—'}</p>
                    </div>
                  ))}
                </div>

                {btResult.benchmark && (
                  <div className="card-sm">
                    <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
                      <div><p className="stat-label">Beat the index by<InfoTip k="alpha" /></p>
                        <p className={`stat-value ${btResult.benchmark.alpha>=0?'text-green-400':'text-red-400'}`}>
                          {btResult.benchmark.alpha>0?'+':''}{btResult.benchmark.alpha}%
                        </p>
                      </div>
                      <div><p className="stat-label">Nifty Return</p><p className="stat-value">{btResult.benchmark.nifty_total_return}%</p></div>
                      <div><p className="stat-label">Nifty Sharpe</p><p className="stat-value">{btResult.benchmark.nifty_sharpe}</p></div>
                      <div>
                        <p className="stat-label">Statistical Significance</p>
                        <p className={`text-sm font-semibold mt-1 ${btResult.significance_test?.alpha_significant?'text-green-400':'text-yellow-400'}`}>
                          {btResult.significance_test?.alpha_significant ? '✓ Significant (p<0.05)' : '✗ Not significant'}
                        </p>
                        <p className="text-xs text-gray-500">p={btResult.significance_test?.p_value}</p>
                      </div>
                    </div>
                  </div>
                )}

                {btResult.overfitting_warning && (
                  <div className="border border-yellow-700 bg-yellow-900/20 rounded-lg p-3">
                    <p className="text-yellow-400 text-sm font-semibold">⚠️ Overfitting Warning</p>
                    <p className="text-yellow-300/70 text-xs mt-1">
                      Out-of-sample Sharpe is less than 50% of in-sample Sharpe. Results may not generalise.
                    </p>
                  </div>
                )}
              </div>
            )}
          </div>

          {/* Chart */}
          {btResult?.portfolio_chart && (
            <div className="card">
              <h3 className="font-semibold mb-4">Portfolio Value vs Nifty 50</h3>
              <ResponsiveContainer width="100%" height={300}>
                <LineChart>
                  <CartesianGrid strokeDasharray="3 3" stroke="#1f2937" />
                  <XAxis dataKey="date" tick={{ fontSize:10, fill:'#6b7280' }} />
                  <YAxis tick={{ fontSize:10, fill:'#6b7280' }} width={70}
                    tickFormatter={v => `₹${(v/1000).toFixed(0)}k`} />
                  <Tooltip contentStyle={{ background:'#111827', border:'1px solid #374151', borderRadius:'8px' }}
                    formatter={v => [`₹${v?.toLocaleString('en-IN')}`, '']} />
                  <Legend />
                  <Line data={btResult.portfolio_chart} type="monotone" dataKey="value"
                    name="Portfolio" stroke="#22c55e" dot={false} strokeWidth={2} />
                  {btResult.benchmark?.nifty_chart && (
                    <Line data={btResult.benchmark.nifty_chart} type="monotone" dataKey="value"
                      name="Nifty 50" stroke="#6b7280" dot={false} strokeWidth={1.5} strokeDasharray="4 4" />
                  )}
                </LineChart>
              </ResponsiveContainer>
            </div>
          )}

          {/* In/out of sample */}
          {btResult && (
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              {[btResult.in_sample, btResult.out_of_sample].map(s => s && (
                <div key={s.label} className="card-sm">
                  <p className="text-xs text-gray-500 mb-1">{s.label}</p>
                  <p className="text-xs text-gray-400">{s.period}</p>
                  <div className="flex gap-4 mt-2">
                    <div><p className="stat-label">Sharpe</p><p className="text-lg font-bold font-mono">{s.sharpe}</p></div>
                    <div><p className="stat-label">CAGR</p><p className="text-lg font-bold font-mono">{s.cagr}%</p></div>
                    <div><p className="stat-label">Max DD</p><p className="text-lg font-bold font-mono text-red-400">{s.max_drawdown}%</p></div>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* Coach the ACTIVE simulation. Weights come from the live position
          values, so suggestions reflect what the portfolio has drifted to
          rather than what it was bought at. */}
      {/* Cash stated before any buy. Otherwise a user has to infer whether the
          amount they type adds new capital or spends what is already there. */}
      {pnlData && pnlData.cash != null && (
        <p className="text-xs text-gray-400 -mt-2">
          Cash available: <span className="font-mono text-gray-200">
            ₹{Number(pnlData.cash).toLocaleString('en-IN')}</span>
          <span className="text-gray-600"> · a top-up adds new capital; selling returns cash here</span>
        </p>
      )}

      {pnlData?.positions?.length >= 2 && (
        <PortfolioCoach
          holdings={Object.fromEntries(
            pnlData.positions.map(p => [p.ticker, p.allocation_pct ?? p.current_value]))}
          initialValue={pnlData.initial_value || 100000}
          horizonMonths={12}
          currentReturnPct={pnlData.total_pnl_pct}
          daysHeld={pnlData.days_running}
          focus="live"
        />
      )}

      {/* One specific event, rather than a distribution over all of them. The
          Monte Carlo page says what might happen; this says where it would
          land. Both matter, and neither replaces the other. */}
      {pnlData?.positions?.length >= 2 && (
        <ErrorBoundary name="scenario test">
          <ShockLab
            holdings={Object.fromEntries(
              pnlData.positions.map(p => [p.ticker, p.allocation_pct ?? p.current_value]))}
            initialValue={pnlData.current_value || pnlData.initial_value || 100000}
          />
        </ErrorBoundary>
      )}

      <Methodology tool="realtime_simulator" />
    </div>
  )
}
