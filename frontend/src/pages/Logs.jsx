import { AlertCircle, Bot, RefreshCw, Search } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Button, ButtonLink } from '../components/ui/Button'
import { api, apiErrorMessage, unwrap } from '../services/api'
import LogTerminal from '../components/monitoring/LogTerminal'
import ProjectPodLogs from '../components/monitoring/ProjectPodLogs'
import './logs-terminal.css'

const filterClass = 'h-11 w-full min-w-0 rounded-md border border-slate-700 bg-slate-900 px-3 text-sm text-slate-100 focus:border-cyan-400'

function emptyLogMessage(mode) {
  if (mode === 'not_connected') return 'An isolated deployment target is required to view logs.'
  if (mode === 'unavailable') return 'Live logs are unavailable.'
  return 'No logs found for the selected filters.'
}

export default function Logs() {
  const [source, setSource] = useState('loki')
  const [rows, setRows] = useState([])
  const [services, setServices] = useState([])
  const [namespaces, setNamespaces] = useState(null)
  const [projects, setProjects] = useState([])
  const [filters, setFilters] = useState({ namespace: '', service: '', severity: '', search: '' })
  const [meta, setMeta] = useState({ mode: 'loading', error: null })
  const [loading, setLoading] = useState(false)
  const [refreshKey, setRefreshKey] = useState(0)
  const [error, setError] = useState('')
  const namespace = filters.namespace || namespaces?.[0] || ''
  const selectedProject = projects.find(project => project.namespace === namespace)

  useEffect(() => {
    const controller = new AbortController()

    async function loadNamespaces() {
      try {
        const projects = unwrap(await api.get('/projects', { signal: controller.signal }))
        const requested = new URLSearchParams(window.location.search).get('project')
        const selected = requested ? projects.filter(project => String(project.id) === requested) : projects
        const projectNamespaces = selected.map(project => project.namespace).filter(value => /^opsforge-tenant-[a-f0-9]{32}-(dev|staging|prod)$/.test(value || ''))
        if (controller.signal.aborted) return
        setProjects(projects)
        setNamespaces([...new Set(projectNamespaces)].sort((left, right) => left.localeCompare(right)))
        if (!projectNamespaces.length) setMeta({ mode: 'not_connected', error: null })
      } catch {
        if (!controller.signal.aborted) {
          setNamespaces([])
          setMeta({ mode: 'unavailable', error: null })
          setError('Could not load project namespaces')
        }
      }
    }

    void loadNamespaces()
    return () => controller.abort()
  }, [])

  useEffect(() => {
    if (source !== 'loki' || !namespaces || !namespace) return
    let active = true

    async function loadServices() {
      try {
        const params = new URLSearchParams()
        if (namespace) params.set('namespace', namespace)
        const result = unwrap(await api.get(`/logs/services?${params.toString()}`))
        if (active) setServices(result)
      } catch {
        if (active) setServices([])
      }
    }
    void loadServices()
    return () => { active = false }
  }, [source, namespace, namespaces])

  useEffect(() => {
    if (source !== 'loki' || !namespaces || !namespace) return
    let active = true

    async function loadLogs() {
      setLoading(true)
      setRows([])
      setMeta({ mode: 'loading', error: null })
      setError('')
      try {
        const params = new URLSearchParams()
        if (namespace) params.set('namespace', namespace)
        if (filters.service) params.set('service', filters.service)
        if (filters.severity) params.set('severity', filters.severity)
        if (filters.search) params.set('search', filters.search)
        params.set('limit', '500')
        const data = unwrap(await api.get(`/logs?${params.toString()}`))
        if (!active) return
        if (data?.mode === 'loki') {
          setRows(data.rows || [])
          setMeta({ mode: 'loki', error: null })
        } else {
          setRows([])
          setMeta({ mode: 'unavailable', error: true })
        }
      } catch (requestError) {
        if (!active) return
        setError(apiErrorMessage(requestError, 'Could not load logs'))
        setRows([])
        setMeta({ mode: 'unavailable', error: null })
      } finally {
        if (active) setLoading(false)
      }
    }
    void loadLogs()
    return () => { active = false }
  }, [source, filters, namespace, namespaces, refreshKey])

  function changeNamespace(event) {
    setFilters(value => ({ ...value, namespace: event.target.value, service: '' }))
  }

  const namespacePicker = <select aria-label="Namespace" value={namespace} disabled={!namespaces?.length} onChange={changeNamespace} className={filterClass}>
    {!namespaces?.length && <option value="">No isolated project</option>}
    {namespaces?.map((name) => {
      const project = projects.find(item => item.namespace === name)
      return <option key={name} value={name}>{project?.name || name}</option>
    })}
  </select>

  return (
    <div className="min-w-0">
      <header className="page-intro">
        <div>
          <h1 className="page-title">Logs</h1>
          <p className="page-description">Live logs from the selected isolated project, with service, severity, and text filters.</p>
        </div>
        <div className="page-actions">
          <ButtonLink to={selectedProject ? `/app/opsmind?project=${selectedProject.id}&source=diagnosis` : "/app/opsmind?source=diagnosis"} variant="secondary" icon={Bot}>Ask OpsMind</ButtonLink>
          <Button variant="secondary" icon={RefreshCw} loading={source === 'loki' && loading} onClick={() => setRefreshKey((value) => value + 1)}>Refresh</Button>
        </div>
      </header>

      <div className="page-actions justify-start mb-4" role="group" aria-label="Log source">
        <Button variant={source === 'loki' ? 'primary' : 'secondary'} aria-pressed={source === 'loki'} onClick={() => setSource('loki')}>Loki logs</Button>
        <Button variant={source === 'kubernetes' ? 'primary' : 'secondary'} aria-pressed={source === 'kubernetes'} onClick={() => setSource('kubernetes')}>Pod logs</Button>
      </div>
      {source === 'kubernetes' && <div className="space-y-4">
        <div className="max-w-md">{namespacePicker}</div>
        {selectedProject?.id ? <ProjectPodLogs key={`${selectedProject.id}:${refreshKey}`} projectId={selectedProject.id} namespace={namespace} /> : <p className="text-sm text-slate-400">Select an isolated project to inspect its pod logs.</p>}
      </div>}
      {source === 'loki' && <div className="space-y-4">
        {meta.error || error ? (
          <output className="flex items-start gap-2 rounded-md border border-amber-500/40 bg-amber-500/10 px-3 py-2 text-sm text-amber-100">
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
            <span>{error || 'Live project logs are unavailable.'}</span>
          </output>
        ) : null}
        <div role="group" aria-label="Log filters" className="grid gap-2.5 sm:grid-cols-2 xl:grid-cols-[minmax(0,1fr)_repeat(3,minmax(0,10.5rem))]">
          <label className="relative">
            <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-500" aria-hidden="true" />
            <input aria-label="Search logs" value={filters.search} onChange={(event) => setFilters((value) => ({ ...value, search: event.target.value }))} className={`${filterClass} pl-10`} placeholder="Search logs" />
          </label>
          {namespacePicker}
          <select aria-label="Service" value={filters.service} onChange={(event) => setFilters((value) => ({ ...value, service: event.target.value }))} className={filterClass}>
            <option value="">All services</option>
            {services.map((service) => <option key={service} value={service}>{service}</option>)}
          </select>
          <select aria-label="Severity" value={filters.severity} onChange={(event) => setFilters((value) => ({ ...value, severity: event.target.value }))} className={filterClass}>
            <option value="">All severities</option>
            <option value="INFO">Info</option>
            <option value="WARNING">Warning</option>
            <option value="ERROR">Error</option>
            <option value="CRITICAL">Critical</option>
          </select>
        </div>
        <LogTerminal namespace={namespace} mode={meta.mode} rows={rows} loading={loading} emptyMessage={emptyLogMessage(meta.mode)} />
      </div>}
    </div>
  )
}
