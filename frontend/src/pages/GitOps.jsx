import { useCallback, useEffect, useState } from 'react'
import { GitCommitHorizontal, RefreshCw, Rocket, RotateCw } from 'lucide-react'
import { DashboardMetric, DataSource, StatStrip } from '../components/ui/DashboardPanels'
import { Button } from '../components/ui/Button'
import { Card, CardHeader, CardContent } from '../components/ui/Card'
import { StatusBadge } from '../components/ui/StatusBadge'
import { Table } from '../components/ui/Table'
import { api, apiErrorMessage, unwrap } from '../services/api'

export default function GitOps() {
  const [projects, setProjects] = useState([])
  const [project, setProject] = useState(null)
  const [status, setStatus] = useState(null)
  const [applications, setApplications] = useState([])
  const [mode, setMode] = useState('loading')
  const [history, setHistory] = useState([])
  const [message, setMessage] = useState('')
  const [loading, setLoading] = useState(false)
  const [imageTag, setImageTag] = useState('')
  const [rollout, setRollout] = useState({ busy: false, message: '' })

  const loadGitOps = useCallback(async (selectedProjectId) => {
    setLoading(true)
    setMessage('')
    try {
      const [projectResponse, appResponse] = await Promise.all([
        api.get('/projects'),
        api.get('/gitops/applications'),
      ])
      const loadedProjects = unwrap(projectResponse)
      const appPayload = unwrap(appResponse)
      const selected = loadedProjects.find((item) => String(item.id) === String(selectedProjectId)) || loadedProjects[0] || null
      setProjects(loadedProjects)
      setProject(selected)
      setApplications(appPayload.items || [])
      setMode(appPayload.mode || 'unknown')
      if (!selected) {
        setStatus((appPayload.items || [])[0] || null)
        setHistory([])
        return
      }
      const loadedStatus = unwrap(await api.get(`/projects/${selected.id}/gitops/status`))
      const loadedHistory = unwrap(await api.get(`/projects/${selected.id}/gitops/history`))
      setStatus(loadedStatus)
      setHistory(loadedHistory.map((item) => ({
        commit: item.revision || 'main',
        author: 'argocd',
        status: item.status || loadedStatus.sync_status,
        time: item.deployed_at || 'pending',
      })))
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
      void loadGitOps()
    }, 0)
    return () => window.clearTimeout(timer)
  }, [loadGitOps])

  async function syncApp() {
    if (!project) return
    try {
      const result = unwrap(await api.post(`/projects/${project.id}/gitops/sync`))
      setMessage(result.status === 'pending' ? 'Sync requested' : 'Sync unavailable')
    } catch (error) {
      setMessage(apiErrorMessage(error, 'Could not sync GitOps app'))
    }
  }

  async function refreshApp() {
    if (!project) return
    try {
      const result = unwrap(await api.post(`/projects/${project.id}/gitops/refresh`))
      setMessage(result.status === 'pending' ? 'Refresh requested' : 'Refresh unavailable')
      await loadGitOps(project.id)
    } catch (error) {
      setMessage(apiErrorMessage(error, 'Could not refresh GitOps app'))
    }
  }

  async function rollOutImage(event) {
    event.preventDefault()
    const tag = imageTag.trim()
    if (!project || !tag) return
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

  const cards = status ? [
    ['Argo CD sync status', status.sync_status, status.sync_status === 'Synced' ? 'green' : status.sync_status === 'not_connected' ? 'amber' : 'cyan'],
    ['Health status', status.health_status, status.health_status === 'Healthy' ? 'green' : 'amber'],
    ['GitOps app', status.app_name, 'cyan'],
    ['Current revision', status.current_revision ? status.current_revision.slice(0, 12) : 'pending', 'purple'],
  ] : [
    ['Argo CD sync status', 'Not available', 'amber'],
    ['Health status', 'Unknown', 'amber'],
    ['GitOps app', 'Not selected'],
    ['Current revision', 'Not available'],
  ]

  return (
    <div className="space-y-6">
      <header className="page-intro mb-0">
        <div>
          <h1 className="page-title">GitOps</h1>
          <p className="page-description">Review Argo CD Application sync, health, and the deployed revision.</p>
        </div>
        <div className="page-actions">
          <DataSource source={mode} />
          <select
            value={project?.id || ''}
            onChange={(event) => loadGitOps(event.target.value)}
            className="h-10 rounded-md border border-slate-700 bg-slate-950 px-3 text-sm text-slate-100 outline-none focus:border-cyan-400"
          >
            {projects.length ? projects.map((item) => (
              <option key={item.id} value={item.id}>{item.name}</option>
            )) : <option value="">No projects</option>}
          </select>
          <Button variant="secondary" icon={RefreshCw} loading={loading} onClick={() => loadGitOps(project?.id)}>Reload</Button>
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
              <Button variant="secondary" icon={RotateCw} onClick={refreshApp}>Refresh app</Button>
              <Button icon={RefreshCw} onClick={syncApp}>Sync</Button>
            </div>
          }
        />
        <CardContent>
          {message ? <div className="mb-4 rounded-md border border-cyan-400/30 bg-cyan-400/10 p-3 text-sm text-cyan-100">{message}</div> : null}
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
  revision: ${status?.current_revision || 'pending'}
  operation: ${status?.operation_phase || 'none'}`}</pre>
          </div>
        </CardContent>
      </Card>
      <Card>
        <CardHeader
          title="Roll Out an Image"
          description="Commit an image tag, such as a commit SHA built by the generated workflow, into the project's k8s/ and Helm values. Use an older tag to roll back."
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
            <Button type="submit" icon={Rocket} loading={rollout.busy} disabled={!project || !imageTag.trim()}>Roll Out</Button>
          </form>
          {rollout.message ? <p className="mt-3 text-sm text-cyan-100" role="status">{rollout.message}</p> : null}
        </CardContent>
      </Card>
      <Card>
        <CardHeader title="Argo CD Applications" description="Applications currently registered in the cluster." />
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
        <CardHeader title="Deployment history" description="Recent GitOps reconciliation history." />
        <CardContent>
          <Table
            columns={[
              { key: 'commit', header: 'Commit', render: (row) => <span className="inline-flex items-center gap-2 font-mono text-cyan-200"><GitCommitHorizontal className="h-4 w-4" />{row.commit}</span> },
              { key: 'author', header: 'Author' },
              { key: 'status', header: 'Status', render: (row) => <StatusBadge status={row.status} /> },
              { key: 'time', header: 'Time' },
            ]}
            data={history}
            loading={loading || mode === 'loading'}
            loadingLabel="Loading reconciliation history…"
            emptyMessage={mode === 'unavailable' ? 'History unavailable.' : 'No reconciliation history recorded.'}
          />
        </CardContent>
      </Card>
    </div>
  )
}
