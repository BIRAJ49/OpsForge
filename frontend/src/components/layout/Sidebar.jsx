import { useEffect, useRef, useState } from 'react'
import { ChevronDown, ChevronRight, CircleUserRound, GitFork, LogOut, Menu, PanelLeftClose, PanelLeftOpen, Plus, UploadCloud, X } from 'lucide-react'
import { Link, useLocation } from 'react-router-dom'
import { motion } from 'framer-motion'
import { adminNavItems, canAccess, navigationPath, userNavGroups } from '../../config/navigation'
import { Button, ButtonLink } from '../ui/Button'
import { Brand } from './AppNav'
import { WorkspaceCommandMenu } from './WorkspaceCommandMenu'

const adminGroups = [['Platform', adminNavItems]]

function NavGroups({ admin, role, onNavigate, indicator }) {
  const pathname = navigationPath(useLocation().pathname)
  const groups = (admin ? adminGroups : userNavGroups)
    .map(([label, items]) => [label, items.filter(({ minRole }) => canAccess(role, minRole))])
    .filter(([, items]) => items.length)
  return (
    <nav className="workspace-navigation custom-scrollbar" aria-label={admin ? 'Admin navigation' : 'Workspace navigation'}>
      {groups.map(([label, items]) => (
        <div className="workspace-nav-group" key={label}>
          <p>{label}</p>
          {items.map(({ name, path, icon: Icon }) => {
            const active = pathname === path || pathname.startsWith(`${path}/`) ||
              (path === '/app/projects' && pathname.startsWith('/result/'))
            return (
              <Link
                key={path}
                to={path}
                aria-label={name}
                title={name}
                onClick={onNavigate}
                className={`workspace-nav-link${active ? ' is-current' : ''}`}
                aria-current={active ? 'page' : undefined}
              >
                {active && <motion.span className="workspace-nav-indicator" layoutId={indicator} transition={{ duration: 0.18, ease: [0.22, 0.8, 0.3, 1] }} />}
                <Icon size={17} strokeWidth={1.9} aria-hidden="true" />
                <span>{name}</span>
              </Link>
            )
          })}
        </div>
      ))}
    </nav>
  )
}

function SidebarContent({ admin, user, onNavigate, indicator }) {
  const pathname = navigationPath(useLocation().pathname)
  const viewingProfile = pathname === '/profile'
  const profileLink = (
    <Link
      to="/profile"
      onClick={onNavigate}
      className={`workspace-account${viewingProfile ? ' is-current' : ''}`}
      aria-current={viewingProfile ? 'page' : undefined}
    >
      <span className="workspace-avatar" aria-hidden="true">{(user.name || user.email || 'O').slice(0, 1).toUpperCase()}</span>
      <span><strong>{user.name || 'My account'}</strong><small>Account profile</small></span>
      <ChevronRight size={16} aria-hidden="true" />
    </Link>
  )

  return (
    <>
      <div className="workspace-brand"><Brand landing /></div>
      {admin && (
        <div className="workspace-context">
          <strong>Admin console</strong>
          <small>Platform management</small>
        </div>
      )}
      <NavGroups admin={admin} role={user.role} onNavigate={onNavigate} indicator={indicator} />
      <div className="workspace-sidebar-footer">{profileLink}</div>
    </>
  )
}

function getCommandItems(role) {
  const admin = role === 'ADMIN'
  const entries = admin
    ? adminNavItems.map((item) => ({ ...item, group: 'Platform' }))
    : userNavGroups.flatMap(([group, items]) => items.map((item) => ({ ...item, group })))
  if (!admin) entries.push({ name: 'Upload repository', path: '/app/upload-project', icon: UploadCloud, group: 'Workspace' })
  entries.push(
    { name: 'Connect GitHub', path: '/app/connect-github', icon: GitFork, group: 'Account' },
    { name: 'Profile', path: '/profile', icon: CircleUserRound, group: 'Account' },
  )
  return entries.filter(({ minRole }) => canAccess(role, minRole))
}

const standalonePages = {
  '/profile': 'Profile',
  '/app/connect-github': 'Connect GitHub',
  '/app/upload-project': 'Upload project',
}

