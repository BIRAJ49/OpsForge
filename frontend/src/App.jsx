import { Component, lazy, Suspense, useEffect, useState } from 'react'
import { BrowserRouter, Navigate, Route, Routes, useLocation, useNavigate } from 'react-router-dom'
import { MotionConfig, motion } from 'framer-motion'
import { AppNav } from './components/layout/AppNav'
import { WorkspaceLayout } from './components/layout/Sidebar'
import { ButtonLink } from './components/ui/Button'
import { Card, CardContent } from './components/ui/Card'
import { api, unwrap } from './services/api'
import { adminNavItems, navigationPath, userNavGroups } from './config/navigation'

const LandingPage = lazy(() => import('./pages/saas/LandingPage'))
const AuthPage = lazy(() => import('./pages/saas/AuthPage'))
const GeneratorPage = lazy(() => import('./pages/saas/GeneratorPage'))
const ResultPage = lazy(() => import('./pages/saas/ResultPage'))
const Profile = lazy(() => import('./pages/saas/Profile'))
const UserDashboard = lazy(() => import('./pages/saas/UserDashboard'))
const AdminDashboard = lazy(() => import('./pages/saas/AdminDashboard'))
const UserManagement = lazy(() => import('./pages/saas/UserManagement'))
const SaasAdminProjects = lazy(() => import('./pages/saas/AdminProjects'))
const SystemUsage = lazy(() => import('./pages/saas/SystemUsage'))
const AdminAuditLogs = lazy(() => import('./pages/admin/AdminAuditLogs'))
const Overview = lazy(() => import('./pages/Overview'))
const Projects = lazy(() => import('./pages/Projects'))
const GeneratedFiles = lazy(() => import('./pages/GeneratedFiles'))
const GitHubPush = lazy(() => import('./pages/GitHubPush'))
const GeneratedFilePreview = lazy(() => import('./pages/GeneratedFilePreview'))
const Deployments = lazy(() => import('./pages/Deployments'))
const GitOps = lazy(() => import('./pages/GitOps'))
const Kubernetes = lazy(() => import('./pages/Kubernetes'))
const Monitoring = lazy(() => import('./pages/Monitoring'))
const Logs = lazy(() => import('./pages/Logs'))
const ExternalProjectLogs = lazy(() => import('./pages/ExternalProjectLogs'))
const Incidents = lazy(() => import('./pages/Incidents'))
const HealingActions = lazy(() => import('./pages/HealingActions'))
const OpsMindPage = lazy(() => import('./features/chatbot/ChatbotPage'))
const Security = lazy(() => import('./pages/Security'))
const Infrastructure = lazy(() => import('./pages/Infrastructure'))
const Settings = lazy(() => import('./pages/Settings'))
const UploadProject = lazy(() => import('./pages/UploadProject'))
const ProjectAnalysis = lazy(() => import('./pages/ProjectAnalysis'))
const ConnectGitHub = lazy(() => import('./pages/ConnectGitHub'))

function LoadingState() {
  return (
    <div className="grid gap-6" role="status" aria-label="Loading page">
      <div className="grid gap-2">
        <div className="h-7 w-56 max-w-full animate-pulse rounded bg-slate-800" />
        <div className="h-4 w-96 max-w-full animate-pulse rounded bg-slate-800/70" />
      </div>
      <div className="h-24 animate-pulse rounded-lg border border-slate-800 bg-slate-900" />
      <div className="h-64 animate-pulse rounded-lg border border-slate-800 bg-slate-900" />
    </div>
  )
}

const staticTitles = {
  '/': 'OpsForge: turn a repository into a running Kubernetes deployment',
  '/login': 'Log in',
  '/signup': 'Create an account',
  '/forgot-password': 'Reset your password',
  '/reset-password': 'Choose a new password',
  '/generate': 'Generate a project',
  '/profile': 'Profile',
  '/app/upload-project': 'Upload a project',
  '/app/connect-github': 'Connect GitHub',
}
const navTitles = Object.fromEntries(
  [...userNavGroups.flatMap(([, items]) => items), ...adminNavItems].map(({ name, path }) => [path, name]),
)

function LegacyOpsMindRoute() {
  const location = useLocation()
  return <Navigate to={{ pathname: '/app/opsmind', search: location.search }} replace />
}

function routeTitle(pathname) {
  if (staticTitles[pathname]) return staticTitles[pathname]
  if (navTitles[pathname]) return navTitles[pathname]
  if (pathname.startsWith('/result/')) return 'Project result'
  if (/^\/app\/projects\/[^/]+\/analysis$/.test(pathname)) return 'Project analysis'
  if (/^\/app\/projects\/[^/]+\/github\/push$/.test(pathname)) return 'Push to GitHub'
  if (pathname.startsWith('/app/logs/external/')) return 'External project logs'
  if (pathname.startsWith('/app/generated-files/')) return 'Generated file'
  return null
}

