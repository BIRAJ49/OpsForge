import { useState } from 'react'
import { Link } from 'react-router-dom'
import { Button } from '../ui/Button'
import { Card, CardHeader, CardContent } from '../ui/Card'
import { Table } from '../ui/Table'
import { api, apiErrorMessage, unwrap } from '../../services/api'
import { incidentSourceLabel } from '../../utils/incidentSource'

function evidenceSummary(packet) {
  if (packet.mode !== 'observed') return 'Live evidence could not be collected for this project.'
  return 'These are contemporaneous observations, not a verified root cause. The log count is from a bounded recent sample.'
}

function EvidenceResults({ packet }) {
  const deployment = packet.deployment
  return <div className="space-y-4">
    <p className="text-sm text-slate-300">{evidenceSummary(packet)}</p>
    <dl className="grid gap-3 text-sm sm:grid-cols-3">
      <div><dt className="text-slate-400">Deployment health</dt><dd>{deployment.health_status || deployment.mode}</dd></div>
      <div><dt className="text-slate-400">Latest operation</dt><dd>{deployment.operation_phase || 'Not reported'}</dd></div>
      <div><dt className="text-slate-400">Last successful revision</dt><dd className="font-mono">{deployment.last_synced_revision?.slice(0, 12) || 'Not reported'}</dd></div>
      <div><dt className="text-slate-400">Firing alerts observed</dt><dd>{packet.alerts.observed_count ?? 'Unavailable'}</dd></div>
      <div><dt className="text-slate-400">Error/critical log lines in sample</dt><dd>{packet.logs.error_count ?? 'Unavailable'}</dd></div>
      <div><dt className="text-slate-400">Log lines sampled</dt><dd>{packet.logs.observed_count ?? 'Unavailable'}</dd></div>
    </dl>
    {deployment.failure_reason && <p className="text-sm text-amber-200">{deployment.failure_reason}</p>}
    <Table label="Firing alert evidence" columns={[{ key: 'name', header: 'Alert' }, { key: 'severity', header: 'Severity' }, { key: 'service', header: 'Service' }]} data={packet.alerts.items || []} emptyMessage={packet.alerts.mode === 'prometheus' ? 'No firing alerts observed.' : 'Alert evidence unavailable.'} />
    <Table label="Log evidence metadata" columns={[{ key: 'timestamp', header: 'Timestamp' }, { key: 'severity', header: 'Severity' }, { key: 'service', header: 'Service' }, { key: 'pod', header: 'Pod' }]} data={packet.logs.items || []} emptyMessage={packet.logs.mode === 'loki' ? 'No error lines in the sampled logs.' : 'Log evidence unavailable.'} />
    <Table label="Recent incident evidence" columns={[{ key: 'title', header: 'Recorded incident' }, { key: 'source', header: 'Source', render: incidentSourceLabel }, { key: 'status', header: 'Status' }, { key: 'severity', header: 'Severity' }]} data={packet.incidents || []} emptyMessage="No recent incident records." />
    {packet.observed_at && <p className="text-xs text-slate-400">Collected at {new Date(packet.observed_at).toLocaleString()}. Raw log messages are not included.</p>}
  </div>
}

export default function ProjectEvidence({ projectId }) {
  const [packet, setPacket] = useState(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const scope = `?project=${encodeURIComponent(projectId)}`
  async function collect() {
    setBusy(true)
    setPacket(null)
    setError('')
    try {
      setPacket(unwrap(await api.get(`/monitoring/projects/${projectId}/evidence`)))
    } catch (requestError) {
      setError(apiErrorMessage(requestError, 'Could not collect project investigation evidence.'))
    } finally {
      setBusy(false)
    }
  }

  return <Card>
    <CardHeader title="Investigation evidence" description="Collect deployment status, firing alerts, log metadata and recorded incidents for this project." action={<Button variant="secondary" loading={busy} onClick={collect}>Collect evidence</Button>} />
    <CardContent className="space-y-4">
      {error && <p role="alert" className="text-sm text-amber-200">{error}</p>}
      {packet && <EvidenceResults packet={packet} />}
      <nav aria-label="Project investigation links" className="flex flex-wrap gap-4 text-sm">
        <Link className="text-cyan-200 underline" to={`/app/gitops${scope}`}>GitOps</Link>
        <Link className="text-cyan-200 underline" to={`/app/logs${scope}`}>Project logs</Link>
        <Link className="text-cyan-200 underline" to={`/app/incidents${scope}`}>Project incidents</Link>
        <Link className="text-cyan-200 underline" to={`/app/opsmind${scope}`}>Open OpsMind for this project</Link>
      </nav>
    </CardContent>
  </Card>
}
