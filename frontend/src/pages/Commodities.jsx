import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { getAllCommodities, getCommodityHistory } from '../api'
import Spinner from '../components/Spinner'
import { LoadError, LoadEmpty, StaleNote } from '../components/LoadState'
import { AreaChart, Area, XAxis, YAxis, Tooltip, ResponsiveContainer, CartesianGrid } from 'recharts'
import { TrendingUp, TrendingDown } from 'lucide-react'

const CATEGORIES = [
  { key: 'precious_metals', label: 'Precious Metals' },
  { key: 'energy',          label: 'Energy'          },
  { key: 'base_metals',     label: 'Base Metals'     },
  { key: 'agricultural',    label: 'Agricultural'    },
  { key: 'india_etf',       label: 'India ETFs'     },
]

function CommodityCard({ c, onClick, selected }) {
  const up = c.change_pct >= 0
  // One commodity's quote can fail while the rest load: it arrives with an
  // error and no price, and used to draw "$" over a red "%" (27 Nov 2026).
  const missing = c.price == null
  // The India ETFs quote in rupees ("INR/unit") and carry no price_inr, so the
  // dollar fallback below showed a rupee price with a "$" in front of it.
  const inRupees = c.unit?.startsWith('INR')
  return (
    <button onClick={onClick}
      className={`card-sm text-left w-full transition-all ${selected ? 'border-green-500 bg-green-900/10' : 'hover:border-gray-600'}`}>
      <p className="text-sm font-semibold">{c.name}</p>
      <p className="text-xs text-gray-500">{c.unit}</p>
      {missing ? (
        <p className="mt-2 text-xs text-gray-500">Price not available right now</p>
      ) : (
        /* Price, then the day's change on its own line: side by side, a long
            rupee price pushed the change across the card edge (18 Nov 2026). */
        <div className="mt-2 min-w-0">
          <p className="font-mono text-lg font-medium tabular-nums break-words">
            {c.price_inr ? `₹${c.price_inr?.toLocaleString('en-IN')}`
              : inRupees ? `₹${c.price.toLocaleString('en-IN')}`
              : `$${c.price.toFixed(3)}`}
          </p>
          <p className="mt-0.5 flex flex-wrap items-baseline gap-x-2 text-xs">
            <span className={`font-mono font-medium ${up?'text-green-400':'text-red-400'}`}>
              {up?'+':''}{c.change_pct?.toFixed(2)}%
            </span>
            {c.price_inr && <span className="font-mono text-gray-500">${c.price?.toFixed(2)}</span>}
          </p>
        </div>
      )}
    </button>
  )
}

function PriceChart({ commodityKey }) {
  const [period, setPeriod] = useState('3mo')
  const { data, isLoading, isError, error, refetch, isFetching } = useQuery({
    queryKey: ['comHistory', commodityKey, period],
    queryFn: () => getCommodityHistory(commodityKey, period),
    enabled: !!commodityKey,
  })
  const periods = ['1mo','3mo','6mo','1y','2y']
  const chartData = data?.history?.map(h => ({ date: h.date.slice(5), price: h.close })) || []

  return (
    <div className="card">
      <div className="flex items-center justify-between mb-4">
        <h3 className="font-semibold">{data?.name || commodityKey} Price Chart</h3>
        <div className="flex gap-1">
          {periods.map(p => (
            <button key={p} onClick={() => setPeriod(p)}
              className={`px-2 py-1 text-xs rounded ${period===p?'bg-green-700 text-white':'bg-gray-800 text-gray-400 hover:bg-gray-700'}`}>
              {p}
            </button>
          ))}
        </div>
      </div>
      {/* A failed or empty history drew bare axes with no line (27 Nov 2026). */}
      {isLoading ? <Spinner size="sm" /> : isError && !data ? (
        <LoadError error={error} onRetry={refetch} retrying={isFetching}>
          {/* The server's 404 "No historical data returned" is about this
              period, so offer another one, as the stock chart does. */}
          Couldn't load this price history. Try again, or pick another period.
        </LoadError>
      ) : chartData.length === 0 ? (
        <LoadEmpty>No price history for this period.</LoadEmpty>
      ) : (
        <ResponsiveContainer width="100%" height={250}>
          <AreaChart data={chartData}>
            <defs>
              <linearGradient id="cGrad" x1="0" y1="0" x2="0" y2="1">
                <stop offset="5%"  stopColor="#22c55e" stopOpacity={0.3}/>
                <stop offset="95%" stopColor="#22c55e" stopOpacity={0}/>
              </linearGradient>
            </defs>
            <CartesianGrid strokeDasharray="3 3" stroke="#1f2937" />
            <XAxis dataKey="date" tick={{ fontSize:10, fill:'#6b7280' }} />
            <YAxis tick={{ fontSize:10, fill:'#6b7280' }} width={60} />
            <Tooltip contentStyle={{ background:'#111827', border:'1px solid #374151', borderRadius:'8px' }}
              labelStyle={{ color:'#9ca3af' }} itemStyle={{ color:'#22c55e' }} />
            <Area type="monotone" dataKey="price" stroke="#22c55e" fill="url(#cGrad)" strokeWidth={2} dot={false} />
          </AreaChart>
        </ResponsiveContainer>
      )}
    </div>
  )
}

