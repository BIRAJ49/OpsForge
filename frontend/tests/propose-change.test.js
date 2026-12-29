// @vitest-environment happy-dom
import { createElement } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import Deployments from '../src/pages/Deployments'
import GitOps from '../src/pages/GitOps'
import { api } from '../src/services/api'
import { refused, response, setUpPage, unreachable } from './page'

const pullRequest = 'https://github.com/example/shop/pull/12'
const elsewhere = 'https://evil.example/pull/1'
const application = { registered: true, resources: [{ kind: 'Deployment', name: 'shop-backend' }, { kind: 'Service', name: 'shop-backend' }] }

describe('change proposals', () => {
  const page = setUpPage()
  let post, statuses, operations
  beforeEach(() => {
    statuses = { 7: application, 8: { registered: false } }
    operations = []
    vi.spyOn(api, 'get').mockImplementation(async (path) => {
      if (path === '/projects') return response([{ id: 7, name: 'Shop' }, { id: 8, name: 'Blog' }])
      if (/\/(deployments|history)$/.test(path)) return response([])
      const answer = path.endsWith('/operations') ? operations : statuses[path.split('/')[2]]
      if (answer instanceof Error) throw answer
      return response(answer)
    })
    post = vi.spyOn(api, 'post')
  })
  const enter = (name, value) => { page.find(`[name="${name}"]`).value = value }
  const form = () => page.find('form').textContent
  const replicas = () => page.click(page.find('[name="kind"][value="replicas"]'))

  describe('on the Deployments page', () => {
    beforeEach(async () => {
      await page.show(createElement(Deployments))
      await page.press('Propose a change')
    })

    it('opens an image pull request and lists it with its link', async () => {
      post.mockResolvedValue(response({ id: 30, project_id: 7, environment: 'dev', status: 'pull_request_created', change_summary: 'deploy image tag v2', pull_request_url: pullRequest }))
      enter('image_tag', 'v2')
      await page.submit()
      expect(post).toHaveBeenCalledWith('/projects/7/deploy', { confirmed: true, image_tag: 'v2' })
      expect(page.find('dialog').open).toBe(false)
      const row = page.find('tbody tr')
      expect(row.textContent).toContain('Deploy image tag v2')
      expect(row.querySelector('.forge-status-badge').textContent).toBe('Pull request created')
      expect(row.querySelector(`a[href="${pullRequest}"]`).textContent).toBe('Pull request #12')
      expect(page.find('.notice').textContent).toContain('merge it on GitHub')
    })

    it('scales one of the deployments that Argo CD reports', async () => {
      post.mockResolvedValue(response({ id: 31, project_id: 7, environment: 'dev', status: 'pull_request_created', change_summary: 'scale shop-backend to 4', pull_request_url: elsewhere }))
      await replicas()
      expect(page.all('[name="workload"] option').map((node) => node.value)).toEqual(['shop-backend'])
      enter('replicas', '4')
      await page.submit()
      expect(post).toHaveBeenCalledWith('/projects/7/deploy', { confirmed: true, workload: 'shop-backend', replicas: 4 })
      expect(page.find('tbody').textContent).toContain('Scale shop-backend to 4')
      expect(page.find('a[href*="evil.example"]')).toBeNull()
    })

    it('keeps the form open and explains a refused request', async () => {
      post.mockRejectedValueOnce(refused('AUTOSCALER_LIMIT')).mockRejectedValueOnce(unreachable())
      enter('image_tag', 'v2')
      await page.submit()
      expect(page.find('[role="alert"]').textContent).toBe('The autoscaler allows fewer replicas. Raise its maximum in Git first.')
      expect(page.control('Create pull request').disabled).toBe(false)
      await page.submit()
      expect(page.find('[role="alert"]').textContent).toBe('The pull request could not be created. Try again in a moment.')
      expect(page.text()).not.toContain('private diagnostic')
    })

    it('says what a project needs first', async () => {
      await page.choose('[name="project"]', '8')
      expect(form()).toContain('Register this project on the GitOps page first.')
      expect(page.control('Open GitOps').getAttribute('href')).toBe('/app/gitops?project=8')
      expect(page.control('Create pull request').disabled).toBe(true)
      statuses[7] = { registered: true }
      await page.choose('[name="project"]', '7')
      expect(page.control('Create pull request').disabled).toBe(false)
      await replicas()
      expect(form()).toContain('Argo CD does not report any deployments')
      statuses[8] = unreachable()
      await page.choose('[name="project"]', '8')
      expect(form()).toContain('The GitOps status could not be loaded. Try again in a moment.')
      await page.press('Close dialog')
      expect(page.find('form')).toBeNull()
      expect(post).not.toHaveBeenCalled()
    })
  })

  describe('on the GitOps page', () => {
    const open = () => page.show(createElement(GitOps), '/app/gitops?project=8')

    it('open a pull request for the chosen project and list the request', async () => {
      statuses[8] = application
      post.mockResolvedValue(response({ id: 32, project_id: 8, pull_request_url: pullRequest }))
      await open()
      expect(page.text()).toContain('Nothing has been requested yet.')
      operations = [{ id: 4, kind: 'image proposal', status: 'pull_request_created' }]
      await page.press('Propose a change')
      expect(page.find('[name="project"]').value).toBe('8')
      enter('image_tag', 'v2')
      await page.submit()
      expect(post.mock.calls).toEqual([['/projects/8/deploy', { confirmed: true, image_tag: 'v2' }]])
      expect(page.find('dialog').open).toBe(false)
      expect(page.find('.notice').textContent).toBe('Change proposed. Review pull request #12 on GitHub. Nothing changes in the cluster before you merge it. After that, follow it on the Deployments page.')
      expect(page.find(`.notice a[href="${pullRequest}"]`)).not.toBeNull()
      expect(page.texts('tbody').join()).toContain('Change the image')
    })

    it('do not link to an unexpected address and say when the list is missing', async () => {
      statuses[8] = application
      post.mockResolvedValue(response({ id: 33, project_id: 8, pull_request_url: elsewhere }))
      await open()
      operations = unreachable()
      await page.press('Propose a change')
      enter('image_tag', 'v2')
      await page.submit()
      expect(page.find('a[href*="evil.example"]')).toBeNull()
      expect(page.text()).toContain('Your earlier requests could not be loaded.')
      expect(page.text()).not.toContain('private diagnostic')
    })

    it.each([{ scope_type: 'legacy' }, { operation_active: true }])('wait until the application can be changed (%o)', async (state) => {
      statuses[8] = { ...application, ...state }
      await open()
      expect(page.control('Propose a change').disabled).toBe(true)
    })
  })
})
