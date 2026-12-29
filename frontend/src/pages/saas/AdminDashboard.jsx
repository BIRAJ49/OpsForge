import { Link } from 'react-router-dom'
import { Download, Files, UserCheck, Users } from 'lucide-react'
import { ButtonLink } from '../../components/ui/Button'
import { BarList, Breakdown, DashboardActivity, DashboardMetric, StatStrip } from '../../components/ui/DashboardPanels'
import { PanelError, PanelLoading, SkeletonText } from '../../components/ui/PanelState'
import { useLoad } from '../../hooks/useLoad'
import { absoluteTime, counted, environmentLabel, formatNumber, projectTypeLabel, relativeTime } from '../../utils/format'
import { api, unwrap } from '../../services/api'

async function loadStats() {
  return unwrap(await api.get('/admin/stats'))
}

/* One panel of the page: its rows while loading, then the content or a line that says why there is none. */
function Panel({ id, title, link, subject, status, empty, placeholder, children }) {
  let content = children
  if (status === 'loading') content = <PanelLoading label={`Loading ${subject.toLowerCase()}…`}>{placeholder}</PanelLoading>
  if (status === 'failed') content = <p className="ruled-panel-empty">Could not be loaded.</p>
  if (status === 'ready' && empty) content = <p className="ruled-panel-empty">{empty}</p>
  return (
    <section className="dashboard-section" aria-labelledby={id}>
      <div className="dashboard-section-head">
        <h2 id={id} className="page-section-title">{title}</h2>
        {link && <Link to={link[1]}>{link[0]}</Link>}
      </div>
      <div className="ruled-panel">{content}</div>
    </section>
  )
}

const activityRows = (
  <ul className="dashboard-activity">
    {['11rem', '14rem', '9rem', '12rem', '15rem', '10rem'].map((width) => (
      <li key={width}><span className="dashboard-activity-label"><SkeletonText width={width} /></span><span className="dashboard-activity-time"><SkeletonText width="5rem" /></span></li>
    ))}
  </ul>
)

const typeRows = (
  <dl className="bar-list">
    {['5rem', '4rem', '3rem', '4.5rem'].map((width) => (
      <div key={width}><dt><SkeletonText width={width} /></dt><span className="bar-list-track" /><dd><SkeletonText width="1.5rem" /></dd></div>
    ))}
  </dl>
)

const statusRows = <Breakdown loading items={[{ label: 'Active', tone: 'green' }, { label: 'Inactive', tone: 'amber' }]} />

const listRows = (
  <ul className="admin-dashboard-list">
    {['8rem', '10rem', '7rem', '9rem', '6rem'].map((width) => (
      <li key={width}>
        <span><strong><SkeletonText width={width} /></strong><span><SkeletonText width="11rem" /></span></span>
        <span className="admin-dashboard-list-meta"><SkeletonText width="4rem" /></span>
      </li>
    ))}
  </ul>
)

function AccountRow({ account }) {
  return (
    <li>
      <span className="min-w-0">
        <strong>{account.name}</strong>
        <span>{account.email}</span>
      </span>
      <span className="admin-dashboard-list-meta">
        <span>{account.role === 'ADMIN' ? 'Admin' : 'User'}{account.is_active === false ? ', inactive' : ''}</span>
        {account.created_at && <time dateTime={account.created_at} title={absoluteTime(account.created_at)}>Joined {relativeTime(account.created_at)}</time>}
      </span>
    </li>
  )
}

function ProjectRow({ project }) {
  return (
    <li>
      <span className="min-w-0">
        <strong className="font-mono text-[0.8125rem]">{project.name}</strong>
        <span>{projectTypeLabel(project.deployment_type)}{project.environment ? ` for ${environmentLabel(project.environment).toLowerCase()}` : ''}</span>
      </span>
      <span className="admin-dashboard-list-meta">
        {project.created_at && <time dateTime={project.created_at} title={absoluteTime(project.created_at)}>{relativeTime(project.created_at)}</time>}
      </span>
    </li>
  )
}

const unknown = { value: '—', detail: 'Could not be loaded' }

