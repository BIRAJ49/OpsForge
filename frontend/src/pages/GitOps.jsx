import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { Bot, GitCommitHorizontal, Plus, RefreshCw, Rocket, RotateCw } from 'lucide-react'
import { DashboardMetric, DataSource, StatStrip } from '../components/ui/DashboardPanels'
import { Button, ButtonLink } from '../components/ui/Button'
import { Card, CardHeader, CardContent } from '../components/ui/Card'
import { StatusBadge } from '../components/ui/StatusBadge'
import { Table } from '../components/ui/Table'
import { api, apiErrorMessage, unwrap } from '../services/api'

function syncTone(syncStatus) {
  if (syncStatus === 'Synced') return 'green'
  if (syncStatus === 'not_connected') return 'amber'
  return 'cyan'
}

function gitOpsMetrics(status) {
  if (!status?.registered) {
    return [
      ['Argo CD sync status', 'Not available', 'amber'],
      ['Health status', 'Unknown', 'amber'],
      ['GitOps app', 'Not selected'],
      ['Last successful sync', 'Not available'],
    ]
  }
  return [
    ['Argo CD sync status', status.sync_status, syncTone(status.sync_status)],
    ['Health status', status.health_status, status.health_status === 'Healthy' ? 'green' : 'amber'],
    ['GitOps app', status.app_name, 'cyan'],
    ['Last successful sync', status.last_synced_revision ? status.last_synced_revision.slice(0, 12) : 'Not reported', 'purple'],
  ]
}

function registrationMessage(legacy, provisioningDisabled, repoUrl) {
  if (legacy) return 'This legacy project requires migration to a dedicated namespace.'
  if (provisioningDisabled) return 'Project namespace provisioning is awaiting platform approval.'
  if (repoUrl) return 'No registered Argo CD application. Register the linked repository to enable GitOps reconciliation.'
  return 'Link a GitHub repository and push your generated manifests before registering.'
}

