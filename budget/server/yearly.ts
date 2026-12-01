import { db, meta } from './db.ts'
import { currentMonth, today } from './queries.ts'
import { detectRecurring, normalize } from './recurring.ts'

// Yearly and other irregular bills (insurance, registration, annual
// subscriptions): each gets a monthly set-aside, what's still needed divided by
// the months left before it's due, so the bill is covered when it comes. The
// money set aside counts as spoken for in weekly safe-to-spend and Until
// payday. "Set aside" is the user's tap each month (the app can't see an
// envelope inside checking); what's set aside so far can also be typed in.

type Row = {
  id: number
  name: string
  amount: number
  due: string
  months: number
  saved: number
  match: string | null
  marked_month: string | null
  marked_amount: number | null
}

export type YearlyStatus = 'ready' | 'on track' | 'behind'
export type YearlyBill = {
  id: number
  name: string
  amount: number
  due: string // next due date
  months: number // how often it comes: 12 = every year
  saved: number // set aside so far
  match: string | null // normalized store name its charges show as
  needed: number // still to set aside
  monthsLeft: number // months to set it aside in: this one, up to the due month
  share: number // this month's set-aside (what was set aside, once tapped)
  marked: boolean // this month's share has been set aside
  thenMonthly: number // each later month's share, once this month's is set aside
  steady: number // amount / months: the usual monthly share
  status: YearlyStatus
  message: string | null // why it's behind
}

// Due dates this many days past roll on to the next one (the bill is paid).
const GRACE_DAYS = 3
// "Behind": the share now needed is over 20% (and $5) above the usual one.
const BEHIND_RATIO = 1.2
const BEHIND_MIN = 5

const DAY = 86400000
const round = (n: number) => Math.round(n * 100) / 100
const dayNum = (date: string) => Math.round(Date.parse(`${date}T00:00:00Z`) / DAY)
const monthIndex = (ym: string) => Number(ym.slice(0, 4)) * 12 + Number(ym.slice(5, 7)) - 1
const usd = (n: number) => `$${Math.round(n).toLocaleString('en-US')}`
const shortDate = (d: string) => new Date(`${d}T00:00:00Z`).toLocaleString('en-US', { month: 'short', day: 'numeric', year: 'numeric', timeZone: 'UTC' })
const monthName = (ym: string) => new Date(`${ym}-01T00:00:00Z`).toLocaleString('en-US', { month: 'long', timeZone: 'UTC' })
export const realDate = (d: string) =>
  /^\d{4}-\d{2}-\d{2}$/.test(d) && !Number.isNaN(Date.parse(`${d}T00:00:00Z`)) && new Date(`${d}T00:00:00Z`).toISOString().slice(0, 10) === d

// The same day n months later (the month's last day when it's shorter).
export function addMonthsToDate(date: string, n: number): string {
  const [y, m, d] = date.split('-').map(Number)
  const first = new Date(Date.UTC(y, m - 1 + n, 1))
  const last = new Date(Date.UTC(first.getUTCFullYear(), first.getUTCMonth() + 1, 0)).getUTCDate()
  return `${first.toISOString().slice(0, 7)}-${String(Math.min(d, last)).padStart(2, '0')}`
}

// Where the set-aside money stays: in the Until payday account (so it isn't
// free there), or moved to another account each month.
export type Held = 'checking' | 'elsewhere'
export const heldIn = (): Held => (meta.get('yearly_held') === 'elsewhere' ? 'elsewhere' : 'checking')
export function setHeldIn(v: unknown) {
  if (v === 'elsewhere') meta.set('yearly_held', 'elsewhere')
  else meta.delete('yearly_held')
}

