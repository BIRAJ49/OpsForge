import { GitPullRequest } from 'lucide-react'
import { useId, useState } from 'react'
import { ApplicationProblem, ProjectSelect, RadioGroup, WorkloadFields } from '../components/WorkloadFields'
import { githubProblem } from '../components/githubProblem'
import { Button } from '../components/ui/Button'
import { Field } from '../components/ui/Field'
import { Notice } from '../components/ui/Notice'
import { useGitOpsApplication } from '../hooks/useGitOpsApplication'
import { api, clusterErrorMessage, unwrap } from '../services/api'
import { applicationProblem } from '../utils/gitops'

const changes = [{ value: 'image', label: 'Image tag' }, { value: 'replicas', label: 'Replicas' }]

function ImageField({ id }) {
  return (
    <Field id={`${id}-tag`} label="Image tag" hint="The tag must already exist in your registry, for example a commit SHA.">
      <input id={`${id}-tag`} aria-describedby={`${id}-tag-hint`} name="image_tag" className="forge-field font-mono" maxLength={120} pattern="[A-Za-z0-9_][A-Za-z0-9_.\-]*" autoComplete="off" required />
    </Field>
  )
}

export default function ProposeChangeForm({ projects, initialProjectId, onCreated }) {
  const id = useId()
  const [projectId, setProjectId] = useState(String(initialProjectId ?? projects[0].id))
  const [kind, setKind] = useState('image')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const application = useGitOpsApplication(projectId)
  const problem = applicationProblem(application, kind === 'replicas' ? 'workload' : null)

  async function submit(event) {
    event.preventDefault()
    const values = new FormData(event.currentTarget)
    const change = kind === 'image'
      ? { image_tag: values.get('image_tag') }
      : { workload: values.get('workload'), replicas: Number(values.get('replicas')) }
    setBusy(true)
    setError('')
    try {
      onCreated(unwrap(await api.post(`/projects/${projectId}/deploy`, { confirmed: true, ...change })))
    } catch (failure) {
      setError(githubProblem(failure, 'The pull request could not be created. Try again in a moment.', clusterErrorMessage))
      setBusy(false)
    }
  }

  function chooseProject(value) {
    setProjectId(value)
    setError('')
  }

  return (
    <form className="grid gap-5" aria-label="Propose a change" onSubmit={submit}>
      <ProjectSelect id={id} projects={projects} value={projectId} onChange={chooseProject} />
      <RadioGroup name="kind" legend="What should change?" options={changes} value={kind} onChange={setKind} />
      {!problem && (kind === 'image' ? <ImageField id={id} /> : <WorkloadFields id={id} workloads={application.workloads} withReplicas />)}
      {problem && <ApplicationProblem application={application} problem={problem} projectId={projectId} />}
      {error && <Notice tone="error">{error}</Notice>}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="max-w-sm text-sm text-slate-400">This opens a pull request in your repository. Nothing is deployed until you merge it.</p>
        <Button type="submit" icon={GitPullRequest} loading={busy} disabled={Boolean(problem)}>Create pull request</Button>
      </div>
    </form>
  )
}
