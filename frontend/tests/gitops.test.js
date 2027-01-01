// @vitest-environment happy-dom
import { act, createElement } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import GitOps from '../src/pages/GitOps'
import { api } from '../src/services/api'
import { refused, response, setUpPage, switchTab, unreachable } from './page'

const repository = 'https://github.com/example/shop'
const head = 'b'.repeat(40)
const earlier = 'a'.repeat(40)
const shop = { id: 7, name: 'Shop', environment: 'dev', github_repo_url: repository }
const blog = { id: 8, name: 'Blog', environment: 'prod', github_repo_url: null }
const running = {
  registered: true, scope_type: 'isolated', app_name: 'shop-dev', sync_status: 'Synced', health_status: 'Healthy',
  repo_url: repository, target_revision: 'main', path: 'k8s', current_revision: head, last_synced_revision: head,
  destination_namespace: 'shop-dev', operation_phase: 'Succeeded', last_sync_time: '2026-12-04T12:00:00Z',
  rollback_enabled: true, resources: [{ kind: 'Deployment', name: 'shop-web' }],
}
const preview = {
  revision: earlier, head, path: 'k8s', branch: 'main', repository,
  changes: [{ path: 'k8s/deploy.yaml', change: 'modified' }, { path: 'k8s/old.yaml', change: 'added' }],
}

