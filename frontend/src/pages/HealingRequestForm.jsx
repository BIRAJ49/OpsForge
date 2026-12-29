import { Wrench } from 'lucide-react'
import { useId, useState } from 'react'
import { ApplicationProblem, ProjectSelect, RadioGroup, WorkloadFields } from '../components/WorkloadFields'
import { githubProblem } from '../components/githubProblem'
import { Button } from '../components/ui/Button'
import { confirmAction } from '../components/ui/confirm'
import { Field } from '../components/ui/Field'
import { Notice } from '../components/ui/Notice'
import { useGitOpsApplication } from '../hooks/useGitOpsApplication'
import { api, clusterErrorMessage, unwrap } from '../services/api'
import { absoluteTime } from '../utils/format'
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
  return `${revision.slice(0, 12)}, deployed ${absoluteTime(deployedAt)}`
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

const listed = 6

function confirmRollback({ revision, changes }) {
  const files = changes.slice(0, listed).map(({ path }) => path).join(', ')
  const others = changes.length > listed ? ` and ${changes.length - listed} more` : ''
  return confirmAction({ title: `Roll back to ${revision.slice(0, 12)}?`, text: `This version changes ${files}${others}.`, action: 'Request rollback' })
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
  if (!await confirmRollback(preview)) return null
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
      setError(githubProblem(failure, 'The action could not be requested. Try again in a moment.', clusterErrorMessage))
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
      {problem && <ApplicationProblem application={application} problem={problem} projectId={projectId} />}
      {error && <Notice tone="error">{error}</Notice>}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="max-w-md text-sm text-slate-400">{effects[kind]} Nothing happens until the request is executed.</p>
        <Button type="submit" icon={Wrench} loading={busy} disabled={Boolean(problem)}>Request action</Button>
      </div>
    </form>
  )
}
