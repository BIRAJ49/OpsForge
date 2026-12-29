// @vitest-environment happy-dom
import { createElement } from 'react'
import { Route, Routes } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import ExternalProjectLogs from '../src/pages/ExternalProjectLogs'
import { api } from '../src/services/api'
import { response, setUpPage, unreachable } from './page'

const endpoint = '/monitoring/projects/7/external-logs'
const timestamp = '2026-12-26T01:00:00Z'
const snapshot = {
  pod: 'checkout-api', container: 'worker', previous: true, truncated: true,
  rows: [{ timestamp, message: 'Service ready' }, { timestamp, message: '[REDACTED]' }],
}

describe('logs from an external reporter', () => {
  const page = setUpPage()
  let state
  beforeEach(() => {
    state = { mode: 'disabled' }
    vi.spyOn(api, 'get').mockImplementation(async () => response({ project_name: 'Checkout', ...state }))
    vi.stubGlobal('confirm', vi.fn(() => true))
  })
  const open = () => page.show(createElement(Routes, null, createElement(Route, { path: '/app/logs/external/:projectId', element: createElement(ExternalProjectLogs) })), '/app/logs/external/7')
  const lines = () => page.texts('.log-line-message')

  it('shares the logs only after asking and stops again', async () => {
    const post = vi.spyOn(api, 'post').mockImplementation(async () => { state = { mode: 'awaiting_data' }; return response(state) })
    const remove = vi.spyOn(api, 'delete').mockImplementation(async () => { state = { mode: 'disabled' }; return response(state) })
    vi.mocked(confirm).mockReturnValueOnce(false)
    await open()
    expect(api.get).toHaveBeenCalledWith(endpoint, expect.any(Object))
    expect(page.text()).toContain('The latest lines that the reporter of Checkout sent.')
    expect(page.text()).toContain('The reporter does not share its logs.')
    await page.press('Share logs')
    expect(post).not.toHaveBeenCalled()
    await page.press('Share logs')
    expect(confirm.mock.calls[1][0]).toContain('Only agree when the application does not log passwords or personal data.')
    expect(post).toHaveBeenCalledWith(endpoint)
    expect(page.text()).toContain('Waiting for the reporter to send its first lines.')
    await page.press('Stop sharing logs')
    expect(remove).toHaveBeenCalledWith(endpoint)
    expect(page.text()).toContain('The reporter does not share its logs.')
  })

  it('shows and searches the reported lines, and hides them once they are old', async () => {
    state = { mode: 'live', snapshot, received_at: timestamp }
    await open()
    expect(page.find('.log-terminal-header').textContent).toBe('checkout-apiworker, before the last restart2 lines')
    expect(page.text()).toContain('Some lines were too long or too many and were left out.')
    await page.type('input[type="search"]', 'redacted')
    expect(lines()).toEqual(['[REDACTED]'])
    await page.type('input[type="search"]', 'missing')
    expect(page.text()).toContain('No line contains this text.')
    state = { mode: 'stale', snapshot, received_at: timestamp }
    await page.press('Refresh')
    expect(page.text()).toContain('so its last lines are hidden.')
    expect(page.text()).toContain('Last report')
    expect(page.find('.log-terminal')).toBeNull()
    state = { mode: 'live', snapshot: { ...snapshot, rows: [], previous: false, truncated: false } }
    await page.press('Refresh')
    expect(page.text()).toContain('worker, running now')
    expect(page.text()).toContain('The reporter sent no lines.')
  })

  it.each([
    ['not_connected', 'No external reporter is connected to this project.', 'Open monitoring', '/app/monitoring?project=7'],
    ['monitoring_disabled', 'Monitoring is switched off for this project.', 'Open projects', '/app/projects'],
  ])('leads to what is missing (%s)', async (mode, text, label, address) => {
    state = { mode }
    await open()
    expect(page.text()).toContain(text)
    expect(page.control(label).getAttribute('href')).toBe(address)
    expect(page.control('Stop sharing logs')).toBeUndefined()
  })

  it('explains failures without internals', async () => {
    vi.spyOn(api, 'post').mockRejectedValue(unreachable())
    await open()
    await page.press('Share logs')
    expect(page.find('[role="alert"]').textContent).toBe('Log sharing could not be changed. Try again in a moment.')
    api.get.mockRejectedValue(unreachable())
    await page.press('Refresh')
    expect(page.texts('[role="alert"]')).toContain('The external logs could not be loaded. Check your connection, then try again.')
    expect(page.text()).not.toContain('private diagnostic')
    state = { mode: 'disabled' }
    api.get.mockImplementation(async () => response(state))
    await page.press('Retry')
    expect(page.control('Share logs')).toBeDefined()
  })
})
