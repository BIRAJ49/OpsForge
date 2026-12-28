// @vitest-environment happy-dom
import { act, createElement } from 'react'
import { createRoot } from 'react-dom/client'
import { MotionGlobalConfig } from 'framer-motion'
import { MemoryRouter, useLocation } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { WorkspaceLayout } from '../src/components/layout/Sidebar'
import { DataSource } from '../src/components/ui/DashboardPanels'
import Kubernetes from '../src/pages/Kubernetes'
import Monitoring from '../src/pages/Monitoring'
import Overview from '../src/pages/Overview'
import Deployments from '../src/pages/Deployments'
import Security from '../src/pages/Security'
import { api } from '../src/services/api'
import { WorkloadMap } from '../src/components/ui/WorkloadMap'
import { podTone, workloadCounts } from '../src/utils/workloadStatus'
import { mergeMetricSeries } from '../src/utils/metricSeries'

const pods = [
  { name: 'api', namespace: 'production', node: 'worker-a', status: 'Running', restarts: 0 },
  { name: 'worker', namespace: 'production', status: 'CrashLoopBackOff', restarts: 7 },
  { name: 'cache', namespace: 'development', status: 'Pending', restarts: 0 },
]

function Location() { return createElement('output', { className: 'test-location' }, useLocation().pathname) }
const response = (data) => ({ data: { data } })

