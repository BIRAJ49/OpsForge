// @vitest-environment happy-dom
import { act, createElement } from 'react'
import { createRoot } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import { MotionGlobalConfig } from 'framer-motion'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { DashboardMetric, StatStrip } from '../src/components/ui/DashboardPanels'
import { ChartCard, ChartTooltip, SeriesGradient } from '../src/components/ui/ChartCard'
import { StatusBadge } from '../src/components/ui/StatusBadge'
import { Table } from '../src/components/ui/Table'
import { chartState } from '../src/utils/metricSeries'
import AdminDashboard from '../src/pages/saas/AdminDashboard'
import UserDashboard from '../src/pages/saas/UserDashboard'
import { api } from '../src/services/api'

describe('layout-preserving UI refinements', () => {
  let root, container
  const skipAnimations = MotionGlobalConfig.skipAnimations
  const user = { id: 11, name: 'Asha Karki', email: 'asha@example.com', role: 'USER' }
  beforeEach(() => {
    vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
    vi.stubGlobal('localStorage', { getItem: () => null, setItem: vi.fn() })
    MotionGlobalConfig.skipAnimations = true
    container = document.createElement('div')
    document.body.append(container)
    root = createRoot(container)
  })
  afterEach(async () => {
    await act(async () => root.unmount())
    container.remove()
    vi.restoreAllMocks()
    vi.unstubAllGlobals()
    MotionGlobalConfig.skipAnimations = skipAnimations
  })
  async function render(child) {
    await act(async () => root.render(createElement(MemoryRouter, null, child)))
  }
  const columns = [{ key: 'name', header: 'Name' }, { key: 'count', header: 'Count' }]

  it('keeps skeleton values out of metrics and preserves real zero when loaded', async () => {
    await render(createElement(StatStrip, { label: 'Metrics', loading: true }, createElement(DashboardMetric, { label: 'Projects', value: 0, loading: true })))
    expect(container.querySelector('dl').getAttribute('aria-busy')).toBe('true')
    expect(container.querySelector('.dashboard-metric-value').textContent).toBe('Loading')
    expect(container.querySelectorAll('.forge-skeleton')).toHaveLength(2)
    await render(createElement(StatStrip, { label: 'Metrics' }, createElement(DashboardMetric, { label: 'Projects', value: 0 })))
    expect(container.querySelector('dl').hasAttribute('aria-busy')).toBe(false)
    expect(container.querySelector('.dashboard-metric-value').textContent).toBe('0')
  })

  it('distinguishes loading, empty, unavailable and ready charts', async () => {
    for (const [state, expected] of [['loading', 'Loading CPU usage…'], ['empty', 'No data recorded.'], ['unavailable', 'Metrics unavailable.'], ['ready', 'Live chart']]) {
      await render(createElement(ChartCard, { title: 'CPU usage', state }, createElement('span', null, 'Live chart')))
      expect(container.querySelector('.forge-card-content').textContent).toContain(expected)
      expect(container.querySelector('.forge-chart-placeholder') === null).toBe(state === 'ready')
    }
    expect(chartState('loading', false)).toBe('loading')
    expect(chartState('unavailable', true)).toBe('unavailable')
    expect(chartState('live', false)).toBe('empty')
    expect(chartState('live', true)).toBe('ready')
    expect(chartState('fallback', true)).toBe('ready')
  })

  it('shows exact zero and units in chart tooltips without inventing missing measurements', async () => {
    await render(createElement(ChartTooltip, { active: false, payload: [] }))
    expect(container.textContent).toBe('')
    await render(createElement(ChartTooltip, { active: true, payload: [{ name: 'CPU', value: null }] }))
    expect(container.textContent).toBe('')
    await render(createElement(ChartTooltip, { active: true }))
    expect(container.textContent).toBe('')
    await render(createElement(ChartTooltip, { active: true, label: '12:00', payload: [
      { name: 'CPU', dataKey: 'cpu', value: 0, unit: '%', color: '#1f5f8b' },
      { name: 'Latency', value: 12, unit: ' ms', stroke: '#123456' },
      { name: 'Requests', value: 3 },
      { name: 'Memory', value: null },
    ] }))
    expect(container.textContent).toContain('12:00')
    expect(container.textContent).toContain('0%')
    expect(container.textContent).toContain('12 ms')
    expect(container.textContent).not.toContain('Memory')
    await render(createElement('svg', null, createElement(SeriesGradient, { id: 'test', color: '#1f5f8b' })))
    expect(container.querySelectorAll('stop')).toHaveLength(3)
  })

  it.each([
    ['running', 'text-emerald-200'], ['OutOfSync', 'text-amber-200'],
    ['crash_loop_back_off', 'text-rose-200'], ['progressing', 'text-cyan-200'],
    ['new_state', 'text-slate-300'], [undefined, 'text-slate-300'],
  ])('renders %s with its semantic status tone', async (status, tone) => {
    await render(createElement(StatusBadge, { status }))
    const badge = container.querySelector('.forge-status-badge')
    expect(badge.classList.contains(tone)).toBe(true)
    expect(badge.textContent).toBe(status || 'Unknown')
  })

  it('keeps table columns and both responsive presentations while loading and on empty results', async () => {
    await render(createElement(Table, { columns, data: [], loading: true, loadingLabel: 'Loading deployments…', label: 'Deployments' }))
    expect(container.querySelector('.forge-table').getAttribute('aria-busy')).toBe('true')
    expect(container.querySelectorAll('.forge-panel-loading')).toHaveLength(2)
    expect(container.querySelectorAll('.forge-table-scroll th')).toHaveLength(2)
    expect(container.querySelector('.forge-table-scroll').getAttribute('aria-label')).toBe('Deployments')
    await render(createElement(Table, { columns, data: [], emptyMessage: 'No deployments' }))
    expect(container.querySelectorAll('.forge-panel-empty')).toHaveLength(2)
    expect(container.querySelector('.forge-table').hasAttribute('aria-busy')).toBe(false)
    await render(createElement(Table, { columns: Array.from({ length: 6 }, (_, index) => ({ key: 'column-' + index, header: 'Column ' + index })), data: [{ id: 1, 'column-0': 'Checkout' }] }))
    expect(container.querySelector('.forge-table-scroll').dataset.wide).toBe('true')
    expect(container.querySelector('.forge-table-cards').textContent).toContain('Checkout')
    expect(container.querySelector('tbody').textContent).toContain('Checkout')
  })

  it('keeps user dashboard geometry stable and shows real projects only once loaded', async () => {
    let resolve
    const pending = new Promise(done => { resolve = done })
    vi.spyOn(api, 'get').mockReturnValue(pending)
    await render(createElement(UserDashboard, { user }))
    expect(container.querySelector('.stat-strip').getAttribute('aria-busy')).toBe('true')
    expect(container.querySelector('.user-dashboard-projects')).toBeNull()
    expect(container.querySelector('.dashboard-columns').children).toHaveLength(2)
    expect(container.textContent).not.toContain('No projects yet.')
    await act(async () => resolve({ data: { data: { total_projects: 1, downloads: 0, recent_projects: [{ id: 12, name: 'api', project_type: 'kubernetes', downloads: 0 }] } } }))
    expect(container.querySelector('.user-dashboard-projects a').getAttribute('href')).toBe('/app/projects/12/analysis')
    expect(container.querySelector('.stat-strip').hasAttribute('aria-busy')).toBe(false)
  })

  it('does not falsely report an all-zero admin platform during an outage', async () => {
    let reject
    const pending = new Promise((_, fail) => { reject = fail })
    vi.spyOn(api, 'get').mockReturnValue(pending)
    await render(createElement(AdminDashboard))
    expect(container.querySelector('.stat-strip').getAttribute('aria-busy')).toBe('true')
    expect(container.querySelectorAll('.forge-panel-loading').length).toBeGreaterThan(2)
    await act(async () => reject(new Error('API unavailable')))
    expect([...container.querySelectorAll('.dashboard-metric-value')].map(node => node.textContent)).toEqual(['—', '—', '—', '—'])
    expect(container.textContent).toContain('Account status unavailable.')
    expect(container.textContent).not.toContain('Every account is active')
  })
})
