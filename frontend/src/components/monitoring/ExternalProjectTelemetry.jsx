import { useState } from 'react'
import { Button, ButtonLink } from '../ui/Button'
import { Card, CardContent, CardHeader } from '../ui/Card'
import { DashboardMetric, StatStrip } from '../ui/DashboardPanels'
import { api, apiErrorMessage, unwrap } from '../../services/api'
import { usePollingSnapshot } from './usePollingSnapshot'
import ExternalProjectHistory from './ExternalProjectHistory'

const stateLabels = {
  loading: 'Loading',
  not_connected: 'Not connected',
  awaiting_data: 'Waiting for first report',
  live: 'Receiving reports',
  stale: 'Stale — no recent report',
  disabled: 'Monitoring disabled',
  unavailable: 'Unavailable',
}

function measurement(value, unit) {
  return value == null ? '—' : `${value}${unit}`
}

function ReportMetrics({ snapshot }) {
  return <>
    <StatStrip label="External project metrics">
      <DashboardMetric label="Ready pods" value={`${snapshot.ready_pods}/${snapshot.pod_count}`} />
      <DashboardMetric label="Container restarts" value={snapshot.container_restarts} />
      <DashboardMetric label="CPU usage" value={measurement(snapshot.cpu_cores, ' cores')} />
      <DashboardMetric label="Memory usage" value={measurement(snapshot.memory_mib, ' MiB')} />
    </StatStrip>
    <section aria-label="External application HTTP metrics" className="space-y-2">
      <h3 className="text-sm font-semibold">External application HTTP metrics</h3>
      <StatStrip label="External HTTP readings">
        <DashboardMetric label="HTTP requests" value={measurement(snapshot.requests_per_minute, ' req/min')} />
        <DashboardMetric label="HTTP 5xx error rate" value={measurement(snapshot.error_rate_percent, '%')} />
        <DashboardMetric label="HTTP p95 latency" value={measurement(snapshot.p95_latency_ms, ' ms')} />
      </StatStrip>
      <p className="text-xs text-slate-400">Self-reported five-minute aggregates from an approved instrumented workload. — indicates an unavailable measurement, not zero.</p>
    </section>
  </>
}

function Credential({ token, projectId, onDismiss }) {
  return <div className="space-y-2 rounded-md border border-slate-700 p-3">
    <p className="text-sm text-amber-200">Save this write-only token securely now. It will not be shown again.</p>
    <code aria-label="Telemetry credential" className="block break-all text-sm">{token}</code>
    <p className="text-xs text-slate-400">Send JSON reports to <code>/api/monitoring/external/{projectId}/snapshots</code> with this bearer token. Use HTTPS and a read-only reporter.</p>
    <Button variant="secondary" onClick={onDismiss}>Hide token</Button>
  </div>
}

export default function ExternalProjectTelemetry({ projectId }) {
  const path = `/monitoring/projects/${projectId}/external-connection`
  const [revision, setRevision] = useState(0)
  const [connection, setConnection] = usePollingSnapshot(path, revision)
  const [token, setToken] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const mode = connection?.mode || 'loading'
  const connected = ['awaiting_data', 'live', 'stale'].includes(mode)
  const canConnect = connected || mode === 'not_connected'

  async function changeCredential(revoke) {
    if (connected && !window.confirm(revoke ? 'Revoke this reporter and remove its last metrics and log snapshots?' : 'Rotate the credential? The old reporter will stop working and log sharing must be enabled again.')) return
    setBusy(true)
    setToken('')
    setError('')
    try {
      if (revoke) {
        await api.delete(path)
        setConnection({ mode: 'not_connected' })
      } else {
        setToken(unwrap(await api.post(path)).token)
        setConnection({ mode: 'awaiting_data' })
      }
      setRevision(value => value + 1)
    } catch (exception) {
      setError(apiErrorMessage(exception, 'Could not update the external connection'))
    } finally {
      setBusy(false)
    }
  }

  return <section aria-label="External project monitoring" className="space-y-4">
    <Card>
      <CardHeader title="External deployment monitoring" description="Receive workload metrics from your own cluster, separately from OpsForge-managed deployments." action={<output className="text-sm">{stateLabels[mode] || stateLabels.unavailable}</output>} />
      <CardContent className="space-y-4">
        <p className="text-sm text-slate-400">Reports are self-reported by your collector, not verified GitOps health or a basis for automatic healing.</p>
        {mode === 'stale' && <p role="status" className="text-sm text-amber-200">The last report is over two minutes old. Current metrics are unavailable.</p>}
        {mode === 'live' && connection.snapshot && <ReportMetrics snapshot={connection.snapshot} />}
        {connection?.received_at && <p className="text-xs text-slate-400">Last received {new Date(connection.received_at).toLocaleString()}.</p>}
        {error && <p role="alert" className="text-sm text-amber-200">{error}</p>}
        {canConnect && <div className="flex flex-wrap gap-2">
          <Button disabled={busy} onClick={() => changeCredential(false)}>{connected ? 'Rotate reporter token' : 'Connect external reporter'}</Button>
          {connected && <Button variant="secondary" disabled={busy} onClick={() => changeCredential(true)}>Revoke reporter</Button>}
          {connected && <ButtonLink variant="secondary" to={`/app/logs/external/${projectId}`}>External logs</ButtonLink>}
        </div>}
        {token && <Credential token={token} projectId={projectId} onDismiss={() => setToken('')} />}
      </CardContent>
    </Card>
    {(connected || mode === 'disabled') && <ExternalProjectHistory key={`${projectId}:${revision}`} projectId={projectId} />}
  </section>
}
