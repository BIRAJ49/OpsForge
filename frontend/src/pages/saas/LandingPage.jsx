import { useEffect, useState } from 'react'
import { AnimatePresence, motion } from 'framer-motion'
import { Activity, Box, Boxes, Braces, Check, CircleDot, Cloud, FileCode2, GitBranch, GitFork, Radio, ScanLine, ShieldCheck, Terminal, Wrench } from 'lucide-react'
import { Link } from 'react-router-dom'
import Lenis from 'lenis'
import 'lenis/dist/lenis.css'
import '@fontsource-variable/inter'
import '@fontsource-variable/space-grotesk'
import { Brand } from '../../components/layout/AppNav'
import { ButtonLink } from '../../components/ui/Button'
import './landing.css'

const delivery = [
  { icon: GitFork, title: 'Source', service: 'GitHub', state: 'Commit detected' },
  { icon: Box, title: 'Build', service: 'GitHub Actions', state: 'Image published' },
  { icon: ShieldCheck, title: 'Scan', service: 'Trivy', state: 'Checks passed' },
  { icon: Boxes, title: 'Deploy', service: 'Argo CD', state: 'Sync complete' },
]

const capabilities = [
  { icon: ScanLine, title: 'Understand your codebase', text: 'Upload a project or import a GitHub repository. Review the detected stack, ports, services, missing DevOps files, and recommended next steps.', layout: 'analysis', detail: [['Frontend', 'React'], ['Backend', 'FastAPI'], ['Database', 'PostgreSQL']] },
  { icon: FileCode2, title: 'Generate deployment files', text: 'Start with a description or a template. Preview Dockerfiles, CI/CD workflows, Kubernetes manifests, Helm charts, and Terraform configurations.', layout: 'generate', detail: ['Dockerfile', 'deploy/helm/', '.github/workflows/'] },
  { icon: GitBranch, title: 'Ship with GitOps', text: 'Push files to GitHub, build and publish images to GHCR, and follow Argo CD sync and deployment history.', layout: 'ship' },
  { icon: Activity, title: 'See what’s running', text: 'Inspect pods, services, ingress, configuration and secret metadata, autoscalers, and events. Follow request rates, latency, errors, restarts, service health, and logs.', layout: 'observe' },
  { icon: Wrench, title: 'Investigate and recover', text: 'Review Trivy vulnerabilities, misconfigurations, secret and policy findings. Analyze incidents with optional AI assistance and request restarts, scaling, rollbacks, log collection, or resolution.', layout: 'recover' },
]

const workflow = [
  { icon: Braces, title: 'Describe the project', text: 'Enter requirements or pick a template for Docker, Kubernetes, CI/CD, Terraform, AWS, monitoring, or self-healing.', file: 'project brief', lines: ['stack: React + FastAPI', 'target: Kubernetes', 'database: PostgreSQL'] },
  { icon: Cloud, title: 'Pick a difficulty', text: 'Choose beginner, intermediate, or advanced to tailor the project plan and implementation steps.', file: 'generation settings', lines: ['template: kubernetes', 'difficulty: intermediate', 'environment: staging'] },
  { icon: FileCode2, title: 'Review the output', text: 'Inspect generated architecture notes, implementation steps, README content, and starter files.', file: 'generated files', lines: ['Dockerfile', 'deploy/helm/Chart.yaml', '.github/workflows/build.yml'] },
  { icon: Box, title: 'Export your project', text: 'Download the project as a ZIP archive or export the plan as a PDF.', file: 'export options', lines: ['Source bundle  .zip', 'Project guide  .pdf'] },
]

function DeliveryPreview() {
  return (
    <div className="delivery-preview">
      <div className="delivery-orbit" aria-hidden="true" />
      <div className="delivery-window">
        <div className="delivery-chrome">
          <div className="delivery-window-dots" aria-hidden="true"><i /><i /><i /></div>
          <span><Terminal size={13} aria-hidden="true" /> Delivery pipeline</span>
          <span className="delivery-demo">Example</span>
        </div>
        <div className="delivery-body">
          <div className="delivery-heading">
            <span className="delivery-repo-icon"><Boxes size={22} aria-hidden="true" /></span>
            <div><strong>example-api</strong><span><GitBranch size={12} aria-hidden="true" /> main</span></div>
            <span className="delivery-status"><Check size={13} aria-hidden="true" /> Synced</span>
          </div>
          <div className="delivery-stages">
            {delivery.map(({ icon: Icon, title, service, state }) => (
              <div className="delivery-stage" key={title}>
                <div><Icon size={19} aria-hidden="true" /><Check size={13} aria-label="Complete" /></div>
                <strong>{title}</strong>
                <span title={state}>{service}</span>
              </div>
            ))}
          </div>
          <div className="delivery-terminal">
            <p><span className="delivery-terminal-mark" aria-hidden="true">›</span> github-actions <span>image published to GHCR</span></p>
            <p><span className="delivery-terminal-mark" aria-hidden="true">›</span> argocd <span>application synced</span></p>
          </div>
        </div>
        <div className="delivery-window-footer"><Radio size={13} aria-hidden="true" /> GitOps deployment <span>staging</span></div>
      </div>
    </div>
  )
}

