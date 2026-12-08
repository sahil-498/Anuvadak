import { useEffect, useMemo, useRef, useState, type FormEvent } from 'react'
import { Alert, Button, Card } from './components'
import { VoiceInput } from './voice'

type Sample = { title: string; prompt: string; theme: string; workflow: string }
type Theme = { name: string; bg: string; accent: string }
type HomeProps = { fallback: HTMLElement; action: string; csrf: string; keyValue: string; disabled: boolean; samples: Sample[]; themes: Theme[]; history: string; firstRun: boolean }

const guidedQuestions = [
  { label: 'What is the app for?', example: 'Track stock and sales in a shop' },
  { label: 'What records and details do you need?', example: 'Products with SKU and price, and orders linked to customers' },
  { label: 'Who uses it, and what can they do?', example: 'Managers can edit products. Clerks can view products.' },
  { label: 'What actions or rules matter?', example: 'Confirm an order only when there is enough stock' },
]

function deriveTargetApp(prompt: string): string {
  const text = prompt.toLowerCase()
  if (text.includes('library') || text.includes('book') || text.includes('loan')) return 'LibraryManager'
  if (text.includes('inventory') || text.includes('warehouse') || text.includes('stock')) return 'InventoryTracker'
  if (text.includes('leave') || text.includes('employee')) return 'LeavePortal'
  if (text.includes('clinic') || text.includes('patient') || text.includes('appointment')) return 'ClinicScheduler'
  return 'CustomAppSpec'
}

function GuidedPrompt({ prompt, onApply }: { prompt: string; onApply: (value: string) => void }) {
  const [answers, setAnswers] = useState(() => guidedQuestions.map(() => ''))
  const additions = answers.map(answer => answer.trim()).filter(Boolean).join('\n\n')
  const combined = [prompt.trimEnd(), additions].filter(Boolean).join('\n\n')
  const tooLong = combined.length > 8000

  function applyAnswers() {
    if (!additions || tooLong) return
    onApply(combined)
    setAnswers(guidedQuestions.map(() => ''))
  }

  return (
    <details className="af-guided-prompt">
      <summary>Guided prompt builder</summary>
      <p className="text-muted">Answer any prompt section below to append structured requirements.</p>
      {guidedQuestions.map(({ label, example }, index) => (
        <label key={label}>
          {label}
          <input
            className="af-ui-input"
            value={answers[index]}
            placeholder={example}
            maxLength={2000}
            onChange={event => setAnswers(current => current.map((answer, position) => position === index ? event.target.value : answer))}
            onKeyDown={event => {
              if (event.key === 'Enter' && !event.nativeEvent.isComposing) {
                event.preventDefault()
                applyAnswers()
              }
            }}
          />
        </label>
      ))}
      {tooLong && <p role="status">Shorten the request or your answers to fit the 8,000 character limit.</p>}
      <Button type="button" secondary disabled={!additions || tooLong} onClick={applyAnswers}>Add answers to request</Button>
    </details>
  )
}

