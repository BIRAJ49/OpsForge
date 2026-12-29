import { useState } from 'react'
import { Link } from 'react-router-dom'
import { api, apiErrorMessage } from '../../services/api'
import { Button } from '../ui/Button'
import { Card, CardContent, CardHeader } from '../ui/Card'
import { confirmAction } from '../ui/confirm'
import { Notice } from '../ui/Notice'
import { StatusBadge } from '../ui/StatusBadge'
import { Time } from '../ui/Time'
import { usePollingSnapshot } from './usePollingSnapshot'

const states = {
  loading: 'Loading alerts…',
  awaiting_data: 'Waiting for the first report.',
  stale: 'The last report is too old, so the current state is not known.',
  live: 'The reporter says that all pods are ready.',
}

function AlertReview({ alert, pending, onRecord }) {
  return (
    <article className="grid justify-items-start gap-2 rounded-md border border-slate-700 p-4">
      <div className="flex flex-wrap items-center gap-3">
        <h3 className="text-sm font-semibold">{alert.title}</h3>
        <StatusBadge status={alert.severity} />
      </div>
      <p className="text-sm text-slate-300">{alert.summary}</p>
      <Button size="sm" variant="secondary" disabled={pending} onClick={() => onRecord(alert)}>Record incident</Button>
    </article>
  )
}

export default function ExternalProjectAlerts({ projectId, reload, linked = true }) {
  const path = `/monitoring/projects/${projectId}/external-alerts`
  const [snapshot] = usePollingSnapshot(path, reload)
  const [pending, setPending] = useState(false)
  const [notice, setNotice] = useState(null)
  const mode = snapshot?.mode || 'loading'
  const alerts = mode === 'live' ? snapshot.items || [] : []

  async function record(alert) {
    const agreed = await confirmAction({
      title: 'Record this as an incident?',
      text: 'It is added to the incidents of this project for you to look into. Nothing is restarted or changed.',
      action: 'Record incident',
    })
    if (!agreed) return
    setNotice(null)
    setPending(true)
    try {
      await api.post(`${path}/${alert.id}/incident`)
      setNotice({ tone: 'success', text: 'Incident recorded. Nothing was restarted or changed.', recorded: true })
    } catch (error) {
      setNotice({ tone: 'error', text: apiErrorMessage(error, 'The incident could not be recorded. Check the latest report, then try again.') })
    } finally {
      setPending(false)
    }
  }

  return (
    <Card>
      <CardHeader title="External workload alerts" description="Raised when the reporter says that pods are not ready." />
      <CardContent className="grid gap-4">
        {alerts.length
          ? alerts.map((alert) => <AlertReview key={alert.id} alert={alert} pending={pending} onRecord={record} />)
          : <output className="text-sm text-slate-400">{states[mode] || 'The alerts cannot be read right now.'}</output>}
        {snapshot?.received_at && <p className="text-sm text-slate-400">Last report <Time value={snapshot.received_at} />.</p>}
        {notice && (
          <Notice tone={notice.tone}>
            {notice.text}{notice.recorded && linked && <> <Link className="text-link" to={`/app/incidents?project=${projectId}`}>Open incidents</Link></>}
          </Notice>
        )}
      </CardContent>
    </Card>
  )
}
