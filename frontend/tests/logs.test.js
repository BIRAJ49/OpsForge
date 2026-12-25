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
})
