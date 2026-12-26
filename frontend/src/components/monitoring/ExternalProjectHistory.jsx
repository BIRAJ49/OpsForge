import { useEffect, useState } from 'react'
import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { Button } from '../ui/Button'
import { Card, CardContent, CardHeader } from '../ui/Card'
import { ChartTooltip } from '../ui/ChartCard'
import { api, apiErrorMessage, unwrap } from '../../services/api'
import { trendSeries } from '../../utils/externalMetricHistory'

const metrics = [
  { id: 'readiness', label: 'Pod readiness', lines: [{ key: 'ready_pods', name: 'Ready pods' }, { key: 'pod_count', name: 'Observed pods' }] },
  { id: 'cpu', label: 'CPU usage', unit: ' cores', lines: [{ key: 'cpu_cores', name: 'CPU' }] },
  { id: 'memory', label: 'Memory usage', unit: ' MiB', lines: [{ key: 'memory_mib', name: 'Memory' }] },
  { id: 'restarts', label: 'Container restarts (observed total)', lines: [{ key: 'container_restarts', name: 'Restarts' }] },
  { id: 'requests', label: 'HTTP requests', unit: ' req/min', lines: [{ key: 'requests_per_minute', name: 'Requests' }] },
  { id: 'errors', label: 'HTTP 5xx error rate', unit: '%', lines: [{ key: 'error_rate_percent', name: 'HTTP 5xx' }] },
  { id: 'latency', label: 'HTTP p95 latency', unit: ' ms', lines: [{ key: 'p95_latency_ms', name: 'p95 latency' }] },
]

const stateLabels = {
  loading: 'Loading external metric history…',
  not_connected: 'Connect an external reporter first.',
  monitoring_disabled: 'Project monitoring is disabled. History is hidden.',
  disabled: 'History retention is off.',
  awaiting_data: 'Waiting for the next report. Earlier observations are not backfilled.',
  stale: 'No recent external report. Retained readings are historical only.',
  live: 'Showing retained external observations.',
  unavailable: 'External metric history is unavailable.',
}

