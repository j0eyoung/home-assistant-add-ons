import { useEffect, useState } from 'react'

// Paths are relative (no leading slash) so requests stay inside the
// Home Assistant ingress prefix the page is served from.
export async function api<T = any>(path: string, method = 'GET', body?: unknown): Promise<T> {
  const res = await fetch(`api/${path}`, {
    method,
    headers: body ? { 'Content-Type': 'application/json' } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  })
  const data = await res.json().catch(() => ({}))
  if (!res.ok) throw new Error(data.error || `Request failed (${res.status})`)
  return data
}

export const money = (n: number | null | undefined) =>
  n == null ? '—' : n.toLocaleString('en-US', { style: 'currency', currency: 'USD' })

// Whole dollars, for headline numbers and chart labels.
export const dollars = (n: number | null | undefined) =>
  n == null ? '—' : n.toLocaleString('en-US', { style: 'currency', currency: 'USD', maximumFractionDigits: 0 })

// The local date and month: UTC would show next month on the month's last evening.
const ymd = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
export const todayLocal = () => ymd(new Date())
// The local date n days ago.
export const daysAgoLocal = (n: number) => {
  const d = new Date()
  d.setDate(d.getDate() - n)
  return ymd(d)
}
export const thisMonth = () => todayLocal().slice(0, 7)

export function addMonths(month: string, n: number): string {
  const [y, m] = month.split('-').map(Number)
  return new Date(Date.UTC(y, m - 1 + n, 1)).toISOString().slice(0, 7)
}

export const monthLabel = (month: string, withYear = true) =>
  new Date(`${month}-01T00:00:00Z`).toLocaleString('en-US', { month: 'short', year: withYear ? 'numeric' : undefined, timeZone: 'UTC' })

// True on phone-width screens, kept current as the window resizes.
export function useNarrow(query = '(max-width: 640px)') {
  const [narrow, setNarrow] = useState(() => window.matchMedia(query).matches)
  useEffect(() => {
    const m = window.matchMedia(query)
    const update = () => setNarrow(m.matches)
    m.addEventListener('change', update)
    return () => m.removeEventListener('change', update)
  }, [query])
  return narrow
}

// Per-viewer UI preferences; storage can be unavailable (private window), so never rely on it.
export const pref = {
  get: (key: string, fallback: string) => {
    try {
      return localStorage.getItem(`budget.${key}`) ?? fallback
    } catch {
      return fallback
    }
  },
  set: (key: string, value: string) => {
    try {
      localStorage.setItem(`budget.${key}`, value)
    } catch {
      // ignore
    }
  },
}

export type Category = { id: number; name: string; kind: 'expense' | 'income' | 'savings' | 'transfer' | 'reimbursable'; track?: number }
// rollover: unspent budget carries into next month since rolloverFrom; carry is
// what earlier months left (negative = overspent); available = budget + carry.
export type BudgetRow = Category & {
  budget: number; spent: number; prev: number; avg3: number; track: number
  rollover: number; rolloverFrom: string | null; carry: number; available: number
}
export type OwedBrief = { total: number; count: number; oldest: string | null }
export type Status = {
  connected: boolean
  lastSync: string | null
  aiConfigured: boolean
  health?: { issues: string[]; lastBackup: string | null }
  // Transactions in the review queue (see NEEDS_REVIEW in server/db.ts).
  toReview?: number
  // Reimbursable charges still waiting to be paid back.
  owedToYou?: OwedBrief
  // How far back bank-synced history goes; done once SimpleFIN has no older history.
  history?: { oldest: string | null; done: boolean; error: string | null }
}

// Dates with the year: "Jul 3, 2026".
export const fullDate = (d: string) =>
  new Date(`${d}T00:00:00Z`).toLocaleString('en-US', { month: 'short', day: 'numeric', year: 'numeric', timeZone: 'UTC' })

// Short dates for lists: "Nov 28" (and the year when it isn't this year).
export const shortDate = (d: string) =>
  new Date(`${d}T00:00:00Z`).toLocaleString('en-US', {
    month: 'short', day: 'numeric', year: d.slice(0, 4) === thisMonth().slice(0, 4) ? undefined : 'numeric', timeZone: 'UTC',
  })
export type Split = { id: number; transaction_id: string; amount: number; category_id: number }
export type Transaction = {
  id: string
  date: string
  name: string
  merchant: string | null
  amount: number
  pending: number
  category_id: number | null
  category_source: string
  reviewed: number
  notes: string | null
  // On a Reimbursable charge: the deposit that paid it back, 'manual', or null while owed.
  repaid_by?: string | null
  account_name: string | null
  splits: Split[]
}
