import { useEffect, useRef, useState, type FormEvent } from 'react'
import { Alert, Button, Card, ModalDialog, Table } from './components'

type Requirement = { id: string; category: string; status: string; status_label: string; excerpt?: string; reference?: Record<string, unknown>; explanation: string; evidence: string; security_sensitive: boolean; can_decide: boolean }
type Column = { name: string; logical_type: string; required: boolean | null; nullable: boolean; primary: boolean; unique: boolean; target?: string; generated: boolean; note?: string }
type DiagramTable = { name: string; label: string; kind: string; x: number; y: number; height: number; lines: { text: string; y: number }[]; columns: Column[]; system_managed: boolean; unique_together: string[][]; exactly_one: string[][]; computed: string[] }
type Relationship = { number: number; source: string; target: string; field: string; path: string; label_x: number; label_y: number; source_to_target: string; target_to_source: string; generated: boolean }
type Design = { width: number; height: number; dense: boolean; tables: DiagramTable[]; relationships: Relationship[]; warnings: string[] }
type Field = { name: string; type: string; required: boolean; unique: boolean; to?: string; options?: string[] }
type Entity = { name: string; fields: Field[]; permissions: Record<string, string>; rules: unknown[]; ownership: unknown; workflow: unknown; calculations: unknown[]; unique_together: unknown[]; exactly_one: unknown[] }
type Spec = { app_name: string; theme: string; roles: string[]; entities: Entity[]; reports: unknown[] }
export type ReviewData = { state: string; state_label: string; revision: number; prompt: string; locale: string; interpreted_prompt: string; interpretation_confirmed: boolean; spec: Spec | null; editor: string; saved_editor: string | null; errors: string[]; design: Design | null; requirements: Requirement[]; requirement_groups: { status: string; label: string; next_step: string; rows: Requirement[] }[]; can_edit: boolean; can_build: boolean; needs_repreparation: boolean; preview_url: string; comparison_url: string; review_url: string; build_url: string; home: string; history: string; login: string }

function decisionOptions(row: Requirement, spec: Spec): [string, string][] {
  const options: [string, string][] = []
  switch (row.category) {
    case 'own_records': options.push(['creator', 'Created by the signed-in user; superusers bypass ownership']); break
    case 'approval': options.push(['allow_superusers', 'Allow the standard superuser exception']); break
    case 'self_approval_clarify': options.push(['self_allowed', 'Allow self-approval subject to normal access'], ['self_forbidden', 'Do not allow self-approval (unsupported)']); break
    case 'delete_ambiguous': options.push(['delete_records', 'Delete records'], ['remove_entity', 'Remove the entity']); break
    case 'field_or_entity': options.push(['field', 'A field'], ['related_entity', 'A related entity']); break
    case 'nonnegative':
    case 'date_order': spec.entities.forEach(e => options.push([`entity:${e.name}`, `Field on ${e.name}`])); break
  }
  if (!row.security_sensitive) options.push(['superseded', 'I intentionally remove this requirement from the design'])
  return options
}

