import { useEffect, useState } from 'react'
import { Bot, RefreshCw } from 'lucide-react'
import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { useReducedMotion } from 'framer-motion'
import { Button, ButtonLink } from '../components/ui/Button'
import { Card, CardContent, CardHeader } from '../components/ui/Card'
import ProjectAlertIncidents from '../components/monitoring/ProjectAlertIncidents'
import { ChartCard, ChartTooltip } from '../components/ui/ChartCard'
import { DashboardMetric, DataSource, StatStrip } from '../components/ui/DashboardPanels'
import { StatusBadge } from '../components/ui/StatusBadge'
import { Table } from '../components/ui/Table'
import ProjectEvidence from '../components/monitoring/ProjectEvidence'
import { api, apiErrorMessage, unwrap } from '../services/api'
import { mergeMetricSeries } from '../utils/metricSeries'
import ExternalProjectTelemetry from '../components/monitoring/ExternalProjectTelemetry'
import ExternalProjectAlerts from '../components/monitoring/ExternalProjectAlerts'
import ProjectWorkloads from '../components/monitoring/ProjectWorkloads'

const telemetryMetrics = [
  { key: 'cpu_cores', label: 'CPU usage', unit: ' cores' },
  { key: 'memory_mib', label: 'Memory usage', unit: ' MiB' },
  { key: 'restarts', label: 'Container restarts (5m)', unit: '' },
]

function metricChartState(loading, metric, data) {
  if (loading) return 'loading'
  if (!metric || metric.mode === 'unavailable') return 'unavailable'
  return data.length ? 'ready' : 'empty'
}

function resourceEmptyMessage(mode, hasProject) {
  if (mode === 'disabled') return 'Monitoring is disabled for this project.'
  if (mode === 'not_connected') return hasProject ? 'Register the application in GitOps to start monitoring.' : 'Create a project to start monitoring.'
  if (mode === 'unavailable') return 'Live project health is unavailable.'
  return 'Argo CD has not reported any namespaced resources.'
}

const httpMetrics = [
  { key: 'requests_per_minute', label: 'HTTP requests', unit: ' req/min' },
  { key: 'error_rate_percent', label: 'HTTP 5xx error rate', unit: '%' },
  { key: 'p95_latency_ms', label: 'HTTP p95 latency', unit: ' ms' },
]

function MetricReading({ definition, metric }) {
  const latest = metric?.data?.at(-1)?.value
  return <DashboardMetric label={definition.label} value={latest == null ? '—' : `${latest}${definition.unit}`} />
}

function ProjectHttpMetrics({ snapshot, loading }) {
  const source = loading ? 'loading' : snapshot?.http_metrics_mode || 'unavailable'
  return <section className="space-y-4" aria-label="Application HTTP metrics">
    <header className="page-intro mb-0">
      <div><h2 className="text-lg font-semibold">Application HTTP metrics</h2><p className="page-description">Request rate, HTTP 5xx error rate and p95 latency for instrumented project applications.</p></div>
      <DataSource source={source} />
    </header>
    {source === 'disabled' && <p className="text-sm text-slate-400">Application instrumentation and approved namespace-scoped scraping are required before these metrics can be enabled.</p>}
    <StatStrip label="HTTP metrics" loading={loading}>
      {httpMetrics.map(definition => <MetricReading key={definition.key} definition={definition} metric={snapshot?.http_metrics?.[definition.key]} />)}
    </StatStrip>
    <div className="grid gap-6 xl:grid-cols-2">
      {httpMetrics.map(definition => <ProjectMetricChart key={definition.key} metric={snapshot?.http_metrics?.[definition.key]} definition={definition} loading={loading} />)}
    </div>
  </section>
}

function DeploymentHealth({ application, resourceCount, loading }) {
  if (!application) return null
  return <StatStrip label="Deployment health" loading={loading}>
    <DashboardMetric label="Application health" value={application.health_status || 'Unknown'} />
    <DashboardMetric label="Sync state" value={application.sync_status || 'Unknown'} />
    <DashboardMetric label="Observed resources" value={resourceCount} />
    <DashboardMetric label="Last successful sync" value={application.last_synced_revision?.slice(0, 12) || 'Not reported'} />
  </StatStrip>
}

function ProjectMetricChart({ metric, definition, loading }) {
  const reduced = useReducedMotion()
  const data = mergeMetricSeries({ value: metric?.data })
  const state = metricChartState(loading, metric, data)
  return <ChartCard title={definition.label} state={state} description="Selected project · last 30 minutes">
    <ResponsiveContainer width="100%" height="100%">
      <LineChart data={data} margin={{ top: 8, right: 24, bottom: 4, left: 4 }}>
        <CartesianGrid vertical={false} strokeDasharray="3 3" stroke="var(--forge-rule)" />
        <XAxis dataKey="time" tickLine={false} axisLine={false} minTickGap={24} />
        <YAxis width={64} tickLine={false} axisLine={false} unit={definition.unit} />
        <Tooltip content={<ChartTooltip />} />
        <Line dataKey="value" name={definition.label} unit={definition.unit} stroke="var(--series-1)" strokeWidth={2} dot={false} isAnimationActive={!reduced} />
      </LineChart>
    </ResponsiveContainer>
  </ChartCard>
}

