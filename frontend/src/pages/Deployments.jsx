import { Bot, GitPullRequest, RotateCcw, ScrollText } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Button, ButtonLink } from '../components/ui/Button'
import { Card, CardHeader, CardContent } from '../components/ui/Card'
import { Modal } from '../components/ui/Modal'
import { StatusBadge } from '../components/ui/StatusBadge'
import { Table } from '../components/ui/Table'
import { DashboardMetric, DataSource, StatStrip } from '../components/ui/DashboardPanels'
import { api, unwrap, apiErrorMessage } from '../services/api'
import { isPullRequestUrl } from '../utils/links'
import ProposeChangeForm from './ProposeChangeForm'

const settledStatuses = new Set(['healthy', 'failed', 'closed', 'superseded', 'rejected'])
const statusHelp = {
  sync_requested: 'Argo CD accepted the request. Check the rollout for the result.',
  pull_request_created: 'Merge the pull request in GitHub to deploy this change.',
  awaiting_sync: 'Merged. Argo CD has not picked up this commit yet.',
  progressing: 'Argo CD is rolling out this commit.',
  healthy: 'Argo CD reports this exact commit as synced and healthy.',
  failed: 'Argo CD could not sync this commit. See the GitOps page for the reason.',
  superseded: 'A newer commit replaced this one before it was verified.',
  closed: 'The pull request was closed without merging.',
  not_confirmed: 'The result could not be confirmed. See the GitOps page for the current state.',
  rejected: 'Argo CD refused the request.',
}

function describeChange(deployment) {
  const summary = deployment.change_summary
  if (summary) return summary.charAt(0).toUpperCase() + summary.slice(1)
  return deployment.git_revision ? 'Deploy the reviewed Git state' : `${deployment.image_name}:${deployment.image_tag}`
}

function toRow(deployment, project) {
  return {
    id: deployment.id,
    projectId: project.id,
    name: project.name,
    change: describeChange(deployment),
    revision: deployment.git_revision?.slice(0, 12),
    pullRequest: isPullRequestUrl(deployment.pull_request_url) ? deployment.pull_request_url : null,
    environment: deployment.environment,
    status: deployment.status,
    statusLabel: deployment.status.replaceAll('_', ' '),
    deployedAt: deployment.deployed_at,
    verified: deployment.deployed_at ? new Date(deployment.deployed_at).toLocaleString() : 'Not verified',
  }
}

function newestFirst(rows) {
  return rows.toSorted((a, b) => b.id - a.id)
}

