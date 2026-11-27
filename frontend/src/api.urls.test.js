// Guards for the URL encoding in api.js (27 Nov 2026). Until then most calls
// pasted the ticker straight into the URL, so "M&M.NS" went out as ticker=M
// plus a stray parameter and price, metrics and news failed or showed the wrong
// stock.
//  1. A scan of api.js's source: fails if a value goes into a URL unencoded.
//  2. The real api.js, loaded offline: every request URL is caught before it
//     would leave the machine and read back the way the server reads it.
// Run: cd frontend && npm test   (plain node --test; no test packages needed)
import { test, describe, before, after } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import * as nodeModule from 'node:module'
import axios from 'axios'

const API_JS = new URL('./api.js', import.meta.url)

// ── 1. Scan ──────────────────────────────────────────────────────────────────
// Just enough of a JavaScript lexer for api.js: it skips comments, quoted
// strings and regex literals, and collects every template literal (nested ones
// too) with the code inside each ${...}, plus every quoted string and the
// characters either side of it.
function scan(src) {
  const templates = []
  const strings = []
  const lineAt = at => src.slice(0, at).split('\n').length

  // Reads code from `at`; inside a ${...} it stops at the closing brace.
  function code(at, inside) {
    let depth = 0
    let prev = ''   // last character that is not a space: a regex or a division?
    let j = at
    while (j < src.length) {
      const c = src[j]
      const next = src[j + 1]
      if (c === '/' && next === '/') { const e = src.indexOf('\n', j); j = e < 0 ? src.length : e; continue }
      if (c === '/' && next === '*') { const e = src.indexOf('*/', j + 2); j = e < 0 ? src.length : e + 2; continue }
      if (c === '"' || c === "'") { j = quoted(j, prev); prev = 'x'; continue }
      if (c === '`') { j = template(j); prev = 'x'; continue }
      if (c === '/' && (prev === '' || '([{,;:=!&|?+-*%<>~^'.includes(prev))) { j = regex(j); prev = 'x'; continue }
      if (c === '{') depth++
      else if (c === '}') {
        if (inside && depth === 0) return j
        depth--
      }
      if (!/\s/.test(c)) prev = c
      j++
    }
    return j
  }

  function quoted(at, before) {
    const q = src[at]
    let j = at + 1
    while (j < src.length && src[j] !== q && src[j] !== '\n') j += src[j] === '\\' ? 2 : 1
    let k = j + 1
    while (src[k] === ' ' || src[k] === '\t') k++
    strings.push({ line: lineAt(at), text: src.slice(at + 1, j), before, after: src[k] ?? '' })
    return j + 1
  }

  function regex(at) {
    let j = at + 1
    let inClass = false
    while (j < src.length && src[j] !== '\n') {
      const c = src[j]
      if (c === '\\') { j += 2; continue }
      if (c === '[') inClass = true
      else if (c === ']') inClass = false
      else if (c === '/' && !inClass) break
      j++
    }
    j++
    while (/[a-z]/i.test(src[j] ?? '')) j++
    return j
  }

  function template(at) {
    const t = { line: lineAt(at), quasis: [''], exprs: [] }
    templates.push(t)
    let j = at + 1
    while (j < src.length) {
      const c = src[j]
      if (c === '\\') { t.quasis[t.quasis.length - 1] += src.slice(j, j + 2); j += 2; continue }
      if (c === '`') return j + 1
      if (c === '$' && src[j + 1] === '{') {
        const end = code(j + 2, true)
        t.exprs.push(src.slice(j + 2, end).trim())
        t.quasis.push('')
        j = end + 1
        continue
      }
      t.quasis[t.quasis.length - 1] += c
      j++
    }
    return j
  }

  code(0, false)
  return { templates, strings }
}

// True only for `encodeURIComponent(...)` as the whole expression, so
// `encodeURIComponent(a) + b` does not pass.
function isEncoded(expr) {
  const m = /^encodeURIComponent\(([\s\S]*)\)$/.exec(expr)
  if (!m) return false
  let depth = 0
  for (const ch of m[1]) {
    if (ch === '(') depth++
    else if (ch === ')' && --depth < 0) return false
  }
  return depth === 0
}

