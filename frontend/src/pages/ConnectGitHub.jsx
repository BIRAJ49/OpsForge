import { GitBranch, Unlink } from 'lucide-react'
import { useState } from 'react'
import { Link, useLocation, useSearchParams } from 'react-router-dom'
import { Button } from '../components/ui/Button'
import { Card, CardContent } from '../components/ui/Card'
import { confirmAction } from '../components/ui/confirm'
import { Notice } from '../components/ui/Notice'
import { PanelError, PanelLoading } from '../components/ui/PanelState'
import { useLoad } from '../hooks/useLoad'
import { api, apiErrorMessage, unwrap } from '../services/api'
import { RETURN_TO } from '../utils/tabStorage'

async function loadStatus() {
  return unwrap(await api.get('/integrations/github/status'))
}

function Outcome({ result }) {
  if (result === 'failed') return <Notice tone="error">GitHub was not connected. Try again, and approve the access on GitHub.</Notice>
  if (result !== 'connected') return null
  const back = sessionStorage.getItem(RETURN_TO)
  return (
    <Notice tone="success">
      GitHub is connected.{' '}
      {back && <Link to={back} className="text-link" onClick={() => sessionStorage.removeItem(RETURN_TO)}>Go on where you left off</Link>}
    </Notice>
  )
}

function Account({ status, onConnect, onDisconnect }) {
  const connected = status.status === 'configured'
  const own = connected && status.scope === 'user'
  const login = status.config?.login
  const title = login ? `Connected as ${login}` : 'Connected'
  return (
    <Card>
      <CardContent className="grid gap-5 p-5 sm:p-6">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div>
            <h2 className="page-section-title">{connected ? title : 'Not connected'}</h2>
            <p className="mt-1 text-sm text-slate-400">
              {connected ? 'You can import private repositories and push generated files.' : 'Importing public repositories works without it. Private repositories and pushing files need it.'}
            </p>
          </div>
          <div className="flex flex-wrap gap-2">
            {own && <Button variant="secondary" icon={Unlink} onClick={onDisconnect}>Disconnect</Button>}
            <Button variant={connected ? 'secondary' : 'primary'} icon={GitBranch} onClick={onConnect}>{connected ? 'Connect again' : 'Connect GitHub'}</Button>
          </div>
        </div>
        <p className="border-t border-slate-800 pt-4 text-sm leading-6 text-slate-400">
          GitHub asks you to allow access to repositories and workflows. OpsForge uses it to read the repositories you import and to push files to the branch you choose.
        </p>
      </CardContent>
    </Card>
  )
}

export default function ConnectGitHub() {
  const { state } = useLocation()
  const [params] = useSearchParams()
  const { data: status, loading, problem, retry, update } = useLoad(loadStatus, 'The GitHub connection could not be checked. Try again in a moment.')
  const [message, setMessage] = useState(null)

  async function connect() {
    setMessage(null)
    try {
      // The answer sets a cookie, so that only this browser can finish the connection.
      const { auth_url: address } = unwrap(await api.post('/integrations/github/oauth/start', null, { withCredentials: true }))
      // GitHub sends people back to this page, so the page they came from is kept for that moment.
      if (state?.from) sessionStorage.setItem(RETURN_TO, state.from)
      window.location.assign(address)
    } catch (error) {
      setMessage({ tone: 'error', text: apiErrorMessage(error, 'GitHub could not be opened. Try again in a moment.') })
    }
  }

  async function disconnect() {
    const agreed = await confirmAction({
      title: 'Disconnect GitHub?',
      text: 'OpsForge can then no longer read your private repositories or push files. You can connect again at any time.',
      action: 'Disconnect',
    })
    if (!agreed) return
    setMessage(null)
    try {
      const next = unwrap(await api.delete('/integrations/github/user'))
      update(() => next)
      setMessage({ tone: 'success', text: next.ended_at_github ? 'GitHub is disconnected.' : 'GitHub is disconnected here. To end the permission on GitHub too, open Settings > Applications > Authorized OAuth Apps there.' })
    } catch (error) {
      setMessage({ tone: 'error', text: apiErrorMessage(error, 'GitHub could not be disconnected. Try again in a moment.') })
    }
  }

  return (
    <div className="mx-auto grid max-w-4xl gap-5">
      <header className="page-intro mb-0">
        <div>
          <h1 className="page-title">GitHub connection</h1>
          <p className="page-description">Lets OpsForge import your repositories and push generated files to them.</p>
        </div>
      </header>
      {message ? <Notice tone={message.tone}>{message.text}</Notice> : <Outcome result={params.get('github')} />}
      {loading && <Card><PanelLoading label="Checking the GitHub connection…" rows={2} /></Card>}
      {problem && <PanelError onRetry={retry}>{problem}</PanelError>}
      {status && <Account status={status} onConnect={connect} onDisconnect={disconnect} />}
    </div>
  )
}
