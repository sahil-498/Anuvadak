import { useEffect, useRef, useState, type FormEvent } from 'react'
import { Button } from './components'

type Entry = { kind: 'input' | 'sql' | 'info' | 'error' | 'table' | 'result'; text?: string; rows?: Record<string, unknown>[] }

export function Terminal({ fallback, action, csrf, home }: { fallback: HTMLElement; action: string; csrf: string; home: string }) {
  const [query, setQuery] = useState('')
  const [lines, setLines] = useState<Entry[]>([])
  const [token, setToken] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const locked = useRef(false)
  useEffect(() => { fallback.hidden = true; return () => { fallback.hidden = false } }, [fallback])

  function add(entry: Entry) { setLines(prev => [...prev, entry]) }

  async function send(payload: Record<string, string>) {
    if (locked.current) return
    locked.current = true; setBusy(true)
    try {
      const response = await fetch(action, {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrf },
        body: JSON.stringify(payload),
      })
      if (response.status === 401 || response.status === 403 || response.redirected) {
        setToken(null)
        add({ kind: 'error', text: 'Your session expired or permission was denied. Log in again or contact an administrator.' })
        return
      }
      const data = await response.json()
      setToken(data.confirmation_required && typeof data.token === 'string' ? data.token : null)
      if (typeof data.sql === 'string') add({ kind: 'sql', text: data.sql })
      if (typeof data.error === 'string') add({ kind: 'error', text: data.error })
      if (typeof data.message === 'string') add({ kind: 'info', text: data.message })
      if (Array.isArray(data.result) && data.result.length > 0 && typeof data.result[0] === 'object' && data.result[0] !== null) {
        add({ kind: 'table', rows: data.result as Record<string, unknown>[] })
      } else if (data.result) {
        add({ kind: 'result', text: JSON.stringify(data.result, null, 2) })
      }
    } catch {
      setToken(null)
      add({ kind: 'error', text: 'The request could not be completed. Please try again.' })
    } finally {
      locked.current = false; setBusy(false)
    }
  }

  function submit(e: FormEvent) {
    e.preventDefault()
    const value = query.trim()
    if (!value || locked.current) return
    setToken(null)
    add({ kind: 'input', text: `sql> ${value}` })
    setQuery('')
    void send({ action: 'query', query: value })
  }

  return (
    <div className="af-terminal-page">
      <div className="context-band">
        <div>
          <div className="context-title-row"><h1>Terminal.SQL</h1></div>
          <p className="text-muted">Query the separate demo database (<code>core_location</code>, <code>core_sensor</code>) in natural language. Modifications require explicit confirmation.</p>
        </div>
        <div className="context-actions"><a className="btn-sm-outline" href={home}>Back to Workbench</a></div>
      </div>

      <div className="af-terminal-console" role="region" aria-label="SQL terminal">
        <div className="af-terminal-head">
          <span><strong>&gt;_ Terminal.SQL</strong> &nbsp;&middot;&nbsp; <span className="term-schema-pill">core_location · core_sensor</span></span>
          <span className="meta-pill" style={{ background: '#151924', borderColor: '#222736', color: '#22D3EE' }}>Read/Write Guarded</span>
        </div>

        <div className="af-terminal-output" role="log" aria-live="polite" aria-label="Terminal output">
          {lines.length === 0 && <p style={{ color: '#8E98AD' }}>Enter a natural-language query below to begin.</p>}
          {lines.map((line, index) => {
            if (line.kind === 'table' && line.rows && line.rows.length > 0) {
              const cols = Object.keys(line.rows[0])
              return (
                <table key={index} className="term-table">
                  <thead><tr>{cols.map(c => <th key={c}>{c}</th>)}</tr></thead>
                  <tbody>{line.rows.map((r, ri) => <tr key={ri}>{cols.map(c => <td key={c}>{String(r[c] ?? '')}</td>)}</tr>)}</tbody>
                </table>
              )
            }
            return <pre key={index} className={`af-terminal-${line.kind}`}>{line.text}</pre>
          })}
        </div>

        {token && (
          <div className="af-terminal-confirm" role="region" aria-label="Confirm modification">
            <p>Review the prepared SQL statement above before confirming execution.</p>
            <div>
              <Button type="button" secondary disabled={busy} onClick={() => void send({ action: 'cancel' })}>Cancel</Button>
              <Button type="button" disabled={busy} onClick={() => void send({ action: 'confirm', token })}>Confirm execution</Button>
            </div>
          </div>
        )}

        <form className="af-terminal-form" onSubmit={submit}>
          <label htmlFor="af-terminal-input" style={{ color: '#8E98AD', fontSize: 12, fontFamily: 'var(--af-font-mono)' }}>Describe your query</label>
          <div className="af-terminal-input">
            <input id="af-terminal-input" value={query} onChange={e => setQuery(e.target.value)} maxLength={8000} required autoComplete="off" placeholder="Describe your query (e.g. Show all locations)..." />
            <Button type="submit" disabled={busy || !query.trim()}>{busy ? 'Working…' : 'Run'}</Button>
          </div>
        </form>
      </div>
    </div>
  )
}
