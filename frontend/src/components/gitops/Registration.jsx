import { Plus } from 'lucide-react'
import { deploymentFolder } from '../../utils/gitops'
import { repositoryName } from '../../utils/format'
import { GitHubPushLink } from '../GitHubPushLink'
import { Button } from '../ui/Button'

function Panel({ title, children, action }) {
  return (
    <section className="ruled-panel ruled-panel-empty" aria-labelledby="registration-title">
      <h2 id="registration-title" className="page-section-title mb-2">{title}</h2>
      <p className="max-w-prose">{children}</p>
      {action && <div>{action}</div>}
    </section>
  )
}

/** What a project needs before Argo CD can deploy it, and the button for the next step. */
export function Registration({ project, status, onRegister }) {
  const repository = project.github_repo_url
  if (status.scope_type === 'legacy') {
    return <Panel title="This project cannot be registered">It is older than the separate namespaces that every deployment needs now. Create a new project for this application to deploy it.</Panel>
  }
  if (status.provisioning_enabled === false) {
    return <Panel title="Registering is switched off">New deployments are not allowed on this server at the moment. An admin has to switch them on first.</Panel>
  }
  if (!repository) {
    return (
      <Panel title="First push the files to GitHub" action={<GitHubPushLink variant="primary" projectId={project.id} />}>
        Argo CD deploys what is in a GitHub repository. Push the generated files to one, then come back here and register the project.
      </Panel>
    )
  }
  return (
    <Panel title="Not registered yet" action={<Button icon={Plus} onClick={onRegister}>Register application</Button>}>
      Once it is registered, Argo CD deploys the folder {deploymentFolder(project)} of {repositoryName(repository)} from the branch {status.target_revision} and keeps the cluster in line with it. The repository has to be public.
    </Panel>
  )
}
