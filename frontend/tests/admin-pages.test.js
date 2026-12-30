// @vitest-environment happy-dom
import { createElement } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import AdminAuditLogs from '../src/pages/admin/AdminAuditLogs'
import AdminProjects from '../src/pages/saas/AdminProjects'
import SystemUsage from '../src/pages/saas/SystemUsage'
import UserManagement from '../src/pages/saas/UserManagement'
import { api } from '../src/services/api'
import { refused, response, setUpPage, unreachable } from './page'

const at = '2026-12-25T09:00:07Z'
const users = [
  { id: 1, name: 'Test Admin', email: 'admin@example.com', role: 'ADMIN', is_active: true, created_at: at },
  { id: 12, name: 'Rohan', email: 'rohan@example.com', role: 'USER', is_active: true, created_at: at },
  { id: 13, name: '', email: 'mina@example.com', role: 'USER', is_active: true },
  { id: 14, name: 'Asha', email: 'asha@example.com', role: 'USER', is_active: false },
]
const projects = [
  { id: 1, name: 'checkout-api', owner_id: 12, deployment_type: 'gitops', environment: 'dev', namespace: 'checkout', github_repo_url: 'https://github.com/rohan/checkout-api.git', created_at: at },
  { id: 2, name: 'photos', owner_id: 99, deployment_type: 'docker', environment: 'prod', namespace: 'photos' },
]

