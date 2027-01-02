// @vitest-environment happy-dom

import { act, createElement } from 'react'
import { createRoot } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import HealingActions from '../src/pages/HealingActions'
import { api } from '../src/services/api'
import { later } from './page'

const response = data => ({ data: { data } })
const refused = code => ({ response: { data: { error_code: code } } })
const head = 'a'.repeat(40)
const prior = 'b'.repeat(40)
const pullRequest = 'https://github.com/example/shop/pull/12'
const application = {
  registered: true, rollback_enabled: true, current_revision: head,
  resources: [{ kind: 'Service', name: 'shop' }, { kind: 'Deployment', name: 'shop-backend' }],
  history: [
    { revision: head, deployedAt: '2026-12-02T10:00:00Z', rollback_candidate: true },
    { revision: prior, deployedAt: '2026-12-01T10:00:00Z', rollback_candidate: true },
    { revision: 'c'.repeat(40), deployedAt: '2026-11-30T10:00:00Z', rollback_candidate: false },
  ],
}
const restart = { id: 5, project_id: 7, project_name: 'Shop', action_type: 'restart deployment', status: 'requested', parameters: { workload: 'shop-backend' }, created_at: '2026-12-04T12:00:00Z' }

describe('healing actions', () => {
  let container, root, post, rows, status, preview
  beforeEach(() => {
    vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
    vi.stubGlobal('confirm', vi.fn(() => true))
    container = document.createElement('div')
    document.body.append(container)
    root = createRoot(container)
    rows = []
    status = () => response(application)
    preview = () => response({ revision: prior, head, path: 'k8s', repository: 'https://github.com/example/shop', branch: 'main', changes: [{ path: 'k8s/backend.yaml', change: 'modified' }] })
    vi.spyOn(api, 'get').mockImplementation(async path => {
      if (path === '/healing/actions') return response(rows)
      if (path === '/projects') return response([{ id: 7, name: 'Shop' }])
      return path.endsWith('/rollback-preview') ? preview() : status()
    })
    post = vi.spyOn(api, 'post')
  })
  afterEach(async () => {
    await act(async () => root.unmount())
    container.remove()
    vi.restoreAllMocks()
    vi.unstubAllGlobals()
  })
  const button = text => [...container.querySelectorAll('button')].find(node => node.textContent.trim() === text)
  const click = text => act(async () => button(text).click())
  const metric = label => [...container.querySelectorAll('.dashboard-metric')].find(node => node.textContent.startsWith(label)).querySelector('dd').textContent
  async function open(role = 'USER') {
    await act(async () => root.render(createElement(MemoryRouter, null, createElement(HealingActions, { user: { role } }))))
    await act(async () => new Promise(resolve => setTimeout(resolve, 5)))
  }
  async function openForm(kind) {
    await open()
    await click('Request an action')
    if (kind) await act(async () => container.querySelector(`[name="action"][value="${kind}"]`).click())
  }
  const submit = () => act(async () => container.querySelector('form').dispatchEvent(new Event('submit', { bubbles: true, cancelable: true })))

  it('requests a restart of a deployment that Argo CD reports', async () => {
    post.mockResolvedValue(response(restart))
    await openForm()
    expect([...container.querySelectorAll('[name="workload"] option')].map(node => node.value)).toEqual(['shop-backend'])
    await submit()
    expect(post).toHaveBeenCalledWith('/healing/actions', { project_id: 7, action_type: 'restart deployment', parameters: { workload: 'shop-backend' } })
    expect(container.querySelector('dialog').open).toBe(false)
    expect(container.querySelector('.notice').textContent).toBe('Request #5 recorded. Nothing happens until it is executed.')
    expect(container.querySelector('li h3').textContent).toBe('Restart shop-backend')
  })

  it('pins a replica change to the current Git revision', async () => {
    post.mockResolvedValue(response({ ...restart, action_type: 'scale deployment', parameters: { workload: 'shop-backend', replicas: 4 } }))
    await openForm('scale deployment')
    container.querySelector('[name="replicas"]').value = '4'
    await submit()
    expect(post).toHaveBeenCalledWith('/healing/actions', { project_id: 7, action_type: 'scale deployment', parameters: { workload: 'shop-backend', replicas: 4, expected_head: head } })
    expect(container.querySelector('li h3').textContent).toBe('Scale shop-backend to 4 replicas')
  })

  it('offers earlier versions and shows the changed files before a rollback', async () => {
    post.mockResolvedValue(response({ ...restart, action_type: 'rollback deployment', parameters: { revision: prior } }))
    await openForm('rollback deployment')
    expect([...container.querySelectorAll('[name="revision"] option')].map(node => node.value)).toEqual([prior])
    vi.mocked(confirm).mockReturnValueOnce(false)
    await submit()
    expect(confirm.mock.calls[0][0]).toBe(`Roll back to ${prior.slice(0, 12)}?\n\nThis version changes k8s/backend.yaml.`)
    expect(post).not.toHaveBeenCalled()
    await submit()
    expect(post).toHaveBeenCalledWith('/healing/actions', { project_id: 7, action_type: 'rollback deployment', parameters: { revision: prior, expected_head: head, expected_path: 'k8s', expected_repo: 'https://github.com/example/shop', expected_branch: 'main' } })
    expect(container.querySelector('li h3').textContent).toBe(`Roll back to ${prior.slice(0, 12)}`)
  })

  it('names only the first files of a large rollback', async () => {
    const changes = Array.from({ length: 8 }, (_, index) => ({ path: `k8s/${index}.yaml`, change: 'modified' }))
    preview = () => response({ revision: prior, head, changes })
    vi.mocked(confirm).mockReturnValue(false)
    await openForm('rollback deployment')
    await submit()
    expect(confirm.mock.calls[0][0]).toContain('k8s/5.yaml and 2 more.')
    expect(confirm.mock.calls[0][0]).not.toContain('k8s/6.yaml')
  })

  it.each([
    ['restart deployment', { registered: false }, 'Register this project on the GitOps page first.'],
    ['restart deployment', { registered: true }, 'Argo CD does not report any deployments'],
    ['rollback deployment', { registered: true }, 'Rolling back is switched off on this server.'],
    ['rollback deployment', { registered: true, rollback_enabled: true }, 'has not recorded an earlier version'],
  ])('explains why a %s cannot be requested (%o)', async (kind, reported, reason) => {
    status = () => response(reported)
    await openForm(kind)
    expect(container.querySelector('form').textContent).toContain(reason)
    expect(container.querySelector('form a')?.getAttribute('href')).toBe(reported.registered ? undefined : '/app/gitops?project=7')
    expect(button('Request action').disabled).toBe(true)
  })

  it('keeps the form open when a request is refused', async () => {
    preview = () => { throw refused('GIT_STATE_CHANGED') }
    await openForm('rollback deployment')
    await submit()
    expect(container.querySelector('[role="alert"]').textContent).toBe('The repository changed in the meantime. Reload and try again.')
    await act(async () => container.querySelector('[name="action"][value="restart deployment"]').click())
    expect(container.querySelector('[role="alert"]')).toBeNull()
    post.mockRejectedValue(new Error('private diagnostic'))
    await submit()
    expect(container.querySelector('[role="alert"]').textContent).toBe('The action could not be requested. Try again in a moment.')
    await act(async () => container.querySelector('[aria-label="Close dialog"]').click())
    expect(container.querySelector('form')).toBeNull()
  })

  it('counts and explains every outcome', async () => {
    rows = [
      { ...restart, id: 1, status: 'requested', requires_admin_approval: true },
      { ...restart, id: 2, status: 'approved', requires_admin_approval: true },
      { ...restart, id: 3 },
      { ...restart, id: 4, status: 'executing' },
      { ...restart, id: 5, status: 'restart_requested', parameters: { workload: 'shop-backend', status: 'CrashLoopBackOff' }, executed_at: '2026-12-04T12:05:00Z' },
      { ...restart, id: 6, status: 'pull_request_created', result: { pull_request_url: pullRequest } },
      { ...restart, id: 7, status: 'pull_request_created', result: { pull_request_url: 'https://evil.example/pull/1' } },
      { ...restart, id: 8, status: 'executed', action_type: 'mark resolved', parameters: {}, incident_id: 9, result: { message: 'private diagnostic' } },
      { ...restart, id: 9, status: 'rejected', parameters: null, project_name: null, created_at: null },
      { ...restart, id: 10, status: 'not_confirmed', action_type: 'collect logs', parameters: { pod_name: 'shop-1' } },
      { ...restart, id: 11, status: 'declined' },
      { ...restart, id: 12, status: 'cancelled' },
    ]
    await open()
    expect(['Waiting for approval', 'Ready to execute', 'Carried out', 'Not successful'].map(metric)).toEqual(['1', '2', '4', '2'])
    const items = [...container.querySelectorAll('li')].map(node => node.textContent)
    expect([...container.querySelectorAll('li h3')].slice(7).map(node => node.textContent)).toEqual([
      'Mark resolved: incident #9', 'Restart deployment', 'Collect logs: shop-1', 'Restart shop-backend', 'Restart shop-backend',
    ])
    expect([...container.querySelectorAll('li .forge-status-badge')].map(node => node.textContent)).toEqual([
      'Requested', 'Approved', 'Requested', 'Executing', 'Restart requested', 'Pull request created', 'Pull request created',
      'Executed', 'Rejected', 'Not confirmed', 'Declined', 'Cancelled',
    ])
    expect(items[0]).toContain('An admin must approve this production change first.')
    expect(items[2]).toContain('Nothing happens until it is executed.')
    expect(items[4]).toContain('Pod wasCrashLoopBackOff')
    expect(items[8]).toContain('Deleted project')
    expect(items[10]).toContain('An admin declined this request.')
    expect(items[11]).toContain('Cancelled before it ran.')
    expect([...container.querySelectorAll('li button')].map(node => node.textContent.trim())).toEqual(['Cancel request', 'Execute', 'Cancel request', 'Execute', 'Cancel request'])
    expect(container.querySelector(`a[href="${pullRequest}"]`).textContent).toBe('Pull request #12')
    expect(container.querySelector('a[href*="evil.example"]')).toBeNull()
    expect(container.querySelector('a[href="/app/incidents?project=7"]').textContent).toBe('#9')
    expect(container.textContent).not.toContain('private diagnostic')
  })

  it('runs a request and shows what the server recorded when it is refused', async () => {
    rows = [restart, { ...restart, id: 6 }]
    post.mockResolvedValueOnce(response({ ...restart, status: 'restart_requested' })).mockRejectedValueOnce(refused('DEPLOYMENT_NOT_RUNNING'))
    await open()
    await click('Execute')
    expect(post).toHaveBeenCalledWith('/healing/actions/5/execute')
    expect(container.querySelector('.notice').textContent).toBe('Request #5: Restart requested.')
    rows = [restart, { ...restart, id: 6, status: 'rejected' }]
    await act(async () => container.querySelectorAll('li')[1].querySelector('button').click())
    expect(container.textContent).toContain('That deployment is not running in the project namespace.')
    expect(container.querySelectorAll('li')[1].textContent).toContain('Not carried out')
  })

  it('lets admins approve without offering requests of their own', async () => {
    const waiting = { ...restart, requires_admin_approval: true, incident_id: 9 }
    rows = [waiting]
    post.mockResolvedValue(response({ ...waiting, status: 'approved' }))
    await open('ADMIN')
    expect(button('Request an action')).toBeUndefined()
    expect(button('Execute')).toBeUndefined()
    expect(container.querySelector('li a')).toBeNull()
    expect(api.get).not.toHaveBeenCalledWith('/projects')
    await click('Approve')
    expect(post).toHaveBeenCalledWith('/healing/actions/5/approve')
    expect(button('Approve')).toBeUndefined()
    expect(button('Execute')).toBeDefined()
  })

  it.each([
    ['USER', 'Cancel request', 'cancel', 'Cancelled'],
    ['ADMIN', 'Decline', 'decline', 'Declined'],
  ])('lets a %s close a request with "%s"', async (role, label, step, status) => {
    rows = [restart]
    post.mockResolvedValue(response({ ...restart, status: status.toLowerCase() }))
    await open(role)
    await click(label)
    expect(post).toHaveBeenCalledWith(`/healing/actions/5/${step}`)
    expect(container.textContent).toContain(`Request #5: ${status}.`)
    expect(container.querySelector('li button')).toBeNull()
    await act(async () => container.querySelector('[aria-label="Dismiss"]').click())
    expect(container.querySelector('.notice')).toBeNull()
  })

  it('shows what happened when a request was executed in the meantime', async () => {
    rows = [restart]
    post.mockRejectedValue(refused('ACTION_ALREADY_HANDLED'))
    await open()
    rows = [{ ...restart, status: 'restart_requested' }]
    await click('Cancel request')
    expect(container.textContent).toContain('This action was already handled.')
    expect(container.querySelector('li').textContent).toContain('Kubernetes accepted the restart.')
  })

  it('does not present an outage as an empty list', async () => {
    api.get.mockRejectedValue(new Error('private diagnostic'))
    await open()
    expect(container.querySelector('[role="alert"]').textContent).toBe('The requests could not be loaded. Check your connection, then try again.')
    expect(container.textContent).not.toContain('Nothing requested yet.')
    expect(container.querySelector('.dashboard-metric')).toBeNull()
    expect(button('Request an action')).toBeUndefined()
    expect(container.textContent).not.toContain('private diagnostic')
    api.get.mockImplementation(async path => response(path === '/projects' ? [{ id: 7, name: 'Shop' }] : [restart]))
    await click('Retry')
    expect(container.querySelector('[role="alert"]')).toBeNull()
    expect(container.querySelectorAll('li')).toHaveLength(1)
  })

  it('keeps the requests when they cannot be loaded again', async () => {
    rows = [restart]
    await open()
    api.get.mockRejectedValue(new Error('private diagnostic'))
    await click('Refresh')
    expect(container.querySelector('[role="alert"]').textContent).toBe('The requests could not be loaded. Check your connection, then try again.')
    expect(container.querySelectorAll('li')).toHaveLength(1)
  })

  it('tells everyone what an empty list means', async () => {
    await open()
    expect(container.textContent).toContain('Nothing requested yet. A request appears here first')
    await open('ADMIN')
    expect(container.textContent).toContain('Nobody has requested anything yet.')
  })

  it('has the button for a request in its place from the start', async () => {
    const list = later([])
    api.get.mockImplementation(path => (path === '/healing/actions' ? list.promise : Promise.resolve(response([{ id: 7, name: 'Shop' }]))))
    await open()
    expect(button('Request an action').getAttribute('aria-disabled') || button('Request an action').disabled).toBeTruthy()
    await list.arrive()
    await click('Request an action')
    expect(container.querySelector('dialog').open).toBe(true)
  })

  it('leads an account without projects to its first one', async () => {
    api.get.mockResolvedValue(response([]))
    await open()
    expect(button('Request an action')).toBeUndefined()
    expect(container.querySelector('a[href="/generate"]')).not.toBeNull()
  })
})
