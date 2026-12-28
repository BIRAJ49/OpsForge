import { GitPullRequest } from 'lucide-react'
import { useEffect, useId, useState } from 'react'
import { Link } from 'react-router-dom'
import { Button } from '../components/ui/Button'
import { api, apiErrorMessage, unwrap } from '../services/api'

function readiness(application, kind) {
  if (!application) return 'Checking the GitOps application…'
  if (application.error) return application.error
  if (!application.registered) return <>Register this project on the <Link className="underline" to="/app/gitops">GitOps page</Link> first.</>
  if (kind === 'replicas' && !application.workloads.length) return 'Argo CD does not report any deployments for this project yet.'
  return ''
}

function Field({ id, label, hint, children }) {
  return (
    <div className="grid gap-1.5">
      <label className="forge-label" htmlFor={id}>{label}</label>
      {children}
      {hint && <p id={`${id}-hint`} className="text-xs text-slate-400">{hint}</p>}
    </div>
  )
}

function ChangeFields({ id, kind, workloads }) {
  if (kind === 'image') {
    return (
      <Field id={`${id}-tag`} label="Image tag" hint="The tag must already exist in your registry, for example a commit SHA.">
        <input id={`${id}-tag`} aria-describedby={`${id}-tag-hint`} name="image_tag" className="forge-field font-mono" maxLength={120} pattern="[A-Za-z0-9_][A-Za-z0-9_.\-]*" autoComplete="off" required />
      </Field>
    )
  }
  return (
    <div className="grid items-start gap-5 sm:grid-cols-[minmax(0,1fr)_10rem]">
      <Field id={`${id}-workload`} label="Deployment">
        <select id={`${id}-workload`} name="workload" className="forge-field" required>
          {workloads.map(name => <option key={name} value={name}>{name}</option>)}
        </select>
      </Field>
      <Field id={`${id}-replicas`} label="Replicas" hint="From 1 to 50">
        <input id={`${id}-replicas`} aria-describedby={`${id}-replicas-hint`} name="replicas" className="forge-field" type="number" min="1" max="50" defaultValue="2" required />
      </Field>
    </div>
  )
}

export default function ProposeChangeForm({ projects, onCreated }) {
  const id = useId()
  const [projectId, setProjectId] = useState(String(projects[0].id))
  const [kind, setKind] = useState('image')
  const [loaded, setLoaded] = useState(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    let active = true
    async function load() {
      let result
      try {
        const { registered, resources } = unwrap(await api.get(`/projects/${projectId}/gitops/status`))
        result = {
          registered,
          workloads: (resources || []).filter(item => item.kind === 'Deployment').map(item => item.name),
        }
      } catch (failure) {
        result = { error: apiErrorMessage(failure, 'Could not load the GitOps status.') }
      }
      if (active) setLoaded({ ...result, projectId })
    }
    void load()
    return () => { active = false }
  }, [projectId])

  // A result for the previous project must not unlock the form for the next one.
  const application = loaded?.projectId === projectId ? loaded : null
  const blocked = readiness(application, kind)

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
      setError(apiErrorMessage(failure, 'Could not create the pull request.'))
      setBusy(false)
    }
  }

  return (
    <form className="grid gap-5" aria-label="Propose a change" onSubmit={submit}>
      <Field id={`${id}-project`} label="Project">
        <select id={`${id}-project`} name="project" className="forge-field" value={projectId} onChange={event => { setProjectId(event.target.value); setError('') }}>
          {projects.map(project => <option key={project.id} value={project.id}>{project.name}</option>)}
        </select>
      </Field>
      <fieldset>
        <legend className="forge-label mb-2">What should change?</legend>
        <div className="flex flex-wrap gap-x-6 gap-y-2 text-sm">
          {[['image', 'Image tag'], ['replicas', 'Replicas']].map(([value, label]) => (
            <label key={value} className="inline-flex items-center gap-2">
              <input type="radio" name="kind" value={value} checked={kind === value} onChange={() => setKind(value)} />{label}
            </label>
          ))}
        </div>
      </fieldset>
      {!blocked && <ChangeFields id={id} kind={kind} workloads={application.workloads} />}
      {blocked && <output className="text-sm text-amber-200">{blocked}</output>}
      {error && <p role="alert" className="text-sm text-rose-200">{error}</p>}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="max-w-sm text-xs text-slate-400">This opens a pull request in your repository. Nothing is deployed until you merge it.</p>
        <Button type="submit" icon={GitPullRequest} loading={busy} disabled={Boolean(blocked)}>Create pull request</Button>
      </div>
    </form>
  )
}
