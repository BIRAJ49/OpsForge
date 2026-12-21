import { useEffect, useState } from 'react'
import { Table } from '../../components/ui/Table'
import { api, apiErrorMessage, unwrap } from '../../services/api'
import { absoluteTime, projectTypeLabel } from '../../utils/format'

function repoName(url) {
  try {
    return new URL(url).pathname.replace(/^\/|\.git$/g, '') || url
  } catch {
    return url
  }
}

export default function AdminProjects() {
  const [projects, setProjects] = useState([])
  const [message, setMessage] = useState('')
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    async function loadProjects() {
      try {
        setProjects(unwrap(await api.get('/admin/projects')) || [])
      } catch (error) {
        setMessage(apiErrorMessage(error, 'Projects could not be loaded. Check that the API is running, then reload.'))
      } finally {
        setLoading(false)
      }
    }
    void loadProjects()
  }, [])

  return (
    <div className="grid gap-6">
      <header className="page-intro mb-0">
        <div>
          <h1 className="page-title">All projects</h1>
          <p className="page-description">Every project on the platform, with its owner and deployment settings. This view is read-only.</p>
        </div>
      </header>
      {message ? <p role="status" className="rounded-md border border-amber-400/40 bg-amber-400/8 p-3 text-sm text-amber-200">{message}</p> : null}
      <Table
        label="All projects"
        columns={[
          { key: 'name', header: 'Project', render: (row) => <span className="font-mono text-[0.8125rem] text-white">{row.name}</span> },
          { key: 'owner_id', header: 'Owner ID', render: (row) => <span className="tabular">{row.owner_id}</span> },
          { key: 'deployment_type', header: 'Deployment', render: (row) => projectTypeLabel(row.deployment_type) },
          { key: 'environment', header: 'Environment' },
          { key: 'namespace', header: 'Namespace', render: (row) => <span className="font-mono text-[0.8125rem]">{row.namespace}</span> },
          {
            key: 'github_repo_url', header: 'Repository',
            render: (row) => row.github_repo_url
              ? <a className="font-medium text-cyan-300 underline decoration-cyan-300/40 underline-offset-4 hover:decoration-cyan-300" href={row.github_repo_url} target="_blank" rel="noreferrer">{repoName(row.github_repo_url)}<span className="sr-only"> (opens GitHub in a new tab)</span></a>
              : <span className="text-slate-400">Not connected</span>,
          },
          { key: 'created_at', header: 'Created', render: (row) => <span className="tabular">{absoluteTime(row.created_at) || 'Unknown'}</span> },
        ]}
        data={projects}
        loading={loading}
        loadingLabel="Loading projects…"
        emptyMessage="No projects yet. They appear here once users generate or upload one."
      />
    </div>
  )
}