// A due date more than GRACE_DAYS past moves on by the bill's interval, and the
// bill's amount comes off what was set aside (it paid the bill).
function rollBills() {
  const limit = dayNum(today()) - GRACE_DAYS
  const rows = db.prepare('SELECT id, amount, due, months, saved FROM yearly_bills').all() as Row[]
  for (const r of rows) {
    if (dayNum(r.due) >= limit) continue
    let due = r.due
    let saved = r.saved
    for (let n = 0; dayNum(due) < limit && n < 200; n++) {
      due = addMonthsToDate(due, r.months)
      saved = Math.max(0, round(saved - r.amount))
    }
    db.prepare('UPDATE yearly_bills SET due = ?, saved = ?, marked_month = NULL, marked_amount = NULL WHERE id = ?').run(due, saved, r.id)
  }
}

function status(r: Row, month = currentMonth()): YearlyBill {
  const now = monthIndex(month)
  const due = monthIndex(r.due.slice(0, 7))
  const marked = r.marked_month === month
  const needed = Math.max(0, round(r.amount - r.saved))
  const monthsLeft = Math.max(1, due - now)
  let share: number
  let thenMonthly: number
  if (marked) {
    share = r.marked_amount ?? 0
    const rest = due - now - 1
    thenMonthly = needed > 0 ? round(rest >= 1 ? needed / rest : needed) : 0
  } else {
    share = round(needed / monthsLeft)
    thenMonthly = monthsLeft > 1 ? round((needed - share) / (monthsLeft - 1)) : 0
  }
  const steady = round(r.amount / Math.max(1, r.months))
  const pace = marked ? thenMonthly : share
  const behind = needed > 0 && pace > steady * BEHIND_RATIO && pace - steady >= BEHIND_MIN
  return {
    id: r.id,
    name: r.name,
    amount: r.amount,
    due: r.due,
    months: r.months,
    saved: r.saved,
    match: r.match,
    needed,
    monthsLeft,
    share,
    marked,
    thenMonthly,
    steady,
    status: needed <= 0 ? 'ready' : behind ? 'behind' : 'on track',
    message: behind
      ? `${r.name}: ${usd(r.saved)} set aside of ${usd(r.amount)} due ${shortDate(r.due)}. It now needs ${usd(pace)} a month, more than the usual ${usd(steady)}.`
      : null,
  }
}

export function yearlyBills(): YearlyBill[] {
  rollBills()
  const month = currentMonth()
  return (db.prepare('SELECT * FROM yearly_bills ORDER BY due, name').all() as Row[]).map((r) => status(r, month))
}

// Store names whose charges belong to a yearly bill: its own match, and its name.
export function linkedKeys(bills = yearlyBills()): Set<string> {
  const keys = new Set<string>()
  for (const b of bills) {
    if (b.match) keys.add(b.match)
    const k = normalize(b.name)
    if (k) keys.add(k)
  }
  return keys
}

// ---- Editing ----

export type BillInput = { name: string; amount: number; due: string; months: number; saved: number; match: string | null }

// Checks a bill from the browser. partial: only the fields sent (an edit).
export function parseBill(body: any, partial = false): { value: Partial<BillInput> } | { error: string } {
  const b = body ?? {}
  const value: Partial<BillInput> = {}
  if (!partial || 'name' in b) {
    const name = String(b.name ?? '').trim().replace(/\s+/g, ' ')
    if (!name) return { error: 'Give the bill a name.' }
    if (name.length > 60) return { error: 'Keep the name under 60 characters.' }
    value.name = name
  }
  if (!partial || 'amount' in b) {
    const amount = round(Number(b.amount))
    if (b.amount === '' || b.amount == null || !Number.isFinite(amount) || amount <= 0 || amount >= 1e9) return { error: 'Enter how much the bill is.' }
    value.amount = amount
  }
  if (!partial || 'due' in b) {
    const due = String(b.due ?? '')
    if (!realDate(due)) return { error: 'Enter the date the bill is next due.' }
    value.due = due
  }
  if (!partial || 'months' in b) {
    const months = Number(b.months ?? 12)
    if (!Number.isInteger(months) || months < 1 || months > 60) return { error: 'How often it comes must be between 1 and 60 months.' }
    value.months = months
  }
  if (!partial || 'saved' in b) {
    const saved = b.saved === '' || b.saved == null ? 0 : round(Number(b.saved))
    if (!Number.isFinite(saved) || saved < 0 || saved >= 1e9) return { error: 'What you have set aside must be zero or more.' }
    value.saved = saved
  }
  if (!partial || 'match' in b) {
    const match = normalize(String(b.match ?? '')).slice(0, 80)
    value.match = match || null
  }
  return { value }
}

