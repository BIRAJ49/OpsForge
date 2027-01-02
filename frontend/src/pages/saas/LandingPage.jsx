import { Fragment, useEffect, useRef, useState } from 'react'
import { Activity, Box, Boxes, Braces, Check, FileCode2, GitBranch, GitFork, LayoutTemplate, RotateCcw, ScanLine, ShieldCheck, Terminal, Wrench } from 'lucide-react'
import { Link } from 'react-router-dom'
import Lenis from 'lenis'
import 'lenis/dist/lenis.css'
import { Brand } from '../../components/layout/AppNav'
import { ButtonLink } from '../../components/ui/Button'
import { ToolLogo } from './ToolLogo'
import './landing.css'

/* The same order as in the workflow OpsForge generates. Times in milliseconds. */
const delivery = [
  { icon: GitFork, title: 'Source', service: 'GitHub', tool: 'git', result: 'new commit on main', start: 300, end: 700 },
  { icon: ShieldCheck, title: 'Scan', service: 'Trivy', tool: 'trivy', result: 'no critical findings', start: 700, end: 1500 },
  { icon: Box, title: 'Build', service: 'GitHub Actions', tool: 'actions', result: 'image pushed to GHCR', start: 1500, end: 2500 },
  { icon: Boxes, title: 'Deploy', service: 'Argo CD', tool: 'argocd', result: 'synced, all pods ready', start: 2500, end: 3300 },
]

const tools = ['GitHub', 'Docker', 'Kubernetes', 'Argo CD', 'Prometheus', 'Trivy']

const capabilities = [
  { icon: ScanLine, title: 'Understand your codebase', text: 'Import a GitHub repository or upload a ZIP. OpsForge tells you which stack, ports and services it found, and which deployment files are missing.', layout: 'analysis', detail: [['Frontend', 'React'], ['Backend', 'FastAPI'], ['Database', 'PostgreSQL']] },
  { icon: FileCode2, title: 'Generate the deployment files', text: 'Dockerfiles, CI/CD workflows, Kubernetes manifests, Helm charts and Terraform, written for your stack. You read every file before it goes anywhere.', layout: 'generate', detail: ['Dockerfile', 'k8s/deployment.yaml', '.github/workflows/ci-cd.yml'] },
  { icon: GitBranch, title: 'Ship with GitOps', text: 'Push the files to a branch of your repository. GitHub Actions publishes the image, and Argo CD in your cluster can roll it out from Git.', layout: 'ship' },
  { icon: Activity, title: 'See what’s running', text: 'Connect your cluster to see whether your app is up, how much CPU and memory it uses, and what it logs. You get an email when it goes down.', layout: 'observe' },
  { icon: Wrench, title: 'Investigate and recover', text: 'Keep incidents in one place, and ask OpsMind about a log, a file or an error. It suggests a fix, and you decide.', layout: 'recover' },
]

const brief = 'A React and FastAPI dashboard with login, PostgreSQL and Redis, deployed to Kubernetes through GitHub Actions.'

const workflow = [
  { icon: Braces, title: 'Describe the project', text: 'Name the frameworks, the data stores and where it should run.', panel: 'What are you building?', content: <p className="workflow-brief">{brief}</p> },
  { icon: LayoutTemplate, title: 'Or start from a template', text: 'Seven templates, from Docker to self-healing, each in three depths.', panel: 'Template and depth', content: <WorkflowChoices /> },
  { icon: FileCode2, title: 'Review the output', text: 'Read the architecture, the steps and every starter file.', panel: 'Generated files', content: <WorkflowFiles names={['README.md', 'backend/Dockerfile', 'frontend/Dockerfile', 'docker-compose.yml', 'k8s/backend-deployment.yaml', 'k8s/services.yaml', '.github/workflows/ci-cd.yml']} /> },
  { icon: Box, title: 'Export your project', text: 'Download the files as a ZIP, or the plan as a PDF.', panel: 'Downloads', content: <WorkflowFiles names={['kubernetes-project.zip', 'kubernetes-project.pdf']} /> },
]

