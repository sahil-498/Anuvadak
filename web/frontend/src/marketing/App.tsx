import { useEffect, useRef, useState, type ReactNode } from "react"

const mount = document.getElementById("marketing-root")!
const logo = mount.dataset.logo || ""
const logoDark = mount.dataset.logoDark || logo
const monogram = mount.dataset.monogram || logo
const workbench = mount.dataset.workbench || "/workbench/"
const login = mount.dataset.login || "/accounts/login/"
const product = mount.dataset.product || "/product/"
const architecture = product + "#architecture"
const help = mount.dataset.help || "/help/"
const about = mount.dataset.about || "/about/"
const privacy = mount.dataset.privacy || "/privacy/"
const terms = mount.dataset.terms || "/terms/"
const landing = mount.dataset.landing || "/"

type IconName = "check" | "data" | "download" | "edit" | "file" | "lock" | "menu" | "report" | "terminal" | "workflow" | "x"

function Icon({ name, size = 18 }: { name: IconName; size?: number }) {
  const paths: Record<IconName, ReactNode> = {
    check: <path d="m5 12 4 4L19 6" />,
    data: (
      <>
        <ellipse cx="12" cy="5" rx="7" ry="3" />
        <path d="M5 5v6c0 1.7 3.1 3 7 3s7-1.3 7-3V5" />
        <path d="M5 11v6c0 1.7 3.1 3 7 3s7-1.3 7-3v-6" />
      </>
    ),
    download: (
      <>
        <path d="M12 3v12" />
        <path d="m7 10 5 5 5-5" />
        <path d="M5 21h14" />
      </>
    ),
    edit: (
      <>
        <path d="M12 20h9" />
        <path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L8 18l-4 1 1-4Z" />
      </>
    ),
    file: (
      <>
        <path d="M6 3h8l4 4v14H6z" />
        <path d="M14 3v5h5" />
        <path d="M9 13h6M9 17h6" />
      </>
    ),
    lock: (
      <>
        <rect x="5" y="10" width="14" height="11" rx="2" />
        <path d="M8 10V7a4 4 0 0 1 8 0v3" />
      </>
    ),
    menu: <path d="M4 7h16M4 12h16M4 17h16" />,
    report: <path d="M5 20V10M12 20V4M19 20v-7" />,
    terminal: (
      <>
        <path d="m4 6 5 6-5 6" />
        <path d="M12 18h8" />
      </>
    ),
    workflow: (
      <>
        <rect x="3" y="3" width="6" height="6" rx="1" />
        <rect x="15" y="15" width="6" height="6" rx="1" />
        <path d="M9 6h4a5 5 0 0 1 5 5v4M15 18h-4a5 5 0 0 1-5-5V9" />
      </>
    ),
    x: <path d="m6 6 12 12M18 6 6 18" />,
  }
  return (
    <svg className="icon" width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      {paths[name]}
    </svg>
  )
}

function Button({ children, secondary = false, onClick, href }: { children: ReactNode; secondary?: boolean; onClick?: () => void; href?: string }) {
  const className = `button ${secondary ? "button-secondary" : "button-primary"}`
  if (href) return <a className={className} href={href}>{children}</a>
  return <button className={className} onClick={onClick}>{children}</button>
}

function useRoute() {
  const [path, setPath] = useState(window.location.pathname)
  useEffect(() => {
    const update = () => setPath(window.location.pathname)
    window.addEventListener("popstate", update)
    return () => window.removeEventListener("popstate", update)
  }, [])
  const go = (next: string, hash?: string) => {
    const destination = next === workbench ? workbench : next === login ? login : next === product ? product : landing
    if (window.location.pathname === destination && hash) document.querySelector(hash)?.scrollIntoView({ behavior: "smooth" })
    else window.location.assign(destination + (hash || ""))
  }
  return { path, go }
}

