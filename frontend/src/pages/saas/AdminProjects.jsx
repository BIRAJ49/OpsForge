import { PanelError } from '../../components/ui/PanelState'
import { Person } from '../../components/ui/Person'
import { Table } from '../../components/ui/Table'
import { Time } from '../../components/ui/Time'
import { useLoad } from '../../hooks/useLoad'
import { api, unwrap } from '../../services/api'
import { environmentLabel, projectTypeLabel, repositoryName } from '../../utils/format'
import { withPeople } from '../../utils/people'

const loadAllProjects = () => withPeople(api.get('/admin/projects').then(unwrap))

function Repository({ url }) {
  if (!url) return <span className="text-slate-400">None</span>
  return <a className="text-link wrap-anywhere" href={url} target="_blank" rel="noreferrer">{repositoryName(url)}<span className="sr-only"> (opens GitHub in a new tab)</span></a>
}

function projectColumns(people) {
  return [
    {
      key: 'name', header: 'Project',
      render: (project) => <><span className="block font-semibold wrap-anywhere text-white">{project.name}</span><span className="font-mono text-[.8125rem] wrap-anywhere text-slate-400">{project.namespace}</span></>,
    },
    { key: 'owner_id', header: 'Owner', render: (project) => <Person id={project.owner_id} people={people} /> },
    { key: 'deployment_type', header: 'Type', render: (project) => projectTypeLabel(project.deployment_type) },
    { key: 'environment', header: 'Environment', render: (project) => environmentLabel(project.environment) },
    { key: 'github_repo_url', header: 'Repository', render: (project) => <Repository url={project.github_repo_url} /> },
    { key: 'created_at', header: 'Created', render: (project) => <Time value={project.created_at} missing="Unknown" /> },
  ]
}

export default function AdminProjects() {
  const { data, loading, problem, retry } = useLoad(loadAllProjects, 'The projects could not be loaded. Check your connection, then try again.')

  return (
    <div className="dashboard">
      <header className="page-intro mb-0">
        <div>
          <h1 className="page-title">All projects</h1>
          <p className="page-description">Every project on this server, with its owner and its namespace in the cluster.</p>
        </div>
      </header>
      {problem
        ? <PanelError onRetry={retry}>{problem}</PanelError>
        : <Table label="All projects" columns={projectColumns(data?.people)} data={data?.records} loading={loading} loadingLabel="Loading projects…" emptyMessage="No projects yet. They appear here once somebody generates or uploads one." />}
    </div>
  )
}
