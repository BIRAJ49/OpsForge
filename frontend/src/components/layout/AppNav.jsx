import { Layers3 } from 'lucide-react'
import { Link, NavLink, useLocation } from 'react-router-dom'
import { ButtonLink } from '../ui/Button'
import { navigationPath } from '../../config/navigation'

export function Brand({ className = '' }) {
  return (
    <Link to="/" className={`brand ${className}`} aria-label="OpsForge home">
      <span className="brand-mark"><Layers3 size={20} strokeWidth={2.3} aria-hidden="true" /></span>
      <span>OpsForge<span className="brand-period">.</span></span>
    </Link>
  )
}

export function AppNav({ user, onLogout }) {
  const pathname = navigationPath(useLocation().pathname)
  const dashboard = user?.role === 'ADMIN' ? '/admin/dashboard' : '/dashboard'

  return (
    <header className="public-nav">
      <div className="public-nav-inner">
        <Brand />
        <nav className="public-nav-links" aria-label="Main navigation">
          {pathname === '/' ? <a href="#capabilities">Platform</a> : <NavLink to="/">Home</NavLink>}
          {pathname === '/' && <a href="#workflow">Workflow</a>}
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
              <Link className="public-nav-login" to="/login">Log in</Link>
              <ButtonLink to="/signup" size="sm">Get started</ButtonLink>
            </>
          )}
        </div>
      </div>
    </header>
  )
}
