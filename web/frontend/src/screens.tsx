import { useEffect, useRef, useState, type FormEvent } from 'react'
import { motion, useReducedMotion } from 'framer-motion'
import { Alert, Button, Card, GlassSurface } from './components'
import { VoiceInput } from './voice'
type Sample = { title: string; prompt: string; theme: string; workflow: string }
type Theme = { name: string; bg: string; accent: string }
type HomeProps = { fallback: HTMLElement; action: string; csrf: string; keyValue: string; disabled: boolean; samples: Sample[]; themes: Theme[]; history: string; firstRun:boolean }
const guidedQuestions = [
 {label: 'What is the app for?', example: 'Track stock and sales in a shop'},
 {label: 'What records and details do you need?', example: 'Products with SKU and price, and orders linked to customers'},
 {label: 'Who uses it, and what can they do?', example: 'Managers can edit products. Clerks can view products.'},
 {label: 'What actions or rules matter?', example: 'Confirm an order only when there is enough stock'},
]

function GuidedPrompt({prompt, onApply}: {prompt: string; onApply: (value: string) => void}) {
 const [answers, setAnswers] = useState(() => guidedQuestions.map(() => ''))
 const additions = answers.map(answer => answer.trim()).filter(Boolean).join('\n\n')
 const combined = [prompt.trimEnd(), additions].filter(Boolean).join('\n\n')
 const tooLong = combined.length > 8000

 function applyAnswers() {
  if (!additions || tooLong) return
  onApply(combined)
  setAnswers(guidedQuestions.map(() => ''))
 }

 return <details className="af-guided-prompt">
  <summary>Get help writing your request</summary>
  <p>Answer any question. Your answers go into the editable request below.</p>
  {guidedQuestions.map(({label, example}, index) => <label key={label}>
   {label}
   <input className="af-ui-input" value={answers[index]} placeholder={example}
    maxLength={2000}
    onChange={event => setAnswers(current => current.map((answer, position) => position === index ? event.target.value : answer))}
    onKeyDown={event => {
     if (event.key === 'Enter' && !event.nativeEvent.isComposing) {
      event.preventDefault()
      applyAnswers()
     }
    }} />
  </label>)}
  {tooLong && <p role="status">Shorten the request or your answers to fit the 8,000 character limit.</p>}
  <Button type="button" disabled={!additions || tooLong} onClick={applyAnswers}>Add answers to request</Button>
 </details>
}