export default function Commodities() {
  const [selectedCat, setSelectedCat] = useState('precious_metals')
  const [selectedKey, setSelectedKey] = useState('gold')

  const { data, isLoading, isError, error, refetch, isFetching } = useQuery({
    queryKey: ['allCommodities'],
    queryFn: getAllCommodities,
    refetchInterval: 120000,
  })

  const catData = data?.categories?.[selectedCat] || []

  return (
    <div className="p-4 sm:p-6 space-y-6">
      <div className="flex items-center justify-between">
        <h1 className="text-2xl font-bold">Commodities</h1>
        {data?.usd_inr_rate ? (
          // container-type off: .card-sm is a size container, which in this
          // flex row ignored its own text and drew the chip past the edge.
          <div className="card-sm [container-type:normal] shrink-0 flex items-center gap-3">
            <span className="text-gray-500 text-sm">USD/INR</span>
            <span className="font-mono font-bold text-lg">₹{data.usd_inr_rate}</span>
          </div>
        ) : data && (
          // No rate, no rupee prices: the server used to fill in a fixed 84.0
          // and convert every price at it (27 Nov 2026). The cards then show
          // the dollar quote, so say why.
          <p role="status" className="text-xs text-amber-400 text-right max-w-[26ch]">
            Couldn't fetch the USD/INR rate, so international prices are in dollars.
          </p>
        )}
      </div>

      {/* Category tabs */}
      <div className="flex gap-2 flex-wrap">
        {CATEGORIES.map(c => (
          <button key={c.key} onClick={() => { setSelectedCat(c.key); setSelectedKey(null) }}
            className={`px-4 py-2 rounded-lg text-sm font-medium transition-colors ${
              selectedCat===c.key ? 'bg-green-700 text-white' : 'bg-gray-800 text-gray-400 hover:bg-gray-700'
            }`}>
            {c.label}
          </button>
        ))}
      </div>

      {/* Only the loading flag was read (27 Nov 2026): a failed fetch left an
          empty grid under the tabs. A failed two-minute refresh keeps the last
          prices, so they are marked as earlier ones rather than passed off as
          current. */}
      {isLoading ? <Spinner /> : isError && !data ? (
        <LoadError error={error} onRetry={refetch} retrying={isFetching}>
          Couldn't load commodity prices right now. Try again in a minute.
        </LoadError>
      ) : (
        <>
          {isError && (
            <StaleNote onRetry={refetch} retrying={isFetching}>
              Couldn't refresh prices just now. These are the last ones that loaded.
            </StaleNote>
          )}
          {catData.length === 0 ? (
            <LoadEmpty>No prices to show for this category right now.</LoadEmpty>
          ) : (
            <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
              {catData.map(c => (
                <CommodityCard key={c.key} c={c} selected={selectedKey===c.key}
                  onClick={() => setSelectedKey(c.key)} />
              ))}
            </div>
          )}
          {selectedKey && <PriceChart commodityKey={selectedKey} />}
        </>
      )}
    </div>
  )
}
