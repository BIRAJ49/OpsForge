// @vitest-environment happy-dom

import { act, createElement } from 'react'
import { createRoot } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import ChatbotPage from '../src/features/chatbot/ChatbotPage'
import { chatbotApi } from '../src/features/chatbot/chatbotApi'
import { api } from '../src/services/api'

describe('independent OpsMind', () => {
  let container
  let root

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

  async function render(path = '/app/opsmind') {
    await act(async () => root.render(createElement(MemoryRouter, { initialEntries: [path] },
      createElement(ChatbotPage))))
  }

  it('clearly shows a disabled chatbot without reading project data', async () => {
    vi.spyOn(chatbotApi, 'capabilities').mockResolvedValue({ enabled: false })
    const get = vi.spyOn(api, 'get')
    await render()
    expect(container.textContent).toContain('OpsMind is disabled')
    expect(get).not.toHaveBeenCalled()
    expect(container.querySelector('textarea')).toBeNull()
  })

  it('preselects a generated file and sends only scoped IDs and a question', async () => {
    vi.spyOn(chatbotApi, 'capabilities').mockResolvedValue({ enabled: true, model_configured: true })
    vi.spyOn(chatbotApi, 'list').mockResolvedValue([])
    vi.spyOn(api, 'get').mockImplementation(async path => ({
      data: { data: path === '/projects'
        ? [{ id: 12, name: 'Sample', environment: 'dev' }]
        : [{ id: 33, project_id: 12, file_path: 'Dockerfile' }] },
    }))
    const create = vi.spyOn(chatbotApi, 'create').mockResolvedValue({
      id: 'conversation-1', title: 'File #33', project_id: 12, file_id: 33, environment: 'dev',
    })
    const send = vi.spyOn(chatbotApi, 'send').mockResolvedValue({
      id: 'turn-1', question: 'Explain this configuration.', status: 'completed',
      response: { answer: 'Example explanation.', evidence: [
        { id: 'file', status: 'ok', path: 'Dockerfile' },
      ], validation_status: 'not_run' },
    })
    await render('/app/opsmind?project=12&file=33')
    expect(container.querySelectorAll('select')[0].value).toBe('12')
    expect(container.querySelectorAll('select')[1].value).toBe('33')
    const prompt = Array.from(container.querySelectorAll('button')).find(
      button => button.textContent === 'Explain this configuration.')
    await act(async () => prompt.click())
    await act(async () => container.querySelector('form').dispatchEvent(
      new Event('submit', { bubbles: true, cancelable: true })))
    expect(create).toHaveBeenCalledWith({ project_id: 12, file_id: 33, title: 'File #33' })
    expect(send).toHaveBeenCalledWith('conversation-1', expect.objectContaining({
      message: 'Explain this configuration.', client_message_id: expect.any(String),
    }))
    expect(container.textContent).toContain('Example explanation.')
    expect(container.textContent).toContain('not validated')
    expect(container.querySelectorAll('select')[0].disabled).toBe(true)
  })
})
