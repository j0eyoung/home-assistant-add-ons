import { Fragment, useCallback, useEffect, useState } from 'react'
import { api, fullDate, money } from './api.ts'
import { Icon } from './Icon.tsx'

type Kind = { id: string; title: string; label: string; detail: string; on: boolean; now: string[] }
type Status = {
  available: boolean
  reason: string | null
  notify: { service: string | null; source: 'option' | 'auto'; phones: string[]; problem: string | null } | null
  sensors: { entity_id: string; name: string; state: string; unit: string | null }[]
  lastPublish: { at: string; sent: number; error: string | null } | null
  lastCheck: { at: string; sent: number; waiting: number; skipped: string | null; error: string | null } | null
  settings: { off: string[]; cardDays: number; quiet: boolean }
  quietHours: { from: number; until: number }
  kinds: Kind[]
}

const time = (iso: string) => new Date(iso).toLocaleString('en-US', { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' })
const hour = (h: number) => `${h % 12 || 12} ${h < 12 ? 'am' : 'pm'}`

// Long entity ids wrap after their dots and underscores, never mid-word.
const breakable = (id: string) => id.replace(/([._])/g, '$1\n').split('\n').map((part, i) => <Fragment key={i}>{part}<wbr /></Fragment>)

function sensorValue(s: Status['sensors'][number]) {
  if (s.state === 'unknown') return 'not known yet'
  if (s.unit === 'USD') return money(Number(s.state))
  if (/^\d{4}-\d{2}-\d{2}$/.test(s.state)) return fullDate(s.state)
  return `${s.state}${s.unit ? ` ${s.unit}` : ''}`
}

// Accounts tab: the sensors Budget keeps in Home Assistant and the phone alerts.
export function HomeAssistant({ onError }: { onError: (m: string) => void }) {
  const [s, setS] = useState<Status | null>(null)
  const [busy, setBusy] = useState('')
  const [result, setResult] = useState<{ ok: boolean; text: string } | null>(null)
  const load = useCallback(() => {
    api<Status>('homeassistant').then(setS).catch((e) => onError(e.message))
  }, [onError])
  useEffect(load, [load])

  const save = async (body: Record<string, unknown>) => {
    setBusy('save')
    try {
      setS(await api<Status>('homeassistant/alerts', 'PUT', body))
    } catch (e: any) {
      onError(e.message)
    }
    setBusy('')
  }
  const test = async () => {
    setBusy('test')
    setResult(null)
    try {
      const r = await api<{ service: string }>('homeassistant/test', 'POST')
      setResult({ ok: true, text: `Sent a test alert to notify.${r.service}. It should show on the phone in a few seconds.` })
    } catch (e: any) {
      setResult({ ok: false, text: e.message })
    }
    setBusy('')
  }

  if (!s) return null
  const n = s.notify
  return (
    <section className="ha">
      <h2>Home Assistant</h2>
      {!s.available ? (
        <p className="ha-state"><Icon name="info" size={18} /><span><strong>Off.</strong> {s.reason} They start working when Budget runs as the Home Assistant add-on.</span></p>
      ) : (
        <>
          <p className="ha-state">
            <Icon name="check" size={18} />
            <span>
              <strong>Sensors are on.</strong>{' '}
              {s.lastPublish
                ? s.lastPublish.error
                  ? `Last sent ${time(s.lastPublish.at)}, with a problem: ${s.lastPublish.error}`
                  : `${s.lastPublish.sent} sent to Home Assistant at ${time(s.lastPublish.at)}, again after each sync and every 30 minutes.`
                : 'They go to Home Assistant shortly after the add-on starts, after each sync and every 30 minutes.'}
            </span>
          </p>
          {n?.service ? (
            <p className="ha-state">
              <Icon name="check" size={18} />
              <span>
                <strong>Phone alerts go to notify.{n.service}</strong>{' '}
                {n.source === 'option' ? '(set as notify_service in the add-on options).' : '(the only phone with the Home Assistant app).'}
              </span>
            </p>
          ) : (
            <p className="caution"><Icon name="warning" size={16} /><span>{n?.problem ?? 'No phone to send alerts to.'}</span></p>
          )}
        </>
      )}

      <h3>Phone alerts</h3>
      <div className="alert-kinds">
        {s.kinds.map((k) => (
          <div className="alert-kind" key={k.id}>
            <label className="hit check-row">
              <input type="checkbox" checked={k.on} disabled={busy === 'save'} onChange={(e) => save({ on: { [k.id]: e.target.checked } })} />
              <span>
                <strong>{k.label}</strong>
                <span className="muted block">{k.detail}</span>
              </span>
            </label>
            {k.now.length > 0 && (
              <ul className="alert-now">
                {k.now.map((m) => <li key={m}><span className="muted">Right now: </span>{m}</li>)}
              </ul>
            )}
          </div>
        ))}
      </div>
      <div className="toolbar spaced">
        <label className="small">Warn about card payments
          <input className="amount day" type="number" min="1" max="10" step="1" defaultValue={s.settings.cardDays} key={s.settings.cardDays}
            aria-label="Days before a card payment is due"
            onBlur={(e) => Number(e.target.value) !== s.settings.cardDays && save({ cardDays: Number(e.target.value) })} />
          days ahead
        </label>
      </div>
      <label className="hit check-row">
        <input type="checkbox" checked={s.settings.quiet} disabled={busy === 'save'} onChange={(e) => save({ quiet: e.target.checked })} />
        <span>Alerts that come up between {hour(s.quietHours.from)} and {hour(s.quietHours.until)} wait until {hour(s.quietHours.until)}</span>
      </label>
      <p className="muted">
        Each alert goes out once (a card payment due soon: once a day until it's paid), and a restart doesn't send it again.
        {s.lastCheck ? ` Last checked ${time(s.lastCheck.at)}: ${s.lastCheck.sent ? `${s.lastCheck.sent} sent` : s.lastCheck.skipped?.replace(/\.$/, '') ?? (s.lastCheck.waiting ? `${s.lastCheck.waiting} waiting` : 'nothing new')}.` : ''}
        {s.lastCheck?.error ? ` The last send failed: ${s.lastCheck.error}` : ''}
      </p>
      <div className="toolbar">
        <button onClick={test} disabled={!s.available || Boolean(busy)}>{busy === 'test' ? 'Sending…' : 'Send a test alert'}</button>
      </div>
      {result && (
        <p className={result.ok ? 'notice good' : 'caution'} role="status">
          {!result.ok && <Icon name="warning" size={16} />}<span>{result.text}</span>
        </p>
      )}

      <details>
        <summary><strong>Sensors</strong> <span className="muted">{s.sensors.length}, for dashboards and automations</span></summary>
        {s.sensors.map((x) => (
          <div className="line sensor-line" key={x.entity_id}>
            <span>{x.name}<span className="muted block">{breakable(x.entity_id)}</span></span>
            <span>{sensorValue(x)}</span>
          </div>
        ))}
        <p className="muted">Home Assistant forgets these when it restarts; Budget sends them again within 30 minutes.</p>
      </details>
    </section>
  )
}
