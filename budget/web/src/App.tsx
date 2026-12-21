import { useCallback, useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { api, dollars, fullDate, money, monthLabel, pref, shortDate, thisMonth, daysAgoLocal } from './api.ts'
import type { BudgetRow, Status } from './api.ts'
import { Backups } from './Backups.tsx'
import { CashFlow } from './CashFlow.tsx'
import { CsvImport } from './CsvImport.tsx'
import { DebtPage } from './Debt.tsx'
import { HomeAssistant } from './HomeAssistant.tsx'
import { Icon } from './Icon.tsx'
import type { IconName } from './Icon.tsx'
import { PlanPage, PlanStrip } from './Plan.tsx'
import { RecurringPage } from './Recurring.tsx'
import { SafeToSpend } from './SafeToSpend.tsx'
import { Sign } from './Sign.tsx'
import { Transactions } from './Transactions.tsx'
import type { Mode as TxMode } from './Transactions.tsx'
import { UntilPayday } from './UntilPayday.tsx'
import { YearPage } from './Year.tsx'

const TABS = ['Dashboard', 'Transactions', 'Budget', 'Recurring', 'Debt', 'Plan', 'Year', 'Accounts', 'Ask'] as const
type Tab = (typeof TABS)[number]
// Five sections in the bottom bar (sidebar on a computer); the rest live under More.
const MAIN: { tab: Tab | 'More'; label: string; icon: IconName }[] = [
  { tab: 'Dashboard', label: 'Home', icon: 'home' },
  { tab: 'Transactions', label: 'Activity', icon: 'list' },
  { tab: 'Budget', label: 'Budget', icon: 'chart' },
  { tab: 'Plan', label: 'Plan', icon: 'flag' },
  { tab: 'More', label: 'More', icon: 'more' },
]
const MORE: { tab: Tab; label: string; icon: IconName; note: string }[] = [
  { tab: 'Recurring', label: 'Recurring', icon: 'repeat', note: 'Bills and subscriptions' },
  { tab: 'Debt', label: 'Debt', icon: 'card', note: 'Rates, minimums and payoff order' },
  { tab: 'Year', label: 'Year', icon: 'calendar', note: 'The year by category, and the CSV' },
  { tab: 'Accounts', label: 'Accounts', icon: 'bank', note: 'Bank sync, imports, Claude, backups' },
  { tab: 'Ask', label: 'Ask', icon: 'chat', note: 'Questions about your money' },
]
const TAB_LABEL: Record<Tab, string> = { Dashboard: 'Home', Transactions: 'Activity', Budget: 'Budget', Recurring: 'Recurring', Debt: 'Debt', Plan: 'Plan', Year: 'Year', Accounts: 'Accounts', Ask: 'Ask' }

type Theme = 'system' | 'light' | 'dark'
// The chosen look, kept per device. "system" follows the phone or computer.
function useTheme(): [Theme, (t: Theme) => void] {
  const [theme, setTheme] = useState<Theme>(() => {
    const t = pref.get('theme', 'system')
    return t === 'light' || t === 'dark' ? t : 'system'
  })
  useEffect(() => {
    const root = document.documentElement
    if (theme === 'system') delete root.dataset.theme
    else root.dataset.theme = theme
    pref.set('theme', theme)
  }, [theme])
  return [theme, setTheme]
}

export function Appearance({ theme, onTheme }: { theme: Theme; onTheme: (t: Theme) => void }) {
  return (
    <div className="segmented appearance" role="radiogroup" aria-label="Appearance">
      {(['system', 'light', 'dark'] as Theme[]).map((t) => (
        <button key={t} role="radio" aria-checked={theme === t} className={theme === t ? 'active' : ''} onClick={() => onTheme(t)}>
          {t === 'light' && <Icon name="sun" size={16} />}{t === 'dark' && <Icon name="moon" size={16} />}
          {t === 'system' ? 'System' : t === 'light' ? 'Light' : 'Dark'}
        </button>
      ))}
    </div>
  )
}

export function App() {
  const [tab, setTab] = useState<Tab | 'More'>('Dashboard')
  const [month, setMonth] = useState(thisMonth())
  const [status, setStatus] = useState<Status | null>(null)
  const [error, setError] = useState('')
  const [theme, setTheme] = useTheme()

  const loadStatus = useCallback(() => {
    api<Status>('status').then(setStatus).catch((e) => setError(e.message))
  }, [])
  useEffect(loadStatus, [loadStatus])
  const setReviewCount = useCallback((n: number) => setStatus((s) => (s ? { ...s, toReview: n } : s)), [])
  const setOwed = useCallback((o: { total: number; count: number }) =>
    setStatus((s) => (s ? { ...s, owedToYou: { ...o, oldest: s.owedToYou?.oldest ?? null } } : s)), [])
  // Which list Activity opens on when Home sends you there.
  const [txStart, setTxStart] = useState<TxMode | null>(null)
  const openTab = (t: Tab | 'More', mode: TxMode | null = null) => {
    setTxStart(mode)
    setTab(t)
    window.scrollTo(0, 0)
  }

  const toReview = status?.toReview ?? 0
  const issues = status?.health?.issues ?? []
  // The bottom-bar section a page belongs to: pages under More light up More.
  const section = MORE.some((m) => m.tab === tab) ? 'More' : tab
  const title = tab === 'More' ? 'More' : TAB_LABEL[tab]
  // Issues show in full on Home and Accounts (where most fixes are); elsewhere
  // a small count in the top bar leads back to Home.
  const fullIssues = tab === 'Dashboard' || tab === 'Accounts'
  const monthPicker = tab === 'Dashboard' || tab === 'Transactions' || tab === 'Budget'
  const navButton = (m: { tab: Tab | 'More'; label: string; icon: IconName }) => (
    <button key={m.tab} className={section === m.tab ? 'active' : ''} aria-current={section === m.tab ? 'page' : undefined} onClick={() => openTab(m.tab)}>
      <Icon name={m.icon} size={22} />
      <span>{m.label}</span>
      {m.tab === 'Transactions' && toReview > 0 && <span className="count" aria-label={`${toReview} to check`}>{toReview}</span>}
    </button>
  )
  return (
    <div className="shell">
      <aside className="side-nav" aria-label="Sections">
        <div className="brand"><img className="logo" src="./icon.svg" alt="" />Budget</div>
        <nav>
          {MAIN.filter((m) => m.tab !== 'More').map(navButton)}
          <div className="nav-group">More</div>
          {MORE.map(navButton)}
        </nav>
        <div className="side-foot"><Appearance theme={theme} onTheme={setTheme} /></div>
      </aside>
      <div className="main-col">
        <header className="top-bar">
          {section === 'More' && tab !== 'More'
            ? <button className="back" onClick={() => openTab('More')}><Icon name="chevron-left" size={20} />More</button>
            : null}
          <h1>{title}</h1>
          {issues.length > 0 && !fullIssues && (
            <button className="attn" onClick={() => openTab('Dashboard')}
              aria-label={`${issues.length} ${issues.length === 1 ? 'thing needs' : 'things need'} attention: open Home`}>
              <Icon name="warning" size={16} />{issues.length}
            </button>
          )}
          {monthPicker && <input type="month" value={month} aria-label="Month" onChange={(e) => setMonth(e.target.value || thisMonth())} />}
        </header>
        <div className="app">
          {error && <p className="error" role="alert" onClick={() => setError('')}>{error}</p>}
          {status && !status.connected && tab !== 'Accounts' && (
            <p className="notice">No bank connection yet. <button className="link left" onClick={() => openTab('Accounts')}>Connect a bank in Accounts</button></p>
          )}
          {issues.length > 0 && fullIssues && (
            <details className="notice warn" open={issues.length === 1}>
              <summary><strong><Icon name="warning" size={18} />Needs attention{issues.length > 1 ? `: ${issues.length} things` : ''}</strong><span className="sum-toggle">Details</span></summary>
              <ul>
                {issues.map((i) => {
                  // Issues name the tab that fixes them ("... in the Accounts tab"); offer a way there.
                  const where = TABS.find((t) => t !== tab && i.includes(`${t} tab`))
                  return (
                    <li key={i}>
                      {i}
                      {where && <> <button className="link" onClick={() => openTab(where)}>Open {TAB_LABEL[where]}<Icon name="arrow-right" size={14} /></button></>}
                    </li>
                  )
                })}
              </ul>
            </details>
          )}
          <main>
            {tab === 'Dashboard' && (
              <Dashboard month={month} status={status} onError={setError} onOpenPlan={() => openTab('Plan')}
                onOpenReview={() => openTab('Transactions', 'review')} onOpenBudget={() => openTab('Budget')}
                onOpenOwed={() => openTab('Transactions', 'owed')} />
            )}
            {tab === 'Transactions' && (
              <Transactions month={month} toReview={toReview} owedCount={status?.owedToYou?.count ?? 0}
                startMode={txStart ?? (toReview > 0 ? 'review' : 'all')} onError={setError} onReviewCount={setReviewCount}
                onOwed={setOwed} onStatus={loadStatus} />
            )}
            {tab === 'Budget' && <Budget month={month} onError={setError} />}
            {tab === 'Recurring' && <RecurringPage onError={setError} />}
            {tab === 'Debt' && <DebtPage onError={setError} />}
            {tab === 'Plan' && <PlanPage status={status} onError={setError} />}
            {tab === 'Year' && <YearPage onError={setError} />}
            {tab === 'Accounts' && <Accounts status={status} onError={setError} onStatus={loadStatus} />}
            {tab === 'Ask' && <Ask status={status} onError={setError} />}
            {tab === 'More' && (
              <>
                <section>
                  <h2>Appearance</h2>
                  <Appearance theme={theme} onTheme={setTheme} />
                </section>
                <section className="more-list">
                  {MORE.map((m) => (
                    <button key={m.tab} onClick={() => openTab(m.tab)}>
                      <Icon name={m.icon} size={22} />
                      <span><strong>{m.label}</strong><span className="muted">{m.note}</span></span>
                      <Icon name="chevron-right" size={20} />
                    </button>
                  ))}
                </section>
              </>
            )}
          </main>
        </div>
      </div>
      <nav className="bottom-nav" aria-label="Sections">{MAIN.map(navButton)}</nav>
    </div>
  )
}

type PageProps = { onError: (message: string) => void }
type Tracked = { id: number; name: string; total: number; since: string; thisMonth: number }

function Dashboard({ month, status, onError, onOpenPlan, onOpenReview, onOpenBudget, onOpenOwed }: PageProps & {
  month: string
  status: Status | null
  onOpenPlan: () => void
  onOpenReview: () => void
  onOpenBudget: () => void
  onOpenOwed: () => void
}) {
  const owedToYou = status?.owedToYou
  // null while the month loads, so nothing shows as $0 in the meantime.
  const [rows, setRows] = useState<BudgetRow[] | null>(null)
  const [worth, setWorth] = useState<{ date: string; assets: number; debts: number }[]>([])
  const [tracked, setTracked] = useState<Tracked[]>([])
  const [insight, setInsight] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    setRows(null)
    api<BudgetRow[]>(`budget?month=${month}`).then(setRows).catch((e) => onError(e.message))
    api(`insights?month=${month}`).then((r) => setInsight(r?.content ?? null)).catch((e) => onError(e.message))
    api<Tracked[]>(`tracked?month=${month}`).then(setTracked).catch((e) => onError(e.message))
    api('networth').then(setWorth).catch((e) => onError(e.message))
  }, [month, onError])

  const all = rows ?? []
  const spent = all.filter((r) => r.kind === 'expense').reduce((sum, r) => sum + r.spent, 0)
  const income = -all.filter((r) => r.kind === 'income').reduce((sum, r) => sum + r.spent, 0) || 0
  const saved = -all.filter((r) => r.kind === 'savings').reduce((sum, r) => sum + r.spent, 0) || 0
  const shown = (n: number) => (rows ? dollars(n) : '…')
  const latest = worth.at(-1)

  const generate = async () => {
    setBusy(true)
    try {
      setInsight((await api('insights', 'POST', { month })).content)
    } catch (e: any) {
      onError(e.message)
    }
    setBusy(false)
  }

  const toReview = status?.toReview ?? 0
  const current = month === thisMonth()
  const side = current || toReview > 0

  return (
    <>
      <div className={`dash ${side ? '' : 'solo'}`}>
        <Sign month={month} rows={rows} part="hero" onOpenBudget={onOpenBudget} />
        {side && (
          <div className="dash-side">
            {current && <SafeToSpend onError={onError} onOpenPlan={onOpenPlan} />}
            {current && <UntilPayday onError={onError} />}
            {toReview > 0 && (
              <button className="service" onClick={onOpenReview}>
                <span>
                  <span className="svc-title">To check</span>
                  <strong>{toReview} {toReview === 1 ? 'charge' : 'charges'}</strong>
                  <span className="svc-small">{toReview === 1 ? 'whose category is a guess' : 'whose categories are guesses'}</span>
                </span>
                <Icon name="chevron-right" size={22} />
              </button>
            )}
            {current && <Today status={status} onError={onError} />}
          </div>
        )}
        <div className="dash-rows">
          <Sign month={month} rows={rows} part="rows" onOpenBudget={onOpenBudget} />
          {current && <PlanStrip onError={onError} onOpen={onOpenPlan} />}
        </div>
      </div>
      <section>
        <h2>{monthLabel(month)} in figures</h2>
        <dl className="figures">
          <div><dt>Income</dt><dd>{shown(income)}<small>{income - spent >= 0 ? '+' : '−'}{dollars(Math.abs(income - spent))} after spending</small></dd></div>
          <div><dt>Pre-tax savings</dt><dd>{shown(saved)}<small>401k, HSA, investments</small></dd></div>
          <div><dt>Net worth</dt><dd>{latest ? dollars(latest.assets - latest.debts) : '—'}<small>{latest ? `${dollars(latest.debts)} owed` : 'connect an account'}</small></dd></div>
          {owedToYou && owedToYou.count > 0 && (
            <div>
              <dt>Owed to you</dt>
              <dd>{dollars(owedToYou.total)}<small>
                <button className="link left quiet" onClick={onOpenOwed}>{owedToYou.count} {owedToYou.count === 1 ? 'charge' : 'charges'} to be paid back</button>
              </small></dd>
            </div>
          )}
          {tracked.map((t) => {
            const months = Math.max(1, monthsBetween(t.since.slice(0, 7), thisMonth()) + 1)
            return (
              <div key={t.id}>
                <dt>{t.name} to date</dt>
                <dd>{dollars(t.total)}<small>{dollars(t.thisMonth)} this month · {dollars(t.total / months)}/mo since {monthLabel(t.since.slice(0, 7))}</small></dd>
              </div>
            )
          })}
        </dl>
      </section>
      <CashFlow onError={onError} />
      {worth.length > 1 && (
        <section>
          <h2>Net worth over time</h2>
          <Sparkline values={worth.map((w) => w.assets - w.debts)} />
        </section>
      )}
      <section>
        <h2>Monthly insights</h2>
        {insight ? <p className="insight">{insight}</p> : <p className="muted">No review generated for this month yet.</p>}
        <button onClick={generate} disabled={busy}>
          {busy ? 'Generating…' : insight ? 'Regenerate' : 'Generate review'}
        </button>
        {status && !status.aiConfigured && <span className="muted"> Connect Claude in the Accounts tab first.</span>}
      </section>
    </>
  )
}

