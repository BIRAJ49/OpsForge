import { Check } from 'lucide-react'
import { Link } from 'react-router-dom'
import { Brand } from '../../components/layout/AppNav'
import { ButtonLink } from '../../components/ui/Button'
import './landing.css'

// The files OpsForge writes for a React + FastAPI + PostgreSQL repository.
const generatedFiles = [
  ['Dockerfile', 'Image'],
  ['.dockerignore', 'Image'],
  ['docker-compose.yml', 'Local stack'],
  ['.github/workflows/ci-cd.yml', 'Pipeline'],
  ['k8s/namespace.yaml', 'Manifest'],
  ['k8s/backend-deployment.yaml', 'Manifest'],
  ['k8s/backend-service.yaml', 'Manifest'],
  ['k8s/frontend-deployment.yaml', 'Manifest'],
  ['k8s/postgres-statefulset.yaml', 'Manifest'],
  ['k8s/ingress.yaml', 'Manifest'],
  ['k8s/hpa.yaml', 'Manifest'],
  ['helm/Chart.yaml', 'Chart'],
  ['argocd/application.yaml', 'GitOps'],
  ['terraform/main.tf', 'Terraform'],
]

const steps = [
  {
    title: 'Analyze the repository',
    text: 'Upload a ZIP or import from GitHub. OpsForge detects frameworks, ports, services and databases, then lists the deployment files the project is missing.',
    output: 'Stack report',
  },
  {
    title: 'Generate the files',
    text: 'A Dockerfile, CI workflow, Kubernetes manifests, Helm chart, Argo CD application and Terraform, written for the stack it found. Preview everything before you keep it.',
    output: 'Dockerfile, k8s/, helm/, argocd/',
  },
  {
    title: 'Push to GitHub',
    text: 'Commit the files to a branch of your repository. The workflow builds the image and publishes it to GitHub Container Registry.',
    output: 'GitHub, GHCR',
  },
  {
    title: 'Deploy through Git',
    text: 'Argo CD syncs the manifests into your cluster. Every rollout is a commit, so history lives in one place and a rollback is a revert.',
    output: 'Argo CD',
  },
  {
    title: 'Operate what you shipped',
    text: 'Follow pods, logs and metrics, work incidents to resolution, scan with Trivy, and restart, scale or roll back from the same workspace.',
    output: 'Prometheus, Trivy',
  },
]

const operations = [
  ['Kubernetes', 'Pods, services, ingress, config maps, autoscalers and events for each namespace.'],
  ['Monitoring', 'Request rate, latency, error rate and restarts, read from Prometheus.'],
  ['Logs', 'Container logs filtered by namespace, pod and level.'],
  ['Incidents', 'Alerts grouped into incidents, with an optional AI summary of the likely cause.'],
  ['Healing actions', 'Restart, scale, roll back or collect logs, each request recorded for audit.'],
  ['Security', 'Trivy findings for images, misconfigurations, exposed secrets and policy.'],
]

function FilePath({ path }) {
  const slash = path.lastIndexOf('/')
  return (
    <code className="ledger-path">
      {slash >= 0 && <span className="ledger-dir">{path.slice(0, slash + 1)}</span>}
      {path.slice(slash + 1)}
    </code>
  )
}

function GeneratedLedger() {
  return (
    <figure className="ledger" aria-labelledby="ledger-caption">
      <figcaption id="ledger-caption" className="ledger-head">
        <span>Generated for <strong>example-api</strong></span>
        <span className="ledger-stack">React, FastAPI, PostgreSQL</span>
      </figcaption>
      <ol className="ledger-files">
        {generatedFiles.map(([path, kind], index) => (
          <li key={path} style={{ '--i': index }}>
            <FilePath path={path} />
            <span className="ledger-kind">{kind}</span>
          </li>
        ))}
      </ol>
      <p className="ledger-foot">
        <span className="ledger-writing" aria-hidden="true">Writing files…</span>
        <span className="ledger-done"><Check size={15} strokeWidth={2.4} aria-hidden="true" />{generatedFiles.length} files, ready to push</span>
      </p>
    </figure>
  )
}

export default function LandingPage({ user }) {
  const dashboardPath = user?.role === 'ADMIN' ? '/admin/dashboard' : '/dashboard'

  return (
    <div className="landing">
      <section className="landing-hero surface-navy" aria-labelledby="landing-title">
        <div className="landing-container landing-hero-grid">
          <div className="landing-hero-copy">
            <h1 id="landing-title">Turn a repository into a running Kubernetes deployment.</h1>
            <p className="landing-lede">
              OpsForge reads your code, writes the Dockerfile, CI workflow, manifests and Argo CD application, pushes them to GitHub, and follows the rollout.
            </p>
            <div className="landing-actions">
              <ButtonLink to={user ? dashboardPath : '/signup'} size="lg">{user ? 'Open dashboard' : 'Get started'}</ButtonLink>
              <ButtonLink to="/generate" size="lg" variant="secondary">{user ? 'Generate a project' : 'Try it without an account'}</ButtonLink>
            </div>
          </div>
          <GeneratedLedger />
        </div>
      </section>

      <section id="how-it-works" className="landing-section" aria-labelledby="how-title">
        <div className="landing-container">
          <header className="landing-section-head">
            <h2 id="how-title">How a repository becomes a deployment</h2>
            <p>Each step hands its output to the next. Stop wherever you like: download the files, push them yourself, or let OpsForge follow the rollout.</p>
          </header>
          <ol className="landing-steps">
            {steps.map(({ title, text, output }) => (
              <li key={title}>
                <h3>{title}</h3>
                <p>{text}</p>
                <p className="landing-step-output"><span className="sr-only">Output: </span>{output}</p>
              </li>
            ))}
          </ol>
        </div>
      </section>

      <section id="operate" className="landing-section landing-operate" aria-labelledby="operate-title">
        <div className="landing-container landing-operate-grid">
          <header className="landing-section-head">
            <h2 id="operate-title">After it ships</h2>
            <p>The workspace keeps working once the deployment is live, so the people who shipped it can run it.</p>
            <ButtonLink to={user ? '/app/kubernetes' : '/login'} variant="secondary" className="mt-6">{user ? 'Open Kubernetes' : 'Log in to your workspace'}</ButtonLink>
          </header>
          <dl className="landing-operations">
            {operations.map(([term, description]) => (
              <div key={term}>
                <dt>{term}</dt>
                <dd>{description}</dd>
              </div>
            ))}
          </dl>
        </div>
      </section>

      <section className="landing-cta surface-navy" aria-labelledby="cta-title">
        <div className="landing-container landing-cta-inner">
          <h2 id="cta-title">{user ? 'Pick up where you left off.' : 'Start with the repository you already have.'}</h2>
          <div className="landing-actions">
            <ButtonLink to={user ? dashboardPath : '/signup'} size="lg">{user ? 'Open dashboard' : 'Create an account'}</ButtonLink>
            {!user && <Link to="/login" className="landing-text-link">Log in</Link>}
          </div>
        </div>
      </section>

      <footer className="landing-footer surface-navy">
        <div className="landing-container">
          <Brand />
          <nav aria-label="Footer navigation">
            <a href="#how-it-works">How it works</a>
            <a href="#operate">Operate</a>
            <Link to="/generate">Generator</Link>
            <Link to={user ? dashboardPath : '/login'}>{user ? 'Dashboard' : 'Log in'}</Link>
          </nav>
        </div>
      </footer>
    </div>
  )
}
