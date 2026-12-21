import { useState } from 'react'

// A date or month that may be blank. Blank, the browser draws "mm/dd/yyyy" or
// "--------- ----", which reads like broken data; show a plain button instead
// and open the field when it's tapped. Saves on blur (and on each complete
// month, since a month field has no half-typed state).
export function OptionalDate({ type, value, label, setLabel = 'Set a date', onCommit }: {
  type: 'date' | 'month'
  value: string | null
  label: string
  setLabel?: string
  onCommit: (value: string | null) => void
}) {
  const [open, setOpen] = useState(false)
  if (!value && !open) {
    return <button className="mini set-date" onClick={() => setOpen(true)} aria-label={`${setLabel}: ${label}`}>{setLabel}</button>
  }
  const commit = (v: string) => {
    if ((v || null) !== value) onCommit(v || null)
  }
  return (
    <input type={type} defaultValue={value ?? ''} key={value ?? ''} autoFocus={open && !value} aria-label={label}
      onChange={(e) => type === 'month' && e.target.value && commit(e.target.value)}
      onBlur={(e) => {
        commit(e.target.value)
        setOpen(false)
      }} />
  )
}
