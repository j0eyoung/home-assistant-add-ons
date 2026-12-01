import crypto from 'node:crypto'
import path from 'node:path'
import express from 'express'
import { aiAvailable, ask, categorizeWithAi, generateInsights, sortIntoCategory } from './ai.ts'
import { homeAssistantStatus, refreshHomeAssistant, saveAlertSettings, sendTestAlert, startHomeAssistant } from './alerts.ts'
import { safeToSpend, safeToSpendBrief } from './allowance.ts'
import { briefingData, cachedBriefing, generateBriefing } from './briefing.ts'
import { authStatus, loginState, logout, sendLoginCode, startLogin } from './claude.ts'
import { refileNewCategories } from './classify.ts'
import { config } from './config.ts'
import { NEEDS_REVIEW, backupDb, categoryIdByName, db, listBackups, meta, restoreBackup, runReadOnly } from './db.ts'
import { cardsDue, debtSummary } from './debts.ts'
import { forecast, forecastBrief, saveForecastSettings } from './forecast.ts'
import { mergeAccount, replacements } from './merge.ts'
import { markPaidBack, matchDeposit, owedBrief, reimbursements, undoPaidBack } from './reimburse.ts'
import { exportCsv, yearReport } from './year.ts'
import { syncHealth } from './health.ts'
import { importPlan, planBrief, planDebtOrder, planReport, resetPlan, savePlan } from './plan.ts'
import { addMonths, budgetRows, currentMonth, setBudget, today } from './queries.ts'
import { readReceipt } from './receipt.ts'
import { CADENCES, clearRecurringOverride, detectRecurring, ignoredRecurring, setRecurringOverride } from './recurring.ts'
import { claimSetupToken, disconnect, fetchOlderHistory, historyState, isConnected, syncSimpleFin } from './simplefin.ts'
import {
  addBill, deleteBill, dismissSuggestion, heldIn, markAllSetAside, markSetAside, parseBill, setHeldIn, undoSetAside, updateBill, yearlyBills, yearlyBrief,
  yearlySuggestions,
} from './yearly.ts'
import type { BillInput } from './yearly.ts'

const app = express()
// Large enough for a CSV import of a few thousand rows or a receipt photo.
app.use(express.json({ limit: '10mb' }))

// As an add-on the server listens on all interfaces: trust Home Assistant's
// ingress proxy, and require the API token from anything else (e.g. the
// Daily Briefing add-on or Claude Code on another machine).
const INGRESS_PROXY = '172.30.32.2'
const digest = (s: string) => crypto.createHash('sha256').update(s).digest()
const tokenOk = (header: string | undefined) =>
  Boolean(config.apiToken) && crypto.timingSafeEqual(digest(header ?? ''), digest(`Bearer ${config.apiToken}`))
// Run on this computer (not as an add-on), only pages served from localhost may
// call it: another site renamed to point at 127.0.0.1 is turned away.
const LOCAL_HOSTS = new Set(['localhost', '127.0.0.1', '[::1]'])
app.use((req, res, next) => {
  // A change sent by another website's page (the browser marks it cross-site) is refused.
  if (!['GET', 'HEAD'].includes(req.method) && req.headers['sec-fetch-site'] === 'cross-site') {
    return res.status(403).json({ error: 'Forbidden' })
  }
  if (!config.isAddon) {
    const host = String(req.headers.host ?? '').replace(/:\d+$/, '').toLowerCase()
    return LOCAL_HOSTS.has(host) ? next() : res.status(403).json({ error: 'Forbidden' })
  }
  const ip = (req.socket.remoteAddress ?? '').replace('::ffff:', '')
  if (ip === INGRESS_PROXY) return next()
  if (tokenOk(req.headers.authorization)) return next()
  res.status(403).json({ error: 'Forbidden' })
})

const ACCOUNT_TYPES = ['depository', 'credit', 'loan', 'investment', 'other']
const orNull = <T>(f: () => T): T | null => {
  try {
    return f()
  } catch (err: any) {
    console.error(err)
    return null
  }
}
const optionalNumber = (v: unknown) => (v === '' || v == null || !Number.isFinite(Number(v)) ? null : Number(v))
// YYYY-MM-DD that is a real calendar day (a bank file can say 2026-13-45).
const realDate = (d: string) =>
  /^\d{4}-\d{2}-\d{2}$/.test(d) && !Number.isNaN(Date.parse(`${d}T00:00:00Z`)) && new Date(`${d}T00:00:00Z`).toISOString().slice(0, 10) === d

async function syncAndCategorize() {
  let result
  try {
    result = await syncSimpleFin()
    meta.delete('last_sync_failure')
  } catch (err: any) {
    meta.set('last_sync_failure', JSON.stringify({ at: new Date().toISOString(), message: err.message }))
    throw err
  }
  let categorized = 0
  try {
    categorized = await categorizeWithAi()
  } catch (err: any) {
    result.errors.push(`AI categorization: ${err.message}`)
  }
  // New numbers for the Home Assistant sensors, and any phone alerts they bring.
  void refreshHomeAssistant()
  return { ...result, categorized }
}

