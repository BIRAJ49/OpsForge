import { useState } from 'react'
import { Button, ButtonLink } from '../ui/Button'
import { Card, CardContent, CardHeader } from '../ui/Card'
import { StatusBadge } from '../ui/StatusBadge'
import { api, apiErrorMessage, unwrap } from '../../services/api'
import { usePollingSnapshot } from './usePollingSnapshot'

const states = {
  loading: 'Checking external reports…',
  disabled: 'Monitoring is disabled.',
  not_connected: 'Connect an external reporter to review workload alerts.',
  awaiting_data: 'Waiting for the first telemetry report.',
  stale: 'External telemetry is stale; current conditions are unknown.',
  live: 'No pod-readiness conditions reported. This does not verify application health.',
  unavailable: 'External alert data unavailable.',
}

function AlertReview({ alert, pending, onRecord }) {
  return <article className="space-y-2 rounded border border-slate-700 p-3">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <h3 className="text-sm font-semibold">{alert.title}</h3>
      <StatusBadge status={alert.severity} />
    </div>
    <p className="text-sm text-slate-300">{alert.summary}</p>
    <p className="text-xs text-slate-400">Reported ready pods: {alert.ready_pods}/{alert.pod_count}</p>
    <Button size="sm" variant="secondary" disabled={pending} onClick={() => onRecord(alert)}>Record external incident</Button>
  </article>
}

export default function ExternalProjectAlerts({ projectId, reload }) {
  const path = `/monitoring/projects/${projectId}/external-alerts`
  const [snapshot] = usePollingSnapshot(path, reload)
  const [pending, setPending] = useState(false)
  const [feedback, setFeedback] = useState(null)
  const mode = snapshot?.mode || 'loading'
  const alerts = mode === 'live' ? snapshot.items || [] : []

  async function record(alert) {
    if (!window.confirm('Record this self-reported condition for manual investigation? No remediation will be requested.')) return
    setFeedback(null)
    setPending(true)
    try {
      const incident = unwrap(await api.post(`${path}/${alert.id}/incident`))
      setFeedback({ message: 'External incident recorded. No remediation requested.', id: incident.id })
    } catch (error) {
      setFeedback({ message: apiErrorMessage(error, 'Could not record the external condition. Check the latest report and try again.') })
    } finally {
      setPending(false)
    }
  }

  return <Card>
    <CardHeader title="External workload alerts" description="Conditions derived from self-reported pod readiness, not verified Prometheus alerts." />
    <CardContent className="space-y-3">
      {alerts.length ? alerts.map(alert => <AlertReview key={alert.id} alert={alert} pending={pending} onRecord={record} />) : <p role="status" className="text-sm text-slate-400">{states[mode] || states.unavailable}</p>}
      {snapshot?.received_at && <p className="text-xs text-slate-400">Last report: {new Date(snapshot.received_at).toLocaleString()}</p>}
      {feedback && <div className="space-y-2">
        <p role="status" className="text-sm">{feedback.message}</p>
        {feedback.id && <ButtonLink variant="secondary" size="sm" to={`/app/incidents?project=${projectId}`}>View project incidents</ButtonLink>}
      </div>}
    </CardContent>
  </Card>
}
