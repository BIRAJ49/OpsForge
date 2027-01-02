import { ButtonLink } from './ui/Button'

/** In place of the pages that need apps in the cluster of this server, when it runs none. */
export function DeployingOff() {
  return (
    <section className="ruled-panel ruled-panel-empty" aria-labelledby="deploying-off-title">
      <h1 id="deploying-off-title" className="page-section-title mb-2">This server does not run apps</h1>
      <p className="max-w-prose">Push the generated files to GitHub, then deploy them from there to your own cluster. On the Monitoring page you can connect that cluster, and see the health, metrics and logs of your app.</p>
      <div className="flex flex-wrap gap-2">
        <ButtonLink to="/app/projects">Open projects</ButtonLink>
        <ButtonLink to="/app/monitoring" variant="secondary">Open Monitoring</ButtonLink>
      </div>
    </section>
  )
}