function WorkflowChoices() {
  return (
    <dl className="workflow-choices">
      {[['Template', ['Docker', 'Kubernetes', 'CI/CD', 'Terraform'], 'Kubernetes'], ['Depth', ['Beginner', 'Intermediate', 'Advanced'], 'Intermediate']].map(([name, choices, chosen]) => (
        <div key={name}><dt>{name}</dt>{choices.map((choice) => <dd key={choice} data-chosen={choice === chosen || undefined}>{choice}{choice === chosen && <span className="sr-only"> (chosen)</span>}</dd>)}</div>
      ))}
    </dl>
  )
}

function WorkflowFiles({ names }) {
  return <ul className="workflow-files">{names.map((name) => <li key={name}><FileCode2 size={15} aria-hidden="true" />{name}</li>)}</ul>
}

/* True from the moment half of the element has been on screen. */
function useSeen(element) {
  const [seen, setSeen] = useState(false)
  useEffect(() => {
    const observer = new IntersectionObserver(([entry]) => {
      if (!entry.isIntersecting) return
      setSeen(true)
      observer.disconnect()
    }, { threshold: 0.5 })
    observer.observe(element.current)
    return () => observer.disconnect()
  }, [element])
  return seen
}

function DeliveryStage({ icon: Icon, title, service, start, end }) {
  return (
    <li className="delivery-stage" style={{ '--start': `${start}ms`, '--end': `${end}ms`, '--duration': `${end - start}ms` }}>
      <div><Icon size={19} aria-hidden="true" /><span className="delivery-mark"><i aria-hidden="true" /><Check size={14} aria-label="Complete" /></span></div>
      <strong>{title}</strong>
      <span>{service}</span>
    </li>
  )
}

/* One delivery from commit to cluster. It plays once when it comes into view; without
   motion it simply shows the finished state. */
function DeliveryPreview() {
  const preview = useRef(null)
  const seen = useSeen(preview)
  const [run, setRun] = useState(0)

  return (
    <div className="delivery-preview" ref={preview} data-playing={seen || undefined}>
      <div className="delivery-orbit" aria-hidden="true" />
      <div className="delivery-window">
        <div className="delivery-chrome">
          <div className="delivery-window-dots" aria-hidden="true"><i /><i /><i /></div>
          <span><Terminal size={13} aria-hidden="true" /> Delivery pipeline</span>
          <span className="delivery-demo">Example</span>
        </div>
        <Fragment key={run}>
          <div className="delivery-body">
            <div className="delivery-heading">
              <span className="delivery-repo-icon"><Boxes size={22} aria-hidden="true" /></span>
              <div><strong>example-api</strong><span><GitBranch size={12} aria-hidden="true" /> main</span></div>
              <span className="delivery-status"><span aria-hidden="true"><i /> Running</span><span><Check size={13} aria-hidden="true" /> Synced</span></span>
            </div>
            <ol className="delivery-stages">
              {delivery.map((stage) => <DeliveryStage key={stage.title} {...stage} />)}
            </ol>
            <ul className="delivery-terminal">
              {delivery.map(({ tool, result, end }) => <li key={tool} style={{ '--end': `${end}ms` }}><span>{tool}</span>{result}</li>)}
            </ul>
          </div>
          <div className="delivery-beam" aria-hidden="true" />
        </Fragment>
        <div className="delivery-window-footer">
          <span>Environment <b>staging</b></span>
          <button type="button" onClick={() => setRun(run + 1)}><RotateCcw size={13} aria-hidden="true" /> Replay</button>
        </div>
      </div>
    </div>
  )
}

function WorkflowPreview() {
  const [activeIndex, setActiveIndex] = useState(0)
  const active = workflow[activeIndex]

  return (
    <div className="workflow-demo">
      <fieldset className="workflow-options choice-group" aria-label="Generator steps">
        {workflow.map(({ icon: Icon, title, text }, index) => (
          <button key={title} type="button" onClick={() => setActiveIndex(index)} aria-pressed={activeIndex === index}>
            <Icon size={21} aria-hidden="true" />
            <span><strong>{title}</strong><small>{text}</small></span>
          </button>
        ))}
      </fieldset>
      <div className="workflow-output" aria-live="polite">
        <div className="workflow-output-header"><span>{active.panel}</span><span>Example</span></div>
        <div className="workflow-output-body" key={active.title}>{active.content}</div>
      </div>
    </div>
  )
}

