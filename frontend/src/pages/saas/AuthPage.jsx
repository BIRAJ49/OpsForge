import { startTransition, useEffect, useState } from 'react'
import { Link, useLocation } from 'react-router-dom'
import { Button } from '../../components/ui/Button'
import { Card, CardContent } from '../../components/ui/Card'
import { Notice } from '../../components/ui/Notice'
import { preloadPage } from '../../config/pages'
import { useNavigateFromHere } from '../../hooks/useNavigateFromHere'
import { api, apiErrorMessage, unwrap } from '../../services/api'
import { saveSession, startPage } from '../../utils/session'

const RESEND_AFTER_SECONDS = 30
const loginProblems = {
  401: 'That email and password do not match. Check both, or reset your password.',
  403: 'This account has been disabled.',
}
const codeProblems = { 400: 'This code is wrong or has expired. Use the one from the newest email.' }

class InputProblem extends Error {}

function chosenPassword({ password, confirm_password: repeated }) {
  if (password !== repeated) throw new InputProblem('Passwords do not match')
  return password
}

function problemText(error, known = {}) {
  if (error instanceof InputProblem) return error.message
  return known[error.response?.status]
    || apiErrorMessage(error, 'OpsForge did not answer. Check your connection and try again.')
}

function TextField({ label, hint, className = '', ...input }) {
  return (
    <label className="grid gap-1.5">
      <span className="forge-label">{label}</span>
      <input required className={`forge-field h-11 ${className}`} {...input} />
      {hint && <span className="text-[.8125rem] text-slate-400">{hint}</span>}
    </label>
  )
}

function CodeField({ autoFocus = true }) {
  const [code, setCode] = useState('')

  // A code copied from an email often has a space in it.
  function change(event) {
    setCode(event.target.value.replaceAll(/\D/g, '').slice(0, 6))
  }

  return (
    <TextField
      label="6-digit code" name="code" inputMode="numeric" autoComplete="one-time-code" autoFocus={autoFocus}
      pattern="[0-9]{6}" title="Six digits" value={code} onChange={change} className="font-mono tracking-[0.3em]"
    />
  )
}

function NewPasswordFields({ label = 'Password', autoFocus = false }) {
  return (
    <>
      <TextField label={label} name="password" type="password" autoComplete="new-password" minLength={8} maxLength={72} autoFocus={autoFocus} hint="At least 8 characters." />
      <TextField label="Confirm password" name="confirm_password" type="password" autoComplete="new-password" minLength={8} maxLength={72} />
    </>
  )
}

/** To another sign-in page, with the typed address and the page to return to. */
function AuthLink({ to, email, className = '', children }) {
  const { state } = useLocation()
  return <Link to={to} state={{ from: state?.from, email }} className={`auth-link ${className}`.trim()}>{children}</Link>
}

/** Another email. The first one may take a moment, so the button waits. */
function Resend({ what = 'code', send, justSent }) {
  const [wait, setWait] = useState(justSent ? RESEND_AFTER_SECONDS : 0)
  const [sending, setSending] = useState(false)
  const [answer, setAnswer] = useState('')

  useEffect(() => {
    if (!wait) return undefined
    const timer = window.setTimeout(() => setWait(wait - 1), 1000)
    return () => window.clearTimeout(timer)
  }, [wait])

  async function resend() {
    setSending(true)
    try {
      await send()
      setAnswer(`A new ${what} is on its way.`)
      setWait(RESEND_AFTER_SECONDS)
    } catch (error) {
      setAnswer(problemText(error))
    } finally {
      setSending(false)
    }
  }

  return (
    <p>
      <output>{answer || 'No email yet? Look in your spam folder.'}</output>{' '}
      <button type="button" className="auth-link tabular" onClick={resend} disabled={sending || wait > 0}>
        {wait > 0 ? `Resend ${what} in ${wait}s` : `Resend ${what}`}
      </button>
    </p>
  )
}

function Heading({ title, intro }) {
  return (
    <header className="mb-6">
      <h1 className="page-title">{title}</h1>
      <p className="page-description wrap-anywhere">{intro}</p>
    </header>
  )
}

