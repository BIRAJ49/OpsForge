export const POD_COLORS = { healthy: '#18805c', warning: '#bf7c18', failed: '#c34348', unknown: '#748da3' }

export function podTone(status) {
  const value = String(status || '').toLowerCase()
  if (/(crash|error|fail|evict|backoff|oom|unhealthy|not.?ready|imagepull)/.test(value)) return 'failed'
  if (/(pending|init|terminat|waiting|progress|creating)/.test(value)) return 'warning'
  if (/(running|healthy|succeeded|completed|ready)/.test(value)) return 'healthy'
  return 'unknown'
}

export function podKey(pod) {
  return String(pod.namespace || 'unknown') + '/' + String(pod.name)
}

export function workloadCounts(pods) {
  return pods.reduce((counts, pod) => {
    counts[podTone(pod.status)] += 1
    return counts
  }, { healthy: 0, warning: 0, failed: 0, unknown: 0 })
}
