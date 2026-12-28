// @vitest-environment happy-dom

import { act, createElement } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import HealingRequestForm from '../src/pages/HealingRequestForm'
import { api } from '../src/services/api'

const response = data => ({data: {data}})
const revision = 'a'.repeat(40)
const prior = 'b'.repeat(40)

describe('healing request form', () => {
  let container, root, get, post, onCreated
  beforeEach(async () => {
    vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
    vi.stubGlobal('confirm', vi.fn(() => true))
    container = document.createElement('div')
    document.body.append(container)
    root = createRoot(container)
    get = vi.spyOn(api, 'get').mockImplementation(async path => {
      if (path === '/projects') return response([{id: 7, name: 'Web'}])
      if (path.includes('rollback-preview')) return response({revision: prior, head: revision, path: 'k8s', repository: 'https://github.com/example/web', branch: 'main', changes: [{path: 'k8s/deploy.yaml', change: 'modified'}]})
      return response({registered: true, current_revision: revision})
    })
    post = vi.spyOn(api, 'post').mockResolvedValue(response({id: 12}))
    onCreated = vi.fn()
    await act(async () => root.render(createElement(HealingRequestForm, { onCreated })))
  })
  afterEach(async () => {
    await act(async () => root.unmount())
    container.remove()
    vi.restoreAllMocks()
    vi.unstubAllGlobals()
  })
  async function selectKind(kind) {
    await act(async () => {
      const select = container.querySelectorAll('select')[1]
      select.value = kind
      select.dispatchEvent(new Event('change', {bubbles: true}))
    })
  }
  async function input(index, value) {
    await act(async () => {
      const field = container.querySelectorAll('input')[index]
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(field, value)
      field.dispatchEvent(new Event('input', {bubbles: true}))
    })
  }
  async function submit() {
    await act(async () => container.querySelector('form').dispatchEvent(new Event('submit', {bubbles: true, cancelable: true})))
  }
  it('requests restart of one named pod in a selected project', async () => {
    await input(0, 'web-pod')
    await submit()
    expect(post).toHaveBeenCalledWith('/healing/actions', {project_id: 7, action_type: 'restart deployment', parameters: {pod_name: 'web-pod'}})
    expect(onCreated).toHaveBeenCalledOnce()
  })
  it('pins scale to the reviewed Git revision and honors cancellation', async () => {
    await selectKind('scale deployment')
    await input(0, 'web')
    await input(1, 'deploy.yaml')
    await input(2, '4')
    vi.mocked(confirm).mockReturnValueOnce(false)
    await submit()
    expect(post).not.toHaveBeenCalled()
    await submit()
    expect(get).toHaveBeenCalledWith('/projects/7/gitops/status')
    expect(post).toHaveBeenCalledWith('/healing/actions', {project_id: 7, action_type: 'scale deployment', parameters: {workload: 'web', manifest_path: 'deploy.yaml', replicas: 4, expected_head: revision}})
  })
  it('uses an explicit rollback preview and pinned repository data', async () => {
    await selectKind('rollback deployment')
    await input(0, prior)
    await submit()
    expect(get).toHaveBeenCalledWith('/projects/7/gitops/rollback-preview', {params: {revision: prior}})
    expect(post).toHaveBeenCalledWith('/healing/actions', {project_id: 7, action_type: 'rollback deployment', parameters: {revision: prior, expected_head: revision, expected_path: 'k8s', expected_repo: 'https://github.com/example/web', expected_branch: 'main'}})
  })
  it('does not request an action if upstream state cannot be verified', async () => {
    await selectKind('scale deployment')
    get.mockRejectedValueOnce(new Error('private diagnostic'))
    await submit()
    expect(post).not.toHaveBeenCalled()
    expect(container.textContent).toContain('Could not request remediation')
    expect(container.textContent).not.toContain('private diagnostic')
  })
})