/** One step: its heading, its fields and the button that sends them. */
function Step({ title, intro, notice, label, problems, send, links, children }) {
  const [problem, setProblem] = useState('')
  const [sending, setSending] = useState(false)

  async function submit(event) {
    event.preventDefault()
    const entered = Object.fromEntries(new FormData(event.currentTarget))
    setSending(true)
    setProblem('')
    try {
      await send(entered)
    } catch (error) {
      setProblem(problemText(error, problems))
    } finally {
      setSending(false)
    }
  }

  return (
    <>
      <Heading title={title} intro={intro} />
      {notice && !problem && <Notice tone="success" className="mb-4">{notice}</Notice>}
      {problem && <Notice tone="error" className="mb-4">{problem}</Notice>}
      <form className="grid gap-4" onSubmit={submit}>
        {children}
        <Button size="lg" className="mt-1 w-full" loading={sending}>{label}</Button>
      </form>
      <div className="auth-links">{links}</div>
    </>
  )
}

function AuthLayout({ children }) {
  return (
    <div className="auth-layout">
      <aside className="auth-story" aria-label="What you can do with an account">
        <div>
          <p className="auth-story-title">From code to <em>Kubernetes.</em></p>
          <p className="auth-story-lede">Keep your projects, their generated files and your repositories in one DevOps workspace.</p>
        </div>
        <ol className="auth-story-steps">
          <li><p>Upload or import a repository<span>OpsForge detects the stack and what is missing.</span></p></li>
          <li><p>Review the generated files<span>Dockerfile, CI workflow, manifests, Helm and Argo CD.</span></p></li>
          <li><p>Push them to GitHub<span>GitHub builds the images, and your cluster runs them.</span></p></li>
        </ol>
      </aside>
      <Card className="auth-form rounded-none border-0 shadow-none">
        <CardContent className="auth-form-content">{children}</CardContent>
      </Card>
    </div>
  )
}

/** The link in the email opens the last step. Without it, somebody has to ask for one first. */
function firstStep(mode, linkToken, email) {
  if (mode !== 'reset') return mode
  if (linkToken) return 'password'
  return email ? 'sent' : 'forgot'
}

