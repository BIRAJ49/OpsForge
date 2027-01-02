import { Component, startTransition, Suspense, useEffect, useState } from 'react'
import { flushSync } from 'react-dom'
import { BrowserRouter, Navigate, Route, Routes, useLocation, useNavigate } from 'react-router-dom'
import { DeployingOff } from './components/DeployingOff'
import { ActivityBar } from './components/layout/ActivityBar'
import { AppNav } from './components/layout/AppNav'
import { WorkspaceLayout } from './components/layout/Sidebar'
import { Button, ButtonLink } from './components/ui/Button'
import { Card, CardContent } from './components/ui/Card'
import { ConfirmDialog } from './components/ui/ConfirmDialog'
import { DashboardMetric, StatStrip } from './components/ui/DashboardPanels'
import { PanelLoading, SkeletonText } from './components/ui/PanelState'
import { adminNavItems, navigationPath, needsAccount, userNavGroups } from './config/navigation'
import * as pages from './config/pages'
import { usePageStart } from './hooks/usePageStart'
import { api, unwrap } from './services/api'
import { clearSession, endSession, followOtherTabs, startPage, storedUser } from './utils/session'
import { forgetBrowser, forgetTab } from './utils/tabStorage'

/* The shape of a workspace page, for the moment before its code has arrived. */
function PageLoading() {
  return (
    <>
      <output className="sr-only">Loading page…</output>
      <div className="dashboard page-loading" aria-hidden="true">
        <div>
          <p className="page-title"><SkeletonText width="13rem" /></p>
          <p className="page-description"><SkeletonText width="27rem" /></p>
        </div>
        <StatStrip loading>
          {['8rem', '6rem', '7rem', '5rem'].map((width) => <DashboardMetric key={width} label={<SkeletonText width={width} />} detail="" loading />)}
        </StatStrip>
        <div className="ruled-panel"><PanelLoading rows={4} /></div>
      </div>
    </>
  )
}