export function Home({ fallback, action, csrf, keyValue, disabled, samples, themes, history, firstRun }: HomeProps) {
  const [prompt, setPrompt] = useState(firstRun ? samples[0]?.prompt || '' : '')
  const [locale, setLocale] = useState('en')
  const [selectedSample, setSelectedSample] = useState(firstRun ? samples[0]?.title || '' : '')
  const [theme, setTheme] = useState('midnight')
  const [sensitiveData, setSensitiveData] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [login, setLogin] = useState(false)
  const inFlight = useRef(false)
  useEffect(() => { fallback.hidden = true; return () => { fallback.hidden = false } }, [fallback])

  const targetHint = useMemo(() => deriveTargetApp(prompt), [prompt])
  const selectedThemeInfo = themes.find(t => t.name === theme) || themes[0]

  function selectTheme(value: string) {
    setTheme(value)
    const link = document.getElementById('theme-stylesheet') as HTMLLinkElement | null
    if (link && themes.some(t => t.name === value)) link.href = `/static/${value}.css`
  }

  async function submit(event: FormEvent) {
    event.preventDefault()
    if (inFlight.current || disabled || !prompt.trim()) return
    inFlight.current = true; setBusy(true); setError(''); setLogin(false)
    let safeError = 'The request could not be completed. Please try again.'
    try {
      const response = await fetch(action, {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrf, 'Idempotency-Key': keyValue },
        body: JSON.stringify({ prompt, theme, locale, sensitive_data: sensitiveData }),
      })
      if (response.status === 401 || response.status === 403 || response.redirected) {
        setLogin(true)
        safeError = 'Your session or security token has expired. Reload this page or log in again, then retry.'
        throw new Error('Authentication required')
      }
      const data = await response.json()
      if (!response.ok || !data.success) {
        if (typeof data.error === 'string') safeError = data.error
        throw new Error('Request failed')
      }
      if (typeof data.job_url !== 'string' || !/^\/jobs\/[1-9]\d*\/$/.test(data.job_url)) throw new Error('The request could not be completed. Please try again.')
      window.location.assign(data.job_url)
      return
    } catch {
      setError(safeError)
      inFlight.current = false
      setBusy(false)
    }
  }

  return (
    <div className="af-workbench">
      <div className="af-workbench-intro">
        <div>
          <h1>New application specification</h1>
          <p>{firstRun ? 'Starter prompt loaded below. Refine requirements, pick a theme, and prepare a reviewable specification.' : 'Describe entities, user roles, and rules in plain English. Anuvadak validates your spec before generating Django code.'}</p>
        </div>
        <div className="af-target-pill" aria-label="Derived specification target preview">
          <i aria-hidden="true" />
          <span>Target App:</span>
          <strong>{targetHint}</strong>
        </div>
      </div>

      <div className="af-workbench-grid">
        <form className="af-workbench-main" onSubmit={submit}>
          <Card>
            <div className="af-card-head">
              <label htmlFor="af-requirements"><h2>Application Request</h2></label>
              <span className="af-card-meta">{prompt.length} / 8000 chars</span>
            </div>
            <textarea
              id="af-requirements"
              lang={locale}
              value={prompt}
              onChange={e => { setPrompt(e.target.value); setSelectedSample('') }}
              maxLength={8000}
              required
              rows={6}
              placeholder="For example: I need a library app to manage books, members and loans…"
            />
            <div className="af-samples">
              <div className="af-samples-row">
                <span>Examples:</span>
                {samples.map(sample => (
                  <button
                    key={sample.title}
                    type="button"
                    aria-pressed={selectedSample === sample.title}
                    onClick={() => { setPrompt(sample.prompt); setLocale('en'); setSelectedSample(sample.title); selectTheme(sample.theme) }}
                  >
                    {sample.title}
                  </button>
                ))}
              </div>
              {selectedSample && <p className="af-sample-workflow">{samples.find(s => s.title === selectedSample)?.workflow}</p>}
            </div>
            <div className="af-controls-row">
              <label htmlFor="af-locale">Locale:
                <select id="af-locale" className="af-ui-input" value={locale} onChange={e => { setLocale(e.target.value); setSelectedSample('') }}>
                  <option value="en">English</option>
                  <option value="hi">Hindi</option>
                  <option value="mr">Marathi</option>
                  <option value="gu">Gujarati</option>
                  <option value="ta">Tamil</option>
                  <option value="te">Telugu</option>
                </select>
              </label>
              <label className="af-checkbox-label">
                <input type="checkbox" checked={sensitiveData} onChange={event => setSensitiveData(event.target.checked)} />
                Require record scoping (sensitive data)
              </label>
            </div>
            {locale !== 'en' && <p className="af-language-notice">If interpretation is enabled, non-English input is sent to a configured Groq or Gemini provider for English interpretation. Review before building.</p>}
            {locale === 'en' && <GuidedPrompt prompt={prompt} onApply={value => { setPrompt(value); setSelectedSample(''); document.getElementById('af-requirements')?.focus() }} />}
            <VoiceInput locale={locale} adapter={fallback.dataset.speechAdapter || 'browser'} onTranscript={text => { setPrompt(current => (current + (current && !/\s$/.test(current) ? ' ' : '') + text).slice(0, 8000)); setSelectedSample('') }} />
          </Card>

          <Card>
            <div className="af-card-head">
              <h2>Generated App Visual Theme</h2>
              <span className="af-card-meta">themes/*.css contract</span>
            </div>
            <fieldset className="af-theme-picker">
              <legend className="visually-hidden">Choose a generated-app theme</legend>
              <div>
                {themes.map(item => (
                  <label key={item.name} className={`af-theme-option ${theme === item.name ? 'selected' : ''}`}>
                    <input type="radio" name="af-theme" value={item.name} checked={theme === item.name} onChange={() => selectTheme(item.name)} />
                    <div className="af-theme-mini" style={{ backgroundColor: item.bg, borderColor: item.accent, color: item.accent }}>
                      <div className="af-theme-mini-side" />
                      <div className="af-theme-mini-body">
                        <div className="af-theme-mini-line" />
                        <div className="af-theme-mini-btn" style={{ backgroundColor: item.accent }} />
                      </div>
                    </div>
                    <div className="af-theme-foot">
                      <span>{item.name}</span>
                    </div>
                  </label>
                ))}
              </div>
            </fieldset>
          </Card>

          {error && <Alert>{error}{login && <> <a href="/accounts/login/?next=/workbench/">Log in</a></>}</Alert>}
          {disabled && <p className="af-limit">Daily IP work limit reached. Try again when an attempt leaves the rolling 24-hour window.</p>}

          <Card>
            <div className="af-prepare">
              <span className="text-muted">Produces a reviewable AppSpec draft before writing project files.</span>
              <div className="af-prepare-actions">
                <Button type="button" secondary onClick={() => { setPrompt(''); setSelectedSample('') }}>Reset</Button>
                <Button type="submit" disabled={busy || disabled || !prompt.trim()}>{busy ? 'Preparing specification…' : 'Prepare specification'}</Button>
              </div>
            </div>
            {busy && <div className="prog-track" role="status" aria-live="polite"><div className="prog-fill" /></div>}
          </Card>
        </form>

        <aside className="af-workbench-aside">
          <Card>
            <div className="af-card-head">
              <h2>Spec Engine Routing</h2>
              <span className="af-card-meta">{busy ? 'Submitting request…' : 'Awaiting preparation'}</span>
            </div>
            <div className="af-inspector-rows">
              <div className="af-inspector-row"><span>1. Prompt Cache &amp; Constraints</span></div>
              <div className="af-inspector-row"><span>2. Domain Classifier &amp; NER</span></div>
              <div className="af-inspector-row"><span>3. Blueprint + Patch / Spec</span></div>
            </div>
          </Card>
          <Card>
            <div className="af-card-head">
              <h2>Build Readiness</h2>
              <a className="af-card-meta" href={history}>History</a>
            </div>
            <dl className="af-kv-list">
              <div><dt>Selected theme</dt><dd>{selectedThemeInfo?.name || theme}</dd></div>
              <div><dt>Template renderer</dt><dd>Jinja2 StrictUndefined</dd></div>
              <div><dt>Output sandbox</dt><dd>Isolated child settings</dd></div>
              <div><dt>Packaging</dt><dd>ZIP + Hosting PDF</dd></div>
            </dl>
          </Card>
        </aside>
      </div>
    </div>
  )
}

export function Account({ section }: { section: HTMLElement }) {
  const container = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const parent = section.parentNode, next = section.nextSibling
    const forms = Array.from(section.querySelectorAll<HTMLFormElement>('form[data-auth-pending]'))
    const buttons = forms.map(form => form.querySelector<HTMLButtonElement>('button[type=submit]')).filter((button): button is HTMLButtonElement => Boolean(button))
    const initiallyDisabled = new Map(buttons.map(button => [button, button.disabled]))
    const status = document.createElement('span'); status.className = 'auth-submit-status'; status.setAttribute('role', 'status'); status.setAttribute('aria-live', 'polite'); section.appendChild(status)
    let pending = false
    const reset = () => { pending = false; status.textContent = ''; forms.forEach(form => form.removeAttribute('aria-busy')); buttons.forEach(button => { button.disabled = initiallyDisabled.get(button) || false; button.classList.remove('is-pending') }) }
    const listeners = forms.map(form => { const listener = (event: Event) => { if (pending) { event.preventDefault(); return } if (event.defaultPrevented) return; const button = form.querySelector<HTMLButtonElement>('button[type=submit]'); if (!button || button.disabled) return; pending = true; form.setAttribute('aria-busy', 'true'); button.classList.add('is-pending'); status.textContent = form.dataset.authPending || ''; buttons.forEach(item => { item.disabled = true }); queueMicrotask(() => { if (event.defaultPrevented) reset() }) }; form.addEventListener('submit', listener); return { form, listener } })
    container.current?.appendChild(section); window.addEventListener('pageshow', reset)
    return () => { window.removeEventListener('pageshow', reset); listeners.forEach(({ form, listener }) => form.removeEventListener('submit', listener)); reset(); status.remove(); if (parent) parent.insertBefore(section, next) }
  }, [section])
  return <div className="af-account" ref={container} />
}
