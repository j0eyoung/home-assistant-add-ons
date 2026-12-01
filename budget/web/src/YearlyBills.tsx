import { useCallback, useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { addMonths, api, dollars, fullDate, money, monthLabel } from './api.ts'
import { Icon } from './Icon.tsx'

// Shapes from server/yearly.ts.
type Bill = {
  id: number
  name: string
  amount: number
  due: string
  months: number
  saved: number
  match: string | null
  needed: number
  monthsLeft: number
  share: number
  marked: boolean
  thenMonthly: number
  steady: number
  status: 'ready' | 'on track' | 'behind'
  message: string | null
}
type Suggestion = { key: string; name: string; category: string; amount: number; average: number; variable: boolean; months: number; lastDate: string; due: string; count: number }
type Report = { month: string; held: 'checking' | 'elsewhere'; bills: Bill[]; suggestions: Suggestion[] }
type Draft = { name: string; amount: string; due: string; months: string; saved: string; match: string }

const OFTEN: [number, string][] = [[12, 'every year'], [6, 'every 6 months'], [3, 'every 3 months'], [24, 'every 2 years']]
const often = (m: number) => OFTEN.find(([n]) => n === m)?.[1] ?? `every ${m} months`
const STATUS_TONE = { ready: 'ok', 'on track': '', behind: 'warn' } as const
const monthWord = (ym: string) => new Date(`${ym}-01T00:00:00Z`).toLocaleString('en-US', { month: 'long', timeZone: 'UTC' })
const emptyDraft: Draft = { name: '', amount: '', due: '', months: '12', saved: '', match: '' }

// Plan tab: yearly and irregular bills, each with a monthly set-aside.
export function YearlyBills({ onError }: { onError: (m: string) => void }) {
  const [r, setR] = useState<Report | null>(null)
  const [editing, setEditing] = useState<number | 'new' | null>(null)
  const [draft, setDraft] = useState<Draft>(emptyDraft)
  const [fromKey, setFromKey] = useState<string | null>(null)
  const [removing, setRemoving] = useState<number | null>(null)
  const [busy, setBusy] = useState(false)
  const load = useCallback(() => {
    api<Report>('yearly').then(setR).catch((e) => onError(e.message))
  }, [onError])
  useEffect(load, [load])

  const call = async (path: string, method = 'POST', body?: unknown) => {
    setBusy(true)
    try {
      setR(await api<Report>(path, method, body))
      return true
    } catch (e: any) {
      onError(e.message)
      return false
    } finally {
      setBusy(false)
    }
  }
  const startAdd = (s?: Suggestion) => {
    setEditing('new')
    setFromKey(s?.key ?? null)
    setDraft(s ? { name: s.name, amount: String(s.amount), due: s.due, months: String(s.months), saved: '', match: s.key } : emptyDraft)
  }
  const startEdit = (b: Bill) => {
    setEditing(b.id)
    setFromKey(null)
    setDraft({ name: b.name, amount: String(b.amount), due: b.due, months: String(b.months), saved: String(b.saved), match: b.match ?? '' })
  }
  const submit = async (e: FormEvent) => {
    e.preventDefault()
    const body = { ...draft, amount: Number(draft.amount), months: Number(draft.months), saved: draft.saved === '' ? 0 : Number(draft.saved) }
    const ok = editing === 'new' ? await call('yearly', 'POST', body) : await call(`yearly/${editing}`, 'PATCH', body)
    if (ok) setEditing(null)
  }

  if (!r) return null
  const month = r.month
  const total = r.bills.reduce((s, b) => s + b.share, 0)
  const toGo = r.bills.filter((b) => !b.marked).reduce((s, b) => s + b.share, 0)
  const form = (
    <form className="yb-form" onSubmit={submit}>
      {fromKey && <p className="small">From your charges. Check the amount and the date, since the next bill may differ from the last one.</p>}
      <div className="yb-fields">
        <label>Bill<input value={draft.name} maxLength={60} required onChange={(e) => setDraft({ ...draft, name: e.target.value })} placeholder="Car insurance" /></label>
        <label>Amount<input className="amount" type="number" min="0.01" step="0.01" required value={draft.amount} onChange={(e) => setDraft({ ...draft, amount: e.target.value })} /></label>
        <label>Next due<input type="date" required value={draft.due} onChange={(e) => setDraft({ ...draft, due: e.target.value })} /></label>
        <label>Comes
          <select value={draft.months} onChange={(e) => setDraft({ ...draft, months: e.target.value })}>
            {OFTEN.map(([n, label]) => <option key={n} value={n}>{label}</option>)}
            {!OFTEN.some(([n]) => String(n) === draft.months) && <option value={draft.months}>{often(Number(draft.months))}</option>}
          </select>
        </label>
        <label>Set aside so far<input className="amount" type="number" min="0" step="0.01" value={draft.saved} placeholder="0" onChange={(e) => setDraft({ ...draft, saved: e.target.value })} /></label>
        <label>Charged as <span className="muted">(optional)</span>
          <input value={draft.match} maxLength={80} placeholder="Store name on your bank" onChange={(e) => setDraft({ ...draft, match: e.target.value })} />
        </label>
      </div>
      <p className="muted">
        "Charged as" is the store name the bill shows under at your bank. With it, the charge comes out of this money instead of the week's spending, and the
        Recurring tab's copy of the bill isn't counted twice.
      </p>
      <div className="panel-actions">
        <button className="primary" type="submit" disabled={busy}>{editing === 'new' ? 'Add bill' : 'Save'}</button>
        <button type="button" onClick={() => setEditing(null)} disabled={busy}>Cancel</button>
      </div>
    </form>
  )

  return (
    <section className="yb">
      <div className="chart-head">
        <h2>Yearly bills <span className="muted">set aside monthly</span></h2>
        {editing !== 'new' && <button onClick={() => startAdd()}>Add a bill</button>}
      </div>
      <p className="muted">
        Insurance, registration, annual subscriptions: each gets a monthly share, what's still needed divided by the months left before it's due. That money
        counts as spoken for in Safe to spend and Until payday.
      </p>
      {editing === 'new' && form}

      {r.bills.length > 0 && (
        <div className="yb-month">
          <span>
            <strong>{monthWord(month)}: {dollars(total)} to set aside</strong>
            {total > 0 && <span className="muted block">{toGo > 0 ? `${dollars(total - toGo)} done, ${dollars(toGo)} to go` : 'All set aside'}</span>}
          </span>
          {toGo > 0 && <button className="primary" onClick={() => call('yearly/set-aside-all')} disabled={busy}>Set aside all ({dollars(toGo)})</button>}
        </div>
      )}

      {r.bills.map((b) => (
        <div className="yb-bill" key={b.id}>
          {editing === b.id ? form : (
            <>
              <div className="yb-top">
                <strong className="grow-text">{b.name}</strong>
                <span className={`status ${STATUS_TONE[b.status]}`}>{b.status}</span>
              </div>
              <div className="muted">{money(b.amount)} {often(b.months)} · due {fullDate(b.due)}</div>
              <div className="bar" aria-hidden="true"><div className="bar-fill" style={{ width: `${Math.min(100, (b.saved / b.amount) * 100)}%` }} /></div>
              <div className="small">{money(b.saved)} of {money(b.amount)} set aside</div>
              {b.status === 'ready' && !b.marked ? (
                <p className="small yb-share">Fully set aside.</p>
              ) : b.marked ? (
                <div className="yb-share">
                  <span className="small"><Icon name="check" size={16} /> {money(b.share)} set aside for {monthWord(month)}</span>
                  <button className="mini" onClick={() => call(`yearly/${b.id}/undo`)} disabled={busy}>Undo</button>
                </div>
              ) : (
                <div className="yb-share">
                  <span className="small"><strong>{money(b.share)}</strong> to set aside in {monthWord(month)}</span>
                  <button onClick={() => call(`yearly/${b.id}/set-aside`)} disabled={busy}>Set aside {dollars(b.share)}</button>
                </div>
              )}
              {b.thenMonthly > 0 && (addMonths(b.due.slice(0, 7), -1) > month
                ? <div className="muted">Then {money(b.thenMonthly)} a month through {monthLabel(addMonths(b.due.slice(0, 7), -1))}.</div>
                : <div className="muted">Still {money(b.needed)} to set aside before it's due.</div>)}
              {b.message && <p className="caution"><Icon name="warning" size={16} /><span>{b.message}</span></p>}
              {removing === b.id ? (
                <div className="panel">
                  <span>Remove {b.name}? What's set aside for it stops counting as spoken for.</span>
                  <span className="panel-actions">
                    <button className="primary" onClick={async () => { if (await call(`yearly/${b.id}`, 'DELETE')) setRemoving(null) }} disabled={busy}>Remove</button>
                    <button onClick={() => setRemoving(null)} disabled={busy}>Keep it</button>
                  </span>
                </div>
              ) : (
                <div className="yb-actions">
                  <button className="mini" onClick={() => startEdit(b)}>Edit</button>
                  <button className="mini" onClick={() => setRemoving(b.id)}>Remove</button>
                </div>
              )}
            </>
          )}
        </div>
      ))}
      {!r.bills.length && editing !== 'new' && <p className="muted">No yearly bills yet.</p>}

      {r.suggestions.length > 0 && (
        <>
          <h3>From your charges</h3>
          <p className="muted">These come around every year or every few months. Add one to start setting money aside for it.</p>
          {r.suggestions.map((s) => (
            <div className="yb-suggest" key={s.key}>
              <span className="grow-text">
                <strong>{s.name}</strong> <span className="muted">· {s.category}</span>
                <span className="small block">
                  {money(s.amount)} on {fullDate(s.lastDate)}{s.variable ? ` (they've averaged ${money(s.average)})` : ''}, {often(s.months)}. Next about {fullDate(s.due)}.
                </span>
              </span>
              <span className="panel-actions">
                <button onClick={() => startAdd(s)} disabled={busy || editing === 'new'}>Add…</button>
                <button className="mini" onClick={() => call('yearly/dismiss', 'POST', { key: s.key })} disabled={busy}>Not a yearly bill</button>
              </span>
            </div>
          ))}
        </>
      )}

      {r.bills.length > 0 && (
        <div className="toolbar spaced">
          <label className="small">The set-aside money
            <select value={r.held} onChange={(e) => call('yearly/settings', 'PUT', { held: e.target.value })} disabled={busy}>
              <option value="checking">stays in checking</option>
              <option value="elsewhere">moves to another account</option>
            </select>
          </label>
          <span className="muted grow">
            {r.held === 'checking'
              ? 'Until payday keeps what is set aside so far out of what checking has free.'
              : 'Until payday only holds back the shares still to move out of checking.'}
          </span>
        </div>
      )}
    </section>
  )
}
