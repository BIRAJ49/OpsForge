import { useEffect, useState } from 'react'
import { Button } from '../components/ui/Button'
import { Card, CardContent, CardHeader } from '../components/ui/Card'
import { api, apiErrorMessage, unwrap } from '../services/api'

const fieldStyle = 'h-10 rounded-md border border-slate-700 bg-slate-950 px-3 text-sm'

export default function HealingRequestForm({ onCreated }) {
  const [projects, setProjects] = useState([])
  const [projectId, setProjectId] = useState('')
  const [kind, setKind] = useState('restart deployment')
  const [target, setTarget] = useState('')
  const [manifest, setManifest] = useState('')
  const [replicas, setReplicas] = useState('1')
  const [message, setMessage] = useState('')
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    api.get('/projects').then(response => {
      const items = unwrap(response)
      setProjects(items)
      setProjectId(items.length ? String(items[0].id) : '')
    }).catch(error => setMessage(apiErrorMessage(error, 'Could not load projects')))
  }, [])

  async function parameters() {
    if (kind === 'restart deployment') return { pod_name: target }
    if (kind === 'scale deployment') {
      const status = unwrap(await api.get(`/projects/${projectId}/gitops/status`))
      if (!status.registered || !status.current_revision) throw new Error('A stable GitOps revision is required.')
      if (!window.confirm(`Propose ${replicas} replicas for ${target} from Git revision ${status.current_revision.slice(0, 12)}? This requires PR review before rollout.`)) return null
      return { workload: target, manifest_path: manifest, replicas: Number(replicas), expected_head: status.current_revision }
    }
    const preview = unwrap(await api.get(`/projects/${projectId}/gitops/rollback-preview`, { params: { revision: target } }))
    if (!window.confirm(`Review rollback to ${preview.revision}:\n${preview.changes.map(item => `${item.change}: ${item.path}`).join('\n')}\nRequest a reviewed rollback PR?`)) return null
    return { revision: preview.revision, expected_head: preview.head, expected_path: preview.path, expected_repo: preview.repository, expected_branch: preview.branch }
  }

  async function submit(event) {
    event.preventDefault()
    setBusy(true)
    setMessage('')
    try {
      const params = await parameters()
      if (params) {
        await api.post('/healing/actions', { project_id: Number(projectId), action_type: kind, parameters: params })
        setTarget('')
        onCreated()
      }
    } catch (error) {
      setMessage(apiErrorMessage(error, 'Could not request remediation'))
    } finally {
      setBusy(false)
    }
  }

  return <Card>
    <CardHeader title="Request remediation" description="Restart a project pod owner, or propose a durable scale or rollback through Git." />
    <CardContent>
      <form className="flex flex-wrap items-end gap-3" onSubmit={submit}>
        <label className="grid gap-1">Project<select className={fieldStyle} value={projectId} onChange={event => setProjectId(event.target.value)} required>{projects.map(project => <option key={project.id} value={project.id}>{project.name}</option>)}</select></label>
        <label className="grid gap-1">Action<select className={fieldStyle} value={kind} onChange={event => { setKind(event.target.value); setTarget('') }}><option>restart deployment</option><option>scale deployment</option><option>rollback deployment</option></select></label>
        <label className="grid gap-1">{{'restart deployment': 'Pod name', 'scale deployment': 'Deployment name', 'rollback deployment': 'Prior Git revision'}[kind]}<input className={fieldStyle} value={target} onChange={event => setTarget(event.target.value)} required /></label>
        {kind === 'scale deployment' && <>
          <label className="grid gap-1">Manifest filename (k8s/)<input className={fieldStyle} value={manifest} onChange={event => setManifest(event.target.value)} required /></label>
          <label className="grid gap-1">Replicas<input className={fieldStyle} type="number" min="1" max="50" value={replicas} onChange={event => setReplicas(event.target.value)} required /></label>
        </>}
        <Button type="submit" loading={busy} disabled={!projectId}>Request action</Button>
      </form>
      {message && <p role="alert" className="mt-3 text-sm text-amber-200">{message}</p>}
    </CardContent>
  </Card>
}
