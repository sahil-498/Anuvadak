import { useEffect, useState, type ReactNode } from "react"

const mount = document.getElementById("marketing-root")!
const logo = mount.dataset.logo || ""
const workbench = mount.dataset.workbench || "/workbench/"
const login = mount.dataset.login || "/accounts/login/"
const product = mount.dataset.product || "/product/"
const help = mount.dataset.help || "/help/"
const about = mount.dataset.about || "/about/"
const privacy = mount.dataset.privacy || "/privacy/"
const terms = mount.dataset.terms || "/terms/"
const landing = mount.dataset.landing || "/"

type IconName = "arrow" | "check" | "data" | "download" | "edit" | "file" | "lock" | "menu" | "report" | "terminal" | "workflow" | "x"

function Icon({ name, size = 20 }: { name: IconName; size?: number }) {
  const paths: Record<IconName, ReactNode> = {
    arrow: (
      <>
        <path d="M5 12h14" />
        <path d="m14 7 5 5-5 5" />
      </>
    ),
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
    menu: (
      <>
        <path d="M4 7h16M4 12h16M4 17h16" />
      </>
    ),
    report: (
      <>
        <path d="M5 20V10M12 20V4M19 20v-7" />
      </>
    ),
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
    <svg
      className="icon"
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.75"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      {paths[name]}
    </svg>
  )
}

function Button({
  children,
  secondary = false,
  onClick,
  href,
}: {
  children: ReactNode
  secondary?: boolean
  onClick?: () => void
  href?: string
}) {
  const className = `button ${
    secondary ? "button-secondary" : "button-primary"
  }`
  if (href)
    return (
      <a className={className} href={href}>
        {children}
      </a>
    )
  return (
    <button className={className} onClick={onClick}>
      {children}
    </button>
  )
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
  const navigate = (path: string, hash?: string) => {
    setOpen(false)
    go(path, hash)
  }
  return (
    <header className="site-header">
      <div className="nav-shell">
        <button
          className="brand"
          onClick={() => navigate("/")}
          aria-label="Anuvadak home"
        >
          <img src={logo} alt="Anuvadak" />
        </button>
        <nav
          className={`nav-links ${open ? "is-open" : ""}`}
          aria-label="Main navigation"
        >
          <button onClick={() => navigate(product)}>Product</button>
          <button onClick={() => navigate(product, "#how-it-works")}>
            How it works
          </button>
          <button onClick={() => navigate("/", "#terminal-sql")}>
            Terminal.SQL
          </button>
          <button
            className="login-link"
            onClick={() => navigate(login)}
          >
            Log in
          </button>
          <Button onClick={() => navigate(workbench)}>
            Open workbench
          </Button>
        </nav>
        <button
          className="menu-button"
          onClick={() => setOpen(!open)}
          aria-expanded={open}
          aria-label={open ? "Close navigation" : "Open navigation"}
        >
          <Icon name={open ? "x" : "menu"} size={22} />
        </button>
      </div>
    </header>
  )
}

function Eyebrow({
  children,
  dark = false,
}: {
  children: ReactNode
  dark?: boolean
}) {
  return (
    <div className={`eyebrow ${dark ? "eyebrow-dark" : ""}`}>
      <span />
      {children}
    </div>
  )
}

function SectionHeading({
  eyebrow,
  title,
  copy,
  centered = false,
}: {
  eyebrow: string
  title: ReactNode
  copy?: ReactNode
  centered?: boolean
}) {
  return (
    <div className={`section-heading ${centered ? "centered" : ""}`}>
      <Eyebrow>{eyebrow}</Eyebrow>
      <h2>{title}</h2>
      {copy && <p>{copy}</p>}
    </div>
  )
}

