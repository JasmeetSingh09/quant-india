// Run: cd frontend && npm test   (plain node --test; no test packages needed)
//
// The "Your portfolio" row in Advanced > Methods is measured on the weights
// StrategyCompare sends. Until 27 Nov 2026 a holding with no live price
// (current_value null) was sent as 0%, so the row described a portfolio the
// user does not hold, with no note (review round 2). The round 2 fix then sent
// current_weights null, which the server refused with a 422, so no method was
// compared at all (review round 3); the body tests below check the wire.
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import axios from 'axios'
import { compareBody, portfolioBasket } from './portfolioWeights.js'

// GET /portfolio as portfolio_tracker.get_portfolio returns it, trimmed to the
// fields the basket reads.
const priced = (ticker, current_value) => ({ ticker, current_value, status: 'profit' })
const noPrice = ticker => ({ ticker, current_value: null, allocation_pct: null, status: 'price_unavailable' })

const sum = weights => Object.values(weights).reduce((a, v) => a + v, 0)
const close = (a, b) => Math.abs(a - b) < 1e-9

test('every holding priced: weights by current value, adding up to 100', () => {
  const pf = {
    holdings: [priced('INFY.NS', 60000), priced('TCS.NS', 40000), priced('HDFCBANK.NS', 100000)],
    unpriced: [], total_current_value: 200000,
  }
  const b = portfolioBasket(pf)
  assert.deepEqual(b.tickers, ['INFY.NS', 'TCS.NS', 'HDFCBANK.NS'])
  assert.deepEqual(b.unpriced, [])
  assert.ok(close(b.weights['INFY.NS'], 30) && close(b.weights['TCS.NS'], 20) && close(b.weights['HDFCBANK.NS'], 50), b.weights)
  assert.ok(close(sum(b.weights), 100))
})

test('a holding with no live price: no current weights at all, never 0% for it', () => {
  // The reported case: HDFCBANK's quote failed on the last /portfolio fetch.
  const pf = {
    holdings: [priced('INFY.NS', 60000), priced('TCS.NS', 40000), noPrice('HDFCBANK.NS')],
    unpriced: ['HDFCBANK.NS'], total_current_value: 100000,
  }
  const b = portfolioBasket(pf)
  assert.equal(b.weights, null, 'the old formula sent {INFY: 60, TCS: 40, HDFCBANK: 0}')
  assert.deepEqual(b.unpriced, ['HDFCBANK.NS'])
  // The methods are still compared on everything the user holds: they need
  // price history, not today's price.
  assert.deepEqual(b.tickers, ['INFY.NS', 'TCS.NS', 'HDFCBANK.NS'])
})

test('a null current_value counts as unpriced even when `unpriced` does not list it', () => {
  const b = portfolioBasket({ holdings: [priced('A.NS', 10), priced('B.NS', 10), { ticker: 'C.NS', current_value: null }] })
  assert.equal(b.weights, null)
  assert.deepEqual(b.unpriced, ['C.NS'])
  for (const missing of [undefined, '', 'n/a', NaN, Infinity]) {
    const r = portfolioBasket({ holdings: [priced('A.NS', 10), priced('B.NS', 10), { ticker: 'C.NS', current_value: missing }] })
    assert.equal(r.weights, null, String(missing))
  }
})

test('no holding priced (totals null): no weights, every holding named', () => {
  const pf = {
    holdings: [noPrice('A.NS'), noPrice('B.NS'), noPrice('C.NS')],
    unpriced: ['A.NS', 'B.NS', 'C.NS'], total_current_value: null,
  }
  const b = portfolioBasket(pf)
  assert.equal(b.weights, null)
  assert.deepEqual(b.unpriced, ['A.NS', 'B.NS', 'C.NS'])
})

