// @vitest-environment happy-dom
import { act, createElement } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import App from '../src/App'
import { preloadPage } from '../src/config/pages'
import { api, apiErrorMessage, clusterErrorMessage, unwrap } from '../src/services/api'
import { SIGNED_OUT, startPage } from '../src/utils/session'
import { refused, stubStorage } from './page'

const refreshToken = ['refresh', 'example'].join('-')
const member = { id: 11, role: 'USER', name: 'Test Operator', email: 'operator@example.com' }
const admin = { ...member, id: 12, role: 'ADMIN', name: 'Test Admin' }

// A page that fails on purpose, in place of a real one.
let broken = false
vi.mock('../src/pages/Settings', () => ({
  default: function Settings() {
    if (broken) throw new Error('private diagnostic')
    return createElement('h1', null, 'Settings')
  },
}))

// After a release the server no longer has the files of a page that an open tab asks for.
vi.mock('../src/pages/Deployments', () => { throw new Error('gone') })

describe('app', () => {
  let container, root, stored, answers, sent, renewed
  const adapter = api.defaults.adapter

  beforeEach(() => {
    vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
    vi.spyOn(window, 'scrollTo').mockImplementation(() => {})
    container = document.createElement('div')
    document.body.append(container)
    root = createRoot(container)
    broken = false
    const answer = (data) => ({ status: 200, data: { data } })
    answers = {
      '/projects': answer([]), '/users/me/settings': answer({ preferences: { default_environment: 'dev' } }),
      '/projects/7/analysis/files': answer([]), '/projects/7/analysis/generate/options': answer([]),
    }
    sent = []
    // Below axios, so that the token and the end of a session are tested as well.
    api.defaults.adapter = async (config) => {
      sent.push(config)
      const answer = await (answers[config.url] ?? { status: 200, data: { data: {} } })
      if (answer.status === 200) return { ...answer, config, headers: {} }
      throw Object.assign(new Error('private diagnostic'), { config, response: answer.status ? answer : undefined })
    }
  })

  afterEach(async () => {
    await act(async () => root.unmount())
    container.remove()
    api.defaults.adapter = adapter
    vi.restoreAllMocks()
    vi.unstubAllGlobals()
    window.history.replaceState(null, '', '/')
  })

  function signIn(user) {
    const token = ['access', 'example'].join('-')
    stored = stubStorage(user ? { opsforge_user: JSON.stringify(user), opsforge_access_token: token, opsforge_refresh_token: refreshToken } : {})
    if (user) answers['/auth/me'] ??= { status: 200, data: { data: user } }
    return token
  }

  async function open(path, user, app = App) {
    const token = signIn(user)
    window.history.replaceState(null, '', path)
    await act(async () => root.render(createElement(app)))
    await settle()
    return token
  }
  /** The server gives new tokens, numbered from 1. */
  function renewals() {
    renewed = 0
    Object.defineProperty(answers, '/auth/refresh', {
      configurable: true,
      get() {
        renewed += 1
        return { status: 200, data: { data: { access_token: `access-${renewed}`, refresh_token: `refresh-${renewed}`, user: member } } }
      },
    })
  }
  const settle = async () => {
    for (let round = 0; round < 3; round += 1) await act(async () => vi.dynamicImportSettled())
  }
  const heading = () => container.querySelector('h1')?.textContent
  const control = (name) => [...container.querySelectorAll('button, a')].find((node) => node.textContent.trim() === name)
  const press = async (name) => {
    await act(async () => control(name).click())
    await settle()
  }
  const requests = (url) => sent.filter((config) => config.url === url)

  describe('login', () => {
    it('shows the page at once and confirms the account in the background', async () => {
      let confirm
      answers['/auth/me'] = new Promise((done) => { confirm = done })
      const token = await open('/app/settings', member)
      expect(heading()).toBe('Settings')
      expect(requests('/auth/me')[0].headers.Authorization).toBe(`Bearer ${token}`)
      await act(async () => confirm({ status: 200, data: { data: { ...member, name: 'New Name' } } }))
      expect(container.querySelector('.workspace-account').textContent).toContain('New Name')
      expect(JSON.parse(stored.get('opsforge_user')).name).toBe('Test Operator')
    })

    it.each([[401, 'has ended'], [403, 'is not allowed any more']])('asks to log in again when it %#', async (status) => {
      answers['/auth/me'] = { status, data: {} }
      answers['/auth/refresh'] = { status: 401, data: {} }
      await open('/app/settings', member)
      expect(heading()).toBe('Log in to continue')
      expect(stored.size).toBe(0)
    })

    it('ends with any request that the server refuses for this reason', async () => {
      await open('/app/settings', member)
      answers['/projects'] = { status: 401, data: {} }
      renewals()
      await act(async () => { await api.get('/projects').catch(() => {}) })
      expect(heading()).toBe('Log in to continue')
      // Refused with the new token too, so it is not tried for ever.
      expect(requests('/projects')).toHaveLength(2)
    })

    describe('that ran out', () => {
      // The server accepts only the newest token, and every refresh token once.
      beforeEach(() => {
        renewals()
        const data = { data: ['shop'] }
        Object.defineProperty(answers, '/projects', {
          get: () => sent.at(-1).headers.Authorization === `Bearer access-${renewed}` ? { status: 200, data } : { status: 401, data: {} },
        })
      })

      const read = () => api.get('/projects').then(unwrap)

      it.each([['with', true], ['without', false]])('is renewed once for all requests, %s locks', async (_, locks) => {
        let turn = Promise.resolve()
        const request = vi.fn((name, work) => { turn = turn.then(work); return turn })
        vi.stubGlobal('navigator', { locks: locks ? { request } : undefined })
        await open('/app/settings', member)
        await act(async () => expect(await Promise.all([read(), read(), read()])).toEqual([['shop'], ['shop'], ['shop']]))
        expect(requests('/auth/refresh').map((config) => JSON.parse(config.data))).toEqual([{ refresh_token: refreshToken }])
        expect(request).toHaveBeenCalledTimes(locks ? 3 : 0)
        expect([stored.get('opsforge_access_token'), stored.get('opsforge_refresh_token')]).toEqual(['access-1', 'refresh-1'])
        expect(heading()).toBe('Settings')
      })

      it('sends the same content again', async () => {
        await open('/app/settings', member)
        await act(async () => { await api.post('/projects', { name: 'shop' }) })
        expect(requests('/projects').map((config) => JSON.parse(config.data))).toEqual([{ name: 'shop' }, { name: 'shop' }])
      })

      it('uses the token that another tab got', async () => {
        await open('/app/settings', member)
        renewed = 5
        const answer = read()
        stored.set('opsforge_access_token', 'access-5')
        await act(async () => expect(await answer).toEqual(['shop']))
        expect(requests('/auth/refresh')).toHaveLength(0)
      })

      it.each([[undefined], [429], [503]])('is kept when the renewal fails with %s', async (status) => {
        await open('/app/settings', member)
        Object.defineProperty(answers, '/auth/refresh', { value: { status, data: {} } })
        await act(async () => { await expect(read()).rejects.toMatchObject({ config: { url: '/auth/refresh' } }) })
        expect(heading()).toBe('Settings')
        expect(stored.get('opsforge_refresh_token')).toBe(refreshToken)
      })

      it('stays ended when the person logs out during the renewal', async () => {
        await open('/app/settings', member)
        let arrive
        Object.defineProperty(answers, '/auth/refresh', { value: new Promise((done) => { arrive = done }) })
        const answer = read().catch(() => 'refused')
        await act(async () => {})
        await press('Log out')
        await act(async () => arrive({ status: 200, data: { data: { access_token: 'late', refresh_token: 'late' } } }))
        expect(await answer).toBe('refused')
        expect(stored.size).toBe(0)
      })

      it('ends when there is nothing to renew it with', async () => {
        sessionStorage.setItem('opsforge_generator_draft', 'A shop')
        await open('/app/settings', member)
        stored.delete('opsforge_refresh_token')
        await act(async () => { await read().catch(() => {}) })
        expect(heading()).toBe('Log in to continue')
        expect(requests('/auth/refresh')).toHaveLength(0)
        // The same person can log in again and go on.
        expect(sessionStorage.getItem('opsforge_generator_draft')).toBe('A shop')
        sessionStorage.clear()
      })
    })

    describe('in another tab', () => {
      const elsewhere = async (key, newValue) => {
        await act(async () => window.dispatchEvent(new StorageEvent('storage', { key, newValue })))
        await settle()
      }

      it.each([['opsforge_user'], [null]])('ends here too when the other tab logs out (%s)', async (key) => {
        await open('/app/settings', member)
        const signedOut = vi.fn()
        window.addEventListener(SIGNED_OUT, signedOut, { once: true })
        stored.clear()
        sessionStorage.setItem('opsforge_generator_draft', 'A private plan')
        await elsewhere(key, null)
        expect(heading()).toBe('Log in to continue')
        expect(sessionStorage).toHaveLength(0)
        // The questions that wait for OpsMind belong to that account.
        expect(signedOut).toHaveBeenCalledTimes(1)
        await elsewhere('opsforge_user', JSON.stringify({ ...member, name: 'Next Person' }))
        expect(heading()).toBe('Settings')
        expect(container.querySelector('.workspace-account').textContent).toContain('Next Person')
      })

      it('goes on here with new tokens or other data', async () => {
        await open('/app/settings', member)
        await elsewhere('opsforge_access_token', 'access-2')
        await elsewhere('opsforge_generated_projects', '[]')
        expect(heading()).toBe('Settings')
      })

      it('stays ended when the server confirms the account too late', async () => {
        let confirm
        answers['/auth/me'] = new Promise((done) => { confirm = done })
        await open('/app/settings', member)
        stored.clear()
        await elsewhere('opsforge_user', null)
        await act(async () => confirm({ status: 200, data: { data: member } }))
        expect(heading()).toBe('Log in to continue')
      })
    })

    it('is not touched by a wrong password', async () => {
      await open('/app/settings', member)
      answers['/auth/login'] = { status: 401, data: {} }
      await act(async () => { await api.post('/auth/login', {}).catch(() => {}) })
      expect(requests('/auth/refresh')).toHaveLength(0)
      expect(heading()).toBe('Settings')
    })

    it('survives a server that cannot be reached', async () => {
      answers['/auth/me'] = {}
      await open('/app/settings', member)
      expect(heading()).toBe('Settings')
      expect(stored.has('opsforge_access_token')).toBe(true)
    })

    it.each(['main', 'header'])('leads back to the page that was asked for, from the link in the %s', async (place) => {
      await open('/app/settings?tab=ai')
      expect(heading()).toBe('Log in to continue')
      expect(sent).toHaveLength(0)
      await act(async () => container.querySelector(`${place} a[href="/login"]`).click())
      await settle()
      expect(window.location.pathname).toBe('/login')
      answers['/auth/login'] = { status: 200, data: { data: { access_token: 'a', refresh_token: 'b', user: member } } }
      await act(async () => {
        container.querySelector('[name="email"]').value = member.email
        container.querySelector('[name="password"]').value = ['example', 'word'].join('-')
        container.querySelector('form').dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }))
      })
      await settle()
      expect(window.location.pathname + window.location.search).toBe('/app/settings?tab=ai')
      expect(heading()).toBe('Settings')
    })

    it('is over at once after logging out, whatever the server says', async () => {
      answers['/auth/logout'] = { status: 500, data: {} }
      sessionStorage.setItem('opsforge_generator_draft', '{"requirement":"A private plan"}')
      sessionStorage.setItem('opsforge_after_github', '/app/projects/7/github/push')
      await open('/app/settings', member)
      stored.set('opsforge_generated_projects', JSON.stringify([{ owner: member.email, requirement: 'A private plan' }]))
      stored.set('opsforge_guest_generation_count', '2')
      stored.set('another_site_setting', 'dark')
      await press('Log out')
      expect(sessionStorage).toHaveLength(0)
      expect(window.location.pathname).toBe('/')
      // The next person at this computer finds nothing of the last one.
      expect([...stored.keys()]).toEqual(['opsforge_guest_generation_count', 'another_site_setting'])
      const [logout] = requests('/auth/logout')
      expect(JSON.parse(logout.data)).toEqual({ refresh_token: refreshToken })
      // The token for reading pages may have run out by now, so it is not needed.
      expect(logout.headers.Authorization).toBeUndefined()
      expect(control('Log in')).toBeDefined()
    })

    it('is not tried with an unreadable account', async () => {
      stubStorage({ opsforge_user: '{' })
      window.history.replaceState(null, '', '/app/settings')
      await act(async () => root.render(createElement(App)))
      expect(heading()).toBe('Log in to continue')
    })

    it('starts at the dashboard that fits', () => {
      expect([startPage(member), startPage(admin), startPage(member, { from: '/app/logs' })]).toEqual(['/dashboard', '/admin/dashboard', '/app/logs'])
    })
  })

  describe('addresses', () => {
    it.each(['/app/ai-assistant', '/app/chatbot'])('of the old assistant (%s) still work', async (old) => {
      const context = '?project=7&source=incidents&record=8'
      answers['/opsmind/capabilities'] = { status: 200, data: { data: { enabled: false } } }
      await open(old + context, member)
      expect(window.location.pathname + window.location.search).toBe(`/app/opsmind${context}`)
      expect(heading()).toBe('OpsMind')
      expect(document.title).toBe('OpsMind – OpsForge')
    })

    it('keep admins out of the pages for members, and the other way round', async () => {
      await open('/app/settings', admin)
      expect(window.location.pathname).toBe('/admin/dashboard')
      expect(document.title).toBe('Platform overview – OpsForge')
    })

    it.each(['/app/deployments', '/app/gitops', '/app/kubernetes', '/app/logs', '/app/healing-actions'])('of the cluster (%s) say when the server runs no apps', async (path) => {
      const user = { ...member, can_deploy: false }
      answers['/users/me'] = { status: 200, data: { data: user } }
      await open(path, user)
      expect(heading()).toBe('This server does not run apps')
      expect(control('Open Monitoring').getAttribute('href')).toBe('/app/monitoring')
    })

    it('tell members that a page is for admins', async () => {
      await open('/admin/user-management', member)
      expect(heading()).toBe('Only admins can open this page')
      expect(control('Back to your dashboard').getAttribute('href')).toBe('/dashboard')
      expect(requests('/admin/users')).toHaveLength(0)
    })

    it.each([
      [undefined, ['Go to the home page', '/'], true], [member, ['Open your dashboard', '/dashboard'], true], [admin, ['Open your dashboard', '/admin/dashboard'], false],
    ])('that do not exist lead somewhere useful %#', async (user, [name, address], generates) => {
      await open('/no/such/page', user)
      expect(heading()).toBe('Page not found')
      expect(document.title).toBe('Page not found – OpsForge')
      expect(control(name).getAttribute('href')).toBe(address)
      expect(Boolean(control('Generate a project'))).toBe(generates)
    })

    it.each([
      ['/app/projects/7/analysis', 'Project analysis'], ['/app/projects/7/github/push', 'Push to GitHub'], ['/app/logs/external/7', 'External project logs'], ['/app/generated-files/7', 'Generated file'], ['/result/7', 'Project result'], ['/app/upload-project', 'Upload a repository'],
    ])('give the window a name: %s', async (path, title) => {
      await open(path, member)
      expect(document.title).toBe(`${title} – OpsForge`)
    })
  })

  describe('moving between pages', () => {
    it('starts at the top and hands the keyboard to the new page', async () => {
      await open('/app/settings', member)
      window.scrollTo.mockClear()
      await act(async () => container.querySelector('aside a[href="/app/logs"]').click())
      await settle()
      expect(heading()).toBe('Logs')
      expect(window.scrollTo).toHaveBeenCalledWith({ top: 0, left: 0, behavior: 'instant' })
      expect(document.activeElement).toBe(document.getElementById('main-content'))
    })

    it('replaces a page that fails with a way out, and the menu goes on working', async () => {
      const logged = vi.spyOn(console, 'error').mockImplementation(() => {})
      broken = true
      await open('/app/settings', member)
      expect(heading()).toBe('This page could not be shown')
      expect(container.textContent).not.toContain('private diagnostic')
      expect(logged).toHaveBeenCalled()
      expect(control('Reload page')).toBeDefined()
      await act(async () => container.querySelector('aside a[href="/app/logs"]').click())
      await settle()
      expect(heading()).toBe('Logs')
    })

    it('loads the site again once when the files of a page are gone', async () => {
      vi.spyOn(console, 'error').mockImplementation(() => {})
      const reload = vi.spyOn(window.location, 'reload').mockImplementation(() => {})
      sessionStorage.clear()
      await open('/app/deployments', member)
      expect(reload).toHaveBeenCalledOnce()
      expect(container.querySelector('output').textContent).toBe('Loading page…')
      // After the reload the files are missing again, so another one would not help.
      await act(async () => root.unmount())
      root = createRoot(container)
      vi.resetModules()
      const { default: ReloadedApp } = await import('../src/App')
      const { api: reloadedApi } = await import('../src/services/api')
      reloadedApi.defaults.adapter = api.defaults.adapter
      await open('/app/deployments', member, ReloadedApp)
      expect(reload).toHaveBeenCalledOnce()
      expect(heading()).toBe('This page could not be shown')
      await press('Reload page')
      expect(reload).toHaveBeenCalledTimes(2)
      sessionStorage.clear()
    })

    it('fetches a page as soon as somebody points at its link', async () => {
      await open('/app/settings', member)
      const point = (node, type = 'pointerover') => act(async () => node.dispatchEvent(new Event(type, { bubbles: true })))
      await point(container.querySelector('aside a[href="/app/incidents"]'))
      await point(container.querySelector('aside a[href="/app/security"]'), 'focusin')
      await point(container)
      await vi.dynamicImportSettled()
      expect(heading()).toBe('Settings')
      // An address without a page is no problem.
      await expect(preloadPage('/no/such/page?x=1')).resolves.toBeUndefined()
      await expect(preloadPage('/app/deployments')).resolves.toBeUndefined()
    })
  })

  describe('messages for failed requests', () => {
    it('come from OpsForge, never from the server', () => {
      expect(apiErrorMessage(refused('FORBIDDEN', 403))).toBe('Access denied.')
      expect(apiErrorMessage(refused('UNHEARD_OF'), 'Not saved.')).toBe('Not saved.')
      expect(apiErrorMessage(new Error('private diagnostic'))).toBe('Request failed')
    })

    it('say when the cluster is the reason', () => {
      expect(clusterErrorMessage(refused('SERVICE_UNAVAILABLE', 503), 'Not read.')).toContain('cannot reach')
      expect(clusterErrorMessage(new Error('private diagnostic'), 'Not read.')).toBe('Not read.')
    })
  })
})
