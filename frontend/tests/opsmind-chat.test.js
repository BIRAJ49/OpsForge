// @vitest-environment happy-dom

import { act, createElement } from 'react'
import { createRoot } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import ChatbotPage from '../src/features/chatbot/ChatbotPage'
import { chatbotApi } from '../src/features/chatbot/chatbotApi'
import { clearQueue } from '../src/features/chatbot/chatbotQueue'
import { api } from '../src/services/api'
import { clearSession } from '../src/utils/session'

const answered = (id, question, answer, more = {}) => ({
  id, question, status: 'completed', response: { answer, evidence: [] }, created_at: new Date().toISOString(), ...more,
})

describe('OpsMind chat', () => {
  let container
  let root
  let create
  let send

  beforeEach(() => {
    vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
    container = document.createElement('div')
    document.body.append(container)
    root = createRoot(container)
    vi.spyOn(chatbotApi, 'capabilities').mockResolvedValue({ enabled: true, model_configured: true, live_telemetry: false })
    vi.spyOn(chatbotApi, 'list').mockResolvedValue([])
    vi.spyOn(api, 'get').mockImplementation(async path => ({
      data: { data: path === '/projects' ? [{ id: 12, name: 'Shop', environment: 'dev' }, { id: 14, name: 'Blog' }] : [] },
    }))
    create = vi.spyOn(chatbotApi, 'create').mockImplementation(async payload => ({ id: 'new', updated_at: new Date().toISOString(), ...payload }))
    send = vi.spyOn(chatbotApi, 'send').mockImplementation(async (id, { message }) => answered('turn', message, 'Done.'))
  })

  afterEach(async () => {
    await act(async () => root.unmount())
    clearQueue()
    container.remove()
    vi.restoreAllMocks()
    vi.unstubAllGlobals()
  })

  const text = () => container.textContent
  const box = () => container.querySelector('textarea')
  const button = name => [...container.querySelectorAll('button')].find(item => item.textContent.trim().startsWith(name))
  const click = item => act(async () => item.click())

  async function render(path = '/app/opsmind') {
    await act(async () => root.render(createElement(MemoryRouter, { initialEntries: [path] }, createElement(ChatbotPage))))
  }

  async function type(value) {
    await act(async () => {
      Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set.call(box(), value)
      box().dispatchEvent(new Event('input', { bubbles: true }))
    })
  }

  async function press(options) {
    const event = new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true, ...options })
    await act(async () => box().dispatchEvent(event))
    return event
  }

  it('is ready to type in while its lists are loading', async () => {
    const { promise, resolve } = Promise.withResolvers()
    chatbotApi.list.mockReturnValue(promise)
    await render('/app/opsmind?project=12')
    expect(text()).toContain('Loading conversations…')
    expect(text()).not.toContain('No conversations yet.')
    await type('What is a pod?')
    await press()
    expect(create).not.toHaveBeenCalled()
    await act(async () => resolve([]))
    expect(text()).toContain('No conversations yet.')
    expect(box().value).toBe('What is a pod?')
    await press()
    expect(create).toHaveBeenCalledWith({ project_id: 12, file_id: null, title: 'What is a pod?' })
  })

  it('sends with Enter, but not for a new line, an unfinished word or an empty message', async () => {
    await render()
    await press()
    await type('What is a pod?')
    expect((await press({ shiftKey: true })).defaultPrevented).toBe(false)
    await press({ isComposing: true })
    await press({ keyCode: 229 })
    expect(create).not.toHaveBeenCalled()
    await press()
    expect(create).toHaveBeenCalledWith({ project_id: null, file_id: null, title: 'What is a pod?' })
    expect(text()).toContain('You asked: What is a pod?Done.')
    expect(box().value).toBe('')
    expect(container.querySelector('h1').textContent).toBe('What is a pod?')
  })

  it('shows the question at once and says that an answer takes a while', async () => {
    let finish
    send.mockImplementation(() => new Promise(resolve => { finish = resolve }))
    await render()
    await type('Slow question')
    await press()
    expect(text()).toContain('You asked: Slow question')
    expect(text()).toContain('OpsMind is writing an answer. This can take up to a minute.')
    expect(button('Queue').disabled).toBe(true)
    await act(async () => finish(answered('turn', 'Slow question', 'Here it is.')))
    expect(text()).toContain('Here it is.')
    expect(text()).not.toContain('writing an answer')
  })

  it('lets you read another conversation while an answer is being written', async () => {
    let finish
    send.mockImplementation(() => new Promise(resolve => { finish = resolve }))
    chatbotApi.list.mockResolvedValue([{ id: 'old', title: 'Older one', project_id: 12 }])
    vi.spyOn(chatbotApi, 'messages').mockResolvedValue([answered('old-turn', 'Old question', 'Old answer.')])
    await render()
    await type('New question')
    await press()
    expect(container.querySelector('[aria-label="Delete New question"]').disabled).toBe(true)
    await click(button('Older one'))
    expect(text()).toContain('Old answer.')
    expect(text()).toContain('OpsMind is still answering your other question.')
    await type('Follow-up')
    expect(button('Queue').disabled).toBe(false)
    await act(async () => finish(answered('new-turn', 'New question', 'New answer.')))
    expect(text()).not.toContain('New answer.')
    expect(text()).toContain('Old answer.')
    expect(button('Send').disabled).toBe(false)
    expect(box().value).toBe('Follow-up')
  })

  describe('with more than one page', () => {
    const page = (name, count = 50) => Array.from({ length: count }, (_, place) => ({ id: `${name}-${place}`, title: `${name} ${place}`, updated_at: '2027-01-01T10:00:00Z' }))
    const titles = () => [...container.querySelectorAll('.opsmind-history .opsmind-conversation span')].map(item => item.textContent)

    it('shows the older conversations as well, each one once', async () => {
      const [newer, older] = [page('newer'), page('older', 2)]
      chatbotApi.list.mockResolvedValueOnce(newer).mockRejectedValueOnce(new Error('No answer')).mockResolvedValueOnce([newer[49], ...older])
      await render()
      expect(text()).toContain('A conversation is deleted 90 days after its last question.')
      await click(button('Show older conversations'))
      expect(text()).toContain('The older ones could not be loaded. Try again in a moment.')
      await click(button('Show older conversations'))
      expect(chatbotApi.list).toHaveBeenLastCalledWith(50)
      expect(titles()).toEqual([...newer, ...older].map(({ title }) => title))
      expect(button('Show older conversations')).toBeUndefined()
      expect(text()).not.toContain('could not be loaded')
    })

    it('shows the older messages above the newer ones and stays where the reader is', async () => {
      const turns = (name, count) => page(name, count).map(({ id, title }) => answered(id, title, `About ${title}.`))
      const [newer, older] = [turns('newer', 50), turns('older', 1)]
      chatbotApi.list.mockResolvedValue([{ id: 'long', title: 'Long one' }])
      vi.spyOn(chatbotApi, 'messages').mockResolvedValueOnce(newer).mockResolvedValueOnce([...older, newer[0]])
      const scroll = vi.spyOn(Element.prototype, 'scrollIntoView')
      await render()
      await click(button('Long one'))
      expect(scroll).toHaveBeenCalledTimes(1)
      await click(button('Show older messages'))
      expect(chatbotApi.messages).toHaveBeenLastCalledWith('long', 50)
      const questions = [...container.querySelectorAll('.opsmind-question p')].map(item => item.textContent)
      expect(questions).toEqual([...older, ...newer].map(({ question }) => `You asked: ${question}`))
      expect(button('Show older messages')).toBeUndefined()
      expect(scroll).toHaveBeenCalledTimes(1)
      await click(button('New conversation'))
      expect(button('Show older messages')).toBeUndefined()
    })
  })

  describe('queue', () => {
    let answers
    const queued = () => [...container.querySelectorAll('.opsmind-queue li span')].map(item => item.textContent)
    const sent = () => send.mock.calls.map(([id, { message }]) => `${id}: ${message}`)
    const answer = () => act(async () => answers.shift().resolve())
    const fail = () => act(async () => answers.shift().reject(new Error('Offline')))

    async function askFor(value) {
      await type(value)
      await press()
    }

    beforeEach(async () => {
      answers = []
      send.mockImplementation((id, { message }) => new Promise((resolve, reject) => {
        answers.push({ resolve: () => resolve(answered(`turn-${message}`, message, `Answer to ${message}.`)), reject })
      }))
      await render()
      await askFor('One')
    })

    it('sends what was written in the meantime, in order and one at a time', async () => {
      await askFor('Two')
      await askFor('Three')
      expect(box().value).toBe('')
      expect(queued()).toEqual(['Two', 'Three'])
      expect(sent()).toEqual(['new: One'])
      await answer()
      expect(text()).toContain('Answer to One.')
      expect(queued()).toEqual(['Three'])
      expect(sent()).toEqual(['new: One', 'new: Two'])
      await answer()
      await answer()
      expect(sent()).toEqual(['new: One', 'new: Two', 'new: Three'])
      expect(container.querySelector('.opsmind-queue')).toBeNull()
      expect(button('Send')).toBeTruthy()
    })

    it('leaves out a question that was removed', async () => {
      await askFor('Two')
      await click(container.querySelector('[aria-label="Remove from the queue: Two"]'))
      expect(queued()).toEqual([])
      await answer()
      expect(sent()).toEqual(['new: One'])
    })

    it('waits while a question has failed, and goes on after another try', async () => {
      await askFor('Two')
      await fail()
      expect(queued()).toEqual(['Two'])
      expect(sent()).toEqual(['new: One'])
      await click(button('Try again'))
      await answer()
      expect(sent()).toEqual(['new: One', 'new: One', 'new: Two'])
    })

    it('goes on with the queue when a new question replaces the failed one', async () => {
      await askFor('Two')
      await fail()
      await askFor('Three')
      expect(sent()).toEqual(['new: One', 'new: Two'])
      expect(queued()).toEqual(['Three'])
    })

    it('is dropped together with a failed question', async () => {
      await askFor('Two')
      await fail()
      await click(button('New conversation'))
      expect(sent()).toEqual(['new: One'])
      expect(text()).not.toContain('Question queued')
    })

    it('starts a new conversation for a question that belongs nowhere else', async () => {
      create.mockResolvedValue({ id: 'second', title: 'Other topic', updated_at: new Date().toISOString() })
      await click(button('New conversation'))
      await askFor('Other topic')
      expect(queued()).toEqual(['Other topic'])
      expect(text()).toContain('Question queued')
      expect(text()).toContain('Yours is sent after that.')
      await answer()
      expect(sent()).toEqual(['new: One', 'second: Other topic'])
    })

    it('is not forgotten when the answer arrives while its conversation is being created', async () => {
      const { promise, resolve } = Promise.withResolvers()
      create.mockReturnValue(promise)
      await click(button('New conversation'))
      await askFor('Other topic')
      await answer()
      expect(sent()).toEqual(['new: One'])
      await act(async () => resolve({ id: 'second', title: 'Other topic', updated_at: new Date().toISOString() }))
      expect(sent()).toEqual(['new: One', 'second: Other topic'])
    })

    it('gives the question back when its conversation cannot be created', async () => {
      create.mockRejectedValue(new Error('Offline'))
      await click(button('New conversation'))
      await askFor('Other topic')
      expect(box().value).toBe('Other topic')
      expect(text()).toContain('The question could not be queued. Check your connection, then try again.')
    })

    describe('outside the page', () => {
      const COPY = 'opsforge_opsmind_queue'
      const saved = { id: 'new', title: 'One' }
      const copied = () => (JSON.parse(sessionStorage.getItem(COPY)) ?? []).map(message => message.text)
      const running = () => ({ id: 'turn-One', question: 'One', status: 'running', client_message_id: send.mock.calls[0][1].client_message_id })
      const leave = () => act(async () => root.render(null))

      /** The page is gone with everything in memory. Only the copy of the tab is left. */
      async function reload(conversations = [saved]) {
        const copy = sessionStorage.getItem(COPY)
        await leave()
        clearQueue()
        sessionStorage.setItem(COPY, copy)
        chatbotApi.list.mockResolvedValue(conversations)
        send.mockClear()
        await render()
      }

      beforeEach(() => vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] }))
      afterEach(() => vi.useRealTimers())

      it('goes on after leaving, and is shown again on the way back', async () => {
        await askFor('Two')
        await askFor('Three')
        await leave()
        await answer()
        expect(sent()).toEqual(['new: One', 'new: Two'])
        chatbotApi.list.mockResolvedValue([saved])
        vi.spyOn(chatbotApi, 'messages').mockResolvedValue([answered('turn-One', 'One', 'Answer to One.')])
        await render()
        expect(text()).toContain('Writing an answer')
        await click(button('One'))
        expect(text()).toContain('Answer to One.')
        expect(queued()).toEqual(['Three'])
        await answer()
        await answer()
        expect(text()).toContain('Answer to Three.')
        expect(copied()).toEqual([])
      })

      it('waits after a reload until the running answer is there', async () => {
        await askFor('Two')
        expect(copied()).toEqual(['One', 'Two'])
        const first = running()
        vi.spyOn(chatbotApi, 'messages').mockResolvedValue([first])
        const check = vi.spyOn(chatbotApi, 'check').mockResolvedValue([first])
        await reload()
        expect(copied()).toEqual(['Two'])
        expect(text()).toContain('Writing an answer')
        await click(button('One'))
        expect(queued()).toEqual(['Two'])
        expect(send).not.toHaveBeenCalled()
        check.mockResolvedValue([{ ...first, ...answered('turn-One', 'One', 'Answer to One.') }])
        await act(async () => vi.advanceTimersByTimeAsync(5000))
        expect(text()).toContain('Answer to One.')
        expect(sent()).toEqual(['new: Two'])
      })

      it('sends everything again that did not reach the server', async () => {
        await askFor('Two')
        await fail()
        vi.spyOn(chatbotApi, 'check').mockRejectedValue(new Error('Offline'))
        await reload()
        expect(sent()).toEqual(['new: One'])
        expect(copied()).toEqual(['One', 'Two'])
      })

      it('leaves out what belongs to no conversation of this account', async () => {
        await askFor('Two')
        await reload([{ id: 'other', title: 'Other' }])
        expect(send).not.toHaveBeenCalled()
        expect(text()).not.toContain('Question queued')
      })

      it('ignores a copy that cannot be read', async () => {
        await leave()
        clearQueue()
        sessionStorage.setItem(COPY, '{"key":')
        await render()
        expect(text()).toContain('What are you working on?')
      })

      it('works without storage', async () => {
        vi.stubGlobal('sessionStorage', { setItem() { throw new Error('Blocked') }, removeItem() { throw new Error('Blocked') } })
        await askFor('Two')
        await answer()
        expect(sent()).toEqual(['new: One', 'new: Two'])
      })

      it('ends with the login', async () => {
        await askFor('Two')
        vi.stubGlobal('localStorage', { removeItem() {} })
        await act(async () => clearSession())
        await answer()
        expect(sent()).toEqual(['new: One'])
        expect(sessionStorage.getItem(COPY)).toBeNull()
      })

      it.each(['begin', 'check', 'fail'])('does not go on after the login ended during: %s', async step => {
        const { promise, resolve } = Promise.withResolvers()
        vi.stubGlobal('localStorage', { removeItem() {} })
        if (step === 'begin') {
          await answer()
          create.mockReturnValue(promise)
          await click(button('New conversation'))
          await askFor('Late')
        }
        if (step === 'check') {
          vi.spyOn(chatbotApi, 'check').mockReturnValue(promise)
          await reload()
        }
        send.mockClear()
        await act(async () => clearSession())
        if (step === 'fail') await fail()
        await act(async () => resolve(step === 'check' ? [] : { id: 'late', title: 'Late', updated_at: new Date().toISOString() }))
        expect(send).not.toHaveBeenCalled()
        expect(text()).not.toContain('No answer arrived')
        expect(sessionStorage.getItem(COPY)).toBeNull()
      })
    })
  })

  it('asks again after a missing answer without losing what was typed', async () => {
    chatbotApi.list.mockResolvedValue([{ id: 'saved', title: 'Saved', project_id: 12 }])
    vi.spyOn(chatbotApi, 'messages').mockResolvedValue([
      answered('first', 'What can you do?', 'Selected project: Shop.', { status: 'degraded', context: { source: 'configuration', lookback_minutes: 30 } }),
    ])
    await render()
    await click(button('Saved'))
    await type('My next question')
    await click(button('Ask again'))
    expect(create).not.toHaveBeenCalled()
    expect(send).toHaveBeenCalledWith('saved', expect.objectContaining({ message: 'What can you do?' }))
    expect(text()).toContain('Done.')
    expect(box().value).toBe('My next question')
  })

  it('checks for a late answer and keeps the draft', async () => {
    chatbotApi.list.mockResolvedValue([{ id: 'saved', title: 'Saved' }])
    vi.spyOn(chatbotApi, 'messages')
      .mockResolvedValueOnce([{ id: 'late', question: 'Late?', status: 'running' }])
      .mockResolvedValueOnce([answered('late', 'Late?', 'Better late than never.')])
    await render()
    await click(button('Saved'))
    await type('Draft')
    await click(button('Check for the answer'))
    expect(text()).toContain('Better late than never.')
    expect(box().value).toBe('Draft')
  })

  it('shows commands as code that can be copied', async () => {
    const writeText = vi.fn().mockResolvedValueOnce().mockRejectedValueOnce(new Error('Not allowed'))
    vi.stubGlobal('navigator', { clipboard: { writeText } })
    send.mockResolvedValue(answered('turn', 'How?', 'Use `undo` **now**:\n\n1. Look\n2. Undo\n\n- or wait\n\n# Command\n```\nkubectl rollout undo deployment/web\n```'))
    await render()
    await type('How?')
    await press()
    expect(container.querySelector('pre').textContent).toBe('kubectl rollout undo deployment/web')
    expect(container.querySelectorAll('.opsmind-text ol li')).toHaveLength(2)
    expect(container.querySelector('.opsmind-text p code').textContent).toBe('undo')
    await click(button('Copy'))
    expect(writeText).toHaveBeenCalledWith('kubectl rollout undo deployment/web')
    await click(button('Copied'))
    expect(button('Could not copy')).toBeTruthy()
  })

  it.each([[true, true], [false, false]])('offers live data only where the server has it (%s)', async (live, offered) => {
    chatbotApi.capabilities.mockResolvedValue({ enabled: true, model_configured: true, live_telemetry: live })
    await render('/app/opsmind?project=12')
    const sources = () => [...container.querySelectorAll('option')].map(({ value }) => value)
    expect(['gitops', 'kubernetes', 'monitoring', 'logs'].map((source) => sources().includes(source))).toEqual(Array(4).fill(offered))
    expect(sources()).toEqual(expect.arrayContaining(['configuration', 'ci', 'incidents', 'diagnosis']))
  })

  it('keeps the source that a link names, and says that there is nothing to look at', async () => {
    await render('/app/opsmind?project=12&source=logs')
    expect([...container.querySelectorAll('option')].map(({ value }) => value)).toContain('logs')
    expect(text()).toContain('This server does not run your app, so there is nothing to look at here.')
  })

  it('leaves out placeholder suggestions and lists what each source covers', async () => {
    send.mockResolvedValue(answered('turn', 'hello', 'Hello!', { response: {
      answer: 'Hello!', missing_evidence: ['...'], repair_suggestions: [{ title: '...', guidance: '...', evidence_ids: ['project'] }],
      evidence: [{ id: 'deployments', name: 'Deployments', status: 'ok', record_ids: [4, 5], window_start: '2026-12-28T10:00:00Z', window_end: '2026-12-28T11:00:00Z' }],
    } }))
    await render()
    await type('hello')
    await press()
    expect(text()).not.toContain('Suggested fixes')
    expect(text()).not.toContain('Could not look at')
    expect(text()).toContain('Looked at Deployments')
    expect(text()).toContain('Records 4, 5')
    expect(text()).toContain('From Dec 28, 2026')
  })

  it('names what it found in the project and not the guides of OpsForge', async () => {
    const guide = { id: 'kb-1', name: 'Pod stays Pending', source_type: 'knowledge', status: 'ok', license_spdx: 'LicenseRef-Operator-Owned', source_uri: 'repo://opsforge/docs/pending-pod.md' }
    const fixes = [{ title: 'Add memory', guidance: 'Raise the limit.', evidence_ids: ['kb-1', 'pods'] }, { title: 'Wait', guidance: 'It may pass.', evidence_ids: ['kb-1'] }]
    const reply = evidence => answered('turn', 'Why?', 'No node has room.', { response: { answer: 'No node has room.', evidence, repair_suggestions: fixes } })
    send.mockResolvedValueOnce(reply([guide, { id: 'pods', name: 'Pods', status: 'ok', origin: 'live' }])).mockResolvedValueOnce(reply([guide]))
    await render()
    await type('Why?')
    await press()
    expect([...container.querySelectorAll('.opsmind-fixes li')].map(node => node.textContent)).toEqual(['Add memoryRaise the limit.Based on Pods', 'WaitIt may pass.'])
    expect(container.querySelector('.opsmind-sources').textContent).toBe('Looked at PodsPodsLive data')
    await type('And in general?')
    await press()
    expect([...container.querySelectorAll('article')].at(-1).textContent).not.toMatch(/Looked at|kb-1|Pending/)
  })

  it('opens the conversation list in a drawer on small screens', async () => {
    chatbotApi.list.mockResolvedValue([{ id: 'saved', title: 'Saved', project_id: 99 }])
    vi.spyOn(chatbotApi, 'messages').mockResolvedValue([answered('turn', 'Question', 'Answer.')])
    await render()
    await click(button('Conversations'))
    const drawer = container.querySelector('dialog')
    expect(drawer.open).toBe(true)
    await click([...drawer.querySelectorAll('button')].find(item => item.textContent.startsWith('Saved')))
    expect(drawer.open).toBe(false)
    expect(text()).toContain('Answer.')
    await click([...container.querySelectorAll('.opsmind-toolbar button')].at(-1))
    expect(text()).toContain('What are you working on?')
    await click(button('Conversations'))
    await click(drawer.querySelector('[aria-label="Close dialog"]'))
    expect(drawer.open).toBe(false)
  })

  it('counts down the last characters and keeps an unknown linked file visible', async () => {
    await render('/app/opsmind?project=14&file=99')
    expect([...container.querySelectorAll('option')].map(item => item.textContent)).toEqual(expect.arrayContaining(['Blog', 'File 99']))
    await type('a'.repeat(1900))
    expect(text()).toContain('100 characters left.')
  })

  it('offers a retry when the page or its lists cannot be loaded', async () => {
    chatbotApi.capabilities.mockRejectedValueOnce(new Error('Unavailable'))
    await render()
    expect(text()).toContain('OpsMind could not be opened.')
    chatbotApi.list.mockRejectedValueOnce(new Error('Unavailable'))
    await click(button('Retry'))
    expect(text()).toContain('What are you working on?')
    expect(text()).toContain('OpsMind could not be opened.')
    expect(text()).not.toContain('No conversations yet.')
    await click(button('Retry'))
    expect(text()).not.toContain('OpsMind could not be opened.')
  })

  it('keeps a question that could not start a conversation until it is retried or dropped', async () => {
    create.mockRejectedValueOnce(new Error('Offline')).mockRejectedValueOnce(new Error('Offline'))
    await render()
    await type('First question')
    await press()
    expect(text()).toContain('First questionNo answer arrived. Check your connection, then try again.')
    await click(button('Try again'))
    await click(button('New conversation'))
    expect(text()).not.toContain('First question')
    expect(send).not.toHaveBeenCalled()
  })
})