function useDocumentTitle(pathname) {
  useEffect(() => {
    const title = routeTitle(pathname)
    document.title = pathname === '/' ? title : `${title || 'Page not found'} – OpsForge`
  }, [pathname])
}

function GlobalActivityIndicator() {
  const [activeRequests, setActiveRequests] = useState(0)

  useEffect(() => {
    const start = () => setActiveRequests((count) => count + 1)
    const end = () => setActiveRequests((count) => Math.max(0, count - 1))
    window.addEventListener('opsforge:api-start', start)
    window.addEventListener('opsforge:api-end', end)
    return () => {
      window.removeEventListener('opsforge:api-start', start)
      window.removeEventListener('opsforge:api-end', end)
    }
  }, [])

  if (!activeRequests) return null
  return (
    <div className="pointer-events-none fixed left-0 right-0 top-0 z-[100]" role="progressbar" aria-label="Loading data">
      <div className="h-0.5 w-full overflow-hidden bg-cyan-900">
        <div className="h-full w-1/3 animate-pulse bg-cyan-400" />
      </div>
    </div>
  )
}

function AuthRequired() {
  return (
    <Card className="mx-auto max-w-xl">
      <CardContent className="p-6 sm:p-8">
        <h1 className="page-title">Sign in to continue</h1>
        <p className="mt-3 text-[0.9375rem] leading-relaxed text-slate-400">
          Projects, deployments, Kubernetes resources, logs, incidents, security scans and healing actions belong to an account. Log in to open them.
        </p>
        <div className="mt-6 flex flex-wrap gap-2">
          <ButtonLink to="/login">Log in</ButtonLink>
          <ButtonLink to="/signup" variant="secondary">Create an account</ButtonLink>
        </div>
      </CardContent>
    </Card>
  )
}

function AdminRequired({ user }) {
  return (
    <Card className="mx-auto max-w-xl">
      <CardContent className="p-6 sm:p-8">
        <h1 className="page-title">Platform admin access required</h1>
        <p className="mt-3 text-[0.9375rem] leading-relaxed text-slate-400">
          You are signed in with the {user?.role || 'guest'} role. Admin accounts are seeded from backend environment variables.
        </p>
        <ButtonLink to="/dashboard" variant="secondary" className="mt-6">Back to your dashboard</ButtonLink>
      </CardContent>
    </Card>
  )
}

function ErrorScreen({ title, description = 'The address may be mistyped, or the page has moved.' }) {
  return (
    <section className="mx-auto max-w-xl py-[clamp(2rem,8vh,5rem)]">
      <p className="font-mono text-sm text-slate-400">{title === 'Page not found' ? '404' : 'Error'}</p>
      <h1 className="page-title mt-2">{title}</h1>
      <p className="mt-3 text-[0.9375rem] leading-relaxed text-slate-400">{description}</p>
      <div className="mt-6 flex flex-wrap gap-2">
        <a className="forge-button forge-button--primary forge-button--md" href="/">Go to the home page</a>
        <a className="forge-button forge-button--secondary forge-button--md" href="/generate">Open the generator</a>
      </div>
    </section>
  )
}

class RenderErrorBoundary extends Component {
  state = { failed: false }

  static getDerivedStateFromError() {
    return { failed: true }
  }

  render() {
    return this.state.failed
      ? <main className="px-4"><ErrorScreen title="Something went wrong" description="This page hit an unexpected error. Reload to try again; your saved projects are not affected." /></main>
      : this.props.children
  }
}

function ProtectedRoute({ user, admin = false, userOnly = false, children }) {
  if (!user) return <AuthRequired />
  if (admin && user.role !== 'ADMIN') return <AdminRequired user={user} />
  if (userOnly && user.role === 'ADMIN') return <Navigate to="/admin/dashboard" replace />
  return children
}

