import { safeToSpend } from './allowance.ts'
import { db, meta } from './db.ts'
import { cardsDue } from './debts.ts'
import { forecast } from './forecast.ts'
import { OUTSIDE, haAvailable, notify, notifyTarget, setState } from './ha.ts'
import { budgetRows, currentMonth, today } from './queries.ts'
import { yearlyBills } from './yearly.ts'

// Home Assistant sensors and phone alerts. Sensors are plain states sent after
// each sync and every 30 minutes. Alerts go to one phone through a notify
// service; each kind can be switched off, each alert goes out at most once a
// day (most only once: see `repeat`), and what was sent is kept in alert_log
// so a restart doesn't send it again. Outside Home Assistant all of it is
// skipped and the Accounts tab says so.

export const ALERT_KINDS = [
  { id: 'payday', title: 'Checking may run low', label: 'Checking may run low before payday', detail: 'When Until payday dips below the amount you keep there. Once per pay period.' },
  { id: 'card', title: 'Card payment due', label: 'A card or loan payment is due or missed', detail: 'Not on autopay and not paid yet: once a day, starting the number of days below before it is due. A missed payment: once.' },
  { id: 'category', title: 'Over budget', label: 'A category goes over its budget', detail: 'Once a month for each category, counting what rolled over.' },
  { id: 'week', title: "Week's spending money used up", label: "This week's safe-to-spend is used up", detail: 'Once a week.' },
  { id: 'fund', title: 'Yearly bill fund behind', label: 'A yearly bill fund falls behind', detail: 'When a bill needs noticeably more than its usual monthly share. Once a month for each bill.' },
] as const
export type AlertKind = (typeof ALERT_KINDS)[number]['id']
const KIND_IDS = ALERT_KINDS.map((k) => k.id) as string[]

export type Alert = { kind: AlertKind; key: string; message: string; repeat: 'daily' | 'once' }

// Alerts that come up overnight wait until morning (unless switched off).
export const QUIET = { from: 21, until: 8 }
export const inQuietHours = (hour: number) => hour >= QUIET.from || hour < QUIET.until

export type AlertSettings = { off: AlertKind[]; cardDays: number; quiet: boolean }
const DEFAULT_CARD_DAYS = 3

export function alertSettings(): AlertSettings {
  let raw: any = {}
  try {
    raw = JSON.parse(meta.get('alert_settings') || '{}') ?? {}
  } catch {
    // a broken value falls back to the defaults
  }
  const days = Number(raw.cardDays)
  return {
    off: (Array.isArray(raw.off) ? raw.off : []).filter((k: unknown) => KIND_IDS.includes(k as string)),
    cardDays: Number.isInteger(days) && days >= 1 && days <= 10 ? days : DEFAULT_CARD_DAYS,
    quiet: raw.quiet !== false,
  }
}

// Body: {on?: {kind: boolean}, cardDays?, quiet?}. Returns an error message for bad input.
export function saveAlertSettings(body: any): string | null {
  const current = alertSettings()
  const off = new Set<string>(current.off)
  if (body?.on != null) {
    if (typeof body.on !== 'object' || Array.isArray(body.on)) return 'on must list alert kinds.'
    for (const [kind, value] of Object.entries(body.on)) {
      if (!KIND_IDS.includes(kind)) return `There's no alert called ${String(kind).slice(0, 40)}.`
      if (value) off.delete(kind)
      else off.add(kind)
    }
  }
  let cardDays = current.cardDays
  if (body?.cardDays != null) {
    const n = Number(body.cardDays)
    if (!Number.isInteger(n) || n < 1 || n > 10) return 'Warn about card payments 1 to 10 days ahead.'
    cardDays = n
  }
  const quiet = body?.quiet == null ? current.quiet : Boolean(body.quiet)
  meta.set('alert_settings', JSON.stringify({ off: [...off], cardDays, quiet }))
  return null
}

