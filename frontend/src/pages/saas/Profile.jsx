import { LogOut } from 'lucide-react'
import { Link } from 'react-router-dom'
import { Button } from '../../components/ui/Button'
import { absoluteTime } from '../../utils/format'
import { initials } from '../../utils/people'

export default function Profile({ user, onLogout }) {
  const admin = user.role === 'ADMIN'
  const createdAt = absoluteTime(user.created_at)
  const details = [
    ['Full name', user.name],
    ['Email address', user.email],
    ['Role', admin ? 'Platform admin' : 'User'],
    ...(createdAt ? [['Account created', createdAt]] : []),
  ]

  return (
    <div className="mx-auto grid max-w-4xl gap-6">
      <header className="page-intro mb-0 items-center">
        <div className="flex min-w-0 items-center gap-4">
          <span className="workspace-avatar is-large" aria-hidden="true">{initials(user)}</span>
          <div className="min-w-0">
            <h1 className="page-title wrap-anywhere">{user.name}</h1>
            <p className="mt-1 wrap-anywhere text-sm text-slate-400">{user.email}</p>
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
              <dd className="font-medium wrap-anywhere text-white">{value}</dd>
            </div>
          ))}
        </dl>
      </section>

      <p className="text-sm text-slate-400">
        {admin
          ? <><Link className="text-link" to="/forgot-password">Reset your password</Link> with a code that is sent to your email address.</>
          : <>Change your name or password in <Link className="text-link" to="/app/settings">Settings</Link>.</>}
      </p>
    </div>
  )
}
