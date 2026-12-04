import { ChevronRight, CircleDot } from 'lucide-react'
import { Link } from 'react-router-dom'
import { Card } from './Card'

const days = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']

export function DashboardMetric({ icon: Icon, label, value, detail, tone }) {
  return (
    <Card className="dashboard-metric">
      <div className="dashboard-metric-heading">
        <span className="dashboard-metric-icon" data-tone={tone}><Icon size={17} aria-hidden="true" /></span>
        <h2>{label}</h2>
      </div>
      <p className="dashboard-metric-value">{value}</p>
      {detail && <p className="dashboard-metric-detail">{detail}</p>}
    </Card>
  )
}

export function DashboardBars({ values, label }) {
  return (
    <div className="dashboard-bars" role="img" aria-label={`${label}. ${days.map((day, index) => `${day}: ${values[index]}`).join(', ')}`}>
      {values.map((value, index) => (
        <div className="dashboard-bar" key={days[index]} aria-hidden="true" title={`${days[index]}: ${value}`}>
          <div className="dashboard-bar-track"><span className="dashboard-bar-fill" style={{ height: `${value}%` }} /></div>
          <span className="dashboard-bar-label">{days[index].slice(0, 3)}</span>
        </div>
      ))}
    </div>
  )
}

export function DashboardLinks({ links }) {
  return (
    <nav className="dashboard-link-list" aria-label="Quick actions">
      {links.map(([label, to]) => <Link key={label} to={to}>{label}<ChevronRight size={16} aria-hidden="true" /></Link>)}
    </nav>
  )
}

export function DashboardActivity({ items }) {
  return (
    <ul className="dashboard-activity">
      {items.map(([label, time, id]) => (
        <li key={id || `${label}-${time}`}>
          <CircleDot size={15} aria-hidden="true" />
          <span>{label}</span>
          {time && <span className="dashboard-activity-time">{time}</span>}
        </li>
      ))}
    </ul>
  )
}
