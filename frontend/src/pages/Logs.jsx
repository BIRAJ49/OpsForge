import { RefreshCw } from 'lucide-react'
import { useCallback, useMemo, useState } from 'react'
import { AskOpsMind } from '../components/AskOpsMind'
import LogTerminal from '../components/monitoring/LogTerminal'
import { NotLive } from '../components/monitoring/NotLive'
import ProjectPodLogs from '../components/monitoring/ProjectPodLogs'
import { ProjectMissing, ProjectSelect } from '../components/ProjectSelect'
import { Button } from '../components/ui/Button'
import { PanelError } from '../components/ui/PanelState'
import { SearchField } from '../components/ui/SearchField'
import { ViewSwitch } from '../components/ui/ViewSwitch'
import { useLoad } from '../hooks/useLoad'
import { useProjectChoice } from '../hooks/useProjectChoice'
import { useSettled } from '../hooks/useSettled'
import { api, clusterErrorMessage, unwrap } from '../services/api'
import { loadProjects } from '../utils/projects'

const severities = [['INFO', 'Info'], ['WARNING', 'Warning'], ['ERROR', 'Error'], ['CRITICAL', 'Critical']]
const noFilters = { search: '', service: '', severity: '' }

async function loadLogs(projectId, filters) {
  const chosen = Object.entries(filters).filter(([, value]) => value)
  const query = new URLSearchParams([['project_id', projectId], ...chosen, ['limit', '500']])
  try {
    const { mode, rows = [] } = unwrap(await api.get(`/logs?${query}`))
    if (mode === 'unavailable') throw new Error('The log store did not answer')
    return { mode, rows }
  } catch (error) {
    if (error.response?.data?.error_code === 'GITOPS_REGISTRATION_REQUIRED') return { mode: 'not_connected', rows: [] }
    throw error
  }
}

function FilterSelect({ label, all, options, value, onChange }) {
  return (
    <select aria-label={label} className="forge-field" value={value} onChange={(event) => onChange(event.target.value)}>
      <option value="">{all}</option>
      {options.map(([option, name]) => <option key={option} value={option}>{name}</option>)}
    </select>
  )
}

function StoredLogs({ project }) {
  const [filters, setFilters] = useState(noFilters)
  const { service, severity } = filters
  const search = useSettled(filters.search)
  const load = useMemo(() => () => loadLogs(project.id, { search, service, severity }), [project.id, search, service, severity])
  const { data, loading, problem, retry, refresh } = useLoad(load, 'The stored logs cannot be read right now. Try again in a moment, or switch to the pod logs.', clusterErrorMessage)
  const loadServices = useCallback(async () => unwrap(await api.get(`/logs/services?${new URLSearchParams({ namespace: project.namespace })}`)), [project.namespace])
  const { data: services = [] } = useLoad(loadServices, '')
  const filtered = search || service || severity

  function choose(name) {
    return (value) => setFilters((now) => ({ ...now, [name]: value }))
  }

  if (data?.mode === 'not_connected') return <NotLive mode="not_connected" project={project} what="logs" />
  return (
    <section aria-label="Stored logs" className="grid gap-4">
      <fieldset aria-label="Log filters" className="log-filters">
        <SearchField label="Search logs" value={filters.search} onChange={choose('search')} />
        <FilterSelect label="Service" all="All services" options={services.map((name) => [name, name])} value={service} onChange={choose('service')} />
        <FilterSelect label="Severity" all="All severities" options={severities} value={severity} onChange={choose('severity')} />
        <Button variant="secondary" icon={RefreshCw} onClick={refresh}>Refresh</Button>
      </fieldset>
      {problem ? <PanelError onRetry={retry}>{problem}</PanelError> : (
        <LogTerminal
          title={project.name} note="Last hour, newest first" rows={data?.rows || []} loading={loading}
          empty={filtered
            ? <>No line of the last hour matches. <button type="button" className="text-link" onClick={() => setFilters(noFilters)}>Clear the filters</button></>
            : 'Nothing was logged in the last hour.'}
        />
      )}
    </section>
  )
}

const views = [['stored', 'Stored logs'], ['pods', 'Pod logs']]

export default function Logs() {
  const projects = useLoad(loadProjects, 'The projects could not be loaded. Check your connection, then try again.')
  const [project, choose] = useProjectChoice(projects.data)
  const [view, setView] = useState('stored')
  const View = view === 'stored' ? StoredLogs : ProjectPodLogs

  return (
    <div className="grid min-w-0 gap-5">
      <header className="page-intro mb-0">
        <div>
          <h1 className="page-title">Logs</h1>
          <p className="page-description">What your deployed projects wrote: stored for searching, or straight from a running pod.</p>
        </div>
        <AskOpsMind projectId={project?.id} source="diagnosis" loading={projects.loading} />
      </header>
      {projects.data?.length !== 0 && (
        <div className="page-actions">
          <ProjectSelect {...projects} project={project} onChoose={choose} />
          {(project || projects.loading) && <ViewSwitch label="Where the logs come from" views={views} value={view} onChange={setView} />}
        </div>
      )}
      <ProjectMissing {...projects} project={project} />
      {project && <View key={project.id} project={project} />}
    </div>
  )
}
