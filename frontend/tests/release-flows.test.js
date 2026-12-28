// @vitest-environment happy-dom

import { act, createElement } from 'react'
import { createRoot } from 'react-dom/client'
import { MotionGlobalConfig } from 'framer-motion'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { AppNav } from '../src/components/layout/AppNav'
import { WorkspaceLayout } from '../src/components/layout/Sidebar'
import { Button, ButtonLink } from '../src/components/ui/Button'
import { Modal } from '../src/components/ui/Modal'
import { navigationPath } from '../src/config/navigation'
import Incidents from '../src/pages/Incidents'
import Infrastructure from '../src/pages/Infrastructure'
import AdminDashboard from '../src/pages/saas/AdminDashboard'
import LandingPage from '../src/pages/saas/LandingPage'
import ResultPage from '../src/pages/saas/ResultPage'
import UserDashboard from '../src/pages/saas/UserDashboard'
import { api, apiErrorMessage } from '../src/services/api'
import GeneratedFiles from '../src/pages/GeneratedFiles'
import GitHubPush from '../src/pages/GitHubPush'
import GeneratedFilePreview from '../src/pages/GeneratedFilePreview'
import App from '../src/App'
import Deployments from '../src/pages/Deployments'
import Projects from '../src/pages/Projects'
import GitOps from '../src/pages/GitOps'
import Logs from '../src/pages/Logs'
import AuthPage from '../src/pages/saas/AuthPage'

const user = { id: 11, role: 'USER', name: 'Test Operator' }
const demoIncident = {
  id: 7,
  title: 'Checkout unavailable',
  affected_service: 'checkout',
  severity: 'high',
  status: 'open',
  created_at: '2026-12-04T12:00:00Z',
}

const enveloped = (data) => ({ data: { data } })
const pushPath = '/app/projects/7/github/push'
const pushEndpoint = '/projects/7/github/push-generated-files'
const repository = 'https://github.com/org/source-repo'
const pushTarget = {
  project_name: 'Test project', environment: 'staging', file_count: 2,
  github_repo_url: repository, branch_name: 'main',
}

