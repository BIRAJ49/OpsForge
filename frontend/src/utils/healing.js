import { statusLabel } from './status'

/** What a healing request does, such as "Scale web to 3 replicas". Older requests can lack details. */
export function actionTitle({ action_type: type, parameters, incident_id: incidentId }) {
  const { workload, pod_name: pod, replicas, revision, title } = parameters || {}
  const target = workload || pod
  if (type === 'restart deployment' && target) return `Restart ${target}`
  if (type === 'scale deployment' && replicas) return `Scale ${target} to ${replicas} replicas`
  if (type === 'rollback deployment' && revision) return `Roll back to ${revision.slice(0, 12)}`
  const subject = target || title || (incidentId && `incident #${incidentId}`)
  return subject ? `${statusLabel(type)}: ${subject}` : statusLabel(type)
}