describe('workspace interactions', () => {
  let root, container
  const skipAnimations = MotionGlobalConfig.skipAnimations
  beforeEach(() => {
    vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
    MotionGlobalConfig.skipAnimations = true
    container = document.createElement('div')
    document.body.append(container)
    root = createRoot(container)
  })
  afterEach(async () => {
    await act(async () => root.unmount())
    container.remove()
    vi.restoreAllMocks()
    vi.unstubAllGlobals()
    MotionGlobalConfig.skipAnimations = skipAnimations
  })
  async function render(component, path = '/dashboard') {
    await act(async () => root.render(createElement(MemoryRouter, { initialEntries: [path] }, component)))
  }
  async function click(element) {
    expect(element).toBeTruthy()
    await act(async () => element.click())
  }
  async function key(element, value, options = {}) {
    await act(async () => element.dispatchEvent(new KeyboardEvent('keydown', { key: value, bubbles: true, ...options })))
  }

  function byButton(text) {
    return [...container.querySelectorAll('button')].find(node => node.textContent.trim() === text)
  }

  async function type(input, value) {
    const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set
    await act(async () => {
      setter.call(input, value)
      input.dispatchEvent(new Event('input', { bubbles: true }))
    })
  }

  it('opens a role-specific workspace command palette and navigates by keyboard', async () => {
    await render(createElement(WorkspaceLayout, { user: { role: 'USER', name: 'Developer' } }, createElement(Location)))
    await key(window, 'k', { ctrlKey: true })
    const dialog = container.querySelector('.workspace-command')
    expect(dialog.open).toBe(true)
    expect(dialog.textContent).toContain('Kubernetes')
    expect(dialog.textContent).not.toContain('Audit Logs')
    await key(dialog.querySelector('input'), 'ArrowDown')
    await key(dialog.querySelector('input'), 'Enter')
    expect(dialog.open).toBe(false)
    expect(container.querySelector('.test-location').textContent).toBe('/generate')
    await click(container.querySelector('.workspace-collapse'))
    expect(container.querySelector('.workspace-shell').classList.contains('is-compact')).toBe(true)
  })

  it('restricts admin commands to the admin workspace and account', async () => {
    await render(createElement(WorkspaceLayout, { user: { role: 'ADMIN', name: 'Administrator' } }, createElement(Location)), '/admin/dashboard')
    await click(container.querySelector('.workspace-command-trigger'))
    const dialog = container.querySelector('.workspace-command')
    expect(dialog.textContent).toContain('Audit Logs')
    expect(dialog.textContent).not.toContain('Upload repository')
    expect(dialog.textContent).not.toContain('Kubernetes')
    await click(dialog.querySelector('[aria-label="Close search"]'))
    expect(dialog.open).toBe(false)
  })

  it('filters pods by namespace and inspects a selected live workload', async () => {
    const inspect = vi.fn()
    await render(createElement(WorkloadMap, { pods, source: 'live', onInspect: inspect }))
    expect(container.querySelectorAll('.workload-tile')).toHaveLength(3)
    const select = container.querySelector('select')
    await act(async () => {
      select.value = 'production'
      select.dispatchEvent(new Event('change', { bubbles: true }))
    })
    expect(container.querySelectorAll('.workload-tile')).toHaveLength(2)
    await click(container.querySelector('[aria-label="production/worker, CrashLoopBackOff"]'))
    expect(container.querySelector('.workload-inspector').textContent).toContain('7 restarts')
    await click(container.querySelector('.workload-inspector button'))
    expect(inspect).toHaveBeenCalledWith(pods[1])
  })

  it('labels sample workloads and disables live inspection', async () => {
    await render(createElement(WorkloadMap, { pods, source: 'mock_fallback', onInspect: vi.fn() }))
    expect(container.textContent).toContain('Sample data')
    await click(container.querySelector('.workload-tile'))
    expect(container.querySelector('.workload-inspector button')).toBeNull()
  })
  it('supports command filtering, empty results, wrapping keyboard selection and closing via shortcut', async () => {
    await render(createElement(WorkspaceLayout, { user: { role: 'USER', name: 'Developer' } }, createElement(Location)))
    await click(container.querySelector('.workspace-command-trigger'))
    const dialog = container.querySelector('.workspace-command')
    const input = dialog.querySelector('input')
    await type(input, 'not a workspace destination')
    expect(dialog.querySelectorAll('[role="option"]')).toHaveLength(0)
    expect(dialog.textContent).toContain('No matching pages')
    await key(input, 'Enter')
    expect(dialog.open).toBe(true)
    await type(input, 'kubernetes')
    const option = dialog.querySelector('[role="option"]')
    expect(option.textContent).toContain('Kubernetes')
    await key(input, 'ArrowUp')
    expect(option.getAttribute('aria-selected')).toBe('true')
    await click(option)
    expect(container.querySelector('.test-location').textContent).toBe('/app/kubernetes')
    await key(window, 'k', { metaKey: true })
    await key(window, 'k', { metaKey: true })
    expect(dialog.open).toBe(false)
  })

  it.each([
    ['prometheus', 'Prometheus', 'live'],
    ['api', 'Connected', 'live'],
    ['fallback', 'Fallback data', 'sample'],
    ['mock_fallback', 'Sample data', 'sample'],
    ['unavailable', 'Unavailable', 'other'],
    [undefined, 'Loading', 'other'],
    ['unknown', 'unknown', 'other'],
  ])('renders source %s with the correct label and status', async (source, label, kind) => {
    await render(createElement(DataSource, { source }))
    const indicator = container.querySelector('output.dashboard-source')
    expect(indicator.textContent).toBe(label)
    expect(indicator.dataset.source).toBe(kind)
  })

  it('displays an empty inventory while loading, then clearly limits a large inventory', async () => {
    await render(createElement(WorkloadMap, { pods: [], source: 'loading' }))
    expect(container.textContent).toContain('Loading pod inventory')
    await render(createElement(WorkloadMap, { pods: [], source: 'live' }))
    expect(container.textContent).toContain('No pods in this namespace')
    const many = Array.from({ length: 75 }, (_, i) => ({ name: 'worker-' + i, namespace: 'dev', status: 'Running', ready: '1/1' }))
    await render(createElement(WorkloadMap, { pods: many, source: 'live' }))
    expect(container.querySelectorAll('.workload-tile')).toHaveLength(72)
    expect(container.textContent).toContain('Showing 72 of 75')
    await click(container.querySelector('.workload-tile'))
    expect(container.querySelector('.workload-inspector').textContent).toContain('1/1 ready')
  })

  it('shows live cluster data and rejects diagnostic data from a mismatched namespace', async () => {
    const get = vi.spyOn(api, 'get').mockImplementation(async path => {
      if (path === '/projects') return response([{ id: 1, name: 'Production' }])
      if (path.endsWith('/logs')) return response({ namespace: 'wrong-namespace', logs: ['do-not-display'] })
      if (path.endsWith('/events')) return response({ namespace: 'wrong-namespace', events: [{ message: 'do-not-display' }] })
      if (path === '/kubernetes/pods') return response({ status: 'live', items: pods })
      return response({ status: 'live', items: [] })
    })
    await render(createElement(Kubernetes))
    expect(container.querySelector('.dashboard-source').textContent).toBe('Connected')
    expect(container.querySelectorAll('.workload-tile')).toHaveLength(3)
    await click(container.querySelector('.workload-tile'))
    await click(container.querySelector('.workload-inspector button'))
    expect(get).toHaveBeenCalledWith('/kubernetes/pods/api/logs')
    expect(container.textContent).toContain('No logs were displayed')
    expect(container.textContent).not.toContain('do-not-display')
    await click(container.querySelector('[aria-label="Close dialog"]'))
    await click(byButton('Events'))
    expect(get).toHaveBeenCalledWith('/kubernetes/pods/api/events')
    expect(container.textContent).toContain('No events were displayed')
    expect(container.textContent).not.toContain('do-not-display')
    await click(container.querySelector('[aria-label="Close dialog"]'))

    get.mockImplementation(async path => {
      if (path.endsWith('/logs')) return response({ namespace: 'production', logs: ['ready to serve'] })
      if (path.endsWith('/events')) return response({ namespace: 'production', events: [{ reason: 'Started', message: 'container running' }] })
      return response([])
    })
    await click(byButton('Logs'))
    expect(container.textContent).toContain('ready to serve')
    await click(container.querySelector('[aria-label="Close dialog"]'))
    await click(byButton('Events'))
    expect(container.textContent).toContain('container running')
  })

  it('sends incidents and restarts to the project that owns the namespace', async () => {
    const found = (id, namespace) => ({ id, pod_name: `${id}-pod`, namespace, status: 'CrashLoopBackOff', severity: 'High', likely_cause: 'Bad configuration' })
    vi.spyOn(api, 'get').mockImplementation(async path => {
      if (path === '/projects') {
        return response([
          { id: 1, name: 'First', namespace: 'first' },
          { id: 2, name: 'Shop', namespace: 'shop' },
          { id: 3, name: 'Old', namespace: 'shared' },
          { id: 4, name: 'Older', namespace: 'shared' },
        ])
      }
      return response({ status: 'live', items: [] })
    })
    const post = vi.spyOn(api, 'post')
      .mockResolvedValueOnce(response({ incidents: [found('web', 'shop'), found('job', 'shared')] }))
      .mockResolvedValueOnce(response({ id: 11 }))
      .mockResolvedValueOnce(response({ id: 12, parameters: { workload: 'shop-backend' } }))
    await render(createElement(Kubernetes))
    await click(byButton('Analyze cluster incidents'))
    expect(container.textContent).toContain('Project: Shop')
    expect(container.textContent).toContain('No single project owns this namespace')
    const [own, shared] = ['Create Incident', 'Request Restart'].map(text => [...container.querySelectorAll('button')].filter(node => node.textContent.trim() === text).map(node => node.disabled))
    expect([own, shared]).toEqual([[false, true], [false, true]])
    await click(byButton('Create Incident'))
    expect(post.mock.calls[1]).toEqual(['/incidents', expect.objectContaining({ project_id: 2, affected_service: 'shop/web-pod' })])
    await click(byButton('Request Restart'))
    expect(post.mock.calls[2]).toEqual(['/healing/actions', {
      project_id: 2, incident_id: 11, action_type: 'restart deployment',
      parameters: { namespace: 'shop', pod_name: 'web-pod', status: 'CrashLoopBackOff' },
    }])
    expect(container.textContent).toContain('Restart of shop-backend recorded as request #12.')
  })

  it('labels fallback Kubernetes inventory and disables pod diagnostic actions', async () => {
    vi.spyOn(api, 'get').mockRejectedValue(new Error('offline'))
    await render(createElement(Kubernetes))
    expect(container.querySelector('.dashboard-source').textContent).toBe('Sample data')
    expect(byButton('Logs').disabled).toBe(true)
    expect(byButton('Events').disabled).toBe(true)
  })

  it('shows unavailable metrics rather than fabricated values when monitoring fails', async () => {
    vi.spyOn(api, 'get').mockRejectedValue(new Error('offline'))
    await render(createElement(Monitoring, { user: { role: 'ADMIN' } }))
    expect(container.querySelector('.dashboard-source').textContent).toBe('Unavailable')
    await click(byButton('Cluster overview'))
    expect([...container.querySelectorAll('.dashboard-metric-value')].map(node => node.textContent)).toEqual(['—', '—', '—', '—'])
    expect(container.querySelector('.monitoring-restart-summary strong').textContent).toBe('—')
    await render(createElement(Overview))
    expect(container.querySelector('.dashboard-source').textContent).toBe('Unavailable')
    expect([...container.querySelectorAll('.dashboard-metric-value')].map(node => node.textContent)).toEqual(Array(8).fill('—'))
  })

  it('distinguishes failed metric queries from empty measurements in a connected summary', async () => {
    vi.spyOn(api, 'get').mockImplementation(async path => {
      if (path === '/monitoring/overview') return response({ mode: 'prometheus', cpu_usage: null, memory_usage: null, request_rate: 0, active_alerts: null })
      if (path === '/monitoring/cpu') return response({ mode: 'unavailable', data: [] })
      if (path === '/monitoring/memory') return response({ mode: 'empty', data: [] })
      if (path.startsWith('/monitoring/')) return response({ mode: 'prometheus', data: [] })
      return response([])
    })
    await render(createElement(Monitoring, { user: { role: 'ADMIN' } }))
    await click(byButton('Cluster overview'))
    expect(container.querySelector('.dashboard-source').textContent).toBe('Prometheus')
    expect([...container.querySelectorAll('.dashboard-metric-value')].map(node => node.textContent)).toEqual(['—', '—', '0', '—'])
    const cards = [...container.querySelectorAll('.forge-chart-card')]
    expect(cards.find(card => card.textContent.includes('CPU usage')).textContent).toContain('Metrics unavailable.')
    expect(cards.find(card => card.textContent.includes('Memory usage')).textContent).toContain('No data recorded.')
  })

  it('shows scoped workload health and clears it when the selected project changes', async () => {
    const get = vi.spyOn(api, 'get').mockImplementation(async path => {
      if (path === '/projects') return response([{ id: 1, name: 'Checkout' }, { id: 2, name: 'Billing' }])
      if (path === '/monitoring/projects/1/workloads') return response({
        mode: 'live', truncated: true, observed_at: '2026-12-25T00:00:00Z',
        pods: [{ name: 'checkout-pod', state: 'CrashLoopBackOff', ready: false, restarts: 3 }],
        controllers: [{ id: 'Deployment/checkout', name: 'checkout', kind: 'Deployment', desired: 2, ready: 1, available: 1, state: 'Unavailable replicas' }],
      })
      if (path === '/monitoring/projects/2/workloads') return response({ mode: 'live', pods: [], controllers: [] })
      return response({ mode: 'not_connected', resources: [] })
    })
    await render(createElement(Monitoring))
    const workload = container.querySelector('[aria-label="Project workload availability"]')
    expect(workload.textContent).toContain('checkout-pod')
    expect(workload.textContent).toContain('CrashLoopBackOff')
    expect(workload.textContent).toContain('Not ready')
    expect(workload.textContent).toContain('Unavailable replicas')
    expect(workload.textContent).toContain('first 200 items per kind')
    const row = workload.querySelector('[aria-label="Workload replicas"] tbody tr')
    expect([...row.querySelectorAll('td')].map(cell => cell.textContent.trim())).toEqual(['Deployment', 'checkout', 'Unavailable replicas', '2', '1', '1'])
    const select = container.querySelector('#monitoring-project')
    await act(async () => {
      select.value = '2'
      select.dispatchEvent(new Event('change', { bubbles: true }))
    })
    expect(container.textContent).not.toContain('checkout-pod')
    expect(container.textContent).toContain('No pods reported in this project namespace.')
    expect(get.mock.calls.some(([path]) => path === '/monitoring/projects/2/workloads')).toBe(true)
  })

  it.each([
    ['disabled', 'Monitoring is disabled for this project.'],
    ['unavailable', 'Live workload observations are unavailable.'],
    ['error', 'Live workload observations are unavailable.'],
  ])('reports workload state %s without presenting an empty healthy inventory', async (mode, expected) => {
    vi.spyOn(api, 'get').mockImplementation(async path => {
      if (path === '/projects') return response([{ id: 1, name: 'Checkout' }])
      if (path.endsWith('/workloads')) {
        if (mode === 'error') throw new Error('private diagnostic')
        return response({ mode })
      }
      return response({ mode: 'not_connected', resources: [] })
    })
    await render(createElement(Monitoring))
    const workload = container.querySelector('[aria-label="Project workload availability"]')
    expect(workload.textContent).toContain(expected)
    expect(workload.textContent).not.toContain('private diagnostic')
    expect(workload.textContent).not.toContain('No pods reported')
  })

  it('monitors only the selected project without exposing the cluster overview', async () => {
    const get = vi.spyOn(api, 'get').mockImplementation(async path => {
      if (path === '/projects') return response([{ id: 1, name: 'Checkout', environment: 'dev' }, { id: 2, name: 'Billing', environment: 'dev' }])
      if (path === '/monitoring/projects/1') return response({ mode: 'argocd_api', application: { health_status: 'Healthy', sync_status: 'Synced', app_name: 'checkout-dev' }, resources: [{ kind: 'Deployment', name: 'checkout-api', namespace: 'opsforge' }], metrics_mode: 'prometheus', metrics: { cpu_cores: { mode: 'prometheus', data: [{ timestamp: '2026-12-24T10:00:00Z', value: 0.25 }] } }, alerts_mode: 'prometheus', alerts: [{ id: 'alert-1', name: 'PodCrashLooping', severity: 'warning', service: 'checkout-api' }] })
      if (path === '/monitoring/projects/2') return response({ mode: 'not_connected', application: null, resources: [] })
      throw new Error('Unexpected cluster-wide request')
    })
    await render(createElement(Monitoring))
    expect(container.textContent).toContain('checkout-api')
    expect(container.textContent).not.toContain('Cluster overview')
    expect(container.textContent).toContain('0.25 cores')
    expect(container.textContent).toContain('PodCrashLooping')
    expect(container.textContent).toContain('Healthy')
    expect(get.mock.calls.some(([path]) => path === '/monitoring/overview')).toBe(false)
    const select = container.querySelector('#monitoring-project')
    await act(async () => {
      select.value = '2'
      select.dispatchEvent(new Event('change', { bubbles: true }))
    })
    expect(container.textContent).not.toContain('checkout-api')
    expect(container.textContent).toContain('Register the application in GitOps')
    expect(get.mock.calls.some(([path]) => path === '/monitoring/projects/2')).toBe(true)
  })

  it.each([
    ['disabled', 'Monitoring is disabled for this project.'],
    ['unavailable', 'Live project health is unavailable.'],
    ['argocd_api', 'Argo CD has not reported any namespaced resources.'],
  ])('displays explicit project monitoring state %s and supports reload', async (mode, message) => {
    const get = vi.spyOn(api, 'get').mockImplementation(async path => {
      if (path === '/projects') return response([{ id: 1, name: 'Checkout', environment: 'dev' }])
      return response({ mode, application: null, resources: [], metrics: { cpu_cores: { mode: 'empty', data: [] } } })
    })
    await render(createElement(Monitoring))
    expect(container.textContent).toContain(message)
    await click(byButton('Reload'))
    expect(get.mock.calls.filter(([path]) => path === '/monitoring/projects/1')).toHaveLength(2)
    expect(container.textContent).toContain(message)
  })

  it('collects investigation evidence on request and links only to the selected project', async () => {
    const get = vi.spyOn(api, 'get').mockImplementation(async path => {
      if (path === '/projects') return response([{ id: 1, name: 'Checkout' }, { id: 2, name: 'Billing' }])
      if (path.endsWith('/evidence')) return response({
        mode: 'observed', observed_at: '2026-12-25T00:00:00Z',
        deployment: { mode: 'observed', health_status: 'Degraded', operation_phase: 'Failed', failure_reason: 'Sync failed', last_synced_revision: 'a'.repeat(40) },
        alerts: { mode: 'prometheus', observed_count: 1, items: [{ name: 'ReplicaUnavailable', severity: 'warning', service: 'api' }] },
        logs: { mode: 'loki', observed_count: 5, error_count: 1, items: [{ timestamp: '2026-12-25T00:00:00Z', severity: 'ERROR', service: 'api', pod: 'api-1' }] },
        incidents: [{ id: 3, title: 'Own incident', status: 'open', severity: 'high' }],
      })
      return response({ mode: 'not_connected', resources: [] })
    })
    await render(createElement(Monitoring))
    expect(get.mock.calls.some(([path]) => path.endsWith('/evidence'))).toBe(false)
    await click(byButton('Collect evidence'))
    expect(get).toHaveBeenCalledWith('/monitoring/projects/1/evidence')
    expect(container.textContent).toContain('ReplicaUnavailable')
    expect(container.textContent).toContain('api-1')
    expect(container.textContent).toContain('Own incident')
    expect(container.textContent).toContain('not a verified root cause')
    expect(container.querySelector('a[href="/app/opsmind?project=1"]')).toBeTruthy()
    expect(container.querySelector('a[href="/app/logs?project=1"]')).toBeTruthy()
    const select = container.querySelector('#monitoring-project')
    await act(async () => {
      select.value = '2'
      select.dispatchEvent(new Event('change', { bubbles: true }))
    })
    expect(container.textContent).not.toContain('Own incident')
    expect(container.querySelector('a[href="/app/gitops?project=2"]')).toBeTruthy()
  })

  it('reports evidence collection failure without exposing internal diagnostics', async () => {
    vi.spyOn(api, 'get').mockImplementation(async path => {
      if (path === '/projects') return response([{ id: 1, name: 'Checkout' }])
      if (path.endsWith('/evidence')) throw new Error('private diagnostic')
      return response({ mode: 'not_connected', resources: [] })
    })
    await render(createElement(Monitoring))
    await click(byButton('Collect evidence'))
    expect(container.textContent).toContain('Could not collect project investigation evidence.')
    expect(container.textContent).not.toContain('private diagnostic')
  })

  it('does not request telemetry for an account with no projects', async () => {
    const get = vi.spyOn(api, 'get').mockResolvedValue(response([]))
    await render(createElement(Monitoring))
    expect(container.textContent).toContain('Create a project to start monitoring.')
    expect(byButton('Reload').disabled).toBe(true)
    expect(get).toHaveBeenCalledTimes(1)
  })

  it('shows latest project metrics in the user overview, not cluster metrics', async () => {
    const get = vi.spyOn(api, 'get').mockImplementation(async path => {
      if (path === '/projects') return response([{ id: 1, name: 'Checkout', deployment_type: 'gitops' }])
      if (path === '/monitoring/projects/1') return response({ metrics: {
        cpu_cores: { data: [{ timestamp: '2026-12-24T10:00:00Z', value: 0.25 }] },
        memory_mib: { data: [{ timestamp: '2026-12-24T10:00:00Z', value: 64 }] },
        restarts: { data: [{ timestamp: '2026-12-24T10:00:00Z', value: 0 }] },
      }, alerts_mode: 'prometheus', alerts: [] })
      return response([])
    })
    await render(createElement(Overview, { user: { role: 'USER' } }))
    expect(container.textContent).toContain('0.25 cores')
    expect(container.textContent).toContain('64 MiB')
    expect(container.textContent).toContain('Latest project: Checkout')
    expect(get.mock.calls.some(([path]) => path === '/monitoring/overview')).toBe(false)
  })

  it('shows application HTTP metrics for the selected project only', async () => {
    const timestamp = '2026-12-25T00:00:00Z'
    vi.spyOn(api, 'get').mockImplementation(async path => {
      if (path === '/projects') return response([{ id: 1, name: 'Checkout' }, { id: 2, name: 'Billing' }])
      if (path === '/monitoring/projects/1') return response({ mode: 'argocd_api', http_metrics_mode: 'prometheus', http_metrics: {
        requests_per_minute: { mode: 'prometheus', data: [{ timestamp, value: 0 }] },
        error_rate_percent: { mode: 'empty', data: [] },
        p95_latency_ms: { mode: 'prometheus', data: [{ timestamp, value: 48.5 }] },
      } })
      return response({ mode: 'argocd_api', http_metrics_mode: 'disabled', http_metrics: {} })
    })
    await render(createElement(Monitoring))
    const http = container.querySelector('[aria-label="Application HTTP metrics"]')
    expect([...http.querySelectorAll('.dashboard-metric-value')].map(node => node.textContent)).toEqual(['0 req/min', '—', '48.5 ms'])
    expect(http.textContent).toContain('No data recorded.')
    const select = container.querySelector('#monitoring-project')
    await act(async () => {
      select.value = '2'
      select.dispatchEvent(new Event('change', { bubbles: true }))
    })
    expect(http.textContent).toContain('Application instrumentation and approved namespace-scoped scraping are required')
    expect([...http.querySelectorAll('.dashboard-metric-value')].map(node => node.textContent)).toEqual(['—', '—', '—'])
  })

  it('shows only recorded deployment events and puts the most recent first', async () => {
    vi.spyOn(api, 'get').mockImplementation(async path => response(path === '/projects' ? [{ id: 1, name: 'Checkout' }] : [
      { id: 2, project_id: 1, image_name: 'checkout', image_tag: 'older', environment: 'dev', status: 'running', replicas: 1, deployed_at: '2026-12-19T00:00:00Z' },
      { id: 3, project_id: 1, image_name: 'checkout', image_tag: 'newer', environment: 'dev', status: 'healthy', replicas: 1, deployed_at: '2026-12-20T00:00:00Z' },
      { id: 4, project_id: 1, image_name: 'Git-managed', image_tag: 'Git-managed', git_revision: 'a'.repeat(40), environment: 'prod', status: 'awaiting_sync', replicas: 0 },
    ]))
    await render(createElement(Deployments))
    const events = [...container.querySelectorAll('.dashboard-activity li')]
    expect(events).toHaveLength(2)
    expect(events[0].textContent).toContain('checkout:newer')
    expect(events[1].textContent).toContain('checkout:older')
    expect(container.querySelector('a[href="/app/logs"]')).toBeTruthy()
    expect([...container.querySelectorAll('.dashboard-metric-value')].map(node => node.textContent)).toEqual(['3', '2', '1'])
    const rows = [...container.querySelectorAll('tbody tr')]
    expect(rows[0].textContent).toContain('Deploy the reviewed Git state')
    expect(rows[0].textContent).toContain('Merged. Argo CD has not picked up this commit yet.')
    expect(rows[1].textContent).toContain('checkout:newer')
    expect(rows[1].textContent).not.toContain('Check rollout')
    const post = vi.spyOn(api, 'post').mockResolvedValue(response({ id: 4, project_id: 1, status: 'progressing', environment: 'prod', git_revision: 'a'.repeat(40), deployed_at: null }))
    await click(byButton('Check rollout'))
    expect(post).toHaveBeenCalledWith('/deployments/4/refresh')
    expect(container.textContent).toContain('Rollout status: progressing')
    expect(container.querySelectorAll('tbody tr')).toHaveLength(3)
  })

  it('records a confirmed firing alert as a project incident and shows scoped history', async () => {
    const alertId = 'a'.repeat(64)
    const recorded = { id: 9, project_id: 1, title: 'Replica unavailable', affected_service: 'checkout', severity: 'medium', status: 'open', created_at: '2026-12-25T00:00:00Z' }
    vi.spyOn(api, 'get').mockImplementation(async path => {
      if (path === '/projects') return response([{ id: 1, name: 'Checkout' }, { id: 2, name: 'Billing' }])
      if (path.endsWith('/incidents')) return response([])
      if (path === '/monitoring/projects/1') return response({ mode: 'argocd_api', alerts_mode: 'prometheus', alerts: [{ id: alertId, name: 'Replica unavailable', severity: 'warning', service: 'checkout', active_at: '2026-12-25T00:00:00Z' }] })
      return response({ mode: 'argocd_api', alerts_mode: 'prometheus', alerts: [] })
    })
    const post = vi.spyOn(api, 'post').mockResolvedValue(response(recorded))
    vi.stubGlobal('confirm', vi.fn().mockReturnValueOnce(false).mockReturnValueOnce(true).mockReturnValueOnce(true))
    await render(createElement(Monitoring))
    expect(container.textContent).toContain('No incidents recorded for this project.')
    await click(byButton('Record incident'))
    expect(post).not.toHaveBeenCalled()
    await click(byButton('Record incident'))
    expect(post).toHaveBeenCalledWith(`/monitoring/projects/1/alerts/${alertId}/incident`)
    expect(container.textContent).toContain('No remediation was requested.')
    const history = container.querySelector('[aria-label="Project incident history"]')
    expect(history.textContent).toContain('Replica unavailable')
    await click(byButton('Record incident'))
    expect(history.querySelectorAll('tbody tr')).toHaveLength(1)
    const select = container.querySelector('#monitoring-project')
    await act(async () => {
      select.value = '2'
      select.dispatchEvent(new Event('change', { bubbles: true }))
    })
    expect(container.textContent).not.toContain('Replica unavailable')
    expect(container.textContent).toContain('No incidents recorded for this project.')
  })

  it('does not record stale or unverifiable alerts and shows request failure safely', async () => {
    const id = 'c'.repeat(64)
    vi.spyOn(api, 'get').mockImplementation(async path => {
      if (path === '/projects') return response([{ id: 1, name: 'Checkout' }])
      if (path.endsWith('/incidents')) return response([])
      return response({ mode: 'argocd_api', alerts_mode: 'prometheus', alerts: [{ id, name: 'Firing' }, { name: 'Missing observation' }] })
    })
    const post = vi.spyOn(api, 'post').mockRejectedValue(new Error('private diagnostic'))
    vi.stubGlobal('confirm', vi.fn().mockReturnValue(true))
    await render(createElement(Monitoring))
    const table = container.querySelector('[aria-label="Project alerts"]')
    const buttons = [...table.querySelectorAll('button')]
    expect(buttons[1].disabled).toBe(true)
    await click(buttons[0])
    expect(post).toHaveBeenCalledTimes(1)
    expect(container.textContent).toContain('Could not record the firing alert.')
    expect(container.textContent).not.toContain('private diagnostic')
  })

  it('shows security findings from actual scans and updates them after running a scan', async () => {
    const scan = { id: 1, project_id: 7, scan_type: 'image', status: 'completed', critical_count: 0, high_count: 1, medium_count: 2, low_count: 3 }
    vi.spyOn(api, 'get').mockImplementation(async path => response(path === '/projects' ? [{ id: 7, name: 'Checkout' }] : [scan]))
    const scanPost = vi.spyOn(api, 'post').mockResolvedValue(response({ ...scan, id: 2, scan_type: 'source', critical_count: 2 }))
    await render(createElement(Security))
    expect([...container.querySelectorAll('.dashboard-metric-value')].map(node => node.textContent)).toEqual(['1', '6', '0', '1'])
    const scanButton = [...container.querySelectorAll('button')].find(node => /scan/i.test(node.textContent))
    await act(async () => {
      const type = container.querySelector('select[aria-label="Scan type"]')
      type.value = 'source'
      type.dispatchEvent(new Event('change', { bubbles: true }))
    })
    await click(scanButton)
    expect(scanPost).toHaveBeenCalledWith('/security/scan/project/7?scan_type=source')
    expect(container.textContent).toContain('Trivy scan completed')
    expect([...container.querySelectorAll('.dashboard-metric-value')].map(node => node.textContent)).toEqual(['2', '14', '2', '2'])
  })

  it('displays sanitized findings from each scan category and reports empty failed scans honestly', async () => {
    const source = {
      id: 1, project_id: 7, scan_type: 'source', status: 'completed',
      critical_count: 0, high_count: 2, medium_count: 1, low_count: 0,
      result_json: { ArtifactName: 'team/checkout', Results: [{
        Vulnerabilities: [{ VulnerabilityID: 'CVE-TEST-001', Severity: 'HIGH', PkgName: 'example-package', FixedVersion: '2.1' }],
        Misconfigurations: [{ ID: 'CFG-TEST-001', Severity: 'MEDIUM' }],
        Secrets: [{ RuleID: 'credential-rule', Severity: 'HIGH', Match: 'private-raw-match' }],
      }] },
    }
    const failed = {
      id: 2, project_id: 7, scan_type: 'secrets', status: 'failed',
      critical_count: 0, high_count: 0, medium_count: 0, low_count: 0,
    }
    vi.spyOn(api, 'get').mockImplementation(async path =>
      response(path === '/projects' ? [{ id: 7, name: 'Checkout' }] : [source, failed]))
    await render(createElement(Security))
    expect(container.textContent).toContain('CVE-TEST-001')
    expect(container.textContent).toContain('example-package')
    expect(container.textContent).toContain('Fix: 2.1')
    expect(container.textContent).toContain('CFG-TEST-001')
    expect(container.textContent).toContain('credential-rule')
    expect(container.textContent).not.toContain('private-raw-match')
    expect(container.textContent).toContain('None reported')
    expect(container.textContent).toContain('Scan failed or incomplete')
  })

})

