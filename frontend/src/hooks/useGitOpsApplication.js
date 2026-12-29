import { useEffect, useState } from 'react'
import { api, clusterErrorMessage, unwrap } from '../services/api'

function summarize(status) {
  return {
    registered: status.registered === true,
    rollbackEnabled: status.rollback_enabled === true,
    workloads: (status.resources || []).filter(item => item.kind === 'Deployment').map(item => item.name),
    versions: (status.history || []).filter(item => item.rollback_candidate && item.revision !== status.current_revision),
  }
}

/** What Argo CD reports for a project, or null while it is loading. */
export function useGitOpsApplication(projectId) {
  const [loaded, setLoaded] = useState(null)

  useEffect(() => {
    let active = true
    async function load() {
      let result
      try {
        result = summarize(unwrap(await api.get(`/projects/${projectId}/gitops/status`)))
      } catch (failure) {
        result = { error: clusterErrorMessage(failure, 'The GitOps status could not be loaded. Try again in a moment.') }
      }
      if (active) setLoaded({ ...result, projectId })
    }
    void load()
    return () => { active = false }
  }, [projectId])

  // A result for the previous project must not unlock the form for the next one.
  return loaded?.projectId === projectId ? loaded : null
}