function Diagram({ design, revision }: { design: Design | null; revision: number }) {
  const [filter, setFilter] = useState(design?.dense ? design.tables[0]?.name || '' : '')
  if (!design) {
    return (
      <section>
        <h2>Database design · saved revision {revision}</h2>
        <p role="alert">The saved specification cannot be projected. Correct and save the JSON before building.</p>
      </section>
    )
  }
  const visible = (r: Relationship) => !filter || r.source === filter || r.target === filter
  return (
    <section className="database-design">
      <div className="af-card-head">
        <h2>Relational Schema Canvas · saved revision {revision}</h2>
        <select id="react-design-filter" value={filter} onChange={e => setFilter(e.target.value)} aria-label="Show relationships involving">
          <option value="">All tables</option>
          {design.tables.map(t => <option key={t.name} value={t.name}>{t.name}</option>)}
        </select>
      </div>
      <div className="design-scroll" role="region" aria-label="Scrollable entity relationship diagram" tabIndex={0}>
        <svg className="design-diagram" width={design.width} height={design.height} viewBox={`0 0 ${design.width} ${design.height}`} role="img" aria-label="Tables and numbered relationships">
          <defs>
            <marker id="react-design-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto">
              <path className="design-arrowhead" d="M 0 0 L 10 5 L 0 10 z" />
            </marker>
          </defs>
          {design.relationships.filter(visible).map(r => <path key={`edge-${r.number}`} className="design-edge" d={r.path} markerEnd="url(#react-design-arrow)" />)}
          {design.tables.map(t => (
            <g key={t.name}>
              <rect className="design-node" x={t.x} y={t.y} width="320" height={t.height} rx="8" />
              <title>{t.kind}</title>
              <text className="design-node-title" x={t.x + 12} y={t.y + 22}>{t.label}</text>
              <text className="design-node-kind" x={t.x + 12} y={t.y + 39}>{t.name}</text>
              {t.lines.map((line, i) => <text key={i} className="design-node-field" x={t.x + 12} y={line.y}>{line.text}</text>)}
            </g>
          ))}
          {design.relationships.filter(visible).map(r => (
            <text key={`label-${r.number}`} className="design-edge-label" x={r.label_x} y={r.label_y} textAnchor="middle">R{r.number} {r.source_to_target} / {r.target_to_source}</text>
          ))}
        </svg>
      </div>
      <h3>Relationships</h3>
      <ul className="design-relationships">
        {design.relationships.length
          ? design.relationships.map(r => <li key={r.number}>R{r.number}: {r.source}.{r.field} → {r.target} ({r.source_to_target} / {r.target_to_source}){r.generated ? ' · Generated relationship' : ''}</li>)
          : <li>No foreign-key relationships.</li>}
      </ul>
      {design.tables.map(t => (
        <section className="design-table-section" key={t.name}>
          <h4>{t.name} <small>— {t.kind}</small></h4>
          {t.system_managed && <p>System-managed: ordinary generated screens and admin do not write these records.</p>}
          <div className="design-table-scroll">
            <table>
              <thead><tr><th>Column</th><th>Logical type</th><th>Spec required</th><th>Nullable</th><th>Constraints and notes</th></tr></thead>
              <tbody>
                {t.columns.map(c => (
                  <tr key={c.name}>
                    <th scope="row">{c.name}</th>
                    <td>{c.logical_type}</td>
                    <td>{c.required == null ? 'Generated' : c.required ? 'Yes' : 'No'}</td>
                    <td>{c.nullable ? 'Yes' : 'No'}</td>
                    <td>{c.primary ? 'Primary key. ' : c.unique ? 'Unique. ' : ''}{c.target && `FK → ${c.target}. `}{c.generated && 'Generated. '}{c.note}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      ))}
      {design.warnings.length > 0 && <><h3>Advisory design notes</h3><ul>{design.warnings.map(w => <li key={w}>{w}</li>)}</ul></>}
    </section>
  )
}

export function DraftReview({ data, fallback, csrf }: { data: ReviewData; fallback: HTMLElement; csrf: string }) {
  const [editor, setEditor] = useState(data.editor)
  const dirty = editor !== (data.saved_editor ?? data.editor)
  const canBuild = data.can_build && !dirty
  const [tab, setTab] = useState<'overview' | 'schema' | 'json'>(data.saved_editor != null ? 'json' : 'overview')
  const [confirmOpen, setConfirmOpen] = useState(false)
  const [building, setBuilding] = useState(false)
  const [error, setError] = useState('')
  const [login, setLogin] = useState(false)
  const busy = useRef(false)
  useEffect(() => { fallback.hidden = true; return () => { fallback.hidden = false } }, [fallback])

  const blockers = data.requirements.filter(r => ['ambiguous', 'missing', 'unsupported'].includes(r.status))
  const padRev = String(data.revision).padStart(2, '0')

  async function executeBuild() {
    if (busy.current || !canBuild) return
    setConfirmOpen(false)
    busy.current = true; setBuilding(true); setError('')
    let safeError = 'Could not queue this build. Please try again.'
    try {
      const response = await fetch(data.build_url, {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrf },
        body: JSON.stringify({ revision: data.revision }),
      })
      if (response.status === 401 || response.status === 403 || response.redirected) {
        setLogin(true)
        safeError = 'Your session or security token has expired. Log in or reload, then try again.'
        throw new Error('Authentication required')
      }
      const result = await response.json()
      if (!response.ok || !result.success) {
        if (typeof result.error === 'string') safeError = result.error
        throw new Error('Request failed')
      }
      if (typeof result.job_url !== 'string' || !/^\/jobs\/[1-9]\d*\/$/.test(result.job_url)) throw new Error('Could not queue this build.')
      window.location.assign(result.job_url)
      return
    } catch {
      setError(safeError); setBuilding(false); busy.current = false
    }
  }

  function handleBuildSubmit(e: FormEvent) {
    e.preventDefault()
    if (!canBuild || busy.current) return
    setConfirmOpen(true)
  }

  return (
    <div className="af-review-shell">
      <div className="context-band">
        <div>
          <div className="context-breadcrumb"><a href={data.history}>History</a> / Drafts / {data.spec?.app_name || 'Specification'}</div>
          <div className="context-title-row">
            <h1>{data.spec?.app_name || 'Review specification'}</h1>
            <span className="meta-pill">rev {padRev}{data.spec ? ` · ${data.spec.entities.length} entities · ${data.spec.roles.length} roles · ${data.spec.theme}` : ''}</span>
            <span className={`status-badge ${data.state}`}>{data.state_label}</span>
          </div>
        </div>
        <div className="context-actions">
          {data.comparison_url && <a className="btn-sm-outline" href={data.comparison_url}>Compare</a>}
          {data.preview_url && <a className="btn-sm-outline" href={data.preview_url}>Preview theme</a>}
          <form onSubmit={handleBuildSubmit}>
            <Button type="submit" disabled={!canBuild || building}>{building ? 'Queuing build…' : 'Build application'}</Button>
          </form>
        </div>
      </div>

      {dirty && <p role="status">Unsaved changes. Save and validate the specification before building.</p>}
      {data.errors.length > 0 && <Alert><ul>{data.errors.map((e, i) => <li key={i}>{e}</li>)}</ul></Alert>}
      {error && <Alert>{error}{login && <> <a href={data.login}>Log in</a></>}</Alert>}
      {!data.can_build && (
        <div className="af-review-blocker" role="status">
          <strong>Build unavailable</strong>
          <p>{data.locale !== 'en' && !data.interpretation_confirmed ? 'Review and confirm the interpreted requirements before building.' : blockers.length ? `${blockers.length} requirement${blockers.length === 1 ? ' needs' : 's need'} attention before building.` : data.state === 'built' ? 'This revision has already been built. Save an edited revision to build again.' : 'A saved, valid design and an eligible draft state are required.'}</p>
        </div>
      )}

      <div className="af-tabs" role="tablist" aria-label="Specification review sections">
        <button type="button" role="tab" aria-selected={tab === 'overview'} className={`af-tab ${tab === 'overview' ? 'is-active' : ''}`} onClick={() => setTab('overview')}>Overview &amp; Requirements</button>
        <button type="button" role="tab" aria-selected={tab === 'schema'} className={`af-tab ${tab === 'schema' ? 'is-active' : ''}`} onClick={() => setTab('schema')}>ER Diagram &amp; Tables</button>
        <button type="button" role="tab" aria-selected={tab === 'json'} className={`af-tab ${tab === 'json' ? 'is-active' : ''}`} onClick={() => setTab('json')}>Spec JSON</button>
      </div>

      {tab === 'overview' && (
        <div className="af-review-grid">
          <div className="af-history-cards">
            <Card>
              <div className="af-card-head"><h2>Original Request</h2><span className="af-card-meta">locale: {data.locale}</span></div>
              <p lang={data.locale}>{data.prompt}</p>
              {data.needs_repreparation && <p role="status">This draft predates stored access requirements and cannot be safely built. <a href={data.home}>Prepare a new draft</a>.</p>}
              {data.locale !== 'en' && (
                <section className="af-interpretation">
                  <h3>Interpreted requirements</h3>
                  <blockquote>{data.interpreted_prompt}</blockquote>
                  {data.interpretation_confirmed ? <p>Interpretation confirmed.</p> : data.can_edit && data.interpreted_prompt && (
                    <form method="post" action={data.review_url}>
                      <input type="hidden" name="csrfmiddlewaretoken" value={csrf} />
                      <input type="hidden" name="revision" value={data.revision} />
                      <input type="hidden" name="action" value="confirm_interpretation" />
                      <label><input type="checkbox" name="confirmed" value="yes" required /> I reviewed the interpretation against my original request.</label>
                      <Button type="submit" secondary>Confirm interpretation</Button>
                    </form>
                  )}
                </section>
              )}
            </Card>
            <Card>
              <div className="af-card-head"><h2>Requirement Resolution</h2><span className="af-card-meta">revision {data.revision}</span></div>
              {data.spec && data.requirement_groups.map(group => (
                <section key={group.status} style={{ marginBottom: 16 }}>
                  <h3>{group.label} ({group.rows.length})</h3>
                  <p className="text-muted" style={{ marginBottom: 10 }}>{group.next_step}</p>
                  <div style={{ display: 'grid', gap: 10 }}>
                    {group.rows.map(row => (
                      <article key={row.id} className={`requirement-item af-requirement-${row.status}`}>
                        <span className="status-badge">{row.status_label}</span>
                        {row.excerpt && <blockquote>{row.excerpt}</blockquote>}
                        <p>{row.explanation}</p>
                        <p><strong>Evidence:</strong> {row.evidence}</p>
                        {data.can_edit && row.can_decide && (
                          <form method="post" action={data.review_url} className="requirement-decision">
                            <input type="hidden" name="csrfmiddlewaretoken" value={csrf} />
                            <input type="hidden" name="revision" value={data.revision} />
                            <input type="hidden" name="action" value="resolve_requirement" />
                            <input type="hidden" name="requirement_id" value={row.id} />
                            <select id={`react-decision-${row.id}`} name="decision" required defaultValue="">
                              <option value="">Choose an explicit decision</option>
                              {decisionOptions(row, data.spec!).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
                            </select>
                            <Button secondary type="submit">Save decision</Button>
                          </form>
                        )}
                      </article>
                    ))}
                  </div>
                </section>
              ))}
            </Card>
          </div>
          <aside className="af-history-cards">
            {data.spec && (
              <Card>
                <div className="af-card-head"><h2>Permissions Matrix</h2><span className="af-card-meta">Server-enforced</span></div>
                <Table>
                  <thead><tr><th>Entity</th>{data.spec.roles.map(r => <th key={r}>{r}</th>)}</tr></thead>
                  <tbody>
                    {data.spec.entities.map(e => (
                      <tr key={e.name}>
                        <td><strong>{e.name}</strong></td>
                        {data.spec!.roles.map(r => <td key={r}><code>{e.permissions[r] || '—'}</code></td>)}
                      </tr>
                    ))}
                  </tbody>
                </Table>
              </Card>
            )}
            <Card>
              <div className="af-card-head"><h2>Build Status</h2><span className="af-card-meta">rev {padRev}</span></div>
              <p className="text-muted">Builds compile your saved revision into a Django 6.1 project ZIP and Hosting PDF.</p>
              {data.state === 'failed' && <p role="alert" className="text-danger">The previous build failed. You can retry the saved revision.</p>}
              <div style={{ marginTop: 14 }}>
                <Button type="button" disabled={!canBuild || building} onClick={() => setConfirmOpen(true)}>{building ? 'Queuing build…' : 'Build saved specification'}</Button>
              </div>
            </Card>
          </aside>
        </div>
      )}

      {tab === 'schema' && (
        <Card>
          <Diagram design={data.design} revision={data.revision} />
        </Card>
      )}

      {tab === 'json' && (
        <Card>
          <div className="af-card-head"><h2>Edit Saved Specification</h2><span className="af-card-meta">revision {data.revision}</span></div>
          <p className="text-muted">Saving recalculates coverage for the new revision. Earlier runtime evidence does not carry forward automatically.</p>
          <form method="post" action={data.review_url}>
            <input type="hidden" name="csrfmiddlewaretoken" value={csrf} />
            <input type="hidden" name="revision" value={data.revision} />
            <label htmlFor="react-spec-json" className="visually-hidden">Specification JSON editor</label>
            <textarea id="react-spec-json" className="form-textarea" name="spec_json" rows={22} spellCheck={false} value={editor} onChange={e => setEditor(e.target.value)} disabled={!data.can_edit} />
            <Button type="submit" disabled={!data.can_edit}>Save and validate JSON</Button>
          </form>
        </Card>
      )}

      <ModalDialog
        open={confirmOpen}
        title="Build saved specification?"
        description={`This queues a Django project build for ${data.spec?.app_name || 'this specification'} (revision ${padRev}).`}
        confirmLabel="Confirm build"
        onConfirm={() => void executeBuild()}
        onCancel={() => setConfirmOpen(false)}
      />
    </div>
  )
}