function ProductPreview() {
  return (
    <div
      className="product-preview"
      aria-label="Product preview of a library application specification"
    >
      <div className="preview-bar">
        <span className="preview-title">
          <span className="status-dot" /> New application
        </span>
        <span className="preview-step">Revision 01</span>
      </div>
      <div className="preview-grid">
        <div className="request-pane">
          <span className="pane-label">Your requirements</span>
          <p>
            “A library app with books, members and loans. Librarians manage
            records; members have read access.”
          </p>
          <div className="theme-choice">
            <span>Theme</span>
            <strong>
              <i /> Cobalt light
            </strong>
          </div>
        </div>
        <div className="spec-pane">
          <div className="spec-head">
            <span className="pane-label">Specification summary</span>
            <span className="review-badge">
              <Icon name="check" size={14} /> Ready to review
            </span>
          </div>
          <div className="schema-canvas">
            <div className="entity entity-books">
              <b>Books</b>
              <span>title · author · ISBN</span>
            </div>
            <div className="relation-line line-a" />
            <div className="entity entity-loans">
              <b>Loans</b>
              <span>book · member · due date</span>
            </div>
            <div className="relation-line line-b" />
            <div className="entity entity-members">
              <b>Members</b>
              <span>name · contact · status</span>
            </div>
          </div>
          <div className="review-row">
            <div>
              <span className="step-number">2</span>
              <p>
                <b>Review before build</b>
                <small>Confirm entities, access and relationships.</small>
              </p>
            </div>
            <button onClick={() => window.location.assign(workbench)}>
              Review specification <Icon name="arrow" size={16} />
            </button>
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
        <div className="hero-glow" />
        <div className="container hero-copy">
          <Eyebrow>From requirement to reviewable application</Eyebrow>
          <h1>
            Describe your workflow.
            <br />
            <span>Build your management app.</span>
          </h1>
          <p>
            Turn natural-language requirements into a reviewable database design
            and a generated Django application.
          </p>
          <div className="hero-actions">
            <Button
              onClick={() => go(workbench)}
            >
              Open workbench <Icon name="arrow" size={17} />
            </Button>
            <Button secondary onClick={() => go(product, "#how-it-works")}>
              See how it works
            </Button>
          </div>
        </div>
        <div className="container preview-wrap">
          <ProductPreview />
        </div>
      </section>

      <section className="workflow-section" id="how-it-works">
        <div className="container">
          <SectionHeading
            eyebrow="A deliberate workflow"
            title={
              <>
                From plain language to
                <br />a project you can inspect.
              </>
            }
            copy="Each stage stays visible. You decide when the approved revision is ready to build."
          />
          <div className="workflow-track">
            {[
              [
                "01",
                "Describe",
                "Write the requirements and choose a visual theme.",
              ],
              [
                "02",
                "Review",
                "Inspect the specification and relational design.",
              ],
              ["03", "Build", "Explicitly build the revision you approved."],
              [
                "04",
                "Download",
                "Receive source and practical setup guidance.",
              ],
            ].map(([n, title, copy], index) => (
              <div className="workflow-step" key={n}>
                <div className="step-top">
                  <span>{n}</span>
                  {index < 3 && <i />}
                </div>
                <h3>{title}</h3>
                <p>{copy}</p>
              </div>
            ))}
          </div>
        </div>
      </section>

      <section className="capabilities">
        <div className="container">
          <SectionHeading
            centered
            eyebrow="Built around real operations"
            title="Structure for the work behind the screen."
            copy="Anuvadak turns supported requirements into connected models, permissions and workflows—not a generic collection of pages."
          />
          <div className="feature feature-data">
            <div className="feature-copy">
              <div className="feature-icon">
                <Icon name="data" />
              </div>
              <h3>Connected data, not isolated forms.</h3>
              <p>
                Model the relationships that make an operational system useful:
                products, suppliers, receipts, orders, payments and the records
                between them.
              </p>
              <button className="text-link" onClick={() => go(product)}>
                Explore the specification <Icon name="arrow" size={16} />
              </button>
            </div>
            <div
              className="relationship-visual"
              aria-label="Connected data relationship diagram"
            >
              <div className="relation-pill rp-1">
                <span>Supplier</span>
                <small>supplies</small>
              </div>
              <div className="relation-pill rp-2 primary">
                <span>Purchase receipt</span>
                <small>adds stock</small>
              </div>
              <div className="relation-pill rp-3">
                <span>Warehouse</span>
                <small>holds inventory</small>
              </div>
              <svg viewBox="0 0 600 270" preserveAspectRatio="none">
                <path d="M145 86 C230 86, 215 145, 300 145 S380 210, 460 210" />
                <path d="M300 145 C385 145, 380 72, 470 72" />
              </svg>
            </div>
          </div>
          <div className="feature-split">
            <div className="role-panel">
              <div className="feature-icon">
                <Icon name="lock" />
              </div>
              <h3>Roles that shape the workflow.</h3>
              <p>
                Define who can see, add, confirm or manage records.
                Authentication and application roles become part of the reviewed
                specification.
              </p>
              <div className="permission-table">
                <div>
                  <b>Role</b>
                  <b>View</b>
                  <b>Manage</b>
                </div>
                <div>
                  <span>
                    <i className="avatar av-blue">A</i>Administrator
                  </span>
                  <Icon name="check" size={16} />
                  <Icon name="check" size={16} />
                </div>
                <div>
                  <span>
                    <i className="avatar av-slate">W</i>Warehouse
                  </span>
                  <Icon name="check" size={16} />
                  <Icon name="check" size={16} />
                </div>
                <div>
                  <span>
                    <i className="avatar av-pale">V</i>Viewer
                  </span>
                  <Icon name="check" size={16} />
                  <i>—</i>
                </div>
              </div>
            </div>
            <div className="report-panel">
              <div className="feature-icon">
                <Icon name="report" />
              </div>
              <h3>Calculations with context.</h3>
              <p>
                Supported applications can calculate balances, validate
                transactions and report on the records they manage.
              </p>
              <div className="mini-report">
                <div>
                  <span>Outstanding balance</span>
                  <strong>Derived</strong>
                </div>
                <div className="bars">
                  <i />
                  <i />
                  <i />
                  <i />
                  <i />
                  <i />
                </div>
                <small>Sales minus confirmed payments</small>
              </div>
            </div>
          </div>
          <div className="review-feature">
            <div className="review-feature-art">
              <span className="revision-tag">Revision 03</span>
              <div className="document-stack back" />
              <div className="document-stack front">
                <span />
                <span />
                <span />
                <div>
                  <Icon name="check" size={16} /> Relationships reviewed
                </div>
                <div>
                  <Icon name="check" size={16} /> Roles confirmed
                </div>
              </div>
            </div>
            <div className="feature-copy">
              <div className="feature-icon">
                <Icon name="edit" />
              </div>
              <h3>Review is a feature, not a footnote.</h3>
              <p>
                The proposed specification and database structure stay separate
                from the build. Refine the plan, inspect the revision, then
                start generation explicitly.
              </p>
              <button
                className="text-link"
                onClick={() => go(product, "#how-it-works")}
              >
                See the full process <Icon name="arrow" size={16} />
              </button>
            </div>
          </div>
        </div>
      </section>

      <section className="terminal-section" id="terminal-sql">
        <div className="container terminal-layout">
          <div className="terminal-copy">
            <Eyebrow dark>Terminal.SQL</Eyebrow>
            <h2>
              Ask the database.
              <br />
              Keep control of changes.
            </h2>
            <p>
              Use natural language for permission-controlled database queries.
              Read results clearly, and confirm modifying queries before they
              run.
            </p>
            <ul>
              <li>
                <Icon name="check" size={17} /> Natural-language query requests
              </li>
              <li>
                <Icon name="check" size={17} /> Permission-aware access
              </li>
              <li>
                <Icon name="check" size={17} /> Confirmation for data-changing
                queries
              </li>
            </ul>
          </div>
          <div className="terminal-window">
            <div className="terminal-bar">
              <span>
                <i />
                <i />
                <i />
              </span>
              <b>Terminal.SQL</b>
              <small>Read-only preview</small>
            </div>
            <div className="terminal-body">
              <span className="terminal-prompt">Ask your database</span>
              <p>
                Show overdue library loans with the member name and due date.
              </p>
              <div className="query-chip">
                <Icon name="terminal" size={16} />
                <span>SELECT query prepared</span>
                <b>Review</b>
              </div>
              <div className="result-head">
                <span>Member</span>
                <span>Book</span>
                <span>Due date</span>
              </div>
              <div className="result-row">
                <span>Leena Shah</span>
                <span>Designing Data</span>
                <span>12 Feb</span>
              </div>
              <div className="result-row">
                <span>Ravi Kumar</span>
                <span>Small Systems</span>
                <span>15 Feb</span>
              </div>
            </div>
          </div>
        </div>
      </section>

      <FinalCta />
    </main>
  )
}