// Transactions still waiting for a category (only the default 'Other' applied) are
// categorized as soon as Claude is connected: this status check, which the app
// makes on every page load, starts a run in the background (at most one per 30
// minutes, so a failing Claude isn't hammered) and reports what's wrong.
let lastAutoCategorize = 0
app.get('/api/status', async (_req, res) => {
  const ai = await aiAvailable()
  const health = syncHealth()
  const waiting = (db.prepare(`SELECT COUNT(*) AS n FROM transactions WHERE category_source = 'none'`).get() as { n: number }).n
  const failure = JSON.parse(meta.get('ai_error') || 'null') as { message: string } | null
  if (waiting && !ai) {
    health.issues.push(`Claude isn't connected, so ${waiting} transaction${waiting === 1 ? ' is' : 's are'} still waiting for a category. Connect Claude in the Accounts tab.`)
  } else if (waiting && failure) {
    health.issues.push(`AI categorization failed: ${failure.message}`)
  }
  // Money warnings: a card payment missed or due soon, and checking running low before payday.
  const warnings: string[] = []
  try {
    for (const c of cardsDue()) if (c.message) warnings.push(c.message)
    const f = forecast()
    if (f?.warning) warnings.push(f.warning)
  } catch (err: any) {
    console.error('Due dates or forecast failed:', err.message)
  }
  if (waiting && ai && Date.now() - lastAutoCategorize > 30 * 60 * 1000) {
    lastAutoCategorize = Date.now()
    categorizeWithAi(2000).catch((err) => console.error('Categorizing waiting transactions failed:', err.message))
  }
  health.issues.push(...warnings)
  res.json({ connected: isConnected(), lastSync: meta.get('last_sync'), aiConfigured: ai, health, waiting, toReview: toReview(), owedToYou: owedBrief(), history: history() })
})

// How far back the bank-synced history goes and whether older history is still coming.
function history() {
  const oldest = (db.prepare(`SELECT MIN(t.date) AS d FROM transactions t JOIN accounts a ON a.id = t.account_id
    WHERE a.source = 'simplefin' AND t.pending = 0`).get() as { d: string | null }).d
  const state = historyState()
  return { oldest, done: Boolean(state?.done), error: state?.error ?? null }
}

const toReview = () => (db.prepare(`SELECT COUNT(*) AS n FROM transactions t WHERE ${NEEDS_REVIEW}`).get() as { n: number }).n

// Claude Code sign-in, driven from the Accounts tab.
app.get('/api/claude/status', async (_req, res) => {
  res.json({ ...(await authStatus()), login: loginState(), hasToken: Boolean(config.claudeOauthToken) })
})
app.post('/api/claude/login', (_req, res) => {
  startLogin()
  res.json(loginState())
})
app.post('/api/claude/login/code', (req, res) => {
  sendLoginCode(String(req.body.code ?? ''))
  res.json({ ok: true })
})
app.post('/api/claude/logout', async (_req, res) => {
  await logout()
  res.json({ ok: true })
})

app.post('/api/simplefin/connect', async (req, res) => {
  await claimSetupToken(String(req.body.setup_token ?? ''))
  res.json(await syncAndCategorize())
  olderHistory()
})

app.post('/api/simplefin/disconnect', (_req, res) => {
  disconnect()
  res.json({ ok: true })
})

app.post('/api/sync', async (_req, res) => {
  res.json(await syncAndCategorize())
})

// force=true re-labels everything the AI or default chose; user and rule picks
// stay, and so do AI picks the user confirmed in the review queue.
app.post('/api/categorize', async (req, res) => {
  if (!(await aiAvailable())) throw new Error("Claude isn't connected. Connect it in the Accounts tab first.")
  if (req.body?.force) db.prepare(`UPDATE transactions SET category_source = 'none' WHERE category_source = 'ai' AND reviewed = 0`).run()
  res.json({ categorized: await categorizeWithAi(2000) })
})

// replaced_by: the account this one seems to have been reconnected as (see replacements()).
app.get('/api/accounts', (_req, res) => {
  const replaced = replacements()
  const rows = db.prepare(`SELECT a.*, (SELECT COUNT(*) FROM transactions t WHERE t.account_id = a.id) AS transaction_count,
      (SELECT MIN(t.date) FROM transactions t WHERE t.account_id = a.id AND t.pending = 0) AS first_date
    FROM accounts a ORDER BY source, org_name, name`).all() as { id: string }[]
  res.json(rows.map((a) => ({ ...a, replaced_by: replaced.get(a.id) ?? null })))
})

// Body: {into}. Folds this account into another one (see mergeAccount).
app.post('/api/accounts/:id/merge', async (req, res) => {
  res.json(await mergeAccount(req.params.id, String(req.body.into ?? '')))
})

// Manual accounts cover institutions SimpleFIN can't reach (e.g. a loan servicer).
app.post('/api/accounts', (req, res) => {
  const name = String(req.body?.name ?? '').trim()
  if (!name) return res.status(400).json({ error: 'Give the account a name.' })
  const id = `manual-${crypto.randomUUID()}`
  const type = ACCOUNT_TYPES.includes(req.body.type) ? req.body.type : 'other'
  const balance = Number(req.body.balance) || 0
  const now = new Date().toISOString()
  db.prepare(`INSERT INTO accounts (id, source, org_name, name, type, balance, balance_date, updated_at)
    VALUES (?, 'manual', ?, ?, ?, ?, ?, ?)`).run(id, req.body.org_name ? String(req.body.org_name).trim() || null : null, name, type, balance, today(), now)
  db.prepare('INSERT OR REPLACE INTO balance_snapshots (date, account_id, balance) VALUES (?, ?, ?)').run(today(), id, balance)
  res.json({ id })
})

