import { useEffect, useState } from 'react'
import { Card, CardHeader, CardContent } from '../ui/Card'
import { DataSource } from '../ui/DashboardPanels'
import { StatusBadge } from '../ui/StatusBadge'
import { Table } from '../ui/Table'
import { api, unwrap } from '../../services/api'

const podColumns = [
  { key: 'name', header: 'Pod' },
  { key: 'state', header: 'State', render: row => <StatusBadge status={row.state} /> },
  { key: 'ready', header: 'Readiness', render: row => row.ready ? 'Ready' : 'Not ready' },
  { key: 'restarts', header: 'Restarts', render: row => row.restarts ?? '—' },
]

const controllerColumns = [
  { key: 'kind', header: 'Kind' },
  { key: 'name', header: 'Workload' },
  { key: 'state', header: 'State', render: row => <StatusBadge status={row.state} /> },
  { key: 'desired', header: 'Desired' },
  { key: 'ready', header: 'Ready', render: row => row.ready ?? '—' },
  { key: 'available', header: 'Available', render: row => row.available ?? '—' },
]

function emptyWorkloads(mode, noun) {
  if (mode === 'disabled') return 'Monitoring is disabled for this project.'
  if (mode === 'unavailable') return 'Live workload observations are unavailable.'
  return `No ${noun} reported in this project namespace.`
}

function useWorkloadSnapshot(projectId, reload) {
  const [snapshot, setSnapshot] = useState(null)

  useEffect(() => {
    const controller = new AbortController()
    let running = false

    async function load() {
      if (running) return
      running = true
      try {
        const next = unwrap(await api.get(`/monitoring/projects/${projectId}/workloads`, { signal: controller.signal }))
        if (!controller.signal.aborted) setSnapshot(next)
      } catch {
        if (!controller.signal.aborted) setSnapshot({ mode: 'unavailable' })
      } finally {
        running = false
      }
    }

    void load()
    const timer = window.setInterval(load, 30_000)
    return () => {
      controller.abort()
      window.clearInterval(timer)
    }
  }, [projectId, reload])
  return snapshot
}

export default function ProjectWorkloads({ projectId, reload }) {
  const snapshot = useWorkloadSnapshot(projectId, reload)
  const mode = snapshot?.mode || 'loading'
  const pods = snapshot?.pods || []
  const controllers = snapshot?.controllers || []
  return <section aria-label="Project workload availability" className="space-y-4">
    <header className="page-intro mb-0">
      <div><h2 className="text-lg font-semibold">Workload availability</h2><p className="page-description">Kubernetes readiness and replica observations, independent of Git sync status.</p></div>
      <DataSource source={mode} />
    </header>
    {snapshot?.truncated && <p role="alert" className="text-sm text-amber-200">The workload inventory is limited to the first 200 items per kind. Counts are not namespace totals.</p>}
    <Card>
      <CardHeader title="Deployment and StatefulSet replicas" />
      <CardContent>
        <Table label="Workload replicas" columns={controllerColumns} data={controllers} loading={mode === 'loading'} emptyMessage={emptyWorkloads(mode, 'deployments or StatefulSets')} />
      </CardContent>
    </Card>
    <Card>
      <CardHeader title="Pod health" />
      <CardContent>
        <Table label="Project pods" columns={podColumns} data={pods} loading={mode === 'loading'} emptyMessage={emptyWorkloads(mode, 'pods')} />
      </CardContent>
    </Card>
    {snapshot?.observed_at && <p className="text-xs text-slate-400">Observed at {new Date(snapshot.observed_at).toLocaleString()}.</p>}
  </section>
}
