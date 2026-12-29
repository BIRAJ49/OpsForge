/** The folder of the repository that Argo CD deploys. */
export function deploymentFolder(project) {
  return project.deployment_type === 'helm' ? 'helm' : 'k8s'
}

function missingWorkload({ workloads }) {
  return workloads.length ? '' : 'Argo CD does not report any deployments for this project yet.'
}

function missingVersion({ rollbackEnabled, versions }) {
  if (!rollbackEnabled) return 'Rolling back is switched off on this server.'
  return versions.length ? '' : 'Argo CD has not recorded an earlier version to restore.'
}

const requirements = { workload: missingWorkload, version: missingVersion }

/** Why a change cannot be requested yet, or an empty string when it can. */
export function applicationProblem(application, need) {
  if (!application) return 'Checking the GitOps application…'
  if (application.error) return application.error
  if (!application.registered) return 'Register this project on the GitOps page first.'
  return requirements[need]?.(application) || ''
}
