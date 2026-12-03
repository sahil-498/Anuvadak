import { useEffect, useRef, useState } from 'react'
import { motion, useReducedMotion } from 'framer-motion'

type Props = {content: HTMLElement}
export function ReviewScreen({content}: Props) {
 const slot=useRef<HTMLDivElement>(null)
 const [details,setDetails]=useState(false)
 const reduce=useReducedMotion()
 const blockers=Array.from(content.querySelectorAll<HTMLElement>('[data-requirement-status]')).filter(node=>['ambiguous','missing','unsupported'].includes(node.dataset.requirementStatus || ''))
 const canBuild=content.dataset.canBuild === 'true'
 const state=content.dataset.draftState || ''
 useEffect(() => {const parent=content.parentNode; const next=content.nextSibling; slot.current?.appendChild(content); return () => { if(parent) parent.insertBefore(content,next) }},[content])
 const reason=blockers.length ? `${blockers.length} requirement${blockers.length === 1 ? ' needs' : 's need'} attention before building.` : state === 'built' ? 'This revision has already been built. Save an edited revision to build again.' : state === 'building' ? 'This draft is currently being built.' : 'A saved, valid database design and an eligible draft state are required before building.'
 return <div className="af-review-shell">
  {content.dataset.screen === 'draft_review' && !canBuild && <div className="af-review-blocker" role="status"><strong>Build unavailable</strong><p>{reason}</p>{blockers.length > 0 && <a href="#requirements-heading">Review highlighted requirements ↓</a>}<button type="button" aria-expanded={details} aria-controls="af-blocker-help" onClick={()=>setDetails(!details)}>Why is this blocked? {details ? '−' : '+'}</button>{details && <motion.p id="af-blocker-help" initial={reduce ? false : {opacity:0}} animate={{opacity:1}} transition={{duration:reduce ? 0 : .15}}>Clarify or explicitly supersede unresolved requirements, then save a valid specification. The server checks eligibility again when you request a build.</motion.p>}</div>}
  <div ref={slot}/>
 </div>
}
