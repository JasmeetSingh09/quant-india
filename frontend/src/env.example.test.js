// frontend/.env.example lists every VITE_ variable the code reads, with no
// value (review round 2, 27 Nov 2026). The file did not exist, so a new deploy
// had nothing telling it to set VITE_API_URL, and without it every API call
// reached the static host and came back as index.html. The backend's
// .env.example has the same guard (backend/tests/user_write_auth_test.py, 9).
// Run: cd frontend && npm test
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync, readdirSync, statSync } from 'node:fs'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'

const SRC = fileURLToPath(new URL('./', import.meta.url))
const EXAMPLE = fileURLToPath(new URL('../.env.example', import.meta.url))

function sources(dir) {
  return readdirSync(dir).flatMap(name => {
    const path = join(dir, name)
    if (statSync(path).isDirectory()) return sources(path)
    return /\.(jsx?|mjs)$/.test(name) && !/\.test\.js$/.test(name) ? [path] : []
  })
}

const read = new Set(sources(SRC).flatMap(path =>
  [...readFileSync(path, 'utf8').matchAll(/import\.meta\.env\.(VITE_[A-Z0-9_]+)/g)].map(m => m[1])))
const example = readFileSync(EXAMPLE, 'utf8')
const active = Object.fromEntries([...example.matchAll(/^([A-Z][A-Z0-9_]*)=(.*)$/gm)].map(m => [m[1], m[2]]))

test('the code reads the variables this test expects to find', () => {
  for (const name of ['VITE_API_URL', 'VITE_SUPABASE_URL', 'VITE_SUPABASE_ANON_KEY']) {
    assert.ok(read.has(name), `${name} is no longer read anywhere in src/`)
  }
})

test('every VITE_ variable the code reads is in .env.example', () => {
  assert.deepEqual([...read].filter(name => !(name in active)).sort(), [])
})

test('.env.example names nothing the code does not read', () => {
  assert.deepEqual(Object.keys(active).filter(name => !read.has(name)).sort(), [])
})

test('every line in .env.example is empty: an example never carries a value', () => {
  assert.deepEqual(Object.entries(active).filter(([, v]) => v.trim() !== '').map(([k]) => k), [])
})