function Header({ go }: { go: (path: string, hash?: string) => void }) {
  const [open, setOpen] = useState(false)
  const header = useRef<HTMLElement>(null)
  const toggle = useRef<HTMLButtonElement>(null)
  useEffect(() => {
    if (!open) return
    const dismiss = (event: PointerEvent) => {
      if (!header.current?.contains(event.target as Node)) setOpen(false)
    }
    const escape = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setOpen(false)
        toggle.current?.focus()
      }
    }
    document.addEventListener("pointerdown", dismiss)
    document.addEventListener("keydown", escape)
    return () => {
      document.removeEventListener("pointerdown", dismiss)
      document.removeEventListener("keydown", escape)
    }
  }, [open])
  const navigate = (path: string, hash?: string) => {
    setOpen(false)
    go(path, hash)
  }
  return (
    <header ref={header} className="site-header">
      <div className="nav-shell">
        <button className="brand" onClick={() => navigate("/")} aria-label="Anuvadak home">
          <img src={logo} alt="Anuvadak" width="96" height="22" />
        </button>
        <nav id="marketing-nav" className={`nav-links ${open ? "is-open" : ""}`} aria-label="Main navigation">
          <button onClick={() => navigate(product)}>Product</button>
          <a href={architecture} onClick={() => setOpen(false)}>Architecture</a>
          <a href={landing + "#themes-showcase"} onClick={() => setOpen(false)}>Themes</a>
          <a href={landing + "#terminal-sql"} onClick={() => setOpen(false)}>Terminal.SQL</a>
          <a className="mobile-login" href={login}>Sign in</a>
        </nav>
        <div className="nav-actions">
          <button className="login-link" onClick={() => navigate(login)}>Sign in</button>
          <Button onClick={() => navigate(workbench)}>Open Workbench</Button>
          <button ref={toggle} aria-controls="marketing-nav" className="menu-button" onClick={() => setOpen(!open)} aria-expanded={open} aria-label={open ? "Close navigation" : "Open navigation"}>
            <Icon name={open ? "x" : "menu"} size={20} />
          </button>
        </div>
      </div>
    </header>
  )
}

function SectionHeading({ label, title, copy, centered = false }: { label: string; title: ReactNode; copy?: ReactNode; centered?: boolean }) {
  return (
    <div className={`section-heading ${centered ? "centered" : ""}`}>
      <span className="section-pill">{label}</span>
      <h2>{title}</h2>
      {copy && <p>{copy}</p>}
    </div>
  )
}

const PREVIEW_THEMES = [
  { id: "light-clean", label: "Light Clean", dot: "#2563EB", bg: "#F6F7F9" },
  { id: "midnight", label: "Midnight", dot: "#6C8CFF", bg: "#0F1117" },
  { id: "ocean", label: "Ocean", dot: "#1FB6D4", bg: "#0B1F2E" },
  { id: "forest", label: "Forest", dot: "#4CAF6A", bg: "#101A14" },
  { id: "brutalist", label: "Brutalist", dot: "#FF5A1F", bg: "#F4F1EA" },
]