describe('release workspace flows', () => {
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
    vi.useRealTimers()
    vi.restoreAllMocks()
    vi.unstubAllGlobals()
  })

  async function render(component, path = '/') {
    await act(async () => root.render(
      createElement(MemoryRouter, { initialEntries: [path] }, component),
    ))
  }

  async function click(element, detail = 1) {
    expect(element).toBeTruthy()
    await act(async () => element.dispatchEvent(new MouseEvent('click', {
      bubbles: true, cancelable: true, detail,
    })))
  }

  async function changeField(name, value) {
    const field = container.querySelector(`[name="${name}"]`)
    expect(field).toBeTruthy()
    await act(async () => {
      if (field instanceof HTMLSelectElement) {
        field.value = value
        field.dispatchEvent(new Event('change', { bubbles: true }))
      } else {
        Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(field, value)
        field.dispatchEvent(new Event('input', { bubbles: true }))
      }
    })
  }

  async function submitForm(form = container.querySelector('form')) {
    expect(form).toBeTruthy()
    await act(async () => form.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true })))
  }

  async function renderPushFrom(component, route, initialPath = route) {
    await render(createElement(Routes, null,
      createElement(Route, { path: route, element: component }),
      createElement(Route, { path: '/app/projects/:projectId/github/push', element: createElement(GitHubPush) }),
    ), initialPath)
  }

  const button = (name) => Array.from(container.querySelectorAll('button')).find(
    (entry) => entry.getAttribute('aria-label') === name || entry.textContent.trim() === name,
  )

  function recordDownloads() {
    const filenames = []
    vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:local-preview')
    const revoke = vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => {})
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function () {
      expect(this.isConnected).toBe(true)
      filenames.push(this.download)
    })
    return { filenames, revoke }
  }

  it('forwards pointer events and locks pending actions until they settle', async () => {
    let finish
    const action = vi.fn(() => new Promise((resolve) => { finish = resolve }))
    const onPointerDown = vi.fn()
    await render(createElement(Button, { onClick: action, onPointerDown }, 'Generate'))

    const target = button('Generate')
    expect(target.className).toContain('forge-button--primary')
    target.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, isPrimary: true, button: 0 }))
    expect(onPointerDown).toHaveBeenCalledOnce()

    await click(target, 0)
    expect(action).toHaveBeenCalledOnce()
    expect(target.disabled).toBe(true)
    expect(target.getAttribute('aria-busy')).toBe('true')
    expect(target.querySelector('.forge-button-spinner')).toBeTruthy()
    await click(target, 0)
    expect(action).toHaveBeenCalledOnce()

    await act(async () => finish())
    expect(target.disabled).toBe(false)
    expect(target.hasAttribute('aria-busy')).toBe(false)
  })

  it('keeps button links usable as plain links', async () => {
    const open = vi.fn(event => event.preventDefault())
    await render(createElement(ButtonLink, { to: '/generate', onClick: open, variant: 'secondary' }, 'Generate'))
    const link = container.querySelector('a')
    expect(link.getAttribute('href')).toBe('/generate')
    expect(link.className).toContain('forge-button--secondary')

    await click(link, 0)
    expect(open).toHaveBeenCalledOnce()
  })

  it('opens a diagnostics drawer and passes keyboard dismissal to its caller', async () => {
    const onClose = vi.fn()

    await render(createElement(Modal, { open: true, drawer: true, title: 'Pod logs', onClose }, 'Runtime output'))
    const dialog = container.querySelector('dialog')
    expect(dialog.open).toBe(true)
    expect(dialog.classList.contains('forge-dialog-drawer')).toBe(true)
    expect(dialog.textContent).toContain('Runtime output')

    const cancel = new Event('cancel', { bubbles: true, cancelable: true })
    await act(async () => dialog.dispatchEvent(cancel))
    expect(onClose).toHaveBeenCalledOnce()
    expect(cancel.defaultPrevented).toBe(true)

    await render(createElement(Modal, { open: false, title: 'Pod logs', onClose }))
    expect(dialog.open).toBe(false)
  })

  it('normalizes workspace paths and closes the mobile menu after navigation', async () => {
    expect(navigationPath('/APP/PROJECTS///')).toBe('/app/projects')
    expect(navigationPath('///')).toBe('/')
    await render(createElement(WorkspaceLayout, { user }, 'Project workspace'), '/app/projects')

    const desktop = container.querySelector('aside')
    expect(desktop.querySelector('a[aria-current="page"]').textContent).toBe('Projects')
    expect(desktop.querySelector('a[href="/profile"]').textContent).toContain('Test Operator')
    expect(desktop.querySelectorAll('a[href="/app/opsmind"]')).toHaveLength(1)
    expect(desktop.querySelector('a[href="/app/ai-assistant"]')).toBeNull()
    await click(button('Open navigation'))

    const drawer = container.querySelector('dialog')
    expect(drawer.open).toBe(true)
    await click(drawer.querySelector('a[href="/app/logs"]'))
    expect(drawer.open).toBe(false)
    expect(desktop.querySelector('a[aria-current="page"]').textContent).toBe('Logs')
    expect(container.querySelector('.workspace-breadcrumb [aria-current]').textContent).toBe('Logs')
  })

  it('shows administrators their own navigation and dashboard shortcut', async () => {
    const admin = { ...user, role: 'ADMIN' }
    await render(createElement(WorkspaceLayout, { user: admin }, 'Platform workspace'), '/admin/dashboard')
    expect(container.querySelector('aside nav').getAttribute('aria-label')).toBe('Admin navigation')
    expect(container.querySelector('aside').textContent).toContain('Platform management')
    expect(container.querySelector('.workspace-new-project')).toBeNull()
  })

  it('loads incident details and reports analysis, resolution, and healing requests', async () => {
    vi.spyOn(api, 'get').mockResolvedValue(enveloped([
      demoIncident,
      { ...demoIncident, id: 8, title: 'Worker lag' },
    ]))
    const post = vi.spyOn(api, 'post')
      .mockResolvedValueOnce(enveloped({ root_cause: 'Connection pool limit' }))
      .mockResolvedValueOnce(enveloped({ status: 'resolved' }))
      .mockResolvedValueOnce(enveloped({ id: 21, parameters: { workload: 'checkout' }, requires_admin_approval: false }))
      .mockResolvedValueOnce(enveloped({ id: 22, parameters: { revision: 'a'.repeat(40) }, requires_admin_approval: true }))
      .mockRejectedValueOnce(new Error('Unavailable'))
      .mockRejectedValueOnce({ response: { data: { error_code: 'INCIDENT_TARGET_UNKNOWN' } } })
    const feedback = () => container.querySelector('.incident-feedback')

    await render(createElement(Incidents))
    await click(container.querySelectorAll('.incident-queue-row')[1])
    expect(container.querySelector('#incident-detail h2').textContent).toBe('Worker lag')
    await click(container.querySelector('.incident-queue-row'))

    await click(button('Analyze with AI'))
    expect(post).toHaveBeenNthCalledWith(1, '/incidents/7/analyze')
    expect(container.querySelector('.incident-detail-body').textContent).toContain('Connection pool limit')
    expect(feedback().querySelector('a')).toBeNull()

    await click(button('Resolve'))
    expect(container.querySelector('#incident-detail .incident-status').textContent).toBe('resolved')

    await click(button('Restart'))
    expect(post).toHaveBeenNthCalledWith(3, '/incidents/7/restart')
    expect(feedback().textContent).toContain('Restart of checkout recorded as request #21. Execute it')
    expect(feedback().querySelector('a').getAttribute('href')).toBe('/app/healing-actions')

    await click(button('Rollback'))
    expect(feedback().textContent).toContain('Rollback to aaaaaaaaaaaa recorded as request #22. An administrator must approve it')

    await click(button('Rollback'))
    expect(feedback().textContent).toBe('Could not rollback incident.')
    await click(button('Restart'))
    expect(feedback().textContent).toContain('This incident does not name a deployment.')
  })

  it('shows an error instead of made-up incidents and loads them on Retry', async () => {
    const get = vi.spyOn(api, 'get').mockRejectedValue(new Error('private diagnostic'))
    await render(createElement(Incidents))
    expect(container.querySelector('[role="alert"]').textContent).toBe('Could not load incidents.')
    expect(button('Analyze with AI')).toBeUndefined()
    expect(container.textContent).not.toContain('No incidents to review.')
    expect(container.textContent).not.toContain('private diagnostic')
    get.mockResolvedValue(enveloped([demoIncident]))
    await click(button('Retry'))
    expect(container.querySelector('[role="alert"]')).toBeNull()
    expect(container.querySelector('#incident-detail-title').textContent).toBe(demoIncident.title)
  })

  it.each([true, false])('keeps investigation incident history project-scoped (available: %s)', async available => {
    window.history.replaceState(null, '', '/app/incidents?project=7')
    try {
      const get = vi.spyOn(api, 'get')
      if (available) {
        get.mockResolvedValue(enveloped([
          { ...demoIncident, project_id: 7 },
          { ...demoIncident, id: 8, project_id: 8, title: 'Foreign record' },
        ]))
      } else {
        get.mockRejectedValue(new Error('Unavailable'))
      }
      await render(createElement(Incidents))
      expect(container.textContent).not.toContain('Foreign record')
      expect(container.textContent).toContain(available ? demoIncident.title : 'Could not load incidents.')
    } finally {
      window.history.replaceState(null, '', '/')
    }
  })

  it.each([8, 99])('selects only the requested GitOps project (%s)', async requested => {
    window.history.replaceState(null, '', '/app/gitops?project=' + requested)
    try {
      const get = vi.spyOn(api, 'get').mockImplementation(async path => {
        if (path === '/projects') return enveloped([{ id: 7, name: 'Other' }, { id: 8, name: 'Billing' }])
        if (path === '/gitops/applications') return enveloped({ items: [], mode: 'argocd_api' })
        if (path.endsWith('/status')) return enveloped({ registered: true, app_name: 'billing', sync_status: 'Synced' })
        return enveloped([])
      })
      await render(createElement(GitOps))
      await act(async () => new Promise(resolve => setTimeout(resolve, 10)))
      expect(get.mock.calls.filter(([path]) => path.endsWith('/status'))).toEqual(
        requested === 8 ? [['/projects/8/gitops/status']] : [],
      )
    } finally {
      window.history.replaceState(null, '', '/')
    }
  })

  it('shows Terraform templates returned by the API', async () => {
    vi.spyOn(api, 'get').mockImplementation(async path => enveloped(
      path.endsWith('/templates') ? [
        { id: 'aws_network', name: 'AWS network', content: 'module "network" {}' },
      ] : path.endsWith('/aws-connection') ? {
        enabled: false, external_id: 'external-id', connection: null, default_region: 'us-east-1',
      } : { plan: null },
    ))
    await render(createElement(Infrastructure))
    expect(container.querySelector('option[value="aws_network"]').textContent).toContain('AWS network')
    expect(container.querySelector('pre').textContent).toBe('module "network" {}')
    expect(container.textContent).toContain('Terraform Template Preview')
    expect(container.textContent).toContain('Live AWS access is disabled')
  })

  it('does not fabricate a plan when Terraform templates cannot load', async () => {
    vi.spyOn(api, 'get').mockRejectedValue(new Error('Unavailable'))
    await render(createElement(Infrastructure))
    expect(container.querySelectorAll('[role="alert"]').length).toBe(3)
    expect(container.querySelector('pre')).toBeNull()
    expect(container.textContent).not.toContain('Sample plan')
  })

  it('renders workspace metrics and activity from the corresponding dashboard APIs', async () => {
    const generatedAt = new Date(Date.now() - 2 * 3600 * 1000).toISOString()
    vi.spyOn(api, 'get')
      .mockResolvedValueOnce(enveloped({
        total_projects: 2,
        downloads: 1,
        recent_projects: [{ id: 5, name: 'checkout-api', title: 'Checkout Api', project_type: 'gitops', created_at: generatedAt, downloads: 1 }],
      }))
      .mockResolvedValueOnce(enveloped([{ id: 11, is_active: true }, { id: 12, is_active: false }]))
      .mockResolvedValueOnce(enveloped({
        total_users: 2,
        active_users: 1,
        total_projects: 8,
        most_used_project_types: [{ type: 'kubernetes', count: 5 }, { type: 'gitops', count: 3 }],
        activity: [{ label: 'Staging project generated', time: generatedAt, project_id: 5 }],
      }))

    await render(createElement(UserDashboard, { user }))
    expect(container.querySelector('h1').textContent).toBe('Test’s projects')
    expect(container.querySelector('.dashboard-metric-value').textContent).toBe('2')
    const project = container.querySelector('.user-dashboard-projects a')
    expect(project.getAttribute('href')).toBe('/app/projects/5/analysis')
    expect(project.textContent).toContain('GitOps')
    expect(project.textContent).toContain('2 hours ago')
    expect(container.textContent).not.toContain('Sample')

    await render(createElement(AdminDashboard))
    expect(container.querySelector('h1').textContent).toBe('Platform overview')
    expect(Array.from(container.querySelectorAll('.dashboard-metric-value'), (node) => node.textContent)).toEqual(['2', '8', '0', '1'])
    const activity = container.querySelector('.dashboard-activity')
    expect(activity.textContent).toContain('Staging project generated')
    expect(activity.querySelector('time').getAttribute('datetime')).toBe(generatedAt)
    expect(container.querySelector('.bar-list').textContent).toContain('Kubernetes5')
    expect(container.textContent).not.toContain('Sample')
  })

  it('handles an unavailable generated result and keeps the generator link usable', async () => {
    const get = vi.spyOn(api, 'get').mockRejectedValue(new Error('Internal upstream diagnostic'))

    await render(createElement(Routes, null,
      createElement(Route, { path: '/result/:id', element: createElement(ResultPage) }),
    ), '/result/backend-7')

    expect(get).toHaveBeenCalledWith('/projects/7/result')
    expect(container.querySelector('h1').textContent).toBe('Project unavailable')
    expect(container.querySelector('[role="alert"]').textContent).toBe('Could not load the generated project.')
    expect(container.querySelector('a[href="/generate"]').textContent).toBe('Generate a project')
  })

  it.each(['/app/ai-assistant', '/app/chatbot'])('redirects %s to OpsMind and preserves project context', async (legacyPath) => {
    localStorage.setItem('opsforge_user', JSON.stringify(user))
    const context = '?project=7&source=incidents&record=8'
    const get = vi.spyOn(api, 'get').mockResolvedValue(enveloped({ enabled: false }))
    window.history.replaceState({}, '', legacyPath + context)
    try {
      await act(async () => root.render(createElement(App)))
      await act(async () => vi.dynamicImportSettled())
      expect(window.location.pathname).toBe('/app/opsmind')
      expect(window.location.search).toBe(context)
      expect(container.querySelector('h1').textContent).toBe('OpsMind')
      expect(container.textContent).not.toContain('Sample review')
      expect(get).toHaveBeenCalledWith('/opsmind/capabilities')
      expect(document.title).toBe('OpsMind – OpsForge')
    } finally {
      window.history.replaceState({}, '', '/')
    }
  })

  it('keeps the legacy AI Assistant URL protected', async () => {
    const get = vi.spyOn(api, 'get')
    window.history.replaceState({}, '', '/app/ai-assistant')
    try {
      await act(async () => root.render(createElement(App)))
      expect(container.querySelector('h1').textContent).toBe('Sign in to continue')
      expect(get).not.toHaveBeenCalled()
    } finally {
      window.history.replaceState({}, '', '/')
    }
  })

  it('shows an explicit not-found page for an unknown URL', async () => {
    window.history.replaceState({}, '', '/unmatched-route')
    await act(async () => root.render(createElement(App)))
    expect(container.querySelector('h1').textContent).toBe('Page not found')
    expect(container.querySelector('a[href="/"]').textContent).toBeTruthy()
    expect(document.title).toBe('Page not found – OpsForge')
    window.history.replaceState({}, '', '/')
  })

  it('only returns allowlisted API error messages', () => {
    expect(apiErrorMessage({ response: { data: { error_code: 'FORBIDDEN', message: 'internal detail' } } })).toBe('Access denied.')
    expect(apiErrorMessage({ response: { data: { error_code: 'UNKNOWN', message: 'internal detail' } } }, 'Safe fallback')).toBe('Safe fallback')
    expect(apiErrorMessage(new Error('internal detail'))).toBe('Request failed')
  })

  it('opens the push review from Generated Files and waits for an explicit branch', async () => {
    const file = { id: 29, file_name: 'README.md', file_path: 'README.md', file_type: 'docs', content: '# Example' }
    vi.spyOn(api, 'get')
      .mockResolvedValueOnce(enveloped([{ id: 7, name: 'Test project' }]))
      .mockResolvedValueOnce(enveloped([file]))
      .mockResolvedValueOnce(enveloped(pushTarget))
      .mockResolvedValueOnce(enveloped({ repo_url: repository, branches: ['main', 'release/candidate'], next_page: null }))
    const post = vi.spyOn(api, 'post').mockResolvedValue(enveloped({ files_pushed: 2, repo_url: repository, branch: 'release/candidate' }))
    await renderPushFrom(createElement(GeneratedFiles), '/app/generated-files')
    await click(Array.from(container.querySelectorAll('button')).find(entry => entry.textContent.includes('Open files')))
    await click(button('Push to GitHub'))
    expect(container.querySelector('h1').textContent).toBe('Push to GitHub')
    expect(container.textContent).toContain('staging')
    expect(container.textContent).toContain('org/source-repo')
    expect(button('Push files').disabled).toBe(true)
    await submitForm()
    expect(post).not.toHaveBeenCalled()

    await changeField('target_branch', 'branch:release/candidate')
    await submitForm()
    expect(container.textContent).toContain('Pushed 2 files to org/source-repo on release/candidate.')
    expect(container.textContent).toContain('File push status is not CI status.')
    expect(container.querySelector(`a[href="${repository}/actions"]`)).toBeTruthy()
    expect(post.mock.calls).toEqual([[pushEndpoint, { github_repo_url: repository, branch_name: 'release/candidate' }]])
  })

  it('selects a paginated base branch and creates the new branch only on confirmation', async () => {
    const get = vi.spyOn(api, 'get')
      .mockResolvedValueOnce(enveloped(pushTarget))
      .mockResolvedValueOnce(enveloped({ repo_url: repository, branches: ['main'], next_page: 2 }))
      .mockResolvedValueOnce(enveloped({ repo_url: repository, branches: ['release/base'], next_page: null }))
    const post = vi.spyOn(api, 'post')
      .mockRejectedValueOnce({ response: { data: { error_code: 'GITHUB_BRANCH_EXISTS' } } })
      .mockResolvedValueOnce(enveloped({ files_pushed: 2, repo_url: repository, branch: 'opsforge/config-v2' }))
    await renderPushFrom(null, '/app/projects', pushPath)
    await click(button('Load more branches'))
    expect(get.mock.lastCall[1].params.page).toBe(2)
    await changeField('target_branch', 'new')
    await changeField('new_branch_name', 'opsforge/config')
    await submitForm()
    expect(post).not.toHaveBeenCalled()
    await changeField('base_branch', 'release/base')
    await submitForm()
    expect(container.querySelector('[role="alert"]').textContent).toContain('That branch already exists')
    expect(container.querySelector('[name="new_branch_name"]').value).toBe('opsforge/config')
    await changeField('new_branch_name', 'opsforge/config-v2')
    await submitForm()
    expect(container.querySelector(`a[href="${repository}/tree/opsforge/config-v2"]`)).toBeTruthy()
    expect(post.mock.calls).toEqual([
      [pushEndpoint, { github_repo_url: repository, branch_name: 'release/base', new_branch_name: 'opsforge/config' }],
      [pushEndpoint, { github_repo_url: repository, branch_name: 'release/base', new_branch_name: 'opsforge/config-v2' }],
    ])
  })

  it('loads branches for an existing repository URL when a project has no link', async () => {
    const get = vi.spyOn(api, 'get')
      .mockResolvedValueOnce(enveloped([{ id: 7, name: 'Test project' }]))
      .mockResolvedValueOnce(enveloped({ ...pushTarget, github_repo_url: null, branch_name: null }))
      .mockRejectedValueOnce({ response: { data: { error_code: 'GITHUB_REPO_INVALID' } } })
      .mockResolvedValueOnce(enveloped({ repo_url: repository, branches: ['trunk'], next_page: null }))
    const post = vi.spyOn(api, 'post').mockResolvedValue(enveloped({ files_pushed: 2, repo_url: repository, branch: 'trunk' }))
    await renderPushFrom(createElement(Projects, { user }), '/app/projects')
    await click(button('Push'))
    await changeField('github_repo_url', 'https://example.com/wrong')
    await submitForm()
    expect(container.textContent).toContain('Enter a URL like')
    await changeField('github_repo_url', repository)
    await submitForm()
    expect(get.mock.lastCall[1].params.github_repo_url).toBe(repository)
    expect(post).not.toHaveBeenCalled()
    await changeField('target_branch', 'branch:trunk')
    await submitForm(container.querySelector('select[name="target_branch"]').form)
    expect(post.mock.calls).toEqual([[pushEndpoint, { github_repo_url: repository, branch_name: 'trunk' }]])
  })

  it('previews, copies, downloads, and regenerates generated files from one action group', async () => {
    vi.useFakeTimers()
    const clipboard = vi.spyOn(navigator.clipboard, 'writeText').mockResolvedValue(undefined)
    const { filenames, revoke } = recordDownloads()
    const readme = { id: 29, file_name: 'README.md', file_path: 'README.md', file_type: 'docs' }
    const config = { id: 30, file_name: '.env.example', file_path: '.env.example', file_type: 'env', content: '' }
    const placeholder = { file_name: 'Pending', file_type: 'other' }
    const blob = new Blob(['text'])
    const get = vi.spyOn(api, 'get').mockImplementation(async path => {
      if (path === '/projects') return enveloped([{ id: 7, name: 'Example' }])
      if (path === '/projects/7/generated-files') return enveloped([readme, config, placeholder])
      if (path === '/generated-files/29') return enveloped({ ...readme, content: '# Example' })
      if (path.endsWith('/download')) return { data: blob }
      if (path.endsWith('/zip')) return { data: blob, headers: { 'content-disposition': 'attachment; filename="example.zip"' } }
      throw new Error('Unexpected endpoint')
    })
    const post = vi.spyOn(api, 'post').mockResolvedValue(enveloped({}))
    await render(createElement(GeneratedFiles))
    await click(Array.from(container.querySelectorAll('button')).find(entry => entry.textContent.includes('Open files')))
    const group = name => container.querySelector('fieldset[aria-label="Actions for ' + name + '"]')
    const action = (name, label) => Array.from(group(name).querySelectorAll('button')).find(
      entry => entry.textContent.trim() === label,
    )
    expect(group('README.md').querySelector('a').getAttribute('href')).toBe('/app/generated-files/29')
    expect(action('Pending', 'Preview').disabled).toBe(true)
    get.mockClear()
    await click(action('README.md', 'Copy'))
    expect(clipboard).toHaveBeenLastCalledWith('# Example')
    expect(get).not.toHaveBeenCalled()
    expect(action('README.md', 'Copied')).toBeTruthy()
    await act(async () => vi.advanceTimersByTimeAsync(300))
    await click(action('.env.example', 'Copy'))
    expect(clipboard).toHaveBeenLastCalledWith('')
    await act(async () => vi.advanceTimersByTimeAsync(1500))
    expect(action('.env.example', 'Copied')).toBeTruthy()
    await act(async () => vi.advanceTimersByTimeAsync(300))
    expect(action('.env.example', 'Copy')).toBeTruthy()
    clipboard.mockRejectedValueOnce(new Error('Clipboard denied'))
    await click(action('README.md', 'Copy'))
    expect(container.textContent).toContain('Could not copy file content')

    await click(action('README.md', 'Download'))
    await click(button('Download ZIP'))
    expect(filenames).toEqual(['README.md', 'example.zip'])
    expect(container.querySelector('a[download]')).toBeNull()
    expect(revoke).not.toHaveBeenCalled()
    await act(async () => vi.advanceTimersByTimeAsync(1000))
    expect(revoke).toHaveBeenCalledWith('blob:local-preview')
    await click(action('README.md', 'Regenerate'))
    expect(post).toHaveBeenCalledWith('/projects/7/regenerate-file', { file_path: 'README.md' })
    expect(container.textContent).toContain('Regenerated README.md')
  })

  it('copies and downloads from the standalone file preview and reports a denied clipboard', async () => {
    vi.useFakeTimers()
    const { filenames } = recordDownloads()
    const clipboard = vi.spyOn(navigator.clipboard, 'writeText').mockResolvedValue(undefined)
    vi.spyOn(api, 'get').mockImplementation(async path => path.endsWith('/download')
      ? { data: new Blob(['config']) }
      : enveloped({ id: 29, file_name: 'app.yml', file_path: 'k8s/app.yml', file_type: 'kubernetes', content: 'kind: Service' }))
    await render(createElement(Routes, null,
      createElement(Route, { path: '/app/generated-files/:fileId', element: createElement(GeneratedFilePreview) }),
    ), '/app/generated-files/29')
    expect(container.querySelector('fieldset a').getAttribute('href')).toBe('/app/generated-files')
    await click(button('Copy'))
    expect(clipboard).toHaveBeenCalledWith('kind: Service')
    expect(button('Copied')).toBeTruthy()
    await act(async () => vi.advanceTimersByTimeAsync(1800))
    clipboard.mockRejectedValueOnce(new Error('Clipboard denied'))
    await click(button('Copy'))
    expect(container.querySelector('[role="alert"]').textContent).toBe('Could not copy file content')
    await click(button('Download'))
    expect(filenames).toEqual(['app.yml'])
  })

  it('keeps deployment errors generic', async () => {
    const get = vi.spyOn(api, 'get').mockRejectedValue(new Error('internal diagnostic'))
    vi.spyOn(api, 'post').mockRejectedValue(new Error('internal diagnostic'))
    await render(createElement(Deployments))
    expect(get).toHaveBeenCalledWith('/projects')
    expect(container.textContent).toContain('Could not load deployments')
    expect(button('Check rollout')).toBeFalsy()
    expect(api.post).not.toHaveBeenCalled()
    expect(container.textContent).not.toContain('internal diagnostic')
    get.mockImplementation(async path => enveloped(path === '/projects' ? [{ id: 7, name: 'Test project' }] : [{ id: 21, image_name: 'app', image_tag: 'latest', environment: 'dev', status: 'running' }]))
    await render(createElement(Deployments, { key: 'retry' }))
    await click(button('Check rollout'))
    expect(container.textContent).toContain('Could not refresh deployment')
    expect(container.textContent).not.toContain('internal diagnostic')
  })

  it('keeps project operations safe on upstream errors', async () => {
    const get = vi.spyOn(api, 'get').mockResolvedValue(enveloped([{ id: 7, name: 'Test project', stack: 'Node', environment: 'dev' }]))
    const post = vi.spyOn(api, 'post')
    vi.spyOn(api, 'delete').mockRejectedValue(new Error('internal diagnostic'))
    vi.stubGlobal('confirm', vi.fn(() => true))
    await render(createElement(Projects, { user }))
    post.mockRejectedValueOnce(new Error('internal diagnostic'))
    await click(button('Deploy'))
    expect(container.textContent).toContain('Could not trigger deployment')
    await click(button('Delete'))
    expect(container.textContent).toContain('Could not delete project')
    expect(container.textContent).not.toContain('internal diagnostic')
    get.mockRejectedValue(new Error('internal diagnostic'))
    await render(createElement(Projects, { user: { ...user } }))
    expect(container.textContent).toContain('Could not load backend projects')
  })

  it('does not disclose GitOps integration diagnostics', async () => {
    vi.spyOn(api, 'get').mockImplementation(async path => {
      if (path === '/projects') return enveloped([{ id: 7, name: 'Test project' }])
      if (path === '/gitops/applications') return enveloped({ items: [], mode: 'fallback', error: 'internal diagnostic' })
      if (path.endsWith('/status')) return enveloped({ registered: true, app_name: 'test', sync_status: 'Unknown' })
      return enveloped([])
    })
    const post = vi.spyOn(api, 'post')
    await render(createElement(GitOps))
    await act(async () => new Promise(resolve => setTimeout(resolve, 10)))
    expect(container.textContent).toContain('Showing fallback GitOps data.')
    post.mockResolvedValueOnce(enveloped({ status: 'failed', message: 'internal diagnostic' }))
    await click(button('Sync'))
    expect(container.textContent).toContain('Sync unavailable')
    post.mockResolvedValueOnce(enveloped({ status: 'pending', message: 'internal diagnostic' }))
    await click(button('Sync'))
    expect(container.textContent).toContain('Sync requested')
    post.mockResolvedValueOnce(enveloped({ status: 'failed', message: 'internal diagnostic' }))
    await click(button('Refresh app'))
    expect(post).toHaveBeenCalledWith('/projects/7/gitops/refresh')
    expect(container.textContent).not.toContain('internal diagnostic')
  })

  it('registers a linked project only after asking for confirmation', async () => {
    let registered = false
    vi.spyOn(api, 'get').mockImplementation(async path => {
      if (path === '/projects') return enveloped([{ id: 7, name: 'shop', deployment_type: 'helm', github_repo_url: repository }])
      if (path === '/gitops/applications') return enveloped({ items: [], mode: 'argocd_api' })
      if (path.endsWith('/status')) return enveloped({ registered, app_name: 'shop-dev', sync_status: registered ? 'Synced' : 'pending' })
      return enveloped([])
    })
    const confirm = vi.fn().mockReturnValueOnce(false).mockReturnValueOnce(true)
    vi.stubGlobal('confirm', confirm)
    const post = vi.spyOn(api, 'post').mockImplementation(async () => {
      registered = true
      return enveloped({ status: 'created' })
    })
    await render(createElement(GitOps))
    await act(async () => new Promise(resolve => setTimeout(resolve, 10)))
    expect(button('Sync').disabled).toBe(true)
    await click(button('Register application'))
    expect(post).not.toHaveBeenCalled()
    await click(button('Register application'))
    expect(confirm).toHaveBeenCalledTimes(2)
    expect(post).toHaveBeenCalledWith('/projects/7/gitops/application', null, { params: { path: 'helm' } })
    expect(button('Sync').disabled).toBe(false)
  })

  it('previews an observed revision and creates a rollback PR only after confirmation', async () => {
    const revision = 'a'.repeat(40)
    const head = 'b'.repeat(40)
    const preview = { revision, head, path: 'k8s', branch: 'main', repository, changes: [{ path: 'k8s/deploy.yaml', change: 'modified' }] }
    const get = vi.spyOn(api, 'get').mockImplementation(async path => {
      if (path === '/projects') return enveloped([{ id: 7, name: 'shop', github_repo_url: repository }])
      if (path === '/gitops/applications') return enveloped({ items: [], mode: 'argocd_api' })
      if (path.endsWith('/status')) return enveloped({ registered: true, scope_type: 'isolated', rollback_enabled: true, operation_phase: 'Failed', failure_reason: 'One or more resources failed to synchronize', last_synced_revision: revision, current_revision: head })
      if (path.endsWith('/history')) return enveloped([{ revision, status: 'synced', rollback_candidate: true }])
      if (path.endsWith('/rollback-preview')) return enveloped(preview)
      return enveloped([])
    })
    const post = vi.spyOn(api, 'post').mockResolvedValue(enveloped({ status: 'pull_request_created', pull_request_url: 'https://github.com/example/shop/pull/32', pull_request_number: 32 }))
    vi.stubGlobal('confirm', vi.fn().mockReturnValueOnce(false).mockReturnValueOnce(true))
    await render(createElement(GitOps))
    await act(async () => new Promise(resolve => setTimeout(resolve, 10)))
    expect(container.textContent).toContain('One or more resources failed to synchronize')
    expect(container.textContent).toContain('Last successful sync')
    await click(button('Preview rollback'))
    expect(get).toHaveBeenCalledWith('/projects/7/gitops/rollback-preview', { params: { revision } })
    expect(container.textContent).toContain('k8s/deploy.yaml')
    expect(post).not.toHaveBeenCalled()
    await click(button('Create rollback PR'))
    expect(post).not.toHaveBeenCalled()
    await click(button('Create rollback PR'))
    expect(post).toHaveBeenCalledWith('/projects/7/gitops/rollback', { revision, expected_head: head, expected_path: 'k8s', expected_repo: repository, expected_branch: 'main', confirmed: true })
    expect(container.textContent).toContain('Review pull request #32 on GitHub')
    expect(container.textContent).toContain('No deployment has been performed.')
  })

  it.each([
    [{ scope_type: 'legacy' }, repository, 'requires migration', true],
    [{ provisioning_enabled: false }, repository, 'awaiting platform approval', true],
    [{}, null, 'Link a GitHub repository', true],
    [{}, repository, 'No registered Argo CD application', false],
  ])('explains registration prerequisites without offering unsafe actions', async (scope, repo, message, disabled) => {
    vi.spyOn(api, 'get').mockImplementation(async path => {
      if (path === '/projects') return enveloped([{ id: 7, name: 'shop', github_repo_url: repo }])
      if (path === '/gitops/applications') return enveloped({ items: [], mode: 'argocd_api' })
      if (path.endsWith('/status')) return enveloped({ registered: false, ...scope })
      return enveloped([])
    })
    await render(createElement(GitOps))
    await act(async () => new Promise(resolve => setTimeout(resolve, 10)))
    expect(container.textContent).toContain(message)
    expect(button('Register application').disabled).toBe(disabled)
    expect(button('Sync').disabled).toBe(true)
    expect(button('Refresh app').disabled).toBe(true)
  })

  it('retries only a confirmed failed operation and reports action history failures', async () => {
    vi.spyOn(api, 'get').mockImplementation(async path => {
      if (path === '/projects') return enveloped([{ id: 7, name: 'shop', github_repo_url: repository }])
      if (path === '/gitops/applications') return enveloped({ items: [], mode: 'argocd_api' })
      if (path.endsWith('/status')) return enveloped({ registered: true, scope_type: 'isolated', operation_phase: 'Failed', rollback_enabled: false })
      if (path.endsWith('/operations')) throw new Error('private diagnostic')
      return enveloped([])
    })
    const post = vi.spyOn(api, 'post').mockResolvedValue(enveloped({ status: 'pending' }))
    vi.stubGlobal('confirm', vi.fn().mockReturnValueOnce(false).mockReturnValueOnce(true))
    await render(createElement(GitOps))
    await act(async () => new Promise(resolve => setTimeout(resolve, 10)))
    expect(container.textContent).toContain('Action history unavailable.')
    await click(button('Retry sync'))
    expect(post).not.toHaveBeenCalled()
    await click(button('Retry sync'))
    expect(post).toHaveBeenCalledWith('/projects/7/gitops/retry', null, { params: { confirmed: true } })
    expect(container.textContent).toContain('Retry requested')
    expect(container.textContent).not.toContain('private diagnostic')
  })

  it('keeps rollback preview failures non-destructive', async () => {
    const revision = 'a'.repeat(40)
    vi.spyOn(api, 'get').mockImplementation(async path => {
      if (path === '/projects') return enveloped([{ id: 7, name: 'shop', github_repo_url: repository }])
      if (path === '/gitops/applications') return enveloped({ items: [], mode: 'argocd_api' })
      if (path.endsWith('/status')) return enveloped({ registered: true, scope_type: 'isolated', rollback_enabled: true })
      if (path.endsWith('/history')) return enveloped([{ revision, status: 'synced', rollback_candidate: true }])
      if (path.endsWith('/rollback-preview')) throw new Error('private diagnostic')
      return enveloped([])
    })
    const post = vi.spyOn(api, 'post')
    await render(createElement(GitOps))
    await act(async () => new Promise(resolve => setTimeout(resolve, 10)))
    await click(button('Preview rollback'))
    expect(container.textContent).toContain('Could not preview rollback')
    expect(button('Create rollback PR')).toBeUndefined()
    expect(post).not.toHaveBeenCalled()
    expect(container.textContent).not.toContain('private diagnostic')
  })

  it('keeps fallback log errors generic', async () => {
    vi.spyOn(api, 'get').mockImplementation(async path => {
      if (path === '/projects') return enveloped([{ namespace: 'opsforge-tenant-00000000000000000000000000000001-dev' }])
      if (path.startsWith('/logs/services')) return enveloped([])
      return enveloped({ mode: 'unavailable', error: 'internal diagnostic', rows: [] })
    })
    await render(createElement(Logs))
    expect(container.textContent).toContain('Live project logs are unavailable.')
    expect(container.textContent).not.toContain('internal diagnostic')
  })

  it('rejects mismatched signup passwords before sending them', async () => {
    const post = vi.spyOn(api, 'post')
    await render(createElement(AuthPage, { mode: 'signup' }))
    const form = container.querySelector('form')
    form.querySelector('[name="name"]').value = 'Test Operator'
    form.querySelector('[name="email"]').value = 'example@example.com'
    form.querySelector('[name="password"]').value = 'example-password-one'
    form.querySelector('[name="confirm_password"]').value = 'example-password-two'
    await act(async () => form.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true })))
    expect(container.textContent).toContain('Passwords do not match')
    expect(post).not.toHaveBeenCalled()
  })

  it('opens the push review from a generated result and handles reconnecting', async () => {
    vi.spyOn(api, 'get')
      .mockResolvedValueOnce(enveloped({
        title: 'Example project', projectType: 'backend', difficulty: 'beginner',
        requirement: 'Example', overview: 'Example', features: [], architecture: [],
        tools: [], steps: [], folderStructure: [], files: {}, project: {},
      }))
      .mockResolvedValueOnce(enveloped(pushTarget))
      .mockRejectedValueOnce({ response: { data: { error_code: 'GITHUB_CONNECTION_REQUIRED', message: 'internal diagnostic' } } })
      .mockResolvedValueOnce(enveloped({ repo_url: repository, branches: ['main'], next_page: null }))
    const post = vi.spyOn(api, 'post').mockRejectedValueOnce(new Error('internal diagnostic'))
    await renderPushFrom(createElement(ResultPage), '/result/:id', '/result/backend-7')
    await click(button('Push to GitHub'))
    expect(post).not.toHaveBeenCalled()
    expect(container.querySelector('a[href="/app/connect-github"]')).toBeTruthy()
    await click(button('Retry loading branches'))
    await changeField('target_branch', 'branch:main')
    await submitForm()
    expect(container.textContent).toContain('Could not push the generated files')
    expect(container.textContent).not.toContain('internal diagnostic')
  })

  it('copies code and README content and downloads archives from a generated result', async () => {
    vi.useFakeTimers()
    const { filenames } = recordDownloads()
    const clipboard = vi.spyOn(navigator.clipboard, 'writeText').mockResolvedValue(undefined)
    vi.spyOn(api, 'get').mockImplementation(async path => path.includes('/download/')
      ? { data: new Blob(['export']) }
      : enveloped({
        title: 'Example project', projectType: 'backend', difficulty: 'beginner',
        requirement: 'Example', overview: 'Example', features: [], architecture: [],
        tools: [], steps: [], folderStructure: [],
        files: { Dockerfile: 'FROM scratch', 'README.md': '# Example' }, project: {},
      }))
    await render(createElement(Routes, null,
      createElement(Route, { path: '/result/:id', element: createElement(ResultPage) }),
    ), '/result/backend-7')
    await click(button('ZIP'))
    await click(button('PDF'))
    expect(filenames).toEqual(['example-project.zip', 'example-project.pdf'])
    await click(button('Code Files'))
    await click(button('Copy all'))
    expect(clipboard).toHaveBeenLastCalledWith('# Dockerfile\nFROM scratch\n\n# README.md\n# Example')
    expect(button('All files copied')).toBeTruthy()
    await act(async () => vi.advanceTimersByTimeAsync(300))
    await click(button('Copy code'))
    expect(clipboard).toHaveBeenLastCalledWith('FROM scratch')
    expect(button('Copied')).toBeTruthy()
    await act(async () => vi.advanceTimersByTimeAsync(1500))
    expect(button('Copied')).toBeTruthy()
    await act(async () => vi.advanceTimersByTimeAsync(300))
    await click(button('README'))
    await click(button('Copy code'))
    expect(clipboard).toHaveBeenLastCalledWith('# Example')
    expect(button('Copied')).toBeTruthy()
    await act(async () => vi.advanceTimersByTimeAsync(1800))
    clipboard.mockRejectedValueOnce(new Error('Clipboard denied'))
    await click(button('Copy code'))
    expect(container.querySelector('output').textContent).toBe('Could not copy file content')
  })

  it('keeps the restored landing page, interactive workflow and CTA links', async () => {
    await render(createElement('div', null, createElement(AppNav), createElement(LandingPage)))
    expect(container.querySelector('h1').textContent).toBe('From code to Kubernetes.')
    expect(container.querySelector('.delivery-stages').textContent).toContain('GitHub Actions')
    expect(container.querySelectorAll('.capability-card')).toHaveLength(5)
    expect(container.querySelector('a[href="#capabilities"]')).toBeTruthy()
    expect(container.querySelector('a[href="#workflow"]')).toBeTruthy()
    expect(container.querySelector('a[href="/signup"]').textContent).toBe('Get started')
    expect(container.querySelector('a[href="/generate"]')).toBeTruthy()
    expect(container.querySelector('.workflow-options button[aria-pressed="true"]').textContent).toContain('Describe the project')
    await click(container.querySelectorAll('.workflow-options button')[2])
    expect(container.querySelector('.workflow-options button[aria-pressed="true"]').textContent).toContain('Review the output')
  })
})
