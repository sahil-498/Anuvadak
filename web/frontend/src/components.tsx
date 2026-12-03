import { useEffect, useState, type ButtonHTMLAttributes, type InputHTMLAttributes, type ReactNode, type TableHTMLAttributes } from 'react'
import { motion, useReducedMotion } from 'framer-motion'

export function Button({ className = '', ...props }: ButtonHTMLAttributes<HTMLButtonElement>) { return <button className={`af-ui-button ${className}`} {...props} /> }
export function Input({ className = '', ...props }: InputHTMLAttributes<HTMLInputElement>) { return <input className={`af-ui-input ${className}`} {...props} /> }
export function Card({ children }: { children: ReactNode }) { return <section className="af-ui-card">{children}</section> }
export function Table({ className = '', ...props }: TableHTMLAttributes<HTMLTableElement>) { return <div className="af-ui-table-scroll"><table className={`af-ui-table ${className}`} {...props} /></div> }
export function Alert({ children }: { children: ReactNode }) { return <div className="af-ui-alert" role="alert">{children}</div> }

/** Content remains in the same native element in every rendering mode. */
export function GlassSurface({ as = 'section', className = '', children }: { as?: 'header' | 'section'; className?: string; children: ReactNode }) {
  const Element = as
  return <Element className={`af-glass-surface ${className}`}>{children}</Element>
}

type Link = { href: string; label: string; active: boolean }
type ShellProps = { home: string; logo: string; links: Link[]; user: string; allowance: string; quota: string; logout: string; csrf: string; fallback: HTMLElement }
export function Shell({ home, logo, links, user, allowance, quota, logout, csrf, fallback }: ShellProps) {
  const [expanded, setExpanded] = useState(false)
  const reduce = useReducedMotion()
  useEffect(() => { fallback.hidden = true; return () => { fallback.hidden = false } }, [fallback])
  return <GlassSurface as="header" className="af-ui-header"><div className="af-ui-header-inner">
    <a className="af-ui-brand" href={home} aria-label="Anuvadak home"><img src={logo} alt="" /><span>Anuvadak</span></a>
    <Button className="af-ui-menu" type="button" aria-expanded={expanded} aria-controls="af-ui-navigation" onClick={() => setExpanded(!expanded)}>Menu</Button>
    <nav id="af-ui-navigation" className={`af-ui-navigation ${expanded ? 'is-open' : ''}`} aria-label="Site navigation">
      {links.map(link => <a key={link.label} href={link.href} className={link.active ? 'is-active' : ''} aria-current={link.active ? 'page' : undefined}>{link.label}</a>)}
      {user && <span className="af-ui-user" title={`Signed in as ${user}`}>{user}</span>}
      {allowance && <span className="af-ui-quota">{allowance}</span>}
      {user && <form method="post" action={logout}><input type="hidden" name="csrfmiddlewaretoken" value={csrf} /><button className="af-ui-logout" type="submit">Log out</button></form>}
      {quota && <span className="af-ui-quota">{quota}</span>}
    </nav>
    <motion.span aria-hidden="true" className="af-ui-indicator" animate={{ opacity: expanded ? 1 : 0.6 }} transition={{ duration: reduce ? 0 : 0.15 }} />
  </div></GlassSurface>
}
