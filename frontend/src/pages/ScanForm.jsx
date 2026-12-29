import { Play } from 'lucide-react'
import { useId, useState } from 'react'
import { Link } from 'react-router-dom'
import { ProjectSelect, RadioGroup } from '../components/WorkloadFields'
import { Button } from '../components/ui/Button'
import { FileDrop } from '../components/ui/FileDrop'
import { Notice } from '../components/ui/Notice'
import { api, apiErrorMessage, unwrap } from '../services/api'
import { readsCode, scanTypes } from '../utils/scans'

const ZIP = 'zip'
const sources = [{ value: 'repository', label: 'Linked GitHub repository' }, { value: ZIP, label: 'Upload a ZIP' }]
const multipart = { 'Content-Type': 'multipart/form-data' }

function startScan(projectId, scanType, archive) {
  const url = `/security/scan/project/${projectId}?scan_type=${scanType}`
  if (!archive) return api.post(url)
  const form = new FormData()
  form.append('archive', archive)
  return api.post(url, form, { headers: multipart })
}

function CodeSource({ linked, source, onChange }) {
  return (
    <>
      {linked && <RadioGroup name="source" legend="Where is the code?" options={sources} value={source} onChange={onChange} />}
      {source === ZIP && (
        <FileDrop
          name="archive" accept=".zip" required label="ZIP of the code" prompt="Choose a ZIP file or drop it here"
          hint={linked ? 'Deleted after the scan.' : 'This project has no linked repository. The ZIP is deleted after the scan.'}
        />
      )}
    </>
  )
}

export default function ScanForm({ projects, onFinished }) {
  const id = useId()
  const [projectId, setProjectId] = useState(String(projects[0].id))
  const [scanType, setScanType] = useState(scanTypes[0].value)
  const [chosenSource, setChosenSource] = useState(sources[0].value)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const project = projects.find(item => String(item.id) === projectId)
  const source = project.github_repo_url ? chosenSource : ZIP
  const switchedOff = project.security_scan_enabled === false

  async function submit(event) {
    event.preventDefault()
    if (busy) return
    const archive = new FormData(event.currentTarget).get('archive')
    setBusy(true)
    setError('')
    try {
      onFinished(unwrap(await startScan(projectId, scanType, archive)))
    } catch (failure) {
      setError(apiErrorMessage(failure, 'The scan could not start. Check that the repository or ZIP can be read.'))
      setBusy(false)
    }
  }

  function choose(update, value) {
    update(value)
    setError('')
  }

  return (
    <form className="grid gap-5" aria-label="Run a security scan" onSubmit={submit}>
      <ProjectSelect id={id} projects={projects} value={projectId} onChange={value => choose(setProjectId, value)} />
      <RadioGroup name="scan" legend="What should be scanned?" options={scanTypes} value={scanType} onChange={value => choose(setScanType, value)} />
      {readsCode(scanType) && !switchedOff && <CodeSource linked={Boolean(project.github_repo_url)} source={source} onChange={setChosenSource} />}
      {switchedOff && <Notice tone="warning">Security scans are switched off for this project. Switch them on in its settings on the <Link className="text-link" to="/app/projects">Projects page</Link>.</Notice>}
      {error && <Notice tone="error">{error}</Notice>}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <output className="max-w-md text-sm text-slate-400">{busy ? 'This can take a few minutes. The result is saved even if you leave this page.' : scanTypes.find(type => type.value === scanType).help}</output>
        <Button type="submit" icon={Play} loading={busy} disabled={switchedOff}>Run scan</Button>
      </div>
    </form>
  )
}
