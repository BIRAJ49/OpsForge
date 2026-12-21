import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { motion, useReducedMotion } from 'framer-motion'
import { ChevronRight, Plus, Search, UploadCloud } from 'lucide-react'
import { Button, ButtonLink } from '../../components/ui/Button'
import { DashboardMetric, StatStrip } from '../../components/ui/DashboardPanels'
import { PanelLoading } from '../../components/ui/PanelState'
import { absoluteTime, projectTypeLabel, relativeTime } from '../../utils/format'
import { projectsForUser } from '../../utils/generator'
import { api, unwrap } from '../../services/api'
import './user-dashboard.css'

const nextSteps = [
  ['Analyze a repository', 'Upload a ZIP or import from GitHub so OpsForge can detect the stack.', '/app/project-analysis'],
  ['Review the generated files', 'Preview, edit and download the Dockerfile, manifests and workflow.', '/app/generated-files'],
  ['Connect GitHub', 'Authorize access so files can be pushed to a branch of your repository.', '/app/connect-github'],
  ['Follow the rollout', 'Watch Argo CD sync the commit into your cluster.', '/app/gitops'],
]

function projectLink(project) {
  return project.backendId ? `/app/projects/${project.backendId}/analysis` : `/result/${project.id}`
}

export default function UserDashboard({ user }) {
  const [dashboard, setDashboard] = useState(null)
  const [loading, setLoading] = useState(true)
  const reducedMotion = useReducedMotion()
  const [searchQuery, setSearchQuery] = useState('')
  const localProjects = projectsForUser(user)
  const projects = dashboard?.recent_projects?.length
    ? dashboard.recent_projects.map((project) => ({
        id: `backend-${project.id}`,
        backendId: project.id,
        title: project.title || project.name,
        name: project.name,
        projectType: project.project_type,
        createdAt: project.created_at,
        downloads: project.downloads ?? 0,
      }))
    : localProjects.map((project) => ({
        id: project.id,
        title: project.title,
        projectType: project.projectType,
        difficulty: project.difficulty,
        requirement: project.requirement,
        tools: project.tools,
        createdAt: project.createdAt,
        downloads: (project.downloads?.zip || 0) + (project.downloads?.pdf || 0),
      }))
  const normalizedSearch = searchQuery.trim().toLowerCase()
  const filteredProjects = normalizedSearch
    ? projects.filter((project) =>
        [project.title, project.name, project.projectType, projectTypeLabel(project.projectType), project.difficulty, project.requirement, ...(project.tools || [])]
          .filter(Boolean)
          .join(' ')
          .toLowerCase()
          .includes(normalizedSearch),
      )
    : projects
  const downloads = dashboard?.downloads ?? projects.reduce((sum, project) => sum + project.downloads, 0)
  const totalProjects = dashboard?.total_projects ?? projects.length
  const latest = projects[0]
  const firstLoad = loading && !projects.length
  const firstName = (user?.name || '').split(' ')[0]

  useEffect(() => {
    async function loadDashboard() {
      try {
        setDashboard(unwrap(await api.get('/users/dashboard')))
      } catch {
        setDashboard(null)
      } finally {
        setLoading(false)
      }
    }
    void loadDashboard()
  }, [])

  return (
    <div className="dashboard user-dashboard">
      <header className="page-intro mb-0">
        <div>
          <h1 className="page-title">{firstName ? `${firstName}’s projects` : 'Your projects'}</h1>
          <p className="page-description">
            {firstLoad || totalProjects
              ? 'Open a project to review its files, push to GitHub or check the rollout.'
              : 'Generate files from a description, or upload a repository and let OpsForge work out what it needs.'}
          </p>
        </div>
        <div className="page-actions">
          <ButtonLink to="/app/upload-project" variant="secondary" icon={UploadCloud}>Upload repository</ButtonLink>
          <ButtonLink to="/generate" icon={Plus}>New project</ButtonLink>
        </div>
      </header>

      <StatStrip label="Account summary" loading={firstLoad}>
        <DashboardMetric label="Projects" loading={firstLoad} value={totalProjects} detail="Saved under your account" />
        <DashboardMetric label="Downloads" loading={firstLoad} value={downloads} detail="ZIP and PDF exports" />
        <DashboardMetric label="Last generated" loading={firstLoad} value={latest?.createdAt ? relativeTime(latest.createdAt) : 'None yet'} detail={latest ? latest.title : 'Start with a new project'} />
        <DashboardMetric label="Account" value={dashboard?.account_type === 'ADMIN' ? 'Admin' : 'User'} detail={user?.email} />
      </StatStrip>

      <div className="dashboard-columns">
        <section className="dashboard-section" aria-labelledby="recent-projects-title">
          <div className="dashboard-section-head">
            <h2 id="recent-projects-title" className="page-section-title">Recent projects</h2>
            <Link to="/app/projects">All projects</Link>
          </div>
          <div className="ruled-panel" aria-busy={firstLoad || undefined}>
            <div className="user-dashboard-toolbar">
              <label className="user-dashboard-search">
                <Search size={16} aria-hidden="true" />
                <input
                  type="search"
                  aria-label="Search my projects"
                  value={searchQuery}
                  onChange={(event) => setSearchQuery(event.target.value)}
                  placeholder="Search by name or type"
                />
              </label>
              {normalizedSearch && (
                <p className="user-dashboard-result-count" role="status">
                  {filteredProjects.length} of {projects.length}
                  <Button type="button" variant="ghost" size="sm" onClick={() => setSearchQuery('')}>Clear search</Button>
                </p>
              )}
            </div>
            {firstLoad ? <PanelLoading label="Loading recent projects…" /> : filteredProjects.length ? (
              <ul className="user-dashboard-projects">
                {filteredProjects.slice(0, 8).map((project) => (
                  <motion.li key={project.id} initial={reducedMotion ? false : { opacity: 0 }} animate={{ opacity: 1 }} transition={{ duration: reducedMotion ? 0 : 0.16 }}>
                    <Link to={projectLink(project)}>
                      <span className="user-dashboard-project-name">
                        <strong title={project.title}>{project.title}</strong>
                        {project.name && <code title={project.name}>{project.name}</code>}
                      </span>
                      <span className="user-dashboard-project-type">{projectTypeLabel(project.projectType)}</span>
                      <span className="user-dashboard-project-meta">
                        {project.createdAt && <time dateTime={project.createdAt} title={absoluteTime(project.createdAt)}>{relativeTime(project.createdAt)}</time>}
                        <span>{project.downloads} {project.downloads === 1 ? 'download' : 'downloads'}</span>
                      </span>
                      <ChevronRight size={16} aria-hidden="true" />
                    </Link>
                  </motion.li>
                ))}
              </ul>
            ) : (
              <div className="ruled-panel-empty">
                {normalizedSearch && <p>No projects match “{searchQuery.trim()}”. Try a project name or a type such as Kubernetes.</p>}
                {!normalizedSearch && <p>No projects yet.</p>}
                {!normalizedSearch && (
                  <div className="flex flex-wrap gap-2">
                    <ButtonLink to="/generate" size="sm" icon={Plus}>New project</ButtonLink>
                    <ButtonLink to="/app/upload-project" size="sm" variant="secondary">Upload repository</ButtonLink>
                  </div>
                )}
              </div>
            )}
          </div>
        </section>

        <section className="dashboard-section" aria-labelledby="next-steps-title">
          <div className="dashboard-section-head">
            <h2 id="next-steps-title" className="page-section-title">From repository to rollout</h2>
          </div>
          <ol className="ruled-panel user-dashboard-steps">
            {nextSteps.map(([title, text, to]) => (
              <li key={to}>
                <Link to={to}>
                  <strong>{title}</strong>
                  <span>{text}</span>
                </Link>
              </li>
            ))}
          </ol>
        </section>
      </div>
    </div>
  )
}