const staticTitles = {
  '/': 'OpsForge: Docker, CI and Kubernetes files for your repository',
  '/login': 'Log in',
  '/signup': 'Create an account',
  '/forgot-password': 'Reset your password',
  '/reset-password': 'Choose a new password',
  '/generate': 'Generate a project',
  '/profile': 'Profile',
  '/app/upload-project': 'Upload a repository',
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

function AuthRequired() {
  const { pathname, search } = useLocation()
  // After logging in, people come back to the page they asked for.
  const state = { from: pathname + search }
  return (
    <Card className="mx-auto max-w-xl">
      <CardContent className="p-6 sm:p-8">
        <h1 className="page-title">Log in to continue</h1>
        <p className="mt-3 text-[0.9375rem] leading-relaxed text-slate-400">
          This page belongs to an account. Log in and it opens right away.
        </p>
        <div className="mt-6 flex flex-wrap gap-2">
          <ButtonLink to="/login" state={state}>Log in</ButtonLink>
          <ButtonLink to="/signup" state={state} variant="secondary">Create an account</ButtonLink>
        </div>
      </CardContent>
    </Card>
  )
}

function AdminRequired() {
  return (
    <Card className="mx-auto max-w-xl">
      <CardContent className="p-6 sm:p-8">
        <h1 className="page-title">Only admins can open this page</h1>
        <p className="mt-3 text-[0.9375rem] leading-relaxed text-slate-400">
          Your account has no admin rights. Your own projects are on your dashboard.
        </p>
        <ButtonLink to="/dashboard" variant="secondary" className="mt-6">Back to your dashboard</ButtonLink>
      </CardContent>
    </Card>
  )
}

function MessagePage({ title, children, actions }) {
  return (
    <section className="mx-auto max-w-xl py-[clamp(2rem,8vh,5rem)]">
      <h1 className="page-title">{title}</h1>
      <p className="mt-3 text-[0.9375rem] leading-relaxed text-slate-400">{children}</p>
      <div className="mt-6 flex flex-wrap gap-2">{actions}</div>
    </section>
  )
}

function NotFound({ user }) {
  return (
    <MessagePage
      title="Page not found"
      actions={(
        <>
          <ButtonLink to={user ? startPage(user) : '/'}>{user ? 'Open your dashboard' : 'Go to the home page'}</ButtonLink>
          {user?.role !== 'ADMIN' && <ButtonLink to="/generate" variant="secondary">Generate a project</ButtonLink>}
        </>
      )}
    >
      The address may be mistyped, or the page has moved.
    </MessagePage>
  )
}

/* A page that crashes is replaced by this message. The menu around it keeps working,
   and the next page starts fresh. */
class CrashGuard extends Component {
  state = { failed: false, pathname: this.props.pathname }

  static getDerivedStateFromError() {
    return { failed: true }
  }

  static getDerivedStateFromProps({ pathname }, state) {
    return pathname === state.pathname ? null : { failed: false, pathname }
  }

  render() {
    if (!this.state.failed) return this.props.children
    return (
      <MessagePage
        title="This page could not be shown"
        actions={(
          <>
            <Button onClick={() => { window.location.reload() }}>Reload page</Button>
            <a className="forge-button forge-button--secondary forge-button--md" href="/">Go to the home page</a>
          </>
        )}
      >
        Something in it failed. Your projects are not affected. Reload the page, or open another one.
      </MessagePage>
    )
  }
}

function ProtectedRoute({ user, admin = false, userOnly = false, deploys = false, children }) {
  if (!user) return <AuthRequired />
  if (admin && user.role !== 'ADMIN') return <AdminRequired />
  if (userOnly && user.role === 'ADMIN') return <Navigate to="/admin/dashboard" replace />
  if (deploys && user.can_deploy === false) return <DeployingOff />
  return children
}

function PageRoutes({ user, onAuthenticated, onLogout }) {
  const location = useLocation()
  const signedIn = user && <Navigate to={startPage(user, location.state)} replace />
  useDocumentTitle(navigationPath(location.pathname))
  usePageStart()

  return (
    <div className="page" key={location.pathname}>
      <Routes location={location}>
        <Route path="/" element={<pages.LandingPage user={user} />} />
        <Route path="/generate" element={user ? <ProtectedRoute user={user} userOnly><pages.GeneratorPage user={user} /></ProtectedRoute> : <pages.GeneratorPage user={user} />} />
        <Route path="/result/:id" element={user ? <ProtectedRoute user={user} userOnly><pages.ResultPage /></ProtectedRoute> : <pages.ResultPage />} />
        <Route path="/login" element={signedIn || <pages.AuthPage key={location.key} mode="login" onAuthenticated={onAuthenticated} />} />
        <Route path="/signup" element={signedIn || <pages.AuthPage key={location.key} mode="signup" onAuthenticated={onAuthenticated} />} />
        <Route path="/forgot-password" element={<pages.AuthPage key={location.key} mode="forgot" onAuthenticated={onAuthenticated} />} />
        <Route path="/reset-password" element={<pages.AuthPage key={location.key} mode="reset" onAuthenticated={onAuthenticated} />} />

        <Route path="/dashboard" element={<ProtectedRoute user={user} userOnly><pages.UserDashboard user={user} /></ProtectedRoute>} />
        <Route path="/my-projects" element={<Navigate to="/app/projects" replace />} />
        <Route path="/app" element={<Navigate to="/app/overview" replace />} />
        <Route path="/app/overview" element={<ProtectedRoute user={user} userOnly><pages.Overview user={user} /></ProtectedRoute>} />
        <Route path="/app/projects" element={<ProtectedRoute user={user} userOnly><pages.Projects user={user} /></ProtectedRoute>} />
        <Route path="/app/create-project" element={<Navigate to="/generate" replace />} />
        <Route path="/app/upload-project" element={<ProtectedRoute user={user} userOnly><pages.UploadProject /></ProtectedRoute>} />
        <Route path="/app/project-analysis" element={<ProtectedRoute user={user} userOnly><pages.ProjectAnalysis /></ProtectedRoute>} />
        <Route path="/app/projects/:projectId/analysis" element={<ProtectedRoute user={user} userOnly><pages.ProjectAnalysis /></ProtectedRoute>} />
        <Route path="/app/projects/:projectId/github/push" element={<ProtectedRoute user={user} userOnly><pages.GitHubPush /></ProtectedRoute>} />
        <Route path="/app/devops-generator" element={<Navigate to="/app/project-analysis" replace />} />
        <Route path="/app/connect-github" element={<ProtectedRoute user={user}><pages.ConnectGitHub /></ProtectedRoute>} />
        <Route path="/app/generated-files" element={<ProtectedRoute user={user} userOnly><pages.GeneratedFiles /></ProtectedRoute>} />
        <Route path="/app/generated-files/:fileId" element={<ProtectedRoute user={user} userOnly><pages.GeneratedFilePreview /></ProtectedRoute>} />
        <Route path="/app/deployments" element={<ProtectedRoute user={user} userOnly deploys><pages.Deployments /></ProtectedRoute>} />
        <Route path="/app/gitops" element={<ProtectedRoute user={user} userOnly deploys><pages.GitOps /></ProtectedRoute>} />
        <Route path="/app/kubernetes" element={<ProtectedRoute user={user} userOnly deploys><pages.Kubernetes /></ProtectedRoute>} />
        <Route path="/app/monitoring" element={<ProtectedRoute user={user} userOnly><pages.Monitoring user={user} /></ProtectedRoute>} />
        <Route path="/app/logs" element={<ProtectedRoute user={user} userOnly deploys><pages.Logs /></ProtectedRoute>} />
        <Route path="/app/logs/external/:projectId" element={<ProtectedRoute user={user} userOnly><pages.ExternalProjectLogs /></ProtectedRoute>} />
        <Route path="/app/incidents" element={<ProtectedRoute user={user} userOnly><pages.Incidents /></ProtectedRoute>} />
        <Route path="/app/healing-actions" element={<ProtectedRoute user={user} userOnly deploys><pages.HealingActions user={user} /></ProtectedRoute>} />
        <Route path="/app/opsmind" element={<ProtectedRoute user={user} userOnly><pages.OpsMindPage /></ProtectedRoute>} />
        <Route path="/app/chatbot" element={<ProtectedRoute user={user} userOnly><LegacyOpsMindRoute /></ProtectedRoute>} />
        <Route path="/app/ai-assistant" element={<ProtectedRoute user={user} userOnly><LegacyOpsMindRoute /></ProtectedRoute>} />
        <Route path="/app/security" element={<ProtectedRoute user={user} userOnly><pages.Security /></ProtectedRoute>} />
        <Route path="/app/infrastructure" element={<ProtectedRoute user={user} userOnly><pages.Infrastructure /></ProtectedRoute>} />
        <Route path="/app/settings" element={<ProtectedRoute user={user} userOnly><pages.Settings onProfileUpdated={onAuthenticated} onLogout={onLogout} /></ProtectedRoute>} />
        <Route path="/profile" element={<ProtectedRoute user={user}><pages.Profile user={user} onLogout={onLogout} /></ProtectedRoute>} />

        <Route path="/admin" element={<Navigate to="/admin/dashboard" replace />} />
        <Route path="/admin/dashboard" element={<ProtectedRoute user={user} admin><pages.AdminDashboard /></ProtectedRoute>} />
        <Route path="/admin/user-management" element={<ProtectedRoute user={user} admin><pages.UserManagement user={user} /></ProtectedRoute>} />
        <Route path="/admin/generated-projects" element={<ProtectedRoute user={user} admin><pages.SaasAdminProjects /></ProtectedRoute>} />
        <Route path="/admin/system-usage" element={<ProtectedRoute user={user} admin><pages.SystemUsage /></ProtectedRoute>} />
        <Route path="/admin/monitoring" element={<ProtectedRoute user={user} admin><pages.Monitoring user={user} /></ProtectedRoute>} />
        <Route path="/admin/healing-actions" element={<ProtectedRoute user={user} admin><pages.HealingActions user={user} /></ProtectedRoute>} />
        <Route path="/admin/audit-logs" element={<ProtectedRoute user={user} admin><pages.AdminAuditLogs /></ProtectedRoute>} />
        <Route path="*" element={<NotFound user={user} />} />
      </Routes>
    </div>
  )
}

const authPages = new Set(['/login', '/signup', '/forgot-password', '/reset-password'])

function AppShell() {
  const navigate = useNavigate()
  const pathname = navigationPath(useLocation().pathname)
  const [user, setUser] = useState(storedUser)

  useEffect(() => pages.preloadLinkedPages(), [])

  // The page opens with the account from the last visit while the server confirms it.
  useEffect(() => {
    function forgetUser() {
      clearSession()
      setUser(null)
    }

    async function confirmSession() {
      if (!localStorage.getItem('opsforge_access_token')) return
      try {
        const current = unwrap(await api.get('/auth/me'))
        // Whoever logged out in the meantime stays logged out.
        if (!localStorage.getItem('opsforge_access_token')) return
        // Kept in memory only: what is stored comes from logging in or from the settings.
        setUser((known) => JSON.stringify(known) === JSON.stringify(current) ? known : current)
      } catch (error) {
        // A server that cannot be reached does not end the session.
        if (error.response?.status === 403) forgetUser()
      }
    }

    window.addEventListener('opsforge:session-ended', forgetUser)
    void confirmSession()
    return () => window.removeEventListener('opsforge:session-ended', forgetUser)
  }, [])

  // At once, so that nothing of one account is still open when the next one logs in.
  useEffect(() => followOtherTabs((current) => {
    if (!current) forgetTab()
    flushSync(() => setUser(current))
  }), [])

  function logout() {
    void endSession()
    forgetBrowser()
    startTransition(() => {
      setUser(null)
      void navigate('/')
    })
  }

  const adminOnly = pathname.startsWith('/admin') && user?.role !== 'ADMIN'
  const workspace = user && !adminOnly && (needsAccount(pathname) || pathname === '/generate' || pathname.startsWith('/result/'))
  const publicShell = authPages.has(pathname) ? 'public-shell public-shell--auth' : 'public-shell'
  // Once a page is open it stays until the next one is ready.
  const content = (
    <CrashGuard pathname={pathname}>
      <Suspense fallback={workspace ? <PageLoading /> : null}>
        <PageRoutes user={user} onAuthenticated={setUser} onLogout={logout} />
      </Suspense>
    </CrashGuard>
  )

  return (
    <div className={workspace ? 'min-h-svh' : publicShell}>
      <a className="skip-link" href="#main-content">Skip to content</a>
      <ActivityBar />
      <ConfirmDialog />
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
    <CrashGuard>
      <BrowserRouter>
        <AppShell />
      </BrowserRouter>
    </CrashGuard>
  )
}
