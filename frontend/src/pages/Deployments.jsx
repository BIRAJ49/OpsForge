import { Bot, RotateCcw, ScrollText } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Button, ButtonLink } from '../components/ui/Button'
import { Card, CardHeader, CardContent } from '../components/ui/Card'
import { StatusBadge } from '../components/ui/StatusBadge'
import { Table } from '../components/ui/Table'
import { DashboardMetric, DataSource, StatStrip } from '../components/ui/DashboardPanels'
import { api, unwrap, apiErrorMessage } from '../services/api'

export default function Deployments() {
  const [rows, setRows] = useState([])
  const [message, setMessage] = useState('')
  const [source, setSource] = useState('loading')

  useEffect(() => {
    async function loadDeployments() {
      try {
        const projects = unwrap(await api.get('/projects'))
        const all = []
        for (const project of projects) {
          const projectDeployments = unwrap(await api.get(`/projects/${project.id}/deployments`))
          all.push(...projectDeployments.map((deployment) => ({
            id: deployment.id,
            projectId: project.id,
            name: project.name,
            image: deployment.git_revision ? `Git • ${deployment.git_revision.slice(0, 12)}` : `${deployment.image_name}:${deployment.image_tag}`,
            environment: deployment.environment,
            status: deployment.status,
            replicas: deployment.git_revision ? 'Git-managed' : deployment.replicas,
            deployedAt: deployment.deployed_at,
            lastDeployment: deployment.deployed_at ? new Date(deployment.deployed_at).toLocaleString() : 'Pending',
          })))
        }
        setRows(all.toSorted((a, b) => (Date.parse(b.deployedAt) || 0) - (Date.parse(a.deployedAt) || 0)))
        setSource('api')
      } catch (error) {
        setSource('unavailable')
        setMessage(apiErrorMessage(error, 'Could not load deployments'))
      }
    }
    void loadDeployments()
  }, [])

  async function deploymentAction(row, action) {
    if (!row.id) return
    try {
      const data = unwrap(await api.post(`/deployments/${row.id}/${action}`))
      setRows(current => current.map(item => item.id === row.id ? { ...item, status: data.status, deployedAt: data.deployed_at, lastDeployment: data.deployed_at ? new Date(data.deployed_at).toLocaleString() : 'Pending' } : item))
      setMessage(`Rollout status: ${data.status}`)
    } catch (error) {
      setMessage(apiErrorMessage(error, `Could not ${action} deployment`))
    }
  }

  let emptyMessage = 'No deployments recorded'
  if (source === 'loading') emptyMessage = 'Loading deployments…'
  if (source === 'unavailable') emptyMessage = 'Deployments are unavailable'

  const columns = [
    { key: 'name', header: 'Deployment name', render: (row) => <span className="font-medium text-slate-100">{row.name}</span> },
    { key: 'image', header: 'Image / Git revision' },
    { key: 'environment', header: 'Environment', className: 'forge-table-environment' },
    { key: 'status', header: 'Status', render: (row) => <StatusBadge status={row.status} /> },
    { key: 'replicas', header: 'Replicas' },
    { key: 'lastDeployment', header: 'Last deployment' },
    {
      key: 'actions',
      header: 'Actions',
      render: (row) => (
        <div className="flex flex-wrap gap-2">
          <ButtonLink to="/app/gitops" size="sm" variant="secondary">GitOps</ButtonLink>
          <Button size="sm" variant="secondary" icon={RotateCcw} onClick={() => deploymentAction(row, 'refresh')}>Check rollout</Button>
          <ButtonLink to={`/app/opsmind?project=${row.projectId}&source=deployments&record=${row.id}`} size="sm" variant="secondary" icon={Bot}>Ask OpsMind</ButtonLink>
          <ButtonLink to="/app/logs" size="sm" variant="ghost" icon={ScrollText}>Open logs</ButtonLink>
        </div>
      ),
    },
  ]

  return (
    <div className="space-y-6">
      <header className="page-intro mb-0"><div><h1 className="page-title">Deployments</h1><p className="page-description">Release state, image versions, and self-healing actions.</p></div><DataSource source={source} /></header>
      <StatStrip label="Deployment summary">
        <DashboardMetric label="Deployments" value={source === 'api' ? rows.length : '—'} />
        <DashboardMetric label="Environments" value={source === 'api' ? new Set(rows.map(row => row.environment).filter(Boolean)).size : '—'} />
        <DashboardMetric label="Verified healthy rollouts" value={source === 'api' ? rows.filter(row => row.status === 'healthy').length : '—'} />
      </StatStrip>
      <Card>
        <CardHeader title="Release inventory" />
        <CardContent>
          {message ? <div className="mb-4 rounded-md border border-cyan-400/30 bg-cyan-400/10 p-3 text-sm text-cyan-100">{message}</div> : null}
          <Table columns={columns} data={rows} emptyMessage={emptyMessage} loading={source === 'loading'} loadingLabel="Loading deployments…" />
        </CardContent>
      </Card>
      <Card>
        <CardHeader title="Deployment timeline" description="Most recent recorded deployments across environments." />
        <CardContent>
          <ul className="dashboard-activity">
            {rows.filter(row => row.deployedAt).slice(0, 10).map(row => (
              <li key={row.id}><div className="min-w-0"><strong>{row.name}</strong><p className="text-sm text-slate-400 break-all">{row.image} · {row.environment}</p></div><StatusBadge status={row.status} /><time className="dashboard-activity-time" dateTime={row.deployedAt}>{row.lastDeployment}</time></li>
            ))}
          </ul>
          {!rows.some(row => row.deployedAt) && <p className="text-sm text-slate-400">No recorded rollout events.</p>}
        </CardContent>
      </Card>
    </div>
  )
}
