import { Card, CardContent, CardHeader } from '../ui/Card'
import { Notice } from '../ui/Notice'
import { StatusBadge } from '../ui/StatusBadge'
import { Table } from '../ui/Table'
import { usePollingSnapshot } from './usePollingSnapshot'

const podColumns = [
  { key: 'name', header: 'Pod' },
  { key: 'state', header: 'State', render: (row) => <StatusBadge status={row.state} /> },
  { key: 'ready', header: 'Ready', render: (row) => (row.ready ? 'Yes' : 'No') },
  { key: 'restarts', header: 'Restarts', render: (row) => row.restarts ?? '—' },
]

const controllerColumns = [
  { key: 'kind', header: 'Kind' },
  { key: 'name', header: 'Name' },
  { key: 'state', header: 'State', render: (row) => <StatusBadge status={row.state} /> },
  { key: 'desired', header: 'Wanted' },
  { key: 'ready', header: 'Ready', render: (row) => row.ready ?? '—' },
  { key: 'available', header: 'Available', render: (row) => row.available ?? '—' },
]

/** The replicas and pods of a project. With `optional` it only appears when Kubernetes reports them. */
export default function ProjectWorkloads({ projectId, reload = 0, optional = false }) {
  const [snapshot] = usePollingSnapshot(`/monitoring/projects/${projectId}/workloads`, reload)
  const mode = snapshot?.mode || 'loading'
  if (optional && mode !== 'live') return null
  const { pods = [], controllers = [], truncated } = snapshot || {}
  const empty = (kind) => (mode === 'unavailable' ? `The ${kind} cannot be read from the cluster right now.` : `Kubernetes reports no ${kind} for this project.`)

  return (
    <section aria-labelledby="workloads-title" className="grid gap-4">
      <div>
        <h2 id="workloads-title" className="page-section-title">Workloads</h2>
        <p className="page-description">Replicas and pods as Kubernetes reports them, whatever Git says.</p>
      </div>
      {truncated && <Notice tone="warning">Only the first 200 of each kind are listed.</Notice>}
      <Card>
        <CardHeader heading="h3" title="Deployments and StatefulSets" />
        <CardContent>
          <Table label="Deployments and StatefulSets" columns={controllerColumns} data={controllers} loading={mode === 'loading'} emptyMessage={empty('deployments or StatefulSets')} />
        </CardContent>
      </Card>
      <Card>
        <CardHeader heading="h3" title="Pods" />
        <CardContent>
          <Table label="Pods" columns={podColumns} data={pods} loading={mode === 'loading'} emptyMessage={empty('pods')} />
        </CardContent>
      </Card>
    </section>
  )
}