function monthsBetween(from: string, to: string) {
  const [fy, fm] = from.split('-').map(Number)
  const [ty, tm] = to.split('-').map(Number)
  return (ty - fy) * 12 + (tm - fm)
}

// Today's "anything to flag?" check. Written once a day after the sync; the
// button regenerates it on demand.
function Today({ status, onError }: PageProps & { status: Status | null }) {
  const [text, setText] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  useEffect(() => {
    api('briefing').then((r) => setText(r.briefing?.text ?? null)).catch((e) => onError(e.message))
  }, [onError])
  const refresh = async () => {
    setBusy(true)
    try {
      setText((await api('briefing', 'POST')).briefing.text)
    } catch (e: any) {
      onError(e.message)
    }
    setBusy(false)
  }
  if (!text && !status?.aiConfigured) return null
  return (
    <section className="today">
      <div className="chart-head">
        <h2>Today</h2>
        <button onClick={refresh} disabled={busy}>{busy ? 'Checking…' : text ? 'Check again' : 'Check today'}</button>
      </div>
      {text ? <p className="insight">{text}</p> : <p className="muted">Not checked yet today.</p>}
    </section>
  )
}

function Sparkline({ values }: { values: number[] }) {
  const min = Math.min(...values)
  const range = Math.max(...values) - min || 1
  const points = values.map((v, i) => `${(i / (values.length - 1)) * 100},${38 - ((v - min) / range) * 36}`).join(' ')
  return (
    <svg className="sparkline" viewBox="0 0 100 40" preserveAspectRatio="none">
      <polyline points={points} fill="none" vectorEffect="non-scaling-stroke" />
    </svg>
  )
}

