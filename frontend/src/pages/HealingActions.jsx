import { CheckCircle2, Play, RefreshCw, Wrench, XCircle } from 'lucide-react'
import { useCallback, useState } from 'react'
import { Link } from 'react-router-dom'
import { githubProblem } from '../components/githubProblem'
import { NoProjects } from '../components/ProjectPicker'
import { Button } from '../components/ui/Button'
import { Card, CardHeader } from '../components/ui/Card'
import { DashboardMetric, StatStrip } from '../components/ui/DashboardPanels'
import { Modal } from '../components/ui/Modal'
import { Notice } from '../components/ui/Notice'
import { PanelError, PanelLoading } from '../components/ui/PanelState'
import { StatusBadge } from '../components/ui/StatusBadge'
import { Time } from '../components/ui/Time'
import { useLoad } from '../hooks/useLoad'
import { api, clusterErrorMessage, unwrap } from '../services/api'
import { actionTitle } from '../utils/healing'
import { isPullRequestUrl, pullRequestNumber } from '../utils/links'
import { loadProjects } from '../utils/projects'
import { statusLabel } from '../utils/status'
import HealingRequestForm from './HealingRequestForm'

const statusHelp = {
  approved: 'Approved. It can be executed now.',
  executing: 'Running. If this does not change, check the target before you request it again.',
  executed: 'Done.',
  restart_requested: 'Kubernetes accepted the restart. Check the new pods on the Monitoring page.',
  pull_request_created: 'Merge the pull request on GitHub, then follow the rollout on the Deployments page.',
  declined: 'An admin declined this request. Nothing was changed.',
  cancelled: 'Cancelled before it ran. Nothing was changed.',
  rejected: 'Not carried out, because a requirement was not met. Create a new request once it is.',
  not_confirmed: 'The result could not be confirmed. Check the target before you request it again.',
}
const texts = {
  user: {
    purpose: 'Request a restart, another replica count or a rollback, and see what became of it.',
    empty: 'Nothing requested yet. A request appears here first and runs only when you execute it. Production changes need the approval of an admin.',
  },
  admin: {
    purpose: 'Approve or decline the changes that project owners request, and see what became of each one.',
    empty: 'Nobody has requested anything yet.',
  },
}
const failures = {
  approve: 'The request could not be approved. Try again in a moment.',
  decline: 'The request could not be declined. Try again in a moment.',
  cancel: 'The request could not be cancelled. Try again in a moment.',
  execute: 'The request could not be executed. Check its state below.',
}
const finished = new Set(['executed', 'restart_requested', 'pull_request_created'])
const unsuccessful = new Set(['rejected', 'not_confirmed'])

function awaitsApproval(action) {
  return action.status === 'requested' && Boolean(action.requires_admin_approval)
}

function isReady(action) {
  return action.status === 'approved' || (action.status === 'requested' && !action.requires_admin_approval)
}

function explain(action) {
  if (awaitsApproval(action)) return 'An admin must approve this production change first.'
  if (isReady(action) && action.status === 'requested') return 'Nothing happens until it is executed.'
  return statusHelp[action.status]
}

function Detail({ label, children }) {
  return <div className="flex min-w-0 gap-x-2"><dt className="shrink-0 text-slate-400">{label}</dt><dd className="min-w-0 wrap-anywhere text-slate-200">{children}</dd></div>
}

function ActionDetails({ action, isAdmin }) {
  const incident = `#${action.incident_id}`
  return (
    <dl className="flex flex-wrap gap-x-6 gap-y-1 text-sm">
      <Detail label="Request">#{action.id}</Detail>
      <Detail label="Project">{action.project_name || 'Deleted project'}</Detail>
      {action.parameters?.status && <Detail label="Pod was">{statusLabel(action.parameters.status)}</Detail>}
      {action.incident_id && <Detail label="Incident">{isAdmin ? incident : <Link className="text-link" to={`/app/incidents?project=${action.project_id}`}>{incident}</Link>}</Detail>}
      <Detail label="Requested"><Time value={action.created_at} /></Detail>
      {action.executed_at && <Detail label="Executed"><Time value={action.executed_at} /></Detail>}
    </dl>
  )
}

function ActionButtons({ action, isAdmin, onStep }) {
  const waits = awaitsApproval(action)
  const canExecute = isReady(action)
  if (!waits && !canExecute) return null
  return (
    <div className="flex shrink-0 flex-wrap gap-2">
      {isAdmin && waits && <Button size="sm" icon={CheckCircle2} onClick={() => onStep(action, 'approve')}>Approve</Button>}
      {canExecute && <Button size="sm" icon={Play} onClick={() => onStep(action, 'execute')}>Execute</Button>}
      {isAdmin
        ? <Button size="sm" variant="ghost" className="max-xl:first:-ml-3" icon={XCircle} onClick={() => onStep(action, 'decline')}>Decline</Button>
        : <Button size="sm" variant="ghost" className="max-xl:first:-ml-3" icon={XCircle} onClick={() => onStep(action, 'cancel')}>Cancel request</Button>}
    </div>
  )
}