describe('admin pages', () => {
  const page = setUpPage()
  let answers

  beforeEach(() => {
    answers = { '/admin/users': users, '/admin/projects': projects }
    vi.spyOn(api, 'get').mockImplementation(async (path) => {
      if (answers[path] instanceof Error) throw answers[path]
      return response(answers[path])
    })
  })
  const rows = () => page.texts('tbody tr')

  describe('users', () => {
    const open = () => page.show(createElement(UserManagement, { user: users[0] }))

    it('lists everybody, and offers to change others only', async () => {
      await open()
      expect(page.find('.page-description').textContent).toBe('4 registered, 3 active.')
      expect(rows()[0]).toMatch(/^Test Adminadmin@example.comAdminActiveDec 25, 2026.*You$/)
      expect(rows()[2]).toBe('mina@example.comUserActiveUnknownDisable')
      expect(rows()[3]).toBe('Ashaasha@example.comUserDisabledUnknownEnable')
      expect(page.texts('tbody button')).toEqual(['Disable', 'Disable', 'Enable'])
    })

    it('disables an account only after asking', async () => {
      vi.stubGlobal('confirm', vi.fn().mockReturnValueOnce(false).mockReturnValue(true))
      const patch = vi.spyOn(api, 'patch')
        .mockRejectedValueOnce(unreachable())
        .mockResolvedValue(response({ ...users[1], is_active: false }))
      await open()
      await page.press('Disable Rohan')
      expect(confirm.mock.calls[0][0]).toContain('Disable Rohan?\n\nrohan@example.com is logged out at once')
      expect(patch).not.toHaveBeenCalled()
      await page.press('Disable Rohan')
      expect(page.find('.notice').textContent).toBe('The account could not be disabled. Try again in a moment.')
      await page.press('Disable Rohan')
      expect(patch).toHaveBeenLastCalledWith('/admin/users/12/disable')
      expect(page.find('.notice').textContent).toBe('rohan@example.com is disabled.')
      expect(rows()[1]).toContain('Disabled')
      expect(page.find('.page-description').textContent).toBe('4 registered, 2 active.')
      await page.press('Dismiss')
      expect(page.find('.notice')).toBeNull()
      await page.press('Disable mina@example.com')
      expect(confirm.mock.calls.at(-1)[0]).toContain('Disable mina@example.com?')
    })

    it('enables a disabled account again', async () => {
      const patch = vi.spyOn(api, 'patch')
        .mockRejectedValueOnce(unreachable())
        .mockResolvedValue(response({ ...users[3], is_active: true }))
      await open()
      await page.press('Enable Asha')
      expect(page.find('.notice').textContent).toBe('The account could not be enabled. Try again in a moment.')
      expect(rows()[3]).toContain('Disabled')
      await page.press('Enable Asha')
      expect(patch).toHaveBeenLastCalledWith('/admin/users/14/enable')
      expect(page.find('.notice').textContent).toBe('asha@example.com is enabled and can log in again.')
      expect(rows()[3]).toContain('Active')
      expect(page.find('.page-description').textContent).toBe('4 registered, 4 active.')
    })

    it('explains a list that cannot be loaded', async () => {
      answers['/admin/users'] = refused('FORBIDDEN', 403)
      await open()
      expect(page.find('[role="alert"]').textContent).toBe('Access denied.')
      expect(page.find('.page-description').textContent).toBe('Everybody who has an account on this server.')
      answers['/admin/users'] = users
      await page.press('Retry')
      expect(rows()).toHaveLength(4)
    })
  })

  describe('projects', () => {
    it('show their owner and repository', async () => {
      await page.show(createElement(AdminProjects))
      expect(rows()[0]).toContain('checkout-apicheckoutRohanrohan@example.comGitOpsDevelopmentrohan/checkout-api')
      expect(page.find('tbody a').getAttribute('href')).toBe('https://github.com/rohan/checkout-api.git')
      expect(rows()[1]).toBe('photosphotosUser 99DockerProductionNoneUnknown')
    })

    it('are listed without the names when the users cannot be loaded', async () => {
      answers['/admin/users'] = unreachable()
      await page.show(createElement(AdminProjects))
      expect(rows()[0]).toContain('User 12')
    })

    it('explain an empty list and a failure', async () => {
      answers['/admin/projects'] = []
      await page.show(createElement(AdminProjects))
      expect(rows()).toEqual(['No projects yet. They appear here once somebody generates or uploads one.'])
      answers['/admin/projects'] = unreachable()
      await page.show(createElement(AdminProjects), '/again')
      expect(page.find('[role="alert"]').textContent).toBe('The projects could not be loaded. Check your connection, then try again.')
    })
  })

  describe('usage', () => {
    it('compares visitors and members and marks many downloads', async () => {
      answers['/admin/system-usage'] = {
        guest_generations: 4, registered_generations: 6, total_downloads: 12,
        suspicious_usage: [{ project_id: 1, project_name: 'checkout-api', owner_id: 12, downloads: 9 }, { project_id: 2, project_name: 'photos', owner_id: 12, downloads: 2 }, { project_id: 3, project_name: 'quiet', owner_id: 12, downloads: 0 }],
      }
      await page.show(createElement(SystemUsage))
      expect(page.texts('.stat-strip .dashboard-metric-value')).toEqual(['4', '6', '12'])
      expect(page.find('.dashboard-breakdown-legend').textContent).toBe('Visitors440%Members660%')
      expect(rows()).toEqual(['checkout-apiRohanrohan@example.com9, high volume', 'photosRohanrohan@example.com2'])
    })

    it('explains a failure', async () => {
      answers['/admin/system-usage'] = unreachable()
      await page.show(createElement(SystemUsage))
      expect(page.find('[role="alert"]').textContent).toBe('The usage could not be loaded. Check your connection, then try again.')
      expect(page.find('.stat-strip')).toBeNull()
    })
  })

  describe('audit logs', () => {
    const events = [
      { id: 1, created_at: at, user_id: 12, action: 'GitHub push', resource_type: 'project', resource_id: '1', status: 'success', ip_address: '10.0.4.18' },
      { id: 2, user_id: null, action: 'Login', status: 'failed' },
      { id: 3, created_at: at, user_id: 99, action: 'Account disabled', resource_type: 'user', resource_id: '14', status: 'success' },
      { id: 4, created_at: at, user_id: 12, action: 'Incident resolved', resource_type: 'incident', resource_id: '7', status: 'success' },
      { id: 5, created_at: at, user_id: 12, action: 'Scan', resource_type: 'security_scan', status: 'success' },
    ]

    it('name people and things instead of numbers', async () => {
      answers['/admin/audit-logs'] = events
      await page.show(createElement(AdminAuditLogs))
      const cells = page.all('tbody tr').map((row) => [...row.children].map((cell) => cell.textContent))
      expect(cells[0].slice(1)).toEqual(['rohan@example.com', 'GitHub push', 'Project checkout-api', 'Success', '10.0.4.18'])
      expect(cells[1]).toEqual(['Not recorded', 'System', 'Login', 'Not recorded', 'Failed', 'Unknown'])
      expect(cells.slice(2).map((row) => row.slice(1, 4))).toEqual([
        ['User 99', 'Account disabled', 'User asha@example.com'], ['rohan@example.com', 'Incident resolved', 'Incident 7'], ['rohan@example.com', 'Scan', 'Security scan'],
      ])
    })

    it('stay readable when names are missing', async () => {
      Object.assign(answers, { '/admin/audit-logs': events, '/admin/users': unreachable(), '/admin/projects': unreachable() })
      await page.show(createElement(AdminAuditLogs))
      expect(rows()[0]).toContain('User 12GitHub pushProject 1')
      answers['/admin/audit-logs'] = unreachable()
      await page.show(createElement(AdminAuditLogs), '/again')
      expect(page.find('[role="alert"]').textContent).toBe('The audit logs could not be loaded. Check your connection, then try again.')
    })
  })
})
