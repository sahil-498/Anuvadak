import { useEffect, useState } from 'react'

/** Decorative shape for an asynchronously populated status row. */
export function StatusSkeleton() {
 return <span className="af-skeleton-status" aria-hidden="true"><span className="af-skeleton-dot af-skeleton-shimmer"/><span className="af-skeleton-lines"><span className="af-skeleton-line af-skeleton-label af-skeleton-shimmer"/><span className="af-skeleton-line af-skeleton-value af-skeleton-shimmer"/></span></span>
}
export function InitialStatusLoading({section}: {section: HTMLElement}) {
 const [pending,setPending] = useState(section.dataset.initialPending !== 'false')
 useEffect(() => {
  const sync=()=>setPending(section.dataset.initialPending !== 'false')
  const observer=new MutationObserver(sync)
  observer.observe(section,{attributes:true,attributeFilter:['data-initial-pending']})
  sync()
  return ()=>observer.disconnect()
 },[section])
 useEffect(() => { section.setAttribute('aria-busy',pending ? 'true' : 'false'); section.classList.toggle('af-status-loading',pending); return ()=>{section.removeAttribute('aria-busy');section.classList.remove('af-status-loading')} },[section,pending])
 return pending ? <StatusSkeleton/> : null
}
