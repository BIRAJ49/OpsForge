import { Save } from 'lucide-react'
import { useId, useState } from 'react'
import { Button } from '../components/ui/Button'
import { Field } from '../components/ui/Field'
import { api, apiErrorMessage, unwrap } from '../services/api'
import { projectTypeLabel } from '../utils/format'

const targets = ['docker', 'kubernetes', 'helm', 'gitops']

function Toggle({ name, label, hint, checked }) {
  return (
    <label className="flex items-start gap-3 rounded-lg border border-slate-800 bg-slate-950/60 p-4 text-sm text-slate-200">
      <input name={name} type="checkbox" defaultChecked={checked} className="mt-0.5 h-4 w-4 shrink-0 accent-cyan-400" />
      <span>{label}<span className="mt-1 block text-xs text-slate-400">{hint}</span></span>
    </label>
  )
}

export default function ProjectSettingsForm({ project, onSaved }) {
  const id = useId()
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  async function submit(event) {
    event.preventDefault()
    const values = new FormData(event.currentTarget)
    setBusy(true)
    setError('')
    try {
      onSaved(unwrap(await api.patch(`/projects/${project.id}`, {
        description: values.get('description').trim() || null,
        deployment_type: values.get('deployment_type'),
        monitoring_enabled: values.has('monitoring_enabled'),
        security_scan_enabled: values.has('security_scan_enabled'),
      })))
    } catch (failure) {
      setError(apiErrorMessage(failure, 'Could not save the settings.'))
      setBusy(false)
    }
  }

  return (
    <form className="grid gap-5" aria-label="Project settings" onSubmit={submit}>
      <Field id={`${id}-description`} label="Description">
        <textarea id={`${id}-description`} name="description" className="forge-field" rows={3} defaultValue={project.description ?? ''} />
      </Field>
      <Field id={`${id}-target`} label="Deployment target" hint="On the GitOps page, Helm projects register their helm folder and all others their k8s folder. An application that is already registered keeps its folder.">
        <select id={`${id}-target`} aria-describedby={`${id}-target-hint`} name="deployment_type" className="forge-field" defaultValue={project.deployment_type}>
          {targets.map(target => <option key={target} value={target}>{projectTypeLabel(target)}</option>)}
        </select>
      </Field>
      <div className="grid gap-3 sm:grid-cols-2">
        <Toggle name="monitoring_enabled" label="Monitoring" hint="Loads this project’s metrics, logs and alerts." checked={project.monitoring_enabled} />
        <Toggle name="security_scan_enabled" label="Security scans" hint="Allows scans on the Security page and adds a scan to newly generated workflows." checked={project.security_scan_enabled} />
      </div>
      {error && <p role="alert" className="text-sm text-rose-200">{error}</p>}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="max-w-sm text-xs text-slate-400">The name and environment are fixed, because image names and the namespace depend on them.</p>
        <Button type="submit" icon={Save} loading={busy}>Save settings</Button>
      </div>
    </form>
  )
}