/* The four totals. Without an answer from the server they show a dash, never a zero. */
function totals(stats, types) {
  if (!stats) return { users: unknown, projects: unknown, downloads: unknown, inactive: unknown }
  const inactive = Math.max(0, stats.total_users - stats.active_users)
  return {
    users: { value: stats.total_users, detail: `${formatNumber(stats.active_users)} active` },
    projects: { value: stats.total_projects ?? 0, detail: counted(types.length, 'deployment type') },
    downloads: { value: stats.total_downloads ?? 0, detail: 'ZIP and PDF exports' },
    inactive: inactive
      ? { value: inactive, detail: <Link to="/admin/user-management">Review accounts</Link>, tone: 'amber' }
      : { value: 0, detail: 'Every account is active' },
  }
}

export default function AdminDashboard() {
  const { data: stats, loading, problem, retry } = useLoad(loadStats, 'Platform statistics could not be loaded. Check your connection, then try again.')
  const types = (stats?.most_used_project_types || [])
    .map(({ type, count }) => [projectTypeLabel(type), count])
    .sort(([, one], [, other]) => other - one)
  const activity = (stats?.activity || []).map((item, index) => ({ id: `${item.project_id ?? 'event'}-${index}`, label: item.label, time: item.time }))
  const accounts = (stats?.recent_users || []).slice(0, 5)
  const projects = (stats?.recent_projects || []).slice(0, 5)
  const figures = totals(stats, types)
  const settled = problem ? 'failed' : 'ready'
  const status = loading ? 'loading' : settled

  return (
    <div className="dashboard">
      <header className="page-intro mb-0">
        <div>
          <h1 className="page-title">Platform overview</h1>
          <p className="page-description">Accounts, projects and activity across every workspace.</p>
        </div>
        <div className="page-actions">
          <ButtonLink to="/admin/audit-logs" variant="secondary">Audit logs</ButtonLink>
          <ButtonLink to="/admin/user-management" icon={Users}>Manage users</ButtonLink>
        </div>
      </header>

      {problem && <PanelError onRetry={retry}>{problem}</PanelError>}

      <StatStrip label="Platform totals" loading={loading}>
        <DashboardMetric label="Registered users" loading={loading} icon={Users} {...figures.users} />
        <DashboardMetric label="Projects" loading={loading} icon={Files} {...figures.projects} />
        <DashboardMetric label="Downloads" loading={loading} icon={Download} {...figures.downloads} />
        <DashboardMetric label="Inactive accounts" loading={loading} icon={UserCheck} {...figures.inactive} />
      </StatStrip>

      <div className="dashboard-columns">
        <Panel id="admin-activity-title" title="Recent activity" link={['Audit logs', '/admin/audit-logs']} subject="Activity" status={status} placeholder={activityRows} empty={!activity.length && 'No activity yet.'}>
          <DashboardActivity items={activity} />
        </Panel>
        <Panel id="admin-types-title" title="Projects by deployment type" subject="Deployment types" status={status} placeholder={typeRows} empty={!types.length && 'No projects have been generated yet.'}>
          <BarList items={types} label="Projects by deployment type" />
        </Panel>
      </div>

      <Panel id="accounts-breakdown-title" title="Account status" link={['Manage accounts', '/admin/user-management']} subject="Account status" status={status} placeholder={statusRows}>
        <Breakdown label="Account status distribution" items={[{ label: 'Active', value: stats?.active_users ?? 0, tone: 'green' }, { label: 'Inactive', value: (stats?.total_users ?? 0) - (stats?.active_users ?? 0), tone: 'amber' }]} />
      </Panel>

      <div className="dashboard-columns admin-dashboard-lists">
        <Panel id="admin-users-title" title="Newest accounts" link={['All users', '/admin/user-management']} subject="Accounts" status={status} placeholder={listRows} empty={!accounts.length && 'No accounts yet.'}>
          <ul className="admin-dashboard-list">{accounts.map((account) => <AccountRow key={account.id} account={account} />)}</ul>
        </Panel>
        <Panel id="admin-projects-title" title="Latest projects" link={['All projects', '/admin/generated-projects']} subject="Projects" status={status} placeholder={listRows} empty={!projects.length && 'No projects yet.'}>
          <ul className="admin-dashboard-list">{projects.map((project) => <ProjectRow key={project.id} project={project} />)}</ul>
        </Panel>
      </div>
    </div>
  )
}
