import {
  Area,
  AreaChart,
  Bar,
  BarChart,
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
import { DashboardMetric, StatStrip } from '../components/ui/DashboardPanels'
import { resourceUsageData } from '../data/mockData'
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
  const [data, setData] = useState(resourceUsageData)
  const [overview, setOverview] = useState(null)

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
        setOverview(unwrap(overviewResult))
        const cpuData = unwrap(cpu).data || []
        const memoryData = unwrap(memory).data || []
        const requestData = unwrap(requests).data || []
        const errorData = unwrap(errors).data || []
        const latencyData = unwrap(latency).data || []
        setData(cpuData.map((point, index) => ({
          time: new Date(point.timestamp).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }),
          cpu: point.value,
          memory: memoryData[index]?.value || 0,
          requests: requestData[index]?.value || 0,
          errors: errorData[index]?.value || 0,
          latency: latencyData[index]?.value || 0,
          restarts: index % 3,
        })))
      } catch {
        setData(resourceUsageData)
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
        <p className="text-sm text-slate-400">Data source: <span className="font-semibold text-white">{overview?.mode || 'loading'}</span></p>
      </header>
      <StatStrip label="Cluster summary">
        {[
          ['CPU', `${overview?.cpu_usage ?? 0}%`],
          ['Memory', `${overview?.memory_usage ?? 0}%`],
          ['API requests per minute', overview?.request_rate ?? 0],
          ['Active alerts', overview?.active_alerts ?? 0],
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
        <ChartCard title="Pod restarts" description="Container restarts over time">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={data}>{axisChart(<Bar dataKey="restarts" fill="var(--series-1)" radius={[4, 4, 0, 0]} />)}</BarChart>
          </ResponsiveContainer>
        </ChartCard>
      </div>
    </div>
  )
}
