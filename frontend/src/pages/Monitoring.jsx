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
import { ChartCard } from '../components/ui/ChartCard'
import { DashboardMetric, DataSource, StatStrip } from '../components/ui/DashboardPanels'
import { mergeMetricSeries } from '../utils/metricSeries'
import { api, unwrap } from '../services/api'

function axisChart(children) {
  return (
    <>
      <CartesianGrid strokeDasharray="3 3" stroke="var(--forge-rule)" />
      <XAxis dataKey="time" />
      <YAxis />
      <Tooltip contentStyle={{ background: 'var(--forge-surface)', border: '1px solid var(--forge-strong-rule)', borderRadius: 9 }} />
      {children}
    </>
  )
}

export default function Monitoring() {
  const [data, setData] = useState([])
  const [overview, setOverview] = useState(null)
  const [source, setSource] = useState('loading')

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
        setData(mergeMetricSeries(Object.fromEntries(['cpu', 'memory', 'requests', 'errors', 'latency'].map((key, index) => [key, series[index]?.data]))))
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
          <h1 className="page-title">Monitoring</h1>
          <p className="page-description">Cluster metrics from Prometheus. Local development falls back to sample data.</p>
        </div>
        <DataSource source={source} />
      </header>
      <StatStrip label="Cluster summary">
        {[
          ['CPU', overview?.cpu_usage == null ? '—' : `${overview.cpu_usage}%`],
          ['Memory', overview?.memory_usage == null ? '—' : `${overview.memory_usage}%`],
          ['API requests per minute', overview?.request_rate ?? '—'],
          ['Active alerts', overview?.active_alerts ?? '—'],
        ].map(([label, value]) => <DashboardMetric key={label} label={label} value={value} />)}
      </StatStrip>
      <div className="grid gap-6 xl:grid-cols-2">
        <ChartCard title="CPU usage" description="Average cluster CPU utilization">
          <ResponsiveContainer width="100%" height="100%">
            <AreaChart data={data}>{axisChart(<Area dataKey="cpu" stroke="var(--series-1)" strokeWidth={2} fill="var(--series-1)" fillOpacity={0.12} />)}</AreaChart>
          </ResponsiveContainer>
        </ChartCard>
        <ChartCard title="Memory usage" description="Average cluster memory utilization">
          <ResponsiveContainer width="100%" height="100%">
            <AreaChart data={data}>{axisChart(<Area dataKey="memory" stroke="var(--series-1)" strokeWidth={2} fill="var(--series-1)" fillOpacity={0.12} />)}</AreaChart>
          </ResponsiveContainer>
        </ChartCard>
        <ChartCard title="API request rate" description="Kubernetes API requests per minute">
          <ResponsiveContainer width="100%" height="100%">
            <LineChart data={data}>{axisChart(<Line dataKey="requests" stroke="var(--series-1)" strokeWidth={2} />)}</LineChart>
          </ResponsiveContainer>
        </ChartCard>
        <ChartCard title="API error rate" description="Kubernetes API 5xx percentage">
          <ResponsiveContainer width="100%" height="100%">
            <LineChart data={data}>{axisChart(<Line dataKey="errors" stroke="var(--forge-danger)" strokeWidth={2} />)}</LineChart>
          </ResponsiveContainer>
        </ChartCard>
        <ChartCard title="API latency" description="Kubernetes API p95 latency in milliseconds">
          <ResponsiveContainer width="100%" height="100%">
            <LineChart data={data}>{axisChart(<Line dataKey="latency" stroke="var(--series-1)" strokeWidth={2} />)}</LineChart>
          </ResponsiveContainer>
        </ChartCard>
        <ChartCard title="Pod restarts" description="Recent container restarts reported by monitoring">
          <div className="monitoring-restart-summary"><strong>{overview?.pod_restarts ?? '—'}</strong><span>Container restarts</span><p>Restart history is not provided by the monitoring API.</p></div>
        </ChartCard>
      </div>
    </div>
  )
}