function Budget({ month, onError }: PageProps & { month: string }) {
  const [rows, setRows] = useState<BudgetRow[]>([])
  const [message, setMessage] = useState('')
  const [adding, setAdding] = useState(false)
  const [filling, setFilling] = useState(false) // asking before Fill empty targets
  const [editing, setEditing] = useState<number | null>(null) // the category whose settings are open
  const load = useCallback(() => {
    api<BudgetRow[]>(`budget?month=${month}`).then(setRows).catch((e) => onError(e.message))
  }, [month, onError])
  useEffect(load, [load])

  const run = async (fn: () => Promise<unknown>) => {
    try {
      await fn()
      load()
    } catch (e: any) {
      onError(e.message)
    }
  }
  const save = (id: number, value: string) => run(() => api(`budget/${id}`, 'PUT', { amount: Number(value) || 0 }))
  const track = (id: number, on: boolean) => run(() => api(`categories/${id}`, 'PATCH', { track: on }))
  const rollover = (r: BudgetRow, on: boolean) => run(async () => {
    await api(`categories/${r.id}`, 'PATCH', { rollover: on })
    setMessage(on
      ? `${r.name} rolls over from ${monthLabel(thisMonth(), false)}: what's left at the end of the month carries into the next, and overspending comes off it.`
      : `${r.name} no longer rolls over. Each month starts at its target.`)
  })
  const fill = () => {
    setFilling(false)
    run(async () => {
      const r = await api('budget/fill', 'POST', { month })
      setMessage(r.filled ? `Filled ${r.filled} targets. Trim any that look high.` : 'Nothing to fill: every category with spending already has a target.')
    })
  }

  const expenses = rows.filter((r) => r.kind === 'expense')
  // Categories with a target first, by name; the rest after them.
  const sorted = [...expenses].sort((x, y) => (x.budget > 0 ? 0 : 1) - (y.budget > 0 ? 0 : 1) || x.name.localeCompare(y.name))
  return (
    <>
    <section>
      <BudgetTotals expenses={expenses} />
      <p className="muted">Tap a category to set its monthly target. Targets apply to every month.</p>
      {message && <p className="muted">{message}</p>}
    </section>
    <section className="cat-list" aria-label="Categories">
      {sorted.map((r) => {
        const over = r.budget > 0 && r.spent > r.available
        const used = r.available > 0 ? Math.min(1, r.spent / r.available) : r.spent > 0 ? 1 : 0
        const isOpen = editing === r.id
        return (
          <div key={r.id} className={`cat ${isOpen ? 'open' : ''} ${r.spent <= 0 && !r.budget ? 'idle' : ''}`}>
            <button className="cat-head" aria-expanded={isOpen} onClick={() => setEditing(isOpen ? null : r.id)}>
              <span className="cat-line">
                <span className="cat-name">{r.name}</span>
                <span className={`cat-left ${over ? 'over' : ''}`}>
                  {r.budget ? (over ? `${dollars(r.spent - r.available)} over` : `${dollars(r.available - r.spent)} left`) : r.spent > 0 ? `${dollars(r.spent)} spent` : 'no target'}
                </span>
              </span>
              {r.budget > 0 && <span className="bar" aria-hidden="true"><span className={`bar-fill ${over ? 'over-fill' : ''}`} style={{ width: `${used * 100}%` }} /></span>}
              <span className="cat-meta">
                {r.budget ? `${money(r.spent)} of ${dollars(r.available)}` : r.avg3 ? `about ${dollars(r.avg3)} a month lately` : 'nothing spent lately'}
                {r.budget > 0 && r.carry !== 0 && ` · ${r.carry > 0 ? `+${dollars(r.carry)} rolled over` : `${dollars(-r.carry)} overspent before`}`}
                {r.rollover ? ' · rolls over' : ''}
                {r.track ? ' · on Home' : ''}
              </span>
            </button>
            {isOpen && (
              <div className="cat-edit">
                <label className="small">Monthly target
                  <input className="amount" type="number" min="0" step="10" defaultValue={r.budget || ''} key={r.budget} autoFocus
                    aria-label={`Monthly target for ${r.name}`}
                    placeholder={r.avg3 > 0 ? String(Math.ceil(r.avg3 / 10) * 10) : ''}
                    onBlur={(e) => Number(e.target.value || 0) !== r.budget && save(r.id, e.target.value)} />
                </label>
                <span className="muted">3-month average {r.avg3 ? dollars(r.avg3) : '—'} · last month {r.prev ? dollars(r.prev) : '—'}</span>
                <label className="hit check-row">
                  <input type="checkbox" checked={Boolean(r.rollover)} onChange={(e) => rollover(r, e.target.checked)} />
                  <span>Roll over<span className="muted block">What's left, or overspent, carries into next month</span></span>
                </label>
                <label className="hit check-row">
                  <input type="checkbox" checked={Boolean(r.track)} onChange={(e) => track(r.id, e.target.checked)} />
                  <span>Show on Home<span className="muted block">A running total under the month's figures</span></span>
                </label>
                <button onClick={() => setEditing(null)}>Done</button>
              </div>
            )}
          </div>
        )
      })}
    </section>
    <section>
      <div className="toolbar tight">
        <button onClick={() => { setFilling(true); setMessage('') }} disabled={filling}>Fill empty targets from 3-month average</button>
        {!adding && <button onClick={() => { setAdding(true); setMessage('') }}>Add category</button>}
      </div>
      {filling && (
        <div className="panel add-category">
          <span>Set a target for every category that has none, from its 3-month average rounded up to the next $10? Existing targets stay as they are.</span>
          <span className="panel-actions">
            <button className="primary" onClick={fill}>Fill targets</button>
            <button onClick={() => setFilling(false)}>Cancel</button>
          </span>
        </div>
      )}
      {adding && <AddCategory onAdded={load} onDone={() => { setAdding(false); load() }} onError={onError} />}
    </section>
    <Rules onError={onError} />
    </>
  )
}

