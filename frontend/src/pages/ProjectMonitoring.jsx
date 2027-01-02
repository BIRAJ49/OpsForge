import { RefreshCw } from 'lucide-react'
import { useState } from 'react'
import { AskOpsMind } from '../components/AskOpsMind'
import ExternalProjectTelemetry from '../components/monitoring/ExternalProjectTelemetry'
import { NotLive } from '../components/monitoring/NotLive'
import ProjectAlertIncidents from '../components/monitoring/ProjectAlertIncidents'
import ProjectEvidence from '../components/monitoring/ProjectEvidence'
import ProjectWorkloads from '../components/monitoring/ProjectWorkloads'
import { usePolling } from '../components/monitoring/usePollingSnapshot'
import { ProjectMissing, ProjectSelect } from '../components/ProjectSelect'
import { Button } from '../components/ui/Button'
import { Card, CardContent, CardHeader } from '../components/ui/Card'
import { ChartCard } from '../components/ui/ChartCard'
import { DashboardMetric, StatStrip } from '../components/ui/DashboardPanels'
import { Notice } from '../components/ui/Notice'
import { PanelError } from '../components/ui/PanelState'
import { SeriesChart } from '../components/ui/SeriesChart'
import { StatusBadge } from '../components/ui/StatusBadge'
import { Table } from '../components/ui/Table'
import { Time } from '../components/ui/Time'
import { useLoad } from '../hooks/useLoad'
import { useProjectChoice } from '../hooks/useProjectChoice'
import { clusterErrorMessage } from '../services/api'
import { isNotLive } from '../utils/liveMode'
import { chartState, mergeMetricSeries } from '../utils/metricSeries'
import { canDeploy, loadProjects } from '../utils/projects'
import { statusLabel, statusTone } from '../utils/status'

const resourceMetrics = [
  { key: 'cpu_cores', label: 'CPU usage', unit: ' cores', per: 'Cores, last 30 minutes' },
  { key: 'memory_mib', label: 'Memory usage', unit: ' MiB', per: 'MiB, last 30 minutes' },
  { key: 'restarts', label: 'Container restarts', unit: '', per: 'In the 5 minutes before each point' },
]

const httpMetrics = [
  { key: 'requests_per_minute', label: 'Requests', unit: ' per minute', per: 'Per minute, last 30 minutes' },
  { key: 'error_rate_percent', label: 'Server errors', unit: '%', per: 'Share of requests answered with 5xx' },
  { key: 'p95_latency_ms', label: 'Response time', unit: ' ms', per: 'Milliseconds, 95% of requests are faster' },
]

const resourceColumns = [
  { key: 'kind', header: 'Kind' },
  { key: 'name', header: 'Resource' },
  { key: 'sync_status', header: 'Sync', render: (row) => <StatusBadge status={row.sync_status} /> },
  { key: 'health_status', header: 'Health', render: (row) => <StatusBadge status={row.health_status} /> },
]

function Metrics({ id, title, text, definitions, metrics }) {
  return (
    <section aria-labelledby={id} className="grid gap-4">
      <div>
        <h2 id={id} className="page-section-title">{title}</h2>
        <p className="page-description">{text}</p>
      </div>
      <StatStrip label={title}>
        {definitions.map(({ key, label, unit }) => <DashboardMetric key={key} label={label} value={metrics[key]?.data?.at(-1)?.value} unit={unit} />)}
      </StatStrip>
      <div className="grid gap-4 xl:grid-cols-3">
        {definitions.map(({ key, label, unit, per }) => {
          const series = mergeMetricSeries({ value: metrics[key]?.data })
          return (
            <ChartCard key={key} title={label} description={per} state={chartState(metrics[key]?.mode || 'unavailable', series.length > 0)}>
              <SeriesChart data={series} unit={unit} lines={[['value', label, 'var(--series-1)']]} />
            </ChartCard>
          )
        })}
      </div>
    </section>
  )
}

