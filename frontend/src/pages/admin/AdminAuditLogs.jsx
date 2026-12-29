import { PanelError } from '../../components/ui/PanelState'
import { Email } from '../../components/ui/Person'
import { StatusBadge } from '../../components/ui/StatusBadge'
import { Table } from '../../components/ui/Table'
import { Time } from '../../components/ui/Time'
import { useLoad } from '../../hooks/useLoad'
import { api, unwrap } from '../../services/api'
import { withPeople } from '../../utils/people'
import { statusLabel } from '../../utils/status'

async function loadEvents() {
  const [{ records, people }, projects] = await Promise.all([
    withPeople(api.get('/admin/audit-logs').then(unwrap)),
    api.get('/admin/projects').then(unwrap).catch(() => []),
  ])
  return { events: records, people, projects: new Map(projects.map((project) => [project.id, project.name])) }
}

/** What an event was about: "Project links", or "Incident 12" for things without a name. */
function targetOf({ resource_type: type, resource_id: id }, { people, projects }) {
  if (!type) return 'Not recorded'
  const names = { user: people.get(Number(id))?.email, project: projects.get(Number(id)) }
  return `${statusLabel(type)} ${names[type] || id || ''}`.trim()
}

function eventColumns(names) {
  return [
    { key: 'time', header: 'Time', render: (event) => <span className="tabular whitespace-nowrap"><Time value={event.created_at} seconds /></span> },
    { key: 'actor', header: 'Who', render: (event) => <span className="font-medium wrap-anywhere text-white"><Email>{event.user_id ? names.people.get(event.user_id)?.email || `User ${event.user_id}` : 'System'}</Email></span> },
    { key: 'action', header: 'Action' },
    { key: 'target', header: 'Target', render: (event) => <span className="wrap-anywhere"><Email>{targetOf(event, names)}</Email></span> },
    { key: 'result', header: 'Result', render: (event) => <StatusBadge status={event.status} /> },
    { key: 'ip', header: 'IP address', render: (event) => <span className="font-mono text-[0.8125rem] whitespace-nowrap">{event.ip_address || 'Unknown'}</span> },
  ]
}

export default function AdminAuditLogs() {
  const { data, loading, problem, retry } = useLoad(loadEvents, 'The audit logs could not be loaded. Check your connection, then try again.')

  return (
    <div className="dashboard">
      <header className="page-intro mb-0">
        <div>
          <h1 className="page-title">Audit logs</h1>
          <p className="page-description">Logins, account changes, connections, rollouts, scans and healing actions. The latest 500 are listed.</p>
        </div>
      </header>
      {problem
        ? <PanelError onRetry={retry}>{problem}</PanelError>
        : <Table label="Audit events" columns={eventColumns(data)} data={data?.events} loading={loading} loadingLabel="Loading audit events…" emptyMessage="No events yet." />}
    </div>
  )
}
