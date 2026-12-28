// @vitest-environment happy-dom
import { act, createElement } from 'react'
import { createRoot } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import ProjectMonitoring from '../src/pages/ProjectMonitoring'
import { api } from '../src/services/api'

let root, container
beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  container = document.createElement('div')
  document.body.append(container)
  root = createRoot(container)
})
afterEach(async () => {
  await act(async () => root.unmount())
  container.remove()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

it('shows each panel once, however often the page refreshes', async () => {
  const get = vi.spyOn(api, 'get').mockImplementation(async path => {
    if (path === '/projects') return { data: { data: [{ id: 7, name: 'Shop', environment: 'dev' }] } }
    return { data: { data: { mode: 'disabled' } } }
  })
  await act(async () => root.render(createElement(MemoryRouter, null, createElement(ProjectMonitoring))))
  for (let refresh = 0; refresh < 2; refresh += 1) {
    await act(async () => [...container.querySelectorAll('button')].find(node => node.textContent === 'Reload').click())
  }
  const titles = [...container.querySelectorAll('h2, h3')].map(node => node.textContent)
  expect(titles).toContain('External deployment monitoring')
  expect(titles).toHaveLength(new Set(titles).size)
  // A leftover copy would also keep asking the server.
  expect(get.mock.calls.filter(([path]) => path.endsWith('/external-connection'))).toHaveLength(1)
})
