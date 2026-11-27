// Query strings for API calls, with every key and value percent-encoded.
//
// Until 27 Nov 2026 api.js pasted values straight into its URLs. A ticker such
// as "M&M.NS" (Mahindra & Mahindra, in the scanned universe) went out as
// ?ticker=M&M.NS, which the server reads as ticker=M plus a stray "M.NS"
// parameter, so price, metrics and news failed or showed the wrong stock. A "#"
// cut the rest of the URL off and a "+" arrived as a space.

// String() first, so numbers and booleans go out exactly as the old template
// strings wrote them (0.2 -> "0.2", false -> "false").
const encode = value => encodeURIComponent(String(value))

// '?ticker=M%26M.NS&days_back=7' for { ticker: 'M&M.NS', days_back: 7 }, or ''
// when there is nothing to send. undefined and null are left out, so the
// server's default applies instead of the literal text "undefined" (which
// FastAPI rejects with a 422 on a number). Empty strings are still sent, as
// they were before.
export function queryString(params) {
  const pairs = []
  for (const [key, value] of Object.entries(params ?? {})) {
    if (value === undefined || value === null) continue
    pairs.push(encode(key) + '=' + encode(value))
  }
  return pairs.length ? '?' + pairs.join('&') : ''
}

// The path plus its query string:
//   withQuery('/stock/price', { ticker: 'M&M.NS' }) -> '/stock/price?ticker=M%26M.NS'
// Path segments are the caller's job: wrap them in encodeURIComponent().
export function withQuery(path, params) {
  const query = queryString(params)
  if (!query) return path
  return path.includes('?') ? path + '&' + query.slice(1) : path + query
}