// The month's targets against spending, above the category list.
function BudgetTotals({ expenses }: { expenses: BudgetRow[] }) {
  const budget = expenses.reduce((s, r) => s + r.budget, 0)
  const available = expenses.filter((r) => r.budget > 0).reduce((s, r) => s + r.available, 0)
  const spentIn = expenses.filter((r) => r.budget > 0).reduce((s, r) => s + r.spent, 0)
  const spent = expenses.reduce((s, r) => s + r.spent, 0)
  const over = expenses.filter((r) => r.budget > 0 && r.spent > r.available).length
  return (
    <dl className="figures three">
      <div><dt>Budgeted</dt><dd>{dollars(budget)}<small>{expenses.filter((r) => r.budget > 0).length} with a target</small></dd></div>
      <div><dt>{spentIn > available ? 'Over' : 'Left'}</dt><dd className={spentIn > available ? 'over' : ''}>{dollars(Math.abs(available - spentIn))}<small>{over ? `${over} ${over === 1 ? 'category' : 'categories'} over` : 'none over'}</small></dd></div>
      <div><dt>Spent in all</dt><dd>{dollars(spent)}<small>with no-target ones</small></dd></div>
    </dl>
  )
}

const CATEGORY_KINDS: [string, string][] = [
  ['expense', 'Spending'],
  ['income', 'Income'],
  ['savings', 'Pre-tax savings (401k, HSA)'],
  ['transfer', "Transfer (doesn't count)"],
]

