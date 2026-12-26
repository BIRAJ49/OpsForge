// @vitest-environment happy-dom
import { act, createElement } from 'react'
import { createRoot } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import ExternalProjectAlerts from '../src/components/monitoring/ExternalProjectAlerts'
import Incidents from '../src/pages/Incidents'
import { api } from '../src/services/api'

const projectId = '7'
const path = '/monitoring/projects/7/external-alerts'
const alert = {
  id: 'a'.repeat(64),
  title: 'External workload readiness: 1/3 pods ready',
  summary: 'The reporter observed unready pods; the cause is not verified.',
  severity: 'medium', pod_count: 3, ready_pods: 1,
}
const stamp = '2026-12-26T01:00:00Z'
const data = value => ({ data: { data: value } })

describe('external project alerts', () => {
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

  async function render(component) {
    await act(async () => root.render(createElement(MemoryRouter, null, component)))
  }

  async function click(label) {
    const button = [...container.querySelectorAll('button')].find(node => node.textContent.trim() === label)
    expect(button).toBeTruthy()
    await act(async () => button.click())
  }

  it('requires confirmation and records the current observation, without remediation', async () => {
    let result = { mode: 'live', received_at: stamp, items: [alert] }
    const get = vi.spyOn(api, 'get').mockImplementation(async () => data(result))
    const post = vi.spyOn(api, 'post').mockResolvedValue(data({ id: 83 }))
    const confirm = vi.fn().mockReturnValue(false)
    vi.stubGlobal('confirm', confirm)
    await render(createElement(ExternalProjectAlerts, { projectId, reload: 0 }))
    expect(get).toHaveBeenCalledWith(path, expect.any(Object))
    expect(container.textContent).toContain('1/3 pods ready')
    expect(container.textContent).toContain('cause is not verified')
    expect(container.textContent).toContain('Last report:')
    await click('Record external incident')
    expect(post).not.toHaveBeenCalled()
    confirm.mockReturnValue(true)
    await click('Record external incident')
    expect(post).toHaveBeenCalledWith(`${path}/${alert.id}/incident`)
    expect(container.textContent).toContain('No remediation requested')
    expect(container.querySelector('a[href="/app/incidents?project=7"]')).toBeTruthy()
    result = { mode: 'stale', received_at: stamp, items: [alert] }
    await render(createElement(ExternalProjectAlerts, { projectId, reload: 1 }))
    expect(container.textContent).toContain('current conditions are unknown')
    expect(container.textContent).not.toContain('1/3 pods ready')
    expect(container.querySelector('button')).toBeNull()
  })

  it('distinguishes a connected but healthy report from unavailable data and hides private diagnostics', async () => {
    const get = vi.spyOn(api, 'get').mockResolvedValue(data({ mode: 'not_connected', items: [] }))
    const post = vi.spyOn(api, 'post').mockRejectedValue(new Error('private backend diagnostic'))
    vi.stubGlobal('confirm', vi.fn().mockReturnValue(true))
    await render(createElement(ExternalProjectAlerts, { key: 'one', projectId, reload: 0 }))
    expect(container.textContent).toContain('Connect an external reporter')
    get.mockResolvedValue(data({ mode: 'awaiting_data', items: [] }))
    await render(createElement(ExternalProjectAlerts, { key: 'two', projectId: '8', reload: 0 }))
    expect(container.textContent).toContain('Waiting for the first telemetry report')
    get.mockResolvedValue(data({ mode: 'live', items: [] }))
    await render(createElement(ExternalProjectAlerts, { key: 'three', projectId: '9', reload: 0 }))
    expect(container.textContent).toContain('does not verify application health')
    get.mockRejectedValue(new Error('private diagnostic'))
    await render(createElement(ExternalProjectAlerts, { key: 'four', projectId: '10', reload: 0 }))
    expect(container.textContent).toContain('External alert data unavailable')
    get.mockResolvedValue(data({ mode: 'live', items: [alert] }))
    await render(createElement(ExternalProjectAlerts, { key: 'five', projectId: '11', reload: 0 }))
    await click('Record external incident')
    expect(post).toHaveBeenCalledOnce()
    expect(container.textContent).toContain('Could not record the external condition')
    expect(container.textContent).not.toContain('private backend diagnostic')
  })

  it('marks external incident records as unverified and offers only manual resolution', async () => {
    vi.spyOn(api, 'get').mockResolvedValue(data([{
      id: 83, project_id: 7, title: alert.title, source: 'external_reporter',
      severity: 'medium', affected_service: 'External deployment', status: 'open', created_at: stamp,
    }]))
    const post = vi.spyOn(api, 'post').mockResolvedValue(data({ status: 'resolved' }))
    await render(createElement(Incidents))
    expect(container.textContent).toContain('External · self-reported')
    expect(container.textContent).toContain('unverified external observation')
    expect(container.textContent).not.toContain('Analyze with AI')
    expect(container.textContent).not.toContain('Rollback')
    expect(container.querySelector('a[href="/app/opsmind?project=7&source=diagnosis&record=83"]')).toBeTruthy()
    await click('Resolve')
    expect(post).toHaveBeenCalledWith('/incidents/83/resolve')
    expect(container.querySelector('#incident-detail .incident-status').textContent).toBe('resolved')
  })
})
