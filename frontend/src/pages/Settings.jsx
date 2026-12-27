import { useEffect, useState } from 'react'
import { GitBranch, Save } from 'lucide-react'
import { Button, ButtonLink } from '../components/ui/Button'
import { Card, CardHeader, CardContent } from '../components/ui/Card'
import { api, apiErrorMessage, unwrap } from '../services/api'
import { awsRegions, environments } from '../utils/workspacePreferences'

function IntegrationStatus({ label, description, children }) {
  return <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-800 py-3 last:border-0">
    <div><p className="font-medium text-slate-100">{label}</p><p className="text-sm text-slate-400">{description}</p></div>
    {children}
  </div>
}

function ProfileSettings({ data, busy, onChange, onSave }) {
  const preferences = data.preferences
  return <Card>
    <CardHeader title="Account and preferences" description="Applied to your own workspace and new projects." />
    <CardContent>
      <form className="grid gap-4" onSubmit={onSave}>
        <div className="grid gap-4 md:grid-cols-2">
          <label className="grid gap-1">Full name<input className="forge-field" required maxLength={120} value={data.profile.name} onChange={event => onChange('name', event.target.value)} /></label>
          <label className="grid gap-1">Verified email<input className="forge-field" value={data.profile.email} readOnly /></label>
          <label className="grid gap-1">Workspace name<input className="forge-field" required maxLength={120} value={preferences.workspace_name} onChange={event => onChange('workspace_name', event.target.value)} /></label>
          <label className="grid gap-1">Default project environment<select className="forge-field" value={preferences.default_environment} onChange={event => onChange('default_environment', event.target.value)}>
            {environments.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </select></label>
          <label className="grid gap-1">Default AWS region<select className="forge-field" value={preferences.default_aws_region} onChange={event => onChange('default_aws_region', event.target.value)}>
            {awsRegions.map(region => <option key={region}>{region}</option>)}
          </select></label>
        </div>
        <div className="page-actions justify-start">
          <Button type="submit" icon={Save} loading={busy}>Save changes</Button>
          <ButtonLink variant="secondary" to="/forgot-password">Reset password</ButtonLink>
        </div>
      </form>
    </CardContent>
  </Card>
}

function Integrations({ data, onConnect, onDisconnect }) {
  const { services, github_connected: connected, github_oauth_available: oauth } = data
  return <Card>
    <CardHeader title="Integrations" description="Connect supported accounts. Platform credentials are managed by the operator, not editable here." />
    <CardContent>
      <IntegrationStatus label="GitHub and GHCR" description={connected ? 'Account connected for repository and package workflows.' : 'Connect your GitHub account to publish generated files.'}>
        <div className="flex flex-wrap gap-2">
          <Button type="button" icon={GitBranch} disabled={!oauth} onClick={onConnect}>{connected ? 'Reconnect GitHub' : 'Connect GitHub'}</Button>
          {connected && <Button type="button" variant="secondary" onClick={onDisconnect}>Disconnect GitHub</Button>}
        </div>
        {!oauth && <p className="text-sm text-amber-200">GitHub OAuth is not configured by the operator.</p>}
      </IntegrationStatus>
      <IntegrationStatus label="Kubernetes and Argo CD" description={services.managed_kubernetes ? 'Managed cluster mode is configured; verify live health on the project pages.' : 'Managed cluster integration unavailable.'}>
        <ButtonLink variant="secondary" to="/app/gitops">GitOps</ButtonLink>
        <ButtonLink variant="secondary" to="/app/monitoring">Project connections</ButtonLink>
      </IntegrationStatus>
      <IntegrationStatus label="AWS infrastructure" description="Inspect your account resources and reviewed Terraform plans. This does not grant OpsForge write access.">
        <ButtonLink variant="secondary" to="/app/infrastructure">Infrastructure</ButtonLink>
      </IntegrationStatus>
      <IntegrationStatus label="AI providers" description={services.opsmind_configured ? 'OpsMind model configured by the operator.' : 'OpsMind model not configured.'}>
        <ButtonLink variant="secondary" to="/app/opsmind">OpsMind</ButtonLink>
        <span className="text-sm text-slate-400">Generation AI: {services.generation_ai_enabled ? 'enabled' : 'disabled'}</span>
      </IntegrationStatus>
      <IntegrationStatus label="Notifications" description="Incident history is available in-app. Slack, email incident delivery, and PagerDuty are not configured integrations.">
        <ButtonLink variant="secondary" to="/app/incidents">Incidents</ButtonLink>
      </IntegrationStatus>
    </CardContent>
  </Card>
}

export default function Settings({ onProfileUpdated }) {
  const [data, setData] = useState(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [reload, setReload] = useState(0)

  useEffect(() => {
    let active = true
    api.get('/users/me/settings').then(unwrap)
      .then(value => { if (active) setData(value) })
      .catch(failure => { if (active) setError(apiErrorMessage(failure, 'Could not load settings.')) })
    return () => { active = false }
  }, [reload])

  function change(field, value) {
    setData(current => field === 'name'
      ? { ...current, profile: { ...current.profile, name: value } }
      : { ...current, preferences: { ...current.preferences, [field]: value } })
    setNotice('')
  }

  async function save(event) {
    event.preventDefault()
    setBusy(true)
    setError('')
    setNotice('')
    try {
      const saved = unwrap(await api.put('/users/me/settings', { name: data.profile.name, preferences: data.preferences }))
      setData(saved)
      localStorage.setItem('opsforge_user', JSON.stringify(saved.profile))
      onProfileUpdated?.(saved.profile)
      setNotice('Settings saved.')
    } catch (failure) {
      setError(apiErrorMessage(failure, 'Could not save settings.'))
    } finally {
      setBusy(false)
    }
  }

  async function connect() {
    setError('')
    try {
      const result = unwrap(await api.post('/integrations/github/oauth/start'))
      window.location.assign(result.auth_url)
    } catch (failure) {
      setError(apiErrorMessage(failure, 'Could not start GitHub connection.'))
    }
  }

  async function disconnect() {
    if (!window.confirm('Remove OpsForge’s stored GitHub connection? You can revoke the OAuth authorization in GitHub separately.')) return
    setError('')
    try {
      await api.delete('/integrations/github/user')
      setData(current => ({ ...current, github_connected: false }))
      setNotice('GitHub connection removed.')
    } catch (failure) {
      setError(apiErrorMessage(failure, 'Could not disconnect GitHub.'))
    }
  }

  return <section className="max-w-4xl space-y-5" aria-label="Workspace settings">
    <header className="page-intro mb-0"><div><h1 className="page-title">Settings</h1><p className="page-description">{data?.preferences.workspace_name || 'Workspace configuration'}</p></div></header>
    {error && <p role="alert" className="text-amber-200">{error}</p>}
    {notice && <p role="status" className="text-emerald-200">{notice}</p>}
    {data ? <>
      <ProfileSettings data={data} busy={busy} onChange={change} onSave={save} />
      <Integrations data={data} onConnect={connect} onDisconnect={disconnect} />
    </> : error ? <Button variant="secondary" onClick={() => { setError(''); setReload(value => value + 1) }}>Retry</Button> : <p role="status">Loading settings…</p>}
  </section>
}
