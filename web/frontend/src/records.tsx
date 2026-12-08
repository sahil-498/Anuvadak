import { useEffect, useState, type ReactNode } from 'react'
import { Card } from './components'

type Page = { number: number; pages: number; total: number; previous: string | null; next: string | null }
type Job = { id: number; operation: string; status: string; url: string; result_url: string | null }
type Draft = { id: number; name: string; theme: string; status: string; created: string; updated: string; url: string | null }
type Build = { id: number; name: string; theme: string; status: string; created: string; legacy: boolean; url: string; zip: string | null; pdf: string | null }
export type HistoryData = { jobs: Job[]; drafts: Draft[]; builds: Build[]; draft_pagination: Page; build_pagination: Page; home: string }
export type ResultData = { name: string; theme: string; status: string; state: string; created: string; source: string; revision: number | null; legacy: boolean; latency: number | null; tokens: number | null; token_accounting: string | null; zip: string | null; pdf: string | null; windows: string | null; windows_state: string; history: string; deployment_help: string | null }

const date = (value: string) => new Date(value).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' })
const badgeClass = (status: string) => status.toLowerCase().replace(/\s+/g, '-')

function Pagination({ page, label }: { page: Page; label: string }) {
  return (
    <nav className="pagination-nav" aria-label={`${label} pages`}>
      {page.previous && <a href={page.previous}>Previous</a>}
      <span>Page {page.number} of {page.pages}</span>
      {page.next && <a href={page.next}>Next</a>}
    </nav>
  )
}

function Mount({ fallback, children }: { fallback: HTMLElement; children: ReactNode }) {
  useEffect(() => { fallback.hidden = true; return () => { fallback.hidden = false } }, [fallback])
  return <div className="af-review-shell">{children}</div>
}

export function History({ data, fallback }: { data: HistoryData; fallback: HTMLElement }) {
  const [filter, setFilter] = useState<'all' | 'drafts' | 'builds' | 'jobs'>('all')
  return (
    <Mount fallback={fallback}>
      <div className="context-band">
        <div>
          <div className="context-title-row"><h1>History</h1></div>
          <p className="text-muted">Specifications, completed builds, and background jobs for your account.</p>
        </div>
        <div className="af-filter-tabs" role="tablist" aria-label="Filter history">
          <button type="button" role="tab" aria-selected={filter === 'all'} className={`af-filter-tab ${filter === 'all' ? 'is-active' : ''}`} onClick={() => setFilter('all')}>All</button>
          <button type="button" role="tab" aria-selected={filter === 'drafts'} className={`af-filter-tab ${filter === 'drafts' ? 'is-active' : ''}`} onClick={() => setFilter('drafts')}>Specifications ({data.draft_pagination.total})</button>
          <button type="button" role="tab" aria-selected={filter === 'builds'} className={`af-filter-tab ${filter === 'builds' ? 'is-active' : ''}`} onClick={() => setFilter('builds')}>Builds ({data.build_pagination.total})</button>
          <button type="button" role="tab" aria-selected={filter === 'jobs'} className={`af-filter-tab ${filter === 'jobs' ? 'is-active' : ''}`} onClick={() => setFilter('jobs')}>Recent jobs ({data.jobs.length})</button>
        </div>
      </div>

      <div className="af-history-cards">
        {(filter === 'all' || filter === 'drafts') && (
          <Card>
            <div className="af-card-head"><h2>Specifications</h2><span className="af-card-meta">Page {data.draft_pagination.number} of {data.draft_pagination.pages}</span></div>
            {data.drafts.length ? data.drafts.map(d => (
              <article className="af-history-row" key={d.id}>
                <div>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                    <strong>{d.name}</strong>
                    <span className={`status-badge ${badgeClass(d.status)}`}>{d.status}</span>
                    <span className="meta-pill">{d.theme}</span>
                  </div>
                  <small className="text-muted tabular">Created: {date(d.created)} · Updated: {date(d.updated)}</small>
                </div>
                {d.url && <div className="af-history-actions"><a href={d.url}>Review</a></div>}
              </article>
            )) : <div className="empty-state"><h3>No specifications yet</h3><p>Describe your workflow in the workbench to generate a reviewable AppSpec.</p><a className="btn btn-primary" style={{ width: 'auto' }} href={data.home}>Prepare your first application</a></div>}
            <Pagination page={data.draft_pagination} label="Specification" />
          </Card>
        )}

        {(filter === 'all' || filter === 'builds') && (
          <Card>
            <div className="af-card-head"><h2>Builds</h2><span className="af-card-meta">Page {data.build_pagination.number} of {data.build_pagination.pages}</span></div>
            {data.builds.length ? data.builds.map(b => (
              <article className="af-history-row" key={b.id}>
                <div>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                    <strong>{b.name}</strong>
                    <span className={`status-badge ${badgeClass(b.status)}`}>{b.status}</span>
                    <span className="meta-pill">{b.theme}</span>
                  </div>
                  <small className="text-muted tabular">Created: {date(b.created)}{b.legacy && ' · Legacy generation'}</small>
                </div>
                <div className="af-history-actions">
                  <a href={b.url}>View result</a>
                  {b.zip && <a href={b.zip}>Source ZIP</a>}
                  {b.pdf && <a href={b.pdf}>Setup PDF</a>}
                </div>
              </article>
            )) : <p className="text-muted">No builds yet. Review a prepared specification to build your application.</p>}
            <Pagination page={data.build_pagination} label="Build" />
          </Card>
        )}

        {(filter === 'all' || filter === 'jobs') && (
          <Card>
            <div className="af-card-head"><h2>Background work</h2><span className="af-card-meta">{data.jobs.length} active/recent</span></div>
            {data.jobs.length ? data.jobs.map(j => (
              <article className="af-history-row" key={j.id}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                  <strong>{j.operation}</strong>
                  <span className={`status-badge ${badgeClass(j.status)}`}>{j.status}</span>
                </div>
                <div className="af-history-actions">
                  <a href={j.url}>View work status</a>
                  {j.result_url && <a href={j.result_url}>View result</a>}
                </div>
              </article>
            )) : <p className="text-muted">No background work yet.</p>}
          </Card>
        )}
      </div>
    </Mount>
  )
}

