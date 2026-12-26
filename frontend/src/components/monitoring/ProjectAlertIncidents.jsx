import { useEffect, useState } from 'react'
import { Button } from '../ui/Button'
import { CardHeader, CardContent } from '../ui/Card'
import { DataSource } from '../ui/DashboardPanels'
import { StatusBadge } from '../ui/StatusBadge'
import { Table } from '../ui/Table'
import { api, apiErrorMessage, unwrap } from '../../services/api'
import { incidentSourceLabel } from '../../utils/incidentSource'

const incidentColumns = [
  { key: 'title', header: 'Incident' },
  { key: 'affected_service', header: 'Service' },
  { key: 'source', header: 'Source', render: incidentSourceLabel },
  { key: 'severity', header: 'Severity', render: row => <StatusBadge status={row.severity} /> },
  { key: 'status', header: 'Status', render: row => <StatusBadge status={row.status} /> },
  { key: 'created_at', header: 'Recorded', render: row => new Date(row.created_at).toLocaleString() },
]

function useIncidentHistory(projectId) {
  const [history, setHistory] = useState({ mode: 'loading', rows: [] })
  useEffect(() => {
    if (!projectId) return
    const controller = new AbortController()
    async function load() {
      try {
        const rows = unwrap(await api.get(`/monitoring/projects/${projectId}/incidents`, { signal: controller.signal }))
        if (!controller.signal.aborted) setHistory({ mode: Array.isArray(rows) ? 'live' : 'unavailable', rows: Array.isArray(rows) ? rows : [] })
      } catch {
        if (!controller.signal.aborted) setHistory({ mode: 'unavailable', rows: [] })
      }
    }
    void load()
    return () => controller.abort()
  }, [projectId])
  return [history, setHistory]
}

export default function ProjectAlertIncidents({ projectId, alerts, alertsMode, loading }) {
  const [history, setHistory] = useIncidentHistory(projectId)
  const [recording, setRecording] = useState(false)
  const [feedback, setFeedback] = useState('')
  const historyMode = projectId ? history.mode : 'not_connected'

  async function record(alert) {
    if (!confirm(`Record ${alert.name} as a project incident? This does not trigger remediation.`)) return
    setRecording(true)
    setFeedback('')
    try {
      const incident = unwrap(await api.post(`/monitoring/projects/${projectId}/alerts/${alert.id}/incident`))
      setHistory(current => ({ mode: 'live', rows: [incident, ...current.rows.filter(row => row.id !== incident.id)].slice(0, 100) }))
      setFeedback('Alert incident recorded. No remediation was requested.')
    } catch (error) {
      setFeedback(apiErrorMessage(error, 'Could not record the firing alert. Reload to check whether it is still active.'))
    } finally {
      setRecording(false)
    }
  }

  const alertColumns = [
    { key: 'name', header: 'Alert' },
    { key: 'severity', header: 'Severity', render: row => <StatusBadge status={row.severity} /> },
    { key: 'service', header: 'Service' },
    { key: 'summary', header: 'Summary' },
    { key: 'active_at', header: 'Since', render: row => row.active_at ? new Date(row.active_at).toLocaleString() : 'Not reported' },
    { key: 'record', header: 'Incident', render: row => <Button size="sm" variant="secondary" disabled={!projectId || !/^[a-f0-9]{64}$/.test(row.id || '') || recording || historyMode !== 'live'} onClick={() => record(row)}>Record incident</Button> },
  ]

  return <section aria-label="Project alerts and incidents" className="space-y-4">
    <div>
      <CardHeader title="Active project alerts" description="Firing alerts assigned to the selected project's verified namespace." />
      <CardContent>
        <Table label="Project alerts" columns={alertColumns} data={alerts} loading={loading} emptyMessage={alertsMode === 'prometheus' ? 'No firing project alerts.' : 'Project alert data unavailable.'} />
        {feedback && <output className="mt-3 block text-sm text-slate-200">{feedback}</output>}
      </CardContent>
    </div>
    <div className="border-t border-slate-800 pt-4">
      <CardHeader title="Project incident history" description="Most recent 100 recorded incidents, including resolved incidents." action={<DataSource source={historyMode} />} />
      <CardContent>
        <Table label="Project incident history" columns={incidentColumns} data={history.rows} loading={historyMode === 'loading'} emptyMessage={historyMode === 'live' ? 'No incidents recorded for this project.' : 'Project incident history unavailable.'} />
      </CardContent>
    </div>
  </section>
}
