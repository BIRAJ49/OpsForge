import { useState } from 'react'
import { Button } from '../ui/Button'
import { Card, CardContent, CardHeader } from '../ui/Card'
import { Commit } from '../ui/Commit'
import { StatusBadge } from '../ui/StatusBadge'
import { Table } from '../ui/Table'
import { Time } from '../ui/Time'
import { RollbackDialog } from './RollbackDialog'

/** What Argo CD deployed, newest first, with the way back to an earlier version. */
export function SyncHistory({ projectId, status, history, loading, onProposed }) {
  const [revision, setRevision] = useState(null)
  const earlier = history.some((entry) => entry.rollback_candidate)
  const enabled = status?.rollback_enabled && status.scope_type !== 'legacy'
  const columns = [
    { key: 'revision', header: 'Commit', render: (row) => <Commit sha={row.revision} repository={status.repo_url} missing="Not reported" /> },
    { key: 'status', header: 'Result', render: (row) => <StatusBadge status={row.status} /> },
    { key: 'deployed_at', header: 'When', render: (row) => <Time value={row.deployed_at} /> },
    ...(earlier && enabled ? [{
      key: 'rollback', header: 'Go back',
      render: (row) => (row.rollback_candidate ? <Button size="sm" variant="secondary" disabled={status.operation_active} onClick={() => setRevision(row.revision)}>Preview rollback</Button> : '—'),
    }] : []),
  ]

  function proposed(result) {
    setRevision(null)
    onProposed(result)
  }

  return (
    <Card>
      <CardHeader title="Sync history" description="The versions Argo CD deployed. A sync that succeeded does not mean that the application is healthy." />
      <CardContent>
        <Table label="Sync history" columns={columns} data={history.map((entry, index) => ({ ...entry, id: `${entry.revision}:${index}` }))} loading={loading} emptyMessage="Argo CD has not deployed anything yet." />
        {earlier && !enabled && <p className="mt-3 text-sm text-slate-400">Rolling back is switched off on this server.</p>}
        <RollbackDialog projectId={projectId} revision={revision} onClose={() => setRevision(null)} onProposed={proposed} />
      </CardContent>
    </Card>
  )
}