function ProductPreview() {
  const [activeTheme, setActiveTheme] = useState(PREVIEW_THEMES[0])
  return (
    <div className="product-preview" aria-label="Anuvadak Live Spec Compiler preview">
      <div className="preview-bar">
        <div className="preview-meta">
          <span className="preview-title">Anuvadak Compiler</span>
          <span className="preview-divider" aria-hidden="true">|</span>
          <span className="spec-chip">AppSpec: LibraryManager</span>
          <span className="preview-stats">4 entities &middot; 2 roles &middot; <strong className="ok">Validated</strong></span>
        </div>
        <div className="preview-themes" role="group" aria-label="Preview themes">
          {PREVIEW_THEMES.map((item) => (
            <button
              key={item.id}
              type="button"
              aria-pressed={activeTheme.id === item.id}
              className={`preview-theme-tab ${activeTheme.id === item.id ? "is-active" : ""}`}
              onClick={() => setActiveTheme(item)}
            >
              <i style={{ background: item.dot }} aria-hidden="true" />
              {item.label}
            </button>
          ))}
        </div>
      </div>

      <div className="preview-grid">
        <div className="request-pane">
          <div className="pane-head">
            <span className="pane-label">Plain-English Prompt</span>
            <span className="pane-mono">en-US &middot; strict</span>
          </div>
          <p className="prompt-quote">
            “Build a library management app with books, authors, members, and loans. Librarians manage the catalog, approve extensions, and delete records; clerks can browse inventory and log returns.”
          </p>
          <div className="extracted-group">
            <span className="pane-label">Extracted Entities</span>
            <div className="chip-list">
              <span>Book</span><span>Author</span><span>Member</span><span>Loan</span>
            </div>
          </div>
          <div className="extracted-group">
            <span className="pane-label">Access Roles</span>
            <div className="chip-list roles">
              <span>librarian (crud)</span><span>clerk (r)</span>
            </div>
          </div>
          <dl className="compiler-telemetry">
            <div><dt>Classifier match</dt><dd>library (0.91)</dd></div>
            <div><dt>Template engine</dt><dd>Jinja2 StrictUndefined</dd></div>
            <div><dt>Self-test target</dt><dd>manage.py test ready</dd></div>
          </dl>
        </div>

        <div className="spec-pane">
          <div className="pane-head">
            <span className="pane-label">Compiled Relational Schema</span>
            <span className="pane-mono">app_label: core &middot; 4 models &middot; theme: {activeTheme.id}</span>
          </div>
          <div className="schema-canvas" data-theme={activeTheme.id}>
            <svg className="schema-edges" viewBox="0 0 680 310" preserveAspectRatio="xMidYMid meet" aria-hidden="true">
              <path d="M 192 78 H 236 V 104 H 258" />
              <path d="M 380 184 V 214 H 426" />
              <path d="M 192 248 H 426" />
            </svg>
            <div className="entity entity-author">
              <div className="entity-head"><b>Author</b><span>2 fields</span></div>
              <div><span>full_name *</span><code>text</code></div>
              <div><span>country</span><code>text</code></div>
            </div>
            <div className="entity entity-book">
              <div className="entity-head"><b>Book</b><span>5 fields</span></div>
              <div><span>title *</span><code>text *</code></div>
              <div><span>isbn *</span><code>text [uniq]</code></div>
              <div><span>author *</span><code>fk(Author)</code></div>
              <div><span>copies</span><code>integer</code></div>
              <div><span>status</span><code>choice</code></div>
            </div>
            <div className="entity entity-member">
              <div className="entity-head"><b>Member</b><span>3 fields</span></div>
              <div><span>full_name *</span><code>text *</code></div>
              <div><span>email *</span><code>text [uniq]</code></div>
              <div><span>active</span><code>boolean</code></div>
            </div>
            <div className="entity entity-loan">
              <div className="entity-head"><b>Loan</b><span className="tag-accent">workflow</span></div>
              <div><span>book *</span><code>fk(Book)</code></div>
              <div><span>member *</span><code>fk(Member)</code></div>
              <div><span>due_date *</span><code>date *</code></div>
              <div><span>status</span><code>choice</code></div>
            </div>
          </div>
          <div className="review-row">
            <span className="pane-label">Output Artifacts</span>
            <div className="artifact-chips">
              <code>core/models.py</code>
              <code>core/migrations/0001_initial.py</code>
              <code className="artifact-accent">LibraryManager.zip + HOSTING.pdf</code>
            </div>
          </div>
        </div>
      </div>
    </div>
  )
}

