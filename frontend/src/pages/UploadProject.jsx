import { FileSearch } from 'lucide-react'
import { useId, useState } from 'react'
import { Link } from 'react-router-dom'
import { Button } from '../components/ui/Button'
import { Field } from '../components/ui/Field'
import { FileDrop } from '../components/ui/FileDrop'
import { ModeChoice } from '../components/ui/ModeChoice'
import { Notice } from '../components/ui/Notice'
import { Toggle } from '../components/ui/Toggle'
import { useLoad } from '../hooks/useLoad'
import { useNavigateFromHere } from '../hooks/useNavigateFromHere'
import { api, apiErrorMessage, projectAnalyzerApi, unwrap } from '../services/api'
import { environmentLabel, projectTypeLabel } from '../utils/format'
import { IMPORT_FORM } from '../utils/tabStorage'

const MAX_ZIP_MB = 50
const MEGABYTE = 1024 * 1024
const sources = [
  ['zip', 'Upload a ZIP', 'Your source code in one file, without node_modules.'],
  ['github', 'Import from GitHub', 'A public repository, or a private one after you connect GitHub.'],
]

/** shop-main.zip becomes shop, https://github.com/me/shop.git too. */
function suggestedName(source) {
  return source.split('/').pop().replace(/\.(zip|git)$/i, '').replace(/-(main|master)$/i, '')
}

/** What was entered before somebody left this page to connect GitHub. */
function keptForm() {
  try {
    return JSON.parse(sessionStorage.getItem(IMPORT_FORM)) || {}
  } catch {
    return {}
  }
}

function keepForm({ currentTarget: link }) {
  sessionStorage.setItem(IMPORT_FORM, JSON.stringify(Object.fromEntries(new FormData(link.closest('form')))))
}

function RepositoryFields({ id, kept, onAddress }) {
  return (
    <div className="grid gap-5 lg:grid-cols-[2fr_1fr]">
      <Field id={`${id}-repository`} label="Repository address" hint={<>Private repository? <Link to="/app/connect-github" state={{ from: '/app/upload-project' }} className="text-link" onClick={keepForm}>Connect GitHub</Link> first.</>}>
        <input id={`${id}-repository`} name="github_repo_url" type="url" required className="forge-field" defaultValue={kept.github_repo_url} placeholder="https://github.com/owner/repo" aria-describedby={`${id}-repository-hint`} onChange={(event) => onAddress(event.target.value.trim())} />
      </Field>
      <Field id={`${id}-branch`} label="Branch (optional)" hint="Empty means the default branch.">
        <input id={`${id}-branch`} name="branch_name" className="forge-field" maxLength={255} defaultValue={kept.branch_name} placeholder="main" aria-describedby={`${id}-branch-hint`} />
      </Field>
    </div>
  )
}

const loadSettings = () => api.get('/users/me/settings', { timeout: 5000 }).then(unwrap)

function SelectField({ id, name, label, options, labelFor, value }) {
  return (
    <Field id={id} label={label}>
      <select key={value} id={id} name={name} className="forge-field" defaultValue={value}>
        {options.map((option) => <option key={option} value={option}>{labelFor(option)}</option>)}
      </select>
    </Field>
  )
}

function progressText(uploaded) {
  if (uploaded === null) return ''
  return uploaded < 1
    ? `Uploading, ${Math.floor(uploaded * 100)}%`
    : 'Reading your files. This can take up to a minute.'
}

function sendProject(source, form, onUploaded) {
  const values = {
    project_name: form.get('project_name'),
    description: form.get('description').trim() || null,
    environment: form.get('environment'),
    deployment_type: form.get('deployment_type'),
    monitoring_enabled: form.has('monitoring_enabled'),
    security_scan_enabled: form.has('security_scan_enabled'),
  }
  if (source === 'github') {
    onUploaded(1)
    return projectAnalyzerApi.importGithubProject({
      ...values, github_repo_url: form.get('github_repo_url').trim(), branch_name: form.get('branch_name').trim() || null,
    })
  }
  const payload = new FormData()
  for (const [name, value] of Object.entries(values)) payload.append(name, value ?? '')
  payload.append('upload_type', 'zip')
  payload.append('file', form.get('file'))
  return projectAnalyzerApi.uploadProject(payload, onUploaded)
}