function LiveSections({ snapshot }) {
  const { application, resources = [], metrics = {}, http_metrics: http = {}, http_metrics_mode: httpMode } = snapshot
  return (
    <>
      {application?.failure_reason && <Notice tone="warning">{application.failure_reason}</Notice>}
      <Card>
        <CardHeader title="Deployed resources" description={application?.destination_namespace ? `What Argo CD keeps in the namespace ${application.destination_namespace}.` : 'What Argo CD deployed for this project.'} />
        <CardContent>
          <Table
            label="Deployed resources"
            columns={resourceColumns}
            data={resources.map((resource) => ({ ...resource, id: `${resource.kind}/${resource.namespace}/${resource.name}` }))}
            emptyMessage="Argo CD has not reported any resources yet."
          />
        </CardContent>
      </Card>
      <Metrics id="resource-metrics-title" title="CPU, memory and restarts" text="Measured by Prometheus in the namespace of this project." definitions={resourceMetrics} metrics={metrics} />
      {httpMode === 'disabled' ? (
        <section aria-labelledby="http-metrics-title">
          <h2 id="http-metrics-title" className="page-section-title">Requests and response times</h2>
          <p className="page-description">Your application does not report these yet. It has to offer Prometheus metrics, and an admin has to allow collecting them.</p>
        </section>
      ) : (
        <Metrics id="http-metrics-title" title="Requests and response times" text="Reported by your application and collected by Prometheus." definitions={httpMetrics} metrics={http} />
      )}
    </>
  )
}

function HealthStrip({ snapshot, loading }) {
  const { application, alerts = [], alerts_mode: alertsMode } = snapshot || {}
  const commit = application?.last_synced_revision?.slice(0, 12)
  return (
    <StatStrip label="Deployment health" loading={loading}>
      <DashboardMetric label="Health" loading={loading} value={statusLabel(application?.health_status)} tone={statusTone(application?.health_status)} />
      <DashboardMetric label="Sync with Git" loading={loading} value={statusLabel(application?.sync_status)} tone={statusTone(application?.sync_status)} />
      <DashboardMetric label="Active alerts" loading={loading} value={alertsMode === 'prometheus' ? alerts.length : undefined} tone={alerts.length ? 'rose' : undefined} />
      <DashboardMetric label="Last synced commit" loading={loading} value={commit || 'None yet'} />
    </StatStrip>
  )
}

/** Asks again whenever `reload` changes, and keeps what it shows until the answer comes. */
function ProjectHealth({ project, operator, reload, onRetry }) {
  const [{ data: snapshot, error }] = usePolling(`/monitoring/projects/${project.id}`, reload)
  const loading = !snapshot && !error
  const mode = snapshot?.mode
  const unreachable = error || mode === 'unavailable'
  const live = Boolean(snapshot) && mode !== 'unavailable' && !isNotLive(mode)
  // Where the server runs no apps, the part about a cluster of your own says what to do.
  const explained = isNotLive(mode) && (mode === 'disabled' || canDeploy(project))

  return (
    <>
      {unreachable && (
        <PanelError onRetry={onRetry}>
          {error ? clusterErrorMessage(error, 'The live data of this project could not be loaded. Check your connection, then try again.') : 'OpsForge cannot reach Argo CD right now. Try again in a moment.'}
          {live && <> Everything below is from <Time value={snapshot.observed_at} exact />.</>}
        </PanelError>
      )}
      {(loading || live) && (
        <div className="grid gap-2">
          <HealthStrip snapshot={snapshot} loading={loading} />
          {live && !error && <p className="text-sm text-slate-400">Updated <Time value={snapshot.observed_at} exact />. Refreshes every 30 seconds.</p>}
        </div>
      )}
      {live && <LiveSections snapshot={snapshot} />}
      {explained && <NotLive mode={mode} project={project} linked={!operator} />}
      {!loading && mode !== 'disabled' && <ProjectWorkloads projectId={project.id} reload={reload} optional={!live} />}
      {!loading && <ProjectAlertIncidents projectId={project.id} reload={reload} live={live} alerts={snapshot?.alerts || []} readable={snapshot?.alerts_mode === 'prometheus'} />}
      {live && <ProjectEvidence projectId={project.id} linked={!operator} />}
      {!loading && <ExternalProjectTelemetry projectId={project.id} reload={reload} linked={!operator} />}
    </>
  )
}

export default function ProjectMonitoring({ operator = false }) {
  const projects = useLoad(loadProjects, 'The projects could not be loaded. Check your connection, then try again.')
  const [project, choose] = useProjectChoice(projects.data)
  const [reload, setReload] = useState(0)
  const [attempt, setAttempt] = useState(0)

  return (
    <section className="dashboard" aria-label="Project monitoring">
      {projects.data?.length !== 0 && (
        <div className="page-actions">
          <ProjectSelect {...projects} project={project} onChoose={choose} />
          <Button variant="secondary" icon={RefreshCw} disabled={!project} onClick={() => setReload(reload + 1)}>Reload</Button>
          {!operator && <AskOpsMind projectId={project?.id} source="diagnosis" loading={projects.loading} />}
        </div>
      )}
      <ProjectMissing {...projects} project={project} />
      {project && <ProjectHealth key={`${project.id}:${attempt}`} project={project} operator={operator} reload={reload} onRetry={() => setAttempt(attempt + 1)} />}
    </section>
  )
}
