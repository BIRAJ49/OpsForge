import { useEffect, useState } from 'react'
import { Database, Download, FolderGit2, Gauge, HeartPulse, MonitorDot, Users } from 'lucide-react'
import { Badge } from '../../components/ui/Badge'
import { ButtonLink } from '../../components/ui/Button'
import { Card, CardContent, CardHeader } from '../../components/ui/Card'
import { DashboardActivity, DashboardBars, DashboardLinks, DashboardMetric } from '../../components/ui/DashboardPanels'
import { api, apiErrorMessage, unwrap } from '../../services/api'

const healthBars = [42, 78, 64, 96, 96, 86, 96]
const clusterBars = [36, 66, 55, 82, 82, 74, 82]

export default function AdminDashboard() {
  const [users, setUsers] = useState([])
  const [stats, setStats] = useState(null)
  const [apiNotice, setApiNotice] = useState('')
  const activeTypes = stats?.most_used_project_types?.length || 0
  const activeUsers = users.filter((user) => user.is_active).length
  const recentActivity = stats?.activity?.length
    ? stats.activity.map((item, index) => [item.label, `${index + 2} min ago`])
    : [
        ['Generated Helm chart', '2 min ago'],
        ['Pushed code to GitHub', '3 min ago'],
        ['Published image to GHCR', '4 min ago'],
        ['Argo CD synced prod', '5 min ago'],
        ['Trivy scan completed', '6 min ago'],
      ]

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
        setApiNotice(apiErrorMessage(error, 'Admin API data is unavailable. Showing local generation telemetry.'))
      }
    }
    void loadAdminData()
  }, [])

  return (
    <div className="dashboard-grid">
      <header className="dashboard-hero">
        <div>
          <p className="page-kicker">Platform management</p>
          <h1 className="page-title">Platform Overview</h1>
          <p className="page-description">View user projects, manage accounts, review usage, and audit platform activity.</p>
        </div>
        <div className="dashboard-actions">
          <ButtonLink to="/admin/audit-logs" variant="secondary">View audit logs</ButtonLink>
          <ButtonLink to="/admin/user-management" icon={Users}>Manage users</ButtonLink>
        </div>
      </header>

      {apiNotice && <p role="status" className="rounded-lg border border-amber-400/30 bg-amber-400/10 p-3 text-sm text-amber-100">{apiNotice}</p>}

      <div className="dashboard-stats">
        <DashboardMetric icon={FolderGit2} label="Total projects" value={stats?.total_projects ?? 0} detail={`${activeTypes} active project types`} />
        <DashboardMetric icon={Users} label="Active users" value={stats?.active_users ?? activeUsers} detail={`${stats?.total_users ?? users.length} total registered users`} tone="green" />
        <DashboardMetric icon={Gauge} label="System usage" value={stats?.total_projects ?? 0} detail="Tracked generated projects" tone="amber" />
        <DashboardMetric icon={Download} label="Downloads" value={stats?.total_downloads ?? 0} detail="ZIP and PDF exports" tone="rose" />
      </div>

      <div className="dashboard-columns">
        <Card>
          <CardHeader title="Deployment health" description="Example success trend over seven days" action={<Badge>Sample data</Badge>} />
          <CardContent><DashboardBars values={healthBars} label="Sample deployment health" /></CardContent>
        </Card>
        <Card>
          <CardHeader title="Recent activity" action={<Badge>{stats?.activity?.length ? 'Example timing' : 'Sample data'}</Badge>} />
          <CardContent><DashboardActivity items={recentActivity} /></CardContent>
        </Card>
      </div>

      <div className="dashboard-columns dashboard-columns--equal">
        <Card>
          <CardHeader title="Cluster health" action={<Badge>Sample data</Badge>} />
          <CardContent className="space-y-4">
            {[
              ['CPU usage', 51],
              ['Memory usage', 58],
              ['Running services', 95],
            ].map(([label, value]) => (
              <div key={label}>
                <div className="mb-2 flex items-center justify-between gap-3 text-sm text-slate-300">
                  <span>{label}</span><span>{value}%</span>
                </div>
                <div className="h-2 overflow-hidden rounded-full bg-slate-800">
                  <div className="h-full rounded-full bg-[var(--forge-accent)]" style={{ width: `${value}%` }} />
                </div>
              </div>
            ))}
            <DashboardBars values={clusterBars} label="Sample cluster health trend" />
          </CardContent>
        </Card>
        <Card>
          <CardHeader title="Quick actions" />
          <CardContent>
            <DashboardLinks links={[
              ['View generated projects', '/admin/generated-projects'],
              ['Manage users', '/admin/user-management'],
              ['Review audit logs', '/admin/audit-logs'],
              ['Review system usage', '/admin/system-usage'],
              ['Open profile settings', '/profile'],
            ]} />
          </CardContent>
        </Card>
      </div>

      <div className="dashboard-info-grid">
        <Card>
          <Database className="h-5 w-5 text-[var(--forge-accent)]" aria-hidden="true" />
          <h2>Database</h2>
          <p>Neon PostgreSQL</p>
        </Card>
        <Card>
          <MonitorDot className="h-5 w-5 text-emerald-300" aria-hidden="true" />
          <h2>Monitoring</h2>
          <p>Review platform usage and request activity.</p>
        </Card>
        <Card>
          <HeartPulse className="h-5 w-5 text-amber-300" aria-hidden="true" />
          <h2>Self-healing</h2>
          <p>Operate with healing workflow rules.</p>
        </Card>
      </div>
    </div>
  )
}
