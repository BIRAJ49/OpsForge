import { RefreshCw, RotateCw } from 'lucide-react'
import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { AskOpsMind } from '../components/AskOpsMind'
import { githubProblem } from '../components/githubProblem'
import { Registration } from '../components/gitops/Registration'
import { SyncHistory } from '../components/gitops/SyncHistory'
import { ProjectMissing, ProjectSelect } from '../components/ProjectSelect'
import { Button } from '../components/ui/Button'
import { Card, CardContent, CardHeader } from '../components/ui/Card'
import { Commit } from '../components/ui/Commit'
import { confirmAction } from '../components/ui/confirm'
import { DashboardMetric, StatStrip } from '../components/ui/DashboardPanels'
import { FactGrid } from '../components/ui/FactGrid'
import { Notice } from '../components/ui/Notice'
import { PanelError } from '../components/ui/PanelState'
import { StatusBadge } from '../components/ui/StatusBadge'
import { Table } from '../components/ui/Table'
import { Time } from '../components/ui/Time'
import { useLoad } from '../hooks/useLoad'
import { useProjectChoice } from '../hooks/useProjectChoice'
import { api, apiErrorMessage, clusterErrorMessage, unwrap } from '../services/api'
import { repositoryName } from '../utils/format'
import { deploymentFolder } from '../utils/gitops'
import { isPullRequestUrl, pullRequestNumber } from '../utils/links'
import { loadProjects } from '../utils/projects'
import { statusLabel, statusTone } from '../utils/status'
import ProposeChange from './ProposeChange'
import { whenVisible } from '../utils/whenVisible'

const requestLabels = {
  registration: 'Register application',
  sync: 'Sync',
  retry: 'Retry sync',
  'rollback proposal': 'Roll back',
  'image proposal': 'Change the image',
  'scale proposal': 'Change the replicas',
}

function Metrics({ status = {}, loading }) {
  return (
    <StatStrip label="GitOps status" loading={loading}>
      <DashboardMetric label="Sync with Git" loading={loading} value={statusLabel(status.sync_status)} tone={statusTone(status.sync_status)} />
      <DashboardMetric label="Health" loading={loading} value={statusLabel(status.health_status)} tone={statusTone(status.health_status)} />
      <DashboardMetric label="Last sync" loading={loading} value={status.operation_phase ? statusLabel(status.operation_phase) : 'None yet'} tone={statusTone(status.operation_phase)} detail={status.last_sync_time && <Time value={status.last_sync_time} />} />
      <DashboardMetric label="Last synced commit" loading={loading} value={status.last_synced_revision?.slice(0, 12) || 'None yet'} />
    </StatStrip>
  )
}

function Source({ status, onSync, onCompare, onRetry }) {
  const readOnly = status.scope_type === 'legacy'
  const failed = ['Failed', 'Error'].includes(status.operation_phase)
  const { repo_url: repository, operation_active: active } = status
  return (
    <Card>
      <CardHeader
        title="Source and destination"
        description="Argo CD compares this folder with the cluster and deploys the difference."
        action={!readOnly && (
          <div className="flex flex-wrap gap-2">
            <Button variant="secondary" icon={RotateCw} onClick={onCompare}>Compare with Git</Button>
            {failed && <Button variant="secondary" disabled={active} onClick={onRetry}>Retry sync</Button>}
            <Button icon={RefreshCw} loading={active} onClick={onSync}>Sync now</Button>
          </div>
        )}
      />
      <CardContent>
        <FactGrid items={[
          ['Repository', repository ? <a key="repository" className="text-link" href={repository} target="_blank" rel="noreferrer">{repositoryName(repository)}</a> : 'Not set'],
          ['Branch', status.target_revision || 'Not set'],
          ['Folder', status.path || 'Not set'],
          ['Commit in Git', <Commit key="commit" sha={status.current_revision} repository={repository} missing="Not read yet" />],
          ['Namespace', status.destination_namespace || status.namespace || 'Not set'],
          ['Application in Argo CD', status.app_name],
          ['Automatic sync', status.auto_sync ? 'On' : 'Off'],
        ]} />
        {readOnly && <p className="mt-4 text-sm text-slate-400">This project is older than the separate namespaces that every deployment needs now. You can look at it here, but not change it.</p>}
      </CardContent>
    </Card>
  )
}