function RolloutStatus({ row }) {
  return (
    <div className="space-y-1.5">
      <StatusBadge status={row.statusLabel} />
      {statusHelp[row.status] && <p className="max-w-xs text-xs text-slate-400">{statusHelp[row.status]}</p>}
      {row.pullRequest && <a className="inline-block text-xs text-cyan-200 underline" href={row.pullRequest} target="_blank" rel="noreferrer">Pull request #{row.pullRequest.split('/').at(-1)}</a>}
    </div>
  )
}

function RowActions({ row, onRefresh }) {
  return (
    <div className="flex flex-wrap gap-2">
      {!settledStatuses.has(row.status) && <Button size="sm" variant="secondary" icon={RotateCcw} onClick={() => onRefresh(row)}>Check rollout</Button>}
      <ButtonLink to={`/app/gitops?project=${row.projectId}`} size="sm" variant="secondary">GitOps</ButtonLink>
      <ButtonLink to={`/app/opsmind?project=${row.projectId}&source=deployments&record=${row.id}`} size="sm" variant="secondary" icon={Bot}>Ask OpsMind</ButtonLink>
      <ButtonLink to="/app/logs" size="sm" variant="ghost" icon={ScrollText}>Open logs</ButtonLink>
    </div>
  )
}

function Timeline({ rows }) {
  const events = rows.filter(row => row.deployedAt).toSorted((a, b) => Date.parse(b.deployedAt) - Date.parse(a.deployedAt))
  if (!events.length) return <p className="text-sm text-slate-400">No recorded rollout events.</p>
  return (
    <ul className="dashboard-activity">
      {events.slice(0, 10).map(row => (
        <li key={row.id}><div className="min-w-0"><strong>{row.name}</strong><p className="break-all text-sm text-slate-400">{row.change} · {row.environment}</p></div><StatusBadge status={row.statusLabel} /><time className="dashboard-activity-time" dateTime={row.deployedAt}>{row.verified}</time></li>
      ))}
    </ul>
  )
}

const emptyMessages = {
  loading: 'Loading deployments…',
  unavailable: 'Deployments are unavailable',
}

export default function Deployments() {
  const [projects, setProjects] = useState([])
  const [rows, setRows] = useState([])
  const [message, setMessage] = useState('')
  const [source, setSource] = useState('loading')
  const [proposing, setProposing] = useState(false)

  useEffect(() => {
    async function loadDeployments() {
      try {
        const loaded = unwrap(await api.get('/projects'))
        const all = []
        for (const project of loaded) {
          const deployments = unwrap(await api.get(`/projects/${project.id}/deployments`))
          all.push(...deployments.map(deployment => toRow(deployment, project)))
        }
        setProjects(loaded)
        setRows(newestFirst(all))
        setSource('api')
      } catch (error) {
        setSource('unavailable')
        setMessage(apiErrorMessage(error, 'Could not load deployments'))
      }
    }
    void loadDeployments()
  }, [])

  function record(deployment) {
    const project = projects.find(item => item.id === deployment.project_id)
    setRows(current => newestFirst([...current.filter(row => row.id !== deployment.id), toRow(deployment, project)]))
  }

  async function refresh(row) {
    try {
      const deployment = unwrap(await api.post(`/deployments/${row.id}/refresh`))
      record(deployment)
      setMessage(`Rollout status: ${deployment.status.replaceAll('_', ' ')}`)
    } catch (error) {
      setMessage(apiErrorMessage(error, 'Could not refresh deployment'))
    }
  }

  function proposed(deployment) {
    record(deployment)
    setProposing(false)
    setMessage('Pull request created. Review and merge it in GitHub, then check the rollout here.')
  }

  const columns = [
    { key: 'name', header: 'Project', render: row => <span className="font-medium text-slate-100">{row.name}</span> },
    { key: 'change', header: 'Change', render: row => <><p>{row.change}</p>{row.revision && <p className="mt-1 whitespace-nowrap font-mono text-xs text-slate-400">Commit {row.revision}</p>}</> },
    { key: 'environment', header: 'Environment', className: 'forge-table-environment' },
    { key: 'status', header: 'Status', render: row => <RolloutStatus row={row} /> },
    { key: 'verified', header: 'Last verified' },
    { key: 'actions', header: 'Actions', render: row => <RowActions row={row} onRefresh={refresh} /> },
  ]
  const ready = source === 'api'

  return (
    <div className="space-y-6">
      <header className="page-intro">
        <div><h1 className="page-title">Deployments</h1><p className="page-description">Propose image and replica changes, and follow each one until Argo CD confirms it.</p></div>
        <div className="page-actions">
          <DataSource source={source} />
          <Button icon={GitPullRequest} disabled={!projects.length} onClick={() => setProposing(true)}>Propose a change</Button>
        </div>
      </header>
      <StatStrip label="Deployment summary">
        <DashboardMetric label="Deployments" value={ready ? rows.length : '—'} />
        <DashboardMetric label="Environments" value={ready ? new Set(rows.map(row => row.environment).filter(Boolean)).size : '—'} />
        <DashboardMetric label="Verified healthy rollouts" value={ready ? rows.filter(row => row.status === 'healthy').length : '—'} />
      </StatStrip>
      <Card>
        <CardHeader title="Release inventory" description="To restore an earlier version, preview a rollback on the GitOps page. Its pull request appears here too." />
        <CardContent>
          <output className={message ? 'mb-4 block rounded-md border border-cyan-400/30 bg-cyan-400/10 p-3 text-sm text-cyan-100' : ''}>{message}</output>
          <Table label="Release inventory" columns={columns} data={rows} emptyMessage={emptyMessages[source] || 'No deployments recorded'} loading={source === 'loading'} loadingLabel="Loading deployments…" />
        </CardContent>
      </Card>
      <Card>
        <CardHeader title="Deployment timeline" description="The latest rollouts with a recorded result, across environments." />
        <CardContent><Timeline rows={rows} /></CardContent>
      </Card>
      <Modal open={proposing} title="Propose a change" onClose={() => setProposing(false)}>
        <ProposeChangeForm projects={projects} onCreated={proposed} />
      </Modal>
    </div>
  )
}
