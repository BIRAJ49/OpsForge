import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { Check, Wand2 } from 'lucide-react'
import { Button } from '../../components/ui/Button'
import { ModeChoice } from '../../components/ui/ModeChoice'
import { Notice } from '../../components/ui/Notice'
import { useNavigateFromHere } from '../../hooks/useNavigateFromHere'
import { environments } from '../../utils/workspacePreferences'
import { api, apiErrorMessage, unwrap } from '../../services/api'
import {
  DIFFICULTIES,
  MAX_GUEST_PROJECTS,
  PROJECT_TYPES,
  StorageFull,
  clearDraft,
  draftText,
  fileChoice,
  generateForVisitor,
  getGuestCount,
  guestLimitReached,
  isGuestLimit,
  planProject,
  readDraft,
  saveDraft,
  saveProject,
  slugify,
} from '../../utils/generator'

const SELF_HEALING = 'Self-Healing DevOps'

const deploymentMap = {
  Docker: 'docker',
  Kubernetes: 'kubernetes',
  'CI/CD': 'gitops',
  Terraform: 'gitops',
  'AWS Deployment': 'gitops',
  Monitoring: 'kubernetes',
  [SELF_HEALING]: 'gitops',
}

const templateDetails = {
  Docker: 'Dockerfiles and a Docker Compose file',
  Kubernetes: 'Docker files, deployments, services and ingress',
  'CI/CD': 'GitHub Actions workflow with Docker and Kubernetes files',
  Terraform: 'An EC2 server with K3s, its firewall and an S3 bucket',
  'AWS Deployment': 'Terraform for the server, Docker and Kubernetes files',
  Monitoring: 'Kubernetes files with health checks and resource limits',
  [SELF_HEALING]: 'Health checks, and Argo CD that restores the state in Git',
}

const emptyForm = { requirement: '', projectType: 'Kubernetes', difficulty: 'Intermediate', generationMode: 'ai' }

function startForm() {
  const known = Object.entries(readDraft()).filter(([, value]) => value)
  return { ...emptyForm, ...Object.fromEntries(known) }
}

const modes = [
  ['ai', 'Describe it', 'OpsForge reads your description and picks the stack, files and steps.'],
  ['template', 'Start from a template', 'Pick the files you want; your text only decides the stack.'],
]

const examples = [
  'A React and FastAPI dashboard with PostgreSQL and Redis. GitHub Actions builds the images, and Kubernetes runs them.',
  'An Express API with MySQL on AWS. Terraform creates the server, and GitHub Actions builds the images.',
  'A Django shop with PostgreSQL on Kubernetes, with health checks, autoscaling and Argo CD.',
]

function GuestLimit() {
  const state = { from: '/generate' }
  return (
    <Notice tone="warning">
      You have used all {MAX_GUEST_PROJECTS} guest generations.{' '}
      <Link to="/signup" state={state} className="text-link">Create an account</Link> or{' '}
      <Link to="/login" state={state} className="text-link">log in</Link> to go on. Your text stays here.
    </Notice>
  )
}

/** What happens to the result, or that it is being made. */
function savedText(user, loading, guestRemaining) {
  if (loading) return 'Writing your files. This can take up to a minute.'
  if (user) return 'Projects are saved to your account.'
  return `${guestRemaining} of ${MAX_GUEST_PROJECTS} guest generations left. Results are saved in this browser.`
}

