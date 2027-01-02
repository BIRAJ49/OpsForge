// @vitest-environment happy-dom
import { createElement } from 'react'
import { Route, Routes } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { GitHubPushLink } from '../src/components/GitHubPushLink'
import GitHubPush from '../src/pages/GitHubPush'
import { api } from '../src/services/api'
import { refused, response, setUpPage, unreachable } from './page'

const endpoint = '/projects/7/github/push-generated-files'
const repository = 'https://github.com/example/shop'
const target = { project_name: 'Shop', environment: 'staging', file_count: 2, github_repo_url: repository, branch_name: 'main' }

describe('pushing the generated files to GitHub', () => {
  const page = setUpPage()
  let project, github, branches, post
  beforeEach(() => {
    project = () => response(target)
    github = () => response({ status: 'configured' })
    branches = () => response({ repo_url: repository, branches: ['main', 'release/next'], next_page: null })
    vi.spyOn(api, 'get').mockImplementation(async (path, options) => {
      if (path === '/integrations/github/status') return github()
      return path.endsWith('/branches') ? branches(options.params) : project()
    })
    post = vi.spyOn(api, 'post').mockResolvedValue(response({ files_pushed: 2, repo_url: repository, branch: 'release/next' }))
  })
  const open = () => page.show(createElement(Routes, null,
    createElement(Route, { path: '/app/projects/:projectId/github/push', element: createElement(GitHubPush) }),
    createElement(Route, { path: '*', element: createElement(GitHubPushLink, { projectId: 7 }) }),
  ), '/app/generated-files?project=7')

  it('opens from a link, waits for a branch and leads back', async () => {
    await open()
    await page.press('Push to GitHub')
    expect(page.address()).toBe('/app/projects/7/github/push')
    expect(page.control('Back').getAttribute('href')).toBe('/app/generated-files?project=7')
    expect(page.text()).toContain('Commit the generated files of Shop to a branch you choose.')
    expect(page.find('dl').textContent).toBe('Repositoryexample/shopEnvironmentStagingGenerated files2')
    expect(page.texts('option')).toEqual(['Choose a branch', 'main (project branch)', 'release/next', 'Create a new branch…'])
    expect(page.control('Push files').disabled).toBe(true)
    await page.submit()
    expect(post).not.toHaveBeenCalled()
  })

  it('pushes to the chosen branch and links to what happens next', async () => {
    await open()
    await page.press('Push to GitHub')
    await page.choose('[name="target_branch"]', 'branch:release/next')
    await page.submit()
    expect(post.mock.calls).toEqual([[endpoint, { github_repo_url: repository, branch_name: 'release/next' }]])
    expect(page.find('.notice').textContent).toBe('Pushed 2 files to example/shop on release/next.')
    expect(page.find(`a[href="${repository}/tree/release/next"]`)).not.toBeNull()
    expect(page.find(`a[href="${repository}/actions"]`)).not.toBeNull()
    expect(page.control('Continue in GitOps').getAttribute('href')).toBe('/app/gitops?project=7')
    await page.press('Push to another branch')
    expect(page.find('[name="target_branch"]').value).toBe('branch:release/next')
  })

  it('does not lead to GitOps when deploying is switched off', async () => {
    project = () => response({ ...target, can_deploy: false })
    await open()
    await page.press('Push to GitHub')
    await page.choose('[name="target_branch"]', 'branch:release/next')
    await page.submit()
    expect(page.text()).toContain('Push to another branch')
    expect(page.text()).not.toContain('Continue in GitOps')
  })

  it.each([
    [{ files_pushed: 1 }, 'Pushed 1 file to example/shop on main.'],
    [{ files_pushed: 0, changed: false }, 'No changes: example/shop on main already has these files, so nothing was committed.'],
  ])('says what reached the repository (%o)', async (result, text) => {
    post.mockResolvedValue(response({ repo_url: repository, branch: 'main', ...result }))
    await open()
    await page.press('Push to GitHub')
    await page.choose('[name="target_branch"]', 'branch:main')
    await page.submit()
    expect(page.find('.notice').textContent).toBe(text)
  })

  const pushTo = async (branch) => {
    await open()
    await page.press('Push to GitHub')
    await page.choose('[name="target_branch"]', `branch:${branch}`)
    await page.submit()
  }

  it('leads to a pull request when the files are not where the app is published from', async () => {
    post.mockResolvedValue(response({ files_pushed: 2, repo_url: repository, branch: 'release/next #2', default_branch: 'main' }))
    await pushTo('release/next')
    expect(page.text()).toContain('The app is only published from main, so these files do nothing there yet.')
    expect(page.control('Open a pull request on GitHub').getAttribute('href')).toBe(`${repository}/compare/main...release/next%20%232?expand=1`)
  })

  it('needs no pull request on the branch that the app is published from', async () => {
    post.mockResolvedValue(response({ files_pushed: 2, repo_url: repository, branch: 'main', default_branch: 'main' }))
    await pushTo('main')
    expect(page.control('Open a pull request on GitHub')).toBeUndefined()
  })

  it('asks before it replaces files of the branch', async () => {
    post.mockRejectedValueOnce(refused('GITHUB_FILES_EXIST', 409, '', { files: ['Dockerfile', 'README.md'] }))
    await pushTo('main')
    expect(page.find('.notice').textContent).toBe('Nothing was pushed yet. The branch main has another version of these 2 files:')
    expect(page.texts('form li')).toEqual(['Dockerfile', 'README.md'])
    expect(page.control('Push files')).toBeUndefined()
    await page.press('Replace and push')
    expect(post).toHaveBeenLastCalledWith(endpoint, { github_repo_url: repository, branch_name: 'main', replace_files: ['Dockerfile', 'README.md'] })
    expect(page.text()).toContain('Pushed 2 files')
    await page.press('Push to another branch')
    expect(page.control('Push files')).toBeDefined()
  })

  it('offers a new branch in place of replacing a file', async () => {
    post.mockRejectedValueOnce(refused('GITHUB_FILES_EXIST', 409, '', { files: ['README.md'] }))
    await pushTo('release/next')
    expect(page.text()).toContain('The branch release/next has another version of this file:')
    await page.press('Push to a new branch')
    expect(page.find('[name="base_branch"]').value).toBe('release/next')
    expect(page.texts('form li')).toEqual([])
    await page.type('[name="new_branch_name"]', 'opsforge/files')
    await page.press('Create branch and push')
    expect(post).toHaveBeenLastCalledWith(endpoint, { github_repo_url: repository, branch_name: 'release/next', new_branch_name: 'opsforge/files' })
  })

  it('says when GitHub allows no more requests', async () => {
    post.mockRejectedValue(refused('GITHUB_BUSY', 429))
    await pushTo('main')
    expect(page.find('[role="alert"]').textContent).toContain('GitHub allows no more requests for now. Try again in an hour.')
  })

  it('says when the account may not change the repository', async () => {
    post.mockRejectedValue(refused('GITHUB_WRITE_ACCESS_MISSING', 409))
    await open()
    await page.press('Push to GitHub')
    await page.choose('[name="target_branch"]', 'branch:main')
    await page.submit()
    expect(page.find('[role="alert"]').textContent).toContain('Your GitHub account can read this repository but not change it. Ask its owner for write access.')
  })

  it('creates a branch from a later page of branches and keeps the name after a refusal', async () => {
    branches = ({ page: number }) => response(number === 1
      ? { repo_url: repository, branches: ['main'], next_page: 2 }
      : { repo_url: repository, branches: ['main', 'release/base'], next_page: null })
    post.mockRejectedValueOnce(refused('GITHUB_BRANCH_EXISTS', 409))
    await open()
    await page.press('Push to GitHub')
    await page.press('Load more branches')
    expect(page.control('Load more branches')).toBeUndefined()
    await page.choose('[name="target_branch"]', 'new')
    await page.type('[name="new_branch_name"]', ' opsforge/config ')
    await page.submit()
    expect(post).not.toHaveBeenCalled()
    await page.choose('[name="base_branch"]', 'release/base')
    await page.press('Create branch and push')
    expect(page.find('[role="alert"]').textContent).toContain('That branch already exists.')
    expect(page.find('[name="new_branch_name"]').value).toBe(' opsforge/config ')
    await page.type('[name="new_branch_name"]', 'opsforge/config-2')
    await page.submit()
    expect(post).toHaveBeenLastCalledWith(endpoint, { github_repo_url: repository, branch_name: 'release/base', new_branch_name: 'opsforge/config-2' })
  })

  it('asks for the repository when the project has none', async () => {
    project = () => response({ ...target, github_repo_url: null, branch_name: null })
    branches = () => { throw refused('GITHUB_REPO_INVALID') }
    await open()
    await page.press('Push to GitHub')
    await page.type('[name="github_repo_url"]', 'https://example.com/wrong')
    await page.submit()
    expect(page.find('[role="alert"]').textContent).toBe('Enter a URL like https://github.com/owner/repo.')
    branches = ({ github_repo_url: asked }) => response({ repo_url: asked, branches: ['trunk'], next_page: null })
    await page.type('[name="github_repo_url"]', repository)
    expect(page.find('[role="alert"]')).toBeNull()
    await page.submit()
    expect(page.text()).toContain('Branches of example/shop')
    await page.choose('[name="target_branch"]', 'branch:trunk')
    await page.submit('form:last-of-type')
    expect(post.mock.calls).toEqual([[endpoint, { github_repo_url: repository, branch_name: 'trunk' }]])
  })

  it('asks for the GitHub connection before anything else', async () => {
    github = () => response({ status: 'not_configured' })
    await open()
    await page.press('Push to GitHub')
    expect(page.text()).toContain('Connect your GitHub account first. OpsForge needs it to list the branches and to commit the files.')
    expect(page.find('form')).toBeNull()
    expect(api.get.mock.calls.map(([path]) => path)).toEqual(['/projects/7/github/push-target', '/integrations/github/status'])
    await page.press('Connect GitHub')
    expect(page.address()).toBe('/app/connect-github')
  })

  it('leads to the GitHub connection when that has ended, and tries again after it', async () => {
    github = () => { throw unreachable() }
    branches = () => { throw refused('GITHUB_CONNECTION_REQUIRED', 409) }
    await open()
    await page.press('Push to GitHub')
    expect(page.find('[role="alert"] a').getAttribute('href')).toBe('/app/connect-github')
    branches = () => { throw unreachable() }
    await page.press('Retry loading branches')
    expect(page.find('[role="alert"]').textContent).toBe('The branches could not be loaded. Try again in a moment.')
    branches = () => response({ repo_url: repository, branches: ['main'], next_page: null })
    await page.press('Retry loading branches')
    post.mockRejectedValue(unreachable())
    await page.choose('[name="target_branch"]', 'branch:main')
    await page.submit()
    expect(page.find('[role="alert"]').textContent).toBe('The files could not be pushed. Try again in a moment.')
    expect(page.text()).not.toContain('private diagnostic')
  })

  it('explains an empty repository, a project without files and a project that is gone', async () => {
    branches = () => response({ repo_url: repository, branches: [], next_page: null })
    await open()
    await page.press('Push to GitHub')
    expect(page.text()).toContain('This repository is empty. Make a first commit on GitHub')
    expect(page.control('Push files')).toBeUndefined()
    project = () => response({ ...target, file_count: 0 })
    await page.press('Back')
    await page.press('Push to GitHub')
    expect(page.text()).toContain('There is nothing to push yet.')
    project = () => { throw refused('NOT_FOUND', 404) }
    await page.press('Back')
    await page.press('Push to GitHub')
    expect(page.find('[role="alert"]').textContent).toBe('This does not exist any more, or it belongs to another account.')
    project = () => response(target)
    await page.press('Retry')
    expect(page.find('dl')).not.toBeNull()
  })
})
