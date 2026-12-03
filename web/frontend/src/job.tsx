import { useEffect, useRef, useState } from 'react'
import { gsap } from 'gsap'
import { startBlueprint } from './blueprint'

export function JobVisual({section}: {section: HTMLElement}) {
 const read=()=>({state:section.dataset.jobState || '', operation:section.dataset.operation || '', connection:section.dataset.connection || '', pending:section.dataset.initialPending !== 'false'})
 const [job,setJob]=useState(read)
 const [reduced,setReduced]=useState(()=>window.matchMedia('(prefers-reduced-motion: reduce)').matches)
 const art=useRef<HTMLDivElement>(null)
 useEffect(()=>{const observer=new MutationObserver(()=>setJob(read()));observer.observe(section,{attributes:true,attributeFilter:['data-job-state','data-operation','data-connection','data-initial-pending']});setJob(read());return ()=>observer.disconnect()},[section])
 useEffect(()=>{const media=window.matchMedia('(prefers-reduced-motion: reduce)');const update=()=>setReduced(media.matches);media.addEventListener('change',update);return ()=>media.removeEventListener('change',update)},[])
 const running=job.state === 'running' && job.operation === 'build' && job.connection === 'connected' && !job.pending
 useEffect(()=>{if(!running || reduced || !art.current) return; const ctx=gsap.context(()=>{},art.current); let stop=()=>{}; ctx.add(()=>{stop=startBlueprint(gsap,art.current!)}); return ()=>{stop();ctx.revert()}},[running,reduced])
 if(job.pending || job.connection !== 'connected' || (job.state !== 'queued' && !running && !(job.state === 'running' && job.operation === 'prepare'))) return null
 return <div className="af-job-visual" ref={art} aria-hidden="true">{running ? <svg viewBox="0 0 300 140" className="af-blueprint" focusable="false"><rect x="20" y="20" width="78" height="37" rx="5"/><rect x="202" y="20" width="78" height="37" rx="5"/><rect x="111" y="90" width="78" height="34" rx="5"/><path d="M98 39 H150 V90 M202 39 H150"/><path className="af-blueprint-glow" d="M98 39 H150 V90 M202 39 H150"/><path className="af-blueprint-scan" d="M15 10 H285"/></svg> : <div className="af-job-wait"><span/><span/><span/></div>}</div>
}
