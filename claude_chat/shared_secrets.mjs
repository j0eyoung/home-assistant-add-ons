// Fill blank add-on options from a shared secrets file that lives only on the Green.
// Looks for addon_secrets.json in the Home Assistant config folder (/homeassistant for
// homeassistant_config maps, /config for config maps). An option set in the add-on's
// Configuration tab always wins; only blank options are filled. Everything it does is
// printed to the add-on log so a missing or broken file is easy to spot.
import { existsSync, readFileSync, writeFileSync, renameSync } from 'node:fs'
import { pathToFileURL } from 'node:url'

const OPTIONS = '/data/options.json'
const CANDIDATES = ['/homeassistant/addon_secrets.json', '/config/addon_secrets.json']
// Options this add-on accepts. Home Assistant leaves optional options without a default out of
// options.json, so they have to be listed here to be filled.
const KEYS = ['claude_code_oauth_token']

const blank = (v) => v === '' || v === null || v === undefined

// Why a file couldn't be read, without the text of the file: JSON.parse's message can
// quote the characters around the mistake, which may be the start of a token.
export function readProblem(e) {
  if (!(e instanceof SyntaxError)) return e?.code || 'unreadable'
  const at = String(e.message).match(/line \d+ column \d+|position \d+/)
  return `not valid JSON${at ? ` (${at[0]})` : ''}`
}

function main() {
  let opts
  try {
    opts = JSON.parse(readFileSync(OPTIONS, 'utf8'))
  } catch (e) {
    console.log(`shared_secrets: cannot read ${OPTIONS}: ${readProblem(e)}`)
    return
  }
  let shared
  let found = ''
  for (const path of CANDIDATES) {
    if (!existsSync(path)) continue
    try {
      shared = JSON.parse(readFileSync(path, 'utf8').replace(/^﻿/, ''))
    } catch (e) {
      console.log(`shared_secrets: ${path} is ${readProblem(e)}. Check for a trailing comma or a missing quote.`)
      return
    }
    found = path
    break
  }
  if (shared === undefined) {
    console.log('shared_secrets: addon_secrets.json not found in ' + CANDIDATES.join(' or '))
    return
  }
  if (shared === null || typeof shared !== 'object' || Array.isArray(shared)) {
    console.log(`shared_secrets: ${found} must be a JSON object like {"key": "value"}`)
    return
  }
  const filled = KEYS.filter((k) => blank(opts[k]) && !blank(shared[k]))
  if (filled.length) {
    for (const k of filled) opts[k] = shared[k]
    try {
      writeFileSync(OPTIONS + '.tmp', JSON.stringify(opts))
      renameSync(OPTIONS + '.tmp', OPTIONS)
    } catch (e) {
      console.log(`shared_secrets: could not write ${OPTIONS}: ${e.code || 'write failed'}`)
      return
    }
  }
  console.log(`shared_secrets: read ${found} (${Object.keys(shared).length} keys); filled ${filled.length}: ` + (filled.sort().join(', ') || 'nothing (all already set or blank)'))
}

// Run at start-up (node shared_secrets.mjs); importing it, as the tests do, runs nothing.
if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) main()
