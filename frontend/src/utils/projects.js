import { api, unwrap } from '../services/api'

export async function loadProjects() {
  return unwrap(await api.get('/projects'))
}

/** Without new deployments on this server, only projects from before can be deployed. */
export function canDeploy({ can_deploy: deployable }) {
  return deployable !== false
}

/** Where a project opens: on its analysis, or on its plan and files when it was not made from a repository. */
export function projectHome({ id, has_analysis: analyzed }) {
  return analyzed === false ? `/result/backend-${id}` : `/app/projects/${id}/analysis`
}