// Shared by the account PATCH and the plan save (which carries debt terms).
function updateAccount(id: string, body: Record<string, unknown>): boolean {
  const account = db.prepare('SELECT source FROM accounts WHERE id = ?').get(id) as { source: string } | undefined
  if (!account) return false
  if (ACCOUNT_TYPES.includes(body.type as string)) db.prepare('UPDATE accounts SET type = ? WHERE id = ?').run(body.type as string, id)
  if ('apr' in body) db.prepare('UPDATE accounts SET apr = ? WHERE id = ?').run(optionalNumber(body.apr), id)
  if ('min_payment' in body) db.prepare('UPDATE accounts SET min_payment = ? WHERE id = ?').run(optionalNumber(body.min_payment), id)
  if ('in_plan' in body) db.prepare('UPDATE accounts SET in_plan = ? WHERE id = ?').run(body.in_plan ? 1 : 0, id)
  if ('promo_apr' in body) db.prepare('UPDATE accounts SET promo_apr = ? WHERE id = ?').run(optionalNumber(body.promo_apr), id)
  if ('promo_end' in body) {
    const end = typeof body.promo_end === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(body.promo_end) ? body.promo_end : null
    db.prepare('UPDATE accounts SET promo_end = ? WHERE id = ?').run(end, id)
  }
  if ('due_day' in body) {
    const day = optionalNumber(body.due_day)
    db.prepare('UPDATE accounts SET due_day = ? WHERE id = ?').run(day != null && Number.isInteger(day) && day >= 1 && day <= 31 ? day : null, id)
  }
  if ('autopay' in body) db.prepare('UPDATE accounts SET autopay = ? WHERE id = ?').run(body.autopay ? 1 : 0, id)
  if (account.source === 'manual' && body.balance != null) {
    const balance = Number(body.balance) || 0
    db.prepare('UPDATE accounts SET balance = ?, balance_date = ?, updated_at = ? WHERE id = ?').run(balance, today(), new Date().toISOString(), id)
    db.prepare('INSERT OR REPLACE INTO balance_snapshots (date, account_id, balance) VALUES (?, ?, ?)').run(today(), id, balance)
  }
  return true
}

app.patch('/api/accounts/:id', (req, res) => {
  if (!updateAccount(req.params.id, req.body ?? {})) return res.status(404).json({ error: 'No such account' })
  res.json({ ok: true })
})

app.delete('/api/accounts/:id', (req, res) => {
  db.exec('BEGIN')
  db.prepare('DELETE FROM splits WHERE transaction_id IN (SELECT id FROM transactions WHERE account_id = ?)').run(req.params.id)
  db.prepare('DELETE FROM transactions WHERE account_id = ?').run(req.params.id)
  db.prepare('DELETE FROM balance_snapshots WHERE account_id = ?').run(req.params.id)
  db.prepare('DELETE FROM accounts WHERE id = ?').run(req.params.id)
  db.exec('COMMIT')
  res.json({ ok: true })
})

// Rows from a bank's CSV or QFX/OFX export arrive parsed by the browser:
// {date: 'YYYY-MM-DD', description, amount} with amount > 0 = money out.
// A row is skipped when bank sync already covers its date (SimpleFIN accounts
// keep their synced rows), or when the account already has a transaction with
// that date and amount, so overlapping files, or a CSV and a QFX of the same
// period, add nothing twice. dryRun only counts, for the preview.
app.post('/api/accounts/:id/import', (req, res) => {
  const accountId = req.params.id
  const account = db.prepare('SELECT source FROM accounts WHERE id = ?').get(accountId) as { source: string } | undefined
  if (!account) return res.status(404).json({ error: 'No such account' })
  const rows = Array.isArray(req.body.rows) ? req.body.rows : []
  const syncedFrom = account.source === 'simplefin'
    ? (db.prepare(`SELECT MIN(date) AS d FROM transactions WHERE account_id = ? AND pending = 0 AND id NOT LIKE 'csv-%'`).get(accountId) as { d: string | null }).d
    : null
  const sameDayAmount = new Map<string, number>()
  for (const t of db.prepare('SELECT date, amount FROM transactions WHERE account_id = ? AND pending = 0').all(accountId) as { date: string; amount: number }[]) {
    const key = `${t.date}|${t.amount.toFixed(2)}`
    sameDayAmount.set(key, (sameDayAmount.get(key) ?? 0) + 1)
  }
  const inFile = new Map<string, number>()
  const fresh: { id: string; date: string; description: string; amount: number }[] = []
  let invalid = 0
  let covered = 0
  let duplicates = 0
  for (const r of rows) {
    const date = String(r.date ?? '')
    const description = String(r.description ?? '').trim().slice(0, 200)
    const amount = Math.round(Number(r.amount) * 100) / 100
    if (!realDate(date) || !description || !Number.isFinite(amount) || amount === 0 || Math.abs(amount) >= 1e12) {
      invalid++
      continue
    }
    if (syncedFrom && date >= syncedFrom) {
      covered++
      continue
    }
    // The nth identical date+amount in the file is new only if the account has fewer than n.
    const key = `${date}|${amount.toFixed(2)}`
    const n = (inFile.get(key) ?? 0) + 1
    inFile.set(key, n)
    if (n <= (sameDayAmount.get(key) ?? 0)) {
      duplicates++
      continue
    }
    const id = `csv-${crypto.createHash('sha1').update(`${accountId}|${key}|${description}|${n}`).digest('hex').slice(0, 24)}`
    fresh.push({ id, date, description, amount })
  }
  const span = fresh.map((f) => f.date).sort()
  const counts = { duplicates, covered, invalid, syncedFrom, from: span[0] ?? null, to: span.at(-1) ?? null }
  if (req.body.dryRun) return res.json({ added: fresh.length, ...counts })

  const rule = db.prepare('SELECT category_id FROM rules WHERE pattern = ?')
  const insert = db.prepare(`
    INSERT OR IGNORE INTO transactions (id, account_id, date, name, merchant, amount, pending, category_id, category_source)
    VALUES (?, ?, ?, ?, NULL, ?, 0, ?, ?)`)
  const fallback = categoryIdByName('Other')
  let added = 0
  db.exec('BEGIN')
  try {
    for (const f of fresh) {
      const hit = rule.get(f.description.toLowerCase()) as { category_id: number } | undefined
      added += Number(insert.run(f.id, accountId, f.date, f.description, f.amount, hit?.category_id ?? fallback, hit ? 'rule' : 'none').changes)
    }
    db.exec('COMMIT')
  } catch (err) {
    db.exec('ROLLBACK')
    throw err
  }
  categorizeWithAi(Math.max(200, added)).catch((err) => console.error('Categorizing imported rows failed:', err.message))
  res.json({ added, ...counts })
})

app.get('/api/categories', (_req, res) => {
  res.json(db.prepare('SELECT id, name, kind, track FROM categories ORDER BY kind, name').all())
})