function timeLabel(epoch) {
  return new Date(epoch * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
}

function HistoryTooltip({ active, payload, label }) {
  return <ChartTooltip active={active} payload={payload} label={timeLabel(label)} />
}

function HistoryChart({ history, metric, minutes }) {
  const data = trendSeries(history.points || [], history.window_end, minutes, metric.lines.map(line => line.key))
  const measured = data.filter(row => metric.lines.some(line => row[line.key] != null))
  if (!measured.length) return <p role="status" className="text-sm text-slate-400">No measurements recorded for this metric in the selected period.</p>
  return <div className="space-y-2">
    <p className="text-xs text-slate-400">{measured.length} of {data.length} buckets have measurements. Empty buckets are gaps.</p>
    <div role="img" aria-label={metric.label + ' history chart'} className="h-64 min-w-0">
      <ResponsiveContainer width="100%" height="100%">
        <LineChart data={data} margin={{ top: 8, right: 20, bottom: 4, left: 8 }}>
          <CartesianGrid vertical={false} strokeDasharray="3 3" stroke="var(--forge-rule)" />
          <XAxis dataKey="bucket" tickFormatter={timeLabel} tickLine={false} axisLine={false} minTickGap={24} />
          <YAxis width={60} tickLine={false} axisLine={false} unit={metric.unit || ''} />
          <Tooltip content={<HistoryTooltip />} />
          {metric.lines.map((line, index) => <Line key={line.key} dataKey={line.key} name={line.name} unit={metric.unit || ''} stroke={index ? 'var(--series-2)' : 'var(--series-1)'} type="linear" strokeWidth={2} dot={{ r: 2 }} connectNulls={false} isAnimationActive={false} />)}
        </LineChart>
      </ResponsiveContainer>
    </div>
    <details className="text-sm">
      <summary className="cursor-pointer text-slate-400">Recorded values</summary>
      <div className="mt-2 max-h-52 overflow-auto">
        <table className="w-full text-left text-xs">
          <thead><tr><th scope="col" className="p-2">Received</th>{metric.lines.map(line => <th key={line.key} scope="col" className="p-2">{line.name}</th>)}</tr></thead>
          <tbody>{measured.map(row => <tr key={row.bucket} className="border-t border-slate-800"><td className="p-2">{new Date(row.observedAt * 1000).toLocaleString()}</td>{metric.lines.map(line => <td key={line.key} className="p-2">{row[line.key] ?? '—'}{row[line.key] != null && metric.unit}</td>)}</tr>)}</tbody>
        </table>
      </div>
    </details>
  </div>
}

function HistoryFilters({ history, metricId, setMetricId, minutes, setMinutes }) {
  const metric = metrics.find(item => item.id === metricId) || metrics[0]
  return <div className="space-y-3">
    <div className="flex flex-wrap gap-3">
      <label className="flex flex-col gap-1 text-xs text-slate-400">Metric
        <select className="h-9 rounded border border-slate-700 bg-slate-950 px-2 text-sm text-slate-100" value={metricId} onChange={event => setMetricId(event.target.value)}>
          {metrics.map(item => <option key={item.id} value={item.id}>{item.label}</option>)}
        </select>
      </label>
      <label className="flex flex-col gap-1 text-xs text-slate-400">Period
        <select className="h-9 rounded border border-slate-700 bg-slate-950 px-2 text-sm text-slate-100" value={minutes} onChange={event => setMinutes(Number(event.target.value))}>
          <option value={60}>Last hour</option><option value={360}>Last 6 hours</option>
        </select>
      </label>
    </div>
    <HistoryChart history={history} metric={metric} minutes={minutes} />
  </div>
}

export default function ExternalProjectHistory({ projectId }) {
  const path = `/monitoring/projects/${projectId}/external-history`
  const [history, setHistory] = useState(null)
  const [revision, setRevision] = useState(0)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [metricId, setMetricId] = useState('readiness')
  const [minutes, setMinutes] = useState(360)
  const mode = history?.mode || 'loading'

  useEffect(() => {
    const controller = new AbortController()
    async function load() {
      try {
        const result = unwrap(await api.get(path, { signal: controller.signal }))
        if (!controller.signal.aborted) setHistory(result)
      } catch {
        if (!controller.signal.aborted) setHistory({ mode: 'unavailable' })
      }
    }
    void load()
    return () => controller.abort()
  }, [path, revision])

  function refresh() {
    setHistory(null)
    setError('')
    setRevision(value => value + 1)
  }

  async function changeRetention(enable) {
    const message = enable
      ? 'Retain up to six hours of external numeric observations for this project?'
      : 'Disable history and clear retained observations? The latest metrics will remain available.'
    if (!window.confirm(message)) return
    setBusy(true)
    setError('')
    try {
      const result = enable ? await api.post(path) : await api.delete(path)
      setHistory(unwrap(result))
    } catch (exception) {
      setError(apiErrorMessage(exception, 'Could not update external history retention'))
    } finally {
      setBusy(false)
    }
  }

  return <Card>
    <CardHeader title="External metric history" description="Owner-enabled retention · latest report per five-minute bucket · up to 6 hours" />
    <CardContent className="space-y-3">
      <p role="status" className="text-sm text-slate-300">{stateLabels[mode] || stateLabels.unavailable}</p>
      <p className="text-xs text-slate-400">Self-reported numeric observations, not verified health. History does not authorize remediation.</p>
      {history?.enabled === true && Number.isFinite(history.window_end) && <p className="text-xs text-slate-400">As of {new Date(history.window_end * 1000).toLocaleString()}. Refresh history to update.</p>}
      {error && <p role="alert" className="text-sm text-amber-200">{error}</p>}
      <div className="flex flex-wrap gap-2">
        {history?.can_enable === true && <Button disabled={busy} onClick={() => changeRetention(true)}>Enable history</Button>}
        {history?.enabled === true && <Button variant="secondary" disabled={busy} onClick={() => changeRetention(false)}>Disable history</Button>}
        {(history?.enabled === true || mode === 'unavailable') && <Button variant="secondary" disabled={busy} onClick={refresh}>Refresh history</Button>}
      </div>
      {history?.enabled === true && ['live', 'stale'].includes(mode) && <HistoryFilters history={history} metricId={metricId} setMetricId={setMetricId} minutes={minutes} setMinutes={setMinutes} />}
    </CardContent>
  </Card>
}
