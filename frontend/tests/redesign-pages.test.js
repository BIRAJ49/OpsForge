// @vitest-environment happy-dom

import { act, createElement } from 'react'
import { createRoot } from 'react-dom/client'
import { MotionGlobalConfig } from 'framer-motion'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { api } from '../src/services/api'
import { absoluteTime, projectTypeLabel, relativeTime } from '../src/utils/format'
import { generateProject } from '../src/utils/generator'
import AdminAuditLogs from '../src/pages/admin/AdminAuditLogs'
import AdminProjects from '../src/pages/saas/AdminProjects'
import AuthPage from '../src/pages/saas/AuthPage'
import GeneratorPage from '../src/pages/saas/GeneratorPage'
import Profile from '../src/pages/saas/Profile'
import ResultPage from '../src/pages/saas/ResultPage'
import SystemUsage from '../src/pages/saas/SystemUsage'
import UserDashboard from '../src/pages/saas/UserDashboard'
import UserManagement from '../src/pages/saas/UserManagement'
import Kubernetes from '../src/pages/Kubernetes'
import Monitoring from '../src/pages/Monitoring'
import Overview from '../src/pages/Overview'
import ProjectAnalysis from '../src/pages/ProjectAnalysis'

const enveloped = (data) => ({ data: { data } })
const hoursAgo = (hours) => new Date(Date.now() - hours * 3600 * 1000).toISOString()
const user = { id: 11, role: 'USER', name: 'Asha Karki', email: 'asha@example.com', created_at: hoursAgo(24 * 40) }

