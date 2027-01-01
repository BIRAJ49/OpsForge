import { Link } from 'react-router-dom'
import { ChevronRight, Plus, UploadCloud } from 'lucide-react'
import { NoProjects } from '../../components/ProjectPicker'
import { Button, ButtonLink } from '../../components/ui/Button'
import { DashboardMetric, StatStrip } from '../../components/ui/DashboardPanels'
import { PanelError, PanelLoading, SkeletonText } from '../../components/ui/PanelState'
import { SearchField } from '../../components/ui/SearchField'
import { useLoad } from '../../hooks/useLoad'
import { useSearchText } from '../../hooks/useSearchText'
import { absoluteTime, counted, projectTypeLabel, relativeTime } from '../../utils/format'
import { projectsForUser } from '../../utils/generator'
import { projectHome } from '../../utils/projects'
import { api, unwrap } from '../../services/api'
import './user-dashboard.css'

const nextSteps = [
  ['Analyze a repository', 'Upload a ZIP or import from GitHub so OpsForge can detect the stack.', '/app/project-analysis'],
  ['Review the generated files', 'Preview, copy or download the Dockerfile, manifests and workflow.', '/app/generated-files'],
  ['Connect GitHub', 'Authorize access so files can be pushed to a branch of your repository.', '/app/connect-github'],
]
const rollout = ['Follow the rollout', 'Watch Argo CD sync the commit into your cluster.', '/app/gitops']

async function loadDashboard() {
  return unwrap(await api.get('/users/dashboard'))
}

function fromServer(project) {
  return {
    id: `backend-${project.id}`,
    link: projectHome(project),
    title: project.name,
    projectType: project.project_type,
    createdAt: project.created_at,
    downloads: project.downloads ?? 0,
  }
}

function fromBrowser(project) {
  return {
    ...project,
    link: `/result/${project.id}`,
    downloads: (project.downloads?.zip || 0) + (project.downloads?.pdf || 0),
  }
}

/** The server knows the projects. The copies in this browser are only for when it does not answer. */
function listProjects(dashboard, problem, user) {
  if (problem) return projectsForUser(user).map((project) => fromBrowser(project))
  return (dashboard?.recent_projects || []).map((project) => fromServer(project))
}

function matches(project, search) {
  return [project.title, project.name, project.projectType, projectTypeLabel(project.projectType), project.difficulty, project.requirement, ...(project.tools || [])]
    .filter(Boolean)
    .join(' ')
    .toLowerCase()
    .includes(search)
}

/* The four key figures. A dash means the server did not answer, a zero means there is nothing yet. */
function summarize(dashboard, projects) {
  const latest = projects[0]
  const newest = latest && {
    value: latest.createdAt ? relativeTime(latest.createdAt) : 'None yet',
    detail: latest.title,
  }
  if (!dashboard && !latest) {
    const unknown = { value: '—', detail: 'Could not be loaded' }
    return { projects: unknown, downloads: unknown, newest: unknown }
  }
  const saved = dashboard?.total_projects
  return {
    projects: { value: saved || projects.length, detail: dashboard ? 'In your account' : 'In this browser' },
    downloads: { value: saved ? dashboard.downloads : projects.reduce((sum, project) => sum + project.downloads, 0), detail: 'ZIP and PDF exports' },
    newest: newest || { value: 'None yet', detail: 'Start with a new project' },
  }
}

function ProjectRow({ project }) {
  return (
    <li>
      <Link to={project.link} className="row-link">
        <span className="user-dashboard-project-name">
          <strong title={project.title}>{project.title}</strong>
          {project.name && <code title={project.name}>{project.name}</code>}
        </span>
        <span className="user-dashboard-project-type">{projectTypeLabel(project.projectType)}</span>
        <span className="user-dashboard-project-meta">
          {project.createdAt && <time dateTime={project.createdAt} title={absoluteTime(project.createdAt)}>{relativeTime(project.createdAt)}</time>}
          <span>{counted(project.downloads, 'download')}</span>
        </span>
        <ChevronRight size={16} aria-hidden="true" />
      </Link>
    </li>
  )
}

/* The rows of the list, before their text is there. */
function ProjectsLoading() {
  return (
    <PanelLoading label="Loading recent projects…">
      <ul className="row-list">
        {['9rem', '13rem', '7rem', '11rem'].map((width) => (
          <li key={width} className="row-link">
            <span className="user-dashboard-project-name"><strong><SkeletonText width={width} /></strong></span>
            <span className="user-dashboard-project-type"><SkeletonText width="5rem" /></span>
            <span className="user-dashboard-project-meta"><SkeletonText width="9rem" /></span>
          </li>
        ))}
      </ul>
    </PanelLoading>
  )
}

