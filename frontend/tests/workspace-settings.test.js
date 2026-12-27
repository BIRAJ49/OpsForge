// @vitest-environment happy-dom
import { act, createElement } from 'react'
import { createRoot } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import Settings from '../src/pages/Settings'
import { api } from '../src/services/api'

const envelope = data => ({ data: { data } })
const fixture = () => ({
  profile: { id: 3, name: 'Ada', email: 'ada@example.com', role: 'USER' },
  preferences: { workspace_name: 'My workspace', default_environment: 'dev', default_aws_region: 'us-east-1' },
  github_connected: true, github_oauth_available: true,
  services: { registry: 'GHCR', managed_kubernetes: true, opsmind_configured: false, generation_ai_enabled: true },
})

describe('workspace settings', () => {
  let root, container
  beforeEach(() => {
    vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
    const storage = new Map()
    vi.stubGlobal('localStorage', { getItem: key => storage.get(key), setItem: (key, value) => storage.set(key, value), clear: () => storage.clear() })
    container = document.createElement('div')
    document.body.append(container)
    root = createRoot(container)
  })
  afterEach(async () => {
    await act(async () => root.unmount())
    container.remove()
    localStorage.clear()
    vi.restoreAllMocks()
    vi.unstubAllGlobals()
  })
  async function render(onProfileUpdated = vi.fn()) {
    await act(async () => root.render(createElement(MemoryRouter, null, createElement(Settings, { onProfileUpdated }))))
  }
  async function input(element, value) {
    await act(async () => {
      if (element instanceof HTMLInputElement) {
        Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(element, value)
        element.dispatchEvent(new Event('input', { bubbles: true }))
      } else {
        element.value = value
        element.dispatchEvent(new Event('change', { bubbles: true }))
      }
    })
  }
  async function click(label) {
    const button = [...container.querySelectorAll('button')].find(item => item.textContent === label)
    expect(button).toBeTruthy()
    await act(async () => button.click())
  }
  async function submit() {
    await act(async () => container.querySelector('form').dispatchEvent(new Event('submit', { bubbles: true, cancelable: true })))
  }

  it('saves real profile and preferences, then disconnects the personal GitHub account', async () => {
    const data = fixture()
    vi.spyOn(api, 'get').mockResolvedValue(envelope(data))
    const put = vi.spyOn(api, 'put').mockImplementation(async (_, payload) => envelope({ ...data, profile: { ...data.profile, name: payload.name }, preferences: payload.preferences }))
    const remove = vi.spyOn(api, 'delete').mockResolvedValue(envelope({}))
    const updated = vi.fn()
    const confirm = vi.fn().mockReturnValueOnce(false).mockReturnValueOnce(true)
    vi.stubGlobal('confirm', confirm)
    await render(updated)
    const [name, email, workspace] = container.querySelectorAll('input')
    expect(email.readOnly).toBe(true)
    await input(name, 'Updated')
    await input(workspace, 'Production')
    const [environment, region] = container.querySelectorAll('select')
    await input(environment, 'prod')
    await input(region, 'eu-north-1')
    await submit()
    expect(put).toHaveBeenCalledWith('/users/me/settings', {
      name: 'Updated',
      preferences: { workspace_name: 'Production', default_environment: 'prod', default_aws_region: 'eu-north-1' },
    })
    expect(container.textContent).toContain('Settings saved.')
    expect(updated).toHaveBeenCalledWith(expect.objectContaining({ name: 'Updated' }))
    await click('Disconnect GitHub')
    expect(remove).not.toHaveBeenCalled()
    await click('Disconnect GitHub')
    expect(remove).toHaveBeenCalledWith('/integrations/github/user')
    expect(container.textContent).toContain('GitHub connection removed.')
  })

  it('handles load, save, and integration failures without inventing settings', async () => {
    const get = vi.spyOn(api, 'get').mockRejectedValueOnce(new Error('private diagnostic')).mockResolvedValue(envelope(fixture()))
    vi.spyOn(api, 'put').mockRejectedValue(new Error('private diagnostic'))
    vi.spyOn(api, 'post').mockRejectedValue(new Error('private diagnostic'))
    vi.spyOn(api, 'delete').mockRejectedValue(new Error('private diagnostic'))
    vi.stubGlobal('confirm', vi.fn().mockReturnValue(true))
    await render()
    expect(container.querySelector('form')).toBeNull()
    expect(container.textContent).toContain('Could not load settings.')
    await click('Retry')
    expect(get).toHaveBeenCalledTimes(2)
    await submit()
    expect(container.textContent).toContain('Could not save settings.')
    await click('Reconnect GitHub')
    expect(container.textContent).toContain('Could not start GitHub connection.')
    await click('Disconnect GitHub')
    expect(container.textContent).toContain('Could not disconnect GitHub.')
    expect(container.textContent).not.toContain('private diagnostic')
  })

  it('clearly identifies unavailable integrations', async () => {
    const data = fixture()
    data.github_oauth_available = false
    data.github_connected = false
    data.services.managed_kubernetes = false
    data.services.opsmind_configured = true
    data.services.generation_ai_enabled = false
    vi.spyOn(api, 'get').mockResolvedValue(envelope(data))
    await render()
    expect(container.textContent).toContain('OAuth is not configured')
    expect(container.textContent).toContain('Managed cluster integration unavailable.')
    expect(container.textContent).toContain('OpsMind model configured')
    expect(container.textContent).toContain('Generation AI: disabled')
    expect([...container.querySelectorAll('button')].find(item => item.textContent === 'Connect GitHub').disabled).toBe(true)
  })
})