describe('redesigned pages', () => {
  let container
  let root
  const skipAnimations = MotionGlobalConfig.skipAnimations

  beforeEach(() => {
    vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
    const storage = new Map()
    vi.stubGlobal('localStorage', {
      getItem: key => storage.get(key) ?? null,
      setItem: (key, value) => storage.set(key, String(value)),
      removeItem: key => storage.delete(key),
      clear: () => storage.clear(),
    })
    MotionGlobalConfig.skipAnimations = true
    container = document.createElement('div')
    document.body.append(container)
    root = createRoot(container)
  })

  afterEach(async () => {
    await act(async () => root.unmount())
    container.remove()
    MotionGlobalConfig.skipAnimations = skipAnimations
    vi.restoreAllMocks()
    vi.unstubAllGlobals()
  })

  async function render(component, path = '/') {
    await act(async () => root.render(createElement(MemoryRouter, { initialEntries: [path] }, component)))
  }

  async function settle() {
    await act(async () => new Promise(resolve => setTimeout(resolve, 10)))
  }

  async function click(element) {
    expect(element).toBeTruthy()
    await act(async () => element.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true, detail: 1 })))
  }

  async function type(field, value) {
    expect(field).toBeTruthy()
    const prototype = field instanceof HTMLTextAreaElement ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype
    await act(async () => {
      Object.getOwnPropertyDescriptor(prototype, 'value').set.call(field, value)
      field.dispatchEvent(new Event('input', { bubbles: true }))
    })
  }

  async function submit(form = container.querySelector('form')) {
    expect(form).toBeTruthy()
    await act(async () => form.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true })))
  }

  const buttonStarting = (text) => Array.from(container.querySelectorAll('button')).find(
    (entry) => entry.textContent.trim().startsWith(text),
  )

  function seedProject(id = 'local-1') {
    const project = generateProject({
      projectType: 'Kubernetes',
      difficulty: 'Intermediate',
      requirement: 'A React and FastAPI dashboard with PostgreSQL, deployed to Kubernetes.',
      user,
      generationMode: 'ai',
    })
    const seeded = { ...project, id }
    localStorage.setItem('opsforge_generated_projects', JSON.stringify([seeded]))
    return seeded
  }

  it('offers generated delivery workflows without selecting or running them on analysis', async () => {
    const base = '/projects/7/analysis'
    const options = [
      { file_name: 'Dockerfile', file_path: 'Dockerfile', file_type: 'docker' },
      { file_name: 'ci-cd.yml', file_path: '.github/workflows/ci-cd.yml', file_type: 'github_actions' },
    ]
    vi.spyOn(api, 'get').mockImplementation(async (path) => {
      if (path === base) return enveloped({ detected_stack: ['FastAPI'], analysis_json: {} })
      if (path === `${base}/files`) return enveloped([])
      if (path === `${base}/generate/options`) return enveloped(options)
      throw new Error(`Unexpected request: ${path}`)
    })
    const post = vi.spyOn(api, 'post').mockResolvedValue(enveloped([]))
    await render(createElement(Routes, null,
      createElement(Route, { path: '/projects/:projectId/analysis', element: createElement(ProjectAnalysis) }),
      createElement(Route, { path: '/app/generated-files', element: createElement('div', null, 'Generated output') }),
    ), '/projects/7/analysis')
    await settle()
    const docker = container.querySelector('label[aria-label="Dockerfile"] input')
    const workflow = container.querySelector('label[aria-label="ci-cd.yml"] input')
    expect(docker.checked).toBe(true)
    expect(workflow.checked).toBe(false)
    expect(post).not.toHaveBeenCalled()
    await click(workflow)
    expect(workflow.checked).toBe(true)
    await click(buttonStarting('Refresh options'))
    await settle()
    expect(container.querySelector('label[aria-label="ci-cd.yml"] input').checked).toBe(false)
    await click(buttonStarting('Generate Selected Files'))
    expect(post).toHaveBeenCalledWith('/projects/7/generate-from-analysis', {
      selected_file_paths: ['Dockerfile'], project_profile: null,
    })
  })

  it('formats relative times, absolute times and deployment types', () => {
    const now = Date.parse('2026-12-19T12:00:00Z')
    expect(relativeTime('2026-12-19T11:59:40Z', now)).toBe('just now')
    expect(relativeTime('2026-12-19T09:00:00Z', now)).toBe('3 hours ago')
    expect(relativeTime('2026-12-18T12:00:00Z', now)).toBe('yesterday')
    expect(relativeTime('not a date', now)).toBe('')
    expect(relativeTime(null, now)).toBe('')
    expect(absoluteTime('2026-12-19T12:00:00Z')).toContain('2026')
    expect(absoluteTime(undefined)).toBe('')
    expect(projectTypeLabel('gitops')).toBe('GitOps')
    expect(projectTypeLabel('docker_compose')).toBe('Docker Compose')
    expect(projectTypeLabel('service-mesh')).toBe('Service mesh')
    expect(projectTypeLabel('')).toBe('Project')
  })

  it('falls back to local projects on the dashboard and filters them by search', async () => {
    seedProject()
    vi.spyOn(api, 'get').mockRejectedValue(new Error('offline'))
    await render(createElement(UserDashboard, { user }))
    await settle()

    expect(container.querySelector('h1').textContent).toBe('Asha’s projects')
    expect(container.querySelector('.user-dashboard-projects a').getAttribute('href')).toBe('/result/local-1')
    const search = container.querySelector('input[type="search"]')
    await type(search, 'terraform-only')
    expect(container.querySelector('.ruled-panel-empty').textContent).toContain('No projects match')
    expect(container.querySelector('[role="status"]').textContent).toContain('0 of 1')
    await click(buttonStarting('Clear search'))
    expect(container.querySelectorAll('.user-dashboard-projects li')).toHaveLength(1)
  })

  it('preserves the project-first dashboard layout and ordered delivery links', async () => {
    vi.spyOn(api, 'get').mockResolvedValue(enveloped({ total_projects: 0, downloads: 0, recent_projects: [] }))
    await render(createElement(UserDashboard, { user }))
    await settle()

    const dashboard = container.querySelector('.user-dashboard')
    expect(Array.from(dashboard.children, child => child.className)).toEqual(['page-intro mb-0', 'stat-strip', 'dashboard-columns'])
    const columns = dashboard.querySelector('.dashboard-columns')
    expect(Array.from(columns.children, section => section.getAttribute('aria-labelledby'))).toEqual(['recent-projects-title', 'next-steps-title'])
    expect(columns.firstElementChild.querySelector('input[type="search"]')).toBeTruthy()
    expect(Array.from(columns.lastElementChild.querySelectorAll('ol > li > a'), link => link.getAttribute('href'))).toEqual([
      '/app/project-analysis', '/app/generated-files', '/app/connect-github', '/app/gitops',
    ])
    expect(dashboard.querySelectorAll('.stat-strip dt svg')).toHaveLength(0)
    expect(dashboard.querySelector('.dashboard-hero-flow')).toBeNull()
  })

  it('invites a first project when the dashboard is empty', async () => {
    vi.spyOn(api, 'get').mockResolvedValue(enveloped({ total_projects: 0, downloads: 0, recent_projects: [] }))
    await render(createElement(UserDashboard, { user: { ...user, name: '' } }))
    await settle()
    expect(container.querySelector('h1').textContent).toBe('Your projects')
    expect(container.querySelector('.ruled-panel-empty').textContent).toContain('No projects yet')
    expect(container.textContent).toContain('None yet')
  })

  it('walks through every section of a generated result', async () => {
    const project = seedProject()
    vi.stubGlobal('navigator', { clipboard: { writeText: vi.fn().mockResolvedValue() } })
    await render(createElement(Routes, null,
      createElement(Route, { path: '/result/:id', element: createElement(ResultPage) }),
    ), '/result/local-1')

    expect(container.querySelector('h1').textContent).toBe(project.title)
    expect(container.querySelector('dl').textContent).toContain('Files')
    for (const name of ['Features', 'Architecture', 'Tools', 'Steps', 'README', 'Downloads']) {
      await click(Array.from(container.querySelectorAll('nav[aria-label="Project sections"] button')).find(entry => entry.textContent === name))
      expect(container.querySelector('#result-section-title').textContent).toBe(name)
    }
    await click(Array.from(container.querySelectorAll('nav[aria-label="Project sections"] button')).find(entry => entry.textContent === 'Code Files'))
    const fileButtons = container.querySelectorAll('button[aria-pressed] .font-mono')
    expect(fileButtons.length).toBeGreaterThan(1)
    await click(fileButtons[1].closest('button'))
    expect(fileButtons[1].closest('button').getAttribute('aria-pressed')).toBe('true')
    await type(container.querySelector('input[aria-label="Search files"]'), 'zzz-no-match')
    expect(container.textContent).toContain('No files match that search.')
    await click(buttonStarting('Copy all'))
    expect(navigator.clipboard.writeText).toHaveBeenCalled()
  })

  it('asks for a description, fills examples and generates from a template as a guest', async () => {
    const post = vi.spyOn(api, 'post').mockResolvedValue(enveloped({}))
    await render(createElement(Routes, null,
      createElement(Route, { path: '/generate', element: createElement(GeneratorPage, { user: null }) }),
      createElement(Route, { path: '/result/:id', element: createElement('p', { id: 'result-page' }, 'Result') }),
    ), '/generate')

    expect(container.textContent).toContain('3 of 3 guest generations left')
    await submit()
    expect(container.querySelector('[role="alert"]').textContent).toContain('Describe what you want to build first')

    await click(buttonStarting('Build a React and FastAPI SaaS dashboard'))
    expect(container.querySelector('textarea').value).toContain('React and FastAPI')

    await click(buttonStarting('Start from a template'))
    expect(buttonStarting('Start from a template').getAttribute('aria-pressed')).toBe('true')
    await click(buttonStarting('Docker'))
    await click(buttonStarting('Advanced'))
    expect(buttonStarting('Docker').getAttribute('aria-pressed')).toBe('true')
    expect(container.textContent).toContain('Docker template at advanced depth')

    await submit()
    await settle()
    expect(post).toHaveBeenCalledWith('/guest/usage/increment', {}, expect.anything())
    expect(container.querySelector('#result-page')).toBeTruthy()
  })

  it('saves a signed-in generation using the workspace default environment', async () => {
    vi.spyOn(api, 'get').mockResolvedValue(enveloped({ preferences: { default_environment: 'prod' } }))
    const post = vi.spyOn(api, 'post')
      .mockResolvedValueOnce(enveloped({ id: 9 }))
      .mockResolvedValueOnce(enveloped({}))
    await render(createElement(Routes, null,
      createElement(Route, { path: '/generate', element: createElement(GeneratorPage, { user }) }),
      createElement(Route, { path: '/result/:id', element: createElement('p', { id: 'result-page' }, 'Result') }),
    ), '/generate')
    expect(container.textContent).toContain('Saved to your project history')
    await type(container.querySelector('textarea'), 'A Go API with Redis on Kubernetes')
    await submit()
    await settle()
    expect(post).toHaveBeenCalledWith('/projects', expect.objectContaining({ environment: 'prod' }))
    expect(post).toHaveBeenCalledWith('/projects/9/generate')
    expect(container.querySelector('#result-page')).toBeTruthy()
  })

  it('places password recovery immediately after the password field and before login', async () => {
    await render(createElement(AuthPage, { mode: 'login', onAuthenticated: vi.fn() }))
    const password = container.querySelector('input[name="password"]')
    const recovery = buttonStarting('Forgot your password?')
    const form = password.closest('form')
    expect(password.closest('label').nextElementSibling).toBe(recovery)
    expect(recovery.closest('form')).toBe(form)
    expect(recovery.type).toBe('button')
    expect(recovery.parentElement.nextElementSibling).toBe(form.querySelector('button[type="submit"]'))
    expect(buttonStarting('Create an account').closest('form')).toBeNull()
    await click(recovery)
    expect(container.querySelector('h1').textContent).toBe('Reset your password')
  })

  it('moves through the sign-up, verification and password reset views', async () => {
    const post = vi.spyOn(api, 'post').mockResolvedValue(enveloped({}))
    await render(createElement(AuthPage, { mode: 'signup', onAuthenticated: vi.fn() }))
    expect(container.querySelector('h1').textContent).toBe('Create your account')
    for (const [name, value] of [['name', 'Asha'], ['email', 'asha@example.com'], ['password', 'long-enough-1'], ['confirm_password', 'long-enough-1']]) {
      await type(container.querySelector(`[name="${name}"]`), value)
    }
    await submit()
    expect(post).toHaveBeenCalledWith('/auth/register', expect.objectContaining({ email: 'asha@example.com' }))
    expect(container.querySelector('h1').textContent).toBe('Verify your email')
    expect(buttonStarting('Resend code in').disabled).toBe(true)

    await click(buttonStarting('Back to log in'))
    expect(container.querySelector('h1').textContent).toBe('Log in to OpsForge')
    await click(buttonStarting('Forgot your password?'))
    expect(container.querySelector('h1').textContent).toBe('Reset your password')
    await type(container.querySelector('[name="email"]'), 'asha@example.com')
    await submit()
    expect(container.querySelector('h1').textContent).toBe('Enter your reset code')
    await type(container.querySelector('[name="code"]'), '123456')
    await submit()
    expect(container.querySelector('h1').textContent).toBe('Choose a new password')
    await type(container.querySelector('[name="password"]'), 'new-password-1')
    await type(container.querySelector('[name="confirm_password"]'), 'new-password-1')
    await submit()
    expect(container.querySelector('[role="status"]').textContent).toBe('Password updated. Log in with your new password.')
    await click(buttonStarting('Create an account'))
    expect(container.querySelector('h1').textContent).toBe('Create your account')
  })

  it('lists users and disables an active account', async () => {
    vi.spyOn(api, 'get').mockResolvedValue(enveloped([
      { id: 12, name: 'Rohan', email: 'rohan@example.com', role: 'USER', is_active: true, created_at: hoursAgo(5) },
      { id: 13, name: 'Mina', email: 'mina@example.com', role: 'ADMIN', is_active: false },
    ]))
    const patch = vi.spyOn(api, 'patch').mockResolvedValue(enveloped({}))
    await render(createElement(UserManagement))
    await settle()
    expect(container.querySelector('.page-description').textContent).toContain('2 registered, 1 active.')
    const disable = container.querySelector('table button[aria-label="Disable Rohan"]')
    await click(disable)
    expect(patch).toHaveBeenCalledWith('/admin/users/12/disable')
    expect(container.querySelector('table button[aria-label="Disable Mina"]').disabled).toBe(true)
  })

  it('reports admin pages that cannot load', async () => {
    vi.spyOn(api, 'get').mockRejectedValue(new Error('offline'))
    for (const page of [UserManagement, AdminProjects, AdminAuditLogs, SystemUsage]) {
      await render(createElement(page))
      await settle()
      expect(container.querySelector('[role="status"]')).toBeTruthy()
    }
  })

  it('shows platform usage, projects and audit events from the admin APIs', async () => {
    vi.spyOn(api, 'get').mockImplementation(async (path) => {
      if (path === '/admin/system-usage') {
        return enveloped({ guest_generations: 4, registered_generations: 6, total_downloads: 12, suspicious_usage: [
          { project_id: 1, project_name: 'checkout-api', owner_id: 11, downloads: 9 },
          { project_id: 2, project_name: 'photo-gallery', owner_id: 11, downloads: 2 },
        ] })
      }
      if (path === '/admin/projects') {
        return enveloped([
          { id: 1, name: 'checkout-api', owner_id: 11, deployment_type: 'gitops', environment: 'dev', namespace: 'opsforge', github_repo_url: 'https://github.com/asha/checkout-api.git', created_at: hoursAgo(3) },
          { id: 2, name: 'photo-gallery', owner_id: 11, deployment_type: 'docker', environment: 'prod', namespace: 'web', github_repo_url: null },
        ])
      }
      return enveloped([
        { id: 1, created_at: hoursAgo(1), user_id: 11, action: 'GitHub push', resource_type: 'project', resource_id: 7, status: 'success', ip_address: '10.0.4.18' },
        { id: 2, created_at: hoursAgo(2), user_id: null, action: 'Login', status: 'failed' },
      ])
    })

    await render(createElement(SystemUsage))
    await settle()
    expect(Array.from(container.querySelectorAll('.dashboard-metric-value'), node => node.textContent)).toEqual(['4', '6', '12'])
    expect(container.querySelector('table').textContent).toContain('9, high volume')

    await render(createElement(AdminProjects))
    await settle()
    expect(container.querySelector('table a').textContent).toContain('asha/checkout-api')
    expect(container.querySelector('table').textContent).toContain('Not connected')

    await render(createElement(AdminAuditLogs))
    await settle()
    expect(container.querySelector('table').textContent).toContain('System')
    expect(container.querySelector('table').textContent).toContain('failed')
  })

  it('shows profile details and logs out', async () => {
    const onLogout = vi.fn()
    await render(createElement(Profile, { user, onLogout }))
    expect(container.querySelector('h1').textContent).toBe('Asha Karki')
    expect(container.querySelector('dl').textContent).toContain('Projects, delivery and operations')
    await click(buttonStarting('Log out'))
    expect(onLogout).toHaveBeenCalledOnce()

    await render(createElement(Profile, { user: { ...user, role: 'ADMIN', created_at: null }, onLogout }))
    expect(container.querySelector('dl').textContent).toContain('Platform admin')
    expect(container.querySelector('a[href="/app/connect-github"]')).toBeNull()
  })

  it('summarizes overview, monitoring and Kubernetes data in stat strips', async () => {
    vi.spyOn(api, 'get').mockImplementation(async (path) => {
      if (path === '/monitoring/overview') return enveloped({ mode: 'api', cpu_usage: 41, memory_usage: 63, request_rate: 120, active_alerts: 2, api_latency_ms: 85 })
      if (path === '/projects') return enveloped([{ id: 7, name: 'checkout-api', deployment_type: 'gitops', environment: 'dev', namespace: 'opsforge' }])
      return enveloped([])
    })

    await render(createElement(Overview))
    await settle()
    expect(container.querySelector('h1').textContent).toBe('Overview')
    expect(container.querySelectorAll('.stat-strip')).toHaveLength(2)
    expect(container.textContent).toContain('Latest: checkout-api')

    await render(createElement(Monitoring, { user: { role: 'ADMIN' } }))
    await settle()
    await click(buttonStarting('Cluster overview'))
    await settle()
    expect(Array.from(container.querySelectorAll('.dashboard-metric-value'), node => node.textContent)).toEqual(['41%', '63%', '120', '2'])

    await render(createElement(Kubernetes))
    await settle()
    expect(container.querySelector('h1').textContent).toBe('Kubernetes')
    expect(container.querySelector('.stat-strip').getAttribute('aria-label')).toBe('Cluster resources')
    expect(buttonStarting('Analyze cluster incidents')).toBeTruthy()
  })
})
