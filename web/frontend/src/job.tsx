import { useEffect, useRef, useState } from 'react'
import { startBlueprint } from './blueprint'

export function JobVisual({ section }: { section: HTMLElement }) {
  const read = () => ({ state: section.dataset.jobState || '', operation: section.dataset.operation || '', connection: section.dataset.connection || '', pending: section.dataset.initialPending !== 'false' })
  const [job, setJob] = useState(read)
  const art = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const observer = new MutationObserver(() => setJob(read()))
    observer.observe(section, { attributes: true, attributeFilter: ['data-job-state', 'data-operation', 'data-connection', 'data-initial-pending'] })
    setJob(read())
    return () => observer.disconnect()
  }, [section])
  const running = job.state === 'running' && job.operation === 'build' && job.connection === 'connected' && !job.pending
  useEffect(() => {
    if (!running || !art.current) return
    return startBlueprint(null, art.current)
  }, [running])
  if (job.pending || job.connection !== 'connected' || (job.state !== 'queued' && !running && !(job.state === 'running' && job.operation === 'prepare'))) return null
  return (
    <div className="af-job-visual" ref={art} aria-hidden="true">
      <div className="prog-track"><div className="prog-fill" style={{ width: running ? '68%' : '28%' }} /></div>
      <svg viewBox="0 0 300 100" className="af-blueprint" focusable="false">
        <rect x="20" y="14" width="76" height="32" rx="6" />
        <rect x="204" y="14" width="76" height="32" rx="6" />
        <rect x="112" y="62" width="76" height="30" rx="6" />
        <path className="af-blueprint-glow" d="M96 30 H150 V62 M204 30 H150" />
      </svg>
    </div>
  )
}