// Add a category inline, then offer to have Claude move past charges into it.
function AddCategory({ onAdded, onDone, onError }: PageProps & { onAdded: () => void; onDone: () => void }) {
  const [name, setName] = useState('')
  const [kind, setKind] = useState('expense')
  const [added, setAdded] = useState<{ id: number; name: string } | null>(null)
  const [busy, setBusy] = useState(false)
  const [result, setResult] = useState('')
  const add = async (e: FormEvent) => {
    e.preventDefault()
    setBusy(true)
    try {
      setAdded(await api<{ id: number; name: string }>('categories', 'POST', { name, kind }))
      onAdded()
    } catch (err: any) {
      onError(err.message)
    } finally {
      setBusy(false)
    }
  }
  const sort = async () => {
    if (!added) return
    setBusy(true)
    try {
      const r = await api<{ moved: number; stores: string[] }>(`categories/${added.id}/sort`, 'POST')
      const names = r.stores.slice(0, 3).join(', ') + (r.stores.length > 3 ? ` and ${r.stores.length - 3} more` : '')
      setResult(r.moved
        ? `Moved ${r.moved} ${r.moved === 1 ? 'charge' : 'charges'} into ${added.name} (${names}). Recent ones are under Activity › To check.`
        : `Claude didn't find past charges that belong in ${added.name}.`)
    } catch (err: any) {
      onError(err.message)
    } finally {
      setBusy(false)
    }
  }

  if (added) {
    return (
      <div className="panel add-category">
        <span>
          {result || <>Added {added.name}. New charges can go there from now on.{' '}
            <span className="muted">Claude can also look through past charges you haven't confirmed and move the ones that belong.</span></>}
        </span>
        <span className="panel-actions">
          {!result && <button className="primary" onClick={sort} disabled={busy}>{busy ? 'Sorting…' : 'Sort past charges'}</button>}
          <button onClick={onDone} disabled={busy}>{result ? 'Done' : 'Not now'}</button>
        </span>
      </div>
    )
  }
  return (
    <form className="panel add-category" onSubmit={add}>
      <span className="toolbar tight">
        <label className="small">Name
          <input value={name} onChange={(e) => setName(e.target.value)} autoFocus required maxLength={40} />
        </label>
        <label className="small">Counts as
          <select value={kind} onChange={(e) => setKind(e.target.value)}>
            {CATEGORY_KINDS.map(([k, label]) => <option key={k} value={k}>{label}</option>)}
          </select>
        </label>
      </span>
      <span className="panel-actions">
        <button className="primary" type="submit" disabled={busy || !name.trim()}>Add</button>
        <button type="button" onClick={onDone}>Cancel</button>
      </span>
    </form>
  )
}

// Merchant rules: one merchant always lands in one category. Delete a rule for
// merchants like Costco where each trip can be groceries, pharmacy or gas.
function Rules({ onError }: PageProps) {
  const [rules, setRules] = useState<{ pattern: string; category: string }[]>([])
  const load = useCallback(() => {
    api('rules').then(setRules).catch((e) => onError(e.message))
  }, [onError])
  useEffect(load, [load])
  const remove = async (pattern: string) => {
    try {
      await api(`rules/${encodeURIComponent(pattern)}`, 'DELETE')
      load()
    } catch (e: any) {
      onError(e.message)
    }
  }
  return (
    <section>
      <h2>Merchant rules</h2>
      <p className="muted">Made when you answer OK to "always put this merchant in this category". Already-labelled transactions keep their category when a rule is deleted; new ones go back to the AI.</p>
      {!rules.length && <p className="muted">No rules yet.</p>}
      {rules.map((r) => (
        <div className="account" key={r.pattern}>
          <div>{r.pattern} <span className="muted"><Icon name="arrow-right" size={14} /> {r.category}</span></div>
          <button className="link" onClick={() => remove(r.pattern)}>Delete</button>
        </div>
      ))}
    </section>
  )
}

const ACCOUNT_TYPES = ['depository', 'credit', 'loan', 'investment', 'other']

function Accounts({ status, onError, onStatus }: PageProps & { status: Status | null; onStatus: () => void }) {
  const [accounts, setAccounts] = useState<any[]>([])
  const [token, setToken] = useState('')
  const [manual, setManual] = useState({ name: '', org_name: '', type: 'loan', balance: '' })
  const [busy, setBusy] = useState('')
  const load = useCallback(() => {
    api('accounts').then(setAccounts).catch((e) => onError(e.message))
  }, [onError])
  useEffect(load, [load])

  const run = async (label: string, fn: () => Promise<any>) => {
    setBusy(label)
    try {
      const r = await fn()
      if (r?.errors?.length) onError(r.errors.join(' | '))
    } catch (e: any) {
      onError(e.message)
    }
    setBusy('')
    load()
    onStatus()
  }

  const connect = () => run('connect', async () => {
    const r = await api('simplefin/connect', 'POST', { setup_token: token })
    setToken('')
    return r
  })
  const sync = () => run('sync', () => api('sync', 'POST'))
  // Disconnect and Delete ask in a panel first (never window.confirm).
  const [asking, setAsking] = useState<{ kind: 'disconnect' } | { kind: 'delete'; account: any } | null>(null)
  const disconnect = () => {
    setAsking(null)
    run('disconnect', () => api('simplefin/disconnect', 'POST'))
  }
  const addManual = () => run('manual', async () => {
    await api('accounts', 'POST', manual)
    setManual({ name: '', org_name: '', type: 'loan', balance: '' })
  })
  const setType = (a: any, type: string) => run('type', () => api(`accounts/${encodeURIComponent(a.id)}`, 'PATCH', { type }))
  const setBalance = (a: any, balance: string) => run('balance', () => api(`accounts/${encodeURIComponent(a.id)}`, 'PATCH', { balance }))
  const remove = (a: any) => {
    setAsking(null)
    run('delete', () => api(`accounts/${encodeURIComponent(a.id)}`, 'DELETE'))
  }
  // Merging an old copy of an account into its replacement (see server/merge.ts).
  const [merging, setMerging] = useState<{ from: any; into: string } | null>(null)
  const [merged, setMerged] = useState('')
  const merge = (from: any, into: string) => run('merge', async () => {
    const r = await api(`accounts/${encodeURIComponent(from.id)}/merge`, 'POST', { into })
    setMerging(null)
    setMerged(`Merged ${from.name}: ${r.moved} older transactions moved over, ${r.matched} the new account already had kept once${r.backfilled ? `, ${r.backfilled} more fetched from SimpleFIN` : ''}.${r.warning ? ` ${r.warning}` : ''}`)
  })
  const accountLabel = (id: string) => {
    const a = accounts.find((x) => x.id === id)
    return a ? `${a.org_name ? `${a.org_name} ` : ''}${a.name} (as of ${a.balance_date ? shortDate(a.balance_date) : 'no date'})` : id
  }
  const stale = (a: any) => a.source === 'simplefin' && a.balance_date && a.balance_date < daysAgoLocal(3)

  const groups = Object.entries(
    accounts.reduce<Record<string, any[]>>((g, a) => ((g[a.org_name || (a.source === 'manual' ? 'Manual' : 'Other')] ??= []).push(a), g), {}),
  )

  return (
    <>
      <section>
        <h2>SimpleFIN</h2>
        {status?.connected ? (
          <div className="toolbar">
            <span>Connected{status.lastSync ? `, last sync ${new Date(status.lastSync).toLocaleString()}` : ''}</span>
            <button onClick={sync} disabled={Boolean(busy)}>{busy === 'sync' ? 'Syncing…' : 'Sync now'}</button>
            <button className="link" onClick={() => setAsking({ kind: 'disconnect' })} disabled={Boolean(busy) || asking?.kind === 'disconnect'}>Disconnect</button>
          </div>
        ) : (
          <div className="toolbar">
            <input className="grow" placeholder="Paste a setup token from bridge.simplefin.org" value={token} onChange={(e) => setToken(e.target.value)} />
            <button onClick={connect} disabled={!token.trim() || Boolean(busy)}>{busy === 'connect' ? 'Connecting…' : 'Connect'}</button>
          </div>
        )}
        {asking?.kind === 'disconnect' && (
          <div className="panel merge-hint">
            <span>Disconnect SimpleFIN? Synced accounts and transactions stay until you delete them.</span>
            <span className="panel-actions">
              <button className="primary" onClick={disconnect}>Disconnect</button>
              <button onClick={() => setAsking(null)}>Cancel</button>
            </span>
          </div>
        )}
        <p className="muted">
          SimpleFIN allows about 24 requests a day; the app syncs once a day on its own.
          {status?.health?.lastBackup ? ` Last backup ${new Date(status.health.lastBackup).toLocaleString()}.` : ''}
        </p>
        {status?.connected && status.history?.oldest && (
          <p className="muted">
            {status.history.done
              ? <>Your bank history goes back to {fullDate(status.history.oldest)}, as far as your banks give SimpleFIN. For anything older, download it from your bank and use Import from your bank below.</>
              : <>Your bank history goes back to {fullDate(status.history.oldest)} so far. The app is getting older history from SimpleFIN, 90 days at a time, a bit more each day, until your banks have no more.{status.history.error ? ` The last try failed: ${status.history.error}` : ''}</>}
          </p>
        )}
      </section>

      <CsvImport accounts={accounts} onError={onError} onDone={load} />

      {merged && <p className="toast" role="status" onClick={() => setMerged('')}>{merged}</p>}

      {groups.map(([org, list]) => (
        <section key={org}>
          <h2>{org}</h2>
          {list.map((a) => (
            <div className="account-block" key={a.id}>
              <div className="account">
                <div>
                  <div>{a.name}</div>
                  <div className="muted">
                    <select value={a.type} onChange={(e) => setType(a, e.target.value)}>
                      {ACCOUNT_TYPES.map((t) => <option key={t} value={t}>{t}</option>)}
                    </select>
                    {' '}{a.balance_date ? `as of ${shortDate(a.balance_date)}` : 'no balance date'} · {a.transaction_count} transactions{a.first_date ? ` since ${fullDate(a.first_date)}` : ''}
                    {' '}<button className="link" onClick={() => setAsking({ kind: 'delete', account: a })}>Delete</button>
                  </div>
                </div>
                {a.source === 'manual' ? (
                  <input className="amount" type="number" step="0.01" defaultValue={a.balance} key={a.balance}
                    onBlur={(e) => Number(e.target.value) !== a.balance && setBalance(a, e.target.value)} />
                ) : (
                  <div className={`num ${a.balance < 0 ? 'over' : ''}`}>{money(a.balance)}</div>
                )}
              </div>
              {asking?.kind === 'delete' && asking.account.id === a.id && (
                <div className="panel merge-hint">
                  <span>
                    Delete {a.name} and its {a.transaction_count} transactions from this app?
                    {a.replaced_by || a.source === 'simplefin' ? ' If this is the old copy of a reconnected account, use Merge instead: it keeps the history.' : ''}
                  </span>
                  <span className="panel-actions">
                    <button className="primary" onClick={() => remove(a)} disabled={Boolean(busy)}>{busy === 'delete' ? 'Deleting…' : 'Delete'}</button>
                    <button onClick={() => setAsking(null)}>Cancel</button>
                  </span>
                </div>
              )}
              {stale(a) && merging?.from.id !== a.id && (
                <div className="panel merge-hint">
                  <span>
                    {a.replaced_by
                      ? <>Stopped updating. <strong>{accountLabel(a.replaced_by)}</strong> looks like the same account, reconnected at SimpleFIN.</>
                      : 'Stopped updating. If the bank was reconnected and this account now shows twice, merge this old copy into the new one.'}
                  </span>
                  <span className="panel-actions">
                    {a.replaced_by ? (
                      <button className="primary" onClick={() => setMerging({ from: a, into: a.replaced_by })}>Merge into it…</button>
                    ) : (
                      <select value="" onChange={(e) => e.target.value && setMerging({ from: a, into: e.target.value })}>
                        <option value="">Merge into…</option>
                        {accounts.filter((x) => x.id !== a.id).map((x) => <option key={x.id} value={x.id}>{accountLabel(x.id)}</option>)}
                      </select>
                    )}
                  </span>
                </div>
              )}
              {merging && merging.from.id === a.id && (
                <div className="panel merge-hint">
                  <span>
                    Merge this account ({a.transaction_count} transactions) into <strong>{accountLabel(merging.into)}</strong>? Its transactions, balance history and
                    debt settings move over; any the new account already has are kept once, with your categories, splits and notes. Then this copy disappears.
                    A copy of everything is saved first as before-merge.db in the backups folder.
                  </span>
                  <span className="panel-actions">
                    <button className="primary" onClick={() => merge(a, merging.into)} disabled={Boolean(busy)}>{busy === 'merge' ? 'Merging…' : 'Merge'}</button>
                    <button onClick={() => setMerging(null)} disabled={busy === 'merge'}>Cancel</button>
                  </span>
                </div>
              )}
            </div>
          ))}
        </section>
      ))}

      <ClaudeConnect onError={onError} onStatus={onStatus} />

      <HomeAssistant onError={onError} />

      <Backups onError={onError} onDone={() => { load(); onStatus() }} />

      <section>
        <h2>Add a manual account</h2>
        <p className="muted">For anything SimpleFIN can't reach (e.g. a loan servicer). Enter balances owed as negative numbers.</p>
        <div className="toolbar">
          <input placeholder="Account name" value={manual.name} onChange={(e) => setManual({ ...manual, name: e.target.value })} />
          <input placeholder="Institution" value={manual.org_name} onChange={(e) => setManual({ ...manual, org_name: e.target.value })} />
          <select value={manual.type} onChange={(e) => setManual({ ...manual, type: e.target.value })}>
            {ACCOUNT_TYPES.map((t) => <option key={t} value={t}>{t}</option>)}
          </select>
          <input className="amount" type="number" step="0.01" placeholder="Balance" value={manual.balance} onChange={(e) => setManual({ ...manual, balance: e.target.value })} />
          <button onClick={addManual} disabled={!manual.name.trim() || Boolean(busy)}>Add</button>
        </div>
      </section>
    </>
  )
}


function ClaudeConnect({ onError, onStatus }: PageProps & { onStatus: () => void }) {
  const [state, setState] = useState<any>(null)
  const [code, setCode] = useState('')
  const load = useCallback(() => {
    api('claude/status').then(setState).catch((e) => onError(e.message))
  }, [onError])
  useEffect(load, [load])
  // While a sign-in is running, poll for the link and the final result.
  useEffect(() => {
    if (!state?.login?.running) return
    const t = setInterval(load, 2000)
    return () => clearInterval(t)
  }, [state?.login?.running, load])

  const call = async (path: string, body?: unknown) => {
    try {
      await api(path, 'POST', body)
      load()
      onStatus()
    } catch (e: any) {
      onError(e.message)
    }
  }

  const signedIn = Boolean(state?.loggedIn && !state?.expired)
  // The app-level status (which gates the AI buttons) must follow the sign-in state.
  useEffect(() => {
    if (state) onStatus()
  }, [signedIn, state, onStatus])
  return (
    <section>
      <h2>Claude</h2>
      <p className="muted">Categorization, questions, daily checks and monthly reviews run through Claude Code on your subscription. Nothing is sent anywhere else.</p>
      {signedIn ? (
        <div className="toolbar">
          <span>Signed in{state.authMethod ? ` (${state.authMethod})` : ''}</span>
          <button className="link" onClick={() => call('claude/logout')}>Sign out</button>
        </div>
      ) : state?.login?.running ? (
        <div>
          {state.login.url ? (
            <p>Open <a href={state.login.url} target="_blank" rel="noreferrer">this sign-in link</a>, approve, then paste the code here:</p>
          ) : (
            <p className="muted">Starting sign-in…</p>
          )}
          <div className="toolbar">
            <input className="grow" placeholder="Paste the code" value={code} onChange={(e) => setCode(e.target.value)} />
            <button onClick={() => { call('claude/login/code', { code }); setCode('') }} disabled={!code.trim()}>Submit</button>
          </div>
          {state.login.message && <p className="muted">{state.login.message}</p>}
        </div>
      ) : (
        <div className="toolbar">
          <button onClick={() => call('claude/login')}>Connect Claude</button>
          {state?.hasToken && <span className="muted">Using the token from the add-on options.</span>}
          {state?.expired && <span className="muted">Previous sign-in expired.</span>}
          {state?.login?.message && !state?.login?.running && <span className="muted">{state.login.message}</span>}
        </div>
      )}
    </section>
  )
}

function Ask({ status, onError }: PageProps & { status: Status | null }) {
  const [question, setQuestion] = useState('')
  const [log, setLog] = useState<{ question: string; answer: string; sql: string }[]>([])
  const [busy, setBusy] = useState(false)

  const submit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!question.trim()) return
    setBusy(true)
    try {
      const r = await api('ask', 'POST', { question })
      setLog((l) => [{ question, answer: r.answer, sql: r.sql }, ...l])
      setQuestion('')
    } catch (err: any) {
      onError(err.message)
    }
    setBusy(false)
  }

  return (
    <section>
      {status && !status.aiConfigured && <p className="notice">Connect Claude in the Accounts tab to use this.</p>}
      <form className="toolbar" onSubmit={submit}>
        <input className="grow" placeholder="How much did I spend on dining last month?" value={question} onChange={(e) => setQuestion(e.target.value)} />
        <button disabled={busy}>{busy ? 'Thinking…' : 'Ask'}</button>
      </form>
      {log.map((entry, i) => (
        <div className="qa" key={log.length - i}>
          <div className="question">{entry.question}</div>
          <p className="insight">{entry.answer}</p>
          <details>
            <summary className="muted">Query used</summary>
            <code>{entry.sql}</code>
          </details>
        </div>
      ))}
    </section>
  )
}
