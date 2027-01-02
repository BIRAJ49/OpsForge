import { Save } from 'lucide-react'
import { useId, useState } from 'react'
import { DeleteAccount } from '../components/account/DeleteAccount'
import { PasswordForm } from '../components/account/PasswordForm'
import { Button, ButtonLink } from '../components/ui/Button'
import { Card, CardContent, CardHeader } from '../components/ui/Card'
import { Field } from '../components/ui/Field'
import { Notice } from '../components/ui/Notice'
import { PanelError, PanelLoading } from '../components/ui/PanelState'
import { Toggle } from '../components/ui/Toggle'
import { useLoad } from '../hooks/useLoad'
import { api, apiErrorMessage, unwrap } from '../services/api'
import { awsRegions, environments } from '../utils/workspacePreferences'

const SETTINGS = '/users/me/settings'
const loadSettings = () => api.get(SETTINGS).then(unwrap)

function AccountForm({ data, onSave }) {
  const id = useId()
  const [busy, setBusy] = useState(false)
  const { profile, preferences, services, email_alerts: emailAlerts } = data

  async function submit(event) {
    event.preventDefault()
    if (busy) return
    const form = new FormData(event.currentTarget)
    setBusy(true)
    await onSave({
      name: form.get('name').trim(),
      preferences: { ...preferences, default_environment: form.get('environment'), default_aws_region: form.get('region') },
      ...(services.email_configured && { email_alerts: form.has('email_alerts') }),
    })
    setBusy(false)
  }

  return (
    <Card>
      <CardHeader title="Account and defaults" />
      <CardContent>
        <form className="grid gap-5" onSubmit={(event) => { void submit(event) }}>
          <div className="grid items-start gap-5 md:grid-cols-2">
            <Field id={`${id}-name`} label="Full name">
              <input id={`${id}-name`} name="name" className="forge-field" autoComplete="name" required maxLength={120} defaultValue={profile.name} />
            </Field>
            <Field id={`${id}-email`} label="Email address" hint="You log in with it, so it cannot be changed here.">
              <input id={`${id}-email`} className="forge-field" readOnly aria-describedby={`${id}-email-hint`} value={profile.email} />
            </Field>
            <Field id={`${id}-environment`} label="Default environment" hint="Preselected when you create a project.">
              <select id={`${id}-environment`} name="environment" className="forge-field" aria-describedby={`${id}-environment-hint`} defaultValue={preferences.default_environment}>
                {environments.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
              </select>
            </Field>
            <Field id={`${id}-region`} label="Default AWS region" hint="Preselected when you connect an AWS role.">
              <select id={`${id}-region`} name="region" className="forge-field" aria-describedby={`${id}-region-hint`} defaultValue={preferences.default_aws_region}>
                {awsRegions.map((region) => <option key={region}>{region}</option>)}
              </select>
            </Field>
          </div>
          {services.email_configured
            ? <Toggle name="email_alerts" label="Email me when an app goes down" hint="For the apps on your Monitoring page. You also get an email when an app stops reporting, and when it works again." checked={emailAlerts} />
            : <p className="text-sm text-slate-400">This server cannot send email, so you get no message when an app goes down.</p>}
          <Button type="submit" className="justify-self-start" icon={Save} loading={busy}>Save changes</Button>
        </form>
      </CardContent>
    </Card>
  )
}

function Connection({ name, text, children }) {
  return (
    <li className="flex flex-wrap items-center justify-between gap-x-6 gap-y-3 px-5 py-4">
      <div className="min-w-0 flex-1 basis-72">
        <h3 className="text-sm font-semibold text-slate-100">{name}</h3>
        <p className="mt-0.5 text-sm text-slate-400">{text}</p>
      </div>
      {children && <div className="flex flex-wrap gap-2">{children}</div>}
    </li>
  )
}

function gitHubText(connected, available) {
  if (connected) return 'Connected. OpsForge can import your repositories and push files to them.'
  return available
    ? 'Not connected. Private repositories and pushing files need it.'
    : 'Accounts cannot be connected on this server. Importing public repositories works without it.'
}

function generatorAi(services) {
  if (!services.generation_ai_enabled) return 'Turned off on this server. Files are written from templates and your description.'
  const receiver = services.generation_ai_external ? 'models of other companies, through OpenRouter' : 'a model that this server runs'
  return `Turned on. Your description, details of your repository, and the logs and settings of failing pods go to ${receiver}. Passwords and keys that OpsForge recognizes are removed first.`
}

function Connections({ data }) {
  const { services, github_connected: connected, github_oauth_available: available } = data
  return (
    <Card>
      <CardHeader title="Connections" description="What your workspace can reach from this server." />
      <ul className="divide-y divide-slate-800">
        <Connection name="GitHub" text={gitHubText(connected, available)}>
          {(connected || available) && <ButtonLink size="sm" variant={connected ? 'secondary' : 'primary'} to="/app/connect-github" state={{ from: '/app/settings' }}>{connected ? 'Manage' : 'Connect GitHub'}</ButtonLink>}
        </Connection>
        <Connection name="Kubernetes and Argo CD" text={services.managed_kubernetes ? 'This server deploys your projects from Git. A cluster of your own can send its metrics and logs.' : 'This server does not run apps. A cluster of your own can send its metrics and logs.'}>
          {services.managed_kubernetes && <ButtonLink size="sm" variant="secondary" to="/app/gitops">Open GitOps</ButtonLink>}
          <ButtonLink size="sm" variant="secondary" to="/app/monitoring">Open Monitoring</ButtonLink>
        </Connection>
        <Connection name="AWS" text="A read-only role lets OpsForge list your resources. It cannot change anything.">
          <ButtonLink size="sm" variant="secondary" to="/app/infrastructure">Open Infrastructure</ButtonLink>
        </Connection>
        <Connection name="OpsMind" text={services.opsmind_configured ? 'Ready to answer questions about your projects.' : 'Turned off on this server.'}>
          {services.opsmind_configured && <ButtonLink size="sm" variant="secondary" to="/app/opsmind">Open OpsMind</ButtonLink>}
        </Connection>
        <Connection name="AI in the generator" text={generatorAi(services)} />
      </ul>
    </Card>
  )
}

export default function Settings({ onProfileUpdated, onLogout }) {
  const { data, loading, problem, retry, update } = useLoad(loadSettings, 'Your settings could not be loaded. Check your connection, then try again.')
  const [notice, setNotice] = useState(null)

  async function save(changes) {
    setNotice(null)
    try {
      const saved = unwrap(await api.put(SETTINGS, changes))
      update(() => saved)
      localStorage.setItem('opsforge_user', JSON.stringify(saved.profile))
      onProfileUpdated?.(saved.profile)
      setNotice({ tone: 'success', text: 'Settings saved.' })
    } catch (failure) {
      setNotice({ tone: 'error', text: apiErrorMessage(failure, 'Your settings could not be saved. Try again in a moment.') })
    }
  }

  return (
    <div className="dashboard max-w-4xl">
      <header className="page-intro mb-0">
        <div>
          <h1 className="page-title">Settings</h1>
          <p className="page-description">Your account, the defaults for new projects and your connections.</p>
        </div>
      </header>
      {notice && <Notice tone={notice.tone} onClose={() => setNotice(null)}>{notice.text}</Notice>}
      {problem && <PanelError onRetry={retry}>{problem}</PanelError>}
      {loading && <Card><PanelLoading label="Loading settings…" rows={4} /></Card>}
      {data && <AccountForm data={data} onSave={save} />}
      {data && <PasswordForm email={data.profile.email} />}
      {data && <Connections data={data} />}
      {data && <DeleteAccount email={data.profile.email} onDeleted={onLogout} />}
    </div>
  )
}
