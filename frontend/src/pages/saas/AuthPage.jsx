import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api, apiErrorMessage, unwrap } from '../../services/api'
import { Button } from '../../components/ui/Button'
import { Card, CardContent } from '../../components/ui/Card'

export default function AuthPage({ mode = 'login', onAuthenticated }) {
  const navigate = useNavigate()
  const [view, setView] = useState(mode)
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  const [pendingEmail, setPendingEmail] = useState('')
  const [resetCode, setResetCode] = useState('')
  const [resetCodeVerified, setResetCodeVerified] = useState(false)
  const [verificationCooldown, setVerificationCooldown] = useState(0)
  const [resendLoading, setResendLoading] = useState(false)
  const [loading, setLoading] = useState(false)

  useEffect(() => {
    if (!verificationCooldown) return undefined
    const timer = window.setInterval(() => {
      setVerificationCooldown((seconds) => Math.max(0, seconds - 1))
    }, 1000)
    return () => window.clearInterval(timer)
  }, [verificationCooldown])

  function showVerification(email, nextMessage, cooldownSeconds = 0) {
    setPendingEmail(email)
    setView('verify')
    setMessage(nextMessage)
    setVerificationCooldown(cooldownSeconds)
  }

  function switchView(nextView) {
    setError('')
    setMessage('')
    setResetCode('')
    setResetCodeVerified(false)
    if (nextView !== 'verify') setVerificationCooldown(0)
    setView(nextView)
  }

  async function submit(event) {
    event.preventDefault()
    setLoading(true)
    setError('')
    const form = new FormData(event.currentTarget)
    try {
      if (view === 'signup') {
        const password = form.get('password')
        if (password !== form.get('confirm_password')) {
          setError('Passwords do not match')
          return
        }
        const email = form.get('email')
        await api.post('/auth/register', { name: form.get('name'), email, password })
        showVerification(email, 'We sent a 6-digit code to your email. Enter it below to finish.', 30)
      } else if (view === 'verify') {
        await api.post('/auth/verify-email', { email: form.get('email'), code: form.get('code') })
        setVerificationCooldown(0)
        switchView('login')
        setMessage('Email verified. You can log in now.')
      } else if (view === 'forgot') {
        await api.post('/auth/forgot-password', { email: form.get('email') })
        setPendingEmail(form.get('email'))
        setResetCode('')
        setResetCodeVerified(false)
        setView('reset')
        setMessage('Reset code sent to your email.')
      } else if (view === 'reset') {
        if (!resetCodeVerified) {
          await api.post('/auth/verify-reset-code', { email: form.get('email'), code: form.get('code') })
          setPendingEmail(form.get('email'))
          setResetCode(form.get('code'))
          setResetCodeVerified(true)
          setMessage('Code verified. Enter your new password.')
          return
        }
        const password = form.get('password')
        if (password !== form.get('confirm_password')) {
          setError('Passwords do not match')
          return
        }
        await api.post('/auth/reset-password', { email: pendingEmail, code: resetCode, new_password: password })
        setResetCode('')
        setResetCodeVerified(false)
        setView('login')
        setMessage('Password updated. Log in with your new password.')
      } else {
        const email = form.get('email')
        const data = unwrap(await api.post('/auth/login', { email, password: form.get('password') }))
        localStorage.setItem('opsforge_access_token', data.access_token)
        localStorage.setItem('opsforge_refresh_token', data.refresh_token)
        localStorage.setItem('opsforge_user', JSON.stringify(data.user))
        onAuthenticated(data.user)
        void navigate(data.user.role === 'ADMIN' ? '/admin/dashboard' : '/dashboard')
      }
    } catch (err) {
      const nextError = apiErrorMessage(err)
      if (view === 'login' && nextError === 'Email verification required') {
        showVerification(new FormData(event.currentTarget).get('email'), 'Email verification is required. Enter your code or request a new one.')
      } else {
        setError(nextError)
      }
    } finally {
      setLoading(false)
    }
  }

  async function resendVerificationCode() {
    const email = pendingEmail.trim()
    if (!email) {
      setError('Enter your email before requesting a new code.')
      return
    }
    setResendLoading(true)
    setError('')
    try {
      await api.post('/auth/resend-verification-code', { email })
      setMessage('New verification code sent. Check your email.')
      setVerificationCooldown(30)
    } catch (err) {
      setError(apiErrorMessage(err, 'Could not resend verification code'))
    } finally {
      setResendLoading(false)
    }
  }

  const titles = {
    login: ['Log in to OpsForge', 'Pick up your projects, deployments and incidents where you left them.'],
    signup: ['Create your account', 'Save generated projects, connect GitHub and follow your deployments.'],
    verify: ['Verify your email', 'Enter the 6-digit code from your email. In local development the code is printed in the backend logs.'],
    forgot: ['Reset your password', 'We will email a 6-digit code to the address on your account.'],
    reset: resetCodeVerified ? ['Choose a new password', 'Use at least 8 characters.'] : ['Enter your reset code', 'Enter the 6-digit code from your email.'],
  }
  const [title, subtitle] = titles[view]
  const submitLabel = { login: 'Log in', signup: 'Create account', verify: 'Verify email', forgot: 'Send reset code', reset: resetCodeVerified ? 'Update password' : 'Verify code' }[view]
  const helperActions = {
    login: [],
    signup: [],
    verify: [['Back to log in', 'login']],
    forgot: [
      ['Back to log in', 'login'],
      ['Create an account', 'signup'],
    ],
    reset: [['Back to log in', 'login']],
  }[view]
  const linkButton = 'inline-flex min-h-6 items-center font-semibold text-cyan-300 underline decoration-cyan-300/40 underline-offset-4 transition hover:decoration-cyan-300 disabled:cursor-not-allowed disabled:text-slate-500 disabled:no-underline'

  return (
    <div className="auth-layout">
      <aside className="auth-story" aria-label="What you can do with an account">
        <div>
          <p className="auth-story-title">From code to <em>Kubernetes.</em></p>
          <p className="auth-story-lede">Keep your generated files, repositories and deployments in one DevOps workspace.</p>
        </div>
        <ol className="auth-story-steps">
          <li><p>Upload or import a repository<span>OpsForge detects the stack and what is missing.</span></p></li>
          <li><p>Review the generated files<span>Dockerfile, CI workflow, manifests, Helm and Argo CD.</span></p></li>
          <li><p>Push and follow the rollout<span>Argo CD syncs from Git; you watch it land.</span></p></li>
        </ol>
      </aside>
      <Card className="auth-form rounded-none border-0 shadow-none">
        <CardContent className="auth-form-content">
          <header className="mb-6">
            <h1 className="page-title">{title}</h1>
            <p className="page-description">{subtitle}</p>
          </header>
          {message ? <p role="status" className="mb-4 rounded-md border border-emerald-400/35 bg-emerald-400/8 p-3 text-sm text-emerald-200">{message}</p> : null}
          {error ? <p role="alert" className="mb-4 rounded-md border border-rose-400/40 bg-rose-400/8 p-3 text-sm text-rose-200">{error}</p> : null}
          <form className="grid gap-4" onSubmit={submit}>
            {view === 'signup' ? (
              <label className="grid gap-1.5">
                <span className="forge-label">Full name</span>
                <input name="name" autoComplete="name" required className="forge-field h-11" />
              </label>
            ) : null}
            <label className="grid gap-1.5">
              <span className="forge-label">Email</span>
              <input
                key={view}
                name="email"
                type="email"
                autoComplete="email"
                spellCheck={false}
                required
                value={['verify'].includes(view) ? pendingEmail : undefined}
                defaultValue={view === 'verify' ? undefined : pendingEmail}
                onChange={view === 'verify' ? (event) => setPendingEmail(event.target.value) : undefined}
                readOnly={view === 'reset' && resetCodeVerified}
                className="forge-field h-11 read-only:cursor-not-allowed read-only:bg-slate-950"
              />
            </label>
            {view === 'verify' || (view === 'reset' && !resetCodeVerified) ? (
              <label className="grid gap-1.5">
                <span className="forge-label">6-digit code</span>
                <input name="code" inputMode="numeric" autoComplete="one-time-code" required minLength={6} maxLength={6} className="forge-field h-11 font-mono tracking-[0.3em]" />
              </label>
            ) : null}
            {['login', 'signup'].includes(view) || (view === 'reset' && resetCodeVerified) ? (
              <div className="grid gap-1.5">
                <label className="grid gap-1.5">
                  <span className="forge-label">{view === 'reset' ? 'New password' : 'Password'}</span>
                  <input name="password" type="password" autoComplete={view === 'login' ? 'current-password' : 'new-password'} required minLength={8} className="forge-field h-11" />
                  {view !== 'login' && <span className="text-xs text-slate-400">At least 8 characters.</span>}
                </label>
                {view === 'login' && (
                  <button type="button" onClick={() => switchView('forgot')} className="auth-login-link auth-login-link--recovery justify-self-end text-sm">Forgot your password?</button>
                )}
              </div>
            ) : null}
            {view === 'signup' || (view === 'reset' && resetCodeVerified) ? (
              <label className="grid gap-1.5">
                <span className="forge-label">Confirm password</span>
                <input name="confirm_password" type="password" autoComplete="new-password" required minLength={8} className="forge-field h-11" />
              </label>
            ) : null}
            <Button size="lg" className="mt-1 w-full" loading={loading} disabled={loading}>
              {loading ? 'Please wait…' : submitLabel}
            </Button>
          </form>
          {view === 'login' ? (
            <div className="auth-login-actions" aria-label="Account options">
              <div className="auth-login-register">
                <span>New to OpsForge?</span>
                <button type="button" onClick={() => switchView('signup')} className="auth-login-link auth-login-link--register">Create an account</button>
              </div>
            </div>
          ) : (
            <div className="mt-6 grid gap-3 border-t border-slate-800 pt-5 text-sm text-slate-400">
              {view === 'verify' ? (
                <p>
                  Didn&apos;t receive the code?{' '}
                  <button type="button" onClick={resendVerificationCode} disabled={resendLoading || loading || verificationCooldown > 0} className={linkButton}>
                    {resendLoading ? 'Sending…' : verificationCooldown > 0 ? `Resend code in ${verificationCooldown}s` : 'Resend code'}
                  </button>
                </p>
              ) : null}
              {view === 'signup' ? (
                <p>
                  Already have an account?{' '}
                  <button type="button" onClick={() => switchView('login')} className={linkButton}>Log in</button>
                </p>
              ) : null}
              {helperActions.length > 0 && (
                <div className="flex flex-wrap items-center gap-x-5 gap-y-2">
                  {helperActions.map(([label, nextView]) => (
                    <button key={nextView} type="button" onClick={() => switchView(nextView)} className={linkButton}>
                      {label}
                    </button>
                  ))}
                </div>
              )}
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  )
}
