import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import { useEffect, useState } from 'react'
import { DashboardMetric, DataSource, StatStrip } from '../components/ui/DashboardPanels'
import { ChartCard } from '../components/ui/ChartCard'
import { mergeMetricSeries } from '../utils/metricSeries'
import { api, unwrap } from '../services/api'

const tooltipStyle = { background: 'var(--forge-surface)', border: '1px solid var(--forge-rule)', borderRadius: 6 }
const legendStyle = { fontSize: 13, color: 'var(--forge-muted)' }

function deploymentChart(projects) {
  const grouped = projects.reduce((acc, project) => {
    const key = project.environment || 'unknown'
    acc[key] ||= { group: key, gitops: 0, kubernetes: 0, docker: 0, other: 0 }
    const deploymentType = project.deployment_type || project.deploymentType || 'other'
    if (deploymentType.includes('gitops')) acc[key].gitops += 1
    else if (deploymentType.includes('kubernetes') || deploymentType.includes('helm')) acc[key].kubernetes += 1
    else if (deploymentType.includes('docker')) acc[key].docker += 1
    else acc[key].other += 1
    return acc
  }, {})
  return Object.values(grouped).length ? Object.values(grouped) : [{ group: 'none', gitops: 0, kubernetes: 0, docker: 0, other: 0 }]
}

function incidentChart(incidents) {
  const severities = ['low', 'medium', 'high', 'critical']
  return severities.map((severity) => ({
    severity,
    open: incidents.filter((incident) => String(incident.severity || '').toLowerCase() === severity && incident.status !== 'resolved').length,
    resolved: incidents.filter((incident) => String(incident.severity || '').toLowerCase() === severity && incident.status === 'resolved').length,
  }))
}

function securityChart(scans) {
  const totals = scans.reduce((acc, scan) => {
    acc.critical += scan.critical_count || 0
    acc.high += scan.high_count || 0
    acc.medium += scan.medium_count || 0
    acc.low += scan.low_count || 0
    return acc
  }, { critical: 0, high: 0, medium: 0, low: 0 })
  return [
    { severity: 'critical', count: totals.critical },
    { severity: 'high', count: totals.high },
    { severity: 'medium', count: totals.medium },
    { severity: 'low', count: totals.low },
  ]
}

function formatMetric(value, unit) {
  return value == null ? '—' : `${value}${unit}`
}

function buildOverviewSummary({ projects, incidents, scans, overview, source, loaded }) {
  const openIncidents = incidents.filter((incident) => incident.status !== 'resolved')
  const failedScans = scans.filter((scan) => scan.status !== 'completed')
  const securityIssues = scans.reduce((total, scan) => total + (scan.critical_count || 0) + (scan.high_count || 0) + (scan.medium_count || 0) + (scan.low_count || 0), 0)
  const latestProject = projects[0]
  let projectDetail
  if (latestProject) projectDetail = `Latest: ${latestProject.name}`
  else if (loaded) projectDetail = 'No projects yet'
  return [
    { label: 'Projects', value: loaded ? projects.length : '—', delta: projectDetail },
    { label: 'Deploy targets', value: loaded ? new Set(projects.map((project) => project.deployment_type).filter(Boolean)).size : '—', delta: 'From saved projects' },
    { label: 'Open incidents', value: loaded ? openIncidents.length : '—', delta: loaded ? `${incidents.length} total incidents` : undefined },
    { label: 'Active alerts', value: overview?.active_alerts ?? '—', delta: `Source: ${source}` },
    { label: 'Security issues', value: loaded ? securityIssues : '—', delta: loaded ? `${failedScans.length} incomplete scans` : undefined },
    { label: 'CPU usage', value: formatMetric(overview?.cpu_usage, '%'), delta: 'Monitoring overview' },
    { label: 'Memory usage', value: formatMetric(overview?.memory_usage, '%'), delta: 'Monitoring overview' },
    { label: 'API latency', value: formatMetric(overview?.api_latency_ms, 'ms'), delta: overview?.request_rate == null ? undefined : `${overview.request_rate} req/min` },
  ]

}