// Three ways a raw value reaches a URL:
//  - `?name=${x}` or `&name=${x}` in any template literal;
//  - any ${x} in a template literal that starts with "/" (a URL path);
//  - a URL-looking string joined with "+" ('/stock/price?ticker=' + t).
function unencoded(src) {
  const { templates, strings } = scan(src)
  const found = []
  for (const t of templates) {
    const isPath = t.quasis[0].startsWith('/')
    t.exprs.forEach((expr, n) => {
      const before = t.quasis[n]
      if (!isEncoded(expr) && (isPath || /[?&][\w.~-]*=$/.test(before))) {
        found.push(`line ${t.line}: \${${expr}} after "${before}"`)
      }
    })
  }
  for (const s of strings) {
    const urlish = s.text.startsWith('/') || /[?&][\w.~-]*=/.test(s.text)
    if (urlish && (s.before === '+' || s.after === '+')) found.push(`line ${s.line}: '${s.text}' joined with +`)
  }
  return found
}

test('api.js: no value goes into a URL unencoded', () => {
  const src = readFileSync(API_JS, 'utf8')
  const found = unencoded(src)
  assert.deepEqual(found, [],
    'Build query strings with withQuery() from ./lib/query.js and wrap path values in encodeURIComponent():\n  '
    + found.join('\n  '))
  // Not a vacuous pass: the scan really did see api.js's URL templates.
  const { templates } = scan(src)
  assert.ok(templates.some(t => t.quasis[0] === '/anomaly/' && isEncoded(t.exprs[0])), 'scan missed /anomaly/${...}')
  assert.ok(templates.filter(t => t.quasis[0].startsWith('/')).length >= 10, 'scan found too few URL templates')
  assert.ok((src.match(/withQuery\(/g) || []).length >= 30, 'expected api.js to build its query strings with withQuery()')
})

test('the scan catches the old bugs (self-check)', () => {
  const caught = [
    "export const getPrice = ticker => api.get(`/stock/price?ticker=${ticker}`)",
    "export const getStockNews = (t, days=7) => api.get(`/stock/news?ticker=${encodeURIComponent(t)}&days_back=${days}`)",
    "export const getCommodity = key => api.get(`/commodities/${key}`)",
    "export const getThesis = id => api.get(`/theses/${id}/close`)",
    "export const f = t => api.get(`/factors/inputs?ticker=${encodeURIComponent(t)}${t ? `&cycle=${t}` : ''}`)",
    "export const g = t => api.get(`${BASE}/x?ticker=${t}`)",
    "export const h = t => api.get(`/x/${encodeURIComponent(t) + '/y'}`)",
    "export const i = t => api.get('/stock/price?ticker=' + t)",
    "export const j = id => api.delete('/theses/' + id)",
  ]
  for (const line of caught) assert.ok(unencoded(line).length > 0, line)
})

test('the scan passes encoded code, comments, strings and regexes (self-check)', () => {
  const fine = [
    "export const getPrice = ticker => api.get(withQuery('/stock/price', { ticker }))",
    "export const getAnomaly = t => api.get(`/anomaly/${encodeURIComponent(t)}`)",
    "export const h = (k, p) => api.get(withQuery(`/commodities/${encodeURIComponent(k)}/history`, { period: p }))",
    "config.headers.Authorization = `Bearer ${token}`",
    "const msg = `${(x.loc || []).slice(-1)[0] ?? ''}: ${x.msg}`",
    "// old: api.get(`/stock/price?ticker=${ticker}`)",
    "/* api.get(`/theses/${id}`) */",
    "const s = 'a `/stock/price?ticker=${t}` in a string'",
    "const re = /`\\/x?y=${z}`/g",
    "const id = Math.random().toString(36).slice(2) + Date.now().toString(36)",
  ]
  for (const line of fine) assert.deepEqual(unencoded(line), [], line)
})

// ── 2. The real api.js, offline ──────────────────────────────────────────────
// Plain Node cannot load api.js as it is: its imports have no ".js", and
// supabaseClient.js reads import.meta.env and builds a network client. So
// module.registerHooks (Node 22.15+) swaps supabaseClient for a stub with no
// session, adds ".js", and gives import.meta.env an empty object. An axios
// adapter set before api.js loads answers each request with the URL it would
// have fetched, so nothing is sent anywhere.
const { registerHooks } = nodeModule
const SRC = new URL('./', import.meta.url).href
const SUPABASE_STUB = 'data:text/javascript,' + encodeURIComponent(
  'export const supabase = { auth: { getSession: async () => ({ data: { session: null } }) } }')

function loadApi() {
  registerHooks({
    resolve(specifier, context, nextResolve) {
      if (/(^|\/)supabaseClient(\.js)?$/.test(specifier)) return { url: SUPABASE_STUB, shortCircuit: true }
      if (/^\.\.?\//.test(specifier) && !/\.[cm]?js$/.test(specifier)) {
        try { return nextResolve(specifier + '.js', context) } catch { /* fall through */ }
      }
      return nextResolve(specifier, context)
    },
    load(url, context, nextLoad) {
      const result = nextLoad(url, context)
      if (!url.startsWith(SRC) || url.includes('/node_modules/')) return result
      const source = typeof result.source === 'string' ? result.source : new TextDecoder().decode(result.source)
      return { ...result, source: source.replaceAll('import.meta.env', '({})') }
    },
  })
  return import('./api.js')
}

const T = 'M&M.NS'
// Simulation names are typed by the user. No "/": the backend refuses one in a
// name (simulator.start_simulation), and the server could not carry it in a
// path segment anyway (see 'every value in a URL path stays one segment').
const SIM = 'My plan #1 R&D '
const AWKWARD = [
  'M&M.NS', '^NSEI', 'BAJAJ-AUTO.NS', 'tata motors', 'R&D', 'Q#1', 'A+B', 'x=y',
  'a/b', '50%', '%26', "O'Neil (UK)!", 'café ₹ 日本', '?&=#+/',
]

// Calls that take one ticker and send it as ?ticker=
const TICKER_ONLY = [
  ['getPrice', 'get', '/stock/price'],
  ['getMetrics', 'get', '/stock/metrics'],
  ['getVolForecast', 'get', '/stock/volatility-forecast'],
  ['getSentiment', 'get', '/stock/sentiment'],
  ['getFundamentalsHistory', 'get', '/stock/fundamentals-history'],
  ['getAlphaScore', 'get', '/alpha/score'],
  ['getAlphaV2', 'get', '/alpha/v2'],
  ['explainAlpha', 'get', '/alpha/explain'],
  ['optionsAutofill', 'get', '/options/autofill'],
  ['getFactorRegression', 'get', '/factors/regression'],
  ['getMeanReversion', 'get', '/research/mean-reversion'],
  ['removeFromWatchlist', 'delete', '/watchlist/remove'],
]

// Calls that put one value in the path
const VALUE_IN_PATH = [
  ['getAnomaly', 'get', v => ['anomaly', v]],
  ['getEvents', 'get', v => ['events', v]],
  ['getCommodity', 'get', v => ['commodities', v]],
  ['getMethodology', 'get', v => ['methodology', v]],
  ['getShared', 'get', v => ['share', v]],
  ['getSimulationPnl', 'get', v => ['simulator', 'realtime', v]],
  ['getSimHistory', 'get', v => ['simulator', 'realtime', v, 'history']],
  ['deleteSimulation', 'delete', v => ['simulator', 'realtime', v]],
  ['getThesis', 'get', v => ['theses', v]],
  ['deleteThesis', 'delete', v => ['theses', v]],
]

// [export, arguments, method, path, the parameters the server should read]
// Defaults are the ones api.js has always sent.
const CASES = [
  ['getStockNews', [T], 'get', '/stock/news', { ticker: T, days_back: '7' }],
  ['getStockNews', [T, 30], 'get', '/stock/news', { ticker: T, days_back: '30' }],
  ['getIntraday', [T], 'get', '/stock/intraday', { ticker: T, interval: '5m', period: '1d' }],
  ['getIntraday', [T, '15m', '5d'], 'get', '/stock/intraday', { ticker: T, interval: '15m', period: '5d' }],
  ['searchStocks', ['M&M'], 'get', '/stock/search', { q: 'M&M', exchange: 'NSE' }],
  ['searchStocks', ['tata motors #1', 'ALL'], 'get', '/stock/search', { q: 'tata motors #1', exchange: 'ALL' }],
  ['compareStocks', [[T, 'TCS.NS']], 'get', '/stock/compare', { tickers: 'M&M.NS,TCS.NS', period: '1y' }],
  ['compareStocks', [[T, '^NSEI'], '3y'], 'get', '/stock/compare', { tickers: 'M&M.NS,^NSEI', period: '3y' }],
  ['getTechnicals', [T], 'get', '/stock/technicals', { ticker: T, period: '1y' }],
  ['getTechnicals', [T, '6m'], 'get', '/stock/technicals', { ticker: T, period: '6m' }],
  ['getCommodityHistory', ['gold & silver'], 'get', ['commodities', 'gold & silver', 'history'], { period: '3mo' }],
  ['getCommodityHistory', ['gold', '6mo'], 'get', ['commodities', 'gold', 'history'], { period: '6mo' }],
  ['addSimPosition', [SIM, T, 1000], 'post', ['simulator', 'realtime', SIM, 'add'], {}],
  ['removeSimPosition', [SIM, T], 'post', ['simulator', 'realtime', SIM, 'remove'], {}],
  ['getScenarios', [T, { years: 5 }], 'get', '/stock/scenarios', { ticker: T, years: '5' }],
  ['getMarketValidation', [], 'get', '/validation/market-wide', { min_days: '21' }],
  ['getMarketValidation', [63], 'get', '/validation/market-wide', { min_days: '63' }],
  ['getFactorStrategies', [], 'get', '/factors/strategies', { start: '2019-01-01', fraction: '0.2' }],
  ['getFactorEvidence', [], 'get', '/factors/evidence', { full: 'false' }],
  ['getFactorEvidence', [true], 'get', '/factors/evidence', { full: 'true' }],
  ['getFactorChange', [T], 'get', '/factors/change', { ticker: T, days: '30' }],
  ['getFactorInputs', [T], 'get', '/factors/inputs', { ticker: T }],
  ['getFactorInputs', [T, ''], 'get', '/factors/inputs', { ticker: T }],
  ['getFactorInputs', [T, null], 'get', '/factors/inputs', { ticker: T }],
  ['getFactorInputs', [T, '2026-11 #2'], 'get', '/factors/inputs', { ticker: T, cycle: '2026-11 #2' }],
  ['getFactorDivergence', [T, 90], 'get', '/factors/divergence', { ticker: T, days: '90' }],
  ['getBenchmark', [], 'get', '/benchmark', { days: '365' }],
  ['getLeaderboard', [], 'get', '/simulator/leaderboard', { n: '5' }],
  ['getLeaderboard', [10], 'get', '/simulator/leaderboard', { n: '10' }],
  ['getUniverseTop', [], 'get', '/alpha/universe/top', { n: '10' }],
  ['getSignalHistory', [T], 'get', '/alpha/signal-history', { ticker: T, limit: '30' }],
  ['getPredictionTrack', [], 'get', '/predictions/track', { min_days: '7' }],
  ['getMomentumBacktest', [], 'get', '/research/momentum-backtest', { top_fraction: '0.2', start: '2019-01-01' }],
  ['getLowVolBacktest', [0.1, '2020-01-01'], 'get', '/research/low-vol-backtest', { bottom_fraction: '0.1', start: '2020-01-01' }],
  ['getSeasonality', [], 'get', '/research/seasonality', { ticker: '^NSEI', years: '20' }],
  ['getSeasonality', [T, 5], 'get', '/research/seasonality', { ticker: T, years: '5' }],
  ['removeHolding', [42], 'delete', '/portfolio/remove', { id: '42' }],
  ['getDeflatedSharpe', [T, 5], 'get', '/risk/deflated-sharpe', { ticker: T, n_trials: '5' }],
  ['getSentimentAlpha', [T], 'get', '/research/sentiment-alpha', { ticker: T, days_back: '120' }],
  ['getSentimentAlpha', [T, 30], 'get', '/research/sentiment-alpha', { ticker: T, days_back: '30' }],
  ['reviseThesis', [{ id: 7, body: {} }], 'post', ['theses', '7', 'revisions'], {}],
  ['closeThesis', [{ id: 7, reason: 'done' }], 'post', ['theses', '7', 'close'], {}],
]

describe('api.js requests (the real module, offline)', {
  skip: typeof registerHooks !== 'function' && 'needs Node 22.15+ (module.registerHooks)',
}, () => {
  let api
  let originalAdapter

  before(async () => {
    originalAdapter = axios.defaults.adapter
    axios.defaults.adapter = async config => ({
      data: { method: config.method, url: axios.getUri(config) },
      status: 200, statusText: 'OK', headers: {}, config,
    })
    api = await loadApi()
  })
  after(() => { axios.defaults.adapter = originalAdapter })

  // What the backend sees: method, path segments after /api, and the query
  // parameters as Starlette reads them. uvicorn unquotes the WHOLE path before
  // Starlette routes it (the ASGI scope's "path"), so an encoded "/" (%2F)
  // still splits a segment on the server. `segments` models that; `wire` is
  // the path as sent, split first and then decoded, which is what the client
  // controls. Until review round 2 (27 Nov 2026) this test only had `wire`, so
  // "a/b" passed as one segment although the server would see two.
  async function send(name, args) {
    assert.equal(typeof api[name], 'function', `api.js no longer exports ${name}`)
    const res = await api[name](...args)
    assert.ok(res && typeof res.url === 'string', `${name}: the request did not reach the test adapter`)
    const u = new URL(res.url, 'http://localhost')
    assert.equal(u.hash, '', `${name}: part of the URL became a #fragment: ${res.url}`)
    const [root, ...segments] = decodeURIComponent(u.pathname).split('/').slice(1)
    const wire = u.pathname.split('/').slice(2).map(decodeURIComponent)
    assert.equal(root, 'api', res.url)
    return { method: res.method, segments, wire, params: [...u.searchParams], url: res.url }
  }

  function check(got, method, path, params, label) {
    const segments = typeof path === 'string' ? path.split('/').slice(1) : path
    assert.equal(got.method, method, `${label}: method`)
    assert.deepEqual(got.segments, segments, `${label}: path ${got.url}`)
    assert.equal(got.params.length, Object.keys(params).length, `${label}: stray or repeated parameters in ${got.url}`)
    assert.deepEqual(Object.fromEntries(got.params), params, `${label}: ${got.url}`)
  }

  test('M&M.NS reaches the price, metrics and news calls as one ticker', async () => {
    for (const name of ['getPrice', 'getMetrics']) {
      const got = await send(name, ['M&M.NS'])
      assert.deepEqual(got.params, [['ticker', 'M&M.NS']], got.url)
      assert.ok(got.url.endsWith('?ticker=M%26M.NS'), got.url)
    }
    const news = await send('getStockNews', ['M&M.NS'])
    assert.deepEqual(news.params, [['ticker', 'M&M.NS'], ['days_back', '7']], news.url)
  })

  test('every ticker call sends awkward tickers intact', async () => {
    for (const [name, method, path] of TICKER_ONLY) {
      for (const value of AWKWARD) {
        check(await send(name, [value]), method, path, { ticker: value }, `${name}(${JSON.stringify(value)})`)
      }
    }
  })

  test('every value in a URL path stays one segment', async () => {
    for (const [name, method, path] of VALUE_IN_PATH) {
      for (const value of [...AWKWARD, SIM]) {
        const label = `${name}(${JSON.stringify(value)})`
        const got = await send(name, [value])
        // On the wire every value is one encoded segment, "/" included.
        assert.deepEqual(got.wire, path(value), `${label}: path as sent ${got.url}`)
        if (!value.includes('/')) {
          check(got, method, path(value), {}, label)
        } else {
          // The server cannot keep a "/" inside a segment, however it is
          // encoded: no path value may contain one (simulation names refuse
          // it; thesis ids are numbers; commodity and methodology keys are
          // fixed words).
          assert.ok(got.segments.length > path(value).length,
            `${label}: expected the server to split on the decoded "/" (${got.url})`)
        }
      }
    }
    check(await send('getThesis', [7]), 'get', ['theses', '7'], {}, 'getThesis(7)')
  })

  test('the other calls keep their parameter names and defaults', async () => {
    for (const [name, args, method, path, params] of CASES) {
      check(await send(name, args), method, path, params, `${name}(${args.map(a => JSON.stringify(a)).join(', ')})`)
    }
  })

  test('an n_trials left empty is left out (server default 1), not sent as "undefined"', async () => {
    check(await send('getDeflatedSharpe', [T]), 'get', '/risk/deflated-sharpe', { ticker: T }, 'getDeflatedSharpe(T)')
  })

  test('every export that builds a URL from its arguments has a case here', () => {
    const covered = new Set([
      ...TICKER_ONLY.map(c => c[0]), ...VALUE_IN_PATH.map(c => c[0]), ...CASES.map(c => c[0]),
    ])
    const missing = Object.entries(api)
      .filter(([, fn]) => typeof fn === 'function' && /withQuery\(|encodeURIComponent\(|params:|`/.test(String(fn)))
      .map(([name]) => name)
      .filter(name => !covered.has(name))
    assert.deepEqual(missing, [], 'add a case for these to src/api.urls.test.js')
  })
})
