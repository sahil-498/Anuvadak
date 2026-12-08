import { createRoot } from 'react-dom/client'
import { Shell } from './components'
import { Home, Account } from './screens'
import { ReviewScreen } from './review'
import { History, BuildResult, type HistoryData, type ResultData } from './records'
import { DraftReview, type ReviewData } from './draft'
import { InitialStatusLoading } from './skeleton'
import { JobVisual } from './job'
import { Information, isInfoPage } from './information'
import { Terminal } from './terminal'
import { DeploymentHelp, type DeploymentHelpData } from './deployment-help'
import './portal.css'

const mount = document.getElementById('portal-react-shell')
const fallback = document.querySelector<HTMLElement>('.app-header')
if (mount && fallback) {
  const links = Array.from(fallback.querySelectorAll<HTMLAnchorElement>('nav a')).map(link => ({ href: link.getAttribute('href') || '/', label: link.textContent?.trim() || '', active: link.getAttribute('aria-current') === 'page' }))
  const brand = fallback.querySelector<HTMLAnchorElement>('.brand-logo')
  const form = fallback.querySelector<HTMLFormElement>('form')
  createRoot(mount).render(<Shell fallback={fallback} links={links} home={brand?.getAttribute('href') || '/'} logo={brand?.querySelector('img')?.getAttribute('src') || ''} user={fallback.querySelector('.nav-user-chip')?.textContent?.trim() || ''} allowance={fallback.querySelector('.nav-quota-chip')?.textContent?.trim() || ''} quota={fallback.querySelector('.rate-badge')?.textContent?.trim() || ''} logout={form?.getAttribute('action') || ''} csrf={form?.querySelector<HTMLInputElement>('[name=csrfmiddlewaretoken]')?.value || ''} />)
}
const homeMount = document.getElementById('portal-react-home')
const homeFallback = document.getElementById('portal-home-fallback')
const generator = homeFallback?.querySelector<HTMLFormElement>('#generator-form')
if (homeMount && homeFallback && generator) {
  const samples = Array.from(homeFallback.querySelectorAll<HTMLElement>('.sample-chip')).map(el => ({ title: el.textContent?.trim() || '', prompt: el.dataset.prompt || '', theme: el.dataset.theme || 'midnight', workflow: el.dataset.workflow || '' }))
  const themes = Array.from(homeFallback.querySelectorAll<HTMLElement>('.theme-card')).map(el => { const swatch = el.querySelector<HTMLElement>('.theme-preview-swatch'); return { name: el.dataset.theme || '', bg: swatch?.style.backgroundColor || '', accent: swatch?.style.borderColor || '' } }).filter(el => el.name)
  const field = (name: string) => generator.querySelector<HTMLInputElement>(`[name="${name}"]`)?.value || ''
  const history = fallback?.querySelector<HTMLAnchorElement>('a[href$="/history/"]')?.getAttribute('href') || '/history/'
  createRoot(homeMount).render(<Home fallback={homeFallback} action={generator.getAttribute('action') || '/generate/'} csrf={field('csrfmiddlewaretoken')} keyValue={field('preparation_key')} disabled={generator.querySelector<HTMLButtonElement>('#generate-btn')?.disabled || false} samples={samples} themes={themes} history={history} firstRun={homeFallback.dataset.firstRun === 'true'} />)
}
const accountMount = document.getElementById('portal-react-account')
const accountSection = document.querySelector<HTMLElement>('.auth-card')
if (accountMount && accountSection) createRoot(accountMount).render(<Account section={accountSection} />)

const reviewMount = document.getElementById('portal-react-review')
const reviewContent = document.getElementById('portal-review-content')
if (reviewMount && reviewContent) {
  const dataNode = document.getElementById('portal-screen-data')
  const data = dataNode?.textContent ? JSON.parse(dataNode.textContent) : null
  const screen = reviewContent.dataset.screen
  if (screen === 'history' && data) createRoot(reviewMount).render(<History fallback={reviewContent} data={data as HistoryData} />)
  else if (screen === 'build_detail' && data) createRoot(reviewMount).render(<BuildResult fallback={reviewContent} data={data as ResultData} />)
  else if (screen === 'draft_review' && data) { const csrf = reviewContent.querySelector<HTMLInputElement>('[name=csrfmiddlewaretoken]')?.value || ''; createRoot(reviewMount).render(<DraftReview fallback={reviewContent} data={data as ReviewData} csrf={csrf} />) }
  else createRoot(reviewMount).render(<ReviewScreen content={reviewContent} />)
}

const skeletonMount = document.getElementById('portal-status-skeleton')
const statusSection = skeletonMount?.closest<HTMLElement>('[data-status-url]')
if (skeletonMount && statusSection) createRoot(skeletonMount).render(<InitialStatusLoading section={statusSection} />)

const jobVisual = document.getElementById('portal-job-visual')
const jobSection = jobVisual?.closest<HTMLElement>('[data-status-url]')
if (jobVisual && jobSection) createRoot(jobVisual).render(<JobVisual section={jobSection} />)

const information = document.getElementById('portal-information')
const informationPage = information?.dataset.page || ''
if (information && isInfoPage(informationPage)) createRoot(information).render(<Information page={informationPage} />)

const deploymentMount = document.getElementById('deployment-help-react')
const deploymentFallback = document.getElementById('deployment-help-fallback')
const deploymentData = document.getElementById('deployment-help-data')
if (deploymentMount && deploymentFallback && deploymentData?.textContent) {
  const csrf = deploymentFallback.querySelector<HTMLInputElement>('[name=csrfmiddlewaretoken]')?.value || ''
  createRoot(deploymentMount).render(<DeploymentHelp fallback={deploymentFallback} csrf={csrf} data={JSON.parse(deploymentData.textContent) as DeploymentHelpData} />)
}
const terminalMount = document.getElementById('portal-react-terminal')
const terminalFallback = document.getElementById('portal-terminal-fallback')
const terminalForm = terminalFallback?.querySelector<HTMLFormElement>('#sql-form')
if (terminalMount && terminalFallback && terminalForm) createRoot(terminalMount).render(<Terminal fallback={terminalFallback} action={terminalForm.getAttribute('action') || '/sql/query/'} csrf={terminalForm.querySelector<HTMLInputElement>('[name=csrfmiddlewaretoken]')?.value || ''} home={fallback?.querySelector<HTMLAnchorElement>('nav a')?.getAttribute('href') || '/workbench/'} />)
