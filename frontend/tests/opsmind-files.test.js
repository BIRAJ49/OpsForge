// @vitest-environment happy-dom

import { act, createElement } from 'react'
import { createRoot } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { READ_BYTES, readAttachment } from '../src/features/chatbot/attachment'
import ChatbotPage from '../src/features/chatbot/ChatbotPage'
import { chatbotApi } from '../src/features/chatbot/chatbotApi'
import { clearQueue } from '../src/features/chatbot/chatbotQueue'
import { sourceState } from '../src/features/chatbot/evidence'
import { api } from '../src/services/api'

const COPY = 'opsforge_opsmind_queue'
const yaml = () => new File(['kind: Deployment\n'], 'deployment.yaml')
const sent = { name: 'deployment.yaml', content: 'kind: Deployment\n' }

describe('reading a file for OpsMind', () => {
  it('reads a small text file as it is', async () => {
    expect(await readAttachment(yaml())).toEqual({ file: { ...sent, size: 17, shortened: false } })
  })

  it('reads the end of a big file, from the start of a line', async () => {
    const { file } = await readAttachment(new File([`${'a line of the log\n'.repeat(20_000)}the end\n`], 'big.log'))
    expect(file).toMatchObject({ name: 'big.log', size: 360_008, shortened: true })
    expect(file.content.length).toBeLessThanOrEqual(READ_BYTES)
    expect(file.content.startsWith('a line of the log\n')).toBe(true)
    expect(file.content.endsWith('the end\n')).toBe(true)
  })

  it('reads logs that PowerShell saved', async () => {
    const letters = [...'ready\n'].map(letter => letter.charCodeAt(0))
    const little = new Uint8Array([0xFF, 0xFE, ...letters.flatMap(code => [code, 0])])
    const big = new Uint8Array([0xFE, 0xFF, ...letters.flatMap(code => [0, code])])
    expect((await readAttachment(new File([little], 'a.log'))).file.content).toBe('ready\n')
    expect((await readAttachment(new File([big], 'a.log'))).file.content).toBe('ready\n')
  })

  it('says why a file cannot be used', async () => {
    const problem = async file => (await readAttachment(file)).problem
    expect(await problem(new File(['x'], 'screen.png', { type: 'image/png' }))).toContain('cannot read pictures')
    expect(await problem(new File([new Uint8Array([80, 75, 3, 4, 0, 0])], 'app.zip'))).toContain('app.zip is not a text file.')
    expect(await problem(new File([new Uint8Array(100).fill(0xE9)], 'app.bin'))).toContain('app.bin is not a text file.')
    expect(await problem(new File([' \n'], 'empty.log'))).toContain('empty.log is empty.')
    const folder = yaml()
    folder.slice = () => { throw new Error('NotFoundError') }
    expect(await problem(folder)).toBe('deployment.yaml could not be read. Choose it again.')
  })

  it('says how much of the file was read', () => {
    const state = more => sourceState({ source_type: 'attachment', status: 'partial', line_count: 1500, ...more })
    expect(state({ lines_read: 50 })).toBe('Attached by you, the 50 most useful of 1500 lines were read')
    expect(state({ lines_read: 1500 })).toBe('Attached by you, very long lines were cut')
    expect(state({ status: 'ok', lines_read: 1500 })).toBe('Attached by you')
  })
})

