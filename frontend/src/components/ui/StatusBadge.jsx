import { Badge } from './Badge'

const statuses = {
  green: ['healthy', 'synced', 'running', 'resolved', 'active', 'passed', 'ready', 'succeeded', 'completed', 'success', 'connected', 'available', 'executed'],
  blue: ['progressing', 'low', 'deploying', 'processing', 'reconciling', 'approved', 'executing', 'pullrequestcreated', 'awaitingsync', 'syncrequested', 'restartrequested'],
  amber: ['investigating', 'pending', 'warning', 'outofsync', 'medium', 'queued', 'degraded', 'retrying', 'unavailablereplicas', 'terminating', 'requested', 'notconfirmed'],
  rose: ['open', 'failed', 'critical', 'high', 'error', 'unhealthy', 'crashloopbackoff', 'imagepullbackoff', 'errimagepull', 'oomkilled', 'createcontainerconfigerror', 'createcontainererror', 'runcontainererror', 'containercannotrun', 'rejected', 'declined'],
}

const statusTone = Object.fromEntries(Object.entries(statuses).flatMap(([tone, values]) => values.map(value => [value, tone])))

export function StatusBadge({ status }) {
  const label = String(status || 'Unknown')
  const normalized = label.toLowerCase().replace(/[\s_-]/g, '')
  return <Badge tone={statusTone[normalized] || 'slate'} className="forge-status-badge">{label}</Badge>
}
