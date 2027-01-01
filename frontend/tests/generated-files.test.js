// @vitest-environment happy-dom
import { act, createElement } from 'react'
import { Route, Routes } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import GeneratedFilePreview from '../src/pages/GeneratedFilePreview'
import GeneratedFiles from '../src/pages/GeneratedFiles'
import { api } from '../src/services/api'
import { later, recordDownloads, refused, response, setUpPage, unreachable } from './page'

const readme = { id: 29, file_name: 'README.md', file_path: 'README.md', file_type: 'docs' }
const service = { id: 30, file_name: 'service.yaml', file_path: 'k8s/service.yaml', file_type: 'kubernetes', content: 'kind: Service' }
const empty = { id: 31, file_name: '.env.example', file_path: '.env.example', file_type: 'env', content: '' }
const shop = { id: 7, name: 'Shop', deployment_type: 'gitops', environment: 'dev', has_analysis: true, github_repo_url: 'https://github.com/example/shop', updated_at: '2026-12-04T12:00:00Z' }

describe('generated files', () => {
  const page = setUpPage()
  let answers
  beforeEach(() => {
    answers = {
      '/projects': () => response([shop]),
      '/projects/7/generated-files': () => response([readme, service, empty]),
      '/generated-files/29': () => response({ ...readme, project_id: 7, content: '# Shop' }),
      '/generated-files/29/download': () => ({ data: new Blob(['# Shop']) }),
      '/projects/7/download/zip': () => ({ data: new Blob(['zip']), headers: { 'content-disposition': 'attachment; filename="shop.zip"' } }),
    }
    vi.spyOn(api, 'get').mockImplementation(async (path) => answers[path]())
  })
  const open = (path = '/app/generated-files?project=7') => page.show(createElement(GeneratedFiles), path)
  const shown = () => page.find('.file-text').textContent
  const choose = (path) => page.click(page.all('.file-browser-names button').find((node) => node.textContent.startsWith(path)))

  it('starts with the projects and opens the files of one', async () => {
    await open('/app/generated-files')
    const link = page.find('.row-link')
    expect(link.textContent).toContain('ShopGitOpsDevelopmentexample/shopChanged')
    await page.click(link)
    expect(page.address()).toBe('/app/generated-files?project=7')
    expect(page.find('h1').textContent).toBe('Shop')
    expect(page.text()).toContain('3 generated files. Pick one to read, copy or regenerate it.')
    expect(page.control('Push to GitHub').getAttribute('href')).toBe('/app/projects/7/github/push')
    expect(page.control('Open analysis').getAttribute('href')).toBe('/app/projects/7/analysis')
  })

  it('groups the files and fetches the text of each one once', async () => {
    await open()
    expect(page.texts('.file-browser-names h3')).toEqual(['Environment', 'Kubernetes', 'Documentation'])
    expect(shown()).toBe('This file is empty.')
    await choose('k8s/service.yaml')
    expect(shown()).toBe('kind: Service')
    expect(page.find('.file-browser-bar h3').innerHTML).toBe('k8s/<wbr>service.yaml')
    await choose('README.md')
    expect(shown()).toBe('# Shop')
    await choose('k8s/service.yaml')
    await choose('README.md')
    expect(api.get.mock.calls.filter(([path]) => path === '/generated-files/29')).toHaveLength(1)
  })

  it('finds a file by its name', async () => {
    await open()
    await page.type('input[type="search"]', 'SERVICE')
    expect(page.texts('.file-browser-names button')).toEqual(['k8s/service.yaml'])
    await page.type('input[type="search"]', 'nothing')
    expect(page.find('.file-browser-names').textContent).toBe('No files match that search.')
  })

  it.each([
    [`attachment; filename="project.zip"; filename*=UTF-8''%F0%9F%9A%80.zip`, '\u{1f680}.zip'],
    [undefined, 'opsforge-generated-files.zip'],
  ])('names the ZIP as the server says: %s', async (header, name) => {
    const names = recordDownloads()
    answers['/projects/7/download/zip'] = () => ({ data: new Blob(['zip']), headers: { 'content-disposition': header } })
    await open()
    await page.press('Download ZIP')
    expect(names).toEqual([name])
  })

  it('copies, downloads and regenerates the file that is open', async () => {
    vi.useFakeTimers()
    const names = recordDownloads()
    const writeText = vi.spyOn(navigator.clipboard, 'writeText').mockResolvedValue()
    const post = vi.spyOn(api, 'post').mockResolvedValue(response({ ...readme, content: '# New' }))
    await open()
    await choose('README.md')
    await page.press('Copy')
    expect(writeText).toHaveBeenCalledWith('# Shop')
    expect(page.control('Copied')).toBeDefined()
    await act(async () => vi.advanceTimersByTimeAsync(1800))
    expect(page.control('Copied')).toBeUndefined()
    writeText.mockRejectedValue(new Error('denied'))
    await page.press('Copy')
    expect(page.find('[role="alert"]').textContent).toBe('Your browser did not allow copying. Select the text and copy it by hand.')
    await page.press('Download')
    await page.press('Download ZIP')
    expect(names).toEqual(['README.md', 'shop.zip'])
    // Safari asks for permission first, and the file is still there when the answer takes a while.
    await act(async () => vi.advanceTimersByTimeAsync(30_000))
    expect(URL.revokeObjectURL).not.toHaveBeenCalled()
    await act(async () => vi.advanceTimersByTimeAsync(30_000))
    expect(URL.revokeObjectURL).toHaveBeenCalledWith('blob:local')
    await page.press('Regenerate')
    expect(post).toHaveBeenCalledWith('/projects/7/regenerate-file', { file_path: 'README.md' })
    expect(page.find('.notice').textContent).toBe('Regenerated README.md.')
    expect(shown()).toBe('# New')
    await choose('k8s/service.yaml')
    expect(page.find('.notice')).toBeNull()
  })

  it('keeps a file that is opened while another one is regenerated', async () => {
    const answer = later({ ...readme, content: '# New' })
    vi.spyOn(api, 'post').mockReturnValue(answer.promise)
    const notes = { ...readme, id: 32, file_name: 'DEPLOYMENT.md', file_path: 'DEPLOYMENT.md' }
    answers['/projects/7/generated-files'] = () => response([readme, notes])
    answers['/generated-files/32'] = () => response({ ...notes, content: '# Steps' })
    await open()
    await choose('README.md')
    await page.press('Regenerate')
    await choose('DEPLOYMENT.md')
    expect(shown()).toBe('# Steps')
    await answer.arrive()
    expect(shown()).toBe('# Steps')
    await choose('README.md')
    expect(shown()).toBe('# New')
  })

  it('offers no regenerating for a project that was described, as there is no code to read', async () => {
    answers['/projects'] = () => response([{ ...shop, has_analysis: false }])
    await open()
    expect(page.text()).toContain('3 generated files. Pick one to read or copy it.')
    expect(page.control('Download')).toBeDefined()
    expect(page.control('Regenerate')).toBeUndefined()
  })

  it('explains what failed and keeps the rest usable', async () => {
    vi.spyOn(api, 'post').mockRejectedValue(unreachable())
    answers['/generated-files/29'] = () => { throw unreachable() }
    answers['/generated-files/29/download'] = () => { throw unreachable() }
    answers['/projects/7/download/zip'] = () => { throw refused('GITHUB_NO_GENERATED_FILES') }
    await open()
    await choose('README.md')
    expect(page.find('[role="alert"]').textContent).toBe('This file could not be loaded. Check your connection, then open it again.')
    expect(page.control('Copy').disabled).toBe(true)
    await page.press('Download')
    expect(page.texts('[role="alert"]')).toContain('The file could not be downloaded. Try again in a moment.')
    await page.press('Regenerate')
    expect(page.texts('[role="alert"]')).toContain('The file could not be regenerated. Try again in a moment.')
    await page.press('Download ZIP')
    expect(page.texts('[role="alert"]')).toContain('Generate project files before pushing.')
    expect(page.text()).not.toContain('private diagnostic')
    answers['/generated-files/29'] = () => response({ ...readme, content: '# Shop' })
    await choose('k8s/service.yaml')
    await choose('README.md')
    expect(shown()).toBe('# Shop')
  })

  it.each([
    [true, 'Choose files', '/app/projects/7/analysis'],
    [false, 'Open project', '/result/backend-7'],
  ])('leads to the next step when nothing was generated (analysis: %s)', async (analyzed, label, address) => {
    answers['/projects'] = () => response([{ ...shop, has_analysis: analyzed }])
    answers['/projects/7/generated-files'] = () => response([])
    await open()
    expect(page.text()).toContain('Nothing has been generated for this project yet.')
    expect(page.control(label).getAttribute('href')).toBe(address)
    expect(page.control('Open analysis') !== undefined).toBe(analyzed)
    expect(page.control('Push to GitHub').disabled).toBe(true)
    expect(page.control('Download ZIP').disabled).toBe(true)
  })

  it('offers a retry when the files or projects cannot be loaded', async () => {
    answers['/projects/7/generated-files'] = () => { throw unreachable() }
    await open()
    expect(page.find('[role="alert"]').textContent).toBe('The files could not be loaded. Check your connection, then try again.')
    answers['/projects/7/generated-files'] = () => response([service])
    await page.press('Retry')
    expect(page.text()).toContain('1 generated file.')
    answers['/projects'] = () => { throw unreachable() }
    await open('/app/generated-files')
    expect(page.find('[role="alert"]').textContent).toBe('Your projects could not be loaded. Check your connection, then try again.')
  })
})