export function Home({fallback, action, csrf, keyValue, disabled, samples, themes, history, firstRun}: HomeProps) {
 const [prompt, setPrompt] = useState(firstRun ? samples[0]?.prompt || '' : '')
 const [locale, setLocale] = useState('en')
 const [selectedSample,setSelectedSample]=useState(firstRun ? samples[0]?.title || '' : '')
 const [theme, setTheme] = useState('midnight')
 const [sensitiveData, setSensitiveData] = useState(false)
 const [busy, setBusy] = useState(false)
 const [error, setError] = useState('')
 const [login, setLogin] = useState(false)
 const inFlight = useRef(false)
 const reduce = useReducedMotion()
 useEffect(() => { fallback.hidden = true; return () => { fallback.hidden = false } }, [fallback])
 function selectTheme(value: string) { setTheme(value); const link = document.getElementById('theme-stylesheet') as HTMLLinkElement | null; if (link && themes.some(t => t.name === value)) link.href = `/static/${value}.css` }
 async function submit(event: FormEvent) {
  event.preventDefault()
  if (inFlight.current || disabled || !prompt.trim()) return
  inFlight.current = true; setBusy(true); setError(''); setLogin(false)
  let safeError = 'The request could not be completed. Please try again.'
  try {
   const response = await fetch(action, {method:'POST', credentials:'same-origin', headers:{'Content-Type':'application/json', 'X-CSRFToken':csrf, 'Idempotency-Key':keyValue}, body:JSON.stringify({prompt,theme,locale,sensitive_data:sensitiveData})})
   if (response.status === 401 || response.status === 403 || response.redirected) { setLogin(true); safeError = 'Your session or security token has expired. Reload this page or log in again, then retry.'; throw new Error('Authentication required') }
   const data = await response.json()
   if (!response.ok || !data.success) { if (typeof data.error === 'string') safeError = data.error; throw new Error('Request failed') }
   if (typeof data.job_url !== 'string' || !/^\/jobs\/[1-9]\d*\/$/.test(data.job_url)) throw new Error('The request could not be completed. Please try again.')
   window.location.assign(data.job_url); return
  } catch { setError(safeError); inFlight.current = false; setBusy(false) }
 }
 const actionButton = <Button type="submit" disabled={busy || disabled || !prompt.trim()}>{busy ? 'Preparing specification…' : 'Prepare specification'} <span aria-hidden="true">→</span></Button>
 return <div className="af-workbench-layout"><nav className="af-workbench-nav" aria-label="Workspace"><span>WORKSPACE</span><a className="is-active" href="/workbench/" aria-current="page">✎ &nbsp; New application</a><a href={history}>▤ &nbsp; History</a><div className="af-workbench-nav-note"><strong>Built with review</strong><p>Confirm your specification before creating an application.</p></div></nav><div className="af-workbench"><div className="af-workbench-intro"><div><span>YOUR WORKBENCH</span><h1>{firstRun ? "Start with an idea." : "Bring your idea into focus."}</h1><p>{firstRun ? "We’ve added a starter prompt below. Edit it, choose a theme, and prepare your first specification." : "Describe the app you need. Prepare a specification to review before you build."}</p></div><div className="af-workbench-steps" aria-label="Process: prepare, then review"><b>01</b> Prepare <i /> <b>02</b> Review</div></div><div className="af-workbench-grid"><form className="af-workbench-main" onSubmit={submit}><Card><div className="af-workbench-heading"><span>START HERE</span><h2>Describe your application</h2><p>Include the records you manage, who uses them, and what they need to do.</p></div>
 <label className="af-editor-label" htmlFor="af-locale">Prompt language</label><select id="af-locale" className="af-ui-input" value={locale} onChange={e=>{setLocale(e.target.value);setSelectedSample('')}}><option value="en">English</option><option value="hi">Hindi</option><option value="mr">Marathi</option><option value="gu">Gujarati</option><option value="ta">Tamil</option><option value="te">Telugu</option></select>{locale !== 'en' && <p className="af-language-notice">If interpretation is enabled, your prompt is sent to a configured Groq or Gemini provider for an English interpretation. Review it before building; unclear wording may stop preparation.</p>}
 {locale === 'en' && <GuidedPrompt prompt={prompt} onApply={value => {setPrompt(value);setSelectedSample('');document.getElementById('af-requirements')?.focus()}} />}
 <label className="af-editor-label" htmlFor="af-requirements">Your requirements <span>{prompt.length} / 8000</span></label><textarea id="af-requirements" lang={locale} value={prompt} onChange={e => {setPrompt(e.target.value);setSelectedSample('')}} maxLength={8000} required rows={7} placeholder="For example: I need a library app to manage books, members and loans…" />
 <label><input type="checkbox" checked={sensitiveData} onChange={event => setSensitiveData(event.target.checked)} /> Require record scoping for sensitive data</label>
 <VoiceInput locale={locale} adapter={fallback.dataset.speechAdapter || 'browser'} onTranscript={text => {setPrompt(current => (current + (current && !/\s$/.test(current) ? ' ' : '') + text).slice(0, 8000)); setSelectedSample('')}} />
 <div className="af-samples"><strong>Need a starting point?</strong><span> Choose an English example to fill the editor.</span><div>{samples.map(sample => <button key={sample.title} type="button" aria-pressed={selectedSample===sample.title} onClick={() => {setPrompt(sample.prompt);setLocale('en');setSelectedSample(sample.title);selectTheme(sample.theme)}}><span><strong>{sample.title}</strong><small>{sample.title==='Library' ? 'Books, members & loans' : sample.title==='Inventory' ? 'Products & stock' : 'Requests & approvals'}</small></span><span aria-hidden="true"> →</span></button>)}</div>{selectedSample && <p className="af-sample-workflow">{samples.find(s=>s.title===selectedSample)?.workflow} Review the prepared specification before building.</p>}</div></Card>
 <Card><fieldset className="af-theme-picker"><legend><span className="af-theme-overline">MAKE IT YOURS</span>Choose a theme</legend><p>Set the starting look for your generated application.</p><div>{themes.map(item => <label key={item.name} className={`af-theme-option ${theme === item.name ? 'selected' : ''}`}><input type="radio" name="af-theme" value={item.name} checked={theme === item.name} onChange={() => selectTheme(item.name)} /><span className="af-theme-swatch" style={{backgroundColor:item.bg, borderColor:item.accent}}><i style={{backgroundColor:item.accent}} /></span><span>{item.name}</span></label>)}</div></fieldset></Card>
 {error && <motion.div initial={reduce ? false : {opacity:0}} animate={{opacity:1}} transition={{duration:reduce ? 0 : .15}}><Alert>{error}{login && <> <a href="/accounts/login/?next=/workbench/">Log in</a></>}</Alert></motion.div>}
 {disabled && <p className="af-limit">Daily IP work limit reached. Try again when an attempt leaves the rolling 24-hour window.</p>}
 <div className="af-prepare"><div><strong>Ready to prepare?</strong><p>Your next step is a reviewable draft, not a build.</p></div><span className="af-action-fallback">{actionButton}</span></div>{busy && <p role="status" aria-live="polite">Preparing your specification…</p>}</form>
 <aside className="af-workbench-aside"><GlassSurface className="af-ui-card af-workbench-feature"><div className="af-workbench-heading"><span>THE PROCESS</span><h2>From idea to application</h2><p>Clarity now makes for a better build later.</p></div><ol><li><b>Describe & prepare</b><p>Explain your requirements and select a theme.</p></li><li><b>Review your draft</b><p>Find saved specifications in <a href={history}>History</a> and check the design.</p></li><li><b>Build when ready</b><p>Build from the saved draft after unresolved requirements are addressed.</p></li></ol></GlassSurface><div className="af-workbench-guard"><strong>Clarity comes first</strong><p>Building stays blocked while requirements are ambiguous, missing or unsupported.</p></div></aside></div></div></div>
}
export function Account({section}: {section: HTMLElement}) {
 const container = useRef<HTMLDivElement>(null)
 useEffect(() => {
  const parent=section.parentNode, next=section.nextSibling
  const forms=Array.from(section.querySelectorAll<HTMLFormElement>('form[data-auth-pending]'))
  const buttons=forms.map(form=>form.querySelector<HTMLButtonElement>('button[type=submit]')).filter((button): button is HTMLButtonElement=>Boolean(button))
  const initiallyDisabled=new Map(buttons.map(button=>[button,button.disabled]))
  const status=document.createElement('span'); status.className='auth-submit-status'; status.setAttribute('role','status'); status.setAttribute('aria-live','polite'); section.appendChild(status)
  let pending=false
  const reset=()=>{pending=false; status.textContent=''; forms.forEach(form=>form.removeAttribute('aria-busy')); buttons.forEach(button=>{button.disabled=initiallyDisabled.get(button) || false; button.classList.remove('is-pending')})}
  const listeners=forms.map(form=>{const listener=(event: Event)=>{if(pending){event.preventDefault();return} if(event.defaultPrevented) return; const button=form.querySelector<HTMLButtonElement>('button[type=submit]'); if(!button || button.disabled) return; pending=true; form.setAttribute('aria-busy','true'); button.classList.add('is-pending'); status.textContent=form.dataset.authPending || ''; buttons.forEach(item=>{item.disabled=true}); queueMicrotask(()=>{if(event.defaultPrevented) reset()})}; form.addEventListener('submit',listener);return {form,listener}})
  container.current?.appendChild(section); window.addEventListener('pageshow',reset)
  return ()=>{window.removeEventListener('pageshow',reset); listeners.forEach(({form,listener})=>form.removeEventListener('submit',listener));reset();status.remove();if(parent) parent.insertBefore(section,next)}
 }, [section])
 return <div className="af-account" ref={container} />
}
