// @vitest-environment happy-dom
import { createElement } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import Deployments from '../src/pages/Deployments'
import { api } from '../src/services/api'
import { refused, response, setUpPage, unreachable } from './page'

const revision = 'a'.repeat(40)
const shop = { id: 1, name: 'Shop', github_repo_url: 'https://github.com/example/shop.git' }
const older = { id: 2, project_id: 1, image_name: 'shop', image_tag: 'older', environment: 'dev', status: 'pull_request_created', pull_request_url: 'https://github.com/example/shop/pull/4' }
const newer = { id: 3, project_id: 1, change_summary: 'scale web to 3', environment: 'prod', status: 'healthy', deployed_at: '2026-12-20T00:00:00Z' }
const waiting = { id: 4, project_id: 1, image_name: 'Git-managed', image_tag: 'Git-managed', git_revision: revision, environment: 'prod', status: 'awaiting_sync' }

describe('deployments', () => {
  const page = setUpPage()
  let projects, deployments
  beforeEach(() => {
    projects = [shop]
    deployments = [older, newer, waiting]
    vi.spyOn(api, 'get').mockImplementation(async (path) => response(path === '/projects' ? projects : deployments))
  })
  const open = () => page.show(createElement(Deployments))
  const rows = () => page.all('tbody tr')

  it('lists the changes, newest first, with what each one waits for', async () => {
    await open()
    expect(page.texts('.dashboard-metric-value')).toEqual(['3', '1', '1'])
    expect(rows().map((row) => row.querySelector('p').textContent)).toEqual(['Deploy the reviewed Git state', 'Scale web to 3', 'shop:older'])
    expect(rows()[0].textContent).toContain('Awaiting syncMerged. Argo CD has not picked up this commit yet.')
    expect(rows()[0].textContent).toContain('Not yet')
    expect(rows()[0].querySelector(`a[href="https://github.com/example/shop/commit/${revision}"]`)).not.toBeNull()
    expect(rows()[1].textContent).toContain('Production')
    expect(rows()[1].textContent).not.toContain('Check rollout')
    expect(rows()[2].querySelector(`a[href="${older.pull_request_url}"]`).textContent).toBe('Pull request #4')
    expect(rows()[2].querySelector('a[href="/app/gitops?project=1"]').textContent).toBe('Shop')
    expect(rows()[2].querySelector('a[href="/app/logs?project=1"]')).not.toBeNull()
  })

  it('checks a rollout and updates its row', async () => {
    const post = vi.spyOn(api, 'post').mockResolvedValue(response({ ...waiting, status: 'progressing' }))
    await open()
    await page.click(rows()[0].querySelector('button'))
    expect(post).toHaveBeenCalledWith('/deployments/4/refresh')
    expect(page.find('.notice').textContent).toBe('Shop: Progressing. Argo CD is rolling out this commit.')
    expect(rows()[0].textContent).toContain('Progressing')
    expect(rows()).toHaveLength(3)
    post.mockRejectedValueOnce(refused('UPSTREAM_TIMEOUT', 504)).mockRejectedValueOnce(unreachable())
    await page.click(rows()[0].querySelector('button'))
    expect(page.find('[role="alert"]').textContent).toBe('OpsForge cannot reach the cluster right now. Try again in a moment.')
    await page.click(rows()[0].querySelector('button'))
    expect(page.find('[role="alert"]').textContent).toBe('The rollout could not be checked. Try again in a moment.')
    await page.press('Dismiss')
    expect(page.find('.notice')).toBeNull()
  })

  it('says how to start when nothing has been deployed', async () => {
    deployments = []
    await open()
    expect(page.find('tbody').textContent).toContain('Nothing has been deployed yet. Register a project on the GitOps page')
    projects = []
    await page.show(createElement(Deployments), '/again')
    expect(page.control('New project').getAttribute('href')).toBe('/generate')
    expect(page.find('table')).toBeNull()
    expect(page.control('Propose a change').disabled).toBe(true)
  })

  it('offers no change for a project that cannot be deployed here', async () => {
    projects = [{ ...shop, can_deploy: false }]
    await open()
    expect(page.control('Propose a change').disabled).toBe(true)
    expect(rows()).toHaveLength(3)
  })

  it('lists the other projects when one cannot be loaded', async () => {
    projects = [shop, { id: 9, name: 'Blog' }]
    const answers = { '/projects': projects, '/projects/1/deployments': deployments }
    api.get.mockImplementation(async (path) => {
      if (!answers[path]) throw unreachable()
      return response(answers[path])
    })
    await open()
    expect(rows()).toHaveLength(3)
    expect(page.find('[role="alert"]').textContent).toBe('The deployments of Blog could not be loaded. The others are listed below.')
    answers['/projects/9/deployments'] = []
    await page.press('Retry')
    expect(page.find('[role="alert"]')).toBeNull()
  })

  it('shows an error when no project can be loaded', async () => {
    api.get.mockImplementation(async (path) => {
      if (path !== '/projects') throw unreachable()
      return response(projects)
    })
    await open()
    expect(page.find('[role="alert"]').textContent).toBe('The deployments could not be loaded. Check your connection, then try again.')
  })

  it('shows an error instead of an empty history and loads again on Retry', async () => {
    api.get.mockRejectedValue(unreachable())
    await open()
    expect(page.find('[role="alert"]').textContent).toBe('The deployments could not be loaded. Check your connection, then try again.')
    expect(page.find('table')).toBeNull()
    expect(page.text()).not.toContain('private diagnostic')
    api.get.mockImplementation(async (path) => response(path === '/projects' ? projects : deployments))
    await page.press('Retry')
    expect(rows()).toHaveLength(3)
  })
})
