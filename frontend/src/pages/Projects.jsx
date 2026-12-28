import { useNavigate } from 'react-router-dom'
import { useEffect, useState } from 'react'
import { Eye, FileCode2, FolderGit2, Plus, Rocket, Settings, Trash2 } from 'lucide-react'
import { GitHubPushButton } from '../components/GitHubPushButton'
import { Button, ButtonLink } from '../components/ui/Button'
import { Card, CardContent } from '../components/ui/Card'
import { Modal } from '../components/ui/Modal'
import { PanelLoading } from '../components/ui/PanelState'
import { StatusBadge } from '../components/ui/StatusBadge'
import { projects } from '../data/mockData'
import { api, unwrap, apiErrorMessage } from '../services/api'
import ProjectSettingsForm from './ProjectSettingsForm'
import './projects.css'

function toRow(project) {
  return {
    id: project.id,
    name: project.name,
    stack: project.stack,
    environment: project.environment,
    deploymentType: project.deployment_type,
    status: project.status || 'Unknown',
    updated: new Date(project.updated_at).toLocaleString(),
    project,
  }
}

export default function Projects({ user, onLoginClick }) {
  const [editing, setEditing] = useState(null)
  const navigate = useNavigate()
  const [rows, setRows] = useState(() => user ? [] : projects)
  const [message, setMessage] = useState('')
  const [loading, setLoading] = useState(Boolean(user))

  useEffect(() => {
    async function loadProjects() {
      if (!user) {
        setRows(projects)
        setLoading(false)
        return
      }
      setLoading(true)
      try {
        const data = unwrap(await api.get('/projects'))
        setRows(data.map((project) => toRow(project)))
      } catch (error) {
        setRows([])
        setMessage(apiErrorMessage(error, 'Could not load backend projects'))
      } finally {
        setLoading(false)
      }
    }
    void loadProjects()
  }, [user])

  const requireAuth = (event) => {
    if (!user) {
      event.preventDefault()
      onLoginClick?.()
      return false
    }
    return true
  }

  const openFileGenerator = (event, row) => {
    event.preventDefault()
    if (!requireAuth(event)) return
    if (!row.id) return
    setMessage('')
    localStorage.setItem('opsforge_last_project_id', row.id)
    void navigate('/app/generated-files')
  }

  const deployProject = async (row) => {
    if (!row.id || !window.confirm(`Reconcile the reviewed Git state for ${row.name}?`)) return
    setMessage('')
    try {
      await api.post(`/projects/${row.id}/deploy`, { confirmed: true })
      setMessage(`GitOps rollout requested for ${row.name}. Check Deployments for verified health.`)
    } catch (error) {
      setMessage(apiErrorMessage(error, 'Could not trigger deployment'))
    }
  }

  const settingsSaved = (project) => {
    setRows((current) => current.map((row) => (row.id === project.id ? toRow(project) : row)))
    setEditing(null)
    setMessage(`Settings of ${project.name} saved.`)
  }

  const deleteProject = async (row) => {
    if (!row.id) return
    if (!window.confirm(`Delete project "${row.name}"? This cannot be undone.`)) return
    setMessage('')
    try {
      await api.delete(`/projects/${row.id}`)
      setRows((current) => current.filter((project) => project.id !== row.id))
      setMessage(`Project ${row.name} deleted.`)
    } catch (error) {
      setMessage(apiErrorMessage(error, 'Could not delete project'))
    }
  }

  return (
    <div className="min-w-0">
      <header className="page-intro">
        <div>
          <h1 className="page-title">Projects</h1>
          <p className="page-description">{user ? 'Your projects loaded from OpsForge API.' : 'Public preview. Login or register to create, deploy, or generate files.'}</p>
        </div>
        <ButtonLink to="/generate" onClick={requireAuth} icon={Plus}>Create project</ButtonLink>
      </header>

      {message && <div role="status" className="mb-4 rounded-md border border-cyan-400/30 bg-cyan-400/10 p-3 text-sm text-cyan-100">{message}</div>}
      {loading ? (
        <Card><PanelLoading label="Loading projects…" /></Card>
      ) : rows.length ? (
        <ul className="grid grid-cols-[repeat(auto-fit,minmax(min(100%,24rem),1fr))] gap-4" aria-label="Projects">
          {rows.map((row) => (
            <li key={row.id ?? row.name} className="min-w-0">
              <Card className="flex h-full flex-col">
                <CardContent className="flex-1 space-y-4 p-4 sm:p-5">
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div className="flex min-w-0 flex-1 items-center gap-3">
                      <span className="grid size-9 shrink-0 place-items-center rounded-lg bg-cyan-400/10 text-cyan-300">
                        <FolderGit2 size={18} aria-hidden="true" />
                      </span>
                      <h2 className="page-section-title min-w-0 wrap-anywhere">{row.name}</h2>
                    </div>
                    <div className="flex items-center gap-2">
                      <StatusBadge status={row.status} />
                      <Button size="icon" variant="ghost" icon={Settings} aria-label={`Settings of ${row.name}`} title="Project settings" onClick={() => setEditing(row.project)} />
                    </div>
                  </div>

                  <dl className="grid grid-cols-2 gap-x-4 gap-y-3 text-sm">
                    <div className="col-span-2 min-w-0">
                      <dt className="text-slate-500">Stack</dt>
                      <dd className="mt-1 wrap-anywhere text-slate-100">{row.stack}</dd>
                    </div>
                    <div className="min-w-0">
                      <dt className="text-slate-500">Environment</dt>
                      <dd className="mt-1 wrap-anywhere text-slate-100">{row.environment}</dd>
                    </div>
                    <div className="min-w-0">
                      <dt className="text-slate-500">Deployment type</dt>
                      <dd className="mt-1 wrap-anywhere text-slate-100">{row.deploymentType}</dd>
                    </div>
                    <div className="col-span-2 min-w-0">
                      <dt className="text-slate-500">Last updated</dt>
                      <dd className="mt-1 wrap-anywhere text-slate-100">{row.updated}</dd>
                    </div>
                  </dl>
                </CardContent>

                <div className="project-card-footer border-t border-slate-800 px-3 py-3 sm:px-5">
                  <div role="group" aria-label={`Actions for ${row.name}`} className="project-card-actions">
                    <ButtonLink size="sm" icon={FileCode2} to="/app/generated-files" onClick={(event) => openFileGenerator(event, row)}>Generate</ButtonLink>
                    <ButtonLink size="sm" variant="secondary" icon={Eye} to={`/result/backend-${row.id}`} onClick={requireAuth}>View</ButtonLink>
                    <Button size="sm" variant="secondary" icon={Rocket} onClick={(event) => (requireAuth(event) ? deployProject(row) : null)}>Deploy</Button>
                    <GitHubPushButton size="sm" projectId={row.id} authorize={requireAuth} onMessage={setMessage} title="Push generated files to GitHub">Push</GitHubPushButton>
                    <Button size="sm" variant="danger" icon={Trash2} onClick={(event) => (requireAuth(event) ? deleteProject(row) : null)}>Delete</Button>
                  </div>
                </div>
              </Card>
            </li>
          ))}
        </ul>
      ) : (
        <Card><CardContent className="py-10 text-center text-sm text-slate-500">No projects found.</CardContent></Card>
      )}
      <Modal open={Boolean(editing)} title="Project settings" description={editing?.name} onClose={() => setEditing(null)}>
        {editing && <ProjectSettingsForm project={editing} onSaved={settingsSaved} />}
      </Modal>
    </div>
  )
}
