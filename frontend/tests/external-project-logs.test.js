// @vitest-environment happy-dom
import { act, createElement } from 'react'
import { createRoot } from 'react-dom/client'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import ExternalProjectLogs from '../src/pages/ExternalProjectLogs'
import { api } from '../src/services/api'

const path = '/monitoring/projects/7/external-logs'
const timestamp = '2026-12-26T01:00:00Z'
const snapshot = {
  pod: 'checkout-api', container: 'worker', previous: true, truncated: true,
  rows: [{ timestamp, message: 'Service ready' }, { timestamp, message: '[REDACTED]' }],
}
const data = (mode, extra = {}) => ({ data: { data: { mode, project_name: 'Checkout', ...extra } } })

describe('external logs', () => {
  let container, root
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

  async function render(id = '7') {
    await act(async () => root.render(createElement(MemoryRouter, { key: id, initialEntries: [`/app/logs/external/${id}`] },
      createElement(Routes, null, createElement(Route, { path: '/app/logs/external/:projectId', element: createElement(ExternalProjectLogs) })))))
  }

  async function click(label) {
    const button = [...container.querySelectorAll('button')].find(element => element.textContent === label)
    expect(button).toBeTruthy()
    await act(async () => button.click())
  }

  it('opts in explicitly, refreshes a real reported tail, filters it and disables sharing', async () => {
    let state = data('disabled')
    const get = vi.spyOn(api, 'get').mockImplementation(async () => state)
    const post = vi.spyOn(api, 'post').mockImplementation(async () => {
      state = data('awaiting_data')
      return state
    })
    const remove = vi.spyOn(api, 'delete').mockImplementation(async () => {
      state = data('disabled')
      return state
    })
    const confirm = vi.fn().mockReturnValue(false)
    vi.stubGlobal('confirm', confirm)
    await render()
    expect(get).toHaveBeenCalledWith(path, expect.any(Object))
    expect(container.textContent).toContain('Log sharing is disabled')
    await click('Enable log sharing')
    expect(post).not.toHaveBeenCalled()
    confirm.mockReturnValue(true)
    await click('Enable log sharing')
    expect(post).toHaveBeenCalledWith(path)
    expect(container.textContent).toContain('Waiting for the first log report')
    state = data('live', { snapshot, received_at: timestamp })
    await click('Refresh')
    expect(container.textContent).toContain('checkout-api')
    expect(container.textContent).toContain('Previous instance')
    expect(container.textContent).toContain('incomplete or truncated')
    expect(container.querySelector('pre').textContent).toContain('Service ready')
    const input = container.querySelector('input')
    await act(async () => {
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(input, 'redacted')
      input.dispatchEvent(new Event('input', { bubbles: true }))
    })
    expect(container.querySelector('pre').textContent).not.toContain('Service ready')
    await act(async () => {
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(input, 'missing')
      input.dispatchEvent(new Event('input', { bubbles: true }))
    })
    expect(container.textContent).toContain('No matching log messages')
    state = data('stale', { snapshot, received_at: timestamp })
    await click('Refresh')
    expect(container.textContent).toContain('last tail is hidden')
    expect(container.querySelector('pre')).toBeNull()
    await click('Disable log sharing')
    expect(remove).toHaveBeenCalledWith(path)
    expect(container.textContent).toContain('Log sharing is disabled')
  })

  it('shows missing connection, unavailable service and denied changes without leaking details', async () => {
    const get = vi.spyOn(api, 'get').mockResolvedValue(data('not_connected'))
    await render()
    expect(container.textContent).toContain('Connect an external reporter')
    expect(container.querySelector('a[href="/app/monitoring"]')).toBeTruthy()
    expect(container.querySelector('a[href="/app/opsmind?project=7&source=diagnosis"]')).toBeTruthy()
    get.mockResolvedValue(data('monitoring_disabled'))
    await render('8')
    expect(container.textContent).toContain('Project monitoring is disabled')
    get.mockRejectedValue(new Error('internal diagnostic'))
    await render('9')
    expect(container.textContent).toContain('External logs are unavailable')
    get.mockResolvedValue(data('disabled'))
    await render('10')
    vi.stubGlobal('confirm', vi.fn().mockReturnValue(true))
    vi.spyOn(api, 'post').mockRejectedValue(new Error('internal diagnostic'))
    await click('Enable log sharing')
    expect(container.querySelector('[role="alert"]').textContent).toContain('Could not update log sharing')
    expect(container.textContent).not.toContain('internal diagnostic')
    get.mockResolvedValue(data('live', { snapshot: { ...snapshot, rows: [], previous: false, truncated: false } }))
    await render('11')
    expect(container.textContent).toContain('Current instance')
    expect(container.textContent).toContain('No matching log messages')
  })
})
