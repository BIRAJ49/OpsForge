// @vitest-environment happy-dom

import { act, createElement } from 'react'
import { createRoot } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import Logs from '../src/pages/Logs'
import { api } from '../src/services/api'

function response(data) {
  return { data: { data } }
}

describe('Logs namespace selection', () => {
  let container
  let root
  let get

  const namespaceMenu = () => container.querySelector('select[aria-label="Namespace"]')
  const logPaths = () => get.mock.calls.map(([path]) => path).filter(path => path.startsWith('/logs?'))

  beforeEach(() => {
    vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
    container = document.createElement('div')
    document.body.append(container)
    root = createRoot(container)
    get = vi.spyOn(api, 'get').mockImplementation(async (path) => {
      if (path === '/projects') return response([])
      if (path.startsWith('/logs/services?')) return response(['api'])
      if (path.startsWith('/logs?')) return response({ rows: [], mode: 'loki' })
      throw new Error(`Unexpected request ${path}`)
    })
  })

  afterEach(async () => {
    if (root) await act(async () => root.unmount())
    container.remove()
    vi.restoreAllMocks()
    vi.unstubAllGlobals()
  })

  async function renderLogs() {
    await act(async () => root.render(createElement(MemoryRouter, null, createElement(Logs))))
  }

  it('deduplicates project namespaces and loads logs for the selected one', async () => {
    get.mockResolvedValueOnce(response([
      { namespace: 'opsforge-tenant-00000000000000000000000000000002-staging' },
      { namespace: 'opsforge-tenant-00000000000000000000000000000001-dev' },
      { namespace: 'opsforge-tenant-00000000000000000000000000000001-dev' },
      { namespace: '' },
    ]))

    await renderLogs()

    const menu = namespaceMenu()
    expect(Array.from(menu.options, option => option.value)).toEqual(['opsforge-tenant-00000000000000000000000000000001-dev', 'opsforge-tenant-00000000000000000000000000000002-staging'])
    expect(menu.disabled).toBe(false)
    expect(menu.value).toBe('opsforge-tenant-00000000000000000000000000000001-dev')
    expect(get).toHaveBeenCalledWith('/logs/services?namespace=opsforge-tenant-00000000000000000000000000000001-dev')
    expect(logPaths()).toEqual(['/logs?namespace=opsforge-tenant-00000000000000000000000000000001-dev&limit=500'])

    await act(async () => {
      menu.value = 'opsforge-tenant-00000000000000000000000000000002-staging'
      menu.dispatchEvent(new Event('change', { bubbles: true }))
    })

    expect(get).toHaveBeenCalledWith('/logs/services?namespace=opsforge-tenant-00000000000000000000000000000002-staging')
    expect(logPaths().at(-1)).toBe('/logs?namespace=opsforge-tenant-00000000000000000000000000000002-staging&limit=500')
    expect(container.querySelector('.logs-terminal-namespace').textContent).toBe('opsforge-tenant-00000000000000000000000000000002-staging')
  })

  it.each([['2', true], ['99', false]])('honors the requested project link %s without falling back to another project', async (projectId, found) => {
    window.history.replaceState(null, '', `/app/logs?project=${projectId}`)
    try {
      get.mockResolvedValueOnce(response([
        { id: 1, namespace: 'opsforge-tenant-00000000000000000000000000000001-dev' },
        { id: 2, namespace: 'opsforge-tenant-00000000000000000000000000000002-dev' },
      ]))
      await renderLogs()
      expect(logPaths()).toEqual(found ? ['/logs?namespace=opsforge-tenant-00000000000000000000000000000002-dev&limit=500'] : [])
    } finally {
      window.history.replaceState(null, '', '/')
    }
  })

  it('does not request logs when there are no isolated projects', async () => {
    await renderLogs()

    expect(namespaceMenu().disabled).toBe(true)
    expect(namespaceMenu().textContent).toBe('No isolated project')
    expect(logPaths()).toEqual([])
  })

  it('does not request logs when project namespaces fail to load', async () => {
    get.mockRejectedValueOnce(new Error('Projects unavailable'))

    await renderLogs()

    expect(namespaceMenu().disabled).toBe(true)
    expect(logPaths()).toEqual([])
  })

  it('aborts namespace discovery and skips log requests if the page closes first', async () => {
    let signal
    get.mockImplementationOnce((_path, config) => {
      signal = config.signal
      return new Promise((_, reject) => {
        signal.addEventListener('abort', () => reject(new Error('Request aborted')), { once: true })
      })
    })

    await renderLogs()
    await act(async () => root.unmount())
    root = null

    expect(signal.aborted).toBe(true)
    expect(logPaths()).toEqual([])
  })
  function byButton(text) {
    return [...container.querySelectorAll('button')].find(node => node.textContent.trim() === text)
  }

  async function click(text) {
    await act(async () => byButton(text).click())
  }

  async function change(selector, value) {
    await act(async () => {
      const element = container.querySelector(selector)
      element.value = value
      element.dispatchEvent(new Event('change', { bubbles: true }))
    })
  }

  it('reads a bounded pod tail for the selected project and previous container instance', async () => {
    const namespace = 'opsforge-tenant-00000000000000000000000000000001-dev'
    get.mockImplementation(async path => {
      if (path === '/projects') return response([{ id: 1, name: 'Checkout', namespace }])
      if (path.endsWith('/targets')) return response({
        mode: 'kubernetes', truncated: true,
        targets: [{ pod: 'api-pod', containers: ['api', 'sidecar'] }, { pod: 'worker-pod', containers: ['worker'] }],
      })
      if (path.includes('/pod?')) return response({
        mode: 'kubernetes', truncated: true,
        rows: [
          { timestamp: '2026-12-26T03:00:00Z', message: 'Ready' },
          { timestamp: '2026-12-26T03:01:00Z', message: 'Request failed' },
        ],
      })
      if (path.startsWith('/logs/services')) return response([])
      return response({ mode: 'loki', rows: [] })
    })
    await renderLogs()
    await click('Pod logs')
    expect(get.mock.calls.some(([path]) => path === '/logs/projects/1/targets')).toBe(true)
    expect(get.mock.calls.some(([path]) => path.includes('/pod?'))).toBe(false)
    expect(container.textContent).toContain('Only the first 100 pods')
    await change('select[aria-label="Container"]', 'sidecar')
    await change('select[aria-label="Time window"]', '5')
    await act(async () => container.querySelector('input[type="checkbox"]').click())
    await click('Load log tail')
    expect(get.mock.calls.some(([path]) => path === '/logs/projects/1/pod?pod=api-pod&container=sidecar&previous=true&minutes=5&limit=200')).toBe(true)
    expect(container.textContent).toContain('Request failed')
    expect(container.textContent).toContain('tail may be incomplete')
    const filter = container.querySelector('input[aria-label="Filter loaded lines"]')
    await act(async () => {
      const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set
      setter.call(filter, 'failed')
      filter.dispatchEvent(new Event('input', { bubbles: true }))
    })
    expect(container.querySelectorAll('.logs-terminal-message')).toHaveLength(1)
    expect(container.querySelector('.logs-terminal-message').textContent).toBe('Request failed')
    await change('select[aria-label="Pod"]', 'worker-pod')
    expect(container.querySelector('.logs-terminal-message')).toBeNull()
    await click('Load log tail')
    expect(get.mock.calls.some(([path]) => path.includes('pod=worker-pod&container=worker'))).toBe(true)
    await click('Refresh')
    expect(get.mock.calls.filter(([path]) => path === '/logs/projects/1/targets')).toHaveLength(2)
  })

  it.each([
    ['disabled', 'Monitoring is disabled'],
    ['not_connected', 'not connected or verified'],
    ['unavailable', 'Kubernetes pod logs are unavailable'],
    ['empty', 'No pods found'],
    ['error', 'Kubernetes pod logs are unavailable'],
  ])('shows pod inventory state %s without leaking provider errors', async (mode, message) => {
    get.mockImplementation(async path => {
      if (path === '/projects') return response([{ id: 1, namespace: 'opsforge-tenant-00000000000000000000000000000001-dev' }])
      if (path.endsWith('/targets')) {
        if (mode === 'error') throw new Error('private provider diagnostic')
        return response({ mode: mode === 'empty' ? 'kubernetes' : mode, targets: [] })
      }
      if (path.startsWith('/logs/services')) return response([])
      return response({ mode: 'loki', rows: [] })
    })
    await renderLogs()
    await click('Pod logs')
    expect(container.textContent).toContain(message)
    expect(container.textContent).not.toContain('private provider diagnostic')
    expect(byButton('Load log tail')).toBeUndefined()
  })

  it('clears pod logs on project switching and reports rejected reads', async () => {
    get.mockImplementation(async path => {
      if (path === '/projects') return response([
        { id: 1, namespace: 'opsforge-tenant-00000000000000000000000000000001-dev' },
        { id: 2, namespace: 'opsforge-tenant-00000000000000000000000000000002-dev' },
      ])
      if (path.endsWith('/targets')) return response({ mode: 'kubernetes', targets: [{ pod: 'api', containers: ['app'] }] })
      if (path.startsWith('/logs/projects/1/pod?')) return response({
        mode: 'kubernetes', rows: [{ timestamp: '2026-12-26T03:00:00Z', message: 'Project one only' }],
      })
      if (path.startsWith('/logs/projects/2/pod?')) throw new Error('private upstream detail')
      if (path.startsWith('/logs/services')) return response([])
      return response({ mode: 'loki', rows: [] })
    })
    await renderLogs()
    await click('Pod logs')
    await click('Load log tail')
    expect(container.textContent).toContain('Project one only')
    await change('select[aria-label="Namespace"]', 'opsforge-tenant-00000000000000000000000000000002-dev')
    expect(container.textContent).not.toContain('Project one only')
    await click('Load log tail')
    expect(container.textContent).toContain('Kubernetes pod logs are unavailable.')
    expect(container.textContent).not.toContain('private upstream detail')
    await click('Loki logs')
    expect(container.querySelector('select[aria-label="Service"]')).toBeTruthy()
  })

})