const stages = [
  {
    n: "01",
    icon: "edit" as IconName,
    title: "You describe the system",
    copy: "Explain the records, people, permissions and outcomes your workflow needs. Choose a theme that fits the application.",
    detail: [
      "Requirements in natural language",
      "Theme preference",
      "Roles and business rules",
    ],
  },
  {
    n: "02",
    icon: "file" as IconName,
    title: "A specification takes shape",
    copy: "Anuvadak organizes supported requirements into an editable application plan before any project is built.",
    detail: [
      "Entities and fields",
      "Views, forms and navigation",
      "Validation and workflow rules",
    ],
  },
  {
    n: "03",
    icon: "data" as IconName,
    title: "You review the data design",
    copy: "Inspect how tables relate, where transactions change state, and which roles can perform each action.",
    detail: ["Relational structure", "Role permissions", "Revision history"],
  },
  {
    n: "04",
    icon: "workflow" as IconName,
    title: "Templates generate the app",
    copy: "When you explicitly approve and build a revision, templates turn the specification into a Django project.",
    detail: [
      "Django application code",
      "Database-backed workflows",
      "Selected visual theme",
    ],
  },
]

function Product({ go }: { go: (path: string, hash?: string) => void }) {
  return (
    <main className="product-page">
      <section className="product-hero">
        <div className="container product-hero-grid">
          <div>
            <Eyebrow>Product & process</Eyebrow>
            <h1>
              A specification you can see.
              <br />
              <span>A build you choose to start.</span>
            </h1>
            <p>
              Move from operational requirements to a connected database design
              and generated application without hiding the decisions in between.
            </p>
            <div className="hero-actions">
              <Button href="#how-it-works">
                How it works <Icon name="arrow" size={17} />
              </Button>
              <Button secondary onClick={() => go("/", "#terminal-sql")}>
                Explore Terminal.SQL
              </Button>
            </div>
          </div>
          <div
            className="spec-orbit"
            aria-label="Application specification overview"
          >
            <div className="orbit-ring ring-one" />
            <div className="orbit-ring ring-two" />
            <div className="orbit-center">
              <Icon name="file" size={28} />
              <b>
                Approved
                <br />
                specification
              </b>
              <span>Revision 03</span>
            </div>
            <div className="orbit-node on-1">
              <Icon name="lock" size={16} />
              <span>Roles</span>
            </div>
            <div className="orbit-node on-2">
              <Icon name="data" size={16} />
              <span>12 entities</span>
            </div>
            <div className="orbit-node on-3">
              <Icon name="workflow" size={16} />
              <span>Workflows</span>
            </div>
            <div className="orbit-node on-4">
              <Icon name="report" size={16} />
              <span>Reports</span>
            </div>
          </div>
        </div>
      </section>

      <section className="process-section" id="how-it-works">
        <div className="container">
          <SectionHeading
            eyebrow="How it works"
            title="Four visible stages. One approved revision."
            copy="The specification is the bridge between what you ask for and what the templates build."
          />
          <div className="process-list">
            {stages.map((stage) => (
              <article className="process-row" key={stage.n}>
                <span className="process-number">{stage.n}</span>
                <div className="process-icon">
                  <Icon name={stage.icon} />
                </div>
                <div className="process-copy">
                  <h3>{stage.title}</h3>
                  <p>{stage.copy}</p>
                </div>
                <ul>
                  {stage.detail.map((item) => (
                    <li key={item}>
                      <Icon name="check" size={15} />
                      {item}
                    </li>
                  ))}
                </ul>
              </article>
            ))}
          </div>
        </div>
      </section>

      <section className="business-example">
        <div className="container">
          <SectionHeading
            centered
            eyebrow="Connected business example"
            title="One operation. Changes that flow through."
            copy="A Business Operations Manager can connect purchasing, warehouse inventory, sales and payments across twelve related entities."
          />
          <div className="flow-diagram">
            <div className="flow-card">
              <span className="flow-index">01</span>
              <Icon name="download" />
              <h3>Purchase receipt</h3>
              <p>
                A confirmed receipt increases stock at the selected warehouse.
              </p>
            </div>
            <span className="flow-arrow">
              <Icon name="arrow" />
            </span>
            <div className="flow-card active">
              <span className="flow-index">02</span>
              <Icon name="data" />
              <h3>Warehouse stock</h3>
              <p>
                Inventory reflects received and consumed quantities by product.
              </p>
            </div>
            <span className="flow-arrow">
              <Icon name="arrow" />
            </span>
            <div className="flow-card">
              <span className="flow-index">03</span>
              <Icon name="workflow" />
              <h3>Confirmed sale</h3>
              <p>
                Confirmation consumes available stock through a controlled
                transaction.
              </p>
            </div>
            <span className="flow-arrow">
              <Icon name="arrow" />
            </span>
            <div className="flow-card">
              <span className="flow-index">04</span>
              <Icon name="report" />
              <h3>Payment & reports</h3>
              <p>
                Payments update outstanding balance; reports summarize supported
                records.
              </p>
            </div>
          </div>
          <p className="example-note">
            <Icon name="check" size={16} /> The generator supports defined
            application patterns. Requirements are reviewed for fit rather than
            assumed to support every arbitrary request.
          </p>
        </div>
      </section>

      <section className="export-section">
        <div className="container export-grid">
          <div>
            <SectionHeading
              eyebrow="What you receive"
              title="Built for a practical handoff."
              copy="The approved specification produces a project package with source and setup guidance. Offline Windows packaging remains a separate developer process."
            />
          </div>
          <div className="export-list">
            <div className="export-item">
              <span className="export-icon">
                <Icon name="download" />
              </span>
              <div>
                <h3>Django source ZIP</h3>
                <p>
                  Application source, templates and project files for the
                  generated revision.
                </p>
              </div>
              <span className="available">Included</span>
            </div>
            <div className="export-item">
              <span className="export-icon">
                <Icon name="file" />
              </span>
              <div>
                <h3>Setup PDF</h3>
                <p>
                  Practical setup guidance to help a developer configure and run
                  the project.
                </p>
              </div>
              <span className="available">Included</span>
            </div>
            <div className="export-item muted">
              <span className="export-icon">
                <Icon name="workflow" />
              </span>
              <div>
                <h3>Windows offline package</h3>
                <p>
                  Experimental packaging handled separately by a developer.
                  Portal integration is not yet established.
                </p>
              </div>
              <span className="experimental">Experimental</span>
            </div>
          </div>
        </div>
      </section>

      <section className="faq-section">
        <div className="container faq-grid">
          <div>
            <Eyebrow>FAQ</Eyebrow>
            <h2>
              Useful answers,
              <br />
              without the fine print.
            </h2>
            <p>
              Creation-time assistance and everyday application operation are
              separate concerns.
            </p>
          </div>
          <div className="faq-list">
            {[
              [
                "Do users need to know SQL?",
                "No. Requirements and Terminal.SQL requests can be written in natural language. Database knowledge can still help during technical review.",
              ],
              [
                "Can they edit the specification?",
                "Yes. The review stage is designed for refining supported entities, fields, relationships, roles and workflows before building.",
              ],
              [
                "Can generated apps run locally?",
                "Yes. Generated Django projects can be configured to run in a local environment using the included setup guidance.",
              ],
              [
                "When is an AI provider required?",
                "An AI provider may be required for creation-time assistance and natural-language features. Ordinary operation of a generated app depends on its configured features, not the generator session.",
              ],
              [
                "What kinds of requirements are supported?",
                "Structured management applications with related records, roles, workflows, validation, transactions, calculations and reports. Every arbitrary software request is not implied to be supported.",
              ],
            ].map(([q, a], index) => (
              <details key={q} open={index === 0}>
                <summary>
                  {q}
                  <span>+</span>
                </summary>
                <p>{a}</p>
              </details>
            ))}
          </div>
        </div>
      </section>
      <FinalCta />
    </main>
  )
}