export default function UploadProject() {
  const id = useId()
  const navigate = useNavigateFromHere()
  // Without the settings the page works as well, with development preselected.
  const { data: settings } = useLoad(loadSettings)
  const [kept] = useState(keptForm)
  const [source, setSource] = useState('github_repo_url' in kept ? 'github' : 'zip')
  const [name, setName] = useState(kept.project_name || '')
  const [named, setNamed] = useState(Boolean(kept.project_name))
  const [uploaded, setUploaded] = useState(null)
  const [problem, setProblem] = useState('')
  const busy = uploaded !== null
  const switchedOn = (name) => !('project_name' in kept) || name in kept

  /* The name follows the source until somebody types one. */
  function suggest(from) {
    if (!named) setName(suggestedName(from))
  }

  function chooseFile(chosen) {
    setProblem('')
    if (chosen) suggest(chosen.name)
  }

  async function submit(event) {
    event.preventDefault()
    if (busy) return
    const form = new FormData(event.currentTarget)
    if (source === 'zip' && form.get('file').size > MAX_ZIP_MB * MEGABYTE) {
      setProblem(`This ZIP is larger than ${MAX_ZIP_MB} MB. Leave out folders such as node_modules, .venv or build output.`)
      return
    }
    setProblem('')
    setUploaded(0)
    try {
      const { project } = unwrap(await sendProject(source, form, setUploaded))
      sessionStorage.removeItem(IMPORT_FORM)
      void navigate(`/app/projects/${project.id}/analysis`)
    } catch (error) {
      setProblem(apiErrorMessage(error, 'The project could not be uploaded. Check your connection, then try again.'))
      setUploaded(null)
    }
  }

  return (
    <div className="mx-auto grid max-w-5xl gap-6">
      <header className="page-intro mb-0">
        <div>
          <h1 className="page-title">Upload a repository</h1>
          <p className="page-description">OpsForge reads your code to find the stack, without running any of it. Then you choose which files it writes.</p>
        </div>
      </header>

      <form className="ruled-panel" onSubmit={submit}>
        <ModeChoice label="Where is your code?" modes={sources} value={source} onChange={setSource} />

        <div className="grid gap-6 p-5">
          {source === 'zip'
            ? <FileDrop name="file" accept=".zip" required label="ZIP file" prompt="Choose a ZIP file or drop it here" hint={`Up to ${MAX_ZIP_MB} MB`} onChoose={chooseFile} />
            : <RepositoryFields id={id} kept={kept} onAddress={suggest} />}

          <div className="grid gap-5 lg:grid-cols-2">
            <Field id={`${id}-name`} label="Project name">
              <input
                id={`${id}-name`} name="project_name" required minLength={2} maxLength={120} className="forge-field" placeholder="payments-api"
                value={name} onChange={(event) => { setName(event.target.value); setNamed(event.target.value !== '') }}
              />
            </Field>
            <Field id={`${id}-description`} label="Description (optional)">
              <input id={`${id}-description`} name="description" className="forge-field" maxLength={8000} defaultValue={kept.description} placeholder="What this project does" />
            </Field>
            <SelectField id={`${id}-environment`} name="environment" label="Environment" options={['dev', 'staging', 'prod']} labelFor={environmentLabel} value={kept.environment || settings?.preferences.default_environment || 'dev'} />
            <SelectField id={`${id}-target`} name="deployment_type" label="Deployment target" options={['docker', 'kubernetes', 'helm', 'gitops']} labelFor={projectTypeLabel} value={kept.deployment_type || 'gitops'} />
          </div>
          <div className="grid gap-3 sm:grid-cols-2">
            <Toggle name="monitoring_enabled" label="Monitoring" hint="Loads this project’s metrics, logs and alerts." checked={switchedOn('monitoring_enabled')} />
            <Toggle name="security_scan_enabled" label="Security scans" hint="Allows scans on the Security page and adds a scan to the generated workflow." checked={switchedOn('security_scan_enabled')} />
          </div>
          {problem && <Notice tone="error">{problem}</Notice>}
        </div>

        <div className="form-footer">
          <output className="text-sm text-slate-400 tabular">{progressText(uploaded)}</output>
          <Button type="submit" size="lg" icon={FileSearch} loading={busy}>Analyze project</Button>
        </div>
      </form>
    </div>
  )
}