function useSmoothScrolling() {
  useEffect(() => {
    const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)')
    let lenis
    function updateScrolling() {
      lenis?.destroy()
      lenis = reducedMotion.matches ? undefined : new Lenis({ autoRaf: true, anchors: true })
    }
    updateScrolling()
    reducedMotion.addEventListener('change', updateScrolling)
    return () => {
      reducedMotion.removeEventListener('change', updateScrolling)
      lenis?.destroy()
    }
  }, [])
}

/* What the page offers a visitor, and what it offers someone who is signed in. */
const visitorCopy = {
  start: ['/signup', 'Get started'],
  generate: 'Try without an account',
  closing: 'Put your next repository on Kubernetes.',
  closingText: 'Create an account to import repositories and push to GitHub. Your first three projects work without one.',
  finish: ['/signup', 'Create an account'],
}

function memberCopy(user) {
  const dashboard = [user.role === 'ADMIN' ? '/admin/dashboard' : '/dashboard', 'Open dashboard']
  return {
    start: dashboard,
    generate: 'New project',
    closing: 'Pick up where you left off.',
    closingText: 'Your projects and generated files are in your workspace.',
    finish: dashboard,
  }
}

export default function LandingPage({ user }) {
  const copy = user ? memberCopy(user) : visitorCopy
  useSmoothScrolling()

  return (
    <div className="landing">
      <section className="landing-hero">
        <div className="landing-container landing-hero-grid">
          <div className="landing-hero-copy">
            <h1>From code to <em>Kubernetes.</em></h1>
            <p className="landing-hero-description">Connect a repository. OpsForge detects the stack, writes the Dockerfile, the CI workflow and the Kubernetes manifests, and pushes them to your repository.</p>
            <div className="landing-actions">
              <ButtonLink to={copy.start[0]} size="lg">{copy.start[1]}</ButtonLink>
              <ButtonLink to="/generate" size="lg" variant="secondary">{copy.generate}</ButtonLink>
            </div>
          </div>
          <DeliveryPreview />
        </div>
      </section>

      <div className="landing-integrations">
        <ul className="landing-container" aria-label="Works with">
          {tools.map((name) => <li key={name}><ToolLogo name={name} />{name}</li>)}
        </ul>
      </div>

      <section id="capabilities" className="landing-container landing-section">
        <div className="landing-section-heading">
          <h2>One workspace,<br className="hidden sm:block" /> from commit to cluster.</h2>
          <p>Bring a repository or just an idea. You read and change every file before you use it.</p>
        </div>
        <div className="capability-grid">
          {capabilities.map(({ icon: Icon, title, text, layout, detail }) => (
            <article key={layout} className={`capability-card capability-card--${layout}`}>
              <span className="capability-icon"><Icon size={23} strokeWidth={1.8} aria-hidden="true" /></span>
              <h3>{title}</h3>
              <p>{text}</p>
              {layout === 'analysis' && <dl className="capability-details">{detail.map(([key, value]) => <div key={key}><dt>{key}</dt><dd>{value}</dd></div>)}</dl>}
              {layout === 'generate' && <ul className="capability-details">{detail.map((file) => <li key={file}><FileCode2 size={15} aria-hidden="true" />{file}</li>)}</ul>}
            </article>
          ))}
        </div>
      </section>

      <section id="workflow" className="landing-workflow">
        <div className="landing-container landing-section">
          <div className="landing-section-heading">
            <h2>Describe the app.<br className="hidden sm:block" /> Get the files.</h2>
            <p>The generator turns a few sentences into a deployment plan and starter files.</p>
          </div>
          <WorkflowPreview />
          <ButtonLink to="/generate" variant="secondary" className="mt-7">Open the generator</ButtonLink>
        </div>
      </section>

      <section className="landing-container landing-cta">
        <div>
          <h2>{copy.closing}</h2>
          <p>{copy.closingText}</p>
        </div>
        <div className="landing-actions">
          <ButtonLink to={copy.finish[0]} size="lg">{copy.finish[1]}</ButtonLink>
          {!user && <Link to="/login" className="landing-text-link">Log in</Link>}
        </div>
      </section>

      <footer className="landing-footer">
        <div className="landing-container">
          <Brand />
          <nav aria-label="Footer navigation"><a href="#capabilities">Platform</a><a href="#workflow">Workflow</a><Link to="/generate">Generator</Link></nav>
        </div>
      </footer>
    </div>
  )
}
