import { useCallback, useEffect, useState } from 'react'
import { useLoad } from '../../hooks/useLoad'
import { api, apiErrorMessage, unwrap } from '../../services/api'
import { incidentSourceLabel } from '../../utils/incidentSource'
import { Button } from '../ui/Button'
import { Card, CardContent, CardHeader } from '../ui/Card'
import { confirmAction } from '../ui/confirm'
import { Notice } from '../ui/Notice'
import { PanelError } from '../ui/PanelState'
import { StatusBadge } from '../ui/StatusBadge'
import { Table } from '../ui/Table'
import { Time } from '../ui/Time'

const incidentColumns = [
  { key: 'title', header: 'Incident' },
  { key: 'affected_service', header: 'Service' },
  { key: 'source', header: 'Source', render: incidentSourceLabel },
  { key: 'severity', header: 'Severity', render: (row) => <StatusBadge status={row.severity} /> },
  { key: 'status', header: 'Status', render: (row) => <StatusBadge status={row.status} /> },
  { key: 'created_at', header: 'Recorded', render: (row) => <Time value={row.created_at} /> },
]

const recordable = /^[a-f0-9]{64}$/

function alertColumns(recording, onRecord) {
  return [
    { key: 'name', header: 'Alert' },
    { key: 'severity', header: 'Severity', render: (row) => <StatusBadge status={row.severity} /> },
    { key: 'service', header: 'Service' },
    { key: 'summary', header: 'Summary' },
    { key: 'active_at', header: 'Since', render: (row) => <Time value={row.active_at} missing="Not reported" /> },
    { key: 'record', header: 'Incident', render: (row) => <Button size="sm" variant="secondary" disabled={recording || !recordable.test(row.id || '')} onClick={() => onRecord(row)}>Record incident</Button> },
  ]
}

/** The firing alerts of a project, when they are known, and the incidents recorded so far. */
export default function ProjectAlertIncidents({ projectId, reload = 0, alerts, readable, live }) {
  const load = useCallback(async () => unwrap(await api.get(`/monitoring/projects/${projectId}/incidents`)), [projectId])
  const history = useLoad(load, 'The recorded incidents could not be loaded. Check your connection, then try again.')
  const { refresh } = history
  const [recording, setRecording] = useState(false)
  const [notice, setNotice] = useState(null)

  useEffect(() => { if (reload) refresh() }, [reload, refresh])

  async function record(alert) {
    const agreed = await confirmAction({
      title: `Record “${alert.name}” as an incident?`,
      text: 'It is added to the incidents of this project. Nothing is restarted or changed.',
      action: 'Record incident',
    })
    if (!agreed) return
    setRecording(true)
    setNotice(null)
    try {
      const incident = unwrap(await api.post(`/monitoring/projects/${projectId}/alerts/${alert.id}/incident`))
      history.update((rows = []) => [incident, ...rows.filter((row) => row.id !== incident.id)].slice(0, 100))
      setNotice({ tone: 'success', text: 'Incident recorded. Nothing was restarted or changed.' })
    } catch (error) {
      setNotice({ tone: 'error', text: apiErrorMessage(error, 'The alert could not be recorded. Reload to check whether it is still firing.') })
    } finally {
      setRecording(false)
    }
  }

  if (!live && !history.problem && !history.data?.length) return null
  return (
    <section aria-label="Alerts and incidents" className="dashboard">
      {live && (
        <Card>
          <CardHeader title="Active alerts" description="Alerts that are firing for this project now." />
          <CardContent className="grid gap-4">
            {notice && <Notice tone={notice.tone}>{notice.text}</Notice>}
            <Table label="Active alerts" columns={alertColumns(recording, record)} data={alerts} emptyMessage={readable ? 'No alert is firing.' : 'Alerts cannot be read right now.'} />
          </CardContent>
        </Card>
      )}
      <Card>
        <CardHeader title="Incident history" description="The latest 100 incidents of this project, resolved ones included." />
        <CardContent>
          {history.problem
            ? <PanelError onRetry={history.retry}>{history.problem}</PanelError>
            : <Table label="Incident history" columns={incidentColumns} data={history.data || []} loading={history.loading} emptyMessage="No incidents recorded for this project." />}
        </CardContent>
      </Card>
    </section>
  )
}
