import {
  Area,
  AreaChart,
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import { useEffect, useState } from 'react'
import { Bot } from 'lucide-react'
import { ButtonLink } from '../components/ui/Button'
import { useReducedMotion } from 'framer-motion'
import { ChartCard, ChartTooltip, SeriesGradient } from '../components/ui/ChartCard'
import { DashboardMetric, DataSource, StatStrip } from '../components/ui/DashboardPanels'
import { chartState, mergeMetricSeries } from '../utils/metricSeries'
import { api, unwrap } from '../services/api'
import ProjectMonitoring from './ProjectMonitoring'
import { Button } from '../components/ui/Button'

function axisChart(children, unit = "") {
  return (
    <>
      <CartesianGrid vertical={false} strokeDasharray="3 3" stroke="var(--forge-rule)" />
      <XAxis dataKey="time" tickLine={false} axisLine={false} minTickGap={24} />
      <YAxis width={48} tickLine={false} axisLine={false} unit={unit} />
      <Tooltip content={<ChartTooltip />} cursor={{ stroke: "var(--forge-strong-rule)", strokeDasharray: "3 3" }} />
      {children}
    </>
  )
}

function ClusterMonitoring() {
  const [data, setData] = useState([])
  const [overview, setOverview] = useState(null)
  const [source, setSource] = useState('loading')
  const [seriesModes, setSeriesModes] = useState({})
  const reduceMotion = useReducedMotion()
  const stateFor = key => chartState(seriesModes[key] || source, data.some(point => point[key] != null))

  useEffect(() => {
    async function loadMonitoring() {
      try {
        const [overviewResult, cpu, memory, requests, errors, latency] = await Promise.all([
          api.get('/monitoring/overview'),
          api.get('/monitoring/cpu'),
          api.get('/monitoring/memory'),
          api.get('/monitoring/request-rate'),
          api.get('/monitoring/error-rate'),
          api.get('/monitoring/latency'),
        ])
        const summary = unwrap(overviewResult)
        const series = [cpu, memory, requests, errors, latency].map(unwrap)
        setOverview(summary)
        setSource(series.find((item) => /mock|sample|fallback/i.test(item?.mode || ''))?.mode || summary?.mode || 'api')
        const keys = ['cpu', 'memory', 'requests', 'errors', 'latency']
        setSeriesModes(Object.fromEntries(keys.map((key, index) => [key, series[index]?.mode])))
        setData(mergeMetricSeries(Object.fromEntries(keys.map((key, index) => [key, series[index]?.data]))))
      } catch {
        setData([])
        setSource('unavailable')
      }
    }
    void loadMonitoring()
  }, [])

  return (
    <div className="grid gap-6">
      <header className="page-intro mb-0">
        <div>
          <h2 className="page-title">Cluster overview</h2>
          <p className="page-description">Platform-wide Prometheus metrics, not the selected project's metrics. Missing or unavailable measurements are shown explicitly.</p>
        </div>
        <div className="page-actions"><DataSource source={source} /><ButtonLink to="/app/opsmind?source=monitoring" variant="secondary" icon={Bot}>Ask OpsMind</ButtonLink></div>
      </header>
      <StatStrip label="Cluster summary" loading={source === 'loading'}>
        {[
          ['CPU', overview?.cpu_usage == null ? '—' : `${overview.cpu_usage}%`],
          ['Memory', overview?.memory_usage == null ? '—' : `${overview.memory_usage}%`],
          ['API requests per minute', overview?.request_rate ?? '—'],
          ['Active alerts', overview?.active_alerts ?? '—'],
        ].map(([label, value]) => <DashboardMetric key={label} label={label} value={value} loading={source === 'loading'} />)}
      </StatStrip>
      <div className="grid gap-6 xl:grid-cols-2">
        <ChartCard title="CPU usage" state={stateFor('cpu')} description="Average cluster CPU utilization">
          <ResponsiveContainer width="100%" height="100%">
            <AreaChart margin={{ top: 8, right: 24, bottom: 4, left: 4 }} data={data}><SeriesGradient id="monitor-cpu" color="var(--series-1)" />{axisChart(<Area type="linear" dataKey="cpu" name="CPU" unit="%" stroke="var(--series-1)" strokeWidth={2} fill="url(#monitor-cpu)" fillOpacity={1} isAnimationActive={!reduceMotion} animationDuration={350} />, "%")}</AreaChart>
          </ResponsiveContainer>
        </ChartCard>
        <ChartCard title="Memory usage" state={stateFor('memory')} description="Average cluster memory utilization">
          <ResponsiveContainer width="100%" height="100%">
            <AreaChart margin={{ top: 8, right: 24, bottom: 4, left: 4 }} data={data}><SeriesGradient id="monitor-memory" color="var(--series-1)" />{axisChart(<Area type="linear" dataKey="memory" name="Memory" unit="%" stroke="var(--series-1)" strokeWidth={2} fill="url(#monitor-memory)" fillOpacity={1} isAnimationActive={!reduceMotion} animationDuration={350} />, "%")}</AreaChart>
          </ResponsiveContainer>
        </ChartCard>
        <ChartCard title="API request rate" state={stateFor('requests')} description="Kubernetes API requests per minute">
          <ResponsiveContainer width="100%" height="100%">
            <LineChart margin={{ top: 8, right: 24, bottom: 4, left: 4 }} data={data}>{axisChart(<Line dataKey="requests" name="Requests" unit=" req/min" stroke="var(--series-1)" strokeWidth={2} dot={false} activeDot={{ r: 4 }} isAnimationActive={!reduceMotion} animationDuration={350} />)}</LineChart>
          </ResponsiveContainer>
        </ChartCard>
        <ChartCard title="API error rate" state={stateFor('errors')} description="Kubernetes API 5xx percentage">
          <ResponsiveContainer width="100%" height="100%">
            <LineChart margin={{ top: 8, right: 24, bottom: 4, left: 4 }} data={data}>{axisChart(<Line dataKey="errors" name="5xx errors" unit="%" stroke="var(--forge-danger)" strokeWidth={2} dot={false} activeDot={{ r: 4 }} isAnimationActive={!reduceMotion} animationDuration={350} />, "%")}</LineChart>
          </ResponsiveContainer>
        </ChartCard>
        <ChartCard title="API latency" state={stateFor('latency')} description="Kubernetes API p95 latency in milliseconds">
          <ResponsiveContainer width="100%" height="100%">
            <LineChart margin={{ top: 8, right: 24, bottom: 4, left: 4 }} data={data}>{axisChart(<Line dataKey="latency" name="p95 latency" unit=" ms" stroke="var(--series-1)" strokeWidth={2} dot={false} activeDot={{ r: 4 }} isAnimationActive={!reduceMotion} animationDuration={350} />, "ms")}</LineChart>
          </ResponsiveContainer>
        </ChartCard>
        <ChartCard title="Pod restarts" state={source === 'loading' ? 'loading' : 'ready'} description="Recent container restarts reported by monitoring">
          <div className="monitoring-restart-summary"><strong>{overview?.pod_restarts ?? '—'}</strong><span>Container restarts</span><p>{source === 'unavailable' ? 'Monitoring is unavailable.' : 'Restart history is not provided by the monitoring API.'}</p></div>
        </ChartCard>
      </div>
    </div>
  )
}

export default function Monitoring({ user }) {
  const [view, setView] = useState('project')
  const operator = user?.role === 'ADMIN'
  return (
    <div className="space-y-6">
      <header className="page-intro mb-0">
        <div>
          <h1 className="page-title">Monitoring</h1>
          <p className="page-description">Observe deployed projects and inspect their GitOps resource health.</p>
        </div>
        {operator ? <div className="page-actions" aria-label="Monitoring views">
          <Button variant={view === 'project' ? 'primary' : 'secondary'} aria-pressed={view === 'project'} onClick={() => setView('project')}>My deployments</Button>
          <Button variant={view === 'cluster' ? 'primary' : 'secondary'} aria-pressed={view === 'cluster'} onClick={() => setView('cluster')}>Cluster overview</Button>
        </div> : null}
      </header>
      {!operator || view === 'project' ? <ProjectMonitoring /> : <ClusterMonitoring />}
    </div>
  )
}