export default function GeneratorPage({ user }) {
  const navigate = useNavigateFromHere()
  const [form, setForm] = useState(startForm)
  const { projectType, difficulty, generationMode, requirement } = form
  const description = useRef(null)
  const [loading, setLoading] = useState(false)
  const [notice, setNotice] = useState('')
  const [environment, setEnvironment] = useState('dev')
  const [environmentReady, setEnvironmentReady] = useState(!user)

  useEffect(() => {
    if (!user) return undefined
    let active = true
    async function loadDefault() {
      try {
        const { preferences } = unwrap(await api.get('/users/me/settings', { timeout: 5000 }))
        if (active && preferences) setEnvironment(preferences.default_environment)
      } catch {
        // Without the settings, development stays preselected.
      }
      if (active) setEnvironmentReady(true)
    }
    void loadDefault()
    return () => { active = false }
  }, [user])

  function change(entered) {
    const next = { ...form, ...entered }
    setForm(next)
    setNotice('')
    saveDraft(next)
  }

  /** Saves the project and its files in the account. The server saves both or nothing, so trying again is safe. */
  async function generateForAccount(input) {
    const project = planProject(input)
    const created = await api.post('/projects', {
      name: slugify(project.title),
      description: project.requirement,
      app_type: 'fullstack',
      stack: project.tools.join(' + '),
      deployment_type: deploymentMap[project.projectType] || 'gitops',
      environment,
      monitoring_enabled: ['Monitoring', SELF_HEALING, 'Kubernetes'].includes(project.projectType),
      security_scan_enabled: true,
      ai_assistant_enabled: project.projectType === SELF_HEALING,
      auto_healing_enabled: project.projectType === SELF_HEALING,
      ...fileChoice(project),
    })
    return `backend-${unwrap(created).id}`
  }

  async function submit(event) {
    event.preventDefault()
    setNotice('')
    if (!environmentReady) return
    if (generationMode === 'ai' && !requirement.trim()) {
      setNotice('Describe what you want to build first. OpsForge works out the stack, the files and the steps from it.')
      description.current.focus()
      return
    }

    setLoading(true)
    try {
      const draft = draftText()
      const input = { projectType, difficulty, requirement, user, generationMode }
      // Only the files of a visitor have no other place than this browser.
      const id = await (user ? generateForAccount(input) : generateForVisitor(input).then((project) => saveProject(project).id))
      clearDraft(draft)
      void navigate(`/result/${id}`)
    } catch (error) {
      // The notice about the limit is already on the page.
      if (!isGuestLimit(error)) setNotice(error instanceof StorageFull ? error.message : apiErrorMessage(error, 'The project could not be generated. Try again.'))
    } finally {
      setLoading(false)
    }
  }

  const guestRemaining = Math.max(0, MAX_GUEST_PROJECTS - getGuestCount())
  const limitReached = !user && guestLimitReached()

  return (
    <div className="mx-auto grid max-w-5xl gap-6">
      <header className="page-intro mb-0">
        <div>
          <h1 className="page-title">Generate a project</h1>
          <p className="page-description">Describe what you are building, or start from a template. You get a deployment plan and the files that build and run it, to preview, download or push. They do not contain the app itself, or monitoring and alerts.</p>
        </div>
      </header>

      {limitReached && <GuestLimit />}

      <form className="ruled-panel" onSubmit={submit}>
        <ModeChoice label="How to generate" modes={modes} value={generationMode} onChange={(mode) => change({ generationMode: mode })} />

        <div className="grid gap-6 p-5 sm:p-6">
          {notice && <Notice tone="error">{notice}</Notice>}
          {user && form.again && !notice && <Notice>Your description and choices are still here. Generate the project to save it in your account.</Notice>}

          <label className="grid gap-2">
            <span className="forge-label">{generationMode === 'template' ? 'Your stack (optional)' : 'What are you building?'}</span>
            <textarea
              ref={description}
              rows={generationMode === 'template' ? 4 : 7}
              maxLength={8000}
              value={requirement}
              onChange={(event) => change({ requirement: event.target.value })}
              placeholder={generationMode === 'template'
                ? 'Django with PostgreSQL and Redis'
                : 'A React and FastAPI dashboard with login, PostgreSQL and Redis, deployed to Kubernetes through GitHub Actions.'}
              className="forge-field custom-scrollbar resize-y px-3.5 py-3 leading-relaxed"
            />
            <span className="text-[0.8125rem] leading-5 text-slate-400">
              {generationMode === 'template'
                ? 'Name your framework and database here, such as Django and PostgreSQL. Without a name, the files assume FastAPI.'
                : 'Name the frameworks, data stores and where it should run. The more specific, the closer the files.'}
            </span>
          </label>

          {user && <label className="grid gap-2"><span className="forge-label">Project environment</span>
            <select className="forge-field" value={environment} disabled={!environmentReady || loading} onChange={event => setEnvironment(event.target.value)}>
              {environments.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
            </select>
          </label>}

          {generationMode === 'ai' ? (
            <div className="grid gap-2">
              <p className="forge-label">Or start from an example</p>
              <ul className="divide-y divide-slate-800 rounded-md border border-slate-800">
                {examples.map((example) => (
                  <li key={example}>
                    <button
                      type="button"
                      onClick={() => change({ requirement: example })}
                      className="w-full px-3.5 py-2.5 text-left text-sm leading-6 text-slate-300 transition-colors hover:bg-slate-950 hover:text-white"
                    >
                      {example}
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          ) : (
            <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_16rem]">
              <fieldset className="grid gap-2">
                <legend className="forge-label mb-2">Template</legend>
                <div className="choice-group choice-outline grid gap-2 sm:grid-cols-2">
                  {PROJECT_TYPES.map((type) => {
                    const active = projectType === type
                    return (
                      <button
                        key={type}
                        type="button"
                        onClick={() => change({ projectType: type })}
                        aria-pressed={active}
                        className="grid gap-0.5 rounded-md border border-slate-800 px-3.5 py-3 text-left transition-colors hover:border-slate-700"
                      >
                        <span className="flex items-center justify-between gap-2 text-sm font-semibold text-white">
                          {type}
                          {active ? <Check className="h-4 w-4 shrink-0 text-cyan-400" aria-hidden="true" /> : null}
                        </span>
                        <span className="text-[0.8125rem] leading-5 text-slate-400">{templateDetails[type]}</span>
                      </button>
                    )
                  })}
                </div>
              </fieldset>
              <fieldset className="grid content-start gap-2">
                <legend className="forge-label mb-2">Depth</legend>
                <div className="choice-group choice-outline grid gap-1 rounded-md border border-slate-800 p-1">
                  {DIFFICULTIES.map((level) => (
                    <button
                      key={level}
                      type="button"
                      onClick={() => change({ difficulty: level })}
                      aria-pressed={difficulty === level}
                      className={`min-h-9 rounded px-3 text-left text-sm font-medium transition-colors ${difficulty === level ? 'text-white' : 'text-slate-300 hover:text-white'}`}
                    >
                      {level}
                    </button>
                  ))}
                </div>
                <p className="text-[0.8125rem] leading-5 text-slate-400">Intermediate adds a deployment plan to Kubernetes files. Advanced also adds Helm, Argo CD and a security scan.</p>
              </fieldset>
            </div>
          )}
        </div>

        <div className="form-footer">
          <output className="text-sm text-slate-400">{savedText(user, loading, guestRemaining)}</output>
          <Button size="lg" icon={Wand2} loading={loading} disabled={!environmentReady || limitReached}>
            {generationMode === 'template' ? 'Generate from template' : 'Generate project'}
          </Button>
        </div>
      </form>
    </div>
  )
}
