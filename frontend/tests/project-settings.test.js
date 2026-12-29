// @vitest-environment happy-dom

import { act, createElement } from 'react'
import { createRoot } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import Projects from '../src/pages/Projects'
import { api } from '../src/services/api'

const response = data => ({ data: { data } })
const shop = { id: 7, name: 'shop', description: null, stack: 'FastAPI', environment: 'dev', deployment_type: 'gitops', monitoring_enabled: true, security_scan_enabled: false, updated_at: '2026-12-04T12:00:00Z' }
const blog = { ...shop, id: 8, name: 'blog' }

describe('project settings', () => {
  let container, root, patch
  beforeEach(async () => {
    vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
    container = document.createElement('div')
    document.body.append(container)
    root = createRoot(container)
    vi.spyOn(api, 'get').mockResolvedValue(response([shop, blog]))
    patch = vi.spyOn(api, 'patch')
    await act(async () => root.render(createElement(MemoryRouter, null, createElement(Projects, { user: { id: 1 } }))))
    await act(async () => container.querySelector('[aria-label="Settings of shop"]').click())
  })
  afterEach(async () => {
    await act(async () => root.unmount())
    container.remove()
    vi.restoreAllMocks()
    vi.unstubAllGlobals()
  })
  const field = name => container.querySelector(`dialog [name="${name}"]`)
  const submit = () => act(async () => container.querySelector('dialog form').dispatchEvent(new Event('submit', { bubbles: true, cancelable: true })))

  it('starts from the saved values and explains the fixed ones', () => {
    expect(field('description').value).toBe('')
    expect(field('deployment_type').value).toBe('gitops')
    expect([field('monitoring_enabled').checked, field('security_scan_enabled').checked]).toEqual([true, false])
    expect(field('name')).toBeNull()
    expect(field('environment')).toBeNull()
    expect(container.querySelector('dialog').textContent).toContain('The name and environment are fixed')
  })

  it('saves the settings and updates only that project', async () => {
    patch.mockResolvedValue(response({ ...shop, description: 'Web shop', deployment_type: 'helm', monitoring_enabled: false, security_scan_enabled: true }))
    field('description').value = '  Web shop '
    field('deployment_type').value = 'helm'
    field('monitoring_enabled').checked = false
    field('security_scan_enabled').checked = true
    await submit()
    expect(patch).toHaveBeenCalledWith('/projects/7', { description: 'Web shop', deployment_type: 'helm', monitoring_enabled: false, security_scan_enabled: true })
    expect(container.querySelector('dialog').open).toBe(false)
    expect(container.textContent).toContain('Settings of shop saved.')
    const cards = [...container.querySelectorAll('[aria-label="Projects"] > li')].map(node => node.textContent)
    expect(cards[0]).toContain('DeploymentHelm')
    expect(cards[1]).toContain('DeploymentGitOps')
    await act(async () => container.querySelector('[aria-label="Settings of shop"]').click())
    expect(field('description').value).toBe('Web shop')
  })

  it('keeps the form open when saving fails', async () => {
    patch.mockRejectedValue(new Error('private diagnostic'))
    await submit()
    expect(patch).toHaveBeenCalledWith('/projects/7', expect.objectContaining({ description: null }))
    expect(container.querySelector('dialog [role="alert"]').textContent).toBe('The settings could not be saved. Try again in a moment.')
    expect(container.textContent).not.toContain('private diagnostic')
    await act(async () => container.querySelector('[aria-label="Close dialog"]').click())
    expect(container.querySelector('dialog form')).toBeNull()
  })
})