describe('dashboard metric normalization', () => {
  it('classifies failed, pending and healthy states conservatively', () => {
    expect(podTone('NotReady')).toBe('failed')
    expect(podTone('ImagePullBackOff')).toBe('failed')
    expect(podTone('ContainerCreating')).toBe('warning')
    expect(podTone('Unknown')).toBe('unknown')
    expect(workloadCounts(pods)).toEqual({ healthy: 1, warning: 1, failed: 1, unknown: 0 })
  })

  it('aligns metric values by time rather than manufacturing missing values', () => {
    const t1 = '2026-12-21T01:00:00Z'
    const t2 = '2026-12-21T02:00:00Z'
    const result = mergeMetricSeries({ cpu: [{ timestamp: t1, value: 24 }, { timestamp: t2, value: 0 }], memory: [{ timestamp: t2, value: 63 }] })
    expect(result).toHaveLength(2)
    expect(result[0]).toMatchObject({ cpu: 24 })
    expect(result[0].memory).toBeUndefined()
    expect(result[1]).toMatchObject({ cpu: 0, memory: 63 })
    expect(mergeMetricSeries({ cpu: [{ timestamp: 'invalid', value: 5 }, { timestamp: t1 }], memory: null })).toEqual([{ time: expect.any(String), cpu: null }])
  })
})