export function addBill(v: BillInput): number {
  const info = db.prepare('INSERT INTO yearly_bills (name, amount, due, months, saved, match, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)')
    .run(v.name, v.amount, v.due, v.months, v.saved, v.match, new Date().toISOString())
  // A suggestion that's been added is no longer suggested (it's linked now).
  return Number(info.lastInsertRowid)
}

export function updateBill(id: number, v: Partial<BillInput>): boolean {
  if (!db.prepare('SELECT 1 FROM yearly_bills WHERE id = ?').get(id)) return false
  for (const [key, value] of Object.entries(v)) {
    if (!['name', 'amount', 'due', 'months', 'saved', 'match'].includes(key)) continue
    db.prepare(`UPDATE yearly_bills SET ${key} = ? WHERE id = ?`).run(value as string | number | null, id)
  }
  // Typing what's set aside replaces this month's tap; there's nothing left to undo.
  if ('saved' in v) db.prepare('UPDATE yearly_bills SET marked_month = NULL, marked_amount = NULL WHERE id = ?').run(id)
  return true
}

export function deleteBill(id: number): boolean {
  return Number(db.prepare('DELETE FROM yearly_bills WHERE id = ?').run(id).changes) > 0
}

// This month's share is set aside: it's added to what's saved, once a month.
export function markSetAside(id: number): 'ok' | 'missing' | 'already' {
  const b = yearlyBills().find((x) => x.id === id)
  if (!b) return 'missing'
  if (b.marked) return 'already'
  if (b.share <= 0) return 'ok'
  db.prepare('UPDATE yearly_bills SET saved = ?, marked_month = ?, marked_amount = ? WHERE id = ?').run(round(b.saved + b.share), currentMonth(), b.share, id)
  return 'ok'
}

export function markAllSetAside(): number {
  let n = 0
  for (const b of yearlyBills()) if (!b.marked && b.share > 0 && markSetAside(b.id) === 'ok') n++
  return n
}

export function undoSetAside(id: number): boolean {
  const r = db.prepare('SELECT saved, marked_month, marked_amount FROM yearly_bills WHERE id = ?').get(id) as Row | undefined
  if (!r || r.marked_month !== currentMonth()) return false
  db.prepare('UPDATE yearly_bills SET saved = ?, marked_month = NULL, marked_amount = NULL WHERE id = ?').run(Math.max(0, round(r.saved - (r.marked_amount ?? 0))), id)
  return true
}

// ---- Suggestions from the bills recurring detection already finds ----

export type Suggestion = {
  key: string
  name: string
  category: string
  amount: number // the latest charge
  average: number
  variable: boolean
  months: number
  lastDate: string
  due: string
  count: number
}

const dismissed = (): string[] => {
  try {
    const v = JSON.parse(meta.get('yearly_dismissed') || '[]')
    return Array.isArray(v) ? v.filter((x) => typeof x === 'string') : []
  } catch {
    return []
  }
}

export function dismissSuggestion(key: string) {
  const k = String(key ?? '').slice(0, 200)
  if (!k) return
  meta.set('yearly_dismissed', JSON.stringify([...new Set([...dismissed(), k])].slice(-200)))
}

