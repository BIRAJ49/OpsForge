import { Layers3 } from 'lucide-react'
import { Link, NavLink, useLocation } from 'react-router-dom'
import { ButtonLink } from '../ui/Button'
import { navigationPath, needsAccount } from '../../config/navigation'

export function Brand() {
  return (
    <Link to="/" className="brand" aria-label="OpsForge home">
      <span className="brand-mark"><Layers3 size={20} strokeWidth={2.3} aria-hidden="true" /></span>
      <span>OpsForge<span className="brand-period">.</span></span>
    </Link>
  )
}

export function AppNav({ user, onLogout }) {
  const { pathname: address, search, state } = useLocation()
  const pathname = navigationPath(address)
  // After logging in, people go on with the page they were on, or the one they had asked for before.
  const from = needsAccount(pathname) || pathname === '/generate' ? address + search : state?.from
  const dashboard = user?.role === 'ADMIN' ? '/admin/dashboard' : '/dashboard'
  const onLanding = pathname === '/'

  return (
    <header className="public-nav">
      <div className="public-nav-inner">
        <Brand />
        <nav className="public-nav-links" aria-label="Main navigation">
          {onLanding ? <a href="#capabilities">Platform</a> : <NavLink to="/" end>Home</NavLink>}
          {onLanding && <a href="#workflow">Workflow</a>}
          {!user && <NavLink to="/generate">Generator</NavLink>}
        </nav>
        <div className="public-nav-actions">
          {user ? (
            <>
              <button type="button" className="public-nav-login" onClick={onLogout}>Log out</button>
              <ButtonLink to={dashboard} size="sm">Dashboard</ButtonLink>
            </>
          ) : (
            <>
              <Link className="public-nav-login" to="/login" state={{ from }}>Log in</Link>
              <ButtonLink to="/signup" state={{ from }} size="sm">Get started</ButtonLink>
            </>
          )}
        </div>
      </div>
    </header>
  )
}
