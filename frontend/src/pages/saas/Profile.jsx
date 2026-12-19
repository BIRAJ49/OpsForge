import { LogOut } from 'lucide-react'
import { Link } from 'react-router-dom'
import { Button } from '../../components/ui/Button'
import { absoluteTime } from '../../utils/format'

export default function Profile({ user, onLogout }) {
  const admin = user.role === 'ADMIN'
  const createdAt = absoluteTime(user.created_at) || 'Shown after your account syncs with the server'
  const initials = (user.name || user.email || 'U')
    .split(/\s+/)
    .map((part) => part[0])
    .join('')
    .slice(0, 2)
    .toUpperCase()
  const details = [
    ['Full name', user.name],
    ['Email address', user.email],
    ['Role', admin ? 'Platform admin' : 'User'],
    ...(admin ? [] : [['Workspace', 'Projects, delivery and operations']]),
    ['Account created', createdAt],
  ]

  return (
    <div className="mx-auto grid max-w-4xl gap-6">
      <header className="page-intro mb-0 items-center">
        <div className="flex min-w-0 items-center gap-4">
          <span className="grid h-14 w-14 shrink-0 place-items-center rounded-full bg-cyan-900 text-lg font-bold text-cyan-200" aria-hidden="true">
            {initials}
          </span>
          <div className="min-w-0">
            <h1 className="page-title">{user.name}</h1>
            <p className="mt-1 break-all text-sm text-slate-400">{user.email}</p>
          </div>
        </div>
        <Button variant="secondary" icon={LogOut} onClick={onLogout}>Log out</Button>
      </header>

      <section className="ruled-panel" aria-labelledby="account-details-title">
        <div className="border-b border-slate-800 px-5 py-4">
          <h2 id="account-details-title" className="page-section-title">Account details</h2>
        </div>
        <dl className="divide-y divide-slate-800">
          {details.map(([label, value]) => (
            <div key={label} className="grid gap-1 px-5 py-3.5 sm:grid-cols-[13rem_minmax(0,1fr)] sm:items-baseline sm:gap-4">
              <dt className="text-sm text-slate-400">{label}</dt>
              <dd className="font-medium break-words text-white">{value}</dd>
            </div>
          ))}
        </dl>
      </section>

      {!admin && (
        <p className="text-sm text-slate-400">
          Need repository access for pushes? <Link className="font-semibold text-cyan-300 underline decoration-cyan-300/40 underline-offset-4 hover:decoration-cyan-300" to="/app/connect-github">Connect GitHub</Link>.
        </p>
      )}
    </div>
  )
}
