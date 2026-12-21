import { useCallback, useEffect, useState } from 'react'
import { api, dollars, money, shortDate } from './api.ts'
import { Icon } from './Icon.tsx'

type Recurring = {
  key: string
  confirmed: boolean
  merchant: string
  category: string
  cadence: string
  amount: number
  average: number
  monthly: number
  count: number
  lastDate: string
  nextDate: string
  variable: boolean
  increase: { from: number; to: number } | null
  stopped: boolean
}
type Data = { items: Recurring[]; ignored: { key: string; label: string }[]; cadences: string[] }

export function RecurringPage({ onError }: { onError: (message: string) => void }) {
  const [data, setData] = useState<Data | null>(null)
  const load = useCallback(() => {
    api<Data>('recurring').then(setData).catch((e) => onError(e.message))
  }, [onError])
  useEffect(load, [load])

  const run = async (fn: () => Promise<unknown>) => {
    try {
      await fn()
      load()
    } catch (e: any) {
      onError(e.message)
    }
  }
  const actions: Actions = {
    setCadence: (r, cadence) => run(() => api('recurring', 'PUT', { key: r.key, label: r.merchant, status: 'yes', cadence })),
    ignore: (r) => run(() => api('recurring', 'PUT', { key: r.key, label: r.merchant, status: 'no' })),
    reset: (key) => run(() => api(`recurring/${encodeURIComponent(key)}`, 'DELETE')),
  }
  if (!data) return null

  const active = data.items.filter((r) => !r.stopped)
  const stopped = data.items.filter((r) => r.stopped)
  const monthly = active.reduce((s, r) => s + r.monthly, 0)
  const increases = active.filter((r) => r.increase)
  // Loan payments are bills here, but Safe to spend leaves them out (the plan
  // pays them as debts), so its Regular bills total is lower; say why.
  const loans = active.filter((r) => r.category === 'Debt Payments').reduce((s, r) => s + r.monthly, 0)

  return (
    <>
      <section>
        <dl className="figures">
          <div><dt>Recurring per month</dt><dd>{dollars(monthly)}<small>{active.length} bills and subscriptions{loans ? `, ${dollars(loans)} of it loan payments` : ''}</small></dd></div>
          <div><dt>Per year</dt><dd>{dollars(monthly * 12)}<small>at current prices</small></dd></div>
          <div><dt>Price increases</dt><dd>{increases.length}<small>{increases.length ? increases.map((r) => r.merchant).join(', ') : 'none detected'}</small></dd></div>
        </dl>
      </section>
      <section>
        <h2>Bills and subscriptions</h2>
        <p className="muted">
          Detected from repeat charges at the same merchant. Change how often or mark one as not recurring and it sticks.
          To add one that wasn't found (a yearly bill, say), use <strong>recurring</strong> on its transaction in Transactions.
          Safe to spend on the Dashboard counts these bills without loan payments and everyday categories like groceries, so its Regular bills total is lower.
        </p>
        <RecurringTable rows={active} cadences={data.cadences} actions={actions} />
      </section>
      {stopped.length > 0 && (
        <section>
          <h2>Possibly cancelled</h2>
          <p className="muted">These used to repeat but the expected charge hasn't shown up.</p>
          <RecurringTable rows={stopped} cadences={data.cadences} actions={actions} />
        </section>
      )}
      {data.ignored.length > 0 && (
        <section>
          <h2>Marked not recurring</h2>
          {data.ignored.map((i) => (
            <div className="account" key={i.key}>
              <div>{i.label}</div>
              <button className="link quiet" onClick={() => actions.reset(i.key)}>Undo</button>
            </div>
          ))}
        </section>
      )}
    </>
  )
}

type Actions = {
  setCadence: (r: Recurring, cadence: string) => void
  ignore: (r: Recurring) => void
  reset: (key: string) => void
}

function RecurringTable({ rows, cadences, actions }: { rows: Recurring[]; cadences: string[]; actions: Actions }) {
  if (!rows.length) return <p className="muted">Nothing detected yet.</p>
  return (
    <div className="table-wrap">
      <table className="recurring-table">
        <thead>
          <tr>
            <th>Merchant</th><th className="opt">Category</th><th className="cadence">How often</th><th className="num opt">Last charge</th>
            <th className="num">Per month</th><th className="date opt">Next</th><th className="actions" />
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={`${r.key}-${r.amount}-${r.cadence}`}>
              <td>
                {r.merchant}
                {r.confirmed && <span className="badge"><Icon name="check" size={12} />yours</span>}
                {r.increase && <span className="badge up"><Icon name="up" size={12} />from {money(r.increase.from)}</span>}
                {r.variable && <span className="badge">varies</span>}
                <div className="muted small only-narrow">{r.category} · {r.stopped ? `last ${shortDate(r.lastDate)}` : `next ${shortDate(r.nextDate)}`}</div>
              </td>
              <td className="opt muted">{r.category}</td>
              <td className="cadence">
                <select value={r.cadence} onChange={(e) => actions.setCadence(r, e.target.value)}>
                  {cadences.map((c) => <option key={c} value={c}>{c}</option>)}
                </select>
              </td>
              <td className="num opt">{money(r.amount)}</td>
              <td className="num">{money(r.monthly)}</td>
              <td className="date opt muted">{r.stopped ? `last ${shortDate(r.lastDate)}` : shortDate(r.nextDate)}</td>
              <td className="actions">
                <button className="mini" onClick={() => actions.ignore(r)}>not recurring</button>
                {r.confirmed && <button className="mini" onClick={() => actions.reset(r.key)}>back to automatic</button>}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
