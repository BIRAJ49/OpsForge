import { Wrench } from 'lucide-react'
import { useId, useState } from 'react'
import { ApplicationProblem, ProjectSelect, RadioGroup, WorkloadFields } from '../components/WorkloadFields'
import { Button } from '../components/ui/Button'
import { Field } from '../components/ui/Field'
import { useGitOpsApplication } from '../hooks/useGitOpsApplication'
import { api, apiErrorMessage, unwrap } from '../services/api'
import { applicationProblem } from '../utils/gitops'

const RESTART = 'restart deployment'
const SCALE = 'scale deployment'
const ROLLBACK = 'rollback deployment'
const actions = [{ value: RESTART, label: 'Restart' }, { value: SCALE, label: 'Scale' }, { value: ROLLBACK, label: 'Roll back' }]
const effects = {
  [RESTART]: 'Kubernetes replaces the running pods. The version stays the same.',
  [SCALE]: 'Opens a pull request that changes the replica count in Git.',
  [ROLLBACK]: 'Opens a pull request that restores the deployment files of an earlier version.',
}

function versionLabel({ revision, deployedAt }) {
  return `${revision.slice(0, 12)}, synced ${new Date(deployedAt).toLocaleString()}`
}

function VersionField({ id, versions }) {
  return (
    <Field id={`${id}-revision`} label="Version to restore">
      <select id={`${id}-revision`} name="revision" className="forge-field" required>
        {versions.map(version => <option key={version.revision} value={version.revision}>{versionLabel(version)}</option>)}
      </select>
    </Field>
  )
}

function confirmRollback(preview) {
  const files = preview.changes.map(item => `${item.change}: ${item.path}`).join('\n')
  return window.confirm(`Restoring ${preview.revision.slice(0, 12)} changes these files:\n${files}\nRequest this rollback?`)
}

/** Pin a Git change to the state that was reviewed; null when the reviewer declines. */
async function reviewedParameters(projectId, kind, values) {
  const workload = values.get('workload')
  if (kind === RESTART) return { workload }
  if (kind === SCALE) {
    const status = unwrap(await api.get(`/projects/${projectId}/gitops/status`))
    return { workload, replicas: Number(values.get('replicas')), expected_head: status.current_revision }
  }
  const preview = unwrap(await api.get(`/projects/${projectId}/gitops/rollback-preview`, { params: { revision: values.get('revision') } }))
  if (!confirmRollback(preview)) return null
  return { revision: preview.revision, expected_head: preview.head, expected_path: preview.path, expected_repo: preview.repository, expected_branch: preview.branch }
}

export default function HealingRequestForm({ projects, onCreated }) {
  const id = useId()
  const [projectId, setProjectId] = useState(String(projects[0].id))
  const [kind, setKind] = useState(RESTART)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const application = useGitOpsApplication(projectId)
  const problem = applicationProblem(application, kind === ROLLBACK ? 'version' : 'workload')

  async function submit(event) {
    event.preventDefault()
    const values = new FormData(event.currentTarget)
    setBusy(true)
    setError('')
    try {
      const parameters = await reviewedParameters(projectId, kind, values)
      if (parameters) onCreated(unwrap(await api.post('/healing/actions', { project_id: Number(projectId), action_type: kind, parameters })))
    } catch (failure) {
      setError(apiErrorMessage(failure, 'Could not request this action.'))
    } finally {
      setBusy(false)
    }
  }

  function choose(update, value) {
    update(value)
    setError('')
  }

  return (
    <form className="grid gap-5" aria-label="Request a healing action" onSubmit={submit}>
      <ProjectSelect id={id} projects={projects} value={projectId} onChange={value => choose(setProjectId, value)} />
      <RadioGroup name="action" legend="What should happen?" options={actions} value={kind} onChange={value => choose(setKind, value)} />
      {!problem && (kind === ROLLBACK
        ? <VersionField id={id} versions={application.versions} />
        : <WorkloadFields id={id} workloads={application.workloads} withReplicas={kind === SCALE} />)}
      {problem && <ApplicationProblem application={application} problem={problem} />}
      {error && <p role="alert" className="text-sm text-rose-200">{error}</p>}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="max-w-md text-xs text-slate-400">{effects[kind]} Nothing happens until the request is executed.</p>
        <Button type="submit" icon={Wrench} loading={busy} disabled={Boolean(problem)}>Request action</Button>
      </div>
    </form>
  )
}