export function BuildResult({ data, fallback }: { data: ResultData; fallback: HTMLElement }) {
  return (
    <Mount fallback={fallback}>
      <div className="context-band">
        <div>
          <div className="context-breadcrumb"><a href={data.history}>History</a> / Builds / {data.name}</div>
          <div className="context-title-row">
            <h1>{data.name}</h1>
            <span className="meta-pill">{data.theme}</span>
            <span className={`status-badge ${badgeClass(data.state || data.status)}`}>{data.status}</span>
          </div>
        </div>
        <div className="context-actions">
          {data.deployment_help && <a className="btn-sm-outline" href={data.deployment_help}>Deployment help</a>}
          {data.zip && <a className="btn-sm-accent" href={data.zip}>Download Source (.zip)</a>}
        </div>
      </div>

      <Card>
        <div className="af-card-head"><h2>Build Artifacts &amp; Telemetry</h2><span className="af-card-meta">Anuvadak Project Package</span></div>
        <div className="meta-strip">
          <div className="meta-item"><span className="meta-label">Created</span><strong className="meta-val">{date(data.created)}</strong></div>
          {data.source && <div className="meta-item"><span className="meta-label">Source</span><strong className="meta-val">{data.source}</strong></div>}
          {data.latency != null && <div className="meta-item"><span className="meta-label">Preparation time</span><strong className="meta-val">{data.latency}s</strong></div>}
          <div className="meta-item"><span className="meta-label">Specification</span><strong className="meta-val">{data.legacy ? 'Legacy generation' : `Revision ${data.revision}`}</strong></div>
          {data.state === 'completed' && !data.legacy && (
            <div className="meta-item"><span className="meta-label">Provider tokens</span><strong className="meta-val">{data.token_accounting === 'unknown' || data.tokens == null ? 'Unknown' : `${data.tokens}${data.token_accounting === 'partial' ? ' or more' : ''}`}</strong></div>
          )}
        </div>
        {data.zip && data.pdf ? (
          <>
            <div className="af-result-actions">
              <a href={data.zip}>Download Source Project (.zip)</a>
              <a href={data.pdf}>Hosting Guide (.pdf)</a>
              {data.windows && <a href={data.windows}>Windows Application (.zip)</a>}
            </div>
            {data.windows ? (
              <p className="text-muted">Extract the entire ZIP and keep the executable with its complete folder, including <code>_internal</code>.</p>
            ) : (
              <p role={data.windows_state === 'failed' ? 'alert' : 'status'} className="text-muted">
                {data.windows_state === 'queued' || data.windows_state === 'building' ? 'Windows packaging is ' + data.windows_state + '. Refresh this page to check progress.' : data.windows_state === 'failed' ? 'The Windows build failed. Ask the operator to check the Windows build environment, then save a new revision and build again.' : data.windows_state === 'expired' ? 'The Windows package has expired or is no longer available. Save a new revision and build again.' : 'Windows packaging was unavailable for this build. Your source ZIP and PDF remain available.'}
              </p>
            )}
          </>
        ) : (
          <p role={data.state === 'failed' ? 'alert' : 'status'}>No completed artifacts are available for this attempt.</p>
        )}
      </Card>
      <p className="af-info-action"><a href={data.history}>Back to History</a></p>
    </Mount>
  )
}
