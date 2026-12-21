import { Layers3 } from 'lucide-react'
import { Link, NavLink, useLocation } from 'react-router-dom'
import { ButtonLink } from '../ui/Button'
import { navigationPath } from '../../config/navigation'

export function BrandMark({ className = 'brand-mark' }) {
  return (
    <svg className={className} viewBox="0 0 32 32" aria-hidden="true" focusable="false">
      <rect x=".5" y=".5" width="31" height="31" rx="7" fill="#03203d" stroke="#03203d" />
      <rect x="8" y="8.5" width="16" height="3.5" rx="1" fill="#eef3f8" />
      <rect x="8" y="14.25" width="11" height="3.5" rx="1" fill="#9cc6e4" />
      <rect x="8" y="20" width="6" height="3.5" rx="1" fill="#eef3f8" />
      <rect x="16.5" y="20" width="3.5" height="3.5" rx=".75" fill="#ff5a5e" />
    </svg>
  )
}

export function Brand({ className = '', landing = false }) {
  return (
    <Link to="/" className={`brand ${className}`} aria-label="OpsForge home">
      {landing ? <span className="brand-mark"><Layers3 size={20} strokeWidth={2.3} aria-hidden="true" /></span> : <BrandMark />}
      <span>OpsForge<span className="brand-period">.</span></span>
    </Link>
  )
}

export function AppNav({ user, onLogout }) {
  const pathname = navigationPath(useLocation().pathname)
  const dashboard = user?.role === 'ADMIN' ? '/admin/dashboard' : '/dashboard'
  const onLanding = pathname === '/'
  const onAuth = ['/login', '/signup', '/forgot-password', '/reset-password'].includes(pathname)

  return (
    <header className={(onLanding || onAuth) ? "public-nav" : "public-nav surface-navy"}>
      <div className="public-nav-inner">
        <Brand landing={onLanding || onAuth} />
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
              <Link className="public-nav-login" to="/login">Log in</Link>
              <ButtonLink to="/signup" size="sm">Get started</ButtonLink>
            </>
          )}
        </div>
      </div>
    </header>
  )
}