app.post('/api/categories', (req, res) => {
  const name = String(req.body?.name ?? '').trim().replace(/\s+/g, ' ')
  if (!name) throw new Error('Give the category a name.')
  const same = db.prepare('SELECT name FROM categories WHERE lower(name) = lower(?)').get(name) as { name: string } | undefined
  if (same) throw new Error(`There's already a category called ${same.name}.`)
  const kind = ['expense', 'income', 'savings', 'transfer'].includes(req.body?.kind) ? req.body.kind : 'expense'
  const info = db.prepare('INSERT INTO categories (name, kind) VALUES (?, ?)').run(name, kind)
  res.json({ id: Number(info.lastInsertRowid), name, kind })
})

// After adding a category: Claude moves past charges that belong in it.
app.post('/api/categories/:id/sort', async (req, res) => {
  res.json(await sortIntoCategory(Number(req.params.id)))
})

// Body: track and/or rollover. Turning rollover on starts it this month (what's
// left at the end of it carries into the next); off and on again starts afresh.
app.patch('/api/categories/:id', (req, res) => {
  const id = Number(req.params.id)
  const category = db.prepare('SELECT kind, rollover FROM categories WHERE id = ?').get(id) as { kind: string; rollover: number } | undefined
  if (!category) return res.status(404).json({ error: 'No such category' })
  const body = req.body ?? {}
  if ('rollover' in body && category.kind !== 'expense') return res.status(400).json({ error: 'Only spending categories can roll over.' })
  if ('track' in body) db.prepare('UPDATE categories SET track = ? WHERE id = ?').run(body.track ? 1 : 0, id)
  if ('rollover' in body) {
    if (body.rollover && !category.rollover) db.prepare('UPDATE categories SET rollover = 1, rollover_from = ? WHERE id = ?').run(currentMonth(), id)
    else if (!body.rollover) db.prepare('UPDATE categories SET rollover = 0, rollover_from = NULL WHERE id = ?').run(id)
  }
  res.json({ ok: true })
})

// review=1 returns the "To review" queue (any month); otherwise month,
// category, account and q filter.
app.get('/api/transactions', (req, res) => {
  const where: string[] = []
  const params: (string | number)[] = []
  if (req.query.review) where.push(NEEDS_REVIEW)
  else if (req.query.month) { where.push('substr(t.date, 1, 7) = ?'); params.push(String(req.query.month)) }
  if (req.query.category) {
    where.push('(t.category_id = ? OR EXISTS (SELECT 1 FROM splits s WHERE s.transaction_id = t.id AND s.category_id = ?))')
    params.push(Number(req.query.category), Number(req.query.category))
  }
  if (req.query.account) { where.push('t.account_id = ?'); params.push(String(req.query.account)) }
  if (req.query.q) {
    where.push('(t.name LIKE ? OR t.merchant LIKE ? OR t.notes LIKE ?)')
    params.push(`%${req.query.q}%`, `%${req.query.q}%`, `%${req.query.q}%`)
  }
  const rows = db.prepare(`
    SELECT t.id, t.date, t.name, t.merchant, t.amount, t.pending, t.category_id, t.category_source, t.reviewed, t.notes, t.repaid_by, a.name AS account_name
    FROM transactions t LEFT JOIN accounts a ON a.id = t.account_id
    ${where.length ? `WHERE ${where.join(' AND ')}` : ''}
    ORDER BY t.date DESC, t.id LIMIT 1000`).all(...params) as any[]
  const splits = new Map<string, unknown[]>()
  for (const s of db.prepare('SELECT id, transaction_id, amount, category_id FROM splits ORDER BY id').all() as any[]) {
    if (!splits.has(s.transaction_id)) splits.set(s.transaction_id, [])
    splits.get(s.transaction_id)!.push(s)
  }
  res.json(rows.map((r) => ({ ...r, splits: splits.get(r.id) ?? [] })))
})

// The merchant's other transactions a merchant rule would move to a category:
// not set by hand, not split, and in a different category. Params: pattern, id, category.
const SAME_MERCHANT = `lower(COALESCE(merchant, name)) = ? AND id != ? AND category_source != 'user' AND category_id IS NOT ?
  AND NOT EXISTS (SELECT 1 FROM splits s WHERE s.transaction_id = transactions.id)`

// Body: notes, reviewed, category_id, and remember (also save a merchant rule
// and move the merchant's other transactions). Setting a category marks the
// transaction reviewed. Without remember, `others` counts what a rule would
// move, for the "always?" offer.
app.patch('/api/transactions/:id', (req, res) => {
  const id = req.params.id
  const t = db.prepare('SELECT lower(COALESCE(merchant, name)) AS pattern FROM transactions WHERE id = ?').get(id) as { pattern: string } | undefined
  if (!t) return res.status(404).json({ error: 'No such transaction' })
  if (req.body.category_id != null && !db.prepare('SELECT 1 FROM categories WHERE id = ?').get(Number(req.body.category_id))) {
    return res.status(400).json({ error: 'No such category' })
  }
  if ('notes' in req.body) db.prepare('UPDATE transactions SET notes = ? WHERE id = ?').run(String(req.body.notes ?? '').trim() || null, id)
  if ('reviewed' in req.body) db.prepare('UPDATE transactions SET reviewed = ? WHERE id = ?').run(req.body.reviewed ? 1 : 0, id)
  let alsoUpdated = 0
  let others = 0
  if (req.body.category_id != null) {
    const categoryId = Number(req.body.category_id)
    db.prepare(`UPDATE transactions SET category_id = ?, category_source = 'user', reviewed = 1 WHERE id = ?`).run(categoryId, id)
    if (req.body.remember) {
      db.prepare('INSERT OR REPLACE INTO rules (pattern, category_id) VALUES (?, ?)').run(t.pattern, categoryId)
      alsoUpdated = Number(db.prepare(`UPDATE transactions SET category_id = ?, category_source = 'rule', reviewed = 1 WHERE ${SAME_MERCHANT}`)
        .run(categoryId, t.pattern, id, categoryId).changes)
    } else {
      others = (db.prepare(`SELECT COUNT(*) AS n FROM transactions WHERE ${SAME_MERCHANT}`).get(t.pattern, id, categoryId) as { n: number }).n
    }
  }
  res.json({ ok: true, alsoUpdated, others })
})