// Yearly and quarterly charges the Recurring tab finds that aren't a yearly
// bill yet and weren't waved off. The amounts are the bank's, shown as such;
// nothing is added until the user confirms it.
export function yearlySuggestions(bills = yearlyBills()): Suggestion[] {
  const linked = linkedKeys(bills)
  const skip = new Set(dismissed())
  const limit = dayNum(today()) - GRACE_DAYS
  return detectRecurring()
    .filter((r) => !r.stopped && (r.cadence === 'yearly' || r.cadence === 'quarterly') && !linked.has(r.key) && !skip.has(r.key))
    .map((r) => {
      const months = r.cadence === 'yearly' ? 12 : 3
      let due = r.nextDate
      for (let n = 0; dayNum(due) < limit && n < 50; n++) due = addMonthsToDate(due, months)
      return {
        key: r.key, name: r.merchant, category: r.category, amount: round(r.amount), average: round(r.average), variable: r.variable,
        months, lastDate: r.lastDate, due, count: r.count,
      }
    })
}

// ---- What other parts of the app take from it ----

// Weekly safe-to-spend: each bill's set-aside this month is spoken for, like a
// regular bill. keys: stores whose charges are paid from the funds.
export function yearlyMonthly(): { bills: { key: string; merchant: string; category: string; monthly: number }[]; keys: Set<string> } {
  const bills = yearlyBills()
  return {
    bills: bills.filter((b) => b.share > 0).map((b) => ({ key: `yearly-${b.id}`, merchant: b.name, category: 'Set aside for a yearly bill', monthly: Math.round(b.share) })),
    keys: linkedKeys(bills),
  }
}

export type SetAsideItem = { date: string; label: string; amount: number; kind: 'bill' | 'set-aside' }

// Until payday: money for yearly bills that isn't free between today and
// `until`. A bill due in that time comes out on its due date (less what was
// moved to another account, which pays part of it). Otherwise what's already
// set aside stays put (when it's kept in this account), and this month's
// share, and next month's when payday is after the 1st, are spoken for.
export function yearlyForecast(now: string, until: string): { items: SetAsideItem[]; keys: Set<string> } {
  const bills = yearlyBills()
  const held = heldIn()
  const month = now.slice(0, 7)
  const next = addMonthsToDate(`${month}-01`, 1)
  const items: SetAsideItem[] = []
  let kept = 0
  let thisShare = 0
  let nextShare = 0
  for (const b of bills) {
    if (b.due >= now && b.due <= until) {
      const amount = round(held === 'checking' ? b.amount : Math.max(0, b.amount - b.saved))
      if (amount > 0) items.push({ date: b.due, label: `${b.name} (yearly bill)`, amount, kind: 'bill' })
      continue
    }
    if (b.due < now) continue // due in the last few days: taken as paid
    if (held === 'checking') kept += b.saved
    if (!b.marked) thisShare += b.share
    if (next <= until) nextShare += b.thenMonthly
  }
  if (kept > 0) items.push({ date: now, label: 'Set aside for yearly bills so far', amount: round(kept), kind: 'set-aside' })
  if (thisShare > 0) items.push({ date: now, label: `${monthName(month)}'s set-aside for yearly bills`, amount: round(thisShare), kind: 'set-aside' })
  if (nextShare > 0) items.push({ date: next, label: `${monthName(next.slice(0, 7))}'s set-aside for yearly bills`, amount: round(nextShare), kind: 'set-aside' })
  return { items, keys: linkedKeys(bills) }
}

// For /api/summary, the daily briefing and the Home Assistant sensor.
export function yearlyBrief() {
  const bills = yearlyBills()
  if (!bills.length) return null
  const soon = dayNum(today()) + 30
  return {
    setAsideThisMonth: round(bills.reduce((s, b) => s + b.share, 0)),
    stillToSetAside: round(bills.filter((b) => !b.marked).reduce((s, b) => s + b.share, 0)),
    setAsideSoFar: round(bills.reduce((s, b) => s + b.saved, 0)),
    behind: bills.filter((b) => b.status === 'behind')
      .map((b) => ({ name: b.name, due: b.due, amount: b.amount, saved: b.saved, perMonth: b.marked ? b.thenMonthly : b.share, message: b.message })),
    dueSoon: bills.filter((b) => dayNum(b.due) <= soon)
      .map((b) => ({ name: b.name, due: b.due, amount: b.amount, saved: b.saved, short: b.needed })),
  }
}
