import { useEffect, useState } from 'react'
import { Badge } from '../../components/ui/Badge'
import { Table } from '../../components/ui/Table'
import { api, apiErrorMessage, unwrap } from '../../services/api'
import { absoluteTime } from '../../utils/format'

const resultTone = { success: 'green', succeeded: 'green', failure: 'rose', failed: 'rose', error: 'rose', denied: 'amber' }

export default function AdminAuditLogs() {
  const [logs, setLogs] = useState([])
  const [message, setMessage] = useState('')
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    async function loadLogs() {
      try {
        const data = unwrap(await api.get('/admin/audit-logs'))
        setLogs(data.map((log, index) => ({
          id: log.id ?? `${log.created_at}-${index}`,
          time: absoluteTime(log.created_at),
          actor: log.user_id ? `User ${log.user_id}` : 'System',
          action: log.action,
          target: `${log.resource_type || 'resource'} ${log.resource_id || ''}`.trim(),
          result: log.status,
          ip: log.ip_address || 'Unknown',
        })))
      } catch (error) {
        setMessage(apiErrorMessage(error, 'Audit logs could not be loaded. Check that the API is running, then reload.'))
      } finally {
        setLoading(false)
      }
    }
    void loadLogs()
  }, [])

  return (
    <div className="grid gap-6">
      <header className="page-intro mb-0">
        <div>
          <h1 className="page-title">Audit logs</h1>
          <p className="page-description">Sensitive actions across the platform: logins, user changes, GitHub connections, GitOps rollouts, scans and healing actions.</p>
        </div>
      </header>
      {message ? <p role="status" className="rounded-md border border-amber-400/40 bg-amber-400/8 p-3 text-sm text-amber-200">{message}</p> : null}
      <Table
        label="Audit events"
        columns={[
          { key: 'time', header: 'Time', render: (row) => <span className="tabular">{row.time}</span> },
          { key: 'actor', header: 'Actor', render: (row) => <span className="font-medium text-white">{row.actor}</span> },
          { key: 'action', header: 'Action', render: (row) => <span className="font-mono text-[0.8125rem]">{row.action}</span> },
          { key: 'target', header: 'Target' },
          { key: 'result', header: 'Result', render: (row) => <Badge tone={resultTone[String(row.result).toLowerCase()] || 'slate'}>{row.result}</Badge> },
          { key: 'ip', header: 'IP address', render: (row) => <span className="font-mono text-[0.8125rem]">{row.ip}</span> },
        ]}
        data={logs}
        loading={loading}
        loadingLabel="Loading audit events…"
        emptyMessage="No audit events yet."
      />
    </div>
  )
}
