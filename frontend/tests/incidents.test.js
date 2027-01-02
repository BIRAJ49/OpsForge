// @vitest-environment happy-dom
import { createElement } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import Incidents from '../src/pages/Incidents'
import { api } from '../src/services/api'
import { refused, response, setUpPage, unreachable } from './page'

const outage = {
  id: 7, project_id: 1, title: 'Checkout unavailable', affected_service: 'checkout', severity: 'high',
  status: 'open', source: 'prometheus', created_at: '2026-12-04T12:00:00Z',
}
const lag = { ...outage, id: 8, project_id: 2, title: 'Worker lag', severity: 'critical', source: 'manual' }

describe('incidents', () => {
  const page = setUpPage()
  let incidents, projects, post
  beforeEach(() => {
    incidents = [outage, lag]
    projects = [{ id: 1, name: 'Shop' }, { id: 2, name: 'Blog' }]
    vi.spyOn(api, 'get').mockImplementation(async (path) => response(path === '/projects' ? projects : incidents))
    post = vi.spyOn(api, 'post')
  })
  const open = (path = '/app/incidents') => page.show(createElement(Incidents), path)
  const facts = () => Object.fromEntries(page.all('.incident-metadata > div').map((node) => [node.querySelector('dt').textContent, node.querySelector('dd').textContent]))

  it('opens the newest incident and switches to the one that is chosen', async () => {
    await open()
    expect(page.find('#incident-detail-title').textContent).toBe('Checkout unavailable')
    expect(page.find('.incident-queue-header').textContent).toBe('Newest first2 incidents')
    expect(facts()).toMatchObject({ Severity: 'High', Status: 'Open', Service: 'checkout', Source: 'Prometheus alert' })
    expect(page.text()).toContain('Not known yet.')
    await page.click(page.all('.incident-queue-row')[1])
    expect(page.find('#incident-detail-title').textContent).toBe('Worker lag')
    expect(page.all('.incident-queue-row').map((row) => row.getAttribute('aria-pressed'))).toEqual(['false', 'true'])
    expect(page.control('Ask OpsMind').getAttribute('href')).toBe('/app/opsmind?project=2&source=diagnosis&record=8')
  })

  it('shows a suggested cause with its fix and says where it comes from', async () => {
    const writeText = vi.spyOn(navigator.clipboard, 'writeText').mockResolvedValue()
    post.mockResolvedValue(response({
      root_cause: 'Connection pool limit', suggested_fix: 'Raise the limit.', prevention_advice: 'Watch the pool.', recommended_command: 'kubectl get pods',
    }))
    await open()
    await page.press('Suggest a cause')
    expect(post).toHaveBeenCalledWith('/incidents/7/analyze')
    expect(page.texts('.incident-detail-body h3')).toEqual(['Likely cause', 'Suggested fix', 'To prevent it'])
    expect(page.find('.incident-detail-body').textContent).toContain('Connection pool limit')
    expect(page.text()).toContain('Suggested by fixed rules')
    await page.press('Copy')
    expect(writeText).toHaveBeenCalledWith('kubectl get pods')
    writeText.mockRejectedValue(new Error('denied'))
    await page.press('Copied')
    expect(page.find('[role="alert"]').textContent).toContain('did not allow copying')
  })

  it('records a restart or rollback as a request and links to it', async () => {
    post
      .mockResolvedValueOnce(response({ id: 21, parameters: { workload: 'checkout' }, requires_admin_approval: false }))
      .mockResolvedValueOnce(response({ id: 22, parameters: { revision: 'a'.repeat(40) }, requires_admin_approval: true }))
    await open()
    await page.press('Request restart')
    expect(post).toHaveBeenLastCalledWith('/incidents/7/restart')
    expect(page.find('.notice').textContent).toBe('Restart of checkout recorded as request #21. It waits until you execute it. Open healing actions')
    expect(page.find('.notice a').getAttribute('href')).toBe('/app/healing-actions')
    await page.press('Request rollback')
    expect(post).toHaveBeenLastCalledWith('/incidents/7/rollback')
    expect(page.find('.notice').textContent).toContain('Rollback to aaaaaaaaaaaa recorded as request #22. An admin has to approve it first.')
  })

  it('closes an incident and stops offering to close it again', async () => {
    post.mockResolvedValue(response({ status: 'resolved', resolved_at: '2026-12-04T13:00:00Z' }))
    await open()
    await page.press('Mark as resolved')
    expect(post).toHaveBeenCalledWith('/incidents/7/resolve')
    expect(facts()).toMatchObject({ Status: 'Resolved' })
    expect(facts().Resolved).toBeTruthy()
    expect(page.control('Mark as resolved')).toBeUndefined()
    expect(page.control('Suggest a cause')).toBeDefined()
  })

  it('explains why an action was refused without showing internals', async () => {
    post.mockRejectedValueOnce(refused('INCIDENT_TARGET_UNKNOWN')).mockRejectedValueOnce(unreachable())
    await open()
    await page.press('Request restart')
    expect(page.find('[role="alert"]').textContent).toContain('This incident does not name a deployment.')
    await page.press('Request rollback')
    expect(page.find('[role="alert"]').textContent).toBe('The rollback could not be requested. Try again in a moment.')
  })

  it('offers no change of an app that this server does not run', async () => {
    projects = projects.map((project) => ({ ...project, can_deploy: false }))
    await open()
    expect(page.texts('[aria-label="Incident actions"] button')).toEqual(['Suggest a cause', 'Mark as resolved'])
    incidents = []
    await page.show(createElement(Incidents), '/again')
    expect(page.text()).toContain('You can record one from an alert on the Monitoring page.')
  })

  it('treats a report from outside as unverified and only lets a person close it', async () => {
    incidents = [{ ...outage, source: 'external_reporter' }]
    await open()
    expect(page.text()).toContain('OpsForge cannot verify it')
    expect(page.texts('[aria-label="Incident actions"] button')).toEqual(['Mark as resolved'])
    expect(page.find('.incident-queue-header').textContent).toContain('1 incident')
  })

  it('shows one project at a time and keeps the choice in the address', async () => {
    await open('/app/incidents?project=2')
    expect(page.text()).not.toContain('Checkout unavailable')
    expect(page.find('#incident-detail-title').textContent).toBe('Worker lag')
    await page.choose('select[aria-label="Project"]', '')
    expect(page.address()).toBe('/app/incidents')
    expect(page.all('.incident-queue-row')).toHaveLength(2)
    await page.choose('select[aria-label="Project"]', '1')
    expect(page.address()).toBe('/app/incidents?project=1')
    expect(page.all('.incident-queue-row')).toHaveLength(1)
  })

  it('tells an empty list from an empty project', async () => {
    projects = [{ id: 1, name: 'Shop' }]
    incidents = [lag]
    await open('/app/incidents?project=1')
    expect(page.text()).toContain('This project has no incidents.')
    expect(page.find('select')).toBeNull()
    incidents = []
    await open('/app/incidents')
    expect(page.text()).toContain('No incidents. You can record one from an alert')
  })

  it('shows an error instead of an empty list and loads again on Retry', async () => {
    api.get.mockRejectedValue(unreachable())
    await open()
    expect(page.find('[role="alert"]').textContent).toBe('The incidents could not be loaded. Check your connection, then try again.')
    expect(page.text()).not.toContain('No incidents.')
    expect(page.text()).not.toContain('private diagnostic')
    api.get.mockResolvedValue(response([outage]))
    await page.press('Retry')
    expect(page.find('[role="alert"]')).toBeNull()
    expect(page.find('#incident-detail-title').textContent).toBe('Checkout unavailable')
  })
})