describe('the page of one generated file', () => {
  const page = setUpPage()
  const open = () => page.show(createElement(Routes, null,
    createElement(Route, { path: '/app/generated-files/:fileId', element: createElement(GeneratedFilePreview) }),
  ), '/app/generated-files/30')

  it('copies and downloads the file and leads back to the files of the project', async () => {
    const names = recordDownloads()
    const writeText = vi.spyOn(navigator.clipboard, 'writeText').mockResolvedValueOnce().mockRejectedValue(new Error('denied'))
    const get = vi.spyOn(api, 'get').mockImplementation(async (path) => (path.endsWith('/download') ? { data: new Blob(['kind']) } : response({ ...service, project_id: 7 })))
    await open()
    expect(page.find('h1').textContent).toBe('k8s/service.yaml')
    expect(page.find('.back-link').getAttribute('href')).toBe('/app/generated-files?project=7')
    await page.press('Copy')
    expect(writeText).toHaveBeenCalledWith('kind: Service')
    await page.press('Copied')
    expect(page.find('[role="alert"]').textContent).toContain('did not allow copying')
    await page.press('Download')
    expect(names).toEqual(['service.yaml'])
    expect(page.find('[role="alert"]')).toBeNull()
    get.mockRejectedValue(unreachable())
    await page.press('Download')
    expect(page.find('[role="alert"]').textContent).toBe('The file could not be downloaded. Try again in a moment.')
  })

  it('says when a file is empty, missing or out of reach', async () => {
    const get = vi.spyOn(api, 'get').mockRejectedValue(refused('NOT_FOUND', 404))
    await open()
    expect(page.find('h1').textContent).toBe('Generated file')
    expect(page.find('[role="alert"]').textContent).toBe('This does not exist any more, or it belongs to another account.')
    expect(page.find('.back-link').textContent).toBe('All projects')
    get.mockResolvedValue(response({ ...empty, project_id: null }))
    await page.press('Retry')
    expect(page.find('.file-text').textContent).toBe('This file is empty.')
  })
})
