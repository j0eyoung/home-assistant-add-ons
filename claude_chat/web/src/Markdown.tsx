import { memo, useMemo } from 'react'
import { Marked } from 'marked'
import DOMPurify from 'dompurify'
import hljs from 'highlight.js/lib/core'
import yaml from 'highlight.js/lib/languages/yaml'
import json from 'highlight.js/lib/languages/json'
import bash from 'highlight.js/lib/languages/bash'
import python from 'highlight.js/lib/languages/python'
import javascript from 'highlight.js/lib/languages/javascript'
import typescript from 'highlight.js/lib/languages/typescript'
import xml from 'highlight.js/lib/languages/xml'
import css from 'highlight.js/lib/languages/css'
import ini from 'highlight.js/lib/languages/ini'
import diff from 'highlight.js/lib/languages/diff'
import plaintext from 'highlight.js/lib/languages/plaintext'
import { copyText } from './api.ts'

hljs.registerLanguage('yaml', yaml)
hljs.registerLanguage('json', json)
hljs.registerLanguage('bash', bash)
hljs.registerLanguage('python', python)
hljs.registerLanguage('javascript', javascript)
hljs.registerLanguage('typescript', typescript)
hljs.registerLanguage('xml', xml)
hljs.registerLanguage('css', css)
hljs.registerLanguage('ini', ini)
hljs.registerLanguage('diff', diff)
hljs.registerLanguage('plaintext', plaintext)
hljs.registerAliases(['yml', 'jinja', 'jinja2'], { languageName: 'yaml' })
hljs.registerAliases(['sh', 'shell', 'console', 'zsh'], { languageName: 'bash' })
hljs.registerAliases(['js'], { languageName: 'javascript' })
hljs.registerAliases(['ts'], { languageName: 'typescript' })
hljs.registerAliases(['html', 'svg'], { languageName: 'xml' })
hljs.registerAliases(['toml', 'conf'], { languageName: 'ini' })
hljs.registerAliases(['text', 'txt', 'log'], { languageName: 'plaintext' })

const esc = (s: string) => s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;')

export function highlight(code: string, lang?: string): string {
  const l = (lang ?? '').toLowerCase()
  if (l && hljs.getLanguage(l)) {
    try {
      return hljs.highlight(code, { language: l, ignoreIllegals: true }).value
    } catch {
      return esc(code)
    }
  }
  return esc(code)
}

const marked = new Marked({ gfm: true, breaks: false })
marked.use({
  renderer: {
    code(token: any) {
      const lang = String(token.lang ?? '').split(/\s/)[0]
      return `<div class="codeblock"><div class="codehead"><span>${esc(lang || 'code')}</span><button type="button" class="copybtn" data-copy>Copy</button></div><pre><code class="hljs">${highlight(token.text, lang)}</code></pre></div>`
    },
  },
})

// Classes Claude's reply may carry: the code blocks and highlighting made here. Any other class
// (a page class such as "overlay" or "approval") is dropped, so a reply can't dress up as the page.
const REPLY_CLASS = /^(codeblock|codehead|copybtn|hljs(-[\w-]+)?|language-[\w-]+)$/

DOMPurify.addHook('afterSanitizeAttributes', (node) => {
  if (node.tagName === 'A') {
    node.setAttribute('target', '_blank')
    node.setAttribute('rel', 'noopener noreferrer')
  }
  const cls = node.getAttribute('class')
  if (cls !== null) {
    const keep = cls.split(/\s+/).filter((c) => REPLY_CLASS.test(c))
    if (keep.length) node.setAttribute('class', keep.join(' '))
    else node.removeAttribute('class')
  }
})

// What a reply is never allowed: styles (they could hide or restyle the approval buttons), forms,
// and anything the browser would fetch by itself (pictures, video, backgrounds).
const PURIFY = {
  USE_PROFILES: { html: true },
  ADD_ATTR: ['target', 'data-copy'],
  FORBID_TAGS: ['style', 'form', 'input', 'textarea', 'select', 'option', 'video', 'audio', 'source', 'track', 'picture'],
  FORBID_ATTR: ['style', 'background', 'poster', 'srcset'],
  SANITIZE_NAMED_PROPS: true,
}

export function renderMarkdown(text: string): string {
  const html = marked.parse(text, { async: false }) as string
  const box = document.createElement('div')
  box.append(DOMPurify.sanitize(html, { ...PURIFY, RETURN_DOM_FRAGMENT: true }))
  // A picture in a reply shows as a link to it: the page only fetches an address from a reply when you click it.
  for (const img of box.querySelectorAll('img')) {
    const src = img.getAttribute('src') ?? ''
    if (src.startsWith('data:image/')) continue
    const label = `Picture: ${img.getAttribute('alt') || src || 'no address'}`
    if (/^https?:\/\//i.test(src)) {
      const a = document.createElement('a')
      a.href = src
      a.target = '_blank'
      a.rel = 'noopener noreferrer'
      a.textContent = label
      img.replaceWith(a)
    } else {
      img.replaceWith(document.createTextNode(label))
    }
  }
  return box.innerHTML
}

function onClick(e: React.MouseEvent<HTMLDivElement>) {
  const btn = (e.target as HTMLElement).closest('[data-copy]') as HTMLElement | null
  if (!btn) return
  const code = btn.closest('.codeblock')?.querySelector('code')?.textContent ?? ''
  void copyText(code).then((ok) => {
    btn.textContent = ok ? 'Copied' : 'Copy failed'
    setTimeout(() => (btn.textContent = 'Copy'), 1500)
  })
}

export const Markdown = memo(function Markdown({ text, className }: { text: string; className?: string }) {
  const html = useMemo(() => renderMarkdown(text), [text])
  return <div className={`md ${className ?? ''}`} onClick={onClick} dangerouslySetInnerHTML={{ __html: html }} />
})
