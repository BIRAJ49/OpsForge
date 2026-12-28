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
        { id: 'knowledge-probe', source_type: 'knowledge', name: 'Probe guidance', status: 'ok', source_uri: 'repo://opsforge/docs/probe.md', source_revision: '1', index_version: 'knowledge-v1', license_spdx: 'LicenseRef-Operator-Owned' },
      ], repair_suggestions: [{ title: 'Review probe', guidance: 'Compare port and health path.', evidence_ids: ['knowledge-probe'] }], validation_status: 'not_run' },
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
    expect(container.textContent).toContain('Proposed repairs · not executed or validated')
    expect(container.textContent).toContain('Review probe')
    expect(container.textContent).toContain('repo://opsforge/docs/probe.md')
    expect(container.textContent).toContain('knowledge-v1')
    expect(container.textContent).toContain('LicenseRef-Operator-Owned')
    expect(container.textContent).toContain('Approved reference guidance')
    expect(container.textContent).toContain('not validated')
    expect(container.querySelectorAll('select')[0].disabled).toBe(true)
  })

  function mockEnabled(saved = []) {
    vi.spyOn(chatbotApi, 'capabilities').mockResolvedValue({ enabled: true, model_configured: false })
    vi.spyOn(chatbotApi, 'list').mockResolvedValue(saved)
    vi.spyOn(api, 'get').mockImplementation(async path => ({
      data: { data: path === '/projects'
        ? [{ id: 12, name: 'Sample', environment: 'dev' }]
        : [{ id: 33, project_id: 12, file_path: 'Dockerfile' }] },
    }))
  }

  function buttonWithText(text) {
    return [...container.querySelectorAll('button')].find(button => button.textContent.includes(text))
  }

  async function click(button) {
    await act(async () => button.click())
  }

  async function submit() {
    await act(async () => container.querySelector('form').dispatchEvent(
      new Event('submit', { bubbles: true, cancelable: true })))
  }

  async function change(select, value) {
    await act(async () => {
      select.value = value
      select.dispatchEvent(new Event('change', { bubbles: true }))
    })
  }

  it('opens saved history, distinguishes incomplete and degraded responses, and confirms deletion', async () => {
    const project = { id: 'saved-project', title: 'Saved project', project_id: 12, file_id: 33 }
    const general = { id: 'saved-general', title: 'Saved general', project_id: null, file_id: null }
    mockEnabled([project, general])
    const history = vi.spyOn(chatbotApi, 'messages').mockResolvedValue([
      { id: 'degraded', question: 'What happened?', status: 'degraded', response: {
        answer: 'Missing runtime context.', missing_evidence: ['Runtime'],
        evidence: [{ id: 'file', name: 'Artifact', status: 'sensitive_file', observed_at: '2026-01-01T00:00:00Z' }],
      } },
      { id: 'running', question: 'Pending question', status: 'running' },
      { id: 'interrupted', question: 'Interrupted question', status: 'interrupted' },
    ])
    const remove = vi.spyOn(chatbotApi, 'remove').mockResolvedValue({})
    const confirm = vi.fn().mockReturnValueOnce(false).mockReturnValueOnce(true)
    vi.stubGlobal('confirm', confirm)
    await render()
    expect(container.textContent).toContain('inference is not configured')
    await click(buttonWithText('Saved project'))
    expect(history).toHaveBeenCalledWith('saved-project')
    expect(container.textContent).toContain('Limited response')
    expect(container.textContent).toContain('Missing evidence: Runtime')
    expect(container.textContent).toContain('sensitive file')
    expect(container.querySelector('time').dateTime).toBe('2026-01-01T00:00:00Z')
    expect(container.textContent).toContain('Answer pending')
    expect(container.textContent).toContain('This turn was interrupted')
    const deleteFirst = () => container.querySelector('[aria-label="Delete conversation"]')
    await click(deleteFirst())
    expect(remove).not.toHaveBeenCalled()
    await click(deleteFirst())
    expect(confirm).toHaveBeenCalledTimes(2)
    expect(remove).toHaveBeenCalledWith('saved-project')
    expect(container.textContent).not.toContain('Saved project')
    expect(container.querySelectorAll('select')[0].disabled).toBe(false)
    await click(buttonWithText('Saved general'))
    await click(buttonWithText('New conversation'))
    expect(container.querySelectorAll('select')[0].value).toBe('')
    expect(container.textContent).toContain('What are you working on?')
  })

  it('preserves the same message key when retrying a failed request and refreshes running turns', async () => {
    mockEnabled()
    const create = vi.spyOn(chatbotApi, 'create').mockResolvedValue({ id: 'retry', title: 'Project #12', project_id: 12 })
    const send = vi.spyOn(chatbotApi, 'send')
      .mockRejectedValueOnce(new Error('Network unavailable'))
      .mockResolvedValueOnce({ id: 'turn', question: 'What should I check before deploying?', status: 'running' })
    await render()
    await change(container.querySelectorAll('select')[0], '12')
    await change(container.querySelectorAll('select')[1], '33')
    expect(container.textContent).toContain('Dockerfile')
    await change(container.querySelectorAll('select')[1], '')
    await click(buttonWithText('What should I check before deploying?'))
    await submit()
    expect(container.textContent).toContain('Could not send the message')
    await submit()
    expect(create).toHaveBeenCalledTimes(1)
    expect(create).toHaveBeenCalledWith({ project_id: 12, file_id: null, title: 'Project #12' })
    expect(send).toHaveBeenCalledTimes(2)
    expect(send.mock.calls[0][1].client_message_id).toBe(send.mock.calls[1][1].client_message_id)
    expect(container.textContent).toContain('This turn is still running')
    expect(container.querySelector('textarea').value).toBe('')
  })

  it('reports loading, history and deletion failures without losing the saved conversation', async () => {
    mockEnabled([{ id: 'failed', title: 'Saved conversation' }])
    vi.spyOn(chatbotApi, 'messages').mockRejectedValue(new Error('History failed'))
    vi.spyOn(chatbotApi, 'remove').mockRejectedValue(new Error('Delete failed'))
    vi.stubGlobal('confirm', vi.fn().mockReturnValue(true))
    api.get.mockImplementation(async path => {
      if (path === '/projects') return { data: { data: [{ id: 12, name: 'Sample', environment: 'dev' }] } }
      throw new Error('File list failed')
    })
    await render()
    await change(container.querySelectorAll('select')[0], '12')
    expect(container.textContent).toContain('Could not load project files')
    await click(buttonWithText('Saved conversation'))
    expect(container.textContent).toContain('Could not load the conversation')
    await click(container.querySelector('[aria-label="Delete conversation"]'))
    expect(container.textContent).toContain('Could not delete the conversation')
    expect(container.textContent).toContain('Saved conversation')
  })

  it('reports an unavailable capabilities endpoint and fails closed', async () => {
    vi.spyOn(chatbotApi, 'capabilities').mockRejectedValue(new Error('Unavailable'))
    const get = vi.spyOn(api, 'get')
    await render()
    expect(container.textContent).toContain('Could not open OpsMind')
    expect(container.querySelector('textarea')).toBeNull()
    expect(get).not.toHaveBeenCalled()
  })

  it('uses the canonical OpsMind endpoints and the bounded message timeout', async () => {
    const data = { ok: true }
    const response = { data: { data } }
    const get = vi.spyOn(api, 'get').mockResolvedValue(response)
    const post = vi.spyOn(api, 'post').mockResolvedValue(response)
    const remove = vi.spyOn(api, 'delete').mockResolvedValue(response)
    expect(await chatbotApi.capabilities()).toEqual(data)
    expect(await chatbotApi.list()).toEqual(data)
    expect(await chatbotApi.messages('abc')).toEqual(data)
    expect(await chatbotApi.create({ project_id: 12 })).toEqual(data)
    expect(await chatbotApi.send('abc', { message: 'Explain this' })).toEqual(data)
    expect(await chatbotApi.remove('abc')).toEqual(data)
    expect(get.mock.calls).toEqual([
      ['/opsmind/capabilities'], ['/opsmind/conversations'], ['/opsmind/conversations/abc/messages'],
    ])
    expect(post.mock.calls).toEqual([
      ['/opsmind/conversations', { project_id: 12 }],
      ['/opsmind/conversations/abc/messages', { message: 'Explain this' }, { timeout: 120000 }],
    ])
    expect(remove).toHaveBeenCalledWith('/opsmind/conversations/abc')
  })

  it('opens monitoring context without guessing a project and sends scoped lookback', async () => {
    vi.spyOn(chatbotApi, 'capabilities').mockResolvedValue({ enabled: true, model_configured: true, live_telemetry: true })
    vi.spyOn(chatbotApi, 'list').mockResolvedValue([])
    vi.spyOn(api, 'get').mockImplementation(async path => ({
      data: { data: path === '/projects' ? [{ id: 42, name: 'Monitored app', environment: 'staging' }] : [] },
    }))
    vi.spyOn(chatbotApi, 'create').mockResolvedValue({ id: 'conversation-monitor', project_id: 42, title: 'Project #42' })
    const send = vi.spyOn(chatbotApi, 'send').mockResolvedValue({
      id: 'turn-monitor', question: 'What should I check before deploying?', status: 'degraded',
      response: { answer: 'Live telemetry unavailable.', evidence: [
        { id: 'monitoring', status: 'unavailable', origin: 'live', name: 'Monitoring', reason: 'Ownership not verified' },
      ] },
    })
    await render('/app/opsmind?source=monitoring')
    const selects = container.querySelectorAll('select')
    expect(selects[0].value).toBe('')
    expect(selects[2].value).toBe('monitoring')
    expect(container.textContent).toContain('Select a project to request evidence.')
    await act(async () => {
      selects[0].value = '42'
      selects[0].dispatchEvent(new Event('change', { bubbles: true }))
    })
    await act(async () => {
      selects[3].value = '60'
      selects[3].dispatchEvent(new Event('change', { bubbles: true }))
    })
    const prompt = Array.from(container.querySelectorAll('button')).find(b => b.textContent === 'What should I check before deploying?')
    await act(async () => prompt.click())
    await act(async () => container.querySelector('form').dispatchEvent(new Event('submit', { bubbles: true, cancelable: true })))
    expect(send).toHaveBeenCalledWith('conversation-monitor', expect.objectContaining({
      context: { source: 'monitoring', record_id: null, lookback_minutes: 60 },
    }))
    expect(container.textContent).toContain('Ownership not verified')
  })

  it('requests combined diagnosis for the scoped incident and labels self-reported evidence', async () => {
    mockEnabled()
    vi.spyOn(chatbotApi, 'create').mockResolvedValue({ id: 'diagnosis', project_id: 12 })
    const send = vi.spyOn(chatbotApi, 'send').mockResolvedValue({
      id: 'turn-diagnosis', question: 'Diagnose this deployment using the available evidence.', status: 'completed',
      response: {
        answer: 'Readiness is a hypothesis, not a verified cause.',
        evidence: [
          { id: 'external_metrics', name: 'External metrics', origin: 'self_reported', status: 'ok' },
          { id: 'external_history', name: 'External metric history', origin: 'self_reported', status: 'partial', reason: 'Last retained sample is stale' },
          { id: 'logs', name: 'Logs', origin: 'live', status: 'ok' },
        ],
      },
    })
    await render('/app/opsmind?project=12&source=diagnosis&record=83')
    expect(container.querySelectorAll('select')[2].value).toBe('diagnosis')
    expect(container.textContent).toContain('Evidence may be sent to the configured OpsMind model')
    expect(container.textContent).toContain('Record #83')
    await change(container.querySelectorAll('select')[3], '15')
    await click(buttonWithText('Diagnose this deployment'))
    await submit()
    expect(send).toHaveBeenCalledWith('diagnosis', expect.objectContaining({
      context: { source: 'diagnosis', record_id: 83, lookback_minutes: 15 },
    }))
    expect(container.textContent).toContain('Self-reported · ok')
    expect(container.textContent).toContain('Self-reported · partial')
    expect(container.textContent).toContain('Verified live snapshot')
    expect(container.textContent).toContain('Last retained sample is stale')
  })

})
