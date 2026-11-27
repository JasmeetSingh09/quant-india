// Run: cd frontend && npm test   (plain node --test; no test packages needed)
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { queryString, withQuery } from './query.js'

// What the server gets back. Starlette splits the query on "&" and decodes each
// side the way URLSearchParams does ("+" is a space, %XX is UTF-8), and
// new URL() is the parser the browser runs on every request URL.
const readBack = url => [...new URL(url, 'http://localhost').searchParams]

// Real tickers and things people type into the search box.
const AWKWARD = [
  'M&M.NS',          // Mahindra & Mahindra: the reported bug
  '^NSEI',           // Nifty 50 index
  'BAJAJ-AUTO.NS',
  'tata motors',     // spaces
  ' padded ',
  'R&D',
  'Q#1',             // "#" would start a fragment and drop the rest
  'A+B',             // "+" would arrive as a space
  'x=y',
  'a/b',
  '50%',
  '%26',             // already looks encoded: must still arrive as typed
  "O'Neil (UK)!",
  'café ₹ 日本',      // unicode
  '😀',
  '?&=#+/',
]

test('M&M.NS goes out as one ticker, not ticker=M plus a stray parameter', () => {
  assert.equal(withQuery('/stock/price', { ticker: 'M&M.NS' }), '/stock/price?ticker=M%26M.NS')
  assert.deepEqual(readBack('/stock/price?ticker=M%26M.NS'), [['ticker', 'M&M.NS']])
})

test('every awkward value arrives exactly as typed, next to the other parameters', () => {
  for (const value of AWKWARD) {
    const url = withQuery('/stock/news', { ticker: value, days_back: 7 })
    assert.deepEqual(readBack(url), [['ticker', value], ['days_back', '7']], url)
  }
})

test('the characters that broke URLs are percent-encoded', () => {
  const cases = {
    '^NSEI': '%5ENSEI',
    'tata motors': 'tata%20motors',
    'R&D': 'R%26D',
    'Q#1': 'Q%231',
    'A+B': 'A%2BB',
    'x=y': 'x%3Dy',
    'a/b': 'a%2Fb',
    '50%': '50%25',
    'café': 'caf%C3%A9',
    '₹': '%E2%82%B9',
  }
  for (const [value, encoded] of Object.entries(cases)) {
    assert.equal(queryString({ q: value }), '?q=' + encoded, value)
  }
})

test('the browser sends the URL as built: nothing is cut off or re-encoded', () => {
  for (const value of AWKWARD) {
    if (value.includes("'")) continue   // the URL parser turns ' into %27: same value, different bytes
    const url = withQuery('/stock/search', { q: value, exchange: 'NSE' })
    const parsed = new URL(url, 'http://localhost')
    assert.equal(parsed.pathname + parsed.search, url)
    assert.equal(parsed.hash, '')
  }
})

test('undefined and null are left out, so the server default applies', () => {
  assert.equal(queryString({ cycle: undefined, n_trials: null }), '')
  assert.equal(withQuery('/factors/inputs', { ticker: 'TCS.NS', cycle: undefined }), '/factors/inputs?ticker=TCS.NS')
  assert.equal(withQuery('/stock/price', { ticker: null }), '/stock/price')
  assert.equal(withQuery('/x', {}), '/x')
  assert.equal(withQuery('/x'), '/x')
  assert.equal(queryString(null), '')
})

test('empty strings, zero, false and NaN are still sent, as before', () => {
  assert.equal(queryString({ q: '', limit: 0, full: false, n_trials: NaN }), '?q=&limit=0&full=false&n_trials=NaN')
})

test('numbers and booleans are written as the old template strings wrote them', () => {
  for (const value of [0, 7, 21, 0.2, -1.5, 1e21, 365, true, false]) {
    assert.equal(queryString({ v: value }), `?v=${encodeURIComponent(`${value}`)}`)
  }
  assert.equal(queryString({ start: '2019-01-01', fraction: 0.2 }), '?start=2019-01-01&fraction=0.2')
})

test('names are kept exactly and in the order given', () => {
  assert.equal(
    withQuery('/stock/intraday', { ticker: 'TCS.NS', interval: '5m', period: '1d' }),
    '/stock/intraday?ticker=TCS.NS&interval=5m&period=1d')
  assert.equal(queryString({ days_back: 7, min_days: 21, top_fraction: 0.2 }), '?days_back=7&min_days=21&top_fraction=0.2')
})

test('keys are encoded too', () => {
  assert.deepEqual(readBack(withQuery('/x', { 'a&b': 1 })), [['a&b', '1']])
})

test('a path that already has a query string gets "&", not a second "?"', () => {
  assert.equal(withQuery('/x?a=1', { b: 'M&M.NS' }), '/x?a=1&b=M%26M.NS')
})

test('a comma-joined list stays one parameter', () => {
  const url = withQuery('/stock/compare', { tickers: ['M&M.NS', 'TCS.NS'].join(','), period: '1y' })
  assert.equal(url, '/stock/compare?tickers=M%26M.NS%2CTCS.NS&period=1y')
  assert.deepEqual(readBack(url), [['tickers', 'M&M.NS,TCS.NS'], ['period', '1y']])
})

test('the params object is not changed', () => {
  const params = { ticker: 'M&M.NS', cycle: undefined }
  withQuery('/x', params)
  assert.deepEqual(params, { ticker: 'M&M.NS', cycle: undefined })
})