describe('attaching a file in the OpsMind chat', () => {
  let container
  let root
  let send

  beforeEach(() => {
    vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
    container = document.createElement('div')
    document.body.append(container)
    root = createRoot(container)
    vi.spyOn(chatbotApi, 'capabilities').mockResolvedValue({ enabled: true, model_configured: true })
    vi.spyOn(chatbotApi, 'list').mockResolvedValue([])
    vi.spyOn(chatbotApi, 'create').mockResolvedValue({ id: 'new', title: 'Is this correct?' })
    vi.spyOn(api, 'get').mockResolvedValue({ data: { data: [] } })
    send = vi.spyOn(chatbotApi, 'send').mockImplementation(async (id, { message, attachment }) => ({
      id: `turn-${message}`, question: message, status: 'completed', response: { answer: 'It is.', evidence: [] },
      attachment: attachment ? { name: attachment.name, status: 'ok', line_count: 1 } : null, created_at: new Date().toISOString(),
    }))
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
  const chip = () => container.querySelector('.opsmind-attached')
  const problem = () => container.querySelector('[role="alert"]')?.textContent
  const button = name => [...container.querySelectorAll('button')].find(item => item.textContent.trim().startsWith(name))
  const click = item => act(async () => item.click())
  const settled = check => act(() => vi.waitFor(check))
  const attached = name => settled(() => expect(chip()?.textContent).toContain(name))

  async function render() {
    await act(async () => root.render(createElement(MemoryRouter, null, createElement(ChatbotPage))))
  }

  async function choose(file) {
    const input = container.querySelector('input[type="file"]')
    Object.defineProperty(input, 'files', { configurable: true, value: [file].filter(Boolean) })
    await act(async () => input.dispatchEvent(new Event('change', { bubbles: true })))
  }

  async function hand(type, field, data) {
    const event = new Event(type, { bubbles: true, cancelable: true })
    event[field] = data
    await act(async () => box().dispatchEvent(event))
    return event
  }

  async function ask(question) {
    await act(async () => {
      Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set.call(box(), question)
      box().dispatchEvent(new Event('input', { bubbles: true }))
    })
    await act(async () => box().form.requestSubmit())
  }

  it('sends the file with one question and shows it there', async () => {
    await render()
    await choose(yaml())
    await attached('deployment.yaml1 KB')
    expect(document.activeElement).toBe(box())
    expect(box().placeholder).toBe('What do you want to know about this file?')
    await ask('Is this correct?')
    expect(send.mock.calls[0][1]).toMatchObject({ message: 'Is this correct?', attachment: sent })
    expect(chip()).toBeNull()
    expect(container.querySelector('.opsmind-question').textContent).toBe('You asked: Is this correct?Attached file: deployment.yaml')
    await ask('And now?')
    expect(send.mock.calls[1][1]).not.toHaveProperty('attachment')
  })

  it('takes the file away again, and says when only its end is read', async () => {
    await render()
    await choose(undefined)
    expect(chip()).toBeNull()
    await choose(new File(['a line\n'.repeat(60_000)], 'big.log'))
    await attached('The last 200 KB of 411 KB')
    await click(container.querySelector('[aria-label="Remove big.log"]'))
    expect(chip()).toBeNull()
    expect(document.activeElement).toBe(box())
  })

  it('explains what it cannot read and keeps the file from before', async () => {
    await render()
    await choose(yaml())
    await attached('deployment.yaml')
    await choose(new File(['x'], 'screen.png', { type: 'image/png' }))
    await settled(() => expect(problem()).toContain('cannot read pictures'))
    expect(chip().textContent).toContain('deployment.yaml')
    await choose(yaml())
    await settled(() => expect(problem()).toBeUndefined())
  })

  it('takes a file that is dropped or pasted, but leaves text alone', async () => {
    await render()
    const area = container.querySelector('.opsmind-box')
    const words = { types: ['text/plain'], files: [] }
    const files = { types: ['Files'], files: [yaml()] }
    expect((await hand('dragover', 'dataTransfer', words)).defaultPrevented).toBe(false)
    expect((await hand('drop', 'dataTransfer', words)).defaultPrevented).toBe(false)
    await hand('paste', 'clipboardData', words)
    await hand('paste', 'clipboardData', { types: ['text/plain', 'Files'], files: [yaml()] })
    expect((await hand('dragover', 'dataTransfer', files)).defaultPrevented).toBe(true)
    expect(area.dataset.over).toBe('true')
    await hand('dragleave', 'dataTransfer', files)
    expect(area.dataset.over).toBeUndefined()
    expect(chip()).toBeNull()
    expect((await hand('drop', 'dataTransfer', files)).defaultPrevented).toBe(true)
    await attached('deployment.yaml')
    await click(container.querySelector('[aria-label="Remove deployment.yaml"]'))
    await hand('paste', 'clipboardData', files)
    await attached('deployment.yaml')
  })

  it('keeps the file with a queued question, also over a reload, and when sending again', async () => {
    let finish
    send.mockImplementationOnce(() => new Promise((resolve, reject) => { finish = reject }))
    await render()
    await choose(yaml())
    await attached('deployment.yaml')
    await ask('First')
    expect(text()).toContain('You asked: FirstAttached file: deployment.yaml')
    await choose(new File(['ready\n'], 'app.log'))
    await attached('app.log')
    await ask('Second')
    expect(chip()).toBeNull()
    expect(container.querySelector('.opsmind-queue li').textContent).toBe('SecondAttached file: app.log')
    expect(JSON.parse(sessionStorage.getItem(COPY)).map(message => message.attachment)).toEqual([sent, { name: 'app.log', content: 'ready\n' }])
    await act(async () => finish(new Error('offline')))
    await click(button('Try again'))
    expect(send.mock.calls.map(([, message]) => message.attachment.name)).toEqual(['deployment.yaml', 'deployment.yaml', 'app.log'])
    expect(sessionStorage.getItem(COPY)).toBeNull()
  })

  it('drops the old copy when the browser has no room for the files', async () => {
    send.mockImplementation(() => new Promise(() => {}))
    await render()
    await ask('First')
    const full = { setItem() { throw new Error('QuotaExceededError') }, removeItem: vi.fn() }
    vi.stubGlobal('sessionStorage', full)
    await ask('Second')
    expect(full.removeItem).toHaveBeenCalledWith(COPY)
    expect(container.querySelector('.opsmind-queue').textContent).toContain('Second')
  })

  it('gives the file back when the question could not be queued', async () => {
    send.mockImplementation(() => new Promise(() => {}))
    await render()
    await ask('First')
    await click(button('New'))
    chatbotApi.create.mockRejectedValue(new Error('offline'))
    await choose(yaml())
    await attached('deployment.yaml')
    await ask('Second')
    expect(text()).toContain('The question could not be queued.')
    expect(box().value).toBe('Second')
    expect(chip().textContent).toContain('deployment.yaml')
  })
})