test('two lots of one stock are added together, and the stock is listed once', () => {
  const pf = { holdings: [priced('INFY.NS', 30000), priced('TCS.NS', 40000), priced('INFY.NS', 30000), priced('SBIN.NS', 0.0001)] }
  const b = portfolioBasket(pf)
  assert.deepEqual(b.tickers, ['INFY.NS', 'TCS.NS', 'SBIN.NS'])
  assert.ok(close(b.weights['INFY.NS'] + b.weights['TCS.NS'] + b.weights['SBIN.NS'], 100))
  assert.ok(b.weights['INFY.NS'] > b.weights['TCS.NS'], 'Object.fromEntries kept only the last INFY lot (30k of 60k)')
})

test('one lot priced and another lot of the same stock not: its value is unknown', () => {
  const pf = { holdings: [priced('INFY.NS', 30000), noPrice('INFY.NS'), priced('TCS.NS', 40000), priced('SBIN.NS', 5000)], unpriced: ['INFY.NS'] }
  const b = portfolioBasket(pf)
  assert.equal(b.weights, null)
  assert.deepEqual(b.unpriced, ['INFY.NS'])
})

test('nothing loaded yet, or an empty portfolio: no tickers, no weights', () => {
  for (const pf of [undefined, null, {}, { holdings: [] }]) {
    assert.deepEqual(portfolioBasket(pf), { tickers: [], weights: null, unpriced: [] }, JSON.stringify(pf))
  }
})

// The JSON axios puts on the wire for a body: the library api.js uses, with a
// test adapter in place of the network.
async function wireBody(body) {
  let sent
  const client = axios.create({
    adapter: async config => {
      sent = config.data
      return { data: {}, status: 200, statusText: 'OK', headers: {}, config }
    },
  })
  await client.post('/strategy/compare', body)
  return JSON.parse(sent)
}

test('weights unknown: the compare body leaves current_weights out, never null', async () => {
  // The reported case, from GET /portfolio to the body on the wire.
  const pf = {
    holdings: [priced('INFY.NS', 60000), priced('TCS.NS', 40000), noPrice('HDFCBANK.NS')],
    unpriced: ['HDFCBANK.NS'], total_current_value: 100000,
  }
  const b = portfolioBasket(pf)
  const sent = await wireBody(compareBody(b.tickers, b.weights))
  assert.deepEqual(sent, { tickers: ['INFY.NS', 'TCS.NS', 'HDFCBANK.NS'] },
    'current_weights null was a 422 for the whole comparison')
  // axios does send a null key as written, which is why none may be built.
  assert.deepEqual(await wireBody({ tickers: b.tickers, current_weights: null }),
    { tickers: b.tickers, current_weights: null })
  for (const none of [null, undefined]) {
    assert.deepEqual(compareBody(['A.NS', 'B.NS', 'C.NS'], none), { tickers: ['A.NS', 'B.NS', 'C.NS'] })
  }
})

test("every holding priced: the compare body carries today's weights", async () => {
  const pf = { holdings: [priced('INFY.NS', 60000), priced('TCS.NS', 40000), priced('HDFCBANK.NS', 100000)], unpriced: [] }
  const b = portfolioBasket(pf)
  const sent = await wireBody(compareBody(b.tickers, b.weights))
  assert.deepEqual(Object.keys(sent), ['tickers', 'current_weights'])
  assert.deepEqual(sent.tickers, ['INFY.NS', 'TCS.NS', 'HDFCBANK.NS'])
  assert.ok(close(sent.current_weights['INFY.NS'], 30) && close(sent.current_weights['HDFCBANK.NS'], 50), sent)
})

test('StrategyCompare builds its weights with portfolioBasket, not from current_value directly', () => {
  const src = readFileSync(new URL('../components/StrategyCompare.jsx', import.meta.url), 'utf8')
  assert.match(src, /portfolioBasket\(/)
  assert.doesNotMatch(src, /current_value\s*\//, 'current_value / total turns a missing price into 0%')
  // It names the holdings it could not weigh, and a failed load is not shown
  // as an empty portfolio ("has 0").
  assert.match(src, /unpriced\.length > 0/)
  assert.match(src, /<LoadError[^>]*pfError/)
  // The Compare button sends compareBody(...), never current_weights as is.
  assert.match(src, /run\.mutate\(compareBody\(/)
  assert.doesNotMatch(src, /current_weights\s*:/, 'an explicit current_weights null was a 422')
})
