// @vitest-environment happy-dom
import { act, createElement } from 'react'
import { describe, expect, it, vi } from 'vitest'
import { ActivityBar } from '../src/components/layout/ActivityBar'
import { AppNav } from '../src/components/layout/AppNav'
import { WorkspaceLayout } from '../src/components/layout/Sidebar'
import { canAccess, entriesFor, isInSection, navigationPath } from '../src/config/navigation'
import { initials } from '../src/utils/people'
import { api } from '../src/services/api'
import { setUpPage, stubStorage } from './page'

const member = { role: 'USER', name: 'Test Operator', email: 'operator@example.com' }
const admin = { ...member, role: 'ADMIN' }

describe('workspace frame', () => {
  const page = setUpPage()
  const open = (path, user = member, onLogout = vi.fn()) => page.show(createElement(WorkspaceLayout, { user, onLogout }, 'The page'), path)
  const fire = (target, type) => act(async () => target.dispatchEvent(new Event(type, { bubbles: true })))

  describe('menu', () => {
    it('shows people their pages and marks the open one', async () => {
      await open('/app/projects/7/analysis')
      expect(page.find('aside [aria-current="page"]').textContent).toBe('Project analysis')
      expect(page.find('.workspace-breadcrumb').textContent).toBe('WorkspaceProject analysis')
      expect(page.find('aside').textContent).toContain('Test Operator')
      expect(page.find('aside').textContent).not.toContain('Audit logs')
      expect(page.control('New project').getAttribute('href')).toBe('/generate')
      expect(page.find('main').textContent).toBe('The page')
    })

    it('shows admins their own pages', async () => {
      await open('/admin/audit-logs', admin)
      expect(page.find('aside nav').getAttribute('aria-label')).toBe('Admin navigation')
      expect(page.find('.workspace-breadcrumb').textContent).toBe('Admin consoleAudit logs')
      expect(page.find('aside').textContent).not.toContain('Upload repository')
      expect(page.control('New project')).toBeUndefined()
    })

    it.each([
      [undefined, true], [true, true], [false, false],
    ])('has the pages of the cluster only where apps can run (%s)', async (deploys, shown) => {
      await open('/dashboard', { ...member, can_deploy: deploys })
      const names = page.all('aside nav a').map((node) => node.textContent)
      expect(['Deployments', 'GitOps', 'Kubernetes', 'Logs', 'Healing actions'].map((name) => names.includes(name))).toEqual(Array(5).fill(shown))
      expect(names).toEqual(expect.arrayContaining(['Projects', 'Monitoring', 'Incidents', 'OpsMind']))
    })

    it.each([
      ['/profile', 'Profile'], ['/result/7', 'Project result'], ['/app/connect-github', 'GitHub connection'], ['/app/upload-project', 'Upload repository'], ['/app/unknown', 'Overview'],
    ])('names the page %s, which is not in the menu', async (path, name) => {
      await open(path)
      expect(page.find('.workspace-breadcrumb [aria-current]').textContent).toBe(name)
    })

    it('does not offer a new project twice', async () => {
      for (const path of ['/dashboard', '/app/projects', '/generate']) {
        await open(path)
        expect(page.find('.workspace-new-project')).toBeNull()
      }
    })

    it('gets smaller and back', async () => {
      await open('/dashboard')
      await page.press('Collapse sidebar')
      expect(page.find('.workspace-shell').classList.contains('is-compact')).toBe(true)
      expect(page.control('Expand sidebar').getAttribute('aria-expanded')).toBe('false')
      await page.press('Expand sidebar')
      expect(page.find('.workspace-shell').classList.contains('is-compact')).toBe(false)
    })

    it('opens as a drawer on a phone and closes on the way to a page', async () => {
      let widen
      vi.stubGlobal('matchMedia', (query) => ({ matches: query.includes('64rem'), addEventListener: (_, change) => { widen = change }, removeEventListener: vi.fn() }))
      await open('/dashboard')
      const drawer = page.find('.workspace-drawer')
      await page.press('Open navigation')
      expect(drawer.open).toBe(true)
      await page.press('Close navigation')
      expect(drawer.open).toBe(false)
      await page.press('Open navigation')
      await page.click(drawer.querySelector('a[href="/app/logs"]'))
      expect(drawer.open).toBe(false)
      expect(page.address()).toBe('/app/logs')
      expect(page.find('aside [aria-current="page"]').textContent).toBe('Logs')
      await page.press('Open navigation')
      await act(async () => widen())
      expect(drawer.open).toBe(false)
    })
  })

  describe('account menu', () => {
    const menu = () => page.find('.workspace-account-menu')
    const unfold = () => act(async () => { menu().open = true })

    it('leads to the profile and logs out', async () => {
      const onLogout = vi.fn()
      await open('/dashboard', member, onLogout)
      expect(menu().querySelector('summary').textContent).toBe('TOAccount menu')
      await unfold()
      await page.press('Log out')
      expect(onLogout).toHaveBeenCalledOnce()
      await page.click(menu().querySelector('a[href="/profile"]'))
      expect(menu().open).toBe(false)
      expect(page.address()).toBe('/profile')
      await unfold()
      await page.click(menu().querySelector('a[href="/app/connect-github"]'))
      expect(menu().open).toBe(false)
    })

    it('closes on Escape, beside it and when the focus moves on', async () => {
      await open('/dashboard')
      await unfold()
      await fire(menu().querySelector('a'), 'pointerdown')
      expect(menu().open).toBe(true)
      await page.key('Enter', {}, document)
      expect(menu().open).toBe(true)
      await page.key('Escape', {}, document)
      expect(menu().open).toBe(false)
      expect(document.activeElement).toBe(menu().querySelector('summary'))
      await page.key('Escape', {}, document)
      await unfold()
      await fire(page.find('main'), 'pointerdown')
      expect(menu().open).toBe(false)
      await unfold()
      await fire(page.find('main'), 'focusin')
      expect(menu().open).toBe(false)
    })
  })

  describe('search', () => {
    const dialog = () => page.find('.workspace-command')
    const options = () => page.texts('.workspace-command [role="option"] strong')
    const chosen = () => page.find('.workspace-command [aria-selected="true"] strong')?.textContent

    it('finds a page with the keyboard alone', async () => {
      await open('/dashboard')
      await page.key('k', { ctrlKey: true })
      expect(dialog().open).toBe(true)
      expect(dialog().hasAttribute('data-instant')).toBe(true)
      const input = dialog().querySelector('input')
      expect(document.activeElement).toBe(input)
      expect(options()).toContain('Upload repository')
      expect(options()).not.toContain('Audit logs')
      expect(chosen()).toBe('Dashboard')
      await page.key('ArrowUp', {}, input)
      expect(chosen()).toBe('Profile')
      await page.key('ArrowDown', {}, input)
      await page.key('ArrowDown', {}, input)
      expect(chosen()).toBe('Generate')
      expect(input.getAttribute('aria-activedescendant')).toBe(page.find('[aria-selected="true"]').id)
      await page.key('Enter', {}, input)
      expect(dialog().open).toBe(false)
      expect(page.address()).toBe('/generate')
    })

    it('narrows while typing and says when nothing fits', async () => {
      await open('/dashboard')
      await page.click(page.find('.workspace-command-trigger'))
      expect(dialog().hasAttribute('data-instant')).toBe(false)
      const input = dialog().querySelector('input')
      await page.type(input, '  KUBER')
      expect(options()).toEqual(['Kubernetes'])
      await page.type(input, 'nothing like this')
      expect(options()).toEqual([])
      expect(dialog().textContent).toContain('No matching pages')
      await page.key('Enter', {}, input)
      expect(dialog().open).toBe(true)
      await page.type(input, 'log')
      const last = page.all('.workspace-command [role="option"]').at(-1)
      await fire(last, 'pointermove')
      expect(last.getAttribute('aria-selected')).toBe('true')
      await page.key('a', {}, input)
      await page.type(input, 'kubernetes')
      await page.click(page.find('.workspace-command [role="option"]'))
      expect(page.address()).toBe('/app/kubernetes')
    })

    it('closes with its shortcut and its button, and starts afresh', async () => {
      await open('/admin/dashboard', admin)
      await page.key('k', { metaKey: true })
      expect(options()).toEqual(['Platform overview', 'Users', 'All projects', 'System usage', 'Monitoring', 'Healing actions', 'Audit logs', 'Connect GitHub', 'Profile'])
      await page.type(dialog().querySelector('input'), 'users')
      await page.key('K', { metaKey: true })
      expect(dialog().open).toBe(false)
      await page.key('k')
      expect(dialog().open).toBe(false)
      await page.click(page.find('.workspace-command-trigger'))
      expect(dialog().querySelector('input').value).toBe('')
      await page.press('Close search')
      expect(dialog().open).toBe(false)
    })
  })

  describe('line at the top of the window', () => {
    const busy = () => page.find('.activity-bar').dataset.busy === 'true'
    const send = (name) => act(async () => window.dispatchEvent(new CustomEvent(`opsforge:api-${name}`)))

    it('runs until the last request has ended', async () => {
      await page.show(createElement(ActivityBar))
      expect(busy()).toBe(false)
      await send('start')
      await send('start')
      await send('end')
      expect(busy()).toBe(true)
      expect(page.find('progress').getAttribute('aria-label')).toBe('Loading data')
      await send('end')
      expect(busy()).toBe(false)
      await send('end')
      await send('start')
      expect(busy()).toBe(true)
    })

    it.each([
      ['get', {}, true],
      ['get', { quiet: true }, false],
      ['post', {}, false],
      ['put', {}, false],
      ['patch', {}, false],
      ['delete', {}, false],
    ])('follows loading only: %s %o', async (method, options, shown) => {
      stubStorage()
      await page.show(createElement(ActivityBar))
      for (const succeeds of [true, false]) {
        let answer
        const adapter = (config) => new Promise((resolve, reject) => {
          answer = () => (succeeds ? resolve({ data: {}, config }) : reject(Object.assign(new Error('Network Error'), { config })))
        })
        let request
        await act(async () => { request = api.request({ url: '/example', method, adapter, ...options }).catch(() => {}) })
        expect(busy()).toBe(shown)
        await act(async () => { answer(); await request })
        expect(busy()).toBe(false)
      }
    })

    it('starts from the left again only after a pause', async () => {
      vi.useFakeTimers()
      await page.show(createElement(ActivityBar))
      await send('start')
      const line = page.find('.activity-bar span')
      await send('end')
      await send('start')
      expect(page.find('.activity-bar span')).toBe(line)
      await send('end')
      vi.advanceTimersByTime(1000)
      await send('start')
      expect(page.find('.activity-bar span')).not.toBe(line)
    })
  })

  describe('public pages', () => {
    it('lead visitors to the generator, a login and an account', async () => {
      await page.show(createElement(AppNav), '/')
      expect(page.texts('.public-nav a')).toEqual(['OpsForge.', 'Platform', 'Workflow', 'Generator', 'Log in', 'Get started'])
      await page.show(createElement(AppNav), '/login')
      expect(page.texts('.public-nav-links a')).toEqual(['Home', 'Generator'])
    })

    it('lead people with an account back to their work', async () => {
      const onLogout = vi.fn()
      await page.show(createElement(AppNav, { user: member, onLogout }), '/')
      expect(page.control('Dashboard').getAttribute('href')).toBe('/dashboard')
      expect(page.control('Generator')).toBeUndefined()
      await page.press('Log out')
      expect(onLogout).toHaveBeenCalledOnce()
      await page.show(createElement(AppNav, { user: admin }), '/')
      expect(page.control('Dashboard').getAttribute('href')).toBe('/admin/dashboard')
    })
  })

  it('reads addresses and rights carefully', () => {
    const items = [{ minRole: 'USER' }, { minRole: 'USER', deploys: true }, { minRole: 'ADMIN' }]
    expect([entriesFor(undefined, items), entriesFor({ ...admin, can_deploy: false }, items)].map((entries) => entries.length)).toEqual([0, 2])
    expect(['/APP/PROJECTS///', '///', ''].map(navigationPath)).toEqual(['/app/projects', '/', '/'])
    expect(isInSection('/app/projects/7/analysis', '/app/projects')).toBe(false)
    expect(isInSection('/app/projects/7/github/push', '/app/projects')).toBe(true)
    expect(isInSection('/result/7', '/app/projects')).toBe(true)
    expect(isInSection('/app/projects-old', '/app/projects')).toBe(false)
    expect([canAccess('ADMIN', 'USER'), canAccess('USER', 'ADMIN'), canAccess(undefined), canAccess('USER')]).toEqual([true, false, false, true])
    expect([initials({ name: 'Test Middle Operator' }), initials({ email: 'operator@example.com' })]).toEqual(['TM', 'O'])
  })
})