function getWorkspacePage(admin, pathname) {
  const items = admin ? adminNavItems : userNavGroups.flatMap(([, group]) => group)
  const direct = items.find(({ path }) => pathname === path || pathname.startsWith(`${path}/`))
  if (direct) return direct.name
  if (pathname.startsWith('/result/')) return 'Project result'
  return standalonePages[pathname] || 'Overview'
}

export function WorkspaceLayout({ user, onLogout, children }) {
  const admin = user.role === 'ADMIN'
  const pathname = navigationPath(useLocation().pathname)
  const drawer = useRef(null)
  const [compact, setCompact] = useState(false)
  const account = useRef(null)
  const commandItems = getCommandItems(user.role)
  const page = getWorkspacePage(admin, pathname)

  useEffect(() => {
    drawer.current?.close()
    if (account.current) account.current.open = false
  }, [pathname])

  useEffect(() => {
    const desktop = window.matchMedia('(min-width: 64rem)')
    const closeDrawerOnDesktop = () => {
      if (desktop.matches) drawer.current?.close()
    }
    desktop.addEventListener('change', closeDrawerOnDesktop)
    return () => desktop.removeEventListener('change', closeDrawerOnDesktop)
  }, [])

  return (
    <div className={`workspace-shell ${admin ? 'workspace-admin' : 'workspace-user'}${compact ? ' is-compact' : ''}`}>
      <aside className="workspace-sidebar">
        <SidebarContent admin={admin} user={user} indicator="desktop-nav" />
      </aside>
      <dialog className="workspace-drawer" ref={drawer} aria-label="Workspace menu">
        <div className="workspace-drawer-content">
          <Button size="icon" className="workspace-drawer-close" variant="ghost" type="button" onClick={() => drawer.current?.close()} aria-label="Close navigation" icon={X} />
          <SidebarContent admin={admin} user={user} indicator="mobile-nav" onNavigate={() => drawer.current?.close()} />
        </div>
      </dialog>
      <div className="workspace-main">
        <header className="workspace-topbar">
          <Button size="icon" variant="ghost" className="workspace-menu-trigger" type="button" onClick={() => drawer.current?.showModal()} aria-label="Open navigation" icon={Menu} />
          <button type="button" className="workspace-collapse" aria-label={compact ? "Expand sidebar" : "Collapse sidebar"} aria-expanded={!compact} onClick={() => setCompact(!compact)}>{compact ? <PanelLeftOpen size={19} aria-hidden="true" /> : <PanelLeftClose size={19} aria-hidden="true" />}</button>
          <nav className="workspace-breadcrumb" aria-label="Breadcrumb">
            <Link to={admin ? '/admin/dashboard' : '/dashboard'}>{admin ? 'Admin console' : 'Workspace'}</Link>
            <ChevronRight size={14} aria-hidden="true" />
            <span aria-current="page">{page}</span>
          </nav>
          <div className="workspace-topbar-actions">
            <WorkspaceCommandMenu items={commandItems} />
            {!admin && pathname !== '/dashboard' && <ButtonLink to="/generate" size="sm" icon={Plus} className="workspace-new-project">New project</ButtonLink>}
            <details ref={account} className="workspace-account-menu">
              <summary aria-label="Account menu"><span className="workspace-avatar" aria-hidden="true">{(user.name || user.email || 'O').slice(0, 1).toUpperCase()}</span><ChevronDown size={14} aria-hidden="true" /></summary>
              <div>
                <Link to="/profile" onClick={() => { account.current.open = false }}><CircleUserRound size={17} aria-hidden="true" /> Profile</Link>
                <Link to="/app/connect-github" onClick={() => { account.current.open = false }}><GitFork size={17} aria-hidden="true" /> Connect GitHub</Link>
                <button type="button" onClick={onLogout}><LogOut size={17} aria-hidden="true" /> Log out</button>
              </div>
            </details>
          </div>
        </header>
        <main className="workspace-content" id="main-content" tabIndex={-1}>{children}</main>
      </div>
    </div>
  )
}
