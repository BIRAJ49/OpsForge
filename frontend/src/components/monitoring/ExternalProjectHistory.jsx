import { useCallback, useId, useState } from 'react'
import { CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { useLoad } from '../../hooks/useLoad'
import { api, apiErrorMessage, unwrap } from '../../services/api'
import { trendSeries } from '../../utils/externalMetricHistory'
import { absoluteTime } from '../../utils/format'
import { Button } from '../ui/Button'
import { Card, CardContent, CardHeader } from '../ui/Card'
import { ChartTooltip } from '../ui/ChartCard'
import { chartMargin, legendStyle } from '../ui/chartStyle'
import { confirmAction } from '../ui/confirm'
import { Field } from '../ui/Field'
import { Notice } from '../ui/Notice'
import { PanelError } from '../ui/PanelState'

const metrics = [
  { id: 'readiness', label: 'Pods', lines: [{ key: 'ready_pods', name: 'Ready' }, { key: 'pod_count', name: 'All' }] },
  { id: 'cpu', label: 'CPU usage', unit: ' cores', lines: [{ key: 'cpu_cores', name: 'CPU' }] },
  { id: 'memory', label: 'Memory usage', unit: ' MiB', lines: [{ key: 'memory_mib', name: 'Memory' }] },
  { id: 'restarts', label: 'Container restarts, total', lines: [{ key: 'container_restarts', name: 'Restarts' }] },
  { id: 'requests', label: 'Requests', unit: ' per minute', lines: [{ key: 'requests_per_minute', name: 'Requests' }] },
  { id: 'errors', label: 'Server errors', unit: '%', lines: [{ key: 'error_rate_percent', name: 'Errors' }] },
  { id: 'latency', label: 'Response time', unit: ' ms', lines: [{ key: 'p95_latency_ms', name: 'Response time' }] },
]

const states = {
  loading: 'Loading the history…',
  not_connected: 'Connect an external reporter first.',
  monitoring_disabled: 'Monitoring is switched off for this project, so its history is hidden.',
  disabled: 'The history is switched off. Only the latest report is kept.',
  awaiting_data: 'Waiting for the next report. Earlier reports are not added.',
  stale: 'There is no recent report. These are earlier numbers.',
}

const enabling = {
  title: 'Switch on the history?',
  text: 'OpsForge then keeps the numbers that the reporter sends, for up to six hours.',
  action: 'Switch on history',
}
const disabling = {
  title: 'Switch off the history?',
  text: 'The numbers kept so far are deleted. The latest report stays.',
  action: 'Switch off history',
  danger: true,
}

function clock(epoch) {
  return new Date(epoch * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
}

function HistoryTooltip({ active, payload, label }) {
  return <ChartTooltip active={active} payload={payload} label={clock(label)} />
}

function HistoryChart({ metric, data }) {
  const { label, lines, unit = '' } = metric
  return (
    <div role="img" aria-label={`${label} over time`} className="h-64 min-w-0">
      <ResponsiveContainer width="100%" height="100%">
        <LineChart data={data} margin={chartMargin}>
          <CartesianGrid vertical={false} strokeDasharray="3 3" stroke="var(--forge-rule)" />
          <XAxis dataKey="bucket" tickFormatter={clock} tickLine={false} axisLine={false} minTickGap={24} />
          <YAxis width="auto" tickLine={false} axisLine={false} />
          <Tooltip content={<HistoryTooltip />} />
          {lines.length > 1 && <Legend wrapperStyle={legendStyle} />}
          {lines.map(({ key, name }, index) => <Line key={key} dataKey={key} name={name} unit={unit} stroke={index ? 'var(--series-2)' : 'var(--series-1)'} type="linear" strokeWidth={2} dot={{ r: 2 }} connectNulls={false} isAnimationActive={false} />)}
        </LineChart>
      </ResponsiveContainer>
    </div>
  )
}

function HistoryValues({ metric: { lines, unit = '' }, rows }) {
  return (
    <details className="text-sm">
      <summary className="cursor-pointer text-slate-400">Show as a table</summary>
      <section className="custom-scrollbar mt-2 max-h-52 overflow-auto" aria-label="Values as a table" tabIndex={0}>
        <table className="w-full text-left">
          <thead><tr><th scope="col" className="p-2">Received</th>{lines.map(({ key, name }) => <th key={key} scope="col" className="p-2">{name}</th>)}</tr></thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row.bucket} className="border-t border-slate-800">
                <td className="p-2">{absoluteTime(row.observedAt * 1000)}</td>
                {lines.map(({ key }) => <td key={key} className="p-2">{row[key] == null ? '—' : `${row[key]}${unit}`}</td>)}
              </tr>
            ))}
          </tbody>
        </table>
      </section>
    </details>
  )
}

