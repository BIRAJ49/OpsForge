import { useMemo } from 'react'
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { Link } from 'react-router-dom'
import { NotLive } from '../components/monitoring/NotLive'
import { NoProjects } from '../components/ProjectPicker'
import { ChartCard, ChartTooltip } from '../components/ui/ChartCard'
import { chartMargin, legendStyle } from '../components/ui/chartStyle'
import { DashboardMetric, StatStrip } from '../components/ui/DashboardPanels'
import { PanelError, SkeletonText } from '../components/ui/PanelState'
import { SeriesChart } from '../components/ui/SeriesChart'
import { useLoad } from '../hooks/useLoad'
import { useReducedMotion } from '../hooks/useReducedMotion'
import { clusterErrorMessage } from '../services/api'
import { counted } from '../utils/format'
import { isNotLive } from '../utils/liveMode'
import { loadedChartState } from '../utils/metricSeries'
import {
  findingsBySeverity,
  incidentsBySeverity,
  loadProjectFigures,
  loadRecords,
  openIncidents,
  projectsByEnvironment,
} from '../utils/overview'
import { findingTotal, latestScans } from '../utils/scans'

const MAIN_SERIES = 'var(--series-1)'
const targets = [
  ['gitops', 'GitOps', MAIN_SERIES],
  ['kubernetes', 'Kubernetes and Helm', 'var(--series-2)'],
  ['docker', 'Docker', 'var(--series-3)'],
  ['other', 'Other', 'var(--series-other)'],
]
const incidentStates = [
  ['open', 'Open', 'var(--forge-danger)'],
  ['resolved', 'Resolved', 'var(--metric-green)'],
]
const findings = [['count', 'Findings', MAIN_SERIES]]

/** Counts per category. `bars` is a list of [key, name, colour]; bars without a value anywhere are left out. */
function CountChart({ data, bars, stacked = false }) {
  const still = useReducedMotion()
  const shown = bars.filter(([key]) => data.some((row) => row[key]))
  return (
    <ResponsiveContainer width="100%" height="100%">
      <BarChart margin={{ ...chartMargin, right: 12 }} data={data}>
        <CartesianGrid vertical={false} strokeDasharray="3 3" stroke="var(--forge-rule)" />
        <XAxis dataKey="label" tickLine={false} axisLine={false} minTickGap={12} />
        <YAxis width="auto" tickLine={false} axisLine={false} allowDecimals={false} />
        <Tooltip content={<ChartTooltip />} cursor={{ fill: 'var(--forge-selected)', opacity: 0.45 }} />
        {shown.length > 1 && <Legend wrapperStyle={legendStyle} />}
        {shown.map(([key, name, color], index) => (
          <Bar
            key={key} dataKey={key} name={name} fill={color} maxBarSize={72}
            stackId={stacked ? 'all' : undefined} stroke="var(--forge-surface)" strokeWidth={2}
            radius={!stacked || index === shown.length - 1 ? [4, 4, 0, 0] : 0}
            isAnimationActive={!still} animationDuration={350}
          />
        ))}
      </BarChart>
    </ResponsiveContainer>
  )
}

function RecordFigures({ data, loading }) {
  const { projects = [], incidents = [], scans = [] } = data || {}
  const incomplete = scans.filter(({ status }) => status !== 'completed').length
  return (
    <StatStrip label="Workspace summary" loading={loading}>
      <DashboardMetric label="Projects" loading={loading} value={projects.length} detail={projects.length ? `Latest: ${projects[0].name}` : 'None yet'} />
      <DashboardMetric label="Deployment targets" loading={loading} value={new Set(projects.map((project) => project.deployment_type)).size} detail="Across all projects" />
      <DashboardMetric label="Open incidents" loading={loading} value={openIncidents(incidents).length} detail={`${incidents.length} in total`} />
      <DashboardMetric label="Security findings" loading={loading} value={findingTotal(latestScans(scans))} detail={incomplete ? `${counted(incomplete, 'scan')} did not finish` : 'In the latest scans'} />
    </StatStrip>
  )
}

/** Without a `project` it keeps the place free until it is known which one is the latest. */
function LiveFigures({ project, figures: { data = {}, loading, problem, retry } }) {
  return (
    <section className="dashboard-section" aria-labelledby="live-figures-title">
      <div className="dashboard-section-head">
        <h2 id="live-figures-title" className="page-section-title">Latest project: {project ? project.name : <SkeletonText width="8rem" />}</h2>
        {project && <Link to={`/app/monitoring?project=${project.id}`}>Open monitoring</Link>}
      </div>
      {problem && <PanelError onRetry={retry}>{problem}</PanelError>}
      {isNotLive(data.mode) && <NotLive mode={data.mode} project={project} />}
      {!problem && !isNotLive(data.mode) && (
        <StatStrip label="Latest project summary" loading={loading}>
          <DashboardMetric label="Active alerts" loading={loading} value={data.alerts} tone={data.alerts ? 'rose' : undefined} />
          <DashboardMetric label="CPU usage" loading={loading} value={data.cpu} unit=" cores" />
          <DashboardMetric label="Memory usage" loading={loading} value={data.memory} unit=" MiB" />
          <DashboardMetric label="Container restarts" loading={loading} value={data.restarts} detail="In the last 5 minutes" />
        </StatStrip>
      )}
    </section>
  )
}

function Charts({ records, figures }) {
  const { projects = [], incidents = [], scans = [] } = records.data || {}
  const series = figures.data?.series || []
  return (
    <div className="grid gap-6 xl:grid-cols-2">
      <ChartCard title="Projects by deployment target" description="Per environment" state={loadedChartState(records, projects.length > 0)}>
        <CountChart data={projectsByEnvironment(projects)} bars={targets} stacked />
      </ChartCard>
      <ChartCard title="CPU usage of the latest project" description="Cores, last 30 minutes" state={loadedChartState(figures, series.length > 0)}>
        <SeriesChart data={series} unit=" cores" lines={[['cpu', 'CPU', MAIN_SERIES]]} />
      </ChartCard>
      <ChartCard title="Incidents by severity" description="Open and resolved" state={loadedChartState(records, incidents.length > 0)} empty="No incidents so far.">
        <CountChart data={incidentsBySeverity(incidents)} bars={incidentStates} />
      </ChartCard>
      <ChartCard title="Security findings" description="From the latest finished scan of each project and type" state={loadedChartState(records, scans.length > 0)} empty="No scans yet. Start one on the Security page.">
        <CountChart data={findingsBySeverity(scans)} bars={findings} />
      </ChartCard>
    </div>
  )
}

export default function Overview() {
  const records = useLoad(loadRecords, 'The overview could not be loaded. Check your connection, then try again.')
  const project = records.data?.projects[0]
  const projectId = project?.id
  const loadLatest = useMemo(() => projectId ? () => loadProjectFigures(projectId) : null, [projectId])
  const figures = useLoad(loadLatest, 'The live figures could not be loaded. Check your connection, then try again.', clusterErrorMessage)
  const empty = records.data && !project

  return (
    <div className="dashboard">
      <header className="page-intro mb-0">
        <div>
          <h1 className="page-title">Overview</h1>
          <p className="page-description">Your projects, their live figures, incidents and security scans at a glance.</p>
        </div>
      </header>
      {records.problem ? <PanelError onRetry={records.retry}>{records.problem}</PanelError> : <RecordFigures {...records} />}
      {empty && <div className="ruled-panel"><NoProjects /></div>}
      {!empty && !records.problem && (
        <>
          <LiveFigures project={project} figures={figures} />
          <Charts records={records} figures={figures} />
        </>
      )}
    </div>
  )
}