const DAY = 86400000
const dayNum = (date: string) => Math.round(Date.parse(`${date}T00:00:00Z`) / DAY)
const usd = (n: number) => `${n < 0 ? '-' : ''}$${Math.round(Math.abs(n)).toLocaleString('en-US')}`
const shortDate = (d: string) => new Date(`${d}T00:00:00Z`).toLocaleString('en-US', { month: 'short', day: 'numeric', timeZone: 'UTC' })
const monthName = (ym: string) => new Date(`${ym}-01T00:00:00Z`).toLocaleString('en-US', { month: 'long', timeZone: 'UTC' })
const round = (n: number) => Math.round(n * 100) / 100

function guarded(what: string, f: () => void) {
  try {
    f()
  } catch (err: any) {
    console.error(`Checking ${what} for alerts failed:`, err.message)
  }
}

// Every money warning that holds right now, whether or not its phone alert is on.
export function currentAlerts(): Alert[] {
  const out: Alert[] = []
  const { cardDays } = alertSettings()
  const now = today()
  const month = currentMonth()
  guarded('payday', () => {
    const f = forecast()
    if (f?.warning) out.push({ kind: 'payday', key: `payday:${f.payday ?? f.until}`, message: f.warning, repeat: 'once' })
  })
  guarded('card payments', () => {
    const minimum = db.prepare('SELECT min_payment FROM accounts WHERE id = ?')
    for (const c of cardsDue()) {
      if (c.status === 'missed') {
        out.push({ kind: 'card', key: `card-missed:${c.id}:${c.lastDue}`, message: c.message ?? `${c.name} was due ${shortDate(c.lastDue)} and no payment has posted.`, repeat: 'once' })
        continue
      }
      const days = dayNum(c.due) - dayNum(now)
      if (c.autopay || (c.status !== 'due soon' && c.status !== 'not due yet') || days > cardDays) continue
      const amount = c.lastPayment?.amount ?? (minimum.get(c.id) as { min_payment: number | null } | undefined)?.min_payment ?? null
      const when = days <= 0 ? 'today' : days === 1 ? 'tomorrow' : shortDate(c.due)
      out.push({
        kind: 'card',
        key: `card-due:${c.id}:${c.due}`,
        message: `${c.name} is due ${when} and hasn't been paid yet${amount ? ` (last payment ${usd(amount)})` : ''}.`,
        repeat: 'daily',
      })
    }
  })
  guarded('budgets', () => {
    for (const r of budgetRows(month)) {
      if (r.kind !== 'expense' || r.budget <= 0 || r.spent <= r.available + 0.005) continue
      const carried = r.carry ? ` (with ${r.carry > 0 ? '+' : ''}${usd(r.carry)} from earlier months)` : ''
      out.push({
        kind: 'category',
        key: `category:${r.id}:${month}`,
        message: `${r.name} is ${usd(r.spent - r.available)} over its ${usd(r.available)} budget for ${monthName(month)}${carried}.`,
        repeat: 'once',
      })
    }
  })
  guarded('safe to spend', () => {
    const s = safeToSpend()
    if (s.weekly == null || s.left == null || s.left >= 0) return
    out.push({
      kind: 'week',
      key: `week:${s.weekStart}`,
      message: `This week's spending money is used up: ${usd(s.spent)} spent of ${usd(s.weekly)}, with ${s.daysLeft} ${s.daysLeft === 1 ? 'day' : 'days'} to go.`,
      repeat: 'once',
    })
  })
  guarded('yearly bills', () => {
    for (const b of yearlyBills()) {
      if (b.status === 'behind' && b.message) out.push({ kind: 'fund', key: `fund:${b.id}:${month}`, message: b.message, repeat: 'once' })
    }
  })
  return out
}

// ---- Phone alerts ----

type Check = { at: string; sent: number; waiting: number; skipped: string | null; error: string | null }
let lastCheck: Check | null = null

// Alerts not sent yet: never for 'once', not today for 'daily'.
function unsent(alerts: Alert[]): Alert[] {
  const day = today()
  const log = db.prepare('SELECT day FROM alert_log WHERE key = ?')
  return alerts.filter((a) => {
    const row = log.get(a.key) as { day: string } | undefined
    return !row || (a.repeat === 'daily' && row.day !== day)
  })
}

