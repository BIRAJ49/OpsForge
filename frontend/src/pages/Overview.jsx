import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import { useEffect, useState } from 'react'
import { useReducedMotion } from 'framer-motion'
import { DashboardMetric, DataSource, StatStrip } from '../components/ui/DashboardPanels'
import { ChartCard, ChartTooltip, SeriesGradient } from '../components/ui/ChartCard'
import { chartState, mergeMetricSeries } from '../utils/metricSeries'
import { api, unwrap } from '../services/api'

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
  return Object.values(grouped)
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

function monitoringSummary(overview, source, operator) {
  const delta = operator ? 'Cluster monitoring' : 'Latest project'
  const final = operator
    ? { label: 'API latency', value: formatMetric(overview?.api_latency_ms, 'ms'), delta: overview?.request_rate == null ? undefined : `${overview.request_rate} req/min` }
    : { label: 'Container restarts (5m)', value: overview?.restarts ?? '—', delta }
  return {
    alerts: { label: 'Active alerts', value: overview?.active_alerts ?? '—', delta: operator ? `Source: ${source}` : delta },
    usage: [
      { label: 'CPU usage', value: formatMetric(overview?.cpu_usage, operator ? '%' : ' cores'), delta },
      { label: 'Memory usage', value: formatMetric(overview?.memory_usage, operator ? '%' : ' MiB'), delta },
      final,
    ],
  }
}

function cpuChartDescription(operator, project) {
  if (operator) return 'Reported cluster averages'
  return project ? `Latest project: ${project.name}` : 'Latest project'
}

function buildOverviewSummary({ projects, incidents, scans, overview, source, loaded, operator }) {
  const openIncidents = incidents.filter((incident) => incident.status !== 'resolved')
  const failedScans = scans.filter((scan) => scan.status !== 'completed')
  const securityIssues = scans.reduce((total, scan) => total + (scan.critical_count || 0) + (scan.high_count || 0) + (scan.medium_count || 0) + (scan.low_count || 0), 0)
  const latestProject = projects[0]
  const monitoring = monitoringSummary(overview, source, operator)
  let projectDetail
  if (latestProject) projectDetail = `Latest: ${latestProject.name}`
  else if (loaded) projectDetail = 'No projects yet'
  return [
    { label: 'Projects', value: loaded ? projects.length : '—', delta: projectDetail },
    { label: 'Deploy targets', value: loaded ? new Set(projects.map((project) => project.deployment_type).filter(Boolean)).size : '—', delta: 'From saved projects' },
    { label: 'Open incidents', value: loaded ? openIncidents.length : '—', delta: loaded ? `${incidents.length} total incidents` : undefined },
    monitoring.alerts,
    { label: 'Security issues', value: loaded ? securityIssues : '—', delta: loaded ? `${failedScans.length} incomplete scans` : undefined },
    ...monitoring.usage,
  ]

}

