// @vitest-environment happy-dom
import { act, createElement } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import LandingPage from '../src/pages/saas/LandingPage'
import { setUpPage } from './page'

const scrolling = vi.hoisted(() => ({ started: 0, stopped: 0 }))
vi.mock('lenis', () => ({
  default: class {
    constructor() { scrolling.started += 1 }
    destroy() { scrolling.stopped += 1 }
  },
}))

describe('homepage', () => {
  const page = setUpPage()
  let observers

  beforeEach(() => {
    Object.assign(scrolling, { started: 0, stopped: 0 })
    observers = []
    vi.stubGlobal('IntersectionObserver', class {
      constructor(callback) { this.callback = callback; observers.push(this) }
      observe() {}
      disconnect() { this.stopped = true }
    })
  })

  const links = (selector) => page.all(`${selector} a`).map((node) => [node.textContent, node.getAttribute('href')])

  it('invites visitors to try it, with and without an account', async () => {
    await page.show(createElement(LandingPage))
    expect(page.find('h1').textContent).toBe('From code to Kubernetes.')
    expect(links('.landing-hero')).toEqual([['Get started', '/signup'], ['Try without an account', '/generate']])
    expect(links('.landing-cta')).toEqual([['Create an account', '/signup'], ['Log in', '/login']])
    expect(page.texts('.capability-card h3')).toHaveLength(5)
    expect(page.text()).not.toMatch(/follows? the rollout|request a restart/)
    expect(page.texts('.landing-integrations li')).toEqual(['GitHub', 'Docker', 'Kubernetes', 'Argo CD', 'Prometheus', 'Trivy'])
    expect(page.all('.landing-integrations svg')).toHaveLength(6)
    expect(links('.landing-footer nav').map(([, address]) => address)).toEqual(['#capabilities', '#workflow', '/generate'])
  })

  it('leads people with an account to their work', async () => {
    await page.show(createElement(LandingPage, { user: { role: 'USER' } }))
    expect(links('.landing-hero')).toEqual([['Open dashboard', '/dashboard'], ['New project', '/generate']])
    expect(links('.landing-cta')).toEqual([['Open dashboard', '/dashboard']])
    await page.show(createElement(LandingPage, { user: { role: 'ADMIN' } }), '/admin')
    expect(links('.landing-cta')).toEqual([['Open dashboard', '/admin/dashboard']])
  })

  it('plays the example once it is in view, and again on request', async () => {
    await page.show(createElement(LandingPage))
    const preview = page.find('.delivery-preview')
    expect(page.texts('.delivery-stage strong')).toEqual(['Source', 'Scan', 'Build', 'Deploy'])
    await act(async () => observers[0].callback([{ isIntersecting: false }]))
    expect(preview.dataset.playing).toBeUndefined()
    await act(async () => observers[0].callback([{ isIntersecting: true }]))
    expect(preview.dataset.playing).toBe('true')
    expect(observers[0].stopped).toBe(true)
    const stages = page.find('.delivery-stages')
    await page.press('Replay')
    expect(page.find('.delivery-stages')).not.toBe(stages)
  })

  it('shows what each step of the generator gives', async () => {
    await page.show(createElement(LandingPage))
    const steps = page.all('.workflow-options button')
    expect(steps.map((node) => node.getAttribute('aria-pressed'))).toEqual(['true', 'false', 'false', 'false'])
    expect(page.find('.workflow-output').textContent).toContain('What are you building?')
    await page.click(steps[1])
    expect(page.find('.workflow-choices').textContent).toContain('Kubernetes (chosen)')
    await page.click(steps[2])
    expect(page.texts('.workflow-files li')).toContain('docker-compose.yml')
    expect(steps[2].getAttribute('aria-pressed')).toBe('true')
    await page.click(steps[3])
    expect(page.find('.workflow-output-header').textContent).toBe('DownloadsExample')
  })

  it('scrolls plainly for people who asked for less motion', async () => {
    let reduce = false, change
    vi.stubGlobal('matchMedia', () => ({ get matches() { return reduce }, addEventListener: (_, listener) => { change = listener }, removeEventListener: vi.fn() }))
    await page.show(createElement(LandingPage))
    expect(scrolling).toEqual({ started: 1, stopped: 0 })
    reduce = true
    await act(async () => change())
    expect(scrolling).toEqual({ started: 1, stopped: 1 })
    reduce = false
    await act(async () => change())
    await page.show(createElement('p'))
    expect(scrolling).toEqual({ started: 2, stopped: 2 })
  })
})
