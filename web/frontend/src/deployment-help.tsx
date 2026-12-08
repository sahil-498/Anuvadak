import { useEffect, useRef, useState } from 'react'
import { Button, Card } from './components'

type Build = { id: number; name: string; created: string }
type FormData = { screen: 'form'; builds: Build[]; values: Record<string, string>; errors: Record<string, string[]>; action: string; home: string; history: string }
type DetailData = { screen: 'detail'; reference: string; status: string; build_name: string; history: string; new: string }
export type DeploymentHelpData = FormData | DetailData

export function DeploymentHelp({ data, fallback, csrf }: { data: DeploymentHelpData; fallback: HTMLElement; csrf: string }) {
  const inFlight = useRef(false)
  const [submitting, setSubmitting] = useState(false)
  useEffect(() => { fallback.hidden = true; return () => { fallback.hidden = false } }, [fallback])

  if (data.screen === 'detail') {
    return (
      <div className="af-deployment">
        <div className="context-band">
          <div>
            <div className="context-title-row"><h1>Request saved</h1><span className="status-badge completed">{data.status}</span></div>
            <p className="text-muted">Your deployment help request is queued for review. No email has been sent.</p>
          </div>
        </div>
        <Card>
          <div className="meta-strip">
            <div className="meta-item"><span className="meta-label">Reference</span><strong className="meta-val mono">{data.reference}</strong></div>
            <div className="meta-item"><span className="meta-label">Build</span><strong className="meta-val">{data.build_name}</strong></div>
          </div>
          <div className="context-actions">
            <a className="btn-sm-outline" href={data.history}>Back to History</a>
            <a className="btn-sm-outline" href={data.new}>New help request</a>
          </div>
        </Card>
      </div>
    )
  }

  const error = (name: string) => data.errors[name]?.map(message => <p key={message} className="af-deployment-error" role="alert">{message}</p>)

  return (
    <div className="af-deployment">
      <div className="context-band">
        <div>
          <div className="context-title-row"><h1>Request deployment help</h1></div>
          <p className="text-muted">Tell us where you are stuck with a completed Django project.</p>
        </div>
      </div>
      <Card>
        <p className="af-deployment-notice"><strong>Keep credentials private.</strong> Do not include hosting passwords, API keys, database credentials, or connection strings.</p>
        {!data.builds.length ? (
          <div className="empty-state">
            <h3>No completed builds yet</h3>
            <p>Prepare and review a specification, then build it before requesting deployment help.</p>
            <p><a href={data.home}>Open workbench</a> · <a href={data.history}>View History</a></p>
          </div>
        ) : (
          <form method="post" action={data.action} className="af-deployment-form" onSubmit={event => { if (inFlight.current) { event.preventDefault(); return } inFlight.current = true; setSubmitting(true) }}>
            <input type="hidden" name="csrfmiddlewaretoken" value={csrf} />
            <input type="hidden" name="request_key" value={data.values.request_key} />
            {error('__all__')}{error('request_key')}
            <label htmlFor="help-build">Completed build</label>
            <select id="help-build" name="build" defaultValue={String(data.values.build)} required aria-invalid={!!data.errors.build}>
              <option value="">Select a build</option>
              {data.builds.map(build => <option key={build.id} value={build.id}>{build.name} · {new Date(build.created).toLocaleDateString()}</option>)}
            </select>
            {error('build')}
            <label htmlFor="help-email">Reply email</label>
            <input id="help-email" name="reply_email" type="email" maxLength={254} defaultValue={data.values.reply_email} required aria-invalid={!!data.errors.reply_email} />
            {error('reply_email')}
            <label htmlFor="help-platform">Hosting platform <span className="text-muted">(optional)</span></label>
            <input id="help-platform" name="platform" maxLength={80} defaultValue={data.values.platform} aria-invalid={!!data.errors.platform} />
            {error('platform')}
            <label htmlFor="help-issue">Describe the issue</label>
            <textarea id="help-issue" name="issue" rows={6} maxLength={4000} defaultValue={data.values.issue} required aria-invalid={!!data.errors.issue} />
            {error('issue')}
            <p className="text-muted">Saves a request for staff review; sends no email.</p>
            <Button type="submit" disabled={submitting}>{submitting ? 'Saving…' : 'Save request'}</Button>
          </form>
        )}
      </Card>
    </div>
  )
}
