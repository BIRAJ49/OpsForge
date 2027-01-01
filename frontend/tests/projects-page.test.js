// @vitest-environment happy-dom
import { createElement } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import Projects from '../src/pages/Projects'
import { api } from '../src/services/api'
import { later, refused, response, setUpPage, stubStorage, unreachable } from './page'

const shop = { id: 7, name: 'Shop', stack: 'React + FastAPI', environment: 'prod', deployment_type: 'gitops', has_analysis: true, updated_at: '2026-12-04T12:00:00Z' }
const plan = { ...shop, id: 8, name: 'Plan', stack: 'Docker', environment: 'dev', has_analysis: false }
const many = Array.from({ length: 7 }, (_, index) => ({ ...shop, id: index + 1, name: `Service ${index + 1}`, stack: index ? 'Go' : 'Rust' }))

describe('the projects page', () => {
  const page = setUpPage()
  let projects
  beforeEach(() => {
    projects = [shop, plan]
    vi.spyOn(api, 'get').mockImplementation(async () => response(projects))
    vi.stubGlobal('confirm', vi.fn(() => true))
  })
  const open = () => page.show(createElement(Projects))
  const cards = () => page.all('[aria-label="Projects"] > li')

  it('opens uploaded projects on their analysis and generated ones on their plan', async () => {
    await open()
    expect(cards()[0].textContent).toContain('StackReact + FastAPIEnvironmentProductionDeploymentGitOpsChanged')
    expect(cards().map((card) => card.querySelector('h2 a').getAttribute('href'))).toEqual(['/app/projects/7/analysis', '/result/backend-8'])
    const links = [...cards()[1].querySelectorAll('fieldset a')].map((link) => link.getAttribute('href'))
    expect(links).toEqual(['/result/backend-8', '/app/generated-files?project=8', '/app/projects/8/github/push'])
    expect(page.find('input[type="search"]')).toBeNull()
  })

  it('deploys only after asking and says where to follow it', async () => {
    const post = vi.spyOn(api, 'post').mockResolvedValue(response({}))
    vi.mocked(confirm).mockReturnValueOnce(false)
    await open()
    await page.press('Deploy')
    expect(post).not.toHaveBeenCalled()
    await page.press('Deploy')
    expect(confirm.mock.calls[1][0]).toBe('Deploy Shop?\n\nArgo CD brings the cluster to the state of the reviewed Git branch.')
    expect(post).toHaveBeenCalledWith('/projects/7/deploy', { confirmed: true })
    expect(page.find('.notice').textContent).toBe('Rollout of Shop requested. Follow it in Deployments')
    post.mockRejectedValueOnce(refused('GITOPS_REGISTRATION_REQUIRED')).mockRejectedValueOnce(unreachable())
    await page.press('Deploy')
    expect(page.find('[role="alert"]').textContent).toBe('Register this project on the GitOps page first.')
    await page.press('Deploy')
    expect(page.find('[role="alert"]').textContent).toBe('Shop could not be deployed. Try again in a moment.')
  })

  it('offers Deploy only for projects that can be deployed on this server', async () => {
    projects = [shop, { ...plan, can_deploy: false }]
    await open()
    expect(page.texts('fieldset button')).toEqual(['Deploy'])
    expect(page.find('header').textContent).toContain('push its files to GitHub or roll it out.')
    projects = [{ ...shop, can_deploy: false }]
    await page.show(createElement(Projects), '/again')
    expect(page.texts('fieldset button')).toEqual([])
    expect(page.find('header').textContent).toContain('Open a project or push its files to GitHub.')
  })

  it('deletes only after asking', async () => {
    const remove = vi.spyOn(api, 'delete')
      .mockRejectedValueOnce(unreachable())
      .mockRejectedValueOnce(refused('APPLICATION_REGISTERED', 409))
      .mockResolvedValue(response({}))
    const copies = [{ id: 'local-1', backendProjectId: 7 }, { id: 'local-2', backendProjectId: 8 }]
    const stored = stubStorage({ opsforge_generated_projects: JSON.stringify(copies) })
    const copied = () => JSON.parse(stored.get('opsforge_generated_projects')).map(({ id }) => id)
    vi.mocked(confirm).mockReturnValueOnce(false)
    await open()
    await page.press('Delete Shop')
    expect(remove).not.toHaveBeenCalled()
    await page.press('Delete Shop')
    expect(page.find('[role="alert"]').textContent).toBe('Shop could not be deleted. Try again in a moment.')
    expect(cards()).toHaveLength(2)
    await page.press('Delete Shop')
    expect(page.find('[role="alert"]').textContent).toBe('An app is still registered with Argo CD and would keep running. Ask an admin to remove it there, then try again.')
    expect(copied()).toEqual(['local-1', 'local-2'])
    await page.press('Delete Shop')
    expect(confirm.mock.calls[2][0]).toContain('Your GitHub repository and anything you deployed yourself stay as they are.')
    expect(remove).toHaveBeenLastCalledWith('/projects/7')
    expect(page.find('.notice').textContent).toBe('Shop was deleted.')
    expect(cards()).toHaveLength(1)
    // Otherwise the dashboard would show it again when the server cannot be reached.
    expect(copied()).toEqual(['local-2'])
    await page.press('Dismiss')
    expect(page.find('.notice')).toBeNull()
  })

  it('offers a search once the list is long', async () => {
    projects = many
    await open()
    await page.type('input[type="search"]', ' rust ')
    expect(cards()).toHaveLength(1)
    await page.type('input[type="search"]', 'php')
    expect(page.text()).toContain('No projects match “php”.')
    expect(page.address()).toBe('/?search=php')
    await page.type('input[type="search"]', '')
    expect(cards()).toHaveLength(many.length)
    expect(page.address()).toBe('/')
  })

  it('shows the same results after Back or a reload', async () => {
    const list = later([shop, plan])
    api.get.mockReturnValue(list.promise)
    await page.show(createElement(Projects), '/app/projects?search=shop')
    expect(page.find('input[type="search"]').value).toBe('shop')
    expect(page.text()).not.toContain('No projects match')
    await list.arrive()
    expect(cards()).toHaveLength(1)
  })

  it('leads a new account to its first project and offers a retry after a failure', async () => {
    projects = []
    await open()
    expect(page.control('Upload repository').getAttribute('href')).toBe('/app/upload-project')
    api.get.mockRejectedValue(unreachable())
    await page.show(createElement(Projects), '/again')
    expect(page.find('[role="alert"]').textContent).toBe('Your projects could not be loaded. Check your connection, then try again.')
    expect(page.text()).not.toContain('No projects yet.')
    api.get.mockResolvedValue(response([shop]))
    await page.press('Retry')
    expect(cards()).toHaveLength(1)
  })
})
