import { Bot, FileText, History, ShieldAlert } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { PodDrawer } from '../components/kubernetes/PodDrawer'
import { ProblemCheck } from '../components/kubernetes/ProblemCheck'
import { Button, ButtonLink } from '../components/ui/Button'
import { Card, CardContent, CardHeader } from '../components/ui/Card'
import { DashboardMetric, StatStrip } from '../components/ui/DashboardPanels'
import { Notice } from '../components/ui/Notice'
import { PanelError } from '../components/ui/PanelState'
import { StatusBadge } from '../components/ui/StatusBadge'
import { Table } from '../components/ui/Table'
import { WorkloadMap } from '../components/ui/WorkloadMap'
import { useLoad } from '../hooks/useLoad'
import { api, clusterErrorMessage, unwrap } from '../services/api'
import { loadProjects } from '../utils/projects'
import { podKey } from '../utils/workloadStatus'

const kinds = [
  ['pods', 'Pods'],
  ['deployments', 'Deployments'],
  ['services', 'Services'],
  ['ingress', 'Ingresses'],
  ['configmaps', 'ConfigMaps'],
  ['hpa', 'Autoscalers'],
]

async function loadKind(kind) {
  return unwrap(await api.get(`/kubernetes/${kind}`)).items || []
}

/** Without the list of projects, their namespaces have to do as names. */
async function loadCluster() {
  const [projects, pods, ...others] = await Promise.all([
    loadProjects().catch(() => []),
    loadKind('pods'),
    // The page is about the pods. Of the rest it only shows how many there are.
    ...kinds.slice(1).map(([kind]) => loadKind(kind).catch(() => null)),
  ])
  return {
    projects,
    counts: [pods, ...others].map((items) => items?.length),
    pods: pods.map((pod) => ({ ...pod, id: podKey(pod) })),
  }
}

function podColumns(nameOf, onOpen) {
  return [
    { key: 'name', header: 'Pod', render: (row) => <code className="wrap-anywhere text-slate-100">{row.name}</code> },
    { key: 'namespace', header: 'Project', render: (row) => <span title={row.namespace}>{nameOf(row.namespace)}</span> },
    { key: 'status', header: 'Status', render: (row) => <StatusBadge status={row.status} /> },
    { key: 'ready', header: 'Ready', render: (row) => row.ready || '—' },
    { key: 'restarts', header: 'Restarts', render: (row) => row.restarts ?? 0 },
    { key: 'age', header: 'Age', render: (row) => row.age || '—' },
    {
      key: 'actions', header: 'Actions',
      render: (row) => (
        <div className="flex flex-wrap gap-2">
          <Button size="sm" variant="secondary" icon={FileText} onClick={() => onOpen(row, 'logs')}>Logs</Button>
          <Button size="sm" variant="ghost" icon={History} onClick={() => onOpen(row, 'events')}>Events</Button>
        </div>
      ),
    },
  ]
}

export default function Kubernetes() {
  const { data: cluster, loading, problem, retry } = useLoad(loadCluster, 'The cluster could not be read. Check your connection, then try again.', clusterErrorMessage)
  const { projects = [] } = cluster || {}
  const [check, setCheck] = useState(null)
  const [checkProblem, setCheckProblem] = useState('')
  const [opened, setOpened] = useState({ pod: null, view: 'logs' })
  const empty = cluster?.counts.every((count) => count === 0)

  // Older projects can share a namespace, and then there is no single owner to act for.
  function ownerOf(namespace) {
    const owners = projects.filter((project) => project.namespace === namespace)
    return owners.length === 1 ? owners[0] : undefined
  }

  const nameOf = (namespace) => ownerOf(namespace)?.name || namespace
  const open = (pod, view) => setOpened({ pod, view })

  async function checkPods() {
    setCheckProblem('')
    try {
      setCheck(unwrap(await api.post('/kubernetes/incidents/analyze')))
    } catch (error) {
      setCheckProblem(clusterErrorMessage(error, 'The pods could not be checked. Try again in a moment.'))
    }
  }

  return (
    <div className="dashboard">
      <header className="page-intro mb-0">
        <div>
          <h1 className="page-title">Kubernetes</h1>
          <p className="page-description">The pods of your projects and what belongs to them, read from the cluster.</p>
        </div>
        <div className="page-actions">
          <ButtonLink to="/app/opsmind?source=kubernetes" variant="secondary" icon={Bot}>Ask OpsMind</ButtonLink>
          <Button icon={ShieldAlert} disabled={!cluster || empty} onClick={checkPods}>Check for problems</Button>
        </div>
      </header>
      {problem && <PanelError onRetry={retry}>{problem}</PanelError>}
      {checkProblem && <Notice tone="error" onClose={() => setCheckProblem('')}>{checkProblem}</Notice>}
      {empty && (
        <div className="ruled-panel ruled-panel-empty">
          <p>None of your projects runs in the cluster yet. Register one on the <Link to="/app/gitops">GitOps page</Link>, and Argo CD deploys it.</p>
        </div>
      )}
      {!problem && !empty && (
        <>
          <StatStrip label="Cluster resources" loading={loading}>
            {kinds.map(([kind, label], index) => <DashboardMetric key={kind} label={label} loading={loading} value={cluster?.counts[index]} />)}
          </StatStrip>
          {check && <ProblemCheck result={check} ownerOf={ownerOf} />}
          <WorkloadMap pods={cluster?.pods || []} loading={loading} nameOf={nameOf} onInspect={(pod) => open(pod, 'logs')} />
          <Card>
            <CardHeader title="Pods" description="Open the logs to see what a pod writes, or the events to see what Kubernetes did with it." />
            <CardContent>
              <Table label="Pods" columns={podColumns(nameOf, open)} data={cluster?.pods || []} loading={loading} loadingLabel="Loading pods…" emptyMessage="No pods are running." />
            </CardContent>
          </Card>
        </>
      )}
      <PodDrawer {...opened} onView={(view) => open(opened.pod, view)} onClose={() => open(null, 'logs')} />
    </div>
  )
}
