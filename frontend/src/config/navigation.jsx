import {
  Activity,
  BrainCircuit,
  Boxes,
  ChartColumn,
  ClipboardList,
  CloudCog,
  FilePlus2,
  FolderSearch,
  Gauge,
  GitBranch,
  LayoutDashboard,
  ListTree,
  Lock,
  Rocket,
  Settings,
  ShieldAlert,
  TerminalSquare,
  Users,
  Wrench,
} from 'lucide-react'

export function navigationPath(pathname) {
  let end = pathname.length
  while (end > 0 && pathname[end - 1] === '/') end -= 1
  return pathname.slice(0, end).toLowerCase() || '/'
}

/** Whether the page at `pathname` only opens with an account. */
export function needsAccount(pathname) {
  return ['/dashboard', '/profile'].includes(pathname) || /^\/(app|admin)(\/|$)/.test(pathname)
}

/* Pages that belong to a menu entry with another address. */
const belongsTo = [
  [/^\/app\/projects\/[^/]+\/analysis$/, '/app/project-analysis'],
  [/^\/result\//, '/app/projects'],
]

/** Whether the page at `pathname` belongs to the menu entry at `path`. */
export function isInSection(pathname, path) {
  const [, address] = belongsTo.find(([pages]) => pages.test(pathname)) || [null, pathname]
  return address === path || address.startsWith(`${path}/`)
}

export const roleRank = {
  USER: 1,
  ADMIN: 2,
}

export const canAccess = (role, minRole = 'USER') => (roleRank[role] || 0) >= roleRank[minRole]

/** The menu entries for this person, without what the server cannot do. An account from an earlier version does not know it yet. */
export function entriesFor(user, items) {
  return items.filter(({ minRole, deploys }) => canAccess(user?.role, minRole) && !(deploys && user?.can_deploy === false))
}

export const userNavGroups = [
  ['Workspace', [
    { name: 'Dashboard', path: '/dashboard', icon: LayoutDashboard, minRole: 'USER' },
    { name: 'Generate', path: '/generate', icon: FilePlus2, minRole: 'USER' },
    { name: 'Overview', path: '/app/overview', icon: Gauge, minRole: 'USER' },
    { name: 'Projects', path: '/app/projects', icon: Boxes, minRole: 'USER' },
    { name: 'Project analysis', path: '/app/project-analysis', icon: FolderSearch, minRole: 'USER' },
    { name: 'Generated files', path: '/app/generated-files', icon: ClipboardList, minRole: 'USER' },
  ]],
  ['Delivery', [
    { name: 'Deployments', path: '/app/deployments', icon: Rocket, minRole: 'USER', deploys: true },
    { name: 'GitOps', path: '/app/gitops', icon: GitBranch, minRole: 'USER', deploys: true },
    { name: 'Kubernetes', path: '/app/kubernetes', icon: CloudCog, minRole: 'USER', deploys: true },
  ]],
  ['Operations', [
    { name: 'Monitoring', path: '/app/monitoring', icon: Activity, minRole: 'USER' },
    { name: 'Logs', path: '/app/logs', icon: TerminalSquare, minRole: 'USER', deploys: true },
    { name: 'Incidents', path: '/app/incidents', icon: ShieldAlert, minRole: 'USER' },
    { name: 'Healing actions', path: '/app/healing-actions', icon: Wrench, minRole: 'USER', deploys: true },
    { name: 'OpsMind', path: '/app/opsmind', icon: BrainCircuit, minRole: 'USER' },
    { name: 'Security', path: '/app/security', icon: Lock, minRole: 'USER' },
  ]],
  ['Platform', [
    { name: 'Infrastructure', path: '/app/infrastructure', icon: ListTree, minRole: 'USER' },
    { name: 'Settings', path: '/app/settings', icon: Settings, minRole: 'USER' },
  ]],
]

export const adminNavItems = [
  { name: 'Platform overview', path: '/admin/dashboard', icon: LayoutDashboard, minRole: 'ADMIN' },
  { name: 'Users', path: '/admin/user-management', icon: Users, minRole: 'ADMIN' },
  { name: 'All projects', path: '/admin/generated-projects', icon: Boxes, minRole: 'ADMIN' },
  { name: 'System usage', path: '/admin/system-usage', icon: ChartColumn, minRole: 'ADMIN' },
  { name: 'Monitoring', path: '/admin/monitoring', icon: Activity, minRole: 'ADMIN' },
  { name: 'Healing actions', path: '/admin/healing-actions', icon: Wrench, minRole: 'ADMIN' },
  { name: 'Audit logs', path: '/admin/audit-logs', icon: ClipboardList, minRole: 'ADMIN' },
]
