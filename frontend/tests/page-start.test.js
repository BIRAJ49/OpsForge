// @vitest-environment happy-dom
import { act, createElement, StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter, Link, useSearchParams } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { usePageStart } from '../src/hooks/usePageStart'

function Site() {
  const [, setParams] = useSearchParams()
  usePageStart()
  return createElement('main', { id: 'main-content', tabIndex: -1 },
    createElement(Link, { to: '/app/projects/7/analysis' }, 'Open'),
    createElement('button', { type: 'button', onClick: () => setParams({ search: 'shop' }, { replace: true }) }, 'Search'))
}

describe('start of a page', () => {
  let container, root, length, place, watched, grow

  /** The page gets longer, for example because its list has arrived. */
  const growTo = (to) => act(async () => { length = to; grow?.() })
  const scrollTo = async (top) => {
    window.scrollTo({ top })
    await act(async () => vi.advanceTimersByTime(100))
  }
  const press = (selector) => act(async () => container.querySelector(selector).click())
  /** What Back does: the browser takes up the earlier entry and tells the page. */
  const goBackTo = (entry, path) => act(async () => {
    window.history.replaceState(entry, '', path)
    window.dispatchEvent(new PopStateEvent('popstate', { state: entry }))
  })

  beforeEach(async () => {
    vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
    vi.useFakeTimers()
    place = 0
    length = 4000
    watched = 0
    vi.stubGlobal('ResizeObserver', class {
      constructor(changed) { grow = changed }
      observe() { watched += 1 }
      disconnect() { watched -= 1 }
    })
    vi.spyOn(window, 'scrollY', 'get').mockImplementation(() => place)
    vi.spyOn(window, 'scrollTo').mockImplementation(({ top }) => {
      place = Math.min(top, length)
      window.dispatchEvent(new Event('scroll'))
    })
    window.history.replaceState(null, '', '/app/projects')
    container = document.createElement('div')
    document.body.append(container)
    root = createRoot(container)
    await act(async () => root.render(createElement(StrictMode, null, createElement(BrowserRouter, null, createElement(Site)))))
  })

  afterEach(async () => {
    await act(async () => root.unmount())
    container.remove()
    vi.useRealTimers()
    vi.restoreAllMocks()
    vi.unstubAllGlobals()
    window.history.replaceState(null, '', '/')
  })

  /** Reads a list down to 1500 and opens an entry of it. Answers with what the browser knows about the list. */
  async function leaveList() {
    await scrollTo(1500)
    const list = window.history.state
    await press('a')
    expect(place).toBe(0)
    return list
  }

  it('opens a new page at the top and goes back to where the person was', async () => {
    const list = await leaveList()
    expect(list.top).toBe(1500)
    await goBackTo(list, '/app/projects')
    expect(place).toBe(1500)
    expect(watched).toBe(0)
  })

  it('waits for a list that is still loading', async () => {
    const list = await leaveList()
    length = 200
    await goBackTo(list, '/app/projects')
    expect(place).toBe(200)
    await growTo(900)
    expect(place).toBe(900)
    await growTo(4000)
    expect(place).toBe(1500)
    expect(watched).toBe(0)
  })

  it.each([
    ['the person moves on their own', () => window.dispatchEvent(new Event('wheel'))],
    ['the list has become shorter', () => vi.advanceTimersByTime(10_000)],
  ])('stops waiting when %s', async (_reason, stop) => {
    const list = await leaveList()
    length = 200
    await goBackTo(list, '/app/projects')
    expect(watched).toBe(1)
    await act(async () => stop())
    expect(watched).toBe(0)
  })

  it('stays in place when only the search text changes, and still knows the way back', async () => {
    await scrollTo(1500)
    await press('button')
    expect(window.location.search).toBe('?search=shop')
    expect(place).toBe(1500)
    await act(async () => vi.advanceTimersByTime(100))
    expect(window.history.state.top).toBe(1500)
  })

  it('leaves links within a page to the browser', async () => {
    await scrollTo(1500)
    await goBackTo(null, '/app/projects#main-content')
    expect(place).toBe(1500)
  })
})