function FinalCta() {
  return (
    <section className="final-cta" id="workbench">
      <div className="container">
        <div className="cta-mark">
          <img src={logo} alt="" />
        </div>
        <Eyebrow>Begin with the operation</Eyebrow>
        <h2>Start with the workflow you need.</h2>
        <p>
          Describe the people, records and decisions. Review the structure
          before you build.
        </p>
        <Button href={workbench}>
          Open workbench <Icon name="arrow" size={17} />
        </Button>
      </div>
    </section>
  )
}

function Footer({ go }: { go: (path: string, hash?: string) => void }) {
  return (
    <footer>
      <div className="container footer-main">
        <button className="brand footer-brand" onClick={() => go("/")}>
          <img src={logo} alt="Anuvadak" />
        </button>
        <div className="footer-links">
          <button onClick={() => go(product)}>Product</button>
          <button onClick={() => go(product, "#how-it-works")}>
            How it works
          </button>
          <button onClick={() => go("/", "#terminal-sql")}>Terminal.SQL</button>
          <a href={about}>About</a>
          <a href={help}>Help</a>
          <a href={privacy}>Privacy</a>
          <a href={terms}>Terms</a>
        </div>
      </div>
      <div className="container footer-bottom">
        <span>
          Natural-language database assistance and application generation.
        </span>
        <span>ANUVADAK</span>
      </div>
    </footer>
  )
}

export default function App() {
  const { path, go } = useRoute()
  const isProduct = path.startsWith("/product")
  useEffect(() => {
    document.title = isProduct
      ? "Product — Anuvadak"
      : "Anuvadak — Build your management app"
    if (window.location.hash)
      requestAnimationFrame(() =>
        document.querySelector(window.location.hash)?.scrollIntoView(),
      )
  }, [isProduct])
  return (
    <>
      <Header go={go} />
      {isProduct ? <Product go={go} /> : <Home go={go} />}
      <Footer go={go} />
    </>
  )
}