// Several transactions at once (review queue, Transactions table). Body: ids,
// and category_id (set by hand; split transactions are left alone) or reviewed.
app.post('/api/transactions/bulk', (req, res) => {
  const ids = (Array.isArray(req.body.ids) ? req.body.ids : []).map(String).slice(0, 2000)
  const categoryId = req.body.category_id != null ? Number(req.body.category_id) : null
  if (categoryId != null && !db.prepare('SELECT 1 FROM categories WHERE id = ?').get(categoryId)) {
    return res.status(400).json({ error: 'No such category' })
  }
  const setCategory = db.prepare(`UPDATE transactions SET category_id = ?, category_source = 'user', reviewed = 1
    WHERE id = ? AND NOT EXISTS (SELECT 1 FROM splits s WHERE s.transaction_id = transactions.id)`)
  const setReviewed = db.prepare('UPDATE transactions SET reviewed = ? WHERE id = ?')
  let changed = 0
  db.exec('BEGIN')
  try {
    for (const id of ids) {
      if (categoryId != null) changed += Number(setCategory.run(categoryId, id).changes)
      else if ('reviewed' in req.body) changed += Number(setReviewed.run(req.body.reviewed ? 1 : 0, id).changes)
    }
    db.exec('COMMIT')
  } catch (err) {
    db.exec('ROLLBACK')
    throw err
  }
  res.json({ ok: true, changed })
})

// Replace a transaction's split parts; an empty list removes the split.
app.put('/api/transactions/:id/splits', (req, res) => {
  const id = req.params.id
  const t = db.prepare('SELECT amount, pending FROM transactions WHERE id = ?').get(id) as { amount: number; pending: number } | undefined
  if (!t) return res.status(404).json({ error: 'No such transaction' })
  const parts = (Array.isArray(req.body.splits) ? req.body.splits : []).map((p: any) => ({
    category_id: Number(p.category_id),
    amount: Math.round(Number(p.amount) * 100) / 100,
  })) as { category_id: number; amount: number }[]
  if (parts.length) {
    if (t.pending) return res.status(400).json({ error: "Pending transactions can't be split until they post." })
    if (parts.length < 2 || parts.some((p) => !p.category_id || !p.amount || Math.sign(p.amount) !== Math.sign(t.amount))) {
      return res.status(400).json({ error: 'A split needs at least two parts, each with a category and an amount.' })
    }
    const total = Math.round(parts.reduce((s, p) => s + p.amount, 0) * 100) / 100
    if (Math.abs(total - t.amount) > 0.005) return res.status(400).json({ error: `Parts add up to ${total.toFixed(2)}, not ${t.amount.toFixed(2)}.` })
  }
  db.exec('BEGIN')
  db.prepare('DELETE FROM splits WHERE transaction_id = ?').run(id)
  const insert = db.prepare('INSERT INTO splits (transaction_id, amount, category_id) VALUES (?, ?, ?)')
  for (const p of parts) insert.run(id, p.amount, p.category_id)
  if (parts.length) db.prepare(`UPDATE transactions SET category_source = 'user', reviewed = 1 WHERE id = ?`).run(id)
  db.exec('COMMIT')
  res.json({ ok: true })
})

// Body: {image: base64 JPEG/PNG without the data: prefix, media_type}.
// Returns a proposed split; the browser shows it for confirmation.
app.post('/api/transactions/:id/receipt', async (req, res) => {
  const mediaType = String(req.body.media_type || 'image/jpeg')
  const data = String(req.body.image || '')
  if (!data || !/^image\/(jpeg|png|webp|gif)$/.test(mediaType)) return res.status(400).json({ error: 'Send a JPEG or PNG photo.' })
  res.json(await readReceipt(req.params.id, { data, mediaType }))
})

// Merchant rules created from the "remember" prompt in the Transactions tab.
app.get('/api/rules', (_req, res) => {
  res.json(db.prepare(`SELECT r.pattern, r.category_id, c.name AS category FROM rules r JOIN categories c ON c.id = r.category_id ORDER BY r.pattern`).all())
})

app.delete('/api/rules/:pattern', (req, res) => {
  db.prepare('DELETE FROM rules WHERE pattern = ?').run(req.params.pattern)
  res.json({ ok: true })
})

app.get('/api/budget', (req, res) => {
  res.json(budgetRows(String(req.query.month || currentMonth())))
})

app.put('/api/budget/:categoryId', (req, res) => {
  const id = Number(req.params.categoryId)
  if (!db.prepare('SELECT 1 FROM categories WHERE id = ?').get(id)) return res.status(404).json({ error: 'No such category' })
  const amount = Number(req.body?.amount) || 0
  if (amount >= 1e9) return res.status(400).json({ error: 'That target is too big.' })
  setBudget(id, Math.round(amount * 100) / 100)
  res.json({ ok: true })
})

// Sets a target for every expense category that has none, from its 3-month
// average rounded up to the next $10. Existing targets are left alone.
app.post('/api/budget/fill', (req, res) => {
  let filled = 0
  for (const r of budgetRows(String(req.body?.month || currentMonth()))) {
    if (r.kind !== 'expense' || r.budget > 0 || r.avg3 <= 0) continue
    setBudget(r.id, Math.ceil(r.avg3 / 10) * 10)
    filled++
  }
  res.json({ filled })
})

app.get('/api/networth', (_req, res) => {
  res.json(db.prepare(`
    SELECT date,
      SUM(CASE WHEN balance > 0 THEN balance ELSE 0 END) AS assets,
      SUM(CASE WHEN balance < 0 THEN -balance ELSE 0 END) AS debts
    FROM balance_snapshots GROUP BY date ORDER BY date`).all())
})

