import { Card, CardHeader, CardContent } from './Card'
import { PanelEmpty, PanelLoading } from './PanelState'

export function ChartCard({ title, description, action, children, className = '', state = 'ready' }) {
  return (
    <Card className={`forge-chart-card ${className}`}>
      <CardHeader title={title} description={description} action={action} />
      <CardContent className="min-w-0">
        {state === 'loading' ? <div className="forge-chart-placeholder"><PanelLoading label={`Loading ${title}…`} /></div>
          : state === 'ready' ? children
            : <div className="forge-chart-placeholder"><PanelEmpty>{state === 'unavailable' ? 'Metrics unavailable.' : 'No data recorded.'}</PanelEmpty></div>}
      </CardContent>
    </Card>
  )
}

export function ChartTooltip({ active, payload, label }) {
  if (!active || !payload?.length) return null
  const entries = payload.filter(entry => entry.value != null)
  if (!entries.length) return null
  return (
    <div className="forge-chart-tooltip">
      {label != null && <p>{label}</p>}
      <dl>
        {entries.map(entry => (
          <div key={entry.dataKey || entry.name}>
            <dt><span aria-hidden="true" style={{ backgroundColor: entry.color || entry.stroke || 'var(--forge-primary)' }} />{entry.name || entry.dataKey}</dt>
            <dd>{entry.value}{entry.unit || ''}</dd>
          </div>
        ))}
      </dl>
    </div>
  )
}

export function SeriesGradient({ id, color }) {
  return (
    <defs><linearGradient id={id} x1="0" x2="0" y1="0" y2="1">
      <stop offset="0%" stopColor={color} stopOpacity={0.22} />
      <stop offset="50%" stopColor={color} stopOpacity={0.08} />
      <stop offset="100%" stopColor={color} stopOpacity={0.015} />
    </linearGradient></defs>
  )
}