export async function checkAlerts(alerts = currentAlerts(), hour = new Date().getHours()): Promise<Check> {
  const settings = alertSettings()
  const waiting = unsent(alerts.filter((a) => !settings.off.includes(a.kind)))
  const done = (c: Omit<Check, 'at' | 'waiting'>) => (lastCheck = { at: new Date().toISOString(), waiting: waiting.length, ...c })
  if (!haAvailable()) return done({ sent: 0, skipped: OUTSIDE, error: null })
  if (!waiting.length) return done({ sent: 0, skipped: null, error: null })
  if (settings.quiet && inQuietHours(hour)) return done({ sent: 0, skipped: `Waiting until ${QUIET.until} am to send.`, error: null })
  const target = await notifyTarget()
  if (!target.service) return done({ sent: 0, skipped: target.problem, error: null })

  // One notification per kind, listing each new alert of that kind.
  const day = today()
  const record = db.prepare('INSERT OR REPLACE INTO alert_log (key, kind, day, sent_at) VALUES (?, ?, ?, ?)')
  let sent = 0
  let error: string | null = null
  for (const kind of ALERT_KINDS) {
    const these = waiting.filter((a) => a.kind === kind.id)
    if (!these.length) continue
    try {
      await notify(target.service, `Budget: ${kind.title}`, these.map((a) => a.message).join('\n'), `budget-${kind.id}`)
      for (const a of these) record.run(a.key, a.kind, day, new Date().toISOString())
      sent += these.length
    } catch (err: any) {
      error = err.message
      console.error(`Phone alert (${kind.id}) failed:`, err.message)
    }
  }
  db.prepare(`DELETE FROM alert_log WHERE sent_at < ?`).run(new Date(Date.now() - 120 * DAY).toISOString())
  return done({ sent, skipped: null, error })
}

export async function sendTestAlert(): Promise<string> {
  if (!haAvailable()) throw new Error(OUTSIDE)
  const target = await notifyTarget()
  if (!target.service) throw new Error(target.problem ?? 'No phone to send to.')
  await notify(target.service, 'Budget: test alert', 'Phone alerts from Budget are working. Tap to open the app.', 'budget-test')
  return target.service
}

// ---- Sensors ----

export type SensorState = { entity_id: string; state: string; attributes: Record<string, unknown> }
const money = (n: number | null | undefined) => (n == null || !Number.isFinite(n) ? 'unknown' : round(n).toFixed(2))
const USD = { unit_of_measurement: 'USD', device_class: 'monetary' }

