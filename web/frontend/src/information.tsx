import { Card } from './components'

type Page = 'about' | 'help' | 'privacy' | 'terms'
const pages: Record<Page, { title: string; intro: string; sections: { heading: string; paragraphs: string[] }[] }> = {
  about: {
    title: 'From requirements to a working starting point.',
    intro: 'Anuvadak helps turn a management application idea into a specification you can review and a Django project you can run.',
    sections: [
      { heading: 'A specification first', paragraphs: ['Describe your records, roles and intended actions. Anuvadak prepares a validated specification and a database design for your review.'] },
      { heading: 'Built from templates', paragraphs: ['After you review the saved specification and request a build, Anuvadak produces a Django source project and a setup guide. Generated applications do not make model calls as part of ordinary operation.'] },
      { heading: 'Example workflows', paragraphs: ['A library can organize books, members and loans. Inventory teams can track products and suppliers. A leave application can capture requests and supported approval transitions. Each workflow needs a review of the prepared specification.'] },
      { heading: 'Built for bounded needs', paragraphs: ['The generator supports defined management application patterns. Review the design carefully: not every natural-language requirement is automatically recognized or supported.'] },
    ],
  },
  help: {
    title: 'From idea to download.',
    intro: 'Prepare a specification, check it carefully, then build the saved revision when it is ready.',
    sections: [
      { heading: '1. Prepare', paragraphs: ['Sign in, describe your application, choose a theme and select Prepare specification. The request is queued for background work.'] },
      { heading: '2. Review', paragraphs: ['Open your saved draft from History. Review its requirements, roles, fields and database design. Edit and save the JSON when needed. Resolve or explicitly supersede highlighted requirements before building.'] },
      { heading: '3. Build', paragraphs: ['Request a build from the draft review page. A build uses the saved revision. Follow the job status and return to History if you need to find it later.'] },
      { heading: '4. Download', paragraphs: ['When the build completes, open its result to download the Django project ZIP and setup PDF. Downloads are available to the owning account.'] },
      { heading: 'If work cannot continue', paragraphs: ['A stale revision needs a reload before editing or building. If a build fails, open its job or draft from History, review the message, correct and save the specification if needed, then retry when the draft is eligible.'] },
    ],
  },
  privacy: {
    title: 'How the portal handles information.',
    intro: 'This draft describes observable application behavior. The operator must review and complete the privacy policy before relying on it.',
    sections: [
      { heading: 'Information used by the portal', paragraphs: ['The portal uses account and session information, application prompts, draft specifications, job and build records, and generated artifacts to provide its features. IP-based and account-based limits are also used.'] },
      { heading: 'Preparation and providers', paragraphs: ['Depending on routing and configuration, a preparation request may be sent to a configured Groq or Gemini provider. Some requests can be served from a cache or a matching blueprint without a provider call.'] },
      { heading: 'Access and deployment', paragraphs: ['The portal associates drafts and builds with accounts and checks ownership for access and downloads. Deployment configuration, operational access, retention and deletion practices depend on the operator.'] },
      { heading: 'Policy decisions still required', paragraphs: ['The operator must determine and document the responsible entity, contact method, retention and deletion periods, provider disclosures, user rights and request process, and deployment-specific logging and security practices.'] },
    ],
  },
  terms: {
    title: 'Using Anuvadak responsibly.',
    intro: 'This is a product-use draft, not final terms. The operator must review and complete it before publication.',
    sections: [
      { heading: 'Review before building', paragraphs: ['The generated specification and database design need human review. The portal can block a build while recognized requirements remain ambiguous, missing or unsupported.'] },
      { heading: 'Generated projects', paragraphs: ['The download contains a Django project and setup guidance. The user or operator must assess the generated project and its configuration for the intended use.'] },
      { heading: 'Demo access', paragraphs: ['Terminal.SQL operates on a separate demo database. Its available actions depend on permissions, and modifications require explicit confirmation.'] },
      { heading: 'Policy decisions still required', paragraphs: ['The operator must decide the service operator and contact method, acceptable use, intellectual-property terms, availability, liability, governing law, and how changes to terms are communicated.'] },
    ],
  },
}

export function Information({ page }: { page: Page }) {
  const info = pages[page]
  return (
    <div className="af-info">
      <div className="af-tabs" style={{ marginBottom: 16 }}>
        {(['about', 'help', 'privacy', 'terms'] as Page[]).map(p => (
          <a key={p} href={`/${p}/`} className={`af-tab ${page === p ? 'is-active' : ''}`} style={{ textTransform: 'capitalize' }}>{p}</a>
        ))}
      </div>
      <div className="af-info-intro">
        <h1>{info.title}</h1>
        <p>{info.intro}</p>
      </div>
      <Card>
        <div className="af-info-sections">
          {info.sections.map(section => (
            <section key={section.heading}>
              <h2>{section.heading}</h2>
              {section.paragraphs.map(text => <p key={text}>{text}</p>)}
            </section>
          ))}
        </div>
      </Card>
      {page === 'help' && <p className="af-info-action"><a href="/workbench/">Open Workbench</a> · <a href="/deployment-help/">Request deployment help</a></p>}
    </div>
  )
}

export function isInfoPage(value: string): value is Page {
  return ['about', 'help', 'privacy', 'terms'].includes(value)
}
