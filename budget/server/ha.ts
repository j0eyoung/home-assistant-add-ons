import { config } from './config.ts'

// Home Assistant through the Supervisor. With homeassistant_api: true in
// config.yaml the add-on gets SUPERVISOR_TOKEN; run anywhere else there is no
// token and sensors and phone alerts are skipped. SUPERVISOR_URL only points
// tests at a mock server.
const SUPERVISOR = (process.env.SUPERVISOR_URL || 'http://supervisor').replace(/\/+$/, '')
const CORE = `${SUPERVISOR}/core/api`
const token = () => process.env.SUPERVISOR_TOKEN || ''

export const haAvailable = () => Boolean(token())
export const OUTSIDE = 'Budget is running outside Home Assistant, so sensors and phone alerts are off.'

// Notify service names look like mobile_app_pixel_9; anything else is refused
// before it goes into a URL.
const SERVICE_RE = /^[a-z0-9_]{1,100}$/

async function call(method: string, url: string, body?: unknown): Promise<any> {
  if (!haAvailable()) throw new Error(OUTSIDE)
  const res = await fetch(url, {
    method,
    headers: { Authorization: `Bearer ${token()}`, 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
    signal: AbortSignal.timeout(10000),
  })
  const text = await res.text()
  if (!res.ok) throw Object.assign(new Error(`Home Assistant answered ${res.status}${text ? `: ${text.slice(0, 120)}` : ''}`), { status: res.status })
  try {
    return text ? JSON.parse(text) : null
  } catch {
    return null
  }
}

// Phones with the Home Assistant app: notify services named mobile_app_*.
async function lookUpPhones(): Promise<string[]> {
  const domains = (await call('GET', `${CORE}/services`)) as { domain: string; services: Record<string, unknown> }[] | null
  const notify = (domains ?? []).find((d) => d?.domain === 'notify')
  return Object.keys(notify?.services ?? {}).filter((s) => s.startsWith('mobile_app_')).sort()
}

// A found phone is kept for 10 minutes; "none yet" is asked again after 30
// seconds (right after pairing a phone, say).
let phones: { value: string; found: string[]; at: number; error: string | null } = { value: '', found: [], at: 0, error: null }

export type NotifyTarget = { service: string | null; source: 'option' | 'auto'; phones: string[]; problem: string | null }

export async function notifyTarget(): Promise<NotifyTarget> {
  if (config.notifyService) {
    const ok = SERVICE_RE.test(config.notifyService)
    return {
      service: ok ? config.notifyService : null,
      source: 'option',
      phones: phones.found,
      problem: ok ? null : `notify_service "${config.notifyService.slice(0, 60)}" isn't a notify service name. It looks like mobile_app_pixel_9.`,
    }
  }
  if (!haAvailable()) return { service: null, source: 'auto', phones: [], problem: OUTSIDE }
  if (Date.now() - phones.at > (phones.value ? 600000 : 30000)) {
    try {
      const found = await lookUpPhones()
      phones = { value: found.length === 1 ? found[0] : '', found, at: Date.now(), error: null }
    } catch (err: any) {
      phones = { ...phones, at: Date.now(), error: err.message }
    }
  }
  let problem: string | null = null
  if (phones.error) problem = `Couldn't ask Home Assistant which phones it has: ${phones.error}`
  else if (!phones.found.length) problem = 'No phone with the Home Assistant app was found. Install the app and sign in, or set notify_service in the add-on\'s Configuration tab.'
  else if (phones.found.length > 1) problem = `${phones.found.length} phones have the Home Assistant app (${phones.found.join(', ')}). Pick one with notify_service in the add-on's Configuration tab.`
  return { service: problem ? null : phones.value, source: 'auto', phones: phones.found, problem }
}

// Where a tapped notification opens: this add-on's page in Home Assistant.
let panel: string | null = null
async function panelUrl(): Promise<string | null> {
  if (panel) return panel
  try {
    const slug = (await call('GET', `${SUPERVISOR}/addons/self/info`))?.data?.slug
    if (typeof slug === 'string' && /^[\w-]+$/.test(slug)) panel = `/hassio/ingress/${slug}`
  } catch {
    // the notification still goes out, it just opens the app's start page
  }
  return panel
}

export async function notify(service: string, title: string, message: string, tag: string): Promise<void> {
  if (!SERVICE_RE.test(service)) throw new Error(`"${service.slice(0, 60)}" isn't a notify service name.`)
  const data: Record<string, unknown> = { tag, group: 'budget', channel: 'Budget' }
  const url = await panelUrl()
  if (url) Object.assign(data, { clickAction: url, url }) // Android uses clickAction, iPhone url
  try {
    await call('POST', `${CORE}/services/notify/${service}`, { title, message, data })
  } catch (err: any) {
    if (err.status === 400 || err.status === 404) {
      throw new Error(`Home Assistant has no notify.${service}. Check notify_service in the add-on's Configuration tab (it looks like mobile_app_pixel_9).`)
    }
    throw err
  }
}

// A plain state entity (no integration needed). Home Assistant forgets these
// when it restarts, so they're sent again on a timer.
export async function setState(entityId: string, state: string, attributes: Record<string, unknown>): Promise<void> {
  await call('POST', `${CORE}/states/${entityId}`, { state, attributes })
}
