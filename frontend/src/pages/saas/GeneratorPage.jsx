import { useEffect, useRef, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { Check, Wand2 } from 'lucide-react'
import { Button } from '../../components/ui/Button'
import { ModeChoice } from '../../components/ui/ModeChoice'
import { Notice } from '../../components/ui/Notice'
import { environments } from '../../utils/workspacePreferences'
import { api, apiErrorMessage, unwrap } from '../../services/api'
import {
  DIFFICULTIES,
  PROJECT_TYPES,
  generateProject,
  getGuestId,
  getGuestCount,
  guestLimitReached,
  incrementGuestCount,
  saveProject,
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
  Docker: 'Dockerfile, compose file and environment examples',
  Kubernetes: 'Deployments, services, ingress and rollout steps',
  'CI/CD': 'GitHub Actions workflow, checks and release flow',
  Terraform: 'Provider, variables and an infrastructure plan',
  'AWS Deployment': 'EC2, IAM, networking and security placeholders',
  Monitoring: 'Metrics, dashboards, alerts and health checks',
  [SELF_HEALING]: 'Health checks, rollback and recovery notes',
}

const MAX_GUEST_PROJECTS = 3
const DRAFT = 'opsforge_generator_draft'

const modes = [
  ['ai', 'Describe it', 'OpsForge reads your description and picks the stack, files and steps.'],
  ['template', 'Start from a template', 'Pick a template and depth; your text is kept only as context.'],
]

const examples = [
  'Build a React and FastAPI SaaS dashboard with login, PostgreSQL, Redis queues, Docker, GitHub Actions, and Kubernetes deployment.',
  'Create an AWS deployment project for a backend API using Terraform, EC2, security groups, CI/CD, monitoring, and rollback steps.',
  'Generate a self-healing Kubernetes project with Prometheus alerts, health checks, HPA, incident notes, and GitOps deployment files.',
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
  const navigate = useNavigate()
  const [projectType, setProjectType] = useState('Kubernetes')
  const [difficulty, setDifficulty] = useState('Intermediate')
  const [generationMode, setGenerationMode] = useState('ai')
  const [requirement, setRequirement] = useState(() => sessionStorage.getItem(DRAFT) || '')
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

  function describe(text) {
    setRequirement(text)
    setNotice('')
    sessionStorage.setItem(DRAFT, text)
  }

  /** Save and generate on the server. Without it, the result says that it only exists here. */
  async function createBackendProject(project) {
    if (!user) return { project }
    try {
      const created = await api.post('/projects', {
        name: project.title.toLowerCase().replaceAll(/[^a-z0-9]+/g, '-').replaceAll(/(^-|-$)/g, ''),
        description: project.requirement,
        app_type: 'fullstack',
        stack: project.tools.join(' + '),
        deployment_type: deploymentMap[project.projectType] || 'gitops',
        environment,
        monitoring_enabled: ['Monitoring', SELF_HEALING, 'Kubernetes'].includes(project.projectType),
        security_scan_enabled: true,
        ai_assistant_enabled: project.projectType === SELF_HEALING,
        auto_healing_enabled: project.projectType === SELF_HEALING,
      })
      const backendProjectId = unwrap(created).id
      await api.post(`/projects/${backendProjectId}/generate`)
      return { project: { ...project, backendProjectId } }
    } catch (error) {
      const reason = apiErrorMessage(error, 'The server did not answer.')
      return { project, notice: `${reason} These files were made in your browser and are saved only here.` }
    }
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
      const draft = generateProject({ projectType, difficulty, requirement, user, generationMode })
      if (!user) {
        await api.post('/guest/usage/increment', {}, { headers: { 'X-Guest-Id': getGuestId() } })
        incrementGuestCount()
      }
      const { project, notice: savedHere } = await createBackendProject(draft)
      saveProject(project)
      sessionStorage.removeItem(DRAFT)
      void navigate(`/result/${project.id}`, { state: { notice: savedHere } })
    } catch (error) {
      setNotice(apiErrorMessage(error, 'The project could not be generated. Try again.'))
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
          <p className="page-description">Describe what you are building, or start from a template. You get a deployment plan and starter files you can preview, download or push.</p>
        </div>
      </header>

      {limitReached && <GuestLimit />}

      <form className="ruled-panel" onSubmit={submit}>
        <ModeChoice label="How to generate" modes={modes} value={generationMode} onChange={setGenerationMode} />

        <div className="grid gap-6 p-5 sm:p-6">
          {notice && <Notice tone="error">{notice}</Notice>}

          <label className="grid gap-2">
            <span className="forge-label">{generationMode === 'template' ? 'Project context (optional)' : 'What are you building?'}</span>
            <textarea
              ref={description}
              rows={generationMode === 'template' ? 4 : 7}
              value={requirement}
              onChange={(event) => describe(event.target.value)}
              placeholder={generationMode === 'template'
                ? `Add a project name or context for the ${projectType} template.`
                : 'A React and FastAPI dashboard with login, PostgreSQL and Redis, deployed to Kubernetes through GitHub Actions.'}
              className="forge-field custom-scrollbar resize-y px-3.5 py-3 leading-relaxed"
            />
            <span className="text-[0.8125rem] leading-5 text-slate-400">
              {generationMode === 'template'
                ? 'Template mode does not use this text to choose features; it is kept as context in the result.'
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
                      onClick={() => describe(example)}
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
                        onClick={() => setProjectType(type)}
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
                      onClick={() => setDifficulty(level)}
                      aria-pressed={difficulty === level}
                      className={`min-h-9 rounded px-3 text-left text-sm font-medium transition-colors ${difficulty === level ? 'text-white' : 'text-slate-300 hover:text-white'}`}
                    >
                      {level}
                    </button>
                  ))}
                </div>
                <p className="text-[0.8125rem] leading-5 text-slate-400">Output comes from the {projectType} template at {difficulty.toLowerCase()} depth.</p>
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
