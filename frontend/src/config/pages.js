import { createElement, lazy, useState } from 'react'
import { matchPath } from 'react-router-dom'

const pages = []
const RELOADED = 'opsforge_reloaded_for_update'

/* After a release the server only has the new files. A tab that was open before asks for an
   old one and gets nothing, so it loads the whole site again, once. */
async function openPage(loaded) {
  try {
    const page = await loaded
    sessionStorage.removeItem(RELOADED)
    return page
  } catch (error) {
    if (sessionStorage.getItem(RELOADED)) throw error
    sessionStorage.setItem(RELOADED, 'yes')
    window.location.reload()
    return new Promise(() => {})
  }
}

/* Every page is a download of its own. The paths tell which address needs it, so the
   download can start before the page is opened. A page that is already here opens at once. */
function page(load, ...paths) {
  let Ready

  async function download() {
    const loaded = await load()
    Ready = loaded.default
    return loaded
  }

  const Waiting = lazy(async () => {
    const loaded = download()
    // React calls this while it draws. The progress line may only change afterwards.
    await null
    window.dispatchEvent(new CustomEvent('opsforge:api-start'))
    try {
      return await openPage(loaded)
    } finally {
      window.dispatchEvent(new CustomEvent('opsforge:api-end'))
    }
  })

  pages.push({ load: download, paths })
  return function Page(props) {
    const [Content] = useState(() => Ready || Waiting)
    return createElement(Content, props)
  }
}

export const LandingPage = page(() => import('../pages/saas/LandingPage'), '/')
export const AuthPage = page(() => import('../pages/saas/AuthPage'), '/login', '/signup', '/forgot-password', '/reset-password')
export const GeneratorPage = page(() => import('../pages/saas/GeneratorPage'), '/generate')
export const ResultPage = page(() => import('../pages/saas/ResultPage'), '/result/:id')
export const Profile = page(() => import('../pages/saas/Profile'), '/profile')
export const UserDashboard = page(() => import('../pages/saas/UserDashboard'), '/dashboard')
export const AdminDashboard = page(() => import('../pages/saas/AdminDashboard'), '/admin/dashboard')
export const UserManagement = page(() => import('../pages/saas/UserManagement'), '/admin/user-management')
export const SaasAdminProjects = page(() => import('../pages/saas/AdminProjects'), '/admin/generated-projects')
export const SystemUsage = page(() => import('../pages/saas/SystemUsage'), '/admin/system-usage')
export const AdminAuditLogs = page(() => import('../pages/admin/AdminAuditLogs'), '/admin/audit-logs')
export const Overview = page(() => import('../pages/Overview'), '/app/overview')
export const Projects = page(() => import('../pages/Projects'), '/app/projects')
export const GeneratedFiles = page(() => import('../pages/GeneratedFiles'), '/app/generated-files')
export const GitHubPush = page(() => import('../pages/GitHubPush'), '/app/projects/:projectId/github/push')
export const GeneratedFilePreview = page(() => import('../pages/GeneratedFilePreview'), '/app/generated-files/:fileId')
export const Deployments = page(() => import('../pages/Deployments'), '/app/deployments')
export const GitOps = page(() => import('../pages/GitOps'), '/app/gitops')
export const Kubernetes = page(() => import('../pages/Kubernetes'), '/app/kubernetes')
export const Monitoring = page(() => import('../pages/Monitoring'), '/app/monitoring', '/admin/monitoring')
export const Logs = page(() => import('../pages/Logs'), '/app/logs')
export const ExternalProjectLogs = page(() => import('../pages/ExternalProjectLogs'), '/app/logs/external/:projectId')
export const Incidents = page(() => import('../pages/Incidents'), '/app/incidents')
export const HealingActions = page(() => import('../pages/HealingActions'), '/app/healing-actions', '/admin/healing-actions')
export const OpsMindPage = page(() => import('../features/chatbot/ChatbotPage'), '/app/opsmind')
export const Security = page(() => import('../pages/Security'), '/app/security')
export const Infrastructure = page(() => import('../pages/Infrastructure'), '/app/infrastructure')
export const Settings = page(() => import('../pages/Settings'), '/app/settings')
export const UploadProject = page(() => import('../pages/UploadProject'), '/app/upload-project')
export const ProjectAnalysis = page(() => import('../pages/ProjectAnalysis'), '/app/project-analysis', '/app/projects/:projectId/analysis')
export const ConnectGitHub = page(() => import('../pages/ConnectGitHub'), '/app/connect-github')

/** Fetch the code of the page at this address ahead of time. */
export async function preloadPage(address) {
  const [pathname] = address.split('?')
  try {
    await pages.find(({ paths }) => paths.some((path) => matchPath(path, pathname)))?.load()
  } catch {
    // Opening the page tries again and reports the problem.
  }
}

/** Start with a page as soon as the pointer or the keyboard focus reaches a link to it. */
export function preloadLinkedPages() {
  function onIntent(event) {
    const link = event.target.closest?.('a[href]')
    if (link?.origin === window.location.origin && !navigator.connection?.saveData) void preloadPage(link.pathname)
  }
  document.addEventListener('pointerover', onIntent)
  document.addEventListener('focusin', onIntent)
  return () => {
    document.removeEventListener('pointerover', onIntent)
    document.removeEventListener('focusin', onIntent)
  }
}