export default function Overview() {
  const [overview, setOverview] = useState(null)
  const [metricData, setMetricData] = useState([])
  const [projects, setProjects] = useState([])
  const [incidents, setIncidents] = useState([])
  const [scans, setScans] = useState([])
  const [source, setSource] = useState('loading')

  useEffect(() => {
    async function loadOverview() {
      try {
        const [overviewResponse, cpuResponse, memoryResponse, requestResponse, projectResponse, incidentResponse, scanResponse] = await Promise.all([
          api.get('/monitoring/overview'),
          api.get('/monitoring/cpu'),
          api.get('/monitoring/memory'),
          api.get('/monitoring/request-rate'),
          api.get('/projects'),
          api.get('/incidents'),
          api.get('/security/scans'),
        ])
        const nextOverview = unwrap(overviewResponse)
        setOverview(nextOverview)
        const series = [cpuResponse, memoryResponse, requestResponse].map(unwrap)
        setMetricData(mergeMetricSeries({ cpu: series[0]?.data, memory: series[1]?.data }))
        setProjects(unwrap(projectResponse) || [])
        setIncidents(unwrap(incidentResponse) || [])
        setScans(unwrap(scanResponse) || [])
        setSource(series.find((item) => /mock|sample|fallback/i.test(item?.mode || ''))?.mode || nextOverview?.mode || 'api')
      } catch {
        setMetricData([])
        setSource('unavailable')
      }
    }
    void loadOverview()
  }, [])

  const loaded = source !== 'loading' && source !== 'unavailable'
  const summaryCards = buildOverviewSummary({ projects, incidents, scans, overview, source, loaded })

  return (
    <div className="grid gap-6">
      <header className="page-intro mb-0">
        <div>
          <h1 className="page-title">Overview</h1>
          <p className="page-description">Projects, monitoring, incidents and security scans in one summary.</p>
        </div>
        <DataSource source={source} />
      </header>

      <StatStrip label="Workspace summary">
        {summaryCards.slice(0, 4).map((card) => <DashboardMetric key={card.label} label={card.label} value={card.value} detail={card.delta} />)}
      </StatStrip>
      <StatStrip label="Cluster summary">
        {summaryCards.slice(4).map((card) => <DashboardMetric key={card.label} label={card.label} value={card.value} detail={card.delta} />)}
      </StatStrip>

      <div className="grid gap-6 xl:grid-cols-2">
        <ChartCard title="Projects by deployment target" description="Saved project deployment types by environment">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={loaded ? deploymentChart(projects) : []}>
              <CartesianGrid strokeDasharray="3 3" stroke="var(--forge-rule)" />
              <XAxis dataKey="group" />
              <YAxis />
              <Tooltip contentStyle={tooltipStyle} />
              <Legend wrapperStyle={legendStyle} />
              <Bar dataKey="gitops" name="GitOps" stackId="deploy" fill="var(--series-1)" stroke="var(--forge-surface)" strokeWidth={2} />
              <Bar dataKey="kubernetes" name="Kubernetes" stackId="deploy" fill="var(--series-2)" stroke="var(--forge-surface)" strokeWidth={2} />
              <Bar dataKey="docker" name="Docker" stackId="deploy" fill="var(--series-3)" stroke="var(--forge-surface)" strokeWidth={2} />
              <Bar dataKey="other" name="Other" stackId="deploy" fill="var(--series-other)" stroke="var(--forge-surface)" strokeWidth={2} radius={[4, 4, 0, 0]} />
            </BarChart>
          </ResponsiveContainer>
        </ChartCard>
        <ChartCard title="CPU and memory usage" description="Reported cluster averages">
          <ResponsiveContainer width="100%" height="100%">
            <AreaChart data={metricData}>
              <CartesianGrid strokeDasharray="3 3" stroke="var(--forge-rule)" />
              <XAxis dataKey="time" />
              <YAxis />
              <Tooltip contentStyle={tooltipStyle} />
              <Legend wrapperStyle={legendStyle} />
              <Area type="monotone" dataKey="cpu" name="CPU" stroke="var(--series-1)" strokeWidth={2} fill="var(--series-1)" fillOpacity={0.12} />
              <Area type="monotone" dataKey="memory" name="Memory" stroke="var(--series-2)" strokeWidth={2} fill="var(--series-2)" fillOpacity={0.12} />
            </AreaChart>
          </ResponsiveContainer>
        </ChartCard>
        <ChartCard title="Incidents by severity" description="Open versus resolved incidents">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={loaded ? incidentChart(incidents) : []}>
              <CartesianGrid strokeDasharray="3 3" stroke="var(--forge-rule)" />
              <XAxis dataKey="severity" />
              <YAxis />
              <Tooltip contentStyle={tooltipStyle} />
              <Legend wrapperStyle={legendStyle} />
              <Bar dataKey="open" name="Open" fill="var(--forge-danger)" radius={[4, 4, 0, 0]} />
              <Bar dataKey="resolved" name="Resolved" fill="var(--metric-green)" radius={[4, 4, 0, 0]} />
            </BarChart>
          </ResponsiveContainer>
        </ChartCard>
        <ChartCard title="Security findings" description="Findings from recorded security scans">
          <ResponsiveContainer width="100%" height="100%">
            <LineChart data={loaded ? securityChart(scans) : []}>
              <CartesianGrid strokeDasharray="3 3" stroke="var(--forge-rule)" />
              <XAxis dataKey="severity" />
              <YAxis />
              <Tooltip contentStyle={tooltipStyle} />
              <Legend wrapperStyle={legendStyle} />
              <Line dataKey="count" name="Findings" stroke="var(--series-1)" strokeWidth={2} dot={{ r: 4 }} />
            </LineChart>
          </ResponsiveContainer>
        </ChartCard>
      </div>
    </div>
  )
}
