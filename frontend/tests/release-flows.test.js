// @vitest-environment happy-dom

import { act, createElement } from 'react'
import { createRoot } from 'react-dom/client'
import { MotionGlobalConfig } from 'framer-motion'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import Lenis from 'lenis'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { AppNav } from '../src/components/layout/AppNav'
import { WorkspaceLayout } from '../src/components/layout/Sidebar'
import { Button, ButtonLink } from '../src/components/ui/Button'
import { Modal } from '../src/components/ui/Modal'
import { navigationPath } from '../src/config/navigation'
import AIAssistant from '../src/pages/AIAssistant'
import Incidents from '../src/pages/Incidents'
import Infrastructure from '../src/pages/Infrastructure'
import AdminDashboard from '../src/pages/saas/AdminDashboard'
import LandingPage from '../src/pages/saas/LandingPage'
import ResultPage from '../src/pages/saas/ResultPage'
import UserDashboard from '../src/pages/saas/UserDashboard'
import { api, apiErrorMessage } from '../src/services/api'
import GeneratedFiles from '../src/pages/GeneratedFiles'
import App from '../src/App'

vi.mock('lenis', () => ({
  default: vi.fn(function () {
    this.destroy = vi.fn()
  }),
}))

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

  const button = (name) => Array.from(container.querySelectorAll('button')).find(
    (entry) => entry.getAttribute('aria-label') === name || entry.textContent.trim() === name,
  )

  it('shows feedback for pointer and keyboard activation and locks pending actions', async () => {
    let finish
    const action = vi.fn(() => new Promise((resolve) => { finish = resolve }))
    const onPointerDown = vi.fn()
    container.className = 'workspace-user'
    await render(createElement(Button, { onClick: action, onPointerDown }, 'Generate'))

    const target = button('Generate')
    const ripple = target.querySelector('.forge-button-ripple')
    ripple.animate = vi.fn()
    const cancelAnimation = vi.fn()
    ripple.getAnimations = () => [{ cancel: cancelAnimation }]
    vi.spyOn(target, 'getBoundingClientRect').mockReturnValue({ left: 10, top: 20, width: 100, height: 40 })
    target.dispatchEvent(new PointerEvent('pointerdown', {
      bubbles: true, clientX: 30, clientY: 50, isPrimary: true, button: 0,
    }))

    expect(onPointerDown).toHaveBeenCalledOnce()
    expect(ripple.style.getPropertyValue('--ripple-x')).toBe('20px')
    expect(cancelAnimation).toHaveBeenCalledOnce()
    await click(target, 0)
    expect(ripple.style.getPropertyValue('--ripple-x')).toBe('50px')
    expect(ripple.animate).toHaveBeenCalledTimes(2)
    expect(target.disabled).toBe(true)
    expect(target.getAttribute('aria-busy')).toBe('true')

    await act(async () => finish())
    expect(target.disabled).toBe(false)
    expect(target.hasAttribute('aria-busy')).toBe(false)
  })

  it('honors reduced motion while keeping button links usable', async () => {
    const media = window.matchMedia.bind(window)
    vi.spyOn(window, 'matchMedia').mockImplementation(query => {
      const preference = media(query)
      Object.defineProperty(preference, 'matches', { value: true })
      return preference
    })
    const open = vi.fn(event => event.preventDefault())
    container.className = 'workspace-user'
    await render(createElement(ButtonLink, { to: '/generate', onClick: open }, 'Generate'))
    const link = container.querySelector('a')
    const ripple = link.querySelector('.forge-button-ripple')
    ripple.animate = vi.fn()

    await click(link, 0)
    expect(open).toHaveBeenCalledOnce()
    expect(ripple.animate).not.toHaveBeenCalled()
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

  it('loads incident details and reports analysis, resolution, and rollback outcomes', async () => {
    vi.spyOn(api, 'get').mockResolvedValue(enveloped([
      demoIncident,
      { ...demoIncident, id: 8, title: 'Worker lag' },
    ]))
    const post = vi.spyOn(api, 'post')
      .mockResolvedValueOnce(enveloped({ root_cause: 'Connection pool limit' }))
      .mockResolvedValueOnce(enveloped({ status: 'resolved' }))
      .mockResolvedValueOnce(enveloped({ requires_admin_approval: true }))
      .mockRejectedValueOnce(new Error('Unavailable'))

    await render(createElement(Incidents))
    await click(container.querySelectorAll('.incident-queue-row')[1])
    expect(container.querySelector('#incident-detail h2').textContent).toBe('Worker lag')
    await click(container.querySelector('.incident-queue-row'))

    await click(button('Analyze with AI'))
    expect(post).toHaveBeenNthCalledWith(1, '/incidents/7/analyze')
    expect(container.querySelector('.incident-detail-body').textContent).toContain('Connection pool limit')

    await click(button('Resolve'))
    expect(container.querySelector('#incident-detail .incident-status').textContent).toBe('resolved')

    await click(button('Rollback'))
    expect(container.querySelector('.incident-feedback').textContent).toContain('Awaiting admin approval')

    await click(button('Rollback'))
    expect(container.querySelector('.incident-feedback').textContent).toBe('Could not rollback incident.')
  })

  it('shows sample incidents with disabled actions when the API is unavailable', async () => {
    vi.spyOn(api, 'get').mockRejectedValue(new Error('Unavailable'))
    const post = vi.spyOn(api, 'post')

    await render(createElement(Incidents))
    expect(container.querySelector('.incident-load-notice').textContent).toContain('Showing sample incidents')
    expect(button('Analyze with AI').disabled).toBe(true)
    expect(post).not.toHaveBeenCalled()
  })

  it('shows Terraform templates returned by the API', async () => {
    vi.spyOn(api, 'get').mockResolvedValue(enveloped([
      { id: 'aws_network', name: 'AWS network', content: 'module "network" {}' },
    ]))

    await render(createElement(Infrastructure))
    expect(container.querySelector('table').textContent).toContain('AWS network')
    expect(container.querySelector('pre').textContent).toBe('module "network" {}')
    expect(container.textContent).toContain('Terraform Template Preview')
  })

  it('includes a clear sample plan when Terraform templates cannot load', async () => {
    vi.spyOn(api, 'get').mockRejectedValue(new Error('Unavailable'))
    await render(createElement(Infrastructure))
    expect(container.textContent).toContain('Sample plan')
    expect(container.querySelector('pre').textContent).toContain('aws_eks_node_group.platform_gpu')
  })

  it('renders workspace metrics and activity from the corresponding dashboard APIs', async () => {
    vi.spyOn(api, 'get')
      .mockResolvedValueOnce(enveloped({ total_projects: 2, downloads: 1 }))
      .mockResolvedValueOnce(enveloped([{ id: 11, is_active: true }]))
      .mockResolvedValueOnce(enveloped({
        total_projects: 8,
        activity: [{ label: 'Staging project generated' }],
      }))

    await render(createElement(UserDashboard, { user }))
    expect(container.querySelector('h1').textContent).toBe('Project Control Center')
    expect(container.querySelector('.dashboard-metric-value').textContent).toBe('2')
    expect(container.querySelector('.user-dashboard-chart').getAttribute('aria-label')).toContain('Sample activity')

    await render(createElement(AdminDashboard))
    expect(container.querySelector('h1').textContent).toBe('Platform Overview')
    expect(container.querySelector('.dashboard-metric-value').textContent).toBe('8')
    expect(container.querySelector('.dashboard-activity').textContent).toContain('Staging project generated')
    expect(container.querySelector('.dashboard-bars').getAttribute('aria-label')).toContain('Monday')
  })

  it('handles an unavailable generated result and keeps the generator link usable', async () => {
    const get = vi.spyOn(api, 'get').mockRejectedValue(new Error('Internal upstream diagnostic'))

    await render(createElement(Routes, null,
      createElement(Route, { path: '/result/:id', element: createElement(ResultPage) }),
    ), '/result/backend-7')

    expect(get).toHaveBeenCalledWith('/projects/7/result')
    expect(container.querySelector('h1').textContent).toBe('Project unavailable')
    expect(container.querySelector('[role="alert"]').textContent).toBe('Could not load the generated project.')
    expect(container.querySelector('a[href="/generate"]').textContent).toBe('Generate Project')
  })

  it('shows an explicit not-found page for an unknown URL', async () => {
    window.history.replaceState({}, '', '/unmatched-route')
    await act(async () => root.render(createElement(App)))
    expect(container.querySelector('h1').textContent).toBe('Page not found')
    expect(container.querySelector('a[href="/"]').textContent).toBeTruthy()
    window.history.replaceState({}, '', '/')
  })

  it('only returns allowlisted API error messages', () => {
    expect(apiErrorMessage({ response: { data: { error_code: 'FORBIDDEN', message: 'internal detail' } } })).toBe('Access denied.')
    expect(apiErrorMessage({ response: { data: { error_code: 'UNKNOWN', message: 'internal detail' } } }, 'Safe fallback')).toBe('Safe fallback')
    expect(apiErrorMessage(new Error('internal detail'))).toBe('Request failed')
  })

  it('keeps GitHub failures generic and offers reconnection', async () => {
    vi.spyOn(api, 'get').mockResolvedValueOnce(enveloped([{ id: 7, name: 'Test project' }])).mockResolvedValueOnce(enveloped([]))
    const post = vi.spyOn(api, 'post')
    await render(createElement(GeneratedFiles))
    await click(Array.from(container.querySelectorAll('button')).find(entry => entry.textContent.includes('Open files')))
    const push = button('Push to GitHub')
    post.mockResolvedValueOnce(enveloped({ status: 'requires_connection', message: 'internal detail' }))
    await click(push)
    expect(container.querySelector('a[href="/app/connect-github"]')).toBeTruthy()
    expect(container.textContent).not.toContain('internal detail')
    post.mockResolvedValueOnce(enveloped({ status: 'configured' })).mockResolvedValueOnce(enveloped({ status: 'failed', message: 'internal detail' }))
    await click(push)
    expect(container.textContent).toContain('Generated files were not pushed to GitHub')
    post.mockResolvedValueOnce(enveloped({ status: 'configured' })).mockResolvedValueOnce(enveloped({ status: 'configured', files_pushed: 2 })).mockResolvedValueOnce(enveloped({ status: 'failed', message: 'internal detail' }))
    await click(push)
    expect(container.textContent).toContain('Argo CD registration needs attention')
    expect(container.textContent).not.toContain('internal detail')
    post.mockRejectedValueOnce({ response: { data: { error_code: 'GITHUB_CONNECTION_REQUIRED', message: 'internal detail' } } })
    await click(push)
    expect(container.querySelector('a[href="/app/connect-github"]')).toBeTruthy()
    expect(container.textContent).not.toContain('internal detail')
  })

  it('updates the landing-page workflow example and cleans up smooth scrolling', async () => {
    await render(createElement('div', null, createElement(AppNav), createElement(LandingPage)))
    const controller = vi.mocked(Lenis).mock.instances.at(-1)
    expect(controller).toBeDefined()
    expect(container.querySelector('h1').textContent).toBe('From code to Kubernetes.')
    const step = Array.from(container.querySelectorAll('.workflow-options button')).find(
      (entry) => entry.textContent.startsWith('Pick a difficulty'),
    )
    await click(step)
    expect(step.getAttribute('aria-pressed')).toBe('true')
    expect(container.querySelector('.workflow-output-header').textContent).toContain('generation settings')

    await render(createElement(AIAssistant))
    expect(controller.destroy).toHaveBeenCalled()
    expect(container.querySelector('a[href="/app/incidents"]').textContent).toBe('Open Incidents')
  })
})
