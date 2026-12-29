import { useState } from 'react'
import { ChartCard } from '../components/ui/ChartCard'
import { DashboardMetric, StatStrip } from '../components/ui/DashboardPanels'
import { Notice } from '../components/ui/Notice'
import { PanelError } from '../components/ui/PanelState'
import { SeriesChart } from '../components/ui/SeriesChart'
import { ViewSwitch } from '../components/ui/ViewSwitch'
import { useLoad } from '../hooks/useLoad'
import { api, clusterErrorMessage, unwrap } from '../services/api'
import { chartState, mergeMetricSeries } from '../utils/metricSeries'
import ProjectMonitoring from './ProjectMonitoring'

const charts = [
  { key: 'cpu', path: 'cpu', title: 'CPU usage', text: 'Average of all nodes', name: 'CPU', unit: '%' },
  { key: 'memory', path: 'memory', title: 'Memory usage', text: 'Average of all nodes', name: 'Memory', unit: '%' },
  { key: 'requests', path: 'request-rate', title: 'API requests', text: 'To the Kubernetes API, per minute', name: 'Requests', unit: ' per minute' },
  { key: 'errors', path: 'error-rate', title: 'API errors', text: 'Share of requests answered with 5xx', name: 'Errors', unit: '%', color: 'var(--forge-danger)' },
  { key: 'latency', path: 'latency', title: 'API response time', text: 'Milliseconds, 95% of requests are faster', name: 'Response time', unit: ' ms' },
]

async function loadCluster() {
  const [overview, ...series] = (await Promise.all(
    ['overview', ...charts.map(({ path }) => path)].map((path) => api.get(`/monitoring/${path}`)),
  )).map((response) => unwrap(response))
  const keyed = (pick) => Object.fromEntries(charts.map(({ key }, index) => [key, pick(series[index] || {})]))
  return {
    overview: overview || {},
    modes: keyed(({ mode }) => mode),
    // Every answer has its own clock times, so each chart keeps its own points.
    points: keyed(({ data }) => mergeMetricSeries({ value: data })),
  }
}

function percent(value) {
  return value == null ? undefined : `${value}%`
}

function ClusterCharts({ modes = {}, points = {}, loading }) {
  return (
    <div className="grid gap-6 xl:grid-cols-6">
      {charts.map(({ key, title, text, name, unit, color = 'var(--series-1)' }, index) => (
        <ChartCard key={key} className={index < 2 ? 'xl:col-span-3' : 'xl:col-span-2'} title={title} description={text} state={chartState(loading ? 'loading' : modes[key], Boolean(points[key]?.some((point) => point.value != null)))}>
          <SeriesChart data={points[key]} unit={unit} lines={[['value', name, color]]} />
        </ChartCard>
      ))}
    </div>
  )
}

function ClusterMonitoring() {
  const { data, problem, loading, retry } = useLoad(loadCluster, 'The cluster metrics could not be loaded. Check your connection, then try again.', clusterErrorMessage)
  if (problem) return <PanelError onRetry={retry}>{problem}</PanelError>
  const { overview = {} } = data || {}
  if (overview.mode === 'disabled') {
    return <Notice tone="warning">Prometheus is not connected to this server, so there are no cluster metrics to show.</Notice>
  }

  return (
    <section className="grid gap-6" aria-label="Cluster overview">
      {overview.mode === 'mock' && <Notice tone="warning">These are sample numbers. This development server is not connected to Prometheus.</Notice>}
      {overview.mode === 'unavailable' && <PanelError onRetry={retry}>OpsForge cannot reach Prometheus right now. Try again in a moment.</PanelError>}
      <StatStrip label="Cluster summary" loading={loading}>
        <DashboardMetric label="CPU" loading={loading} value={percent(overview.cpu_usage)} />
        <DashboardMetric label="Memory" loading={loading} value={percent(overview.memory_usage)} />
        <DashboardMetric label="API requests per minute" loading={loading} value={overview.request_rate} />
        <DashboardMetric label="Active alerts" loading={loading} value={overview.active_alerts} tone={overview.active_alerts ? 'rose' : undefined} />
        <DashboardMetric label="Container restarts" loading={loading} value={overview.pod_restarts} detail="In the last 5 minutes" />
      </StatStrip>
      <ClusterCharts {...data} loading={loading} />
    </section>
  )
}

const views = [['cluster', 'Cluster'], ['project', 'Projects']]

export default function Monitoring({ user }) {
  const operator = user?.role === 'ADMIN'
  const [view, setView] = useState(operator ? 'cluster' : 'project')
  return (
    <div className="grid gap-6">
      <header className="page-intro mb-0">
        <div>
          <h1 className="page-title">Monitoring</h1>
          <p className="page-description">{operator ? 'The state of the cluster and of every deployed project.' : 'Health, metrics and alerts of your deployed projects.'}</p>
        </div>
        {operator && <ViewSwitch label="What to monitor" views={views} value={view} onChange={setView} />}
      </header>
      {view === 'cluster' ? <ClusterMonitoring /> : <ProjectMonitoring operator={operator} />}
    </div>
  )
}
