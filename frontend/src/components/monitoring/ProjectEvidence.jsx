import { useState } from 'react'
import { Link } from 'react-router-dom'
import { api, apiErrorMessage, unwrap } from '../../services/api'
import { incidentSourceLabel } from '../../utils/incidentSource'
import { Button } from '../ui/Button'
import { Card, CardContent, CardHeader } from '../ui/Card'
import { FactGrid } from '../ui/FactGrid'
import { Notice } from '../ui/Notice'
import { StatusBadge } from '../ui/StatusBadge'
import { Table } from '../ui/Table'
import { Time } from '../ui/Time'

const severity = { key: 'severity', header: 'Severity', render: (row) => <StatusBadge status={row.severity} /> }
const service = { key: 'service', header: 'Service' }
const alertColumns = [{ key: 'name', header: 'Alert' }, severity, service]
const logColumns = [{ key: 'timestamp', header: 'Time', render: (row) => <Time value={row.timestamp} exact /> }, severity, service, { key: 'pod', header: 'Pod' }]
const incidentColumns = [
  { key: 'title', header: 'Incident' },
  { key: 'source', header: 'Source', render: incidentSourceLabel },
  { key: 'status', header: 'Status', render: (row) => <StatusBadge status={row.status} /> },
  severity,
]

function known(value) {
  return value ?? 'Not available'
}

function Results({ packet: { mode, deployment, alerts, logs, incidents, observed_at: observedAt } }) {
  return (
    <div className="grid gap-4">
      <p className="text-sm text-slate-300">
        {mode === 'observed'
          ? <>Collected <Time value={observedAt} />. All of it was seen at the same time, but it is not a verified root cause.</>
          : 'The cluster gave no live evidence for this project.'}
      </p>
      <FactGrid items={[
        ['Deployment health', known(deployment.health_status)],
        ['Latest operation', known(deployment.operation_phase)],
        ['Last synced commit', deployment.last_synced_revision ? <code>{deployment.last_synced_revision.slice(0, 12)}</code> : known()],
        ['Firing alerts', known(alerts.observed_count)],
        ['Log lines checked', known(logs.observed_count)],
        ['Errors among them', known(logs.error_count)],
      ]} />
      {deployment.failure_reason && <Notice tone="warning">{deployment.failure_reason}</Notice>}
      <Table label="Firing alerts" columns={alertColumns} data={alerts.items || []} emptyMessage={alerts.mode === 'prometheus' ? 'No alert is firing.' : 'Alerts cannot be read right now.'} />
      <Table label="Error lines" columns={logColumns} data={logs.items || []} emptyMessage={logs.mode === 'loki' ? 'No errors in the checked log lines.' : 'Logs cannot be read right now.'} />
      <Table label="Recent incidents" columns={incidentColumns} data={incidents || []} emptyMessage="No recent incidents." />
    </div>
  )
}

/** `linked` adds the pages to go on with. Admins cannot open those. */
export default function ProjectEvidence({ projectId, linked = true }) {
  const [packet, setPacket] = useState(null)
  const [problem, setProblem] = useState('')

  async function collect() {
    setPacket(null)
    setProblem('')
    try {
      setPacket(unwrap(await api.get(`/monitoring/projects/${projectId}/evidence`)))
    } catch (error) {
      setProblem(apiErrorMessage(error, 'The evidence could not be collected. Try again in a moment.'))
    }
  }

  return (
    <Card>
      <CardHeader title="Investigation evidence" description="Collects deployment status, firing alerts, recent errors and recorded incidents in one place." action={<Button variant="secondary" onClick={collect}>Collect evidence</Button>} />
      {(problem || packet || linked) && (
        <CardContent className="grid gap-4">
          {problem && <Notice tone="error">{problem}</Notice>}
          {packet && <Results packet={packet} />}
          {linked && (
            <nav aria-label="Go on with this project" className="-my-2.5 flex flex-wrap gap-x-5 text-sm">
              {[['GitOps', 'gitops'], ['Logs', 'logs'], ['Incidents', 'incidents'], ['OpsMind', 'opsmind']].map(([name, page]) => (
                <Link key={page} className="text-link py-2.5" to={`/app/${page}?project=${projectId}`}>{name}</Link>
              ))}
            </nav>
          )}
        </CardContent>
      )}
    </Card>
  )
}