export default function Overview({ user }) {
  const [overview, setOverview] = useState(null)
  const [metricData, setMetricData] = useState([])
  const [projects, setProjects] = useState([])
  const [incidents, setIncidents] = useState([])
  const [scans, setScans] = useState([])
  const [source, setSource] = useState('loading')
  const reduceMotion = useReducedMotion()
  const operator = user?.role === 'ADMIN'

  useEffect(() => {
    async function loadOverview() {
      try {
        if (!operator) {
          const [projectResponse, incidentResponse, scanResponse] = await Promise.all([
            api.get('/projects'), api.get('/incidents'), api.get('/security/scans'),
          ])
          const observedProjects = unwrap(projectResponse) || []
          setProjects(observedProjects)
          setIncidents(unwrap(incidentResponse) || [])
          setScans(unwrap(scanResponse) || [])
          setSource('api')
          if (observedProjects[0]?.id) {
            try {
              const snapshot = unwrap(await api.get(`/monitoring/projects/${observedProjects[0].id}`))
              const metrics = snapshot?.metrics || {}
              const latest = name => metrics[name]?.data?.at(-1)?.value ?? null
              setOverview({ cpu_usage: latest('cpu_cores'), memory_usage: latest('memory_mib'), restarts: latest('restarts'), active_alerts: snapshot?.alerts_mode === 'prometheus' ? snapshot.alerts.length : null })
              setMetricData(mergeMetricSeries({ cpu: metrics.cpu_cores?.data }))
            } catch {
              setOverview(null)
              setMetricData([])
            }
          }
          return
        }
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
  }, [operator])

  const loaded = source !== 'loading' && source !== 'unavailable'
  const summaryCards = buildOverviewSummary({ projects, incidents, scans, overview, source, loaded, operator })

  return (
    <div className="grid gap-6">
      <header className="page-intro mb-0">
        <div>
          <h1 className="page-title">Overview</h1>
          <p className="page-description">Projects, monitoring, incidents and security scans in one summary.</p>
        </div>
        <DataSource source={source} />
      </header>

      <StatStrip label="Workspace summary" loading={source === 'loading'}>
        {summaryCards.slice(0, 4).map((card) => <DashboardMetric key={card.label} label={card.label} value={card.value} detail={card.delta} loading={source === 'loading'} />)}
      </StatStrip>
      <StatStrip label={operator ? 'Cluster summary' : 'Latest project summary'} loading={source === 'loading'}>
        {summaryCards.slice(4).map((card) => <DashboardMetric key={card.label} label={card.label} value={card.value} detail={card.delta} loading={source === 'loading'} />)}
      </StatStrip>

      <div className="grid gap-6 xl:grid-cols-2">
        <ChartCard title="Projects by deployment target" state={chartState(source, projects.length > 0)} description="Saved project deployment types by environment">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart margin={{ top: 8, right: 24, bottom: 4, left: 4 }} data={loaded ? deploymentChart(projects) : []}>
              <CartesianGrid vertical={false} strokeDasharray="3 3" stroke="var(--forge-rule)" />
              <XAxis dataKey="group" tickLine={false} axisLine={false} minTickGap={18} />
              <YAxis width={40} tickLine={false} axisLine={false} allowDecimals={false} />
              <Tooltip content={<ChartTooltip />} cursor={{ fill: "var(--forge-selected)", opacity: 0.45 }} />
              <Legend wrapperStyle={legendStyle} />
              <Bar isAnimationActive={!reduceMotion} animationDuration={350} dataKey="gitops" name="GitOps" stackId="deploy" fill="var(--series-1)" stroke="var(--forge-surface)" strokeWidth={2} />
              <Bar isAnimationActive={!reduceMotion} animationDuration={350} dataKey="kubernetes" name="Kubernetes" stackId="deploy" fill="var(--series-2)" stroke="var(--forge-surface)" strokeWidth={2} />
              <Bar isAnimationActive={!reduceMotion} animationDuration={350} dataKey="docker" name="Docker" stackId="deploy" fill="var(--series-3)" stroke="var(--forge-surface)" strokeWidth={2} />
              <Bar isAnimationActive={!reduceMotion} animationDuration={350} dataKey="other" name="Other" stackId="deploy" fill="var(--series-other)" stroke="var(--forge-surface)" strokeWidth={2} radius={[4, 4, 0, 0]} />
            </BarChart>
          </ResponsiveContainer>
        </ChartCard>
        <ChartCard title={operator ? 'CPU and memory usage' : 'Project CPU usage'} state={chartState(source, metricData.some(point => point.cpu != null || point.memory != null))} description={cpuChartDescription(operator, projects[0])}>
          <ResponsiveContainer width="100%" height="100%">
            <AreaChart margin={{ top: 8, right: 24, bottom: 4, left: 4 }} data={metricData}>
              <SeriesGradient id="overview-cpu" color="var(--series-1)" />
              <SeriesGradient id="overview-memory" color="var(--series-2)" />
              <CartesianGrid vertical={false} strokeDasharray="3 3" stroke="var(--forge-rule)" />
              <XAxis dataKey="time" tickLine={false} axisLine={false} minTickGap={24} />
              <YAxis width={48} tickLine={false} axisLine={false} unit={operator ? '%' : ' cores'} />
              <Tooltip content={<ChartTooltip />} cursor={{ stroke: "var(--forge-strong-rule)", strokeDasharray: "3 3" }} />
              <Legend wrapperStyle={legendStyle} />
              <Area isAnimationActive={!reduceMotion} animationDuration={350} type="monotone" dataKey="cpu" name="CPU" unit={operator ? '%' : ' cores'} stroke="var(--series-1)" strokeWidth={2} fill="url(#overview-cpu)" fillOpacity={1} />
              {operator ? <Area isAnimationActive={!reduceMotion} animationDuration={350} type="monotone" dataKey="memory" name="Memory" unit="%" stroke="var(--series-2)" strokeWidth={2} fill="url(#overview-memory)" fillOpacity={1} /> : null}
            </AreaChart>
          </ResponsiveContainer>
        </ChartCard>
        <ChartCard title="Incidents by severity" state={chartState(source, incidents.length > 0)} description="Open versus resolved incidents">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart margin={{ top: 8, right: 24, bottom: 4, left: 4 }} data={loaded ? incidentChart(incidents) : []}>
              <CartesianGrid vertical={false} strokeDasharray="3 3" stroke="var(--forge-rule)" />
              <XAxis dataKey="severity" tickLine={false} axisLine={false} minTickGap={12} />
              <YAxis width={40} tickLine={false} axisLine={false} allowDecimals={false} />
              <Tooltip content={<ChartTooltip />} cursor={{ fill: "var(--forge-selected)", opacity: 0.45 }} />
              <Legend wrapperStyle={legendStyle} />
              <Bar isAnimationActive={!reduceMotion} animationDuration={350} dataKey="open" name="Open" fill="var(--forge-danger)" radius={[4, 4, 0, 0]} />
              <Bar isAnimationActive={!reduceMotion} animationDuration={350} dataKey="resolved" name="Resolved" fill="var(--metric-green)" radius={[4, 4, 0, 0]} />
            </BarChart>
          </ResponsiveContainer>
        </ChartCard>
        <ChartCard title="Security findings" state={chartState(source, scans.length > 0)} description="Findings from recorded security scans">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart margin={{ top: 8, right: 24, bottom: 4, left: 4 }} data={loaded ? securityChart(scans) : []}>
              <CartesianGrid vertical={false} strokeDasharray="3 3" stroke="var(--forge-rule)" />
              <XAxis dataKey="severity" tickLine={false} axisLine={false} minTickGap={12} />
              <YAxis width={40} tickLine={false} axisLine={false} allowDecimals={false} />
              <Tooltip content={<ChartTooltip />} cursor={{ fill: "var(--forge-selected)", opacity: 0.45 }} />
              <Legend wrapperStyle={legendStyle} />
              <Bar isAnimationActive={!reduceMotion} animationDuration={350} dataKey="count" name="Findings" fill="var(--series-1)" radius={[4, 4, 0, 0]} />
            </BarChart>
          </ResponsiveContainer>
        </ChartCard>
      </div>
    </div>
  )
}
