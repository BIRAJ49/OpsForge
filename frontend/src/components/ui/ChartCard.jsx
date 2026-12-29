import { Card, CardHeader, CardContent } from './Card'
import { PanelEmpty, PanelLoading } from './PanelState'

function ChartPlaceholder({ title, state, empty }) {
  return (
    <div className="forge-chart-placeholder">
      {state === 'loading'
        ? <PanelLoading label={`Loading ${title}…`} />
        : <PanelEmpty>{state === 'unavailable' ? 'These numbers cannot be read right now.' : empty}</PanelEmpty>}
    </div>
  )
}

export function ChartCard({ title, description, action, children, className = '', state = 'ready', empty = 'No measurements yet.' }) {
  return (
    <Card className={`forge-chart-card ${className}`}>
      <CardHeader title={title} description={description} action={action} />
      <CardContent className="min-w-0">
        {state === 'ready' ? children : <ChartPlaceholder title={title} state={state} empty={empty} />}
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
