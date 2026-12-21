import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { Download, Files, UserCheck, Users } from 'lucide-react'
import { ButtonLink } from '../../components/ui/Button'
import { BarList, Breakdown, DashboardActivity, DashboardMetric, StatStrip } from '../../components/ui/DashboardPanels'
import { PanelLoading } from '../../components/ui/PanelState'
import { absoluteTime, projectTypeLabel, relativeTime } from '../../utils/format'
import { api, apiErrorMessage, unwrap } from '../../services/api'

function SectionHead({ id, title, link }) {
  return (
    <div className="dashboard-section-head">
      <h2 id={id} className="page-section-title">{title}</h2>
      {link && <Link to={link[1]}>{link[0]}</Link>}
    </div>
  )
}

export default function AdminDashboard() {
  const [users, setUsers] = useState([])
  const [stats, setStats] = useState(null)
  const [apiNotice, setApiNotice] = useState('')
  const [loading, setLoading] = useState(true)
  const totalUsers = stats?.total_users ?? users.length
  const activeUsers = stats?.active_users ?? users.filter((user) => user.is_active).length
  const inactiveUsers = Math.max(0, totalUsers - activeUsers)
  const projectTypes = (stats?.most_used_project_types || []).map(({ type, count }) => [projectTypeLabel(type), count])
  const activity = (stats?.activity || []).map((item, index) => ({ id: `${item.project_id ?? 'event'}-${index}`, label: item.label, time: item.time }))
  const newestUsers = (stats?.recent_users || users).slice(0, 5)
  const newestProjects = (stats?.recent_projects || []).slice(0, 5)

  useEffect(() => {
    async function loadAdminData() {
      try {
        const [userRows, statData] = await Promise.all([
          api.get('/admin/users'),
          api.get('/admin/stats'),
        ])
        setUsers(unwrap(userRows) || [])
        setStats(unwrap(statData))
      } catch (error) {
        setApiNotice(apiErrorMessage(error, 'Platform statistics could not be loaded. Check that the API is running, then reload.'))
      } finally {
        setLoading(false)
      }
    }
    void loadAdminData()
  }, [])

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

      {apiNotice && <p role="status" className="rounded-md border border-amber-400/40 bg-amber-400/8 p-3 text-sm text-amber-200">{apiNotice}</p>}

      <StatStrip label="Platform totals" loading={loading}>
        <DashboardMetric label="Registered users" loading={loading} icon={Users} value={apiNotice ? "—" : totalUsers} detail={apiNotice ? "Unavailable" : `${activeUsers} active`} />
        <DashboardMetric label="Projects" loading={loading} icon={Files} value={apiNotice ? "—" : stats?.total_projects ?? 0} detail={apiNotice ? "Unavailable" : `${projectTypes.length} deployment ${projectTypes.length === 1 ? 'type' : 'types'} in use`} />
        <DashboardMetric label="Downloads" loading={loading} icon={Download} value={apiNotice ? "—" : stats?.total_downloads ?? 0} detail="ZIP and PDF exports" />
        <DashboardMetric label="Inactive accounts" loading={loading} icon={UserCheck} value={apiNotice ? "—" : inactiveUsers} detail={apiNotice ? "Unavailable" : inactiveUsers ? 'Review in user management' : 'Every account is active'} tone={inactiveUsers ? 'amber' : undefined} />
      </StatStrip>

      <div className="dashboard-columns">
        <section className="dashboard-section" aria-labelledby="admin-activity-title">
          <SectionHead id="admin-activity-title" title="Recent activity" link={['Audit logs', '/admin/audit-logs']} />
          <div className="ruled-panel">
            {loading ? <PanelLoading label="Loading activity…" /> : activity.length
              ? <DashboardActivity items={activity} />
              : <p className="ruled-panel-empty">{apiNotice ? "Activity unavailable." : "No activity yet."}</p>}
          </div>
        </section>
        <section className="dashboard-section" aria-labelledby="admin-types-title">
          <SectionHead id="admin-types-title" title="Projects by deployment type" />
          <div className="ruled-panel">
            {loading ? <PanelLoading label="Loading deployment types…" /> : projectTypes.length
              ? <BarList items={projectTypes} label="Projects by deployment type" />
              : <p className="ruled-panel-empty">{apiNotice ? "Deployment types unavailable." : "No projects have been generated yet."}</p>}
          </div>
        </section>
      </div>

      <section className="dashboard-section" aria-labelledby="accounts-breakdown-title">
        <SectionHead id="accounts-breakdown-title" title="Account status" link={['Manage accounts', '/admin/user-management']} />
        <div className="ruled-panel">{loading ? <PanelLoading label="Loading account status…" rows={1} /> : apiNotice ? <p className="ruled-panel-empty">Account status unavailable.</p> : <Breakdown label="Account status distribution" items={[{ label: 'Active', value: activeUsers, tone: 'green' }, { label: 'Inactive', value: inactiveUsers, tone: 'amber' }]} />}</div>
      </section>
      <div className="dashboard-columns admin-dashboard-lists">
        <section className="dashboard-section" aria-labelledby="admin-users-title">
          <SectionHead id="admin-users-title" title="Newest accounts" link={['All users', '/admin/user-management']} />
          <ul className="ruled-panel admin-dashboard-list">
            {loading ? <li><PanelLoading label="Loading accounts…" /></li> : newestUsers.length ? newestUsers.map((user) => (
              <li key={user.id}>
                <span className="min-w-0">
                  <strong>{user.name}</strong>
                  <span>{user.email}</span>
                </span>
                <span className="admin-dashboard-list-meta">
                  <span>{user.role === 'ADMIN' ? 'Admin' : 'User'}{user.is_active === false ? ', inactive' : ''}</span>
                  {user.created_at && <time dateTime={user.created_at} title={absoluteTime(user.created_at)}>Joined {relativeTime(user.created_at)}</time>}
                </span>
              </li>
            )) : <li className="ruled-panel-empty">{apiNotice ? "Accounts unavailable." : "No accounts yet."}</li>}
          </ul>
        </section>
        <section className="dashboard-section" aria-labelledby="admin-projects-title">
          <SectionHead id="admin-projects-title" title="Latest projects" link={['All projects', '/admin/generated-projects']} />
          <ul className="ruled-panel admin-dashboard-list">
            {loading ? <li><PanelLoading label="Loading projects…" /></li> : newestProjects.length ? newestProjects.map((project) => (
              <li key={project.id}>
                <span className="min-w-0">
                  <strong className="font-mono text-[0.8125rem]">{project.name}</strong>
                  <span>{projectTypeLabel(project.deployment_type)}{project.environment ? ` to ${project.environment}` : ''}</span>
                </span>
                <span className="admin-dashboard-list-meta">
                  {project.created_at && <time dateTime={project.created_at} title={absoluteTime(project.created_at)}>{relativeTime(project.created_at)}</time>}
                </span>
              </li>
            )) : <li className="ruled-panel-empty">{apiNotice ? "Projects unavailable." : "No projects yet."}</li>}
          </ul>
        </section>
      </div>
    </div>
  )
}
