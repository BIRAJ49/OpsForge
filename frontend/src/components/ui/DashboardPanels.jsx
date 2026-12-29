import { absoluteTime, formatNumber, relativeTime } from '../../utils/format'
import { SkeletonText } from './PanelState'

export function StatStrip({ children, label, loading = false }) {
  return <dl className="stat-strip" aria-label={label} aria-busy={loading || undefined}>{children}</dl>
}

function MetricTrack({ percent }) {
  return <span className="dashboard-metric-meter" aria-hidden="true"><span style={{ '--share': percent / 100 }} /></span>
}

function MetricValue({ value, unit }) {
  if (value == null) return '—'
  const percentage = /^(\d+(?:\.\d+)?)%$/.exec(String(value))
  return (
    <>
      {typeof value === 'number' ? formatNumber(value) : value}
      {unit?.startsWith(' ') && ' '}
      {unit && <small>{unit.trim()}</small>}
      {percentage && <MetricTrack percent={Math.min(100, Number(percentage[1]))} />}
    </>
  )
}

function FigureLoading() {
  return <><span className="sr-only">Loading</span><SkeletonText width="4.5rem" /></>
}

/**
 * One figure with its label. Without a value it shows a dash. A `unit` such as " cores" is set smaller.
 * While loading, any `detail`, even an empty one, keeps the line below the figure free.
 */
export function DashboardMetric({ label, value, unit, detail, tone, icon: Icon, loading = false }) {
  const caption = loading && detail != null ? <SkeletonText width="7rem" /> : detail
  const figure = loading || value == null || typeof value === 'number' || /^[\d,./]+%?$/.test(value)
  return (
    <div className="dashboard-metric" data-tone={tone} data-kind={figure ? 'figure' : 'text'}>
      <dt>{label}{Icon && <Icon size={17} strokeWidth={1.8} aria-hidden="true" />}</dt>
      <dd className="dashboard-metric-value">{loading ? <FigureLoading /> : <MetricValue value={value} unit={unit} />}</dd>
      {caption && <dd className="dashboard-metric-detail">{caption}</dd>}
    </div>
  )
}

export function BarList({ items, label }) {
  const max = Math.max(1, ...items.map(([, value]) => value))
  return (
    <dl className="bar-list" aria-label={label}>
      {items.map(([name, value]) => (
        <div key={name}>
          <dt title={name}>{name}</dt>
          <span className="bar-list-track" aria-hidden="true"><span className="bar-list-fill" style={{ '--share': Math.max(0, value) / max }} /></span>
          <dd>{formatNumber(value)}</dd>
        </div>
      ))}
    </dl>
  )
}

function BreakdownShare({ value, total }) {
  return <>{formatNumber(value)}<small>{total ? Math.round(value / total * 100) : 0}%</small></>
}

/** Parts of a whole. While loading it needs only the labels of the items. */
export function Breakdown({ items, label, loading = false }) {
  const total = loading ? 0 : items.reduce((sum, item) => sum + Math.max(0, item.value), 0)
  return (
    <section className="dashboard-breakdown" aria-label={label} aria-busy={loading || undefined}>
      <div className="dashboard-breakdown-meter" aria-hidden="true">
        {total > 0 && items.filter((item) => item.value > 0).map((item) => <span key={item.label} data-tone={item.tone || 'primary'} style={{ flexGrow: item.value }} />)}
      </div>
      <dl className="dashboard-breakdown-legend">
        {items.map((item) => <div key={item.label}><dt><i data-tone={item.tone || 'primary'} aria-hidden="true" />{item.label}</dt><dd>{loading ? <FigureLoading /> : <BreakdownShare value={item.value} total={total} />}</dd></div>)}
      </dl>
    </section>
  )
}

export function DashboardActivity({ items }) {
  return (
    <ul className="dashboard-activity">
      {items.map(({ id, label, time }) => (
        <li key={id || (label + '-' + time)}>
          <span className="dashboard-activity-label">{label}</span>
          {relativeTime(time) && <time className="dashboard-activity-time" dateTime={new Date(time).toISOString()} title={absoluteTime(time)}>{relativeTime(time)}</time>}
        </li>
      ))}
    </ul>
  )
}
