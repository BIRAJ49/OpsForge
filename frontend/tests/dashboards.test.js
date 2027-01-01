// @vitest-environment happy-dom
import { act, createElement } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import AdminDashboard from '../src/pages/saas/AdminDashboard'
import UserDashboard from '../src/pages/saas/UserDashboard'
import { api } from '../src/services/api'
import { planProject } from '../src/utils/generator'
import { later, response, setUpPage, stubStorage, unreachable } from './page'

const twoHoursAgo = new Date(Date.now() - 2 * 3600 * 1000).toISOString()

describe('dashboards', () => {
  const page = setUpPage()
  let stored, get

  beforeEach(() => {
    stored = stubStorage()
    get = vi.spyOn(api, 'get')
  })

  const figures = () => page.texts('.dashboard-metric-value')
  const details = () => page.texts('.dashboard-metric-detail')

  describe('of a member', () => {
    const user = { id: 11, name: 'Test Operator', email: 'operator@example.com', role: 'USER' }
    const recent = [
      { id: 5, name: 'checkout-api', project_type: 'gitops', created_at: twoHoursAgo, downloads: 1, has_analysis: true },
      { id: 6, name: 'photos', project_type: 'docker', created_at: twoHoursAgo, downloads: 0, has_analysis: false },
    ]
    const open = (person = user) => page.show(createElement(UserDashboard, { user: person }))

    it('shows the latest projects, each with the page it opens on', async () => {
      get.mockResolvedValue(response({ total_projects: 12, downloads: 3, recent_projects: recent, can_deploy: true }))
      await open()
      expect(page.find('h1').textContent).toBe('Test’s projects')
      expect(figures()).toEqual(['12', '3', '2 hours ago', 'User'])
      expect(details()).toEqual(['In your account', 'ZIP and PDF exports', 'checkout-api', 'operator@example.com'])
      expect(page.all('.user-dashboard .row-link').map((node) => node.getAttribute('href'))).toEqual(['/app/projects/5/analysis', '/result/backend-6'])
      expect(page.find('.row-link').textContent).toBe('checkout-apiGitOps2 hours ago1 download')
      expect(page.all('.user-dashboard-steps a').map((node) => node.getAttribute('href'))).toEqual(['/app/project-analysis', '/app/generated-files', '/app/connect-github', '/app/gitops'])
    })

    it('leads to GitHub and not further when deploying is switched off', async () => {
      get.mockResolvedValue(response({ total_projects: 2, downloads: 1, recent_projects: recent, can_deploy: false }))
      await open()
      expect(page.find('#next-steps-title').textContent).toBe('From repository to GitHub')
      expect(page.all('.user-dashboard-steps a').map((node) => node.getAttribute('href'))).toEqual(['/app/project-analysis', '/app/generated-files', '/app/connect-github'])
      expect(page.find('.page-description').textContent).toBe('Open a project to review its files or push them to GitHub.')
    })

    it('finds a project by name or type', async () => {
      get.mockResolvedValue(response({ total_projects: 2, downloads: 1, recent_projects: recent }))
      await open()
      await page.type('input[type="search"]', 'DOCKER')
      expect(page.texts('.row-link strong')).toEqual(['photos'])
      expect(page.find('.user-dashboard-result-count').textContent).toBe('1 of 2Clear search')
      expect(page.address()).toBe('/?search=DOCKER')
      await page.type('input[type="search"]', 'terraform')
      expect(page.text()).toContain('No projects match “terraform”. This search covers your latest projects.')
      expect(page.control('See all projects').getAttribute('href')).toBe('/app/projects')
      await page.press('Clear search')
      expect(page.texts('.row-link strong')).toEqual(['checkout-api', 'photos'])
      expect(page.address()).toBe('/')
    })

    it('keeps its shape while it loads', async () => {
      let answer
      get.mockReturnValue(new Promise((done) => { answer = done }))
      await open()
      expect(page.find('.stat-strip').getAttribute('aria-busy')).toBe('true')
      expect(page.all('.row-list .forge-skeleton').length).toBeGreaterThan(4)
      expect(page.text()).not.toContain('No projects yet.')
      await act(async () => answer(response({ total_projects: 2, downloads: 1, recent_projects: recent })))
      expect(page.find('.stat-strip').hasAttribute('aria-busy')).toBe(false)
      expect(page.texts('.row-link strong')).toEqual(['checkout-api', 'photos'])
    })

    it('leads a new account to its first project', async () => {
      get.mockResolvedValue(response({ total_projects: 0, downloads: 0, recent_projects: [] }))
      await open({ ...user, name: '' })
      expect(page.find('h1').textContent).toBe('Your projects')
      expect(page.find('.page-description').textContent).toContain('Generate files from a description')
      expect(figures()).toEqual(['0', '0', 'None yet', 'User'])
      expect(page.find('.ruled-panel-empty').textContent).toBe('No projects yet. The first one will appear here.')
    })

    it('does not mistake a failure for an empty account', async () => {
      get.mockRejectedValueOnce(unreachable()).mockResolvedValue(response({ total_projects: 2, downloads: 1, recent_projects: recent }))
      await open()
      expect(page.find('[role="alert"]').textContent).toBe('Your projects could not be loaded. Check your connection, then try again.')
      expect(figures().slice(0, 3)).toEqual(['—', '—', '—'])
      expect(page.find('.ruled-panel-empty').textContent).toBe('Could not be loaded.')
      await page.press('Retry')
      expect(page.find('[role="alert"]')).toBeNull()
      expect(page.texts('.row-link strong')).toEqual(['checkout-api', 'photos'])
    })

    function saveCopy() {
      const project = planProject({ projectType: 'Kubernetes', difficulty: 'Intermediate', requirement: 'A FastAPI service with PostgreSQL.', user, generationMode: 'ai' })
      stored.set('opsforge_generated_projects', JSON.stringify([{ ...project, id: 'local-1', downloads: { zip: 2, pdf: 1 } }]))
    }

    it('does not bring back a deleted project from the copy in this browser', async () => {
      saveCopy()
      const answer = later({ total_projects: 0, downloads: 0, recent_projects: [] })
      get.mockReturnValue(answer.promise)
      await open()
      expect(page.all('a.row-link')).toHaveLength(0)
      expect(page.find('.stat-strip').getAttribute('aria-busy')).toBe('true')
      await answer.arrive()
      expect(page.all('.row-link')).toHaveLength(0)
      expect(page.find('.ruled-panel-empty').textContent).toBe('No projects yet. The first one will appear here.')
      expect(figures().slice(0, 3)).toEqual(['0', '0', 'None yet'])
    })

    it('shows what this browser saved when the server cannot be reached', async () => {
      saveCopy()
      get.mockRejectedValue(unreachable())
      await open()
      expect(page.find('[role="alert"]').textContent).toBe('The server could not be reached. These projects are saved in this browser.')
      expect(page.find('.row-link').getAttribute('href')).toBe('/result/local-1')
      expect(figures().slice(0, 2)).toEqual(['1', '3'])
      expect(details()[0]).toBe('In this browser')
    })
  })

  describe('of an admin', () => {
    const stats = {
      total_users: 1240, active_users: 1238, total_projects: 8, total_downloads: 31,
      most_used_project_types: [{ type: 'docker', count: 3 }, { type: 'gitops', count: 5 }],
      activity: [{ label: 'Project generated', time: twoHoursAgo, project_id: 5 }, { label: 'Signed in' }],
      recent_users: [{ id: 1, name: 'Rohan', email: 'rohan@example.com', role: 'USER', created_at: twoHoursAgo }, { id: 2, name: 'Mina', email: 'mina@example.com', role: 'ADMIN', is_active: false }],
      recent_projects: [{ id: 5, name: 'checkout-api', deployment_type: 'gitops', environment: 'prod', created_at: twoHoursAgo }, { id: 6, name: 'photos', deployment_type: 'docker' }],
    }
    const open = () => page.show(createElement(AdminDashboard))

    it('adds up accounts, projects and activity', async () => {
      get.mockResolvedValue(response(stats))
      await open()
      expect(figures()).toEqual(['1,240', '8', '31', '2'])
      expect(details()).toEqual(['1,238 active', '2 deployment types', 'ZIP and PDF exports', 'Review accounts'])
      expect(page.find('.bar-list').textContent).toBe('GitOps5Docker3')
      expect(page.texts('.dashboard-activity li')).toEqual(['Project generated2 hours ago', 'Signed in'])
      expect(page.find('.dashboard-breakdown-legend').textContent).toBe('Active1,238100%Inactive20%')
      expect(page.texts('.admin-dashboard-list li')).toEqual([
        'Rohanrohan@example.comUserJoined 2 hours ago', 'Minamina@example.comAdmin, inactive', 'checkout-apiGitOps for production2 hours ago', 'photosDocker',
      ])
    })

    it('is honest about a new platform', async () => {
      get.mockResolvedValue(response({ total_users: 1, active_users: 1 }))
      await open()
      expect(figures()).toEqual(['1', '0', '0', '0'])
      expect(details()).toContain('Every account is active')
      expect(page.texts('.ruled-panel-empty')).toEqual(['No activity yet.', 'No projects have been generated yet.', 'No accounts yet.', 'No projects yet.'])
    })

    it('never shows an outage as an empty platform', async () => {
      let fail
      get.mockReturnValueOnce(new Promise((_, reject) => { fail = reject })).mockResolvedValue(response(stats))
      await open()
      expect(page.find('.stat-strip').getAttribute('aria-busy')).toBe('true')
      expect(page.all('.forge-panel-loading')).toHaveLength(5)
      await act(async () => fail(unreachable()))
      expect(page.find('[role="alert"]').textContent).toBe('Platform statistics could not be loaded. Check your connection, then try again.')
      expect(figures()).toEqual(['—', '—', '—', '—'])
      expect(page.texts('.ruled-panel-empty')).toEqual(Array(5).fill('Could not be loaded.'))
      expect(page.text()).not.toContain('Every account is active')
      await page.press('Retry')
      expect(figures()).toEqual(['1,240', '8', '31', '2'])
    })
  })
})
