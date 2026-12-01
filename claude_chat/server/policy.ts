// Which tool calls need the user's OK, and how an approval card describes them.
// Reading files and Home Assistant never asks; opening a web page, searching the web,
// changing files, calling services, restarting and running commands do (unless the chat's
// mode or an "allow for this chat" says otherwise).

export const EDIT_TOOLS = new Set(['Edit', 'Write', 'MultiEdit', 'NotebookEdit'])

// Built-in tools that only read. Claude Code already allows most of these;
// listing them keeps reads outside the working folder (/share, /addon_configs) quiet too.
// Skill only loads a skill's instructions (such as the bundled Home Assistant best practices).
export const READ_TOOLS = ['Read', 'Glob', 'Grep', 'LS', 'TodoWrite', 'ToolSearch', 'ListMcpResourcesTool', 'ReadMcpResourceTool', 'Skill']

// The web asks: anything Claude puts in an address or a search goes out of the house, so a page or log
// line that tells Claude to "send this to ..." can't quietly carry a password with it.
export const WEB_TOOLS = new Set(['WebFetch', 'WebSearch'])

function hostOf(url: unknown): string {
  try {
    return new URL(String(url ?? '')).hostname.toLowerCase()
  } catch {
    return ''
  }
}

const MCP_WRITE = /(call|set|create|update|delete|remove|restart|reload|rename|enable|disable|toggle|turn|trigger|fire|install|uninstall|write|save|execute|run|start|stop|backup|restore|edit|add|assign|import|apply|move|reset|purge|send|notify)/i
const MCP_READ = /(get|list|search|find|read|fetch|describe|overview|history|logbook|trace|check|render|status|info|state|statistics|logs|query|show|summar|evaluate|explain|count|validate)/i

// ha-mcp and other MCP tools: allow ones whose names say they only read.
export function isReadOnlyMcp(toolName: string): boolean {
  if (!toolName.startsWith('mcp__')) return false
  const name = toolName.split('__').slice(2).join('__') || toolName
  return MCP_READ.test(name) && !MCP_WRITE.test(name)
}

// Restarting or stopping Home Assistant, and rebooting or shutting down the machine it runs on.
const RESTART_RE = /(supervisor\/core\/(restart|stop|rebuild)|supervisor\/host\/(reboot|shutdown)|\bha\s+(core|host)\s+(restart|reboot|shutdown|stop|rebuild)|services\/homeassistant\/(restart|stop)|services\/hassio\/host_(reboot|shutdown)|homeassistant\.(restart|stop)|hassio\.host_(reboot|shutdown))/i

export function isRestart(toolName: string, input: any): boolean {
  if (toolName.startsWith('mcp__') && /restart|reboot|shutdown/i.test(toolName)) return true
  if (toolName.startsWith('mcp__') && /call_service|service/i.test(toolName)) {
    const s = JSON.stringify(input ?? {})
    if (/homeassistant["'.\s,:]*(restart|stop)|"service":\s*"(restart|stop)"/i.test(s) && /homeassistant/i.test(s)) return true
    if (/host_(reboot|shutdown)/i.test(s) && /hassio/i.test(s)) return true
  }
  if (toolName === 'Bash') return RESTART_RE.test(String(input?.command ?? ''))
  return false
}

// Only Home Assistant's ingress proxy may reach the add-on there: the page has no login of its own.
// Away from Home Assistant (a development copy) anything may.
export function fromIngress(addr: string | undefined, onHA: boolean): boolean {
  if (!onHA) return true
  return (addr ?? '').replace(/^::ffff:/, '') === '172.30.32.2'
}

export function filePathOf(input: any): string {
  return String(input?.file_path ?? input?.notebook_path ?? input?.path ?? '')
}

const base = (p: string) => p.split(/[\\/]/).pop() || p

export function describe(toolName: string, input: any, sdkTitle?: string): { title: string; risk?: string } {
  const restart = isRestart(toolName, input)
  if (restart && /reboot|shutdown/i.test(toolName + JSON.stringify(input ?? {}))) {
    return { title: 'Claude wants to reboot or shut down the Home Assistant machine', risk: 'Home Assistant and every add-on go offline. After a shutdown the machine stays off until someone switches it on.' }
  }
  if (restart) return { title: 'Claude wants to restart Home Assistant', risk: 'Home Assistant will be offline for a minute or two. The add-on checks the configuration first.' }
  if (EDIT_TOOLS.has(toolName)) {
    const p = filePathOf(input)
    const name = base(p)
    const risk = /\.storage[\\/]/.test(p)
      ? 'This file is Home Assistant’s internal storage. Editing it while Home Assistant runs can lose changes or break things.'
      : /secrets\.yaml$/.test(p)
        ? 'This file holds your passwords and keys.'
        : undefined
    return { title: toolName === 'Write' ? `Claude wants to write ${name}` : `Claude wants to edit ${name}`, risk }
  }
  if (toolName === 'Bash') {
    const cmd = String(input?.command ?? '')
    const risk = /\brm\s+-|\bmv\s|\bdd\s|\bmkfs|\bchmod\s|\bchown\s/.test(cmd)
      ? 'This command deletes, moves or changes permissions on files.'
      : /curl[^|]*-X\s*(POST|PUT|DELETE)|--data|\s-d\s/.test(cmd) && /supervisor/.test(cmd)
        ? 'This command changes something in Home Assistant through its API.'
        : undefined
    return { title: sdkTitle || 'Claude wants to run a command', risk }
  }
  if (toolName === 'WebFetch') {
    const host = hostOf(input?.url)
    return { title: `Claude wants to open a web page on ${host || 'the web'}`, risk: 'Whatever is in the page address goes to that website.' }
  }
  if (toolName === 'WebSearch') {
    return { title: `Claude wants to search the web for “${String(input?.query ?? '')}”`, risk: 'The search words go to the search service.' }
  }
  if (toolName.startsWith('mcp__')) {
    const [, server, ...rest] = toolName.split('__')
    const action = rest.join('__').replace(/^ha_/, '').replace(/_/g, ' ')
    const svc = input?.domain && input?.service ? ` (${input.domain}.${input.service})` : ''
    return { title: sdkTitle || `Claude wants to use ${server === 'home-assistant' ? 'Home Assistant' : server}: ${action}${svc}` }
  }
  return { title: sdkTitle || `Claude wants to use ${toolName}` }
}

// The key "Allow for this chat" remembers, and the button text for it.
export function alwaysKey(toolName: string, input?: any): { key: string; label: string } {
  if (EDIT_TOOLS.has(toolName)) return { key: 'edits', label: 'Allow file edits in this chat' }
  // One website at a time: allowing home-assistant.io doesn't open the door to every other site
  if (toolName === 'WebFetch') {
    const host = hostOf(input?.url)
    return { key: `WebFetch:${host}`, label: host ? `Allow pages on ${host} in this chat` : 'Allow this web page in this chat' }
  }
  if (toolName === 'WebSearch') return { key: 'WebSearch', label: 'Allow web searches in this chat' }
  if (toolName === 'Bash') return { key: 'Bash', label: 'Allow commands in this chat' }
  if (toolName.startsWith('mcp__')) {
    const action = toolName.split('__').slice(2).join(' ').replace(/^ha_/, '').replace(/_/g, ' ')
    return { key: toolName, label: `Allow “${action}” in this chat` }
  }
  return { key: toolName, label: `Allow ${toolName} in this chat` }
}