function ProjectList({ projects, found, search, failed }) {
  if (found.length) {
    return <ul className="row-list">{found.slice(0, 8).map((project) => <ProjectRow key={project.id} project={project} />)}</ul>
  }
  if (failed) return <p className="ruled-panel-empty">Could not be loaded.</p>
  if (projects.length) {
    return (
      <div className="ruled-panel-empty">
        <p>No projects match “{search}”. This search covers your latest projects.</p>
        <p><Link to="/app/projects">See all projects</Link></p>
      </div>
    )
  }
  return <NoProjects actions={false} />
}

export default function UserDashboard({ user }) {
  const { data: dashboard, loading, problem, retry } = useLoad(loadDashboard, 'Your projects could not be loaded. Check your connection, then try again.')
  const [searchQuery, setSearchQuery] = useSearchText()
  const projects = listProjects(dashboard, problem, user)
  const search = searchQuery.trim()
  const found = search ? projects.filter((project) => matches(project, search.toLowerCase())) : projects
  const firstLoad = loading && !projects.length
  const figures = summarize(dashboard, projects)
  const deploys = dashboard?.can_deploy
  const steps = deploys ? [...nextSteps, rollout] : nextSteps
  const further = deploys ? ', push to GitHub or check the rollout' : ' or push them to GitHub'
  const firstName = (user?.name || '').split(' ')[0]

  return (
    <div className="dashboard user-dashboard">
      <header className="page-intro mb-0">
        <div>
          <h1 className="page-title">{firstName ? `${firstName}’s projects` : 'Your projects'}</h1>
          <p className="page-description">
            {firstLoad || problem || projects.length
              ? `Open a project to review its files${further}.`
              : 'Generate files from a description, or upload a repository and let OpsForge work out what it needs.'}
          </p>
        </div>
        <div className="page-actions">
          <ButtonLink to="/app/upload-project" variant="secondary" icon={UploadCloud}>Upload repository</ButtonLink>
          <ButtonLink to="/generate" icon={Plus}>New project</ButtonLink>
        </div>
      </header>

      {problem && (
        <PanelError onRetry={retry}>
          {projects.length ? 'The server could not be reached. These projects are saved in this browser.' : problem}
        </PanelError>
      )}

      <StatStrip label="Account summary" loading={firstLoad}>
        <DashboardMetric label="Projects" loading={firstLoad} {...figures.projects} />
        <DashboardMetric label="Downloads" loading={firstLoad} {...figures.downloads} />
        <DashboardMetric label="Last generated" loading={firstLoad} {...figures.newest} />
        <DashboardMetric label="Account" value={dashboard?.account_type === 'ADMIN' ? 'Admin' : 'User'} detail={user?.email} />
      </StatStrip>

      <div className="dashboard-columns">
        <section className="dashboard-section" aria-labelledby="recent-projects-title">
          <div className="dashboard-section-head">
            <h2 id="recent-projects-title" className="page-section-title">Recent projects</h2>
            <Link to="/app/projects">All projects</Link>
          </div>
          <div className="ruled-panel" aria-busy={firstLoad || undefined}>
            {(firstLoad || projects.length > 0) && (
              <div className="user-dashboard-toolbar">
                <SearchField label="Search recent projects" placeholder="Search by name or type" value={searchQuery} onChange={setSearchQuery} />
                {search && (
                  <output className="user-dashboard-result-count">
                    {found.length} of {projects.length}
                    <Button type="button" variant="ghost" size="sm" onClick={() => setSearchQuery('')}>Clear search</Button>
                  </output>
                )}
              </div>
            )}
            {firstLoad ? <ProjectsLoading /> : <ProjectList projects={projects} found={found} search={search} failed={Boolean(problem) && !projects.length} />}
          </div>
        </section>

        <section className="dashboard-section" aria-labelledby="next-steps-title">
          <div className="dashboard-section-head">
            <h2 id="next-steps-title" className="page-section-title">From repository to {deploys ? 'rollout' : 'GitHub'}</h2>
          </div>
          <ol className="ruled-panel user-dashboard-steps">
            {steps.map(([title, text, to]) => (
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
