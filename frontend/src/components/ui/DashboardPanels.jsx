import { ChevronRight } from 'lucide-react'
import { Link } from 'react-router-dom'
import { absoluteTime, relativeTime } from '../../utils/format'

export function StatStrip({ children, label }) {
  return (
    <dl className="stat-strip" aria-label={label}>
      {children}
    </dl>
  )
}

export function DashboardMetric({ label, value, detail, tone }) {
  return (
    <div className="dashboard-metric" data-tone={tone} data-kind={typeof value === 'number' || /^\d[\d,.]*$/.test(String(value)) ? 'figure' : 'text'}>
      <dt>{label}</dt>
      <dd className="dashboard-metric-value">{value}</dd>
      {detail && <dd className="dashboard-metric-detail">{detail}</dd>}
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
          <span className="bar-list-track" aria-hidden="true"><span className="bar-list-fill" style={{ width: `${(value / max) * 100}%` }} /></span>
          <dd>{value}</dd>
        </div>
      ))}
    </dl>
  )
}

export function DashboardLinks({ links, label = 'Quick actions' }) {
  return (
    <nav className="dashboard-link-list" aria-label={label}>
      {links.map(([text, to]) => <Link key={text} to={to}>{text}<ChevronRight size={16} aria-hidden="true" /></Link>)}
    </nav>
  )
}

export function DashboardActivity({ items }) {
  return (
    <ul className="dashboard-activity">
      {items.map(({ id, label, time }) => (
        <li key={id || `${label}-${time}`}>
          <span className="dashboard-activity-label">{label}</span>
          {relativeTime(time) && <time className="dashboard-activity-time" dateTime={new Date(time).toISOString()} title={absoluteTime(time)}>{relativeTime(time)}</time>}
        </li>
      ))}
    </ul>
  )
}