// Income vs spending per month. Card charges count as spending when made; card
// payments are transfers. debtEnd is total owed at the month's last snapshot.
app.get('/api/cashflow', (req, res) => {
  const months = Math.min(24, Number(req.query.months) || 12)
  const from = addMonths(currentMonth(), -(months - 1))
  const flows = db.prepare(`
    SELECT substr(l.date, 1, 7) AS month,
      ROUND(-SUM(CASE WHEN c.kind = 'income' THEN l.amount ELSE 0 END), 2) AS income,
      ROUND(SUM(CASE WHEN c.kind = 'expense' THEN l.amount ELSE 0 END), 2) AS spending,
      ROUND(SUM(CASE WHEN c.name = 'Debt Payments' THEN l.amount ELSE 0 END), 2) AS debtPayments
    FROM ledger l JOIN categories c ON c.id = l.category_id
    WHERE l.pending = 0 AND substr(l.date, 1, 7) >= ?
    GROUP BY 1 ORDER BY 1`).all(from) as any[]
  const debt = db.prepare(`
    SELECT substr(s.date, 1, 7) AS month, SUM(CASE WHEN s.balance < 0 THEN -s.balance ELSE 0 END) AS owed
    FROM balance_snapshots s
    WHERE s.date = (SELECT MAX(date) FROM balance_snapshots WHERE substr(date, 1, 7) = substr(s.date, 1, 7))
    GROUP BY 1`).all() as { month: string; owed: number }[]
  const owed = new Map(debt.map((d) => [d.month, d.owed]))
  res.json(flows.map((f) => ({ ...f, net: Math.round((f.income - f.spending) * 100) / 100, debtEnd: owed.get(f.month) ?? null })))
})

// Running totals for categories marked "track" (e.g. Legal).
app.get('/api/tracked', (req, res) => {
  const month = String(req.query.month || currentMonth())
  res.json(db.prepare(`
    SELECT c.id, c.name, ROUND(SUM(l.amount), 2) AS total, MIN(l.date) AS since,
      ROUND(SUM(CASE WHEN substr(l.date, 1, 7) = ? THEN l.amount ELSE 0 END), 2) AS thisMonth
    FROM categories c JOIN ledger l ON l.category_id = c.id
    WHERE c.track = 1 AND l.pending = 0
    GROUP BY c.id ORDER BY c.name`).all(month))
})

app.get('/api/recurring', (_req, res) => {
  res.json({ items: detectRecurring(), ignored: ignoredRecurring(), cadences: CADENCES.map((c) => c.name) })
})

// Body: {key | label, status: 'yes' | 'no', cadence?}. From the Recurring page
// (key) or a transaction's "recurring" action (label = merchant).
app.put('/api/recurring', (req, res) => {
  setRecurringOverride(req.body ?? {})
  res.json({ ok: true })
})

app.delete('/api/recurring/:key', (req, res) => {
  clearRecurringOverride(req.params.key)
  res.json({ ok: true })
})

// plan_rank: position in the saved plan's payoff order (null if not in it).
app.get('/api/debts', (_req, res) => {
  const order = planDebtOrder()
  res.json(debtSummary().map((d) => ({ ...d, plan_rank: order.includes(d.id) ? order.indexOf(d.id) : null })))
})

// Nightly backups in the add-on's config folder. `folder` is where that is on
// the Home Assistant host (the add-on's hostname is <repo hash>-<slug>), for
// copying a backup in from another install.
app.get('/api/backups', (_req, res) => {
  const host = process.env.HOSTNAME ?? ''
  const folder = config.isAddon && /^[a-z0-9]+-/.test(host) ? `/addon_configs/${host.replace('-', '_')}/backups` : config.backupDir
  res.json({ folder, backups: listBackups() })
})

app.post('/api/backups', (_req, res) => {
  res.json({ file: backupDb() })
})

app.post('/api/backups/restore', (req, res) => {
  restoreBackup(String(req.body?.name ?? ''))
  refile()
  res.json({ ok: true })
})

app.get('/api/safe-to-spend', (_req, res) => {
  res.json(safeToSpend())
})

app.get('/api/forecast', (_req, res) => {
  res.json(forecast())
})

// Body: {accountId?, threshold?}. A blank accountId goes back to picking the
// account paychecks land in; a blank threshold to the default.
app.put('/api/forecast', (req, res) => {
  saveForecastSettings(req.body ?? {})
  res.json(forecast())
})

// Charges in Reimbursable still waiting to be paid back, recent paid-back ones,
// and deposits that could be the repayment.
app.get('/api/reimbursements', (_req, res) => {
  res.json(reimbursements())
})

// Body: {deposit, charges: [transaction ids]}.
app.post('/api/reimbursements/match', (req, res) => {
  matchDeposit(String(req.body?.deposit ?? ''), Array.isArray(req.body?.charges) ? req.body.charges : [])
  res.json(reimbursements())
})

app.post('/api/reimbursements/:id/paid', (req, res) => {
  markPaidBack(req.params.id)
  res.json(reimbursements())
})

app.post('/api/reimbursements/:id/undo', (req, res) => {
  undoPaidBack(req.params.id)
  res.json(reimbursements())
})

app.get('/api/year', (req, res) => {
  res.json(yearReport(String(req.query.year || currentMonth().slice(0, 4))))
})

// ?year=2026 or ?year=all. Amounts are bank style (money out negative).
app.get('/api/export.csv', (req, res) => {
  const year = String(req.query.year || currentMonth().slice(0, 4))
  const csv = exportCsv(year)
  res.setHeader('Content-Type', 'text/csv; charset=utf-8')
  res.setHeader('Content-Disposition', `attachment; filename="budget-${year === 'all' ? 'all' : year}.csv"`)
  res.send(`﻿${csv}`)
})

app.get('/api/plan', (_req, res) => {
  res.json(planReport())
})