function ActionItem({ action, isAdmin, onStep }) {
  const pullRequest = action.result?.pull_request_url
  return (
    <li className="flex flex-col gap-4 px-5 py-4 xl:flex-row xl:items-start xl:justify-between">
      <div className="grid min-w-0 gap-2">
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
          <h3 className="font-semibold wrap-anywhere text-slate-100">{actionTitle(action)}</h3>
          <StatusBadge status={action.status} />
        </div>
        <p className="max-w-prose text-sm text-slate-300">
          {explain(action)}
          {isPullRequestUrl(pullRequest) && <> <a className="text-link" href={pullRequest} target="_blank" rel="noreferrer">Pull request #{pullRequestNumber(pullRequest)}</a></>}
        </p>
        <ActionDetails action={action} isAdmin={isAdmin} />
      </div>
      <ActionButtons action={action} isAdmin={isAdmin} onStep={onStep} />
    </li>
  )
}

function Counts({ actions, loading }) {
  const count = (test) => actions?.filter((action) => test(action)).length
  return (
    <StatStrip label="Request counts" loading={loading}>
      <DashboardMetric label="Waiting for approval" loading={loading} value={count(awaitsApproval)} />
      <DashboardMetric label="Ready to execute" loading={loading} value={count(isReady)} />
      <DashboardMetric label="Carried out" loading={loading} value={count(({ status }) => finished.has(status))} />
      <DashboardMetric label="Not successful" loading={loading} value={count(({ status }) => unsuccessful.has(status))} />
    </StatStrip>
  )
}

export default function HealingActions({ user }) {
  const isAdmin = user?.role === 'ADMIN'
  const { purpose, empty } = isAdmin ? texts.admin : texts.user
  const request = useCallback(async () => {
    const [actions, projects] = await Promise.all([api.get('/healing/actions').then(unwrap), isAdmin ? [] : loadProjects()])
    return { actions, projects }
  }, [isAdmin])
  const { data, loading, problem, retry, refresh, update } = useLoad(request, 'The requests could not be loaded. Check your connection, then try again.')
  const [notice, setNotice] = useState(null)
  const [requesting, setRequesting] = useState(false)
  const { actions, projects = [] } = data || {}

  async function takeStep(action, step) {
    setNotice(null)
    try {
      const updated = unwrap(await api.post(`/healing/actions/${action.id}/${step}`))
      update((now) => ({ ...now, actions: now.actions.map((item) => (item.id === updated.id ? updated : item)) }))
      setNotice({ tone: 'success', text: `Request #${updated.id}: ${statusLabel(updated.status)}.` })
    } catch (error) {
      setNotice({ tone: 'error', text: githubProblem(error, failures[step], clusterErrorMessage) })
      // The server has recorded what became of it.
      refresh()
    }
  }

  function requested(action) {
    update((now) => ({ ...now, actions: [action, ...now.actions] }))
    setRequesting(false)
    setNotice({ tone: 'success', text: `Request #${action.id} recorded. ${explain(action)}` })
  }

  return (
    <div className="dashboard">
      <header className="page-intro mb-0">
        <div>
          <h1 className="page-title">Healing actions</h1>
          <p className="page-description">{purpose}</p>
        </div>
        <div className="page-actions">
          <Button variant="secondary" icon={RefreshCw} onClick={refresh}>Refresh</Button>
          {!isAdmin && (loading || projects.length > 0) && <Button icon={Wrench} disabled={loading} onClick={() => setRequesting(true)}>Request an action</Button>}
        </div>
      </header>
      {notice && <Notice tone={notice.tone} onClose={() => setNotice(null)}>{notice.text}</Notice>}
      {problem && <PanelError onRetry={retry}>{problem}</PanelError>}
      {(data || !problem) && (
        <>
          <Counts actions={actions} loading={loading} />
          <Card>
            <CardHeader title="Requests" description="A pull request or an accepted restart does not prove that the problem is gone. Check the workload afterwards." />
            {loading && <PanelLoading label="Loading requests…" />}
            {actions?.length === 0 && (isAdmin || projects.length ? <p className="ruled-panel-empty">{empty}</p> : <NoProjects />)}
            {actions?.length > 0 && <ul className="divide-y divide-slate-800">{actions.map((action) => <ActionItem key={action.id} action={action} isAdmin={isAdmin} onStep={takeStep} />)}</ul>}
          </Card>
        </>
      )}
      <Modal open={requesting} title="Request a healing action" onClose={() => setRequesting(false)}>
        <HealingRequestForm projects={projects} onCreated={requested} />
      </Modal>
    </div>
  )
}
