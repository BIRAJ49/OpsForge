import { useEffect, useRef, useState } from 'react'
import { ChevronDown, ChevronRight, CircleUserRound, GitFork, LogOut, Menu, PanelLeftClose, PanelLeftOpen, Plus, UploadCloud, X } from 'lucide-react'
import { Link, useLocation } from 'react-router-dom'
import { adminNavItems, canAccess, isInSection, navigationPath, userNavGroups } from '../../config/navigation'
import { initials } from '../../utils/people'
import { Button, ButtonLink } from '../ui/Button'
import { closeOutside } from '../ui/closeOutside'
import { Brand } from './AppNav'
import { WorkspaceCommandMenu } from './WorkspaceCommandMenu'

const adminGroups = [['Platform', adminNavItems]]

function NavGroups({ admin, role, onNavigate }) {
  const pathname = navigationPath(useLocation().pathname)
  const nav = useRef(null)

  // On a low screen the list scrolls. The open page must not hide below its edge.
  useEffect(() => {
    nav.current.querySelector('[aria-current="page"]')?.scrollIntoView({ block: 'nearest' })
  }, [pathname])

  const groups = (admin ? adminGroups : userNavGroups)
    .map(([label, items]) => [label, items.filter(({ minRole }) => canAccess(role, minRole))])
    .filter(([, items]) => items.length)
  return (
    <nav ref={nav} className="workspace-navigation choice-group custom-scrollbar" aria-label={admin ? 'Admin navigation' : 'Workspace navigation'}>
      {groups.map(([label, items]) => (
        <div className="workspace-nav-group" key={label}>
          <p>{label}</p>
          {items.map(({ name, path, icon: Icon }) => {
            const active = isInSection(pathname, path)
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

function SidebarContent({ admin, user, onNavigate }) {
  const pathname = navigationPath(useLocation().pathname)
  const viewingProfile = pathname === '/profile'
  const profileLink = (
    <Link
      to="/profile"
      onClick={onNavigate}
      className={`workspace-account${viewingProfile ? ' is-current' : ''}`}
      aria-current={viewingProfile ? 'page' : undefined}
    >
      <span className="workspace-avatar" aria-hidden="true">{initials(user)}</span>
      <span><strong>{user.name || 'My account'}</strong><small>Account profile</small></span>
      <ChevronRight size={16} aria-hidden="true" />
    </Link>
  )

  return (
    <>
      <div className="workspace-brand"><Brand /></div>
      {admin && (
        <div className="workspace-context">
          <strong>Admin console</strong>
          <small>Platform management</small>
        </div>
      )}
      <NavGroups admin={admin} role={user.role} onNavigate={onNavigate} />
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
  '/app/connect-github': 'GitHub connection',
  '/app/upload-project': 'Upload repository',
}

/* These pages have the button themselves, or are where it leads. */
const pagesWithOwnStart = new Set(['/dashboard', '/app/projects', '/generate'])

function getWorkspacePage(admin, pathname) {
  if (pathname.startsWith('/result/')) return 'Project result'
  const items = admin ? adminNavItems : userNavGroups.flatMap(([, group]) => group)
  const entry = items.find(({ path }) => isInSection(pathname, path))
  return entry?.name || standalonePages[pathname] || 'Overview'
}

/* The account menu also closes on Escape, on a click beside it and when the focus moves on. */
function useMenuDismissal(menu) {
  useEffect(() => {
    function onOutside(event) {
      if (menu.current?.open && !menu.current.contains(event.target)) menu.current.open = false
    }
    function onEscape(event) {
      if (event.key !== 'Escape' || !menu.current?.open) return
      menu.current.open = false
      menu.current.querySelector('summary').focus()
    }
    document.addEventListener('pointerdown', onOutside)
    document.addEventListener('focusin', onOutside)
    document.addEventListener('keydown', onEscape)
    return () => {
      document.removeEventListener('pointerdown', onOutside)
      document.removeEventListener('focusin', onOutside)
      document.removeEventListener('keydown', onEscape)
    }
  }, [menu])
}

export function WorkspaceLayout({ user, onLogout, children }) {
  const admin = user.role === 'ADMIN'
  const pathname = navigationPath(useLocation().pathname)
  const drawer = useRef(null)
  const [compact, setCompact] = useState(false)
  const account = useRef(null)
  const commandItems = getCommandItems(user.role)
  const page = getWorkspacePage(admin, pathname)
  useMenuDismissal(account)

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
        <SidebarContent admin={admin} user={user} />
      </aside>
      <dialog className="workspace-drawer" ref={drawer} aria-label="Workspace menu" {...closeOutside()}>
        <div className="workspace-drawer-content">
          <Button size="icon" className="workspace-drawer-close" variant="ghost" type="button" onClick={() => drawer.current?.close()} aria-label="Close navigation" icon={X} />
          <SidebarContent admin={admin} user={user} onNavigate={() => drawer.current?.close()} />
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
            {!admin && !pagesWithOwnStart.has(pathname) && <ButtonLink to="/generate" size="sm" icon={Plus} className="workspace-new-project">New project</ButtonLink>}
            <details ref={account} className="workspace-account-menu">
              <summary><span className="workspace-avatar" aria-hidden="true">{initials(user)}</span><ChevronDown size={14} aria-hidden="true" /><span className="sr-only">Account menu</span></summary>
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