// Body: {plan, debts?: [{id, apr, promo_apr, promo_end, min_payment}]}.
app.put('/api/plan', (req, res) => {
  savePlan(req.body?.plan)
  const terms = Array.isArray(req.body?.debts) ? req.body.debts : []
  // Only the fields sent are changed; a missing field leaves the account's value alone.
  for (const t of terms) {
    if (typeof t?.id !== 'string') continue
    const fields = Object.fromEntries(['apr', 'promo_apr', 'promo_end', 'min_payment'].filter((k) => k in t).map((k) => [k, t[k]]))
    updateAccount(t.id, fields)
  }
  res.json(planReport())
})

app.delete('/api/plan', (_req, res) => {
  resetPlan()
  res.json(planReport())
})

// Reads a written plan with Claude and returns it as plan settings for the
// editor to show; nothing is saved until the user saves.
app.post('/api/plan/import', async (req, res) => {
  res.json(await importPlan(String(req.body?.text ?? '')))
})

// For the Daily Briefing add-on: ?generate=1 creates today's text if missing.
app.get('/api/briefing', async (req, res) => {
  let briefing = cachedBriefing()
  if (!briefing && req.query.generate && (await aiAvailable())) briefing = await generateBriefing()
  res.json({ briefing, data: briefingData() })
})

app.post('/api/briefing', async (_req, res) => {
  res.json({ briefing: await generateBriefing() })
})

// Compact snapshot for the Daily Briefing add-on and other HA consumers.
app.get('/api/summary', (_req, res) => {
  const month = currentMonth()
  const rows = budgetRows(month)
  const expenses = rows.filter((r) => r.kind === 'expense')
  const accounts = db.prepare('SELECT name, org_name, type, balance, balance_date FROM accounts ORDER BY type, name').all() as any[]
  const assets = accounts.reduce((s, a) => s + Math.max(0, a.balance ?? 0), 0)
  const debts = accounts.reduce((s, a) => s + Math.max(0, -(a.balance ?? 0)), 0)
  const in7 = new Date(Date.parse(today()) + 7 * 86400000).toISOString().slice(0, 10)
  res.json({
    asOf: meta.get('last_sync'),
    month,
    netWorth: assets - debts,
    assets,
    debts,
    spent: expenses.reduce((s, r) => s + r.spent, 0),
    budgeted: expenses.reduce((s, r) => s + r.budget, 0),
    income: -rows.filter((r) => r.kind === 'income').reduce((s, r) => s + r.spent, 0) || 0,
    saved: -rows.filter((r) => r.kind === 'savings').reduce((s, r) => s + r.spent, 0) || 0,
    // budget is the monthly target; with rollover on, over means over `available` (target plus carry).
    overBudget: expenses.filter((r) => r.budget > 0 && r.spent > r.available)
      .map((r) => ({ category: r.name, spent: r.spent, budget: r.budget, available: r.available, carry: r.carry })),
    accounts,
    recent: db.prepare(`
      SELECT t.date, COALESCE(t.merchant, t.name) AS description, t.amount, c.name AS category, a.name AS account
      FROM ledger t LEFT JOIN categories c ON c.id = t.category_id LEFT JOIN accounts a ON a.id = t.account_id
      WHERE t.amount > 0 ORDER BY t.date DESC, t.amount DESC LIMIT 10`).all(),
    insight: (db.prepare('SELECT content FROM insights WHERE month = ?').get(month) as { content: string } | undefined)?.content ?? null,
    upcoming: detectRecurring()
      .filter((r) => !r.stopped && r.nextDate >= today() && r.nextDate <= in7)
      .map((r) => ({ merchant: r.merchant, amount: r.amount, due: r.nextDate })),
    issues: syncHealth().issues,
    briefing: cachedBriefing()?.text ?? null,
    plan: planBrief(),
    safeToSpend: safeToSpendBrief(),
    toReview: toReview(),
    // Added in 0.8.0. A failure here leaves the field null rather than breaking the summary.
    forecast: orNull(forecastBrief),
    cardsDue: orNull(() => cardsDue().filter((c) => c.message)
      .map((c) => ({ name: c.name, due: c.due, lastDue: c.lastDue, status: c.status, lastPayment: c.lastPayment, message: c.message }))),
    owedToYou: orNull(owedBrief),
    // Added in 0.9.0: yearly bills' set-aside this month, ones behind and ones due within 30 days.
    yearlyBills: orNull(yearlyBrief),
  })
})

// ---- Yearly bills (Plan tab) ----

const billId = (req: express.Request) => Number(req.params.id)
const yearlyReport = () => ({ month: currentMonth(), held: heldIn(), bills: yearlyBills(), suggestions: yearlySuggestions() })

app.get('/api/yearly', (_req, res) => {
  res.json(yearlyReport())
})

// Body: {name, amount, due, months, saved?, match?}.
app.post('/api/yearly', (req, res) => {
  const parsed = parseBill(req.body)
  if ('error' in parsed) return res.status(400).json({ error: parsed.error })
  if ((db.prepare('SELECT COUNT(*) AS n FROM yearly_bills').get() as { n: number }).n >= 100) {
    return res.status(400).json({ error: 'That is a lot of yearly bills. Remove some first.' })
  }
  addBill(parsed.value as BillInput)
  void refreshHomeAssistant()
  res.json(yearlyReport())
})

app.patch('/api/yearly/:id', (req, res) => {
  const parsed = parseBill(req.body, true)
  if ('error' in parsed) return res.status(400).json({ error: parsed.error })
  if (!updateBill(billId(req), parsed.value)) return res.status(404).json({ error: 'No such bill' })
  void refreshHomeAssistant()
  res.json(yearlyReport())
})

app.delete('/api/yearly/:id', (req, res) => {
  if (!deleteBill(billId(req))) return res.status(404).json({ error: 'No such bill' })
  void refreshHomeAssistant()
  res.json(yearlyReport())
})

