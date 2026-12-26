import { useState } from 'react'
import { useParams } from 'react-router-dom'
import { Button, ButtonLink } from '../components/ui/Button'
import { Card, CardContent, CardHeader } from '../components/ui/Card'
import { usePollingSnapshot } from '../components/monitoring/usePollingSnapshot'
import { api, apiErrorMessage, unwrap } from '../services/api'

const labels = {
  loading: 'Loading',
  not_connected: 'Connect an external reporter in Monitoring first.',
  monitoring_disabled: 'Project monitoring is disabled.',
  disabled: 'Log sharing is disabled.',
  awaiting_data: 'Waiting for the first log report.',
  live: 'Latest reported log tail',
  stale: 'No recent log report. The last tail is hidden.',
  unavailable: 'External logs are unavailable.',
}

function ReportedTail({ snapshot }) {
  const [filter, setFilter] = useState('')
  const rows = snapshot.rows.filter(row => row.message.toLowerCase().includes(filter.toLowerCase()))
  return <div className="space-y-3">
    <p className="text-sm text-slate-300">
      Pod <code>{snapshot.pod}</code> · Container <code>{snapshot.container}</code> · {snapshot.previous ? 'Previous' : 'Current'} instance
    </p>
    {snapshot.truncated && <p className="text-xs text-amber-200">The tail is incomplete or truncated.</p>}
    <label className="block text-sm text-slate-300">
      Filter messages
      <input className="mt-1 block w-full rounded border border-slate-700 bg-slate-950 p-2" value={filter} onChange={event => setFilter(event.target.value)} />
    </label>
    <div className="max-h-[32rem] overflow-auto rounded border border-slate-700 bg-slate-950 p-3 text-xs text-slate-200">
      {rows.length === 0 ? <p>No matching log messages.</p> : <pre className="whitespace-pre-wrap break-words">{rows.map(row => `${row.timestamp} ${row.message}`).join('\n')}</pre>}
    </div>
  </div>
}

function ProjectLogs({ projectId }) {
  const path = `/monitoring/projects/${projectId}/external-logs`
  const [revision, setRevision] = useState(0)
  const [status, setStatus] = usePollingSnapshot(path, revision)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const mode = status?.mode || 'loading'
  const enabled = ['awaiting_data', 'live', 'stale'].includes(mode)

  async function updateSharing(enable) {
    const message = enable
      ? 'Allow this external reporter to share log content? Only enable for approved workloads that do not log secrets or personal data.'
      : 'Disable external log sharing and remove the stored tail?'
    if (!window.confirm(message)) return
    setBusy(true)
    setError('')
    try {
      const result = enable ? await api.post(path) : await api.delete(path)
      setStatus(unwrap(result))
      setRevision(value => value + 1)
    } catch (exception) {
      setError(apiErrorMessage(exception, 'Could not update log sharing'))
    } finally {
      setBusy(false)
    }
  }

  return <div className="space-y-4">
    <div className="flex flex-wrap items-center gap-2">
      <ButtonLink to="/app/logs" variant="secondary">All logs</ButtonLink>
      <ButtonLink to="/app/monitoring" variant="secondary">Monitoring</ButtonLink>
      <ButtonLink to={`/app/opsmind?project=${projectId}&source=diagnosis`} variant="secondary">Ask OpsMind</ButtonLink>
    </div>
    <Card>
      <CardHeader title="External project logs" description={status?.project_name || `Project #${projectId}`} action={<Button variant="secondary" disabled={busy} onClick={() => setRevision(value => value + 1)}>Refresh</Button>} />
      <CardContent className="space-y-4">
        <output className="text-sm text-slate-300">{labels[mode] || labels.unavailable}</output>
        <p className="text-sm text-slate-400">Self-reported logs from a selected external pod and container. Only the latest bounded tail is retained; known secret patterns are redacted, but sensitive content can still be present.</p>
        {status?.received_at && <p className="text-xs text-slate-400">Last received {new Date(status.received_at).toLocaleString()}.</p>}
        {error && <p role="alert" className="text-sm text-amber-200">{error}</p>}
        {mode === 'disabled' && <Button disabled={busy} onClick={() => updateSharing(true)}>Enable log sharing</Button>}
        {enabled && <Button variant="secondary" disabled={busy} onClick={() => updateSharing(false)}>Disable log sharing</Button>}
        {mode === 'live' && status.snapshot && <ReportedTail snapshot={status.snapshot} />}
      </CardContent>
    </Card>
  </div>
}

export default function ExternalProjectLogs() {
  const { projectId } = useParams()
  return <ProjectLogs key={projectId} projectId={projectId} />
}
