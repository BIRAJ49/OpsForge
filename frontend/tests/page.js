import { act, createElement } from 'react'
import { createRoot } from 'react-dom/client'
import { MemoryRouter, useLocation } from 'react-router-dom'
import { afterEach, beforeEach, expect, vi } from 'vitest'

export const response = (data) => ({ data: { data } })

/** An answer of the server that says no, with the public code of the error. */
export function refused(code, status = 400, message = undefined, data = undefined) {
  return Object.assign(new Error('private diagnostic'), { response: { status, data: { error_code: code, message, data } } })
}

export const unreachable = () => new Error('private diagnostic')

/** An answer that is still on its way, until the test calls `arrive`. */
export function later(data) {
  const { promise, resolve } = Promise.withResolvers()
  return { promise, arrive: () => act(async () => resolve(response(data))) }
}

/** Collects the names of the files that a page hands to the browser. */
export function recordDownloads() {
  const names = []
  vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:local')
  vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => {})
  vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function record() {
    expect(this.isConnected).toBe(true)
    names.push(this.download)
  })
  return names
}

/** The person leaves the tab of the page, or comes back to it. */
export function switchTab(hidden) {
  vi.spyOn(document, 'hidden', 'get').mockReturnValue(hidden)
  return act(async () => document.dispatchEvent(new Event('visibilitychange')))
}

/** localStorage of its own for a test, with what is in it from the start. */
export function stubStorage(items = {}) {
  const stored = new Map(Object.entries(items))
  vi.stubGlobal('localStorage', {
    getItem: (key) => stored.get(key) ?? null,
    setItem: (key, value) => stored.set(key, String(value)),
    removeItem: (key) => stored.delete(key),
    key: (place) => [...stored.keys()][place] ?? null,
    get length() { return stored.size },
  })
  return stored
}

function Address() {
  const { pathname, search } = useLocation()
  return createElement('output', { className: 'test-address', hidden: true }, pathname + search)
}

function fire(node, type) {
  return node.dispatchEvent(new Event(type, { bubbles: true, cancelable: true }))
}

/** An empty browser page for every test of a file or describe block, with the few things a person does in it. */
export function setUpPage() {
  let root
  const page = {
    container: null,
    show: (element, path = '/') => act(async () => root.render(
      createElement(MemoryRouter, { key: path, initialEntries: [path] }, element, createElement(Address)),
    )),
    text: () => [...page.container.childNodes].map((node) => (node.className === 'test-address' ? '' : node.textContent)).join(''),
    address: () => page.container.querySelector('.test-address').textContent,
    find: (selector) => page.container.querySelector(selector),
    all: (selector) => [...page.container.querySelectorAll(selector)],
    texts: (selector) => page.all(selector).map((node) => node.textContent.trim()),
    /** A button or link by its text or its label for screen readers. */
    control: (name) => page.all('button, a').find((node) => (node.getAttribute('aria-label') || node.textContent.trim()) === name),
    click: (node) => act(async () => node.click()),
    async press(name) {
      const node = page.control(name)
      if (!node) throw new Error(`Nothing to press is called "${name}". There is: ${page.texts('button, a').join(' | ')}`)
      await page.click(node)
    },
    type: (selector, value) => act(async () => {
      const field = typeof selector === 'string' ? page.find(selector) : selector
      Object.getOwnPropertyDescriptor(Object.getPrototypeOf(field), 'value').set.call(field, value)
      fire(field, 'input')
    }),
    choose: (selector, value) => act(async () => {
      const field = page.find(selector)
      field.value = value
      fire(field, 'change')
    }),
    submit: (selector = 'form') => act(async () => { fire(page.find(selector), 'submit') }),
    key: (key, options = {}, node = window) => act(async () => node.dispatchEvent(new KeyboardEvent('keydown', { key, bubbles: true, cancelable: true, ...options }))),
    wait: (milliseconds = 5) => act(async () => new Promise((done) => { setTimeout(done, milliseconds) })),
  }

  beforeEach(() => {
    vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
    // Nothing has a size here, and every chart would mention it.
    const { warn } = console
    vi.spyOn(console, 'warn').mockImplementation((...message) => { if (!/^The width\(-?\d+\) and height/.test(message[0])) warn(...message) })
    page.container = document.createElement('div')
    document.body.append(page.container)
    root = createRoot(page.container)
  })

  afterEach(async () => {
    await act(async () => root.unmount())
    page.container.remove()
    vi.useRealTimers()
    vi.restoreAllMocks()
    vi.unstubAllGlobals()
  })

  return page
}