function RollbackReview({ message, preview, result, busy, onPropose, onCancel }) {
  return <>
    {message && <p role="alert" className="mt-3 text-sm text-amber-100">{message}</p>}
    {preview && <section className="mt-4 space-y-3 border border-slate-700 rounded-md p-4" aria-label="Rollback preview">
      <h3 className="font-semibold">Review rollback changes</h3>
      <p className="text-sm text-slate-300">Restore {preview.path}/ from {preview.revision.slice(0, 12)} onto {preview.repository} / {preview.branch} at {preview.head.slice(0, 12)}. Files outside this directory are unchanged. Review application compatibility, image availability, and repository CI before merging.</p>
      <Table columns={[{ key: 'path', header: 'File' }, { key: 'change', header: 'Change' }]} data={preview.changes || []} />
      <div className="flex flex-wrap gap-2">
        <Button disabled={busy} onClick={onPropose}>Create rollback PR</Button>
        <Button variant="secondary" disabled={busy} onClick={onCancel}>Cancel</Button>
      </div>
    </section>}
    {result?.pull_request_url && <output className="mt-3 block text-sm text-cyan-100">Rollback proposed. <a className="underline" href={result.pull_request_url} target="_blank" rel="noreferrer">Review pull request #{result.pull_request_number} on GitHub</a>. No deployment has been performed. After you merge it, follow the rollout on the <Link className="underline" to="/app/deployments">Deployments page</Link>.</output>}
  </>
}

export default function GitOps() {
  const [projects, setProjects] = useState([])
  const [project, setProject] = useState(null)
  const [status, setStatus] = useState(null)
  const [applications, setApplications] = useState([])
  const [mode, setMode] = useState('loading')
  const [history, setHistory] = useState([])
  const [operations, setOperations] = useState([])
  const [operationsAvailable, setOperationsAvailable] = useState(true)
  const [message, setMessage] = useState('')
  const [loading, setLoading] = useState(false)
  const [actionBusy, setActionBusy] = useState(false)
  const [imageTag, setImageTag] = useState('')
  const [rollbackPreview, setRollbackPreview] = useState(null)
  const [rollbackMessage, setRollbackMessage] = useState('')
  const [rollbackResult, setRollbackResult] = useState(null)
  const [rollbackBusy, setRollbackBusy] = useState(false)
  const [rollout, setRollout] = useState({ busy: false, message: '' })

  const loadGitOps = useCallback(async (selectedProjectId) => {
    setLoading(true)
    setMessage('')
    setStatus(null)
    setHistory([])
    setOperations([])
    setOperationsAvailable(true)
    setRollout({ busy: false, message: '' })
    setRollbackPreview(null)
    setRollbackResult(null)
    setRollbackMessage('')
    setImageTag('')
    setApplications([])
    try {
      const [projectResponse, appResponse] = await Promise.all([
        api.get('/projects'),
        api.get('/gitops/applications'),
      ])
      const loadedProjects = unwrap(projectResponse)
      const appPayload = unwrap(appResponse)
      const selected = selectedProjectId ? loadedProjects.find(item => String(item.id) === String(selectedProjectId)) : loadedProjects[0]
      setProjects(loadedProjects)
      setProject(selected || null)
      setApplications(appPayload.items || [])
      setMode(appPayload.mode || 'unknown')
      if (!selected) {
        if (selectedProjectId) setMessage('Requested project is not available.')
        return
      }
      const loadedStatus = unwrap(await api.get(`/projects/${selected.id}/gitops/status`))
      const loadedHistory = unwrap(await api.get(`/projects/${selected.id}/gitops/history`))
      setStatus(loadedStatus)
      setHistory(loadedHistory.map((item) => ({
        revision: item.revision,
        commit: item.revision || 'Not reported',
        status: item.status || 'Unknown',
        time: item.deployed_at || 'Not reported',
        rollbackCandidate: item.rollback_candidate === true,
      })))
      try {
        setOperations(unwrap(await api.get(`/projects/${selected.id}/gitops/operations`)))
      } catch {
        setOperationsAvailable(false)
      }
      if (appPayload.error) setMessage('Showing fallback GitOps data.')
    } catch (error) {
      setMode('unavailable')
      setMessage(apiErrorMessage(error, 'Could not load GitOps status'))
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    const timer = window.setTimeout(() => {
      void loadGitOps(new URLSearchParams(window.location.search).get('project'))
    }, 0)
    return () => window.clearTimeout(timer)
  }, [loadGitOps])

  async function syncApp() {
    if (!project || !status?.registered || actionBusy || status.operation_active) return
    setActionBusy(true)
    try {
      const result = unwrap(await api.post(`/projects/${project.id}/gitops/sync`))
      await loadGitOps(project.id)
      setMessage(result.status === 'pending' ? 'Sync requested. Check the operation status for the result.' : 'Sync unavailable')
    } catch (error) {
      setMessage(apiErrorMessage(error, 'Could not sync GitOps app'))
    } finally {
      setActionBusy(false)
    }
  }

  async function refreshApp() {
    if (!project || !status?.registered || actionBusy) return
    setActionBusy(true)
    try {
      const result = unwrap(await api.post(`/projects/${project.id}/gitops/refresh`))
      await loadGitOps(project.id)
      setMessage(result.status === 'pending' ? 'Refresh requested. Reload after Argo CD finishes reconciliation.' : 'Refresh unavailable')
    } catch (error) {
      setMessage(apiErrorMessage(error, 'Could not refresh GitOps app'))
    } finally {
      setActionBusy(false)
    }
  }

  async function registerApp() {
    if (!project?.github_repo_url || status?.registered || actionBusy || status?.scope_type === 'legacy' || status?.provisioning_enabled === false) return
    const path = project.deployment_type === 'helm' ? 'helm' : 'k8s'
    if (!confirm(`Register ${project.name} from ${project.github_repo_url}/${path}? Argo CD may automatically deploy the Git state.`)) return
    setActionBusy(true)
    try {
      const result = unwrap(await api.post(`/projects/${project.id}/gitops/application`, null, { params: { path } }))
      await loadGitOps(project.id)
      setMessage(`Application ${result.status}. GitOps sync and health will update when Argo CD reconciles it.`)
    } catch (error) {
      setMessage(apiErrorMessage(error, 'Could not register the GitOps app'))
    } finally {
      setActionBusy(false)
    }
  }

  async function retrySync() {
    if (actionBusy || status?.operation_active || !confirm('Retry synchronization of the latest desired Git state?')) return
    setActionBusy(true)
    try {
      await api.post(`/projects/${project.id}/gitops/retry`, null, { params: { confirmed: true } })
      await loadGitOps(project.id)
      setMessage('Retry requested. Check the operation status for the result.')
    } catch (error) {
      setMessage(apiErrorMessage(error, 'Could not request retry'))
    } finally {
      setActionBusy(false)
    }
  }

  async function previewRollback(row) {
    setRollbackBusy(true)
    setRollbackPreview(null)
    setRollbackResult(null)
    setRollbackMessage('')
    try {
      setRollbackPreview(unwrap(await api.get(`/projects/${project.id}/gitops/rollback-preview`, { params: { revision: row.revision } })))
    } catch (error) {
      setRollbackMessage(apiErrorMessage(error, 'Could not preview rollback'))
    } finally {
      setRollbackBusy(false)
    }
  }

  async function proposeRollback() {
    if (!rollbackPreview || rollbackBusy || !confirm('Create a GitHub pull request restoring these deployment files? Review and merge manually; this does not immediately deploy.')) return
    setRollbackBusy(true)
    setRollbackMessage('')
    try {
      const result = unwrap(await api.post(`/projects/${project.id}/gitops/rollback`, {
        revision: rollbackPreview.revision, expected_head: rollbackPreview.head,
        expected_path: rollbackPreview.path, expected_repo: rollbackPreview.repository,
        expected_branch: rollbackPreview.branch, confirmed: true,
      }))
      setRollbackPreview(null)
      setRollbackResult(result)
      try {
        setOperations(unwrap(await api.get(`/projects/${project.id}/gitops/operations`)))
        setOperationsAvailable(true)
      } catch {
        setOperationsAvailable(false)
      }
    } catch (error) {
      setRollbackMessage(apiErrorMessage(error, 'Could not create rollback pull request'))
    } finally {
      setRollbackBusy(false)
    }
  }

  async function rollOutImage(event) {
    event.preventDefault()
    const tag = imageTag.trim()
    if (!project || !tag || actionBusy || loading || legacy || rollbackBusy || !confirm(`Commit image tag ${tag} to the project's repository? This may trigger reconciliation.`)) return
    setRollout({ busy: true, message: '' })
    try {
      const result = unwrap(await api.post(`/projects/${project.id}/github/update-gitops-image`, null, { params: { image_tag: tag } }))
      const message = result.status === 'unchanged'
        ? `The manifests already use ${tag}.`
        : `Committed ${tag} to ${result.branch}. Argo CD will roll it out on its next sync.`
      setRollout({ busy: false, message })
    } catch (error) {
      setRollout({ busy: false, message: apiErrorMessage(error, 'Could not update the image tag') })
    }
  }

  const registered = status?.registered === true
  const legacy = status?.scope_type === 'legacy'
  const provisioningDisabled = status?.provisioning_enabled === false
  const busy = loading || actionBusy || rollout.busy || rollbackBusy
  const activeOperation = status?.operation_active === true
  const rollbackEnabled = status?.rollback_enabled === true && registered && !legacy
  const cards = gitOpsMetrics(status)

  return (
    <div className="space-y-6">
      <header className="page-intro mb-0">
        <div>
          <h1 className="page-title">GitOps</h1>
          <p className="page-description">Register a project's desired Git state and review Argo CD sync, health, and revision.</p>
        </div>
        <div className="page-actions">
          <DataSource source={mode} />
          {project && <ButtonLink to={`/app/opsmind?project=${project.id}&source=gitops`} variant="secondary" icon={Bot}>Ask OpsMind</ButtonLink>}
          <select
            aria-label="Select project"
            value={project?.id || ''}
            onChange={(event) => loadGitOps(event.target.value)}
            disabled={busy}
            className="h-10 rounded-md border border-slate-700 bg-slate-950 px-3 text-sm text-slate-100 outline-none focus:border-cyan-400"
          >
            {projects.length ? projects.map((item) => (
              <option key={item.id} value={item.id}>{item.name}</option>
            )) : <option value="">No projects</option>}
          </select>
          <Button variant="secondary" icon={RefreshCw} loading={loading} disabled={busy} onClick={() => loadGitOps(project?.id)}>Reload</Button>
        </div>
      </header>

      <StatStrip label="GitOps status" loading={loading || mode === 'loading'}>
        {cards.map(([label, value, tone]) => <DashboardMetric key={label} label={label} value={value || 'Not available'} tone={tone} loading={loading || mode === 'loading'} />)}
      </StatStrip>
      <Card>
        <CardHeader
          title="Desired state and live state"
          description={'Argo CD desired/live state for the selected project.'}
          action={
            <div className="flex gap-2">
              <Button variant="secondary" icon={RotateCw} disabled={legacy || !registered || busy} onClick={refreshApp}>Refresh app</Button>
              <Button icon={RefreshCw} disabled={legacy || !registered || busy || activeOperation} onClick={syncApp}>Sync</Button>
              {['Failed', 'Error'].includes(status?.operation_phase) && <Button variant="secondary" disabled={legacy || !registered || busy || activeOperation} onClick={retrySync}>Retry sync</Button>}
            </div>
          }
        />
        <CardContent>
          {message ? <div className="mb-4 rounded-md border border-cyan-400/30 bg-cyan-400/10 p-3 text-sm text-cyan-100">{message}</div> : null}
          {project && !registered && !loading && mode !== 'unavailable' && status ? (
            <div className="mb-4 flex flex-wrap items-center justify-between gap-3 rounded-md border border-slate-800 p-3 text-sm">
              <span>{registrationMessage(legacy, provisioningDisabled, project.github_repo_url)}</span>
              <Button icon={Plus} disabled={legacy || provisioningDisabled || !project.github_repo_url || actionBusy || rollout.busy} onClick={registerApp}>Register application</Button>
            </div>
          ) : null}
          {status?.failure_reason && <p className="mb-4 rounded-md border border-amber-500/30 p-3 text-sm text-amber-100" role="alert">{status.failure_reason}</p>}
          {legacy && registered ? <p className="mb-4 text-sm text-amber-200">Legacy deployment is read-only until migrated to a dedicated namespace.</p> : null}
          <div className="grid gap-4 md:grid-cols-2">
            <pre className="overflow-auto rounded-lg border border-slate-800 bg-slate-950 p-4 text-sm text-cyan-100 custom-scrollbar">{`desired:
  app: ${status?.app_name || 'not available'}
  targetRevision: ${status?.target_revision || 'not available'}
  repo: ${status?.repo_url || 'not configured'}
  path: ${status?.path || 'not configured'}
  namespace: ${status?.destination_namespace || status?.namespace || 'not available'}`}</pre>
            <pre className="overflow-auto rounded-lg border border-amber-500/30 bg-amber-950/20 p-4 text-sm text-amber-100 custom-scrollbar">{`live:
  sync: ${status?.sync_status || 'unknown'}
  health: ${status?.health_status || 'unknown'}
  comparedRevision: ${status?.current_revision || 'not reported'}
  lastSyncedRevision: ${status?.last_synced_revision || 'not reported'}
  operation: ${status?.operation_phase || 'none'}`}</pre>
          </div>
        </CardContent>
      </Card>
      <Card>
        <CardHeader
          title="Roll Out an Image"
          description="Commit a published image tag into the project’s generated manifests. This requests reconciliation, not deployment success."
        />
        <CardContent>
          <form className="flex flex-col gap-2 sm:flex-row" onSubmit={rollOutImage}>
            <label className="sr-only" htmlFor="gitops-image-tag">Image tag</label>
            <input
              id="gitops-image-tag"
              value={imageTag}
              onChange={(event) => setImageTag(event.target.value)}
              placeholder="Image tag, for example a commit SHA"
              maxLength={128}
              className="h-10 flex-1 rounded-md border border-slate-700 bg-slate-950 px-3 font-mono text-sm text-slate-100 outline-none focus:border-cyan-400"
            />
            <Button type="submit" icon={Rocket} loading={rollout.busy} disabled={!project || !imageTag.trim() || legacy || busy || activeOperation}>Roll Out</Button>
          </form>
          {rollout.message ? <output className="mt-3 block text-sm text-cyan-100">{rollout.message}</output> : null}
        </CardContent>
      </Card>
      <Card>
        <CardHeader title="Argo CD Applications" description="Registered applications visible to your account." />
        <CardContent>
          <Table
            columns={[
              { key: 'app_name', header: 'Application', render: (row) => <span className="font-medium text-slate-100">{row.app_name}</span> },
              { key: 'sync_status', header: 'Sync', render: (row) => <StatusBadge status={row.sync_status} /> },
              { key: 'health_status', header: 'Health', render: (row) => <StatusBadge status={row.health_status} /> },
              { key: 'destination_namespace', header: 'Namespace' },
              { key: 'repo_url', header: 'Repository' },
              { key: 'path', header: 'Path' },
            ]}
            data={applications}
            loading={loading || mode === 'loading'}
            loadingLabel="Loading applications…"
            emptyMessage={mode === 'unavailable' ? 'Applications unavailable.' : 'No applications recorded.'}
          />
        </CardContent>
      </Card>
      <Card>
        <CardHeader title="Deployment history" description="Recorded successful syncs and the most recent failed or running operation. Sync success does not establish workload health." />
        <CardContent>
          <Table
            columns={[
              { key: 'commit', header: 'Commit', render: (row) => <span className="inline-flex items-center gap-2 font-mono text-cyan-200"><GitCommitHorizontal className="h-4 w-4" />{row.commit}</span> },
              { key: 'status', header: 'Status', render: (row) => <StatusBadge status={row.status} /> },
              { key: 'time', header: 'Time' },
              { key: 'rollback', header: 'Rollback', render: row => row.rollbackCandidate ? <Button variant="secondary" disabled={!rollbackEnabled || busy || activeOperation} onClick={() => previewRollback(row)}>Preview rollback</Button> : '—' },
            ]}
            data={history}
            loading={loading || mode === 'loading'}
            loadingLabel="Loading reconciliation history…"
            emptyMessage={mode === 'unavailable' ? 'History unavailable.' : 'No reconciliation history recorded.'}
          />
          {registered && !rollbackEnabled && <p className="mt-3 text-xs text-slate-400">Rollback proposals require a supported isolated application and platform approval.</p>}
          <RollbackReview message={rollbackMessage} preview={rollbackPreview} result={rollbackResult} busy={rollbackBusy} onPropose={proposeRollback} onCancel={() => setRollbackPreview(null)} />
        </CardContent>
      </Card>
      <Card>
        <CardHeader title="GitOps action history" description="Requests made in OpsForge. An accepted action or pull request is not a successful deployment." />
        <CardContent>
          <Table columns={[
            { key: 'kind', header: 'Action' },
            { key: 'status', header: 'Request state', render: row => <StatusBadge status={row.status} /> },
            { key: 'revision', header: 'Revision', render: row => row.revision?.slice(0, 12) || '—' },
            { key: 'created_at', header: 'Requested', render: row => row.created_at ? new Date(row.created_at).toLocaleString() : '—' },
            { key: 'pull_request_url', header: 'Pull request', render: row => row.pull_request_url ? <a href={row.pull_request_url} target="_blank" rel="noreferrer" className="text-cyan-200 underline">Review on GitHub</a> : '—' },
          ]} data={operations} loading={loading} emptyMessage={operationsAvailable ? 'No GitOps action requests recorded.' : 'Action history unavailable.'} />
        </CardContent>
      </Card>
    </div>
  )
}
