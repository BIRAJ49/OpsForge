// @vitest-environment happy-dom
import { act, createElement } from 'react'
import { Route, Routes } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import GeneratorPage from '../src/pages/saas/GeneratorPage'
import ResultPage from '../src/pages/saas/ResultPage'
import { api } from '../src/services/api'
import { recordDownloads, refused, response, setUpPage, stubStorage, unreachable } from './page'

const plan = {
  title: 'Generated title', projectType: 'gitops', difficulty: 'Advanced', requirement: 'A shop with GitOps',
  overview: 'An overview of the shop.', features: ['Health checks'], architecture: 'Browser, API and database.',
  tools: ['React', 'FastAPI'], steps: ['Review the files', 'Deploy'],
  files: { Dockerfile: 'FROM scratch\nUSER app', 'README.md': '# Shop' },
}
const member = { id: 11, role: 'USER', name: 'Alex', email: 'alex@example.com' }
const saved = { ...plan, id: 'local-1', title: 'Guest shop', downloads: { zip: 1, pdf: 0 } }

describe('the generated project', () => {
  const page = setUpPage()
  let storage
  beforeEach(() => { storage = stubStorage({ opsforge_generated_projects: JSON.stringify([saved]) }) })
  const open = (id = 'backend-7') => page.show(createElement(Routes, null,
    createElement(Route, { path: '/result/:id', element: createElement(ResultPage) }),
  ), `/result/${id}`)
  const section = async (name) => {
    await page.click(page.all('.section-nav button').find((node) => node.textContent === name))
    return page.find('.ruled-panel')
  }

  it('shows the plan of a saved project section by section', async () => {
    const get = vi.spyOn(api, 'get').mockResolvedValue(response({ ...plan, project: { name: 'Shop', created_at: '2026-12-04T12:00:00Z' } }))
    await open()
    expect(get).toHaveBeenCalledWith('/projects/7/result')
    expect(page.find('h1').textContent).toBe('Shop')
    expect(page.find('header dl').textContent).toContain('TypeGitOpsDepthAdvancedGenerated')
    expect(page.control('Push to GitHub').getAttribute('href')).toBe('/app/projects/7/github/push')
    expect(page.find('#result-section-title').textContent).toBe('Overview')
    expect(page.find('header').textContent).not.toContain('A shop with GitOps')
    expect(page.find('.ruled-panel').textContent).toContain('A shop with GitOps')
    expect(page.find('.ruled-panel').textContent).toContain('Files2Steps2Downloads0')
    expect((await section('Features')).textContent).toContain('Health checks')
    expect((await section('Architecture')).textContent).toContain('Browser, API and database.')
    expect((await section('Tools')).querySelectorAll('li')).toHaveLength(2)
    expect((await section('Steps')).textContent).toContain('02Deploy')
    expect((await section('README')).textContent).toContain('# Shop')
    expect(page.all('.section-nav [aria-pressed="true"]').map((node) => node.textContent)).toEqual(['README'])
  })

  it('leads to the analysis when the files of a repository were not chosen yet', async () => {
    vi.spyOn(api, 'get').mockResolvedValue(response({ ...plan, files: {}, project: { name: 'Shop' } }))
    await open()
    expect(page.find('h1').textContent).toBe('Shop')
    expect(page.text()).toContain('This project has no generated files yet.')
    expect(page.control('Choose the files').getAttribute('href')).toBe('/app/projects/7/analysis')
    expect(page.control('ZIP')).toBeUndefined()
  })

  it('shows no depth when none was chosen', async () => {
    vi.spyOn(api, 'get').mockResolvedValue(response({ ...plan, difficulty: null }))
    await open()
    expect(page.find('header dl').textContent).toContain('TypeGitOps')
    expect(page.find('header dl').textContent).not.toContain('Depth')
  })

  it('copies one file, all of them or the README', async () => {
    vi.useFakeTimers()
    const writeText = vi.spyOn(navigator.clipboard, 'writeText').mockResolvedValue()
    vi.spyOn(api, 'get').mockResolvedValue(response(plan))
    await open()
    const files = await section('Code files')
    expect([...files.querySelectorAll('.file-browser-names small')].map((node) => node.textContent)).toEqual(['2 lines', '1 line'])
    await page.press('Copy code')
    expect(writeText).toHaveBeenLastCalledWith('FROM scratch\nUSER app')
    await page.press('Copy all')
    expect(writeText).toHaveBeenLastCalledWith('# Dockerfile\nFROM scratch\nUSER app\n\n# README.md\n# Shop')
    expect(page.control('All files copied')).toBeDefined()
    await page.click(files.querySelectorAll('.file-browser-names button')[1])
    expect(files.querySelector('.file-text').textContent).toBe('# Shop')
    await act(async () => vi.advanceTimersByTimeAsync(1800))
    expect(page.control('Copy all')).toBeDefined()
    writeText.mockRejectedValue(new Error('denied'))
    await section('README')
    await page.press('Copy code')
    expect(page.find('[role="alert"]').textContent).toContain('did not allow copying')
  })

  it('downloads a saved project and counts it', async () => {
    const names = recordDownloads()
    const get = vi.spyOn(api, 'get').mockImplementation(async (path) => (path.includes('/download/') ? { data: new Blob(['file']) } : response(plan)))
    await open()
    await page.press('ZIP')
    await page.press('PDF')
    expect(names).toEqual(['generated-title.zip', 'generated-title.pdf'])
    expect(get).toHaveBeenCalledWith('/projects/7/download/pdf', { responseType: 'blob' })
    const list = await section('Downloads')
    expect(list.textContent).toContain('Every generated file, in its folder layout. Downloaded once.')
    await page.press('Download ZIP')
    expect(list.textContent).toContain('Downloaded 2 times.')
  })

  it('opens a project of this browser and invites guests to create an account', async () => {
    const get = vi.spyOn(api, 'get')
    await open('local-1')
    expect(get).not.toHaveBeenCalled()
    expect(page.find('h1').textContent).toBe('Guest shop')
    expect(page.text()).toContain('Saved in this browser only.')
    expect(page.control('Create an account').getAttribute('href')).toBe('/signup')
    storage.set('opsforge_user', JSON.stringify({ email: 'alex@example.com' }))
    await section('Tools')
    expect(page.control('Create an account')).toBeUndefined()
    expect(page.control('Open it in the generator').getAttribute('href')).toBe('/generate')
  })

  it.each([
    ['Create an account', '/signup', { generationMode: 'ai' }, 'A shop with GitOps'],
    ['Create an account', '/signup', { generationMode: 'template', projectType: 'Docker', requirement: 'Generated from the Docker template.' }, ''],
    ['Open it in the generator', '/generate', { generationMode: 'template', projectType: 'Docker' }, 'A shop with GitOps'],
  ])('takes the project along to an account %#', async (link, address, entered, text) => {
    sessionStorage.clear()
    storage.set('opsforge_generated_projects', JSON.stringify([{ ...saved, ...entered }]))
    if (address === '/generate') storage.set('opsforge_user', JSON.stringify(member))
    await open('local-1')
    await page.press(link)
    expect(page.address()).toBe(address)
    vi.spyOn(api, 'get').mockResolvedValue(response({}))
    const post = vi.spyOn(api, 'post').mockResolvedValue(response({ id: 12 }))
    await page.show(createElement(GeneratorPage, { user: member }), '/generate')
    expect(page.find('output.notice').textContent).toBe('Your description and choices are still here. Generate the project to save it in your account.')
    expect(page.find('textarea').value).toBe(text)
    await page.submit()
    expect(post.mock.calls[0]).toEqual(['/projects', expect.objectContaining({
      depth: 'Advanced', template: entered.generationMode === 'template' ? 'Docker' : null,
    })])
    expect(sessionStorage).toHaveLength(0)
  })

  it('copes with a plan that has gaps', async () => {
    storage.set('opsforge_generated_projects', JSON.stringify([{ id: 'local-1', title: 'Bare', overview: 'Short.' }]))
    await open('local-1')
    expect((await section('Features')).textContent).toContain('This project has no feature list.')
    expect((await section('Code files')).textContent).toContain('This project has no files.')
    expect((await section('README')).textContent).toContain('This project has no README.')
    expect(page.control('Copy all')).toBeUndefined()
  })

  it('says when a project does not exist in this browser', async () => {
    await open('local-9')
    expect(page.find('h1').textContent).toBe('Project not found')
    expect(page.control('Generate a project').getAttribute('href')).toBe('/generate')
  })

  it('offers a retry when the server does not answer', async () => {
    const get = vi.spyOn(api, 'get').mockRejectedValue(unreachable())
    await open()
    expect(page.find('h1').textContent).toBe('Generated project')
    expect(page.find('[role="alert"]').textContent).toBe('The project could not be loaded. Check your connection, then try again.')
    get.mockRejectedValue(refused('NOT_FOUND', 404))
    await page.press('Retry')
    expect(page.find('[role="alert"]').textContent).toBe('This does not exist any more, or it belongs to another account.')
    get.mockResolvedValue(response(plan))
    await page.press('Retry')
    expect(page.find('h1').textContent).toBe('Generated title')
  })
})