export default function AuthPage({ mode = 'login', onAuthenticated }) {
  const navigate = useNavigateFromHere()
  const { state, hash } = useLocation()
  const [linkToken] = useState(hash.slice(1))
  const [step, setStep] = useState(firstStep(mode, linkToken, state?.email))
  const [account, setAccount] = useState({ email: state?.email || '' })
  const { email } = account

  // Nobody should copy the address with the token in it, or find it in the history.
  useEffect(() => {
    if (linkToken) window.history.replaceState(window.history.state, '', window.location.pathname)
  }, [linkToken])

  async function enter(credentials) {
    const session = unwrap(await api.post('/auth/login', credentials))
    const next = startPage(session.user, state)
    saveSession(session)
    // With its code already here, the next page takes the place of this one in one go.
    await preloadPage(next)
    startTransition(() => {
      onAuthenticated(session.user)
      void navigate(next, { replace: true })
    })
  }

  /** The password was typed a moment ago, so nobody has to type it again. */
  async function enterDirectly(credentials, notice) {
    try {
      await enter(credentials)
    } catch {
      void navigate('/login', { replace: true, state: { ...state, email: credentials.email, notice } })
    }
  }

  async function logIn(entered) {
    setAccount(entered)
    try {
      await enter({ email: entered.email, password: entered.password })
    } catch (error) {
      if (error.response?.data?.error_code !== 'EMAIL_VERIFICATION_REQUIRED') throw error
      setStep('verify')
    }
  }

  async function signUp(entered) {
    setAccount(entered)
    await api.post('/auth/register', { name: entered.name, email: entered.email, password: chosenPassword(entered) })
    setStep('verify')
  }

  /** Somebody else may have entered this address too, so the password goes along with the code. */
  async function verifyEmail({ code }) {
    const { name, password } = account
    await api.post('/auth/verify-email', { email, code, password, name })
    await enterDirectly({ email, password }, 'Email verified. You can log in now.')
  }

  async function requestReset(entered) {
    setAccount(entered)
    await api.post('/auth/forgot-password', { email: entered.email })
    void navigate('/reset-password', { state: { ...state, email: entered.email, notice: undefined } })
  }

  async function savePassword(entered) {
    const password = chosenPassword(entered)
    const { email: owner } = unwrap(await api.post('/auth/reset-password', { token: linkToken, new_password: password }))
    await enterDirectly({ email: owner, password }, 'Password updated. Log in with your new password.')
  }

  const emailField = (
    <TextField
      label="Email" name="email" type="email" autoComplete="username" spellCheck={false}
      autoFocus={step === 'forgot' || (mode !== 'signup' && !state?.email)} value={email}
      onChange={(event) => setAccount({ ...account, email: event.target.value })}
    />
  )

  const steps = {
    login: (
      <Step
        title="Log in to OpsForge" intro="Pick up your projects, deployments and incidents where you left them."
        notice={state?.notice} label="Log in" problems={loginProblems} send={logIn}
        links={<p>New to OpsForge? <AuthLink to="/signup" email={email}>Create an account</AuthLink></p>}
      >
        {emailField}
        <div className="grid gap-1.5">
          <TextField label="Password" name="password" type="password" autoComplete="current-password" minLength={8} autoFocus={Boolean(state?.email)} />
          <AuthLink to="/forgot-password" email={email} className="justify-self-end">Forgot your password?</AuthLink>
        </div>
      </Step>
    ),
    signup: (
      <Step
        title="Create your account" intro="Save generated projects, connect GitHub and follow your deployments."
        label="Create account" send={signUp}
        links={<p>Already have an account? <AuthLink to="/login" email={email}>Log in</AuthLink></p>}
      >
        <TextField label="Full name" name="name" autoComplete="name" minLength={2} maxLength={255} autoFocus defaultValue={account.name} />
        {emailField}
        <NewPasswordFields />
      </Step>
    ),
    verify: (
      <Step
        title="Verify your email" label="Verify email" problems={codeProblems} send={verifyEmail}
        intro={mode === 'signup'
          ? `Enter the 6-digit code we sent to ${email}. It works for 15 minutes.`
          : `${email} is not verified yet. Enter the code from your email, or ask for a new one.`}
        links={(
          <>
            <Resend justSent={mode === 'signup'} send={() => api.post('/auth/resend-verification-code', { email })} />
            <p>Wrong address? <button type="button" className="auth-link" onClick={() => setStep(mode)}>Change it</button></p>
            {mode === 'signup' && <p>Already have an account? <AuthLink to="/login" email={email}>Log in</AuthLink></p>}
          </>
        )}
      >
        <CodeField />
      </Step>
    ),
    forgot: (
      <Step
        title="Reset your password" intro="Enter the email address of your account. We send a link to it."
        label="Send reset link" send={requestReset}
        links={<p>Remembered it? <AuthLink to="/login" email={email}>Log in</AuthLink></p>}
      >
        {emailField}
      </Step>
    ),
    sent: (
      <>
        <Heading title="Check your email" intro={`If ${email} has an account, a link is on its way to it. It works for one hour.`} />
        <div className="auth-links">
          <Resend what="link" justSent send={() => api.post('/auth/forgot-password', { email })} />
          <p>Remembered it? <AuthLink to="/login" email={email}>Log in</AuthLink></p>
        </div>
      </>
    ),
    password: (
      <Step
        title="Choose a new password" intro="It replaces the old one and logs out your other devices." label="Save password" send={savePassword}
        links={(
          <>
            <p>The link does not work any more? <AuthLink to="/forgot-password">Ask for a new one</AuthLink></p>
            <p>Remembered it? <AuthLink to="/login">Log in</AuthLink></p>
          </>
        )}
      >
        <NewPasswordFields label="New password" autoFocus />
      </Step>
    ),
  }

  return <AuthLayout><div key={step} className="page">{steps[step]}</div></AuthLayout>
}
