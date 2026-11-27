// The saved Portfolio (GET /portfolio) as a basket to compare: its tickers, and
// the weight of each in what the user holds today.
//
// Since 27 Nov 2026 a holding with no live price has current_value null and is
// listed in `unpriced` (portfolio_tracker.get_portfolio). StrategyCompare built
// the weights as (h.current_value / total) * 100, and in JavaScript null / total
// is 0, so that holding went to the server as 0% and the "Your portfolio" row
// measured a portfolio the user does not hold (AGENTS.md rule 7: a missing
// value is never filled with zero). Today's weights are then unknown, so
// `weights` is null and `unpriced` names the holdings that made it so.
//
// Lots of one stock are added together. Object.fromEntries kept only the last
// lot, so a stock bought twice was weighted by its newest lot alone.

// A holding's current value, or null when it has none. Number(null) is 0, so
// a missing value is caught before it is converted.
function valueOf(holding) {
  const v = holding?.current_value
  if (v === null || v === undefined || v === '') return null
  const n = Number(v)
  return Number.isFinite(n) && n >= 0 ? n : null
}

export function portfolioBasket(pf) {
  const holdings = (pf?.holdings || []).filter(h => h?.ticker != null && h.ticker !== '')
  const tickers = [...new Set(holdings.map(h => String(h.ticker)))]
  const unpriced = new Set((pf?.unpriced || []).map(String))
  const value = {}
  for (const h of holdings) {
    const ticker = String(h.ticker)
    const v = valueOf(h)
    if (v === null) unpriced.add(ticker)
    else value[ticker] = (value[ticker] || 0) + v
  }
  const total = Object.values(value).reduce((sum, v) => sum + v, 0)
  const weights = unpriced.size === 0 && total > 0
    ? Object.fromEntries(tickers.map(t => [t, (value[t] / total) * 100]))
    : null
  return { tickers, weights, unpriced: [...unpriced] }
}

// The body for POST /strategy/compare. With no weights the key is left out,
// not sent as null: axios sends a null key as written, and the server typed
// current_weights `dict = None`, which pydantic answers with a 422 ("Input
// should be a valid dictionary"). So one unpriced holding stopped the whole
// comparison instead of leaving out only the "Your portfolio" row (review
// round 3, 27 Nov 2026; MVORequest had the same trap, see Optimizer.jsx).
export function compareBody(tickers, weights) {
  return weights ? { tickers, current_weights: weights } : { tickers }
}
