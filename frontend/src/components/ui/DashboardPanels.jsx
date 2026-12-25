import { ChevronRight } from 'lucide-react'
import { Link } from 'react-router-dom'
import { motion, useReducedMotion } from 'framer-motion'
import { absoluteTime, relativeTime } from '../../utils/format'

export function StatStrip({ children, label, loading = false }) {
  return <dl className="stat-strip" aria-label={label} aria-busy={loading || undefined}>{children}</dl>
}

function MetricTrack({ percent }) {
  const reduced = useReducedMotion()
  return <motion.span className="dashboard-metric-meter" aria-hidden="true"><motion.span initial={reduced ? false : { scaleX: 0 }} animate={{ scaleX: percent / 100 }} transition={{ duration: reduced ? 0 : 0.55, ease: [0.22, 0.8, 0.3, 1] }} /></motion.span>
}

export function DashboardMetric({ label, value, detail, tone, icon: Icon, loading = false }) {
  const percentage = /^(\d+(?:\.\d+)?)%$/.exec(String(value))
  const percent = percentage ? Math.min(100, Number(percentage[1])) : null
  const figure = typeof value === 'number' || /^[\d,.]+(?:%|ms)?$/.test(String(value))
  return (
    <div className="dashboard-metric" data-tone={tone} data-kind={figure ? 'figure' : 'text'}>
      <dt>{label}{Icon && <Icon size={17} strokeWidth={1.8} aria-hidden="true" />}</dt>
      <dd className="dashboard-metric-value">{loading ? <><span className="sr-only">Loading</span><span className="forge-skeleton forge-skeleton-metric" aria-hidden="true" /></> : <>{value}{percent !== null && <MetricTrack percent={percent} />}</>}</dd>
      {loading ? <dd className="dashboard-metric-detail"><span className="forge-skeleton forge-skeleton-detail" aria-hidden="true" /></dd> : detail && <dd className="dashboard-metric-detail">{detail}</dd>}
    </div>
  )
}

export function BarList({ items, label }) {
  const reduced = useReducedMotion()
  const max = Math.max(1, ...items.map(([, value]) => value))
  return (
    <dl className="bar-list" aria-label={label}>
      {items.map(([name, value]) => (
        <div key={name}>
          <dt title={name}>{name}</dt>
          <span className="bar-list-track" aria-hidden="true"><motion.span className="bar-list-fill" initial={reduced ? false : { scaleX: 0 }} animate={{ scaleX: Math.max(0, value) / max }} transition={{ duration: reduced ? 0 : 0.45, ease: [0.22, 0.8, 0.3, 1] }} /></span>
          <dd>{value}</dd>
        </div>
      ))}
    </dl>
  )
}

export function Breakdown({ items, label }) {
  const reduced = useReducedMotion()
  const total = items.reduce((sum, item) => sum + Math.max(0, item.value), 0)
  return (
    <section className="dashboard-breakdown" aria-label={label}>
      <div className="dashboard-breakdown-meter" aria-hidden="true">
        {items.filter((item) => item.value > 0).map((item) => <motion.span key={item.label} data-tone={item.tone || 'primary'} style={{ flexGrow: item.value }} initial={reduced ? false : { opacity: 0.2 }} animate={{ opacity: 1 }} transition={{ duration: reduced ? 0 : 0.35 }} />)}
      </div>
      <dl className="dashboard-breakdown-legend">
        {items.map((item) => <div key={item.label}><dt><i data-tone={item.tone || 'primary'} aria-hidden="true" />{item.label}</dt><dd>{item.value}<small>{total ? Math.round(item.value / total * 100) : 0}%</small></dd></div>)}
      </dl>
    </section>
  )
}

const connectedSources = {
  live: 'Connected',
  prometheus: 'Prometheus',
  argocd: 'Argo CD',
  argocd_api: 'Argo CD API',
  kubernetes_crd: 'Argo CD via Kubernetes',
  api: 'Connected',
  connected: 'Connected',
}

function describeSource(source) {
  const value = String(source || 'loading').toLowerCase()
  if (Object.hasOwn(connectedSources, value)) return { kind: 'live', label: connectedSources[value] }
  if (value === 'fallback') return { kind: 'sample', label: 'Fallback data' }
  if (/mock|sample|fallback|demo/.test(value)) return { kind: 'sample', label: 'Sample data' }
  if (value === 'unavailable') return { kind: 'other', label: 'Unavailable' }
  if (value === 'not_connected') return { kind: 'other', label: 'Not connected' }
  if (value === 'disabled') return { kind: 'other', label: 'Disabled' }
  if (value === 'empty') return { kind: 'other', label: 'No data' }
  if (value === 'loading') return { kind: 'other', label: 'Loading' }
  return { kind: 'other', label: source }
}

export function DataSource({ source }) {
  const { kind, label } = describeSource(source)
  return <output className="dashboard-source" data-source={kind}><i aria-hidden="true" />{label}</output>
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
        <li key={id || (label + '-' + time)}>
          <span className="dashboard-activity-label">{label}</span>
          {relativeTime(time) && <time className="dashboard-activity-time" dateTime={new Date(time).toISOString()} title={absoluteTime(time)}>{relativeTime(time)}</time>}
        </li>
      ))}
    </ul>
  )
}