export function sensorStates(alerts = currentAlerts()): SensorState[] {
  const out: SensorState[] = []
  const now = today()
  guarded('left before payday sensor', () => {
    const f = forecast()
    out.push({
      entity_id: 'sensor.budget_left_before_payday',
      state: money(f?.low.amount),
      attributes: {
        friendly_name: 'Budget left before payday', icon: 'mdi:calendar-clock', ...USD,
        account: f?.account.name ?? null, balance_now: f?.balance ?? null, payday: f?.payday ?? null, lowest_on: f?.low.date ?? null,
        keep_at_least: f?.threshold ?? null, running_low: Boolean(f?.warning), warning: f?.warning ?? null,
      },
    })
  })
  guarded('safe to spend sensor', () => {
    const s = safeToSpend()
    out.push({
      entity_id: 'sensor.budget_safe_to_spend_this_week',
      state: money(s.left),
      attributes: {
        friendly_name: 'Budget safe to spend this week', icon: 'mdi:wallet-outline', ...USD,
        weekly: s.weekly, spent: s.spent, days_left: s.daysLeft, per_day: s.left != null && s.left > 0 && s.daysLeft > 0 ? round(s.left / s.daysLeft) : 0,
        week_start: s.weekStart, week_end: s.weekEnd,
      },
    })
  })
  guarded('next card payment sensor', () => {
    const cards = cardsDue().sort((a, b) => a.due.localeCompare(b.due))
    const c = cards.find((x) => x.status !== 'paid') ?? cards[0]
    const min = c ? (db.prepare('SELECT min_payment FROM accounts WHERE id = ?').get(c.id) as { min_payment: number | null } | undefined)?.min_payment ?? null : null
    out.push({
      entity_id: 'sensor.budget_next_card_payment',
      state: c?.due ?? 'unknown',
      attributes: {
        friendly_name: 'Budget next card payment', icon: 'mdi:credit-card-clock-outline', device_class: 'date',
        account: c?.name ?? null, amount: c ? c.lastPayment?.amount ?? min : null, autopay: c?.autopay ?? null, paid: c ? c.status === 'paid' : null,
        status: c?.status ?? null, days_until: c ? dayNum(c.due) - dayNum(now) : null,
      },
    })
  })
  out.push({
    entity_id: 'sensor.budget_alerts',
    state: String(alerts.length),
    attributes: {
      friendly_name: 'Budget alerts', icon: 'mdi:alert-circle-outline', unit_of_measurement: 'alerts',
      alerts: alerts.map((a) => a.message), kinds: [...new Set(alerts.map((a) => a.kind))],
    },
  })
  guarded('yearly bills sensor', () => {
    const bills = yearlyBills()
    out.push({
      entity_id: 'sensor.budget_set_aside_this_month',
      state: money(bills.reduce((s, b) => s + b.share, 0)),
      attributes: {
        friendly_name: 'Budget set aside for yearly bills this month', icon: 'mdi:piggy-bank-outline', ...USD,
        still_to_set_aside: round(bills.filter((b) => !b.marked).reduce((s, b) => s + b.share, 0)),
        set_aside_so_far: round(bills.reduce((s, b) => s + b.saved, 0)),
        behind: bills.filter((b) => b.status === 'behind').map((b) => b.name),
        bills: bills.map((b) => ({ name: b.name, due: b.due, amount: b.amount, saved: b.saved, this_month: b.share, set_aside_this_month: b.marked })),
      },
    })
  })
  return out
}

type Publish = { at: string; sent: number; error: string | null }
let lastPublish: Publish | null = null

async function publish(states: SensorState[]): Promise<Publish> {
  let sent = 0
  let error: string | null = null
  for (const s of states) {
    try {
      await setState(s.entity_id, s.state, s.attributes)
      sent++
    } catch (err: any) {
      error = err.message
      console.error(`Could not send ${s.entity_id} to Home Assistant:`, err.message)
    }
  }
  return (lastPublish = { at: new Date().toISOString(), sent, error })
}

// Sensors, then alerts. One run at a time; outside Home Assistant, nothing.
let running: Promise<void> | null = null
export function refreshHomeAssistant(): Promise<void> {
  if (!haAvailable()) return Promise.resolve()
  if (running) return running
  running = (async () => {
    try {
      const alerts = currentAlerts()
      await publish(sensorStates(alerts))
      await checkAlerts(alerts)
    } catch (err: any) {
      console.error('Home Assistant update failed:', err.message)
    } finally {
      running = null
    }
  })()
  return running
}

export const REFRESH_MS = 30 * 60 * 1000
export function startHomeAssistant() {
  if (!haAvailable()) {
    console.log('Not running inside Home Assistant: sensors and phone alerts are off')
    return
  }
  setTimeout(() => void refreshHomeAssistant(), 15000)
  setInterval(() => void refreshHomeAssistant(), REFRESH_MS)
}

// For the Accounts tab.
export async function homeAssistantStatus() {
  const alerts = currentAlerts()
  const settings = alertSettings()
  const available = haAvailable()
  return {
    available,
    reason: available ? null : OUTSIDE,
    notify: available ? await notifyTarget() : null,
    sensors: sensorStates(alerts).map((s) => ({ entity_id: s.entity_id, name: s.attributes.friendly_name, state: s.state, unit: s.attributes.unit_of_measurement ?? null })),
    lastPublish,
    lastCheck,
    settings,
    quietHours: QUIET,
    kinds: ALERT_KINDS.map((k) => ({ ...k, on: !settings.off.includes(k.id), now: alerts.filter((a) => a.kind === k.id).map((a) => a.message) })),
  }
}
