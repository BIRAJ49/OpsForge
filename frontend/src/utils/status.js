/* Severities: critical is red, high amber, medium blue, and low stays grey. */
const tones = {
  green: ['healthy', 'synced', 'running', 'resolved', 'active', 'passed', 'ready', 'succeeded', 'completed', 'success', 'connected', 'available', 'executed'],
  blue: ['progressing', 'medium', 'deploying', 'processing', 'reconciling', 'approved', 'executing', 'pullrequestcreated', 'awaitingsync', 'syncrequested', 'restartrequested'],
  amber: ['investigating', 'pending', 'warning', 'outofsync', 'high', 'queued', 'degraded', 'retrying', 'denied', 'unavailablereplicas', 'terminating', 'requested', 'notconfirmed'],
  rose: ['open', 'failed', 'failure', 'critical', 'error', 'unhealthy', 'crashloopbackoff', 'imagepullbackoff', 'errimagepull', 'oomkilled', 'createcontainerconfigerror', 'createcontainererror', 'runcontainererror', 'containercannotrun', 'rejected', 'declined'],
}

const toneOf = Object.fromEntries(Object.entries(tones).flatMap(([tone, values]) => values.map((value) => [value, tone])))

export function statusTone(status) {
  return toneOf[String(status || '').toLowerCase().replaceAll(/[\s_-]/g, '')]
}

/** "pull_request_created" becomes "Pull request created", "shutting-down" becomes "Shutting down". Names such as "CrashLoopBackOff" stay as they are. */
export function statusLabel(status) {
  if (!status) return 'Unknown'
  if (status === 'OutOfSync') return 'Out of sync'
  const words = String(status).replaceAll(/[_-]/g, ' ')
  return words[0].toUpperCase() + words.slice(1)
}