function Requests({ data, loading, problem, retry, repository }) {
  const columns = [
    { key: 'kind', header: 'Request', render: (row) => requestLabels[row.kind] || statusLabel(row.kind) },
    { key: 'status', header: 'Answer', render: (row) => <StatusBadge status={row.status} /> },
    { key: 'revision', header: 'Commit', render: (row) => <Commit sha={row.revision} repository={repository} missing="—" /> },
    { key: 'created_at', header: 'When', render: (row) => <Time value={row.created_at} /> },
    { key: 'pull_request_url', header: 'Pull request', render: (row) => (isPullRequestUrl(row.pull_request_url) ? <a href={row.pull_request_url} target="_blank" rel="noreferrer" className="text-link">#{pullRequestNumber(row.pull_request_url)}</a> : '—') },
  ]
  return (
    <Card>
      <CardHeader title="Your requests" description="What was asked for in OpsForge and how it was answered. The result of a sync is in the history above." />
      <CardContent>
        {problem && <PanelError onRetry={retry}>{problem}</PanelError>}
        {(data || !problem) && <Table label="Your requests" columns={columns} data={data || []} loading={loading} emptyMessage="Nothing has been requested yet." />}
      </CardContent>
    </Card>
  )
}

const applicationColumns = [
  { key: 'app_name', header: 'Application', render: (row) => <Link className="text-link" to={`/app/gitops?project=${row.project_id}`}>{row.app_name}</Link> },
  { key: 'sync_status', header: 'Sync', render: (row) => <StatusBadge status={row.sync_status} /> },
  { key: 'health_status', header: 'Health', render: (row) => <StatusBadge status={row.health_status} /> },
  { key: 'repo_url', header: 'Repository', render: (row) => (row.repo_url ? `${repositoryName(row.repo_url)}, folder ${row.path}` : 'Not set') },
]

async function loadApplications() {
  return unwrap(await api.get('/gitops/applications')).items || []
}

function OtherApplications({ projectId }) {
  const { data = [] } = useLoad(loadApplications, '')
  const others = data.filter((application) => String(application.project_id) !== String(projectId))
  if (!others.length) return null
  return (
    <Card>
      <CardHeader title="Your other applications" description="Everything else of yours that Argo CD deploys." />
      <CardContent><Table label="Your other applications" columns={applicationColumns} data={others.map((application) => ({ ...application, id: application.app_name }))} /></CardContent>
    </Card>
  )
}

/* A request is answered at once, but Argo CD needs a while. So the page looks again every few seconds. */
const lookAgain = 5000
const looks = 12

function PullRequestNotice({ url, children }) {
  const link = isPullRequestUrl(url) && <><a className="text-link" href={url} target="_blank" rel="noreferrer">Review pull request #{pullRequestNumber(url)} on GitHub</a>. </>
  return <>{children} {link}Nothing changes in the cluster before you merge it. After that, follow it on the <Link className="text-link" to="/app/deployments">Deployments page</Link>.</>
}

function ProjectGitOps({ project, projects }) {
  const request = useCallback(async () => {
    const [status, history] = await Promise.all(['status', 'history'].map((part) => api.get(`/projects/${project.id}/gitops/${part}`)))
    return { status: unwrap(status), history: unwrap(history) }
  }, [project.id])
  const { data, loading, problem, answers, retry, refresh } = useLoad(request, 'The GitOps status could not be loaded. Check your connection, then try again.', clusterErrorMessage)
  const loadRequests = useCallback(async () => unwrap(await api.get(`/projects/${project.id}/gitops/operations`)), [project.id])
  const requests = useLoad(loadRequests, 'Your earlier requests could not be loaded.')
  const [notice, setNotice] = useState(null)
  const [following, setFollowing] = useState(0)
  const { status, history = [] } = data || {}
  const { registered, operation_active: active } = status || {}

  useEffect(() => {
    if (!data || !(following || active)) return undefined
    return whenVisible(() => {
      setFollowing((left) => Math.max(0, left - 1))
      refresh()
    }, lookAgain)
  }, [data, answers, following, active, refresh])

  async function send(path, { params, done, failed, describe = clusterErrorMessage }) {
    setNotice(null)
    try {
      await api.post(`/projects/${project.id}/gitops/${path}`, null, { params })
      setNotice({ tone: 'success', text: done })
      setFollowing(looks)
    } catch (error) {
      setNotice({ tone: 'error', text: githubProblem(error, failed, describe) })
    }
    refresh()
    requests.refresh()
  }

  const sync = () => send('sync', { done: 'Sync requested. The result appears here as soon as Argo CD is done.', failed: 'The sync could not be started. Try again in a moment.' })
  const compare = () => send('refresh', { done: 'Argo CD is comparing the cluster with Git again. The result appears here in a moment.', failed: 'The comparison could not be started. Try again in a moment.' })

  async function retrySync() {
    const confirmed = await confirmAction({ title: 'Retry the sync?', text: `Argo CD then tries again to deploy the latest commit of the branch ${status.target_revision}.`, action: 'Retry sync' })
    if (confirmed) await send('retry', { params: { confirmed: true }, done: 'Retry requested. The result appears here as soon as Argo CD is done.', failed: 'The retry could not be started. Try again in a moment.' })
  }

  async function register() {
    const path = deploymentFolder(project)
    const repository = repositoryName(project.github_repo_url)
    const confirmed = await confirmAction({ title: `Register ${project.name}?`, text: `Argo CD may deploy the folder ${path} of ${repository} to the cluster right away.`, action: 'Register application' })
    if (!confirmed) return
    const branch = status.target_revision
    const reasons = {
      CONFLICT: `Argo CD cannot use ${repository}. The repository has to be public, and its branch ${branch} needs the folder ${path} with the generated files.`,
      GITHUB_DEPLOYMENT_BRANCH_MISSING: `${repository} has no branch ${branch}, and OpsForge only deploys that one. Rename the default branch of the repository to ${branch} on GitHub, then register again.`,
    }
    const describe = (error, fallback) => reasons[error.response?.data?.error_code] ?? clusterErrorMessage(error, fallback)
    await send('application', { params: { path }, done: 'Registered. Argo CD now reads the repository, and the result appears here in a moment.', failed: 'The application could not be registered. Try again in a moment.', describe })
  }

  function proposed(text) {
    return ({ pull_request_url: url }) => {
      setNotice({ tone: 'success', text: <PullRequestNotice url={url}>{text}</PullRequestNotice> })
      requests.refresh()
    }
  }

  return (
    <>
      {notice && <Notice tone={notice.tone} onClose={() => setNotice(null)}>{notice.text}</Notice>}
      {problem && <PanelError onRetry={retry}>{problem}</PanelError>}
      {status?.failure_reason && <Notice tone="warning">{status.failure_reason}. The files in Git and the logs of the project show why.</Notice>}
      {(loading || registered) && <Metrics status={status} loading={loading} />}
      {status && !registered && <Registration project={project} status={status} onRegister={register} />}
      {registered && (
        <>
          <Source status={status} onSync={sync} onCompare={compare} onRetry={retrySync} />
          <Card>
            <CardHeader
              title="Change an image or the replicas"
              description={`This opens a pull request in your repository. ${status.auto_sync ? 'Argo CD deploys it after you merge it.' : 'After you merge it, choose “Sync now” to deploy it.'}`}
              action={<ProposeChange projects={projects} projectId={project.id} disabled={status.scope_type === 'legacy' || active} onCreated={proposed('Change proposed.')} />}
            />
          </Card>
          <SyncHistory projectId={project.id} status={status} history={history} loading={loading} onProposed={proposed('Rollback proposed.')} />
        </>
      )}
      {(registered || requests.data?.length > 0) && <Requests {...requests} repository={status?.repo_url} />}
    </>
  )
}

const description = 'How your projects get to the cluster: Argo CD deploys what is in your repository and keeps both the same.'

export default function GitOps() {
  const projects = useLoad(loadProjects, 'The projects could not be loaded. Check your connection, then try again.', apiErrorMessage)
  const [project, choose] = useProjectChoice(projects.data)
  const [revision, setRevision] = useState(0)

  return (
    <div className="dashboard">
      <header className="page-intro mb-0">
        <div>
          <h1 className="page-title">GitOps</h1>
          <p className="page-description">{description}</p>
        </div>
        <AskOpsMind projectId={project?.id} source="gitops" loading={projects.loading} />
      </header>
      {projects.data?.length !== 0 && (
        <div className="page-actions">
          <ProjectSelect {...projects} project={project} onChoose={choose} />
          <Button variant="secondary" icon={RefreshCw} disabled={!project} onClick={() => setRevision(revision + 1)}>Reload</Button>
        </div>
      )}
      <ProjectMissing {...projects} project={project} />
      {project && <ProjectGitOps key={`${project.id}:${revision}`} project={project} projects={projects.data} />}
      {project && <OtherApplications projectId={project.id} />}
    </div>
  )
}
