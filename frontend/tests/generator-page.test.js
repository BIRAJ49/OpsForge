// @vitest-environment happy-dom
import { act, createElement } from 'react'
import { Link, Route, Routes } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import GeneratorPage from '../src/pages/saas/GeneratorPage'
import { api } from '../src/services/api'
import { getProjects } from '../src/utils/generator'
import { later, refused, response, setUpPage, stubStorage, unreachable } from './page'

const user = { id: 11, role: 'USER', name: 'Test Operator', email: 'operator@example.com' }

const made = { files: { 'README.md': '# Shop' }, features: ['Docker Compose file'], tools: ['Go', 'Redis'] }
const used = (count) => ({ count, limit: 3, remaining: 3 - count })

describe('generator page', () => {
  const page = setUpPage()
  let stored, post
  beforeEach(() => {
    sessionStorage.clear()
    stored = stubStorage()
    post = vi.spyOn(api, 'post').mockResolvedValue(response({ id: 9, ...made, usage: used(1) }))
  })

  function Result() {
    return createElement('p', { id: 'result' }, 'Saved')
  }
  const open = (person = null) => page.show(createElement('div', null, createElement(Routes, null,
    createElement(Route, { path: '/generate', element: createElement(GeneratorPage, { user: person }) }),
    createElement(Route, { path: '/result/:id', element: createElement(Result) }),
    createElement(Route, { path: '*', element: createElement(Link, { to: '/generate' }, 'Generator') }),
  ), createElement(Link, { to: '/elsewhere' }, 'Somewhere else')), '/generate')
  const starting = (text) => page.all('button').find((node) => node.textContent.trim().startsWith(text))
  const result = () => page.find('#result')?.textContent

  describe('for visitors', () => {
    it('asks for a description first and puts the cursor there', async () => {
      await open()
      expect(page.text()).toContain('3 of 3 guest generations left. Results are saved in this browser.')
      await page.submit()
      expect(page.find('[role="alert"]').textContent).toContain('Describe what you want to build first.')
      expect(document.activeElement).toBe(page.find('textarea'))
      expect(post).not.toHaveBeenCalled()
      await page.click(starting('A React and FastAPI dashboard'))
      expect(page.find('textarea').value).toContain('React and FastAPI')
      expect(page.find('[role="alert"]')).toBeNull()
    })

    it('gets the files from the server and counts the try', async () => {
      await open()
      await page.type('textarea', 'A Go API with Redis on Kubernetes')
      await page.submit()
      expect(post.mock.calls).toEqual([['/guest/generate', {
        name: expect.any(String), description: 'A Go API with Redis on Kubernetes', template: null, depth: 'Intermediate',
      }, { headers: { 'X-Guest-Id': stored.get('opsforge_guest_id') } }]])
      expect(result()).toBe('Saved')
      expect(getProjects()[0]).toMatchObject({ requirement: 'A Go API with Redis on Kubernetes', ...made })
      expect(stored.get('opsforge_guest_generation_count')).toBe('1')
    })

    it('starts from a template at the chosen depth', async () => {
      await open()
      await page.click(starting('Start from a template'))
      expect(page.find('textarea').placeholder).toBe('Django with PostgreSQL and Redis')
      await page.click(starting('Docker'))
      await page.click(starting('Advanced'))
      expect(starting('Docker').getAttribute('aria-pressed')).toBe('true')
      expect(page.text()).toContain('Advanced also adds Helm, Argo CD and a security scan.')
      await page.press('Generate from template')
      expect(post.mock.calls[0][1]).toEqual({ name: 'Advanced Docker Project', description: '', template: 'Docker', depth: 'Advanced' })
      expect(getProjects()[0].title).toBe('Advanced Docker Project')
    })

    it('keeps the text over a login, until the files are made', async () => {
      await open()
      await page.type('textarea', 'A shop with PostgreSQL')
      await page.show(createElement('p'), '/login')
      await open()
      expect(page.find('textarea').value).toBe('A shop with PostgreSQL')
      await page.submit()
      expect(result()).toBe('Saved')
      expect(sessionStorage).toHaveLength(0)
    })

    it('keeps the template and the depth as well', async () => {
      await open()
      await page.click(starting('Start from a template'))
      await page.click(starting('Terraform'))
      await page.click(starting('Beginner'))
      await page.show(createElement('p'), '/login')
      await open()
      expect(page.texts('[aria-pressed="true"]').map((text) => text.split('An EC2')[0].trim())).toEqual([
        expect.stringContaining('Start from a template'), 'Terraform', 'Beginner',
      ])
      expect(page.find('textarea').value).toBe('')
    })

    it('still reads a draft that is only text', async () => {
      sessionStorage.setItem('opsforge_generator_draft', 'A shop with Redis')
      await open()
      expect(page.find('textarea').value).toBe('A shop with Redis')
    })

    it('stops after three projects and says how to go on', async () => {
      stored.set('opsforge_guest_generation_count', '3')
      await open()
      expect(page.find('.notice').textContent).toBe('You have used all 3 guest generations. Create an account or log in to go on. Your text stays here.')
      expect(page.control('Generate project').disabled).toBe(true)
      await page.press('Create an account')
      expect(page.address()).toBe('/signup')
    })

    it('goes by the server when an earlier answer was lost', async () => {
      post.mockRejectedValueOnce(refused('GUEST_LIMIT', 429))
      await open()
      await page.type('textarea', 'A shop')
      await page.submit()
      expect(page.texts('.notice')).toEqual(['You have used all 3 guest generations. Create an account or log in to go on. Your text stays here.'])
      expect(page.control('Generate project').disabled).toBe(true)
      expect(page.find('textarea').value).toBe('A shop')
    })

    it('says when the browser cannot keep the files', async () => {
      await open()
      await page.type('textarea', 'A shop')
      const keep = localStorage.setItem
      vi.spyOn(localStorage, 'setItem').mockImplementation((key, value) => {
        if (key.includes('projects')) throw new DOMException('full', 'QuotaExceededError')
        keep(key, value)
      })
      await page.submit()
      expect(page.find('[role="alert"]').textContent).toContain('This browser has no room left for the files.')
      expect(page.address()).toBe('/generate')
    })

    it('says why it did not work and keeps the text', async () => {
      post.mockRejectedValueOnce(refused('RATE_LIMITED', 429)).mockRejectedValueOnce(unreachable())
      await open()
      await page.type('textarea', 'A shop')
      await page.submit()
      expect(page.find('[role="alert"]').textContent).toBe('Too many requests. Try again later.')
      await page.submit()
      expect(page.find('[role="alert"]').textContent).toBe('The project could not be generated. Try again.')
      expect(page.find('textarea').value).toBe('A shop')
      expect(getProjects()).toEqual([])
    })

    it('names the stack that has no template and does not count the try', async () => {
      const answer = 'OpsForge has no template for PHP yet. Name one that it knows, such as React.'
      post.mockRejectedValueOnce(refused('STACK_NOT_SUPPORTED', 409, answer))
      await open()
      await page.type('textarea', 'A PHP shop')
      await page.submit()
      expect(page.find('[role="alert"]').textContent).toBe(answer)
      expect(page.text()).toContain('3 of 3 guest generations left.')
      expect(getProjects()).toEqual([])
    })
  })

  describe('for members', () => {
    beforeEach(() => vi.spyOn(api, 'get').mockResolvedValue(response({ preferences: { default_environment: 'prod' } })))

    it('saves the project with the default environment, or another one', async () => {
      await open(user)
      expect(page.text()).toContain('Projects are saved to your account.')
      expect(page.find('select').value).toBe('prod')
      await page.choose('select', 'staging')
      await page.type('textarea', 'A self-healing FastAPI service with Prometheus on Kubernetes')
      await page.submit()
      expect(post.mock.calls[0]).toEqual(['/projects', expect.objectContaining({ environment: 'staging', app_type: 'fullstack', security_scan_enabled: true })])
      expect(post.mock.calls[0][1].name).toMatch(/^[a-z0-9]+(-[a-z0-9]+)*$/)
      expect(post.mock.calls[0][1]).toMatchObject({ template: null, depth: 'Intermediate' })
      expect(post).toHaveBeenCalledTimes(1)
      expect(getProjects()).toEqual([])
      expect(page.address()).toBe('/result/backend-9')
      expect(result()).toBe('Saved')
    })

    it('sends the chosen template and depth', async () => {
      await open(user)
      await page.click(starting('Start from a template'))
      await page.click(starting('Docker'))
      await page.click(starting('Beginner'))
      await page.press('Generate from template')
      expect(post.mock.calls).toEqual([['/projects', expect.objectContaining({ template: 'Docker', depth: 'Beginner' })]])
      expect(page.address()).toBe('/result/backend-9')
    })

    it('sends the same single request again after a failure', async () => {
      post.mockRejectedValueOnce(refused('INTERNAL_SERVER_ERROR', 500))
      await open(user)
      await page.type('textarea', 'A shop')
      await page.submit()
      expect(page.find('[role="alert"]')).not.toBeNull()
      expect(getProjects()).toEqual([])
      await page.submit()
      expect(post.mock.calls.map(([path]) => path)).toEqual(['/projects', '/projects'])
      expect(result()).toBe('Saved')
    })

    it('tells how long it takes while it works', async () => {
      let finish
      post.mockReturnValue(new Promise((done) => { finish = done }))
      await open(user)
      await page.type('textarea', 'A shop')
      await page.submit()
      expect(page.find('.form-footer output').textContent).toBe('Writing your files. This can take up to a minute.')
      expect(page.control('Generate project').getAttribute('aria-busy')).toBe('true')
      await act(async () => finish(response({ id: 9 })))
      expect(result()).toBe('Saved')
    })

    it('leaves somebody alone who has opened another page in the meantime', async () => {
      const { promise, arrive } = later({ id: 9, ...made })
      post.mockReturnValue(promise)
      await open(user)
      await page.type('textarea', 'A shop')
      await page.submit()
      await page.press('Somewhere else')
      await arrive()
      expect(page.address()).toBe('/elsewhere')
      expect(sessionStorage.getItem('opsforge_generator_draft')).toBeNull()
    })

    it('keeps the next text that is entered while the files are made', async () => {
      const { promise, arrive } = later({ id: 9, ...made })
      post.mockReturnValue(promise)
      await open(user)
      await page.type('textarea', 'A shop')
      await page.submit()
      await page.press('Somewhere else')
      await page.press('Generator')
      await page.type('textarea', 'A blog')
      await arrive()
      expect(page.address()).toBe('/generate')
      expect(page.find('textarea').value).toBe('A blog')
      expect(JSON.parse(sessionStorage.getItem('opsforge_generator_draft')).requirement).toBe('A blog')
    })

    it.each(['\u{1f680}\u{1f680}', '--'])('finds a name for the project when the title has no letters', async (title) => {
      await open(user)
      await page.type('textarea', `An app called "${title}"`)
      await page.submit()
      expect(post.mock.calls[0][1].name).toBe('generated-project')
    })

    it('keeps the text when the server does not answer', async () => {
      post.mockRejectedValue(unreachable())
      await open(user)
      await page.type('textarea', 'A shop')
      await page.submit()
      expect(page.find('[role="alert"]').textContent).toBe('The project could not be generated. Try again.')
      expect(page.find('textarea').value).toBe('A shop')
      expect(getProjects()).toEqual([])
    })

    it('starts with development when the settings are not there', async () => {
      vi.mocked(api.get).mockRejectedValueOnce(unreachable()).mockResolvedValueOnce(response({}))
      await open(user)
      expect(page.find('select').value).toBe('dev')
      expect(page.find('select').disabled).toBe(false)
      await page.show(createElement('p'), '/other')
      await open(user)
      expect(page.find('select').value).toBe('dev')
    })

    it('waits for the settings before it generates', async () => {
      let answer
      vi.mocked(api.get).mockReturnValue(new Promise((done) => { answer = done }))
      await open(user)
      await page.type('textarea', 'A shop')
      expect(page.control('Generate project').disabled).toBe(true)
      await page.submit()
      expect(post).not.toHaveBeenCalled()
      await page.show(createElement('p'), '/other')
      await act(async () => answer(response({ preferences: { default_environment: 'prod' } })))
      expect(page.text()).toBe('')
    })
  })
})
