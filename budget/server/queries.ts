import { db } from './db.ts'

// The local date (the add-on gets Home Assistant's time zone in TZ). UTC would
// turn the evening into tomorrow, and the month's last evening into next month.
export const today = () => {
  const d = new Date()
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}
export const currentMonth = () => today().slice(0, 7)

export function addMonths(month: string, n: number): string {
  const [y, m] = month.split('-').map(Number)
  return new Date(Date.UTC(y, m - 1 + n, 1)).toISOString().slice(0, 7)
}

// The first day every regularly used spending account (checking, cards) has
// history for. An imported file can reach further back for one account than
// bank sync does for the rest, so averages only count months all of them cover.
export function historyStart(): string | null {
  const row = db.prepare(`
    SELECT MAX(first) AS d FROM (
      SELECT MIN(t.date) AS first FROM transactions t JOIN accounts a ON a.id = t.account_id
      WHERE t.pending = 0 AND a.type IN ('depository', 'credit')
      GROUP BY t.account_id HAVING COUNT(*) >= 10)`).get() as { d: string | null }
  return row.d ?? (db.prepare('SELECT MIN(date) AS d FROM transactions WHERE pending = 0').get() as { d: string | null }).d
}

export type BudgetRow = {
  id: number
  name: string
  kind: string
  track: number
  budget: number
  spent: number
  prev: number
  avg3: number
  // Budget rollover (0.9.0): rollover 1 = on since rolloverFrom (YYYY-MM).
  // carry is what earlier months left (negative = overspent); available is
  // this month's budget plus carry, the figure "left" and "over" are taken from.
  rollover: number
  rolloverFrom: string | null
  carry: number
  available: number
}

const round = (n: number) => Math.round(n * 100) / 100

// A category's monthly target in a past month: the latest change at or before
// it (budget_history), else today's target.
function budgetAt(history: { month: string; amount: number }[], month: string, current: number): number {
  let amount: number | null = null
  for (const h of history) if (h.month <= month) amount = h.amount
  return amount ?? current
}

// Sets (amount > 0) or removes a category's monthly target, and records the
// change for budget rollover. A category's first change also records what it
// was before, so earlier months keep the target they had.
export function setBudget(categoryId: number, amount: number) {
  const before = (db.prepare('SELECT amount FROM budgets WHERE category_id = ?').get(categoryId) as { amount: number } | undefined)?.amount ?? 0
  if (amount > 0) db.prepare('INSERT OR REPLACE INTO budgets (category_id, amount) VALUES (?, ?)').run(categoryId, amount)
  else db.prepare('DELETE FROM budgets WHERE category_id = ?').run(categoryId)
  if (before === Math.max(0, amount)) return
  if (!db.prepare('SELECT 1 FROM budget_history WHERE category_id = ?').get(categoryId)) {
    db.prepare(`INSERT INTO budget_history (category_id, month, amount) VALUES (?, '0000-00', ?)`).run(categoryId, before)
  }
  db.prepare('INSERT OR REPLACE INTO budget_history (category_id, month, amount) VALUES (?, ?, ?)').run(categoryId, currentMonth(), Math.max(0, amount))
}

// What each rollover category carries into `month`: for every month from the
// one rollover was turned on until the month before, that month's target
// minus what was spent (pending charges included, like the month's own figure).
function carries(rows: { id: number; kind: string; budget: number; rollover: number; rolloverFrom: string | null }[], month: string): Map<number, number> {
  const out = new Map<number, number>()
  const rolling = rows.filter((r) => r.kind === 'expense' && r.rollover && r.budget > 0 && r.rolloverFrom && r.rolloverFrom < month)
  if (!rolling.length) return out
  const from = rolling.reduce((m, r) => (r.rolloverFrom! < m ? r.rolloverFrom! : m), month)
  const ids = rolling.map((r) => r.id)
  const marks = ids.map(() => '?').join(', ')
  const spent = new Map<string, number>()
  for (const s of db.prepare(`
    SELECT category_id AS id, substr(date, 1, 7) AS m, SUM(amount) AS total FROM ledger
    WHERE category_id IN (${marks}) AND substr(date, 1, 7) >= ? AND substr(date, 1, 7) < ? GROUP BY 1, 2`)
    .all(...ids, from, month) as { id: number; m: string; total: number }[]) spent.set(`${s.id}|${s.m}`, s.total)
  const history = new Map<number, { month: string; amount: number }[]>()
  for (const h of db.prepare(`SELECT category_id AS id, month, amount FROM budget_history WHERE category_id IN (${marks}) ORDER BY month`)
    .all(...ids) as { id: number; month: string; amount: number }[]) {
    if (!history.has(h.id)) history.set(h.id, [])
    history.get(h.id)!.push(h)
  }
  for (const r of rolling) {
    let carry = 0
    // At most 20 years of months, in case of a bad date.
    for (let m = r.rolloverFrom!, n = 0; m < month && n < 240; m = addMonths(m, 1), n++) {
      carry += budgetAt(history.get(r.id) ?? [], m, r.budget) - (spent.get(`${r.id}|${m}`) ?? 0)
    }
    out.set(r.id, round(carry))
  }
  return out
}

// Per-category totals for a month, with last month and a 3-month average for
// comparison. Only months the synced history fully covers count toward the
// average, so a partial first month doesn't drag it down.
export function budgetRows(month: string): BudgetRow[] {
  const first = historyStart()
  const candidates = [1, 2, 3].map((n) => addMonths(month, -n))
  let avgMonths = first ? candidates.filter((m) => `${m}-01` >= first) : []
  if (!avgMonths.length && first) avgMonths = candidates.filter((m) => m >= first.slice(0, 7))
  const inList = avgMonths.length ? avgMonths.map(() => '?').join(', ') : `''`
  const rows = db.prepare(`
    SELECT c.id, c.name, c.kind, c.track, c.rollover, c.rollover_from AS rolloverFrom, COALESCE(b.amount, 0) AS budget,
      COALESCE((SELECT SUM(l.amount) FROM ledger l WHERE l.category_id = c.id AND substr(l.date, 1, 7) = ?), 0) AS spent,
      COALESCE((SELECT SUM(l.amount) FROM ledger l WHERE l.category_id = c.id AND substr(l.date, 1, 7) = ?), 0) AS prev,
      COALESCE((SELECT SUM(l.amount) FROM ledger l WHERE l.category_id = c.id AND substr(l.date, 1, 7) IN (${inList})), 0) AS sum3
    FROM categories c LEFT JOIN budgets b ON b.category_id = c.id
    ORDER BY c.kind, c.name`).all(month, addMonths(month, -1), ...avgMonths) as (Omit<BudgetRow, 'avg3' | 'carry' | 'available'> & { sum3: number })[]
  const carry = carries(rows, month)
  return rows.map(({ sum3, ...r }) => {
    const c = carry.get(r.id) ?? 0
    return { ...r, avg3: avgMonths.length ? sum3 / avgMonths.length : 0, carry: c, available: r.budget > 0 ? round(r.budget + c) : 0 }
  })
}
