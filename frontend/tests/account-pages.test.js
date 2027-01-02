// @vitest-environment happy-dom
import { createElement } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import ConnectGitHub from '../src/pages/ConnectGitHub'
import Settings from '../src/pages/Settings'
import Profile from '../src/pages/saas/Profile'
import { api } from '../src/services/api'
import { refused, response, setUpPage, stubStorage, unreachable } from './page'

const user = { id: 3, name: 'Ada Example', email: 'ada@example.com', role: 'USER', created_at: '2026-11-02T09:00:00Z' }

describe('account pages', () => {
  const page = setUpPage()
  let stored, get
  beforeEach(() => {
    stored = stubStorage()
    get = vi.spyOn(api, 'get')
  })
  const notice = () => page.find('.notice')?.textContent

  describe('settings', () => {
    const settings = (changes) => ({
      profile: user, preferences: { workspace_name: 'My workspace', default_environment: 'dev', default_aws_region: 'us-east-1' },
      github_connected: true, github_oauth_available: true,
      services: { managed_kubernetes: true, opsmind_configured: false, generation_ai_enabled: true, generation_ai_external: true, email_configured: false },
      email_alerts: true,
      ...changes,
    })
    const open = (onProfileUpdated = vi.fn()) => page.show(createElement(Settings, { onProfileUpdated }))
    const connection = (name) => page.all('li').find((node) => node.querySelector('h3').textContent === name)

    it('save the name and the defaults, and leave the rest as it is', async () => {
      get.mockResolvedValue(response(settings()))
      const put = vi.spyOn(api, 'put').mockImplementation(async (_, payload) => response(settings({ profile: { ...user, name: payload.name }, preferences: payload.preferences })))
      const onProfileUpdated = vi.fn()
      await open(onProfileUpdated)
      expect(page.find('input[readonly]').value).toBe('ada@example.com')
      await page.type('[name="name"]', ' New Name ')
      await page.choose('[name="environment"]', 'prod')
      await page.choose('[name="region"]', 'eu-north-1')
      await page.submit()
      expect(put).toHaveBeenCalledWith('/users/me/settings', {
        name: 'New Name', preferences: { workspace_name: 'My workspace', default_environment: 'prod', default_aws_region: 'eu-north-1' },
      })
      expect(notice()).toBe('Settings saved.')
      expect(onProfileUpdated).toHaveBeenCalledWith(expect.objectContaining({ name: 'New Name' }))
      expect(JSON.parse(stored.get('opsforge_user')).name).toBe('New Name')
      await page.press('Dismiss')
      expect(notice()).toBeUndefined()
    })

    it('turn the emails about apps off and on again', async () => {
      const services = { ...settings().services, email_configured: true }
      get.mockResolvedValue(response(settings({ services })))
      const put = vi.spyOn(api, 'put').mockImplementation(async (_, payload) => response(settings({ services, email_alerts: payload.email_alerts })))
      await open()
      const choice = page.find('[name="email_alerts"]')
      expect(choice.closest('label').textContent).toContain('Email me when an app goes down')
      expect(choice.checked).toBe(true)
      for (const wanted of [false, true]) {
        await page.click(choice)
        await page.submit()
        expect(put.mock.lastCall[1].email_alerts).toBe(wanted)
        expect(notice()).toBe('Settings saved.')
      }
    })

    it('offer no choice about emails that the server cannot send', async () => {
      get.mockResolvedValue(response(settings()))
      await open()
      expect(page.find('[name="email_alerts"]')).toBeNull()
      expect(page.text()).toContain('This server cannot send email')
    })

    it('keep what was typed when saving fails', async () => {
      get.mockResolvedValue(response(settings()))
      vi.spyOn(api, 'put').mockRejectedValue(unreachable())
      await open()
      await page.type('[name="name"]', 'New Name')
      await page.submit()
      expect(notice()).toBe('Your settings could not be saved. Try again in a moment.')
      expect(page.find('[name="name"]').value).toBe('New Name')
    })

    const passwordForm = 'form[aria-label="Password"]'
    async function fillPasswords(current, password, repeated = password) {
      for (const [name, value] of Object.entries({ current, password, repeated })) await page.type(`${passwordForm} [name="${name}"]`, value)
      await page.submit(passwordForm)
    }

    it('change the password and keep this browser logged in', async () => {
      get.mockResolvedValue(response(settings()))
      const post = vi.spyOn(api, 'post').mockRejectedValueOnce(refused('WRONG_PASSWORD'))
        .mockResolvedValue(response({ access_token: 'new-access', refresh_token: 'new-refresh', user }))
      await open()
      await fillPasswords('old one', 'new one 1', 'new one 2')
      expect(notice()).toBe('The two new passwords are not the same.')
      expect(post).not.toHaveBeenCalled()
      await fillPasswords('old one', 'new one 1')
      expect(notice()).toBe('That is not your current password.')
      expect(page.find(`${passwordForm} [name="password"]`).value).toBe('new one 1')
      await page.submit(passwordForm)
      expect(post).toHaveBeenLastCalledWith('/users/me/password', { current_password: 'old one', new_password: 'new one 1' })
      expect(notice()).toBe('Password changed. Other devices have to log in again.')
      expect(stored.get('opsforge_refresh_token')).toBe('new-refresh')
      expect(page.find(`${passwordForm} [name="password"]`).value).toBe('')
      await page.press('Dismiss')
      expect(notice()).toBeUndefined()
    })

    it('delete the account only after asking', async () => {
      const deleteForm = 'form[aria-label="Delete account"]'
      get.mockResolvedValue(response(settings()))
      vi.stubGlobal('confirm', vi.fn().mockReturnValueOnce(false).mockReturnValue(true))
      const post = vi.spyOn(api, 'post').mockRejectedValueOnce(unreachable()).mockResolvedValue(response(null))
      const onLogout = vi.fn()
      await page.show(createElement(Settings, { onLogout }))
      await page.type(`${deleteForm} [name="password"]`, 'my own')
      await page.submit(deleteForm)
      expect(post).not.toHaveBeenCalled()
      await page.submit(deleteForm)
      expect(notice()).toBe('Your account could not be deleted. Try again in a moment.')
      await page.press('Dismiss')
      expect(onLogout).not.toHaveBeenCalled()
      await page.submit(deleteForm)
      expect(post).toHaveBeenLastCalledWith('/users/me/delete', { password: 'my own' })
      expect(onLogout).toHaveBeenCalledOnce()
    })

    it('are not sent twice', async () => {
      get.mockResolvedValue(response(settings()))
      const put = vi.spyOn(api, 'put').mockReturnValue(new Promise(() => {}))
      await open()
      await page.submit()
      await page.submit()
      expect(put).toHaveBeenCalledOnce()
    })

    it('offer another try when they cannot be loaded', async () => {
      get.mockRejectedValueOnce(unreachable()).mockResolvedValue(response(settings()))
      await open()
      expect(page.find('[role="alert"]').textContent).toBe('Your settings could not be loaded. Check your connection, then try again.')
      expect(page.find('form')).toBeNull()
      await page.press('Retry')
      expect(page.find('form')).not.toBeNull()
    })

    it('show what the workspace reaches', async () => {
      get.mockResolvedValue(response(settings()))
      await open()
      expect(connection('GitHub').textContent).toContain('Connected.')
      expect(connection('GitHub').querySelector('a').textContent).toBe('Manage')
      expect(connection('Kubernetes and Argo CD').textContent).toContain('This server deploys your projects from Git.')
      expect([...connection('Kubernetes and Argo CD').querySelectorAll('a')].map((node) => node.getAttribute('href'))).toEqual(['/app/gitops', '/app/monitoring'])
      expect(connection('OpsMind').textContent).toBe('OpsMindTurned off on this server.')
      expect(connection('AI in the generator').textContent).toContain('go to models of other companies, through OpenRouter.')
    })

    it('say what this server cannot do', async () => {
      get.mockResolvedValue(response(settings({ github_connected: false, github_oauth_available: false, services: { managed_kubernetes: false, opsmind_configured: true, generation_ai_enabled: false } })))
      await open()
      expect(connection('GitHub').textContent).toContain('Accounts cannot be connected on this server.')
      expect(connection('GitHub').querySelector('a')).toBeNull()
      expect(connection('Kubernetes and Argo CD').textContent).toContain('This server does not run apps.')
      expect(connection('OpsMind').querySelector('a').getAttribute('href')).toBe('/app/opsmind')
      expect(connection('AI in the generator').textContent).toContain('Turned off on this server.')
    })

    it('says when the generator uses a model of this server', async () => {
      get.mockResolvedValue(response(settings({ services: { generation_ai_enabled: true, generation_ai_external: false } })))
      await open()
      expect(connection('AI in the generator').textContent).toContain('go to a model that this server runs.')
    })

    it('lead to a GitHub account that is not connected yet', async () => {
      get.mockResolvedValue(response(settings({ github_connected: false })))
      await open()
      expect(connection('GitHub').textContent).toContain('Not connected.')
      await page.press('Connect GitHub')
      expect(page.address()).toBe('/app/connect-github')
    })
  })

  describe('GitHub connection', () => {
    const own = { status: 'configured', scope: 'user', config: { login: 'ada' } }
    const open = (path = '/app/connect-github') => page.show(createElement(ConnectGitHub), path)
    let assign
    beforeEach(() => {
      sessionStorage.clear()
      assign = vi.spyOn(window.location, 'assign').mockImplementation(() => {})
    })

    it('sends people to GitHub', async () => {
      get.mockResolvedValue(response({ status: 'not_configured' }))
      const start = vi.spyOn(api, 'post').mockRejectedValueOnce(refused('SERVICE_UNAVAILABLE', 503)).mockResolvedValue(response({ auth_url: 'https://github.com/login/oauth/authorize?x=1' }))
      await open()
      expect(page.find('h2').textContent).toBe('Not connected')
      expect(page.control('Disconnect')).toBeUndefined()
      await page.press('Connect GitHub')
      expect(notice()).toBe('Service temporarily unavailable.')
      await page.press('Connect GitHub')
      expect(assign).toHaveBeenCalledWith('https://github.com/login/oauth/authorize?x=1')
      // Without this, the browser drops the cookie when the API has another address.
      expect(start).toHaveBeenLastCalledWith('/integrations/github/oauth/start', null, { withCredentials: true })
      expect(notice()).toBeUndefined()
      expect(sessionStorage).toHaveLength(0)
    })

    it('leads back to the page people came from', async () => {
      get.mockResolvedValue(response(own))
      sessionStorage.setItem('opsforge_after_github', '/app/projects/7/github/push')
      await open('/app/connect-github?github=connected')
      expect(page.find('h2').textContent).toBe('Connected as ada')
      expect(notice()).toBe('GitHub is connected. Go on where you left off')
      await page.press('Go on where you left off')
      expect(page.address()).toBe('/app/projects/7/github/push')
      expect(sessionStorage).toHaveLength(0)
      await open('/app/connect-github?github=connected&again')
      expect(notice().trim()).toBe('GitHub is connected.')
      await open('/app/connect-github?github=failed')
      expect(notice()).toBe('GitHub was not connected. Try again, and approve the access on GitHub.')
    })

    it('ends only after asking', async () => {
      get.mockResolvedValue(response(own))
      vi.stubGlobal('confirm', vi.fn().mockReturnValueOnce(false).mockReturnValue(true))
      const remove = vi.spyOn(api, 'delete').mockRejectedValueOnce(unreachable()).mockResolvedValue(response({ status: 'not_configured', ended_at_github: true }))
      await open()
      await page.press('Disconnect')
      expect(remove).not.toHaveBeenCalled()
      await page.press('Disconnect')
      expect(notice()).toBe('GitHub could not be disconnected. Try again in a moment.')
      await page.press('Disconnect')
      expect(remove).toHaveBeenCalledWith('/integrations/github/user')
      expect(notice()).toBe('GitHub is disconnected.')
      expect(page.find('h2').textContent).toBe('Not connected')
    })

    it('says where to end the permission when GitHub did not answer', async () => {
      get.mockResolvedValue(response(own))
      vi.stubGlobal('confirm', vi.fn().mockReturnValue(true))
      vi.spyOn(api, 'delete').mockResolvedValue(response({ status: 'not_configured', ended_at_github: false }))
      await open()
      await page.press('Disconnect')
      expect(notice()).toContain('To end the permission on GitHub too, open Settings')
    })

    it('belongs to the server when the account has none of its own', async () => {
      get.mockResolvedValue(response({ status: 'configured', scope: 'server' }))
      await open()
      expect(page.find('h2').textContent).toBe('Connected')
      expect(page.control('Disconnect')).toBeUndefined()
      expect(page.control('Connect again')).toBeDefined()
    })

    it('explains when it cannot be checked', async () => {
      get.mockRejectedValueOnce(unreachable()).mockResolvedValue(response(own))
      await open()
      expect(page.find('[role="alert"]').textContent).toBe('The GitHub connection could not be checked. Try again in a moment.')
      await page.press('Retry')
      expect(page.find('h2').textContent).toBe('Connected as ada')
    })
  })

  describe('profile', () => {
    it('shows the account and logs out', async () => {
      const onLogout = vi.fn()
      await page.show(createElement(Profile, { user, onLogout }))
      expect(page.find('h1').textContent).toBe('Ada Example')
      expect(page.texts('dl > div')).toEqual(['Full nameAda Example', 'Email addressada@example.com', 'RoleUser', expect.stringMatching(/^Account createdNov 2, 2026/)])
      expect(page.control('Settings').getAttribute('href')).toBe('/app/settings')
      await page.press('Log out')
      expect(onLogout).toHaveBeenCalledOnce()
    })

    it('leads admins to a new password, because they have no settings page', async () => {
      await page.show(createElement(Profile, { user: { ...user, role: 'ADMIN', created_at: null } }))
      expect(page.texts('dl > div')).toEqual(['Full nameAda Example', 'Email addressada@example.com', 'RolePlatform admin'])
      expect(page.control('Change password')).toBeDefined()
      expect(page.control('Forgot your password?').getAttribute('href')).toBe('/forgot-password')
      expect(page.control('Settings')).toBeUndefined()
    })
  })
})
