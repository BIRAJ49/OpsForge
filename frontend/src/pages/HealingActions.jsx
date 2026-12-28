import { CheckCircle2, Clock, Play, RefreshCw, Wrench, XCircle } from 'lucide-react'
import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { Button } from '../components/ui/Button'
import { Card, CardContent, CardHeader } from '../components/ui/Card'
import { DashboardMetric, StatStrip } from '../components/ui/DashboardPanels'
import { Modal } from '../components/ui/Modal'
import { StatusBadge } from '../components/ui/StatusBadge'
import { api, apiErrorMessage, unwrap } from '../services/api'
import { isPullRequestUrl } from '../utils/links'
import HealingRequestForm from './HealingRequestForm'

const statusHelp = {
  approved: 'Approved. It can be executed now.',
  executing: 'Running. If this does not change, check the target before you request it again.',
  executed: 'Done.',
  restart_requested: 'Kubernetes accepted the restart. Check the new pods on the Monitoring page.',
  pull_request_created: 'Merge the pull request in GitHub, then follow the rollout on the Deployments page.',
  declined: 'An administrator declined this request. Nothing was changed.',
  cancelled: 'Cancelled before it ran. Nothing was changed.',
  rejected: 'Not carried out, because a requirement was not met. Create a new request once it is.',
  not_confirmed: 'The result could not be confirmed. Check the target before you request it again.',
}
const purpose = {
  user: 'Request a restart, scale or rollback, and see what became of it. Production changes need admin approval.',
  admin: 'Approve or decline the changes that project owners request, and see what became of every action.',
}
const finished = new Set(['executed', 'restart_requested', 'pull_request_created'])
const unsuccessful = new Set(['rejected', 'not_confirmed'])
const messageStyle = 'mb-4 block rounded-md border border-cyan-400/30 bg-cyan-400/10 p-3 text-sm text-cyan-100'

function awaitsApproval(action) {
  return action.status === 'requested' && Boolean(action.requires_admin_approval)
}

function isReady(action) {
  return action.status === 'approved' || (action.status === 'requested' && !action.requires_admin_approval)
}

function explain(action) {
  if (awaitsApproval(action)) return 'An administrator must approve this production change first.'
  if (isReady(action) && action.status === 'requested') return 'Recorded. Nothing happens until it is executed.'
  return statusHelp[action.status]
}

function describeTarget({ parameters, incident_id: incidentId }) {
  const { workload, replicas, revision, pod_name: pod, title } = parameters || {}
  if (replicas) return `${workload} to ${replicas} replicas`
  if (revision) return `Version ${revision.slice(0, 12)}`
  if (workload || pod || title) return workload || pod || title
  return incidentId ? `Incident #${incidentId}` : 'Not recorded'
}

function formatDate(value) {
  return value ? new Date(value).toLocaleString() : 'Not recorded'
}

function Detail({ label, children }) {
  return <div className="flex min-w-0 gap-x-2"><dt className="shrink-0 text-slate-400">{label}</dt><dd className="min-w-0 break-words text-slate-200">{children}</dd></div>
}

