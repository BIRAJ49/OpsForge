// @vitest-environment happy-dom
import { act, createElement } from 'react'
import { createRoot } from 'react-dom/client'
import { MotionGlobalConfig } from 'framer-motion'
import { MemoryRouter, useLocation } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { WorkspaceLayout } from '../src/components/layout/Sidebar'
import { WorkloadMap } from '../src/components/ui/WorkloadMap'
import { podTone, workloadCounts } from '../src/utils/workloadStatus'
import { mergeMetricSeries } from '../src/utils/metricSeries'

const pods = [
  { name: 'api', namespace: 'production', node: 'worker-a', status: 'Running', restarts: 0 },
  { name: 'worker', namespace: 'production', status: 'CrashLoopBackOff', restarts: 7 },
  { name: 'cache', namespace: 'development', status: 'Pending', restarts: 0 },
]

function Location() { return createElement('output', {}, useLocation().pathname) }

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
    expect(container.querySelector('output').textContent).toBe('/generate')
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
  })
})
