import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { motion } from 'framer-motion'
import { Check, Wand2 } from 'lucide-react'
import { Button } from '../../components/ui/Button'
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

const deploymentMap = {
  Docker: 'docker',
  Kubernetes: 'kubernetes',
  'CI/CD': 'gitops',
  Terraform: 'gitops',
  'AWS Deployment': 'gitops',
  Monitoring: 'kubernetes',
  'Self-Healing DevOps': 'gitops',
}

const templateDetails = {
  Docker: 'Dockerfile, compose file and environment examples',
  Kubernetes: 'Deployments, services, ingress and rollout steps',
  'CI/CD': 'GitHub Actions workflow, checks and release flow',
  Terraform: 'Provider, variables and an infrastructure plan',
  'AWS Deployment': 'EC2, IAM, networking and security placeholders',
  Monitoring: 'Metrics, dashboards, alerts and health checks',
  'Self-Healing DevOps': 'Health checks, rollback and recovery notes',
}

const modes = [
  ['ai', 'Describe it', 'OpsForge reads your description and picks the stack, files and steps.'],
  ['template', 'Start from a template', 'Pick a template and depth; your text is kept only as context.'],
]

export default function GeneratorPage({ user }) {
  const navigate = useNavigate()
  const [projectType, setProjectType] = useState('Kubernetes')
  const [difficulty, setDifficulty] = useState('Intermediate')
  const [generationMode, setGenerationMode] = useState('ai')
  const [requirement, setRequirement] = useState('')
  const [loading, setLoading] = useState(false)
  const [notice, setNotice] = useState('')
  const [environment, setEnvironment] = useState('dev')
  const [environmentReady, setEnvironmentReady] = useState(!user)

  useEffect(() => {
    if (!user) return
    let active = true
    api.get('/users/me/settings', { timeout: 5000 }).then(unwrap)
      .then(data => { if (active && data.preferences) setEnvironment(data.preferences.default_environment) })
      .catch(() => { /* Keep the explicit development default on unavailable settings. */ })
      .finally(() => { if (active) setEnvironmentReady(true) })
    return () => { active = false }
  }, [user])

  async function createBackendProject(project) {
    if (!user) return project
    try {
      const created = await api.post('/projects', {
        name: project.title.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/(^-|-$)/g, ''),
        description: project.requirement,
        app_type: 'fullstack',
        stack: project.tools.join(' + '),
        deployment_type: deploymentMap[project.projectType] || 'gitops',
        environment,
        monitoring_enabled: ['Monitoring', 'Self-Healing DevOps', 'Kubernetes'].includes(project.projectType),
        security_scan_enabled: true,
        ai_assistant_enabled: project.projectType === 'Self-Healing DevOps',
        auto_healing_enabled: project.projectType === 'Self-Healing DevOps',
      })
      const backendProjectId = created.data?.data?.id
      if (backendProjectId) {
        await api.post(`/projects/${backendProjectId}/generate`)
        return { ...project, backendProjectId }
      }
    } catch (error) {
      setNotice(apiErrorMessage(error, 'Saved in this browser only. Generation on the server becomes available once the API is set up.'))
    }
    return project
  }

  async function submit(event) {
    event.preventDefault()
    setNotice('')
    if (!environmentReady) return
    if (generationMode === 'ai' && !requirement.trim()) {
      setNotice('Describe what you want to build first. OpsForge infers the stack, features, files and steps from that description.')
      return
    }

    if (!user && guestLimitReached()) {
      setNotice('You have used all 3 guest generations. Log in or create an account to keep generating.')
      return
    }

    setLoading(true)
    try {
      let project = generateProject({ projectType, difficulty, requirement, user, generationMode })
      if (!user) {
        await api.post('/guest/usage/increment', {}, { headers: { 'X-Guest-Id': getGuestId() } })
        incrementGuestCount()
      }
      project = await createBackendProject(project)
      saveProject(project)
      void navigate(`/result/${project.id}`)
    } catch (error) {
      setNotice(apiErrorMessage(error, 'The project could not be generated. Try again.'))
    } finally {
      setLoading(false)
    }
  }

  const guestRemaining = Math.max(0, 3 - getGuestCount())
  const examples = [
    'Build a React and FastAPI SaaS dashboard with login, PostgreSQL, Redis queues, Docker, GitHub Actions, and Kubernetes deployment.',
    'Create an AWS deployment project for a backend API using Terraform, EC2, security groups, CI/CD, monitoring, and rollback steps.',
    'Generate a self-healing Kubernetes project with Prometheus alerts, health checks, HPA, incident notes, and GitOps deployment files.',
  ]

  return (
    <div className="mx-auto grid max-w-5xl gap-6">
      <header className="page-intro mb-0">
        <div>
          <h1 className="page-title">Generate a project</h1>
          <p className="page-description">Describe what you are building, or start from a template. You get a deployment plan and starter files you can preview, download or push.</p>
        </div>
        <p className="text-sm text-slate-400">{user ? 'Saved to your project history' : `${guestRemaining} of 3 guest generations left`}</p>
      </header>

      <form className="ruled-panel" onSubmit={submit}>
        <fieldset className="grid gap-2 border-b border-slate-800 p-3 sm:grid-cols-2">
          <legend className="sr-only">How to generate</legend>
          {modes.map(([mode, title, text]) => (
            <button
              key={mode}
              type="button"
              onClick={() => setGenerationMode(mode)}
              aria-pressed={generationMode === mode}
              className="generator-mode grid gap-0.5 rounded-md border border-transparent px-4 py-3 text-left transition-colors hover:border-slate-800"
            >
              {generationMode === mode && <motion.span className="generator-mode-indicator" layoutId="generation-mode" transition={{ duration: 0.18, ease: [0.22, 0.8, 0.3, 1] }} />}
              <span className="flex items-center gap-2 text-sm font-semibold text-white">
                <span className={`grid h-4 w-4 place-items-center rounded-full border ${generationMode === mode ? 'border-cyan-400 bg-cyan-400 text-[var(--forge-ink)]' : 'border-slate-700'}`} aria-hidden="true">
                  {generationMode === mode && <Check size={11} strokeWidth={3} />}
                </span>
                {title}
              </span>
              <span className="pl-6 text-[0.8125rem] leading-5 text-slate-400">{text}</span>
            </button>
          ))}
        </fieldset>

        <div className="grid gap-6 p-5 sm:p-6">
          {notice ? <p role="alert" className="rounded-md border border-amber-400/40 bg-amber-400/8 p-3 text-sm text-amber-200">{notice}</p> : null}

          <label className="grid gap-2">
            <span className="forge-label">{generationMode === 'template' ? 'Project context (optional)' : 'What are you building?'}</span>
            <textarea
              rows={generationMode === 'template' ? 4 : 7}
              value={requirement}
              onChange={(event) => setRequirement(event.target.value)}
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
                      onClick={() => {
                        setGenerationMode('ai')
                        setRequirement(example)
                      }}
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
                <div className="grid gap-2 sm:grid-cols-2">
                  {PROJECT_TYPES.map((type) => {
                    const active = projectType === type
                    return (
                      <button
                        key={type}
                        type="button"
                        onClick={() => setProjectType(type)}
                        aria-pressed={active}
                        className={`grid gap-0.5 rounded-md border px-3.5 py-3 text-left transition-colors ${active ? 'border-cyan-400 bg-cyan-950 shadow-[inset_3px_0_0_var(--forge-primary)]' : 'border-slate-800 hover:border-slate-700'}`}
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
                <div className="grid gap-1 rounded-md border border-slate-800 p-1">
                  {DIFFICULTIES.map((level) => (
                    <button
                      key={level}
                      type="button"
                      onClick={() => setDifficulty(level)}
                      aria-pressed={difficulty === level}
                      className={`min-h-9 rounded px-3 text-left text-sm font-medium transition-colors ${difficulty === level ? 'bg-cyan-950 text-cyan-200 shadow-[inset_3px_0_0_var(--forge-primary)]' : 'text-slate-300 hover:bg-slate-950'}`}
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

        <div className="flex flex-col gap-3 border-t border-slate-800 bg-slate-950/60 px-5 py-4 sm:flex-row sm:items-center sm:justify-between sm:px-6">
          <p className="text-sm text-slate-400">
            {user ? 'Generated projects are saved to your account.' : 'Guest projects are saved in this browser.'}
          </p>
          <Button size="lg" icon={Wand2} loading={loading} disabled={loading || !environmentReady}>
            {loading ? 'Generating…' : generationMode === 'template' ? 'Generate from template' : 'Generate project'}
          </Button>
        </div>
      </form>
    </div>
  )
}
