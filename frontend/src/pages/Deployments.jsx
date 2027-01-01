import { RotateCcw, ScrollText } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { AskOpsMind } from '../components/AskOpsMind'
import { githubProblem } from '../components/githubProblem'
import { NoProjects } from '../components/ProjectPicker'
import { Button, ButtonLink } from '../components/ui/Button'
import { Card, CardContent, CardHeader } from '../components/ui/Card'
import { Commit } from '../components/ui/Commit'
import { DashboardMetric, StatStrip } from '../components/ui/DashboardPanels'
import { Notice } from '../components/ui/Notice'
import { PanelError } from '../components/ui/PanelState'
import { StatusBadge } from '../components/ui/StatusBadge'
import { Table } from '../components/ui/Table'
import { Time } from '../components/ui/Time'
import { useLoad } from '../hooks/useLoad'
import { api, clusterErrorMessage, unwrap } from '../services/api'
import { environmentLabel } from '../utils/format'
import { isPullRequestUrl, pullRequestNumber } from '../utils/links'
import { canDeploy, loadProjects } from '../utils/projects'
import { statusLabel } from '../utils/status'
import ProposeChange from './ProposeChange'

const settledStatuses = new Set(['healthy', 'failed', 'closed', 'superseded', 'rejected'])
const statusHelp = {
  sync_requested: 'Argo CD accepted the request. Check the rollout for the result.',
  pull_request_created: 'Merge the pull request on GitHub to deploy this change.',
  awaiting_sync: 'Merged. Argo CD has not picked up this commit yet.',
  progressing: 'Argo CD is rolling out this commit.',
  healthy: 'Argo CD reports exactly this commit as synced and healthy.',
  failed: 'Argo CD could not sync this commit. The GitOps page shows the reason.',
  superseded: 'A newer commit replaced this one before it was confirmed.',
  closed: 'The pull request was closed without merging.',
  not_confirmed: 'The result could not be confirmed. The GitOps page shows the current state.',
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
    repository: project.github_repo_url,
    change: describeChange(deployment),
    revision: deployment.git_revision,
    pullRequest: isPullRequestUrl(deployment.pull_request_url) ? deployment.pull_request_url : null,
    environment: environmentLabel(deployment.environment),
    status: deployment.status,
    confirmedAt: deployment.deployed_at,
  }
}

function newestFirst(rows) {
  return rows.toSorted((a, b) => b.id - a.id)
}

async function loadDeployments() {
  const projects = await loadProjects()
  const rows = await Promise.all(projects.map(async (project) => {
    const deployments = unwrap(await api.get(`/projects/${project.id}/deployments`))
    return deployments.map((deployment) => toRow(deployment, project))
  }))
  return { projects, rows: newestFirst(rows.flat()) }
}