export default function ProjectMonitoring() {
  const [projects, setProjects] = useState([])
  const [projectId, setProjectId] = useState('')
  const [snapshot, setSnapshot] = useState(null)
  const [mode, setMode] = useState('loading')
  const [message, setMessage] = useState('')
  const [reload, setReload] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    async function loadProjects() {
      try {
        const list = unwrap(await api.get('/projects', { signal: controller.signal }))
        if (controller.signal.aborted) return
        setProjects(list)
        setProjectId(list.length ? String(list[0].id) : '')
        if (!list.length) setMode('not_connected')
      } catch (error) {
        if (!controller.signal.aborted) {
          setMode('unavailable')
          setMessage(apiErrorMessage(error, 'Could not load projects'))
        }
      }
    }
    void loadProjects()
    return () => controller.abort()
  }, [])

  useEffect(() => {
    if (!projectId) return
    const controller = new AbortController()
    let busy = false
    async function load() {
      if (busy) return
      busy = true
      try {
        const result = unwrap(await api.get(`/monitoring/projects/${projectId}`, { signal: controller.signal }))
        if (controller.signal.aborted) return
        setSnapshot(result)
        setMode(result.mode)
        setMessage('')
      } catch (error) {
        if (!controller.signal.aborted) {
          setSnapshot(null)
          setMode('unavailable')
          setMessage(apiErrorMessage(error, 'Project monitoring is unavailable'))
        }
      } finally {
        busy = false
      }
    }
    void load()
    const interval = window.setInterval(load, 30_000)
    return () => {
      controller.abort()
      window.clearInterval(interval)
    }
  }, [projectId, reload])

  function selectProject(id) {
    setSnapshot(null)
    setMode('loading')
    setMessage('')
    setProjectId(id)
  }

  function refresh() {
    setSnapshot(null)
    setMode('loading')
    setMessage('')
    setReload(value => value + 1)
  }

  const application = snapshot?.application
  const resources = snapshot?.resources || []
  const emptyMessage = resourceEmptyMessage(mode, projects.some(item => String(item.id) === projectId))

  return (
    <section className="space-y-6" aria-label="Project monitoring">
      <div className="page-actions justify-start">
        <label className="sr-only" htmlFor="monitoring-project">Project</label>
        <select
          id="monitoring-project"
          value={projectId}
          onChange={event => selectProject(event.target.value)}
          className="h-10 rounded-md border border-slate-700 bg-slate-950 px-3 text-sm text-slate-100 outline-none focus:border-cyan-400"
        >
          {projects.length ? projects.map(item => <option key={item.id} value={String(item.id)}>{item.name} ({item.environment})</option>) : <option value="">No projects</option>}
        </select>
        <DataSource source={mode} />
        {projectId && <ButtonLink to={`/app/opsmind?project=${projectId}&source=diagnosis`} variant="secondary" icon={Bot}>Ask OpsMind</ButtonLink>}
        <Button variant="secondary" icon={RefreshCw} disabled={!projectId} loading={mode === 'loading'} onClick={refresh}>Reload</Button>
      </div>
      {message ? <p role="alert" className="text-sm text-amber-200">{message}</p> : null}
      {projectId && <ExternalProjectTelemetry key={`external:${projectId}`} projectId={projectId} />}
      {projectId && <ExternalProjectAlerts key={`external-alerts:${projectId}`} projectId={projectId} reload={reload} />}
      {projectId && <ProjectEvidence key={`evidence:${projectId}`} projectId={projectId} />}
      <DeploymentHealth application={application} resourceCount={resources.length} loading={mode === 'loading'} />
      {application?.failure_reason && <p role="alert" className="text-sm text-amber-200">{application.failure_reason}</p>}
      <Card>
        <CardHeader title="Deployment resources" description={application ? `${application.app_name} · ${application.destination_namespace || 'Namespace not reported'}` : 'Live status from the selected project’s registered Argo CD application.'} />
        <CardContent>
          <Table
            label="Project deployment resources"
            columns={[
              { key: 'kind', header: 'Kind' },
              { key: 'name', header: 'Resource' },
              { key: 'namespace', header: 'Namespace' },
              { key: 'sync_status', header: 'Sync', render: row => <StatusBadge status={row.sync_status} /> },
              { key: 'health_status', header: 'Health', render: row => <StatusBadge status={row.health_status} /> },
            ]}
            data={resources.map(resource => ({ ...resource, id: `${resource.kind}/${resource.namespace}/${resource.name}` }))}
            loading={mode === 'loading'}
            emptyMessage={emptyMessage}
          />
          {snapshot?.observed_at && application ? <p className="mt-3 text-xs text-slate-400">Observed at {new Date(snapshot.observed_at).toLocaleString()}. Refreshes every 30 seconds.</p> : null}
        </CardContent>
      </Card>
      {projectId && <ProjectWorkloads key={`${projectId}:${reload}`} projectId={projectId} reload={reload} />}
      <div className="page-intro mb-0">
        <div><h2 className="text-lg font-semibold">Project telemetry</h2><p className="page-description">Prometheus data is restricted to the verified project namespace.</p></div>
        <DataSource source={mode === 'loading' ? 'loading' : snapshot?.metrics_mode || 'unavailable'} />
      </div>
      <StatStrip label="Project resource metrics" loading={mode === 'loading'}>
        {telemetryMetrics.map(definition => <MetricReading key={definition.key} definition={definition} metric={snapshot?.metrics?.[definition.key]} />)}
        <DashboardMetric label="Active alerts" value={snapshot?.alerts_mode === 'prometheus' ? snapshot.alerts.length : '—'} />
      </StatStrip>
      <div className="grid gap-6 xl:grid-cols-2">
        {telemetryMetrics.map(definition => <ProjectMetricChart key={definition.key} metric={snapshot?.metrics?.[definition.key]} definition={definition} loading={mode === 'loading'} />)}
      </div>
      <ProjectHttpMetrics snapshot={snapshot} loading={mode === 'loading'} />
      <Card>
        <ProjectAlertIncidents key={`${projectId}:${reload}`} projectId={projectId} alerts={snapshot?.alerts || []} alertsMode={snapshot?.alerts_mode} loading={mode === 'loading'} />
      </Card>
    </section>
  )
}