describe('GitOps', () => {
  const page = setUpPage()
  let answers, post
  beforeEach(() => {
    answers = {
      projects: () => [shop, blog],
      applications: () => ({ items: [] }),
      status: () => running,
      history: () => [],
      operations: () => [],
      'rollback-preview': () => preview,
    }
    vi.spyOn(api, 'get').mockImplementation(async (path) => response(answers[path.split('/').at(-1)](path)))
    post = vi.spyOn(api, 'post').mockResolvedValue(response({ status: 'pending' }))
    vi.stubGlobal('confirm', vi.fn(() => true))
  })
  const open = (project = 7) => page.show(createElement(GitOps), `/app/gitops?project=${project}`)
  const panel = (title) => page.all('section, .forge-card').find((node) => node.querySelector('h2, h3')?.textContent === title)
  const calls = (part) => api.get.mock.calls.filter(([path]) => path.endsWith(part)).length

  it('shows where a project comes from, where it goes and how it is doing', async () => {
    await open()
    expect(page.texts('.dashboard-metric-value')).toEqual(['Synced', 'Healthy', 'Succeeded', head.slice(0, 12)])
    const facts = panel('Source and destination')
    expect(facts.querySelector(`a[href="${repository}"]`).textContent).toBe('example/shop')
    expect(facts.querySelector(`a[href="${repository}/commit/${head}"]`)).not.toBeNull()
    expect(facts.textContent).toContain('Namespaceshop-dev')
    expect(page.text()).toContain('Argo CD has not deployed anything yet.')
    expect(page.text()).toContain('Nothing has been requested yet.')
  })

  it.each([8, 99])('asks only for the project in the address (%s)', async (requested) => {
    await open(requested)
    expect(api.get.mock.calls.filter(([path]) => path.endsWith('/status'))).toEqual(requested === 8 ? [['/projects/8/gitops/status']] : [])
    if (requested === 99) expect(page.text()).toContain('This project does not exist any more, or it belongs to another account.')
    await page.choose('select[aria-label="Project"]', '7')
    expect(page.address()).toBe('/app/gitops?project=7')
    expect(api.get).toHaveBeenCalledWith('/projects/7/gitops/status')
  })

  it('syncs, compares and looks again until Argo CD is done', async () => {
    vi.useFakeTimers()
    await open()
    await page.press('Sync now')
    expect(post).toHaveBeenLastCalledWith('/projects/7/gitops/sync', null, { params: undefined })
    expect(page.find('.notice').textContent).toBe('Sync requested. The result appears here as soon as Argo CD is done.')
    const before = calls('/status')
    answers.status = () => ({ ...running, operation_active: true, operation_phase: 'Running' })
    await act(async () => vi.advanceTimersByTimeAsync(5000))
    expect(calls('/status')).toBe(before + 1)
    expect(page.control('Sync now').getAttribute('aria-disabled')).toBe('true')
    answers.status = () => running
    await act(async () => vi.advanceTimersByTimeAsync(5000))
    expect(page.control('Sync now').hasAttribute('aria-disabled')).toBe(false)
    await page.press('Compare with Git')
    expect(post).toHaveBeenLastCalledWith('/projects/7/gitops/refresh', null, { params: undefined })
    const settled = calls('/status')
    for (let look = 0; look < 15; look += 1) await act(async () => vi.advanceTimersByTimeAsync(5000))
    expect(calls('/status')).toBe(settled + 12)
  })

  it('keeps an open form when a later look fails, and goes on looking', async () => {
    vi.useFakeTimers()
    await open()
    await page.press('Sync now')
    await page.press('Propose a change')
    await page.type('[name="image_tag"]', 'v2')
    answers.status = () => { throw refused('UPSTREAM_FAILURE', 502) }
    await act(async () => vi.advanceTimersByTimeAsync(5000))
    expect(page.texts('[role="alert"]')).toEqual(['OpsForge cannot reach the cluster right now. Try again in a moment.'])
    expect(page.find('[name="image_tag"]').value).toBe('v2')
    await page.press('Retry')
    expect(page.texts('[role="alert"]')).toHaveLength(1)
    expect(page.find('[name="image_tag"]').value).toBe('v2')
    answers.status = () => running
    await act(async () => vi.advanceTimersByTimeAsync(5000))
    expect(page.texts('[role="alert"]')).toEqual([])
    expect(page.find('[name="image_tag"]').value).toBe('v2')
  })

  it('keeps the list of requests when it cannot be read again', async () => {
    answers.operations = () => [{ id: 1, kind: 'retry', status: 'sync_requested', revision: head }]
    await open()
    answers.operations = () => { throw unreachable() }
    await page.press('Sync now')
    expect(panel('Your requests').textContent).toContain('Your earlier requests could not be loaded.')
    expect(panel('Your requests').querySelectorAll('tbody tr')).toHaveLength(1)
  })

  it('waits in a hidden tab and looks again when it is shown', async () => {
    vi.useFakeTimers()
    await open()
    await page.press('Sync now')
    const before = calls('/status')
    await switchTab(true)
    await act(async () => vi.advanceTimersByTimeAsync(60_000))
    expect(calls('/status')).toBe(before)
    await switchTab(false)
    expect(calls('/status')).toBe(before + 1)
  })

  it('says when the cluster does not answer', async () => {
    await open()
    post.mockRejectedValueOnce(refused('UPSTREAM_FAILURE', 502)).mockRejectedValueOnce(unreachable())
    await page.press('Sync now')
    expect(page.find('[role="alert"]').textContent).toContain('OpsForge cannot reach the cluster right now.')
    await page.press('Compare with Git')
    expect(page.find('[role="alert"]').textContent).toContain('The comparison could not be started. Try again in a moment.')
    await page.press('Dismiss')
    expect(page.find('[role="alert"]')).toBeNull()
  })

  it('retries a failed sync only after asking', async () => {
    answers.status = () => ({ ...running, operation_phase: 'Failed', failure_reason: 'One or more resources failed to synchronize' })
    await open()
    expect(page.text()).toContain('One or more resources failed to synchronize. The files in Git and the logs of the project show why.')
    vi.mocked(confirm).mockReturnValueOnce(false)
    await page.press('Retry sync')
    expect(post).not.toHaveBeenCalled()
    await page.press('Retry sync')
    expect(confirm.mock.calls[1][0]).toContain('the latest commit of the branch main')
    expect(post).toHaveBeenCalledWith('/projects/7/gitops/retry', null, { params: { confirmed: true } })
    expect(page.text()).toContain('Retry requested.')
  })

  it('registers a project only after asking', async () => {
    answers.projects = () => [{ ...shop, deployment_type: 'helm' }]
    answers.status = () => ({ registered: false, target_revision: 'main' })
    await open()
    expect(page.control('Sync now')).toBeUndefined()
    expect(panel('Not registered yet').textContent).toContain('the folder helm of example/shop from the branch main')
    vi.mocked(confirm).mockReturnValueOnce(false)
    await page.press('Register application')
    expect(post).not.toHaveBeenCalled()
    answers.status = () => running
    await page.press('Register application')
    expect(confirm.mock.calls[1][0]).toContain('Argo CD may deploy the folder helm of example/shop to the cluster right away.')
    expect(post).toHaveBeenCalledWith('/projects/7/gitops/application', null, { params: { path: 'helm' } })
    expect(page.control('Sync now')).toBeDefined()
  })

  it('explains a repository that Argo CD cannot use', async () => {
    answers.status = () => ({ registered: false, target_revision: 'main' })
    post.mockRejectedValueOnce(refused('CONFLICT', 409))
      .mockRejectedValueOnce(refused('GITHUB_DEPLOYMENT_BRANCH_MISSING', 409))
      .mockRejectedValueOnce(unreachable())
    await open()
    await page.press('Register application')
    expect(page.find('[role="alert"]').textContent).toContain('Argo CD cannot use example/shop. The repository has to be public, and its branch main needs the folder k8s')
    await page.press('Register application')
    expect(page.find('[role="alert"]').textContent).toBe('example/shop has no branch main, and OpsForge only deploys that one. Rename the default branch of the repository to main on GitHub, then register again.')
    await page.press('Register application')
    expect(page.find('[role="alert"]').textContent).toContain('The application could not be registered. Try again in a moment.')
  })

  it.each([
    [{ scope_type: 'legacy' }, 7, 'This project cannot be registered'],
    [{ provisioning_enabled: false }, 7, 'Registering is switched off'],
    [{}, 8, 'First push the files to GitHub'],
  ])('says what is missing before a project can be registered (%o)', async (state, project, title) => {
    answers.status = () => ({ registered: false, ...state })
    await open(project)
    expect(panel(title)).toBeDefined()
    expect(page.control('Register application')).toBeUndefined()
    expect(page.control('Push to GitHub')?.getAttribute('href')).toBe(project === 8 ? '/app/projects/8/github/push' : undefined)
  })

  it('shows an application of the shared namespace without offering changes', async () => {
    answers.status = () => ({ ...running, scope_type: 'legacy' })
    answers.history = () => [{ revision: earlier, status: 'synced', rollback_candidate: true }]
    await open()
    expect(page.text()).toContain('You can look at it here, but not change it.')
    expect(page.control('Sync now')).toBeUndefined()
    expect(page.control('Preview rollback')).toBeUndefined()
    expect(page.control('Propose a change').disabled).toBe(true)
  })

  describe('going back to an earlier version', () => {
    beforeEach(() => {
      answers.history = () => [{ revision: head, status: 'synced', deployed_at: '2026-12-04T12:00:00Z' }, { revision: earlier, status: 'synced', rollback_candidate: true }]
    })

    it('shows the files that change, then opens a pull request', async () => {
      await open()
      await page.press('Preview rollback')
      expect(api.get).toHaveBeenCalledWith('/projects/7/gitops/rollback-preview', { params: { revision: earlier } })
      expect(page.texts('[aria-label="Files that change"] li')).toEqual(['k8s/deploy.yamlChanged back', 'k8s/old.yamlAdded again'])
      expect(page.text()).toContain('This puts the folder k8s of example/shop back to how it was, on the branch main.')
      post.mockRejectedValueOnce(unreachable()).mockResolvedValueOnce(response({ pull_request_url: `${repository}/pull/32` }))
      await page.press('Create pull request')
      expect(page.find('dialog [role="alert"]').textContent).toBe('The pull request could not be created. Try again in a moment.')
      await page.press('Create pull request')
      expect(post).toHaveBeenLastCalledWith('/projects/7/gitops/rollback', {
        revision: earlier, expected_head: head, expected_path: 'k8s', expected_repo: repository, expected_branch: 'main', confirmed: true,
      })
      expect(page.find('dialog').open).toBe(false)
      expect(page.find('.notice').textContent).toBe('Rollback proposed. Review pull request #32 on GitHub. Nothing changes in the cluster before you merge it. After that, follow it on the Deployments page.')
    })

    it('leaves everything as it is when the version cannot be compared', async () => {
      answers['rollback-preview'] = () => { throw unreachable() }
      await open()
      await page.press('Preview rollback')
      expect(page.find('dialog [role="alert"]').textContent).toBe('The files of this version could not be compared. Try again in a moment.')
      expect(page.control('Create pull request')).toBeUndefined()
      answers['rollback-preview'] = () => { throw refused('CONFLICT', 409) }
      await page.press('Retry')
      expect(page.find('dialog [role="alert"]').textContent).toContain('This version cannot be restored from here.')
      answers['rollback-preview'] = () => preview
      await page.press('Retry')
      await page.press('Cancel')
      expect(page.find('dialog').open).toBe(false)
      expect(post).not.toHaveBeenCalled()
    })

    it('says so when the server does not allow it', async () => {
      answers.status = () => ({ ...running, rollback_enabled: false })
      await open()
      expect(page.text()).toContain('Rolling back is switched off on this server.')
      expect(page.control('Preview rollback')).toBeUndefined()
    })
  })

  it('lists earlier requests and the other applications', async () => {
    answers.operations = () => [
      { id: 1, kind: 'retry', status: 'sync_requested', revision: head, created_at: '2026-12-04T12:00:00Z' },
      { id: 2, kind: 'image proposal', status: 'pull_request_created', pull_request_url: `${repository}/pull/9` },
      { id: 3, kind: 'something_new', status: 'rejected', pull_request_url: 'https://evil.example/pull/1' },
    ]
    answers.applications = () => ({ items: [{ app_name: 'shop-dev', project_id: 7 }, { app_name: 'blog-prod', project_id: 8, sync_status: 'OutOfSync', health_status: 'Degraded', repo_url: `${repository}.git`, path: 'k8s' }] })
    await open()
    const rows = [...panel('Your requests').querySelectorAll('tbody tr')].map((row) => row.textContent)
    expect(rows[0]).toContain('Retry syncSync requested')
    expect(rows[1]).toContain('Change the imagePull request created')
    expect(rows[1]).toContain('#9')
    expect(rows[2]).toContain('Something newRejected')
    expect(page.find('a[href*="evil.example"]')).toBeNull()
    const others = panel('Your other applications').querySelectorAll('tbody tr')
    expect(others).toHaveLength(1)
    expect(others[0].textContent).toBe('blog-prodOut of syncDegradedexample/shop, folder k8s')
  })

  it('offers a retry for everything that cannot be loaded', async () => {
    answers.status = () => { throw refused('SERVICE_UNAVAILABLE', 503) }
    answers.operations = () => { throw unreachable() }
    await open()
    expect(page.texts('[role="alert"]')).toEqual(['OpsForge cannot reach the cluster right now. Try again in a moment.'])
    answers.status = () => running
    await page.press('Retry')
    expect(page.texts('[role="alert"]')).toEqual(['Your earlier requests could not be loaded.'])
    expect(page.text()).not.toContain('private diagnostic')
    answers.operations = () => []
    await page.press('Reload')
    expect(page.texts('[role="alert"]')).toEqual([])
  })

  it('leads an account without projects to its first one', async () => {
    answers.projects = () => []
    await open('')
    expect(page.find('select')).toBeNull()
    expect(page.control('New project').getAttribute('href')).toBe('/generate')
    expect(page.control('Reload')).toBeUndefined()
    answers.projects = () => { throw unreachable() }
    await open(1)
    expect(page.find('[role="alert"]').textContent).toBe('The projects could not be loaded. Check your connection, then try again.')
  })
})