function HistoryView({ history }) {
  const id = useId()
  const [metricId, setMetricId] = useState('readiness')
  const [minutes, setMinutes] = useState(360)
  const metric = metrics.find((item) => item.id === metricId)
  const keys = metric.lines.map(({ key }) => key)
  const data = trendSeries(history.points || [], history.window_end, minutes, keys)
  const measured = data.filter((row) => keys.some((key) => row[key] != null))
  return (
    <div className="grid gap-4">
      <div className="grid gap-3 sm:max-w-md sm:grid-cols-2">
        <Field id={`${id}-metric`} label="Metric">
          <select id={`${id}-metric`} className="forge-field" value={metricId} onChange={(event) => setMetricId(event.target.value)}>
            {metrics.map((item) => <option key={item.id} value={item.id}>{item.label}</option>)}
          </select>
        </Field>
        <Field id={`${id}-period`} label="Period">
          <select id={`${id}-period`} className="forge-field" value={minutes} onChange={(event) => setMinutes(Number(event.target.value))}>
            <option value={60}>Last hour</option>
            <option value={360}>Last 6 hours</option>
          </select>
        </Field>
      </div>
      {measured.length ? (
        <>
          <HistoryChart metric={metric} data={data} />
          <p className="text-sm text-slate-400">{measured.length} of {data.length} five-minute steps have a report. The others are gaps.</p>
          <HistoryValues metric={metric} rows={measured} />
        </>
      ) : <output className="text-sm text-slate-400">The reporter sent no value for this in the chosen period.</output>}
    </div>
  )
}

export default function ExternalProjectHistory({ projectId }) {
  const path = `/monitoring/projects/${projectId}/external-history`
  const load = useCallback(async () => unwrap(await api.get(path)), [path])
  const { data: history, loading, problem, retry, refresh, update } = useLoad(load, 'The history could not be loaded. Check your connection, then try again.')
  const [failed, setFailed] = useState('')
  const mode = loading ? 'loading' : history?.mode
  const enabled = history?.enabled === true

  async function change(send, question) {
    if (!await confirmAction(question)) return
    setFailed('')
    try {
      const changed = unwrap(await send(path))
      update(() => changed)
    } catch (error) {
      setFailed(apiErrorMessage(error, 'The history setting could not be changed. Try again in a moment.'))
    }
  }

  return (
    <Card>
      <CardHeader title="External metric history" description="One report for every five minutes, for up to six hours." />
      <CardContent className="grid gap-4">
        {problem && <PanelError onRetry={retry}>{problem}</PanelError>}
        {states[mode] && <output className="text-sm text-slate-300">{states[mode]}</output>}
        {failed && <Notice tone="error">{failed}</Notice>}
        {enabled && ['live', 'stale'].includes(mode) && <HistoryView history={history} />}
        {(history?.can_enable === true || enabled) && (
          <div className="flex flex-wrap items-center gap-2">
            {history.can_enable === true && <Button variant="secondary" onClick={() => change((url) => api.post(url), enabling)}>Switch on history</Button>}
            {enabled && <Button variant="secondary" onClick={refresh}>Refresh history</Button>}
            {enabled && <Button variant="secondary" onClick={() => change((url) => api.delete(url), disabling)}>Switch off history</Button>}
            {enabled && Number.isFinite(history.window_end) && <p className="text-sm text-slate-400">As of {absoluteTime(history.window_end * 1000)}.</p>}
          </div>
        )}
      </CardContent>
    </Card>
  )
}