function ActionDetails({ action, isAdmin }) {
  const incident = `#${action.incident_id}`
  const pullRequest = action.result?.pull_request_url
  return (
    <>
      <dl className="flex flex-wrap gap-x-6 gap-y-1 text-sm">
        <Detail label="Project">{action.project_name || 'Deleted project'}</Detail>
        {action.parameters?.status && <Detail label="Seen on the pod">{action.parameters.status}</Detail>}
        {action.incident_id && <Detail label="Incident">{isAdmin ? incident : <Link className="text-cyan-200 underline" to={`/app/incidents?project=${action.project_id}`}>{incident}</Link>}</Detail>}
        {action.executed_at && <Detail label="Executed">{formatDate(action.executed_at)}</Detail>}
      </dl>
      <p className="max-w-prose text-sm text-slate-300">{explain(action)}</p>
      {isPullRequestUrl(pullRequest) && <a className="inline-block text-sm text-cyan-200 underline" href={pullRequest} target="_blank" rel="noreferrer">Pull request #{pullRequest.split('/').at(-1)}</a>}
    </>
  )
}

function ActionItem({ action, isAdmin, onStep }) {
  const waits = awaitsApproval(action)
  const canExecute = isReady(action)
  return (
    <li className="flex flex-col gap-4 rounded-lg border border-slate-800 bg-slate-950/70 p-4 xl:flex-row xl:items-start xl:justify-between">
      <div className="min-w-0 space-y-3">
        <div className="flex flex-wrap items-center gap-2">
          <span className="font-mono text-xs text-slate-300">#{action.id}</span>
          <StatusBadge status={action.status.replaceAll('_', ' ')} />
          <span className="inline-flex items-center gap-1 text-xs text-slate-400"><Clock className="h-3.5 w-3.5" aria-hidden="true" />{formatDate(action.created_at)}</span>
        </div>
        <div>
          <h3 className="text-base font-semibold text-white first-letter:uppercase">{action.action_type}</h3>
          <p className="mt-1 break-words font-mono text-sm text-cyan-100">{describeTarget(action)}</p>
        </div>
        <ActionDetails action={action} isAdmin={isAdmin} />
      </div>
      {(waits || canExecute) && (
        <div className="flex shrink-0 flex-wrap gap-2">
          {isAdmin && waits && <Button size="sm" variant="secondary" icon={CheckCircle2} onClick={() => onStep(action, 'approve')}>Approve</Button>}
          {canExecute && <Button size="sm" icon={Play} onClick={() => onStep(action, 'execute')}>Execute</Button>}
          {isAdmin
            ? <Button size="sm" variant="ghost" icon={XCircle} onClick={() => onStep(action, 'decline')}>Decline</Button>
            : <Button size="sm" variant="ghost" icon={XCircle} onClick={() => onStep(action, 'cancel')}>Cancel request</Button>}
        </div>
      )}
    </li>
  )
}

export default function HealingActions({ user }) {
  const isAdmin = user?.role === 'ADMIN'
  const [rows, setRows] = useState([])
  const [projects, setProjects] = useState([])
  const [message, setMessage] = useState('')
  const [state, setState] = useState('loading')
  const [requesting, setRequesting] = useState(false)

  const load = useCallback(async () => {
    try {
      const [actions, owned] = await Promise.all([
        api.get('/healing/actions').then(unwrap),
        isAdmin ? [] : api.get('/projects').then(unwrap),
      ])
      setRows(actions)
      setProjects(owned)
      setState('ready')
    } catch (error) {
      setState('unavailable')
      setMessage(apiErrorMessage(error, 'Could not load healing actions.'))
    }
  }, [isAdmin])

  useEffect(() => {
    const timer = window.setTimeout(() => { void load() }, 0)
    return () => window.clearTimeout(timer)
  }, [load])

  async function takeStep(action, step) {
    setMessage('')
    try {
      const updated = unwrap(await api.post(`/healing/actions/${action.id}/${step}`))
      setRows(current => current.map(item => (item.id === updated.id ? updated : item)))
      setMessage(`Request #${updated.id}: ${updated.status.replaceAll('_', ' ')}.`)
    } catch (error) {
      setMessage(apiErrorMessage(error, `Could not ${step} request #${action.id}.`))
      // The server has recorded what became of it.
      await load()
    }
  }

  function requested(action) {
    setRows(current => [action, ...current])
    setRequesting(false)
    setMessage(`Request #${action.id} recorded.`)
  }

  const count = test => (state === 'ready' ? rows.filter(row => test(row)).length : '—')

  return (
    <div className="space-y-6">
      <header className="page-intro">
        <div>
          <h1 className="page-title">Healing actions</h1>
          <p className="page-description">{isAdmin ? purpose.admin : purpose.user}</p>
        </div>
        <div className="page-actions">
          <Button variant="secondary" icon={RefreshCw} onClick={load}>Refresh</Button>
          {!isAdmin && <Button icon={Wrench} disabled={!projects.length} onClick={() => setRequesting(true)}>Request an action</Button>}
        </div>
      </header>
      <StatStrip label="Action counts" loading={state === 'loading'}>
        <DashboardMetric label="Waiting for approval" value={count(awaitsApproval)} />
        <DashboardMetric label="Ready to execute" value={count(isReady)} />
        <DashboardMetric label="Carried out" value={count(action => finished.has(action.status))} />
        <DashboardMetric label="Not successful" value={count(action => unsuccessful.has(action.status))} />
      </StatStrip>
      <Card>
        <CardHeader title="Requests" description="A pull request or an accepted restart is not proof of recovery. Check the workload afterwards." />
        <CardContent>
          <output className={message ? messageStyle : ''}>{message}</output>
          {state === 'loading' && <p className="py-8 text-center text-sm text-slate-400">Loading healing actions…</p>}
          {state === 'ready' && !rows.length && <p className="py-8 text-center text-sm text-slate-400">No healing actions requested yet.</p>}
          <ul className="grid gap-4">
            {rows.map(action => <ActionItem key={action.id} action={action} isAdmin={isAdmin} onStep={takeStep} />)}
          </ul>
        </CardContent>
      </Card>
      <Modal open={requesting} title="Request a healing action" onClose={() => setRequesting(false)}>
        <HealingRequestForm projects={projects} onCreated={requested} />
      </Modal>
    </div>
  )
}
