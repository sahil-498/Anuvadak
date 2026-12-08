import { useEffect, useState, type ButtonHTMLAttributes, type InputHTMLAttributes, type ReactNode, type TableHTMLAttributes } from 'react'

export function Button({ className = '', secondary = false, ...props }: ButtonHTMLAttributes<HTMLButtonElement> & { secondary?: boolean }) {
  return <button className={`af-ui-button ${secondary ? 'is-secondary' : ''} ${className}`} {...props} />
}
export function Input({ className = '', ...props }: InputHTMLAttributes<HTMLInputElement>) {
  return <input className={`af-ui-input ${className}`} {...props} />
}
export function Card({ children, className = '' }: { children: ReactNode; className?: string }) {
  return <section className={`af-ui-card ${className}`}>{children}</section>
}
export function Table({ className = '', ...props }: TableHTMLAttributes<HTMLTableElement>) {
  return <div className="af-ui-table-scroll"><table className={`af-ui-table ${className}`} {...props} /></div>
}
export function Alert({ children }: { children: ReactNode }) {
  return <div className="af-ui-alert" role="alert">{children}</div>
}

export function GlassSurface({ as = 'section', className = '', children }: { as?: 'header' | 'section'; className?: string; children: ReactNode }) {
  const Element = as
  return <Element className={`af-glass-surface ${className}`}>{children}</Element>
}

export function ModalDialog({
  open,
  title,
  description,
  confirmLabel = 'Confirm',
  cancelLabel = 'Cancel',
  onConfirm,
  onCancel,
}: {
  open: boolean
  title: string
  description: string
  confirmLabel?: string
  cancelLabel?: string
  onConfirm: () => void
  onCancel: () => void
}) {
  useEffect(() => {
    if (!open) return
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') onCancel() }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [open, onCancel])

  if (!open) return null
  return (
    <div className="af-modal-backdrop" role="dialog" aria-modal="true" aria-labelledby="af-modal-title" onClick={(e) => { if (e.target === e.currentTarget) onCancel() }}>
      <div className="af-modal">
        <h2 id="af-modal-title">{title}</h2>
        <p>{description}</p>
        <div className="af-modal-actions">
          <Button type="button" secondary onClick={onCancel}>{cancelLabel}</Button>
          <Button type="button" onClick={onConfirm}>{confirmLabel}</Button>
        </div>
      </div>
    </div>
  )
}

export type ToastItem = { id: number; title: string; detail?: string; tone?: 'success' | 'warn' | 'danger' }
export function ToastRegion({ items, onDismiss }: { items: ToastItem[]; onDismiss: (id: number) => void }) {
  if (!items.length) return null
  return (
    <div className="af-toast-stack" role="region" aria-live="polite" aria-label="Notifications">
      {items.map((item) => (
        <div key={item.id} className={`af-toast ${item.tone ? `af-toast--${item.tone}` : ''}`}>
          <div>
            <strong>{item.title}</strong>
            {item.detail && <div className="text-muted">{item.detail}</div>}
          </div>
          <button type="button" className="btn-link" aria-label="Dismiss notification" onClick={() => onDismiss(item.id)}>×</button>
        </div>
      ))}
    </div>
  )
}

type Link = { href: string; label: string; active: boolean }
type ShellProps = { home: string; logo: string; links: Link[]; user: string; allowance: string; quota: string; logout: string; csrf: string; fallback: HTMLElement }
export function Shell({ home, logo, links, user, allowance, quota, logout, csrf, fallback }: ShellProps) {
  const [expanded, setExpanded] = useState(false)
  useEffect(() => { fallback.hidden = true; return () => { fallback.hidden = false } }, [fallback])
  useEffect(() => {
    if (!expanded) return
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') setExpanded(false) }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [expanded])

  const navLinks = links.filter((l) => !['Log in', 'Sign up'].includes(l.label))
  const authLinks = links.filter((l) => ['Log in', 'Sign up'].includes(l.label))

  return (
    <GlassSurface as="header" className="af-ui-header">
      <div className="af-ui-header-inner">
        <a className="af-ui-brand" href={home} aria-label="Anuvadak home">
          <img src={logo} alt="Anuvadak" width="96" height="22" />
        </a>
        <span className="af-ui-divider" aria-hidden="true" />
        <Button secondary className="af-ui-menu" type="button" aria-expanded={expanded} aria-controls="af-ui-navigation" onClick={() => setExpanded(!expanded)}>
          {expanded ? 'Close' : 'Menu'}
        </Button>
        <div className={`af-mobile-backdrop ${expanded ? 'is-open' : ''}`} onClick={() => setExpanded(false)} aria-hidden="true" />
        <nav id="af-ui-navigation" className={`af-ui-navigation ${expanded ? 'is-open' : ''}`} aria-label="Site navigation">
          {navLinks.map(link => (
            <a key={link.label} href={link.href} className={link.active ? 'is-active' : ''} aria-current={link.active ? 'page' : undefined}>
              {link.label}
            </a>
          ))}
          <div className="af-ui-nav-spacer">
            {quota && <span className="af-ui-quota">{quota}</span>}
            {allowance && <span className="af-ui-quota">{allowance}</span>}
            {user && <span className="af-ui-user" title={`Signed in as ${user}`}>{user}</span>}
            {user && (
              <form method="post" action={logout}>
                <input type="hidden" name="csrfmiddlewaretoken" value={csrf} />
                <button className="af-ui-logout" type="submit">Log out</button>
              </form>
            )}
            {!user && authLinks.map(link => (
              <a key={link.label} href={link.href}>{link.label}</a>
            ))}
          </div>
        </nav>
      </div>
    </GlassSurface>
  )
}
