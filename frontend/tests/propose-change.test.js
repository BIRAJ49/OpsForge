// @vitest-environment happy-dom

import { act, createElement } from 'react'
import { createRoot } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import Deployments from '../src/pages/Deployments'
import GitOps from '../src/pages/GitOps'
import { api } from '../src/services/api'

const response = data => ({ data: { data } })
const pullRequest = 'https://github.com/example/shop/pull/12'
const application = { registered: true, resources: [{ kind: 'Deployment', name: 'shop-backend' }, { kind: 'Service', name: 'shop-backend' }] }

describe('change proposals', () => {
  let container, root, post, statuses, operations
  beforeEach(() => {
    vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
    container = document.createElement('div')
    document.body.append(container)
    root = createRoot(container)
    statuses = { 7: () => response(application), 8: () => response({ registered: false }) }
    vi.spyOn(api, 'get').mockImplementation(async path => {
      if (path === '/projects') return response([{ id: 7, name: 'Shop' }, { id: 8, name: 'Blog' }])
      if (path === '/gitops/applications') return response({ items: [], mode: 'argocd_api' })
      if (path.endsWith('/operations')) return operations()
      if (/\/(deployments|history)$/.test(path)) return response([])
      return statuses[path.split('/')[2]]()
    })
    operations = () => response([])
    post = vi.spyOn(api, 'post')
  })
  afterEach(async () => {
    await act(async () => root.unmount())
    container.remove()
    vi.restoreAllMocks()
    vi.unstubAllGlobals()
  })
  async function open(page) {
    await act(async () => root.render(createElement(MemoryRouter, null, createElement(page))))
    await act(async () => new Promise(resolve => setTimeout(resolve, 10)))
  }
  const button = text => [...container.querySelectorAll('button')].find(node => node.textContent.trim() === text)
  async function click(text) {
    await act(async () => button(text).click())
  }
  async function choose(selector, value) {
    await act(async () => {
      const field = container.querySelector(selector)
      field.value = value
      field.dispatchEvent(new Event('change', { bubbles: true }))
    })
  }
  async function submit() {
    await act(async () => container.querySelector('form').dispatchEvent(new Event('submit', { bubbles: true, cancelable: true })))
  }

  describe('on the Deployments page', () => {
    beforeEach(async () => {
      await open(Deployments)
      await click('Propose a change')
    })

    it('opens an image pull request and lists it with its link', async () => {
      post.mockResolvedValue(response({ id: 30, project_id: 7, environment: 'dev', status: 'pull_request_created', change_summary: 'deploy image tag v2', pull_request_url: pullRequest }))
      container.querySelector('[name="image_tag"]').value = 'v2'
      await submit()
      expect(post).toHaveBeenCalledWith('/projects/7/deploy', { confirmed: true, image_tag: 'v2' })
      expect(container.querySelector('dialog').open).toBe(false)
      const row = container.querySelector('tbody tr')
      expect(row.textContent).toContain('Deploy image tag v2')
      expect(row.textContent).toContain('pull request created')
      expect(row.querySelector(`a[href="${pullRequest}"]`).textContent).toBe('Pull request #12')
      expect(container.textContent).toContain('Pull request created. Review and merge it in GitHub')
    })

    it('scales one of the deployments that Argo CD reports', async () => {
      post.mockResolvedValue(response({ id: 31, project_id: 7, environment: 'dev', status: 'pull_request_created', change_summary: 'scale shop-backend to 4', pull_request_url: 'https://evil.example/pull/1' }))
      await act(async () => container.querySelector('[name="kind"][value="replicas"]').click())
      expect([...container.querySelectorAll('[name="workload"] option')].map(node => node.value)).toEqual(['shop-backend'])
      container.querySelector('[name="replicas"]').value = '4'
      await submit()
      expect(post).toHaveBeenCalledWith('/projects/7/deploy', { confirmed: true, workload: 'shop-backend', replicas: 4 })
      expect(container.querySelector('tbody').textContent).toContain('Scale shop-backend to 4')
      expect(container.querySelector('a[href*="evil.example"]')).toBeNull()
    })

    it('keeps the form open and explains a refused request', async () => {
      post.mockRejectedValueOnce({ response: { data: { error_code: 'AUTOSCALER_LIMIT' } } }).mockRejectedValueOnce(new Error('private diagnostic'))
      container.querySelector('[name="image_tag"]').value = 'v2'
      await submit()
      expect(container.querySelector('[role="alert"]').textContent).toBe('The autoscaler allows fewer replicas. Raise its maximum in Git first.')
      expect(button('Create pull request').disabled).toBe(false)
      await submit()
      expect(container.querySelector('[role="alert"]').textContent).toBe('Could not create the pull request.')
      expect(container.textContent).not.toContain('private diagnostic')
    })

    it('blocks projects without a ready GitOps application', async () => {
      await choose('[name="project"]', '8')
      expect(container.querySelector('form').textContent).toContain('Register this project on the GitOps page first.')
      expect(button('Create pull request').disabled).toBe(true)
      statuses[7] = () => response({ registered: true })
      await choose('[name="project"]', '7')
      expect(button('Create pull request').disabled).toBe(false)
      await act(async () => container.querySelector('[name="kind"][value="replicas"]').click())
      expect(container.querySelector('form').textContent).toContain('Argo CD does not report any deployments')
      statuses[8] = () => { throw new Error('private diagnostic') }
      await choose('[name="project"]', '8')
      expect(container.querySelector('form').textContent).toContain('Could not load the GitOps status.')
      await act(async () => container.querySelector('[aria-label="Close dialog"]').click())
      expect(container.querySelector('form')).toBeNull()
      expect(post).not.toHaveBeenCalled()
    })
  })

  describe('on the GitOps page', () => {
    beforeEach(() => window.history.replaceState(null, '', '/app/gitops?project=8'))
    afterEach(() => window.history.replaceState(null, '', '/'))

    it('opens a pull request for the selected project instead of committing to its branch', async () => {
      statuses[8] = () => response(application)
      post.mockResolvedValue(response({ id: 32, project_id: 8, pull_request_url: pullRequest }))
      await open(GitOps)
      expect(container.textContent).toContain('No GitOps action requests recorded.')
      operations = () => response([{ id: 4, kind: 'image proposal', status: 'pull_request_created' }])
      await click('Propose a change')
      expect(container.querySelector('[name="project"]').value).toBe('8')
      container.querySelector('[name="image_tag"]').value = 'v2'
      await submit()
      expect(post.mock.calls).toEqual([['/projects/8/deploy', { confirmed: true, image_tag: 'v2' }]])
      expect(container.querySelector('dialog').open).toBe(false)
      expect(container.querySelector(`a[href="${pullRequest}"]`).textContent).toBe('Review pull request #12 on GitHub')
      expect(container.textContent).toContain('Change proposed.')
      expect(container.textContent).toContain('image proposal')
      expect(container.textContent).toContain('No deployment has been performed.')
    })

    it('does not link to an unexpected address and reports a missing action history', async () => {
      statuses[8] = () => response(application)
      post.mockResolvedValue(response({ id: 33, project_id: 8, pull_request_url: 'https://evil.example/pull/1' }))
      await open(GitOps)
      operations = () => { throw new Error('private diagnostic') }
      await click('Propose a change')
      container.querySelector('[name="image_tag"]').value = 'v2'
      await submit()
      expect(container.querySelector('a[href*="evil.example"]')).toBeNull()
      expect(container.textContent).toContain('Action history unavailable.')
      expect(container.textContent).not.toContain('private diagnostic')
    })

    it.each([{ scope_type: 'legacy' }, { operation_active: true }])('waits until the application can be changed (%o)', async state => {
      statuses[8] = () => response({ ...application, ...state })
      await open(GitOps)
      expect(button('Propose a change').disabled).toBe(true)
    })
  })
})