function WorkflowPreview() {
  const [activeIndex, setActiveIndex] = useState(0)
  const active = workflow[activeIndex]

  return (
    <div className="workflow-demo">
      <div className="workflow-options" role="group" aria-label="Generator steps">
        {workflow.map(({ icon: Icon, title, text }, index) => (
          <button key={title} type="button" onClick={() => setActiveIndex(index)} aria-pressed={activeIndex === index}>
            {activeIndex === index && <motion.span className="workflow-selection" layoutId="workflow-step" transition={{ type: 'spring', stiffness: 420, damping: 38 }} />}
            <Icon size={21} aria-hidden="true" />
            <span><strong>{title}</strong><small>{text}</small></span>
          </button>
        ))}
      </div>
      <div className="workflow-output" aria-live="polite">
        <div className="workflow-output-header"><Terminal size={16} aria-hidden="true" /><span>{active.file}</span><span>Example</span></div>
        <AnimatePresence mode="wait" initial={false}>
          <motion.div key={active.file} initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: -5 }} transition={{ duration: 0.16 }} className="workflow-output-body">
            {active.lines.map((line) => <p key={line}><span aria-hidden="true">›</span>{line}</p>)}
          </motion.div>
        </AnimatePresence>
      </div>
    </div>
  )
}

export default function LandingPage({ user }) {
  const dashboardPath = user?.role === 'ADMIN' ? '/admin/dashboard' : '/dashboard'
  const startPath = user ? dashboardPath : '/login'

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

  return (
    <div className="landing">
      <section className="landing-hero">
        <div className="landing-container landing-hero-grid">
          <motion.div className="landing-hero-copy" initial={{ opacity: 0.76, y: 14 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.48 }}>
            <p className="landing-kicker"><CircleDot size={14} aria-hidden="true" /> The DevOps workspace</p>
            <h1>From code to <em>Kubernetes.</em></h1>
            <p className="landing-hero-description">Analyze your app, generate deployment files, and operate your Kubernetes workloads in one workspace.</p>
            <div className="landing-actions">
              <ButtonLink to={startPath} size="lg">{user ? 'Open dashboard' : 'Get started'}</ButtonLink>
              <ButtonLink to="/generate" size="lg" variant="secondary">{user ? 'Generate project' : 'Generate as guest'}</ButtonLink>
            </div>
          </motion.div>
          <motion.div className="min-w-0" initial={{ opacity: 0.72, y: 18 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.56, delay: 0.08 }}>
            <DeliveryPreview />
          </motion.div>
        </div>
      </section>

      <div className="landing-integrations">
        <div className="landing-container">
          {[[GitFork, 'GitHub'], [Box, 'Docker'], [Boxes, 'Kubernetes'], [GitBranch, 'Argo CD'], [Activity, 'Prometheus'], [ShieldCheck, 'Trivy']].map(([Icon, name]) => (
            <span key={name}><Icon size={22} strokeWidth={1.65} aria-hidden="true" />{name}</span>
          ))}
        </div>
      </div>

      <section id="capabilities" className="landing-container landing-section">
        <div className="landing-section-heading">
          <p className="landing-kicker">Platform</p>
          <h2>Build, ship, and operate.</h2>
          <p>Go from a codebase or a project idea to deployment and day-to-day operations.</p>
        </div>
        <div className="capability-grid">
          {capabilities.map(({ icon: Icon, title, text, layout, detail }) => (
            <motion.article key={layout} className={`capability-card capability-card--${layout}`} initial={{ opacity: 0, y: 12 }} whileInView={{ opacity: 1, y: 0 }} viewport={{ once: true, amount: 0.2 }} transition={{ duration: 0.34 }}>
              <span className="capability-icon"><Icon size={23} strokeWidth={1.8} aria-hidden="true" /></span>
              <h3>{title}</h3>
              <p>{text}</p>
              {layout === 'analysis' && <dl className="capability-details">{detail.map(([key, value]) => <div key={key}><dt>{key}</dt><dd>{value}</dd></div>)}</dl>}
              {layout === 'generate' && <ul className="capability-file-list">{detail.map((file) => <li key={file}><FileCode2 size={15} aria-hidden="true" />{file}</li>)}</ul>}
            </motion.article>
          ))}
        </div>
      </section>

      <section id="workflow" className="landing-workflow">
        <div className="landing-container landing-section">
          <div className="landing-section-heading">
            <p className="landing-kicker">Project generator</p>
            <h2>Go from requirements<br className="hidden sm:block" /> to starter files.</h2>
          </div>
          <WorkflowPreview />
          <ButtonLink to="/generate" variant="secondary" className="mt-7">Open the generator</ButtonLink>
        </div>
      </section>

      <section className="landing-container landing-cta">
        <div>
          <h2>{user ? 'Open your workspace.' : 'Start your DevOps project.'}</h2>
          <p>Generate a plan, import a repository, or pick up where you left off.</p>
        </div>
        <div className="landing-actions">
          <ButtonLink to={user ? dashboardPath : '/signup'} size="lg">{user ? 'Open dashboard' : 'Create an account'}</ButtonLink>
          {!user && <Link to="/login" className="landing-text-link">Log in</Link>}
        </div>
      </section>

      <footer className="landing-footer">
        <div className="landing-container">
          <Brand landing />
          <nav aria-label="Footer navigation"><a href="#capabilities">Platform</a><a href="#workflow">Workflow</a><Link to="/generate">Generator</Link></nav>
        </div>
      </footer>
    </div>
  )
}