function RouteTransitions({ user, onAuthenticated, onLogout }) {
  const location = useLocation()
  useDocumentTitle(navigationPath(location.pathname))

  useEffect(() => {
    window.scrollTo({ top: 0, left: 0, behavior: 'auto' })
  }, [location.pathname])

  return (
    <motion.div
      key={location.pathname}
      initial={{ opacity: 0.6 }}
      animate={{ opacity: 1 }}
      transition={{ duration: 0.16, ease: 'easeOut' }}
    >
      <Suspense fallback={<LoadingState />}>
        <Routes location={location}>
          <Route path="/" element={<LandingPage user={user} />} />
          <Route path="/generate" element={user ? <ProtectedRoute user={user} userOnly><GeneratorPage user={user} /></ProtectedRoute> : <GeneratorPage user={user} />} />
          <Route path="/result/:id" element={user ? <ProtectedRoute user={user} userOnly><ResultPage /></ProtectedRoute> : <ResultPage />} />
          <Route path="/login" element={<AuthPage key="login" mode="login" onAuthenticated={onAuthenticated} />} />
          <Route path="/signup" element={<AuthPage key="signup" mode="signup" onAuthenticated={onAuthenticated} />} />
          <Route path="/forgot-password" element={<AuthPage key="forgot" mode="forgot" onAuthenticated={onAuthenticated} />} />
          <Route path="/reset-password" element={<AuthPage key="reset" mode="reset" onAuthenticated={onAuthenticated} />} />

          <Route path="/dashboard" element={<ProtectedRoute user={user} userOnly><UserDashboard user={user} /></ProtectedRoute>} />
          <Route path="/my-projects" element={<Navigate to="/app/projects" replace />} />
          <Route path="/app" element={<Navigate to="/app/overview" replace />} />
          <Route path="/app/overview" element={<ProtectedRoute user={user} userOnly><Overview user={user} /></ProtectedRoute>} />
          <Route path="/app/projects" element={<ProtectedRoute user={user} userOnly><Projects user={user} /></ProtectedRoute>} />
          <Route path="/app/create-project" element={<Navigate to="/generate" replace />} />
          <Route path="/app/upload-project" element={<ProtectedRoute user={user} userOnly><UploadProject /></ProtectedRoute>} />
          <Route path="/app/project-analysis" element={<ProtectedRoute user={user} userOnly><ProjectAnalysis /></ProtectedRoute>} />
          <Route path="/app/projects/:projectId/analysis" element={<ProtectedRoute user={user} userOnly><ProjectAnalysis /></ProtectedRoute>} />
          <Route path="/app/projects/:projectId/github/push" element={<ProtectedRoute user={user} userOnly><GitHubPush /></ProtectedRoute>} />
          <Route path="/app/devops-generator" element={<Navigate to="/app/project-analysis" replace />} />
          <Route path="/app/connect-github" element={<ProtectedRoute user={user}><ConnectGitHub /></ProtectedRoute>} />
          <Route path="/app/generated-files" element={<ProtectedRoute user={user} userOnly><GeneratedFiles /></ProtectedRoute>} />
          <Route path="/app/generated-files/:fileId" element={<ProtectedRoute user={user} userOnly><GeneratedFilePreview /></ProtectedRoute>} />
          <Route path="/app/deployments" element={<ProtectedRoute user={user} userOnly><Deployments /></ProtectedRoute>} />
          <Route path="/app/gitops" element={<ProtectedRoute user={user} userOnly><GitOps /></ProtectedRoute>} />
          <Route path="/app/kubernetes" element={<ProtectedRoute user={user} userOnly><Kubernetes /></ProtectedRoute>} />
          <Route path="/app/monitoring" element={<ProtectedRoute user={user} userOnly><Monitoring user={user} /></ProtectedRoute>} />
          <Route path="/app/logs" element={<ProtectedRoute user={user} userOnly><Logs /></ProtectedRoute>} />
          <Route path="/app/logs/external/:projectId" element={<ProtectedRoute user={user} userOnly><ExternalProjectLogs /></ProtectedRoute>} />
          <Route path="/app/incidents" element={<ProtectedRoute user={user} userOnly><Incidents /></ProtectedRoute>} />
          <Route path="/app/healing-actions" element={<ProtectedRoute user={user} userOnly><HealingActions user={user} /></ProtectedRoute>} />
          <Route path="/app/opsmind" element={<ProtectedRoute user={user} userOnly><OpsMindPage /></ProtectedRoute>} />
          <Route path="/app/chatbot" element={<ProtectedRoute user={user} userOnly><LegacyOpsMindRoute /></ProtectedRoute>} />
          <Route path="/app/ai-assistant" element={<ProtectedRoute user={user} userOnly><LegacyOpsMindRoute /></ProtectedRoute>} />
          <Route path="/app/security" element={<ProtectedRoute user={user} userOnly><Security /></ProtectedRoute>} />
          <Route path="/app/infrastructure" element={<ProtectedRoute user={user} userOnly><Infrastructure /></ProtectedRoute>} />
          <Route path="/app/settings" element={<ProtectedRoute user={user} userOnly><Settings onProfileUpdated={onAuthenticated} /></ProtectedRoute>} />
          <Route path="/profile" element={<ProtectedRoute user={user}><Profile user={user} onLogout={onLogout} /></ProtectedRoute>} />

          <Route path="/admin" element={<Navigate to="/admin/dashboard" replace />} />
          <Route path="/admin/dashboard" element={<ProtectedRoute user={user} admin><AdminDashboard /></ProtectedRoute>} />
          <Route path="/admin/user-management" element={<ProtectedRoute user={user} admin><UserManagement /></ProtectedRoute>} />
          <Route path="/admin/generated-projects" element={<ProtectedRoute user={user} admin><SaasAdminProjects /></ProtectedRoute>} />
          <Route path="/admin/system-usage" element={<ProtectedRoute user={user} admin><SystemUsage /></ProtectedRoute>} />
          <Route path="/admin/monitoring" element={<ProtectedRoute user={user} admin><Monitoring user={user} /></ProtectedRoute>} />
          <Route path="/admin/healing-actions" element={<ProtectedRoute user={user} admin><HealingActions user={user} /></ProtectedRoute>} />
          <Route path="/admin/audit-logs" element={<ProtectedRoute user={user} admin><AdminAuditLogs /></ProtectedRoute>} />
          <Route path="*" element={<ErrorScreen title="Page not found" />} />
        </Routes>
      </Suspense>
    </motion.div>
  )
}

