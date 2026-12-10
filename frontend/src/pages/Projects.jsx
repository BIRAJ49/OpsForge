import { Link, useNavigate } from 'react-router-dom'
import { useEffect, useState } from 'react'
import { Eye, FileCode2, FolderGit2, GitBranch, Plus, Rocket, Trash2 } from 'lucide-react'
import { Button, ButtonLink } from '../components/ui/Button'
import { Card, CardContent } from '../components/ui/Card'
import { StatusBadge } from '../components/ui/StatusBadge'
import { projects } from '../data/mockData'
import { api, unwrap, apiErrorMessage } from '../services/api'
import './projects.css'

function ConnectGitHubMessage({ text }) {
  return (
    <>
      {text}{' '}
      <Link to="/app/connect-github" className="font-semibold text-cyan-200 underline decoration-cyan-300/50 underline-offset-4 hover:text-white">
        Connect GitHub
      </Link>
    </>
  )
}

export default function Projects({ user, onLoginClick }) {
  const navigate = useNavigate()
  const [rows, setRows] = useState(projects)
  const [message, setMessage] = useState('')
  const [loading, setLoading] = useState(false)

  useEffect(() => {
    async function loadProjects() {
      if (!user) {
        setRows(projects)
        return
      }
      setLoading(true)
      try {
        const data = unwrap(await api.get('/projects'))
        setRows(data.map((project) => ({
          id: project.id,
          name: project.name,
          stack: project.stack,
          environment: project.environment,
          deploymentType: project.deployment_type,
          status: 'Healthy',
          updated: new Date(project.updated_at).toLocaleString(),
        })))
      } catch (error) {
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
    navigate('/app/generated-files')
  }

  const deployProject = async (row) => {
    if (!row.id) return
    setMessage('')
    try {
      await api.post(`/projects/${row.id}/deploy`, { image_tag: 'latest', replicas: 1 })
      setMessage(`Deployment workflow recorded for ${row.name}`)
    } catch (error) {
      setMessage(apiErrorMessage(error, 'Could not trigger deployment'))
    }
  }

  const pushToGitHub = async (row) => {
    if (!row.id) return
    setMessage('')
    try {
      const repoResult = unwrap(await api.post(`/projects/${row.id}/github/create-repo`))
      if (repoResult.status !== 'configured') {
        setMessage(
          repoResult.status === 'requires_connection'
            ? <ConnectGitHubMessage text={'GitHub is not connected for this account.'} />
            : 'GitHub repository was not created',
        )
        return
      }
      const pushResult = unwrap(await api.post(`/projects/${row.id}/github/push-generated-files`))
      if (pushResult.status !== 'configured') {
        setMessage(
          pushResult.status === 'requires_connection'
            ? <ConnectGitHubMessage text={'GitHub is not connected for this account.'} />
            : 'Generated files were not pushed to GitHub',
        )
        return
      }
      const appResult = unwrap(await api.post(`/projects/${row.id}/gitops/application?path=k8s`))
      setMessage(`Generated files pushed to GitHub for ${row.name}. Argo CD app ${appResult.app_name} ${appResult.status}.`)
    } catch (error) {
      const needsConnection = error.response?.data?.error_code === 'GITHUB_CONNECTION_REQUIRED'
      const message = needsConnection
        ? <ConnectGitHubMessage text="Connect your GitHub account to continue." />
        : apiErrorMessage(error, 'Could not push the generated files')
      setMessage(message)
    }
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
        <ButtonLink to="/generate" onClick={requireAuth} icon={Plus}>Create Project</ButtonLink>
      </header>

      {message && <div role="status" className="mb-4 rounded-md border border-cyan-400/30 bg-cyan-400/10 p-3 text-sm text-cyan-100">{message}</div>}
      {loading ? (
        <p role="status" className="py-8 text-center text-sm text-slate-400">Loading projects...</p>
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
                    <StatusBadge status={row.status} />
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
                    <Button size="sm" variant="secondary" icon={GitBranch} title="Push generated files to GitHub" onClick={(event) => (requireAuth(event) ? pushToGitHub(row) : null)}>Push</Button>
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
    </div>
  )
}