function Home({ go }: { go: (path: string, hash?: string) => void }) {
  return (
    <main>
      <section className="hero">
        <div className="container hero-grid">
          <div className="hero-copy">
            <span className="hero-pill">Anuvadak Spec Engine &middot; Django 6.1</span>
            <h1>Describe the management system. Ship a verified Django codebase.</h1>
            <p>
              Anuvadak translates plain-English domain requirements into a validated JSON specification, then deterministically renders models, role permissions, migrations, and hosting steps with Jinja2.
            </p>
          </div>
          <div className="hero-cta-col">
            <div className="hero-actions">
              <Button secondary href="#themes-showcase">Inspect sample spec</Button>
              <Button onClick={() => go(workbench)}>Open Workbench</Button>
            </div>
            <span className="hero-subnote">Django 6.1 output &middot; Zero LLM calls in generated apps</span>
          </div>
        </div>
        <div className="container preview-wrap" id="themes-showcase">
          <ProductPreview />
        </div>
      </section>

      <section className="capabilities">
        <div className="container">
          <div className="capability-grid">
            <article className="cap-card">
              <div className="cap-icon"><Icon name="check" /></div>
              <h3>Schema-Enforced Spec Engine</h3>
              <p>LLM output is restricted strictly to JSON data validated by Pydantic. Foreign keys, choice sets, role permissions, and state workflows are audited before rendering.</p>
              <span className="cap-meta">AppSpec &middot; Blueprint + Patch &middot; Auto-repair</span>
            </article>
            <article className="cap-card">
              <div className="cap-icon"><Icon name="workflow" /></div>
              <h3>Deterministic Django Output</h3>
              <p>Every view checks permissions server-side on every request. Generated projects include clean templates, 5 verified themes, and pre-built migrations.</p>
              <span className="cap-meta">Pure HTML + CSS &middot; Zero external frameworks</span>
            </article>
            <article className="cap-card">
              <div className="cap-icon"><Icon name="terminal" /></div>
              <h3>Terminal.SQL &amp; Hosting PDF</h3>
              <p>Inspect schemas in the guarded SQL sandbox, compare spec revisions side-by-side, and download a ready-to-deploy ZIP archive with Render and Railway steps.</p>
              <span className="cap-meta">Restricted executor &middot; ZIP + PDF bundle</span>
            </article>
          </div>
        </div>
      </section>

      <section className="workflow-section" id="how-it-works">
        <div className="container">
          <SectionHeading
            label="Deliberate workflow"
            title="From plain language to a project you inspect before building."
            copy="Each stage stays visible. You review entities, roles, and relationships before triggering generation."
          />
          <div className="workflow-track">
            {[
              ["Describe", "Write domain requirements in plain English and select a visual theme."],
              ["Review", "Inspect the compiled AppSpec, ER schema diagram, and permission matrix."],
              ["Build", "Trigger deterministic Jinja2 generation and automatic initial migrations."],
              ["Deploy", "Download the verified Django ZIP archive and step-by-step hosting PDF."],
            ].map(([title, copy], idx) => (
              <div className="workflow-step" key={title}>
                <span className="step-index">0{idx + 1}</span>
                <h3>{title}</h3>
                <p>{copy}</p>
              </div>
            ))}
          </div>
        </div>
      </section>

      <section className="terminal-section" id="terminal-sql">
        <div className="container terminal-layout">
          <div className="terminal-copy">
            <span className="section-pill section-pill-dark">Terminal.SQL</span>
            <h2>Ask the database. Keep control of changes.</h2>
            <p>Use natural language for permission-controlled database queries. Read results in structured tables, and confirm modifying statements before they execute.</p>
            <ul>
              <li><Icon name="check" size={16} /> Natural-language SQL translation</li>
              <li><Icon name="check" size={16} /> Restricted read/write sandbox executor</li>
              <li><Icon name="check" size={16} /> Explicit confirmation before data changes</li>
            </ul>
          </div>
          <div className="terminal-window">
            <div className="terminal-bar">
              <b>&gt;_ Terminal.SQL</b>
              <span>core_book &middot; core_loan</span>
              <small>Read-only preview</small>
            </div>
            <div className="terminal-body">
              <div className="terminal-sql">sql&gt; SELECT title, isbn, copies FROM core_book WHERE copies &gt; 0 LIMIT 3;</div>
              <div className="result-head"><span>Title</span><span>ISBN</span><span>Copies</span></div>
              <div className="result-row"><span>Designing Data-Intensive Apps</span><span>978-1449373320</span><span>4</span></div>
              <div className="result-row"><span>Clean Architecture</span><span>978-0134494166</span><span>6</span></div>
              <div className="result-row"><span>Database Internals</span><span>978-1492040347</span><span>3</span></div>
            </div>
          </div>
        </div>
      </section>

      <FinalCta go={go} />
    </main>
  )
}

