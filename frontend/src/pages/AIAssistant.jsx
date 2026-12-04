import { ShieldAlert, TerminalSquare } from 'lucide-react'
import { ButtonLink } from '../components/ui/Button'
import './ai-assistant.css'

const evidence = [
  ['Pod logs', 'ERROR pool exhausted: active=60 idle=0 waiting=142 timeout=30s'],
  ['Kubernetes events', 'Readiness probe failed 9 times for billing-api-6dcff68674-l9qts.'],
  ['Prometheus alert', 'HighPaymentFailureRate firing for service=billing-api severity=critical.'],
]

export default function AIAssistant() {
  return (
    <div className="min-w-0">
      <header className="page-intro">
        <div>
          <h1 className="page-title">AI Assistant</h1>
          <p className="page-description">Review incident evidence, possible causes, and suggested fixes.</p>
        </div>
        <ButtonLink to="/app/incidents" variant="secondary" icon={ShieldAlert}>Open Incidents</ButtonLink>
      </header>

      <article className="assistant-report" aria-labelledby="assistant-review-title">
        <header className="assistant-report-header">
          <div className="assistant-report-title">
            <div>
              <h2 id="assistant-review-title">Incident review</h2>
              <p>Sample review</p>
            </div>
            <span className="assistant-severity">Critical</span>
          </div>
          <div className="assistant-incident-summary">
            <h3>Incident details</h3>
            <p>billing-api is returning HTTP 500 for 18% of payment authorization requests after deployment v2.4.0.</p>
          </div>
        </header>

        <div className="assistant-report-body">
          <div className="assistant-findings">
            <section>
              <h3>Root cause</h3>
              <p>The v2.4.0 rollout increased synchronous database calls without increasing the connection pool or enabling backpressure. Pods remain alive but fail readiness under load.</p>
            </section>
            <section>
              <h3>Suggested fix</h3>
              <p>Rollback to v2.3.9 or increase max pool size while reducing worker concurrency. Add circuit breaking around payment authorization retries.</p>
            </section>
            <section>
              <h3>Recommended kubectl command</h3>
              <pre className="assistant-command"><code>kubectl rollout undo deployment/billing-api -n prod</code></pre>
            </section>
            <section>
              <h3>Follow-up</h3>
              <p>Add load-test checks before promotion, alert on connection pool waiters, and set HPA on queue depth plus CPU.</p>
            </section>
          </div>

          <aside className="assistant-evidence" aria-labelledby="assistant-evidence-title">
            <h3 id="assistant-evidence-title"><TerminalSquare size={17} aria-hidden="true" /> Runtime evidence</h3>
            <dl>
              {evidence.map(([title, body]) => (
                <div key={title}>
                  <dt>{title}</dt>
                  <dd><pre>{body}</pre></dd>
                </div>
              ))}
            </dl>
          </aside>
        </div>
      </article>
    </div>
  )
}