function RolloutStatus({ row }) {
  return (
    <div className="grid justify-items-start gap-1.5">
      <StatusBadge status={row.status} />
      {statusHelp[row.status] && <p className="max-w-xs text-sm text-slate-400">{statusHelp[row.status]}</p>}
      {row.pullRequest && <a className="text-link -my-1 py-1 text-sm" href={row.pullRequest} target="_blank" rel="noreferrer">Pull request #{pullRequestNumber(row.pullRequest)}</a>}
    </div>
  )
}

function RowActions({ row, onCheck }) {
  return (
    <div className="flex flex-wrap gap-2">
      {!settledStatuses.has(row.status) && <Button size="sm" variant="secondary" icon={RotateCcw} onClick={() => onCheck(row)}>Check rollout</Button>}
      <ButtonLink to={`/app/logs?project=${row.projectId}`} size="sm" variant="ghost" icon={ScrollText}>Logs</ButtonLink>
      <AskOpsMind projectId={row.projectId} source="deployments" record={row.id} size="sm" variant="ghost" />
    </div>
  )
}

function columnsWith(onCheck) {
  return [
    { key: 'name', header: 'Project', render: (row) => <Link className="text-link" to={`/app/gitops?project=${row.projectId}`}>{row.name}</Link> },
    { key: 'change', header: 'Change', render: (row) => <><p className="text-slate-100">{row.change}</p>{row.revision && <p className="mt-1 whitespace-nowrap text-sm">Commit <Commit sha={row.revision} repository={row.repository} /></p>}</> },
    { key: 'environment', header: 'Environment' },
    { key: 'status', header: 'Status', render: (row) => <RolloutStatus row={row} /> },
    { key: 'confirmedAt', header: 'Confirmed', render: (row) => <Time value={row.confirmedAt} missing="Not yet" /> },
    { key: 'actions', header: 'Actions', render: (row) => <RowActions row={row} onCheck={onCheck} /> },
  ]
}

function count(rows, status) {
  return rows?.filter((row) => row.status === status).length
}

function Releases({ rows, loading, onCheck }) {
  return (
    <Card>
      <CardHeader title="Release history" description="To go back to an earlier version, preview a rollback on the GitOps page. Its pull request appears here too." />
      <CardContent>
        <Table
          label="Release history" columns={columnsWith(onCheck)} data={rows || []} loading={loading} loadingLabel="Loading deployments…"
          emptyMessage={<>Nothing has been deployed yet. Register a project on the <Link className="text-link" to="/app/gitops">GitOps page</Link>, then propose a change here.</>}
        />
      </CardContent>
    </Card>
  )
}

function DeployingOff() {
  return (
    <section className="ruled-panel ruled-panel-empty" aria-labelledby="deploying-off-title">
      <h2 id="deploying-off-title" className="page-section-title mb-2">Deploying is switched off</h2>
      <p className="max-w-prose">OpsForge cannot deploy projects on this server at the moment. Push the generated files to GitHub, then deploy them from there to your own cluster.</p>
      <div><ButtonLink to="/app/projects" variant="secondary">Open projects</ButtonLink></div>
    </section>
  )
}

export default function Deployments() {
  const { data, loading, problem, retry, update } = useLoad(loadDeployments, 'The deployments could not be loaded. Check your connection, then try again.')
  const [notice, setNotice] = useState(null)
  const { projects = [], rows } = data || {}
  const deployable = projects.filter((project) => canDeploy(project))
  const off = projects.length > 0 && !deployable.length
  const showHistory = loading || (off ? rows.length > 0 : projects.length > 0)

  function record(deployment) {
    const project = projects.find((item) => item.id === deployment.project_id)
    update((now) => ({ ...now, rows: newestFirst([...now.rows.filter((row) => row.id !== deployment.id), toRow(deployment, project)]) }))
  }

  async function check(row) {
    setNotice(null)
    try {
      const deployment = unwrap(await api.post(`/deployments/${row.id}/refresh`))
      record(deployment)
      setNotice({ text: `${row.name}: ${statusLabel(deployment.status)}. ${statusHelp[deployment.status] || ''}` })
    } catch (error) {
      setNotice({ tone: 'error', text: githubProblem(error, 'The rollout could not be checked. Try again in a moment.', clusterErrorMessage) })
    }
  }

  function proposed(deployment) {
    record(deployment)
    setNotice({ tone: 'success', text: 'Pull request created. Review and merge it on GitHub, then check the rollout here.' })
  }

  return (
    <div className="dashboard">
      <header className="page-intro mb-0">
        <div>
          <h1 className="page-title">Deployments</h1>
          <p className="page-description">Propose image and replica changes, and follow each one until Argo CD confirms it.</p>
        </div>
        {!off && <ProposeChange projects={deployable} onCreated={proposed} />}
      </header>
      {notice && <Notice tone={notice.tone} onClose={() => setNotice(null)}>{notice.text}</Notice>}
      {problem && <PanelError onRetry={retry}>{problem}</PanelError>}
      {data && !projects.length && <div className="ruled-panel"><NoProjects /></div>}
      {off && <DeployingOff />}
      {showHistory && (
        <>
          <StatStrip label="Deployment summary" loading={loading}>
            <DashboardMetric label="Deployments" loading={loading} value={rows?.length} />
            <DashboardMetric label="Waiting for your merge" loading={loading} value={count(rows, 'pull_request_created')} />
            <DashboardMetric label="Confirmed healthy" loading={loading} value={count(rows, 'healthy')} />
          </StatStrip>
          <Releases rows={rows} loading={loading} onCheck={check} />
        </>
      )}
    </div>
  )
}