function Product({ go }: { go: (path: string, hash?: string) => void }) {
  return (
    <main className="product-page">
      <section className="product-hero" id="architecture">
        <div className="container product-hero-grid">
          <div>
            <span className="hero-pill">Product &amp; architecture</span>
            <h1>A specification you can inspect. A build you choose to start.</h1>
            <p>Move from plain-English operational requirements to a validated relational model, role matrix, and generated Django project without hidden black boxes.</p>
            <div className="hero-actions">
              <Button onClick={() => go(workbench)}>Open Workbench</Button>
              <Button secondary onClick={() => go("/", "#terminal-sql")}>Explore Terminal.SQL</Button>
            </div>
          </div>
          <div className="blueprint-summary-card" aria-label="Specification architecture overview">
            <div className="blueprint-summary-head">
              <strong>AppSpec Revision 03</strong>
              <span className="ok">Validated</span>
            </div>
            <div className="blueprint-summary-grid">
              <div><Icon name="data" size={16} /><span>15 max entities</span></div>
              <div><Icon name="lock" size={16} /><span>Per-view CRUD roles</span></div>
              <div><Icon name="workflow" size={16} /><span>Bounded workflows</span></div>
              <div><Icon name="report" size={16} /><span>Aggregate reports</span></div>
            </div>
          </div>
        </div>
      </section>

      <section className="faq-section" id="how-it-works">
        <div className="container faq-grid">
          <div>
            <span className="section-pill">FAQ</span>
            <h2>Clear engineering guarantees.</h2>
            <p>Creation-time specification assistance and runtime execution of generated apps stay strictly separate.</p>
          </div>
          <div className="faq-list">
            {[
              ["Do generated apps call any LLM?", "No. Generated Django applications make zero LLM calls at runtime and run completely standalone."],
              ["Can I review and edit the specification?", "Yes. Every specification opens in the Review screen with an ER diagram, permissions matrix, and editable JSON before building."],
              ["Are permissions enforced server-side?", "Yes. Every generated Django view enforces role CRUD permissions on each request, never relying on hidden buttons."],
              ["How are themes applied?", "Generated projects include a single CSS theme file paired with pure HTML and CSS templates—zero React or external CDNs."],
            ].map(([q, a], index) => (
              <details key={q} open={index === 0}>
                <summary>{q}<span>+</span></summary>
                <p>{a}</p>
              </details>
            ))}
          </div>
        </div>
      </section>
      <FinalCta go={go} />
    </main>
  )
}

function FinalCta({ go }: { go: (path: string, hash?: string) => void }) {
  return (
    <section className="final-cta">
      <div className="container final-cta-inner">
        <img className="cta-monogram" src={monogram} alt="" width="44" height="44" />
        <h2>Start with the workflow you need.</h2>
        <p>Describe the records, roles, and rules. Inspect the validated design before generating code.</p>
        <div className="hero-actions">
          <Button onClick={() => go(workbench)}>Open Workbench</Button>
          <Button secondary href={architecture}>Read Architecture</Button>
        </div>
      </div>
    </section>
  )
}

function Footer({ go }: { go: (path: string, hash?: string) => void }) {
  return (
    <footer className="site-footer">
      <div className="container footer-grid">
        <div className="footer-brand-col">
          <button className="brand footer-brand" onClick={() => go("/")} aria-label="Anuvadak home">
            <img src={logoDark} alt="Anuvadak" width="105" height="24" />
          </button>
          <p>Spec-driven Django application synthesis. Deterministic Jinja2 templates, strict permission enforcement, and zero LLM calls in generated code.</p>
        </div>
        <div className="footer-col">
          <h4>Platform</h4>
          <a href={workbench}>Workbench</a>
          <a href={architecture}>Architecture</a>
          <a href={landing + "#themes-showcase"}>Themes</a>
          <a href={landing + "#terminal-sql"}>Terminal.SQL</a>
        </div>
        <div className="footer-col">
          <h4>Documentation</h4>
          <a href={about}>Spec Format</a>
          <a href={help}>Help &amp; Setup</a>
        </div>
        <div className="footer-col">
          <h4>Legal</h4>
          <a href={about}>About</a>
          <a href={privacy}>Privacy</a>
          <a href={terms}>Terms</a>
        </div>
      </div>
    </footer>
  )
}

export default function App() {
  const { path, go } = useRoute()
  const isProduct = path.startsWith("/product")
  useEffect(() => {
    const target = document.getElementById(window.location.hash.slice(1))
    target?.scrollIntoView({ behavior: "instant" })
    document.title = isProduct ? "Product — Anuvadak" : "Anuvadak — Build your management app"
  }, [isProduct])
  return (
    <>
      <Header go={go} />
      {isProduct ? <Product go={go} /> : <Home go={go} />}
      <Footer go={go} />
    </>
  )
}
