// @vitest-environment happy-dom
import { act, createElement } from 'react'
import { createRoot } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import ExternalProjectTelemetry from '../src/components/monitoring/ExternalProjectTelemetry'
import { api } from '../src/services/api'

const data = value => ({ data: { data: value } })
const path = '/monitoring/projects/7/external-connection'
const snapshot = { ready_pods: 2, pod_count: 3, container_restarts: 4, cpu_cores: 0.3, memory_mib: 200 }

describe('external project telemetry', () => {
  let root, container
  beforeEach(() => {
    vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
    container = document.createElement('div')
    document.body.append(container)
    root = createRoot(container)
  })
  afterEach(async () => {
    await act(async () => root.unmount())
    container.remove()
    vi.restoreAllMocks()
    vi.unstubAllGlobals()
  })

  async function render(projectId = '7') {
    await act(async () => root.render(createElement(MemoryRouter, null, createElement(ExternalProjectTelemetry, { key: projectId, projectId }))))
  }

  async function click(text) {
    const button = [...container.querySelectorAll('button')].find(node => node.textContent === text)
    expect(button).toBeTruthy()
    await act(async () => button.click())
  }

  it('connects, displays a one-time credential, rotates and revokes after confirmation', async () => {
    let mode = 'not_connected'
    const get = vi.spyOn(api, 'get').mockImplementation(async () => data({ mode }))
    const post = vi.spyOn(api, 'post').mockImplementation(async () => {
      mode = 'awaiting_data'
      return data({ token: 'example-write-only-credential' })
    })
    const remove = vi.spyOn(api, 'delete').mockImplementation(async () => {
      mode = 'not_connected'
      return data({})
    })
    const confirm = vi.fn().mockReturnValue(false)
    vi.stubGlobal('confirm', confirm)
    await render()
    expect(get).toHaveBeenCalledWith(path, expect.any(Object))
    await click('Connect external reporter')
    expect(post).toHaveBeenCalledWith(path)
    expect(container.textContent).toContain('Waiting for first report')
    expect(container.querySelector('[aria-label="Telemetry credential"]').textContent).toBe('example-write-only-credential')
    await click('Hide token')
    expect(container.textContent).not.toContain('example-write-only-credential')
    await click('Rotate reporter token')
    expect(post).toHaveBeenCalledTimes(1)
    confirm.mockReturnValue(true)
    await click('Rotate reporter token')
    expect(post).toHaveBeenCalledTimes(2)
    await click('Revoke reporter')
    expect(remove).toHaveBeenCalledWith(path)
    expect(container.textContent).toContain('Not connected')
    expect(container.textContent).not.toContain('example-write-only-credential')
  })

  it('shows actual measurements, missing metrics and stale reports without mixing projects', async () => {
    const timestamp = '2026-12-25T09:00:00Z'
    vi.spyOn(api, 'get').mockImplementation(async route => {
      if (route.includes('/7/')) return data({ mode: 'live', snapshot, received_at: timestamp })
      if (route.includes('/8/')) return data({ mode: 'stale', snapshot, received_at: timestamp })
      return data({ mode: 'live', snapshot: { ...snapshot, cpu_cores: null, memory_mib: null } })
    })
    await render()
    expect(container.textContent).toContain('Receiving reports')
    expect(container.querySelector('a').getAttribute('href')).toBe('/app/logs/external/7')
    expect(container.textContent).toContain('2/3')
    expect(container.textContent).toContain('0.3 cores')
    expect(container.textContent).toContain('200 MiB')
    expect(container.textContent).toContain('Last received')
    await render('8')
    expect(container.textContent).toContain('Current metrics are unavailable')
    expect(container.textContent).not.toContain('200 MiB')
    await render('9')
    expect([...container.querySelectorAll('[aria-label="External project metrics"] .dashboard-metric-value')].map(el => el.textContent)).toEqual(['2/3', '4', '—', '—'])
    expect([...container.querySelectorAll('[aria-label="External HTTP readings"] .dashboard-metric-value')].map(el => el.textContent)).toEqual(['—', '—', '—'])
  })

  it('renders only the selected project’s actual HTTP readings and preserves idle and stale states', async () => {
    const http = { requests_per_minute: 120.5, error_rate_percent: 2.5, p95_latency_ms: 82.1 }
    const get = vi.spyOn(api, 'get').mockImplementation(async route => {
      if (route.includes('/7/')) return data({ mode: 'live', snapshot: { ...snapshot, ...http } })
      if (route.includes('/8/')) return data({ mode: 'live', snapshot: { ...snapshot, requests_per_minute: 0, error_rate_percent: null, p95_latency_ms: null } })
      return data({ mode: 'stale', snapshot: { ...snapshot, ...http } })
    })
    const values = () => [...container.querySelectorAll('[aria-label="External HTTP readings"] .dashboard-metric-value')].map(el => el.textContent)
    await render()
    expect(get).toHaveBeenCalledWith(path, expect.any(Object))
    expect(values()).toEqual(['120.5 req/min', '2.5%', '82.1 ms'])
    expect(container.textContent).toContain('Self-reported five-minute aggregates')
    await render('8')
    expect(values()).toEqual(['0 req/min', '—', '—'])
    expect(container.textContent).not.toContain('120.5')
    await render('9')
    expect(container.textContent).toContain('Current metrics are unavailable')
    expect(values()).toEqual([])
    expect(container.textContent).not.toContain('82.1 ms')
  })

  it('reports connection and mutation errors without leaking diagnostics', async () => {
    const get = vi.spyOn(api, 'get').mockRejectedValue(new Error('private upstream diagnostic'))
    await render()
    expect(container.textContent).toContain('Unavailable')
    expect(container.textContent).not.toContain('private upstream diagnostic')
    expect(container.querySelector('button')).toBeNull()
    get.mockResolvedValue(data({ mode: 'disabled' }))
    await render('8')
    expect(container.textContent).toContain('Monitoring disabled')
    expect(container.querySelector('button')).toBeNull()
    get.mockResolvedValue(data({ mode: 'not_connected' }))
    vi.spyOn(api, 'post').mockRejectedValue(new Error('private upstream diagnostic'))
    await render('9')
    await click('Connect external reporter')
    expect(container.querySelector('[role="alert"]').textContent).toContain('Could not update the external connection')
    expect(container.textContent).not.toContain('private upstream diagnostic')
  })
})