function AppShell() {
  const navigate = useNavigate()
  const pathname = navigationPath(useLocation().pathname)
  const [user, setUser] = useState(() => {
    const stored = localStorage.getItem('opsforge_user')
    return stored ? JSON.parse(stored) : null
  })
  const [checkingAuth, setCheckingAuth] = useState(Boolean(localStorage.getItem('opsforge_access_token')))

  useEffect(() => {
    async function loadUser() {
      if (!localStorage.getItem('opsforge_access_token')) {
        setCheckingAuth(false)
        return
      }
      try {
        const currentUser = unwrap(await api.get('/auth/me'))
        localStorage.setItem('opsforge_user', JSON.stringify(currentUser))
        setUser(currentUser)
      } catch {
        localStorage.removeItem('opsforge_access_token')
        localStorage.removeItem('opsforge_refresh_token')
        localStorage.removeItem('opsforge_user')
        setUser(null)
      } finally {
        setCheckingAuth(false)
      }
    }
    void loadUser()
  }, [])

  async function logout() {
    const refreshToken = localStorage.getItem('opsforge_refresh_token')
    try {
      if (refreshToken) await api.post('/auth/logout', { refresh_token: refreshToken })
    } catch {
      // Local logout still clears the browser session if the API is unavailable.
    }
    localStorage.removeItem('opsforge_access_token')
    localStorage.removeItem('opsforge_refresh_token')
    localStorage.removeItem('opsforge_user')
    setUser(null)
    void navigate('/')
  }

  function handleAuthenticated(currentUser) {
    setUser(currentUser)
  }

  if (checkingAuth) {
    return (
      <div className="grid min-h-svh place-items-center bg-slate-950" role="status" aria-label="Checking your session">
        <span className="forge-button-spinner h-6! w-6! text-cyan-400" />
      </div>
    )
  }

  const workspace = user && (
    pathname === '/profile' || pathname === '/dashboard' || pathname === '/generate' ||
    pathname === '/app' || pathname.startsWith('/app/') || pathname.startsWith('/result/') ||
    (user.role === 'ADMIN' && (pathname === '/admin' || pathname.startsWith('/admin/')))
  )
  const authPage = ['/login', '/signup', '/forgot-password', '/reset-password'].includes(pathname)
  const publicShell = pathname === '/' ? 'public-shell public-shell--landing' : authPage ? 'public-shell public-shell--auth' : 'public-shell'
  const content = <RouteTransitions user={user} onAuthenticated={handleAuthenticated} onLogout={logout} />

  return (
    <div className={workspace ? 'min-h-svh' : publicShell}>
      <a className="skip-link" href="#main-content">Skip to content</a>
      <GlobalActivityIndicator />
      {workspace ? (
        <WorkspaceLayout user={user} onLogout={logout}>{content}</WorkspaceLayout>
      ) : (
        <>
          <AppNav user={user} onLogout={logout} />
          <main id="main-content" tabIndex={-1} className={pathname === '/' ? undefined : 'public-content'}>
            {content}
          </main>
        </>
      )}
    </div>
  )
}

export default function App() {
  return (
    <RenderErrorBoundary>
      <BrowserRouter>
        <MotionConfig reducedMotion="user">
          <AppShell />
        </MotionConfig>
      </BrowserRouter>
    </RenderErrorBoundary>
  )
}
