import { useEffect, useState } from 'react'
import { Link, NavLink } from 'react-router-dom'
import { useReducedMotion } from 'framer-motion'
import { Area, AreaChart, CartesianGrid, ReferenceDot, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import {
  AlertTriangle,
  ChevronRight,
  Cloud,
  Download,
  FolderGit2,
  GitBranch,
  HeartPulse,
  Rocket,
  Search,
  ShieldCheck,
  UploadCloud,
  Plus,
} from 'lucide-react'
import { Button, ButtonLink } from '../../components/ui/Button'
import { Card, CardContent, CardHeader } from '../../components/ui/Card'
import { Badge } from '../../components/ui/Badge'
import { DashboardActivity, DashboardLinks, DashboardMetric } from '../../components/ui/DashboardPanels'
import { projectsForUser } from '../../utils/generator'
import { api, unwrap } from '../../services/api'
import './user-dashboard.css'

const activitySeries = [
  { day: 'Mon', activity: 42 },
  { day: 'Tue', activity: 68 },
  { day: 'Wed', activity: 55 },
  { day: 'Thu', activity: 82 },
  { day: 'Fri', activity: 89 },
  { day: 'Sat', activity: 74 },
  { day: 'Sun', activity: 88 },
]

const dashboardViews = [
  ['Summary', '/dashboard'],
  ['Projects', '/app/projects'],
  ['Deployments', '/app/deployments'],
  ['Monitoring', '/app/monitoring'],
]

function DeploymentActivityChart() {
  const reduceMotion = useReducedMotion()
  const latest = activitySeries.at(-1)

  return (
    <div className="user-dashboard-chart" role="group" aria-label="Sample activity levels from Monday through Sunday">
      <ResponsiveContainer width="100%" height="100%">
        <AreaChart data={activitySeries} margin={{ top: 8, right: 8, bottom: 0, left: 0 }}>
          <CartesianGrid vertical={false} stroke="var(--forge-rule)" />
          <XAxis dataKey="day" axisLine={false} tickLine={false} tickMargin={8} minTickGap={8} tick={{ fontSize: 12 }} />
          <YAxis domain={[0, 100]} ticks={[0, 25, 50, 75, 100]} axisLine={false} tickLine={false} width={31} tick={{ fontSize: 12 }} />
          <Tooltip
            contentStyle={{ background: 'var(--forge-surface)', border: '1px solid var(--forge-rule)', borderRadius: 8 }}
            cursor={{ stroke: 'var(--forge-strong-rule)', strokeDasharray: '4 4' }}
          />
          <Area
            dataKey="activity"
            name="Sample activity"
            type="monotone"
            stroke="var(--forge-primary)"
            strokeWidth={2.5}
            fill="var(--forge-primary)"
            fillOpacity={0.18}
            activeDot={{ r: 5, fill: 'var(--forge-highlight)', stroke: 'var(--forge-ink)', strokeWidth: 1 }}
            isAnimationActive={!reduceMotion}
            animationDuration={400}
          />
          <ReferenceDot x={latest.day} y={latest.activity} r={4} fill="var(--forge-highlight)" stroke="var(--forge-ink)" />
        </AreaChart>
      </ResponsiveContainer>
    </div>
  )
}

function ProgressLine({ label, value }) {
  return (
    <div>
      <div className="mb-2 flex items-center justify-between text-sm">
        <span className="text-slate-300">{label}</span>
        <span className="text-slate-500">{value}%</span>
      </div>
      <div className="h-2 overflow-hidden rounded-full bg-slate-800">
        <div className="h-full rounded-full bg-[var(--forge-accent)]" style={{ width: `${value}%` }} />
      </div>
    </div>
  )
}

export default function UserDashboard({ user }) {
  const [dashboard, setDashboard] = useState(null)
  const [searchQuery, setSearchQuery] = useState('')
  const localProjects = projectsForUser(user)
  const projects = dashboard?.recent_projects?.length
    ? dashboard.recent_projects.map((project) => ({
        id: `backend-${project.id}`,
        title: project.title,
        projectType: project.project_type,
        environment: project.environment,
        deploymentType: project.deployment_type,
      }))
    : localProjects
  const normalizedSearch = searchQuery.trim().toLowerCase()
  const filteredProjects = normalizedSearch
    ? projects.filter((project) =>
        [
          project.title,
          project.projectType,
          project.difficulty,
          project.environment,
          project.deploymentType,
          project.requirement,
          ...(project.tools || []),
        ]
          .filter(Boolean)
          .join(' ')
          .toLowerCase()
          .includes(normalizedSearch),
      )
    : projects
  const downloads = dashboard?.downloads ?? localProjects.reduce((sum, project) => sum + (project.downloads?.zip || 0) + (project.downloads?.pdf || 0), 0)
  const currentProject = filteredProjects[0] || projects[0]
  const activityProjects = normalizedSearch ? filteredProjects : projects
  const recentActivity = activityProjects.length
    ? activityProjects.slice(0, 5).map((project, index) => [`Generated ${project.projectType} project`, `${index + 3} min ago`, project.id])
    : [
        ['Generated Helm chart for job-portal', '3 min ago', 'demo-1'],
        ['Pushed code to GitHub', '4 min ago', 'demo-2'],
        ['Published image to GHCR', '5 min ago', 'demo-3'],
        ['Argo CD synced production', '6 min ago', 'demo-4'],
        ['Trivy scan completed', '7 min ago', 'demo-5'],
      ]

  useEffect(() => {
    async function loadDashboard() {
      try {
        setDashboard(unwrap(await api.get('/users/dashboard')))
      } catch {
        setDashboard(null)
      }
    }
    void loadDashboard()
  }, [])

  return (
    <div className="user-dashboard">
      <header className="user-dashboard-header">
        <div>
          <h1 className="page-title">Project Control Center</h1>
          <p className="page-description">Create, upload, download, and reopen your DevOps projects.</p>
        </div>
        <div className="user-dashboard-actions">
          <ButtonLink to="/generate" icon={Plus}>Create project</ButtonLink>
          <ButtonLink to="/app/upload-project" variant="secondary" icon={UploadCloud}>Upload project</ButtonLink>
          <ButtonLink to="/app/connect-github" variant="secondary" icon={GitBranch}>Connect GitHub</ButtonLink>
        </div>
      </header>

      <div className="user-dashboard-navigation">
        <nav className="user-dashboard-views" aria-label="Dashboard views">
          {dashboardViews.map(([label, path]) => (
            <NavLink key={path} to={path} end>{label}</NavLink>
          ))}
        </nav>
        <label className="user-dashboard-search">
          <Search size={17} aria-hidden="true" />
          <input
            aria-label="Search my projects"
            value={searchQuery}
            onChange={(event) => setSearchQuery(event.target.value)}
            placeholder="Search my projects…"
          />
        </label>
      </div>

      {normalizedSearch && (
        <Card>
          <CardHeader
            title="Search results"
            description={`${filteredProjects.length} result${filteredProjects.length === 1 ? '' : 's'} for “${searchQuery.trim()}”`}
            action={<Button type="button" variant="ghost" size="sm" onClick={() => setSearchQuery('')}>Clear search</Button>}
          />
          {filteredProjects.length > 0 && (
            <CardContent className="grid gap-2 sm:grid-cols-2">
              {filteredProjects.slice(0, 6).map((project) => {
                const backendId = project.id?.startsWith('backend-') ? project.id.replace('backend-', '') : null
                return (
                  <Link
                    key={project.id}
                    to={backendId ? `/app/projects/${backendId}/analysis` : `/result/${project.id}`}
                    className="flex items-center justify-between gap-3 rounded-lg border border-slate-800 bg-slate-950/60 p-3 transition hover:border-cyan-400/50"
                  >
                    <span className="min-w-0">
                      <strong className="block truncate text-sm">{project.title}</strong>
                      <span className="mt-1 block text-sm text-slate-400">{project.projectType || 'Project'}</span>
                    </span>
                    <ChevronRight className="h-4 w-4 shrink-0 text-cyan-300" aria-hidden="true" />
                  </Link>
                )
              })}
            </CardContent>
          )}
        </Card>
      )}

      <Card className="user-dashboard-analytics">
        <div className="user-dashboard-metrics">
          <DashboardMetric icon={FolderGit2} label="Projects" value={dashboard?.total_projects ?? projects.length} detail="Only your projects" />
          <DashboardMetric icon={Rocket} label="Saved projects" value={dashboard?.saved_projects ?? projects.length} detail="Available in history" tone="green" />
          <DashboardMetric icon={AlertTriangle} label="Open incidents" value="0" detail="Example count" tone="amber" />
          <DashboardMetric icon={Download} label="Downloads" value={downloads} detail="ZIP and PDF exports" tone="rose" />
        </div>
        <CardHeader title="Deployment activity" description="Generation and download activity over a week" action={<Badge>Sample data</Badge>} />
        <CardContent className="user-dashboard-plot">
          <DeploymentActivityChart />
        </CardContent>
      </Card>

      <div className="user-dashboard-panels">
        <Card>
          <CardHeader title="Current project health" action={<Badge>Sample data</Badge>} />
          <CardContent className="space-y-4">
            <ProgressLine label="Generation health" value={projects.length ? 96 : 0} />
            <ProgressLine label="Download readiness" value={projects.length ? 88 : 0} />
            <ProgressLine label="History coverage" value={projects.length ? 72 : 0} />
            <ProgressLine label="Security score" value={projects.length ? 82 : 0} />
            {!projects.length && <p className="text-sm text-slate-400">Generate your first project to see health details.</p>}
          </CardContent>
        </Card>
        <Card>
          <CardHeader title="Recent activity" action={<Badge>{activityProjects.length ? 'Example timing' : 'Sample data'}</Badge>} />
          <CardContent><DashboardActivity items={recentActivity} /></CardContent>
        </Card>
      </div>

      <Card className="user-dashboard-shortcuts">
        <CardHeader title="Quick actions" />
        <CardContent>
          <DashboardLinks links={[
            ['Open project analysis', currentProject?.id?.startsWith('backend-') ? `/app/projects/${currentProject.id.replace('backend-', '')}/analysis` : '/app/project-analysis'],
            ['Generate files', '/generate'],
            ['View projects', '/app/projects'],
            ['Open latest result', currentProject ? `/result/${currentProject.id}` : '/generate'],
            ['Manage profile', '/profile'],
          ]} />
        </CardContent>
      </Card>

      <div className="dashboard-info-grid">
        <Card>
          <Cloud className="h-5 w-5 text-cyan-300" aria-hidden="true" />
          <h2>Project types</h2>
          <p>Docker, Kubernetes, CI/CD, Terraform, AWS, monitoring, and self-healing.</p>
        </Card>
        <Card>
          <ShieldCheck className="h-5 w-5 text-emerald-300" aria-hidden="true" />
          <h2>Account scope</h2>
          <p>See projects generated under your account.</p>
        </Card>
        <Card>
          <HeartPulse className="h-5 w-5 text-amber-300" aria-hidden="true" />
          <h2>Downloads</h2>
          <p>Export generated plans as ZIP and PDF files.</p>
        </Card>
      </div>
    </div>
  )
}
