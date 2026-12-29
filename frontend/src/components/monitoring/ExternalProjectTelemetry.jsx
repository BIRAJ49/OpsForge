import { useState } from 'react'
import { api, apiErrorMessage, unwrap } from '../../services/api'
import { Button, ButtonLink } from '../ui/Button'
import { Card, CardContent, CardHeader } from '../ui/Card'
import { confirmAction } from '../ui/confirm'
import { CopyButton } from '../ui/CopyButton'
import { DashboardMetric, StatStrip } from '../ui/DashboardPanels'
import { Notice } from '../ui/Notice'
import { Time } from '../ui/Time'
import ExternalProjectAlerts from './ExternalProjectAlerts'
import ExternalProjectHistory from './ExternalProjectHistory'
import { usePollingSnapshot } from './usePollingSnapshot'

const stateLabels = {
  loading: 'Loading…',
  not_connected: 'Not connected',
  awaiting_data: 'Waiting for the first report',
  live: 'Receiving reports',
  stale: 'No recent report',
  disabled: 'Monitoring is switched off',
}

const rotation = {
  title: 'Create a new token?',
  text: 'The current reporter stops working until it gets the new token. After that, share the logs and switch on the history again.',
  action: 'Create new token',
}
const revocation = {
  title: 'Disconnect the reporter?',
  text: 'Its token stops working, and the metrics and logs that it sent are deleted.',
  action: 'Disconnect reporter',
  danger: true,
}

function ReportMetrics({ snapshot }) {
  return (
    <>
      <StatStrip label="Reported workload">
        <DashboardMetric label="Ready pods" value={`${snapshot.ready_pods}/${snapshot.pod_count}`} />
        <DashboardMetric label="Container restarts" value={snapshot.container_restarts} />
        <DashboardMetric label="CPU usage" value={snapshot.cpu_cores} unit=" cores" />
        <DashboardMetric label="Memory usage" value={snapshot.memory_mib} unit=" MiB" />
      </StatStrip>
      <StatStrip label="Reported requests">
        <DashboardMetric label="Requests" value={snapshot.requests_per_minute} unit=" per minute" />
        <DashboardMetric label="Server errors" value={snapshot.error_rate_percent} unit="%" />
        <DashboardMetric label="Response time" value={snapshot.p95_latency_ms} unit=" ms" detail="95% of requests are faster" />
      </StatStrip>
      <p className="text-sm text-slate-400">Requests are averages of five minutes. A dash means that the reporter sent no value.</p>
    </>
  )
}

function Credential({ token, projectId, onDismiss }) {
  const [problem, setProblem] = useState('')
  return (
    <div className="grid gap-3 rounded-md border border-slate-700 p-4">
      <p className="text-sm text-amber-200">Copy this token now and keep it safe. It is not shown again.</p>
      <code aria-label="Reporter token" className="block break-all text-sm">{token}</code>
      <p className="text-sm text-slate-400">The reporter sends its JSON to <code>/api/monitoring/external/{projectId}/<wbr />snapshots</code> with this token as the bearer token.</p>
      {problem && <Notice tone="warning">{problem}</Notice>}
      <div className="flex flex-wrap gap-2">
        <CopyButton text={token} done="Token copied" onProblem={setProblem}>Copy token</CopyButton>
        <Button variant="secondary" onClick={onDismiss}>Hide token</Button>
      </div>
    </div>
  )
}

/** Numbers from a cluster outside OpsForge. `linked` adds the link to its logs, which admins cannot open. */
export default function ExternalProjectTelemetry({ projectId, reload = 0, linked = true }) {
  const path = `/monitoring/projects/${projectId}/external-connection`
  const [revision, setRevision] = useState(0)
  const [connection, setConnection] = usePollingSnapshot(path, `${revision}:${reload}`)
  const [token, setToken] = useState('')
  const [problem, setProblem] = useState('')
  const [busy, setBusy] = useState(false)
  const mode = connection?.mode || 'loading'
  const connected = ['awaiting_data', 'live', 'stale'].includes(mode)

  async function change(run, question) {
    if (question && !await confirmAction(question)) return
    setBusy(true)
    setToken('')
    setProblem('')
    try {
      await run()
      setRevision((value) => value + 1)
    } catch (error) {
      setProblem(apiErrorMessage(error, 'The connection could not be changed. Try again in a moment.'))
    } finally {
      setBusy(false)
    }
  }

  async function connect() {
    setToken(unwrap(await api.post(path)).token)
    setConnection({ mode: 'awaiting_data' })
  }

  async function disconnect() {
    await api.delete(path)
    setConnection({ mode: 'not_connected' })
  }

  return (
    <section aria-label="External deployment monitoring" className="dashboard">
      <Card>
        <CardHeader
          title="External deployment monitoring"
          description="For a project that runs in your own cluster: a reporter there sends its numbers to OpsForge."
          action={<output className="text-sm">{stateLabels[mode] || 'Not available right now'}</output>}
        />
        <CardContent className="grid gap-4">
          {mode === 'live' && connection.snapshot && <ReportMetrics snapshot={connection.snapshot} />}
          {mode === 'stale' && <Notice tone="warning">The last report is more than two minutes old, so the current numbers are not known.</Notice>}
          {connection?.received_at && <p className="text-sm text-slate-400">Last report <Time value={connection.received_at} />.</p>}
          <p className="text-sm text-slate-400">OpsForge shows what the reporter sends. It does not verify the numbers, and it never restarts anything because of them.</p>
          {problem && <Notice tone="error">{problem}</Notice>}
          {token && <Credential token={token} projectId={projectId} onDismiss={() => setToken('')} />}
          {mode === 'not_connected' && <div><Button variant="secondary" loading={busy} onClick={() => change(connect)}>Connect external reporter</Button></div>}
          {connected && (
            <div className="flex flex-wrap gap-2">
              {linked && <ButtonLink variant="secondary" to={`/app/logs/external/${projectId}`}>External logs</ButtonLink>}
              <Button variant="secondary" disabled={busy} onClick={() => change(connect, rotation)}>Create new token</Button>
              <Button variant="danger" disabled={busy} onClick={() => change(disconnect, revocation)}>Disconnect reporter</Button>
            </div>
          )}
        </CardContent>
      </Card>
      {connected && <ExternalProjectAlerts projectId={projectId} reload={reload} linked={linked} />}
      {(connected || mode === 'disabled') && <ExternalProjectHistory key={`${projectId}:${revision}`} projectId={projectId} />}
    </section>
  )
}