// This month's share is set aside (adds it to what's saved, once a month).
app.post('/api/yearly/:id/set-aside', (req, res) => {
  const r = markSetAside(billId(req))
  if (r === 'missing') return res.status(404).json({ error: 'No such bill' })
  if (r === 'already') return res.status(400).json({ error: "This month's share is already set aside." })
  void refreshHomeAssistant()
  res.json(yearlyReport())
})

app.post('/api/yearly/:id/undo', (req, res) => {
  if (!undoSetAside(billId(req))) return res.status(400).json({ error: "There's nothing set aside this month to undo." })
  void refreshHomeAssistant()
  res.json(yearlyReport())
})

app.post('/api/yearly/set-aside-all', (_req, res) => {
  markAllSetAside()
  void refreshHomeAssistant()
  res.json(yearlyReport())
})

// Body: {key}. A suggested yearly bill that isn't one.
app.post('/api/yearly/dismiss', (req, res) => {
  if (typeof req.body?.key !== 'string' || !req.body.key) return res.status(400).json({ error: 'Missing key' })
  dismissSuggestion(req.body.key)
  res.json(yearlyReport())
})

// Body: {held: 'checking' | 'elsewhere'}: where the set-aside money stays.
app.put('/api/yearly/settings', (req, res) => {
  if (!['checking', 'elsewhere'].includes(req.body?.held)) return res.status(400).json({ error: 'held is checking or elsewhere' })
  setHeldIn(req.body.held)
  void refreshHomeAssistant()
  res.json(yearlyReport())
})

// ---- Home Assistant sensors and phone alerts (Accounts tab) ----

app.get('/api/homeassistant', async (_req, res) => {
  res.json(await homeAssistantStatus())
})

// Body: {on?: {kind: boolean}, cardDays?, quiet?}.
app.put('/api/homeassistant/alerts', async (req, res) => {
  const error = saveAlertSettings(req.body ?? {})
  if (error) return res.status(400).json({ error })
  res.json(await homeAssistantStatus())
})

app.post('/api/homeassistant/test', async (_req, res) => {
  try {
    res.json({ ok: true, service: await sendTestAlert() })
  } catch (err: any) {
    res.status(400).json({ error: err.message })
  }
})

// Sends the sensors and checks the alerts now (this also runs after each sync and every 30 minutes).
app.post('/api/homeassistant/refresh', async (_req, res) => {
  await refreshHomeAssistant()
  res.json(await homeAssistantStatus())
})

app.get('/api/insights', (req, res) => {
  const month = String(req.query.month || currentMonth())
  res.json(db.prepare('SELECT month, content, created_at FROM insights WHERE month = ?').get(month) ?? null)
})

app.post('/api/insights', async (req, res) => {
  const month = String(req.body.month || currentMonth())
  res.json({ month, content: await generateInsights(month) })
})

app.post('/api/ask', async (req, res) => {
  res.json(await ask(String(req.body.question)))
})

// Read-only SQL, used by scripts/query.mjs so Claude Code can analyze the data.
app.post('/api/query', (req, res) => {
  res.json({ rows: runReadOnly(String(req.body.sql)) })
})

app.use(express.static(path.resolve(import.meta.dirname, '../dist')))

app.use((err: any, _req: express.Request, res: express.Response, _next: express.NextFunction) => {
  console.error(err)
  res.status(500).json({ error: err?.message || 'Server error' })
})

function refile() {
  const n = refileNewCategories()
  if (n) console.log(`Moved ${n} earlier charges into new categories`)
}
refile()

const host = config.isAddon ? '0.0.0.0' : '127.0.0.1'
app.listen(config.port, host, () => {
  console.log(`Budget app listening on http://${host}:${config.port} (SimpleFIN: ${isConnected() ? 'connected' : 'not connected'}, Claude model: ${config.claudeModel})`)
})

function backup() {
  try {
    const file = backupDb()
    console.log(file ? `Backed up database to ${file}` : 'Skipped backup: no accounts yet')
  } catch (err: any) {
    console.error('Backup failed:', err.message)
  }
}

// Once a day: sync (SimpleFIN allows ~24 requests a day), write the daily
// briefing, then back up. At startup, only the parts that are overdue run.
const DAY_MS = 24 * 60 * 60 * 1000
const overdue = (key: string) => {
  const last = meta.get(key)
  return !last || Date.now() - Date.parse(last) > 20 * 60 * 60 * 1000
}
// Older history comes in a few 90-day windows per run (see fetchOlderHistory),
// at most once every 20 hours so restarts don't use up SimpleFIN's daily requests.
async function olderHistory() {
  if (!isConnected() || historyState()?.done || !overdue('last_history_run')) return
  meta.set('last_history_run', new Date().toISOString())
  try {
    const { added, state } = await fetchOlderHistory()
    console.log(`Older history: ${added} transactions added${state?.done ? ', reached the start of what SimpleFIN has' : `, back to ${state?.before ?? '?'} so far`}`)
    if (added) await categorizeWithAi(Math.max(200, added))
  } catch (err: any) {
    console.error('Fetching older history failed:', err.message)
  }
}
async function dailyJob() {
  if (isConnected()) await syncAndCategorize().catch((err) => console.error('Scheduled sync failed:', err.message))
  await olderHistory()
  if (await aiAvailable()) await generateBriefing().catch((err) => console.error('Briefing failed:', err.message))
  backup()
}
setInterval(dailyJob, DAY_MS)
async function startup() {
  if (!isConnected() && config.simplefinSetupToken) {
    try {
      await claimSetupToken(config.simplefinSetupToken)
      console.log('Claimed SimpleFIN setup token')
    } catch (err: any) {
      console.error('SimpleFIN setup token claim failed:', err.message)
    }
  }
  if (overdue('last_sync')) await dailyJob()
  else {
    if (overdue('last_backup')) backup()
    await olderHistory()
  }
}
startup()
startHomeAssistant()
