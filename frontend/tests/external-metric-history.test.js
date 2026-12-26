// @vitest-environment happy-dom
import { act, createElement } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import ExternalProjectHistory from '../src/components/monitoring/ExternalProjectHistory'
import { trendSeries } from '../src/utils/externalMetricHistory'
import { api } from '../src/services/api'

const end = 1_800_000_000
const point = { timestamp: end - 5, pod_count: 3, ready_pods: 2, cpu_cores: 0, requests_per_minute: 120.5 }
const endpoint = '/monitoring/projects/7/external-history'
const data = (mode, flags = {}, points = []) => ({ data: { data: {
  mode, enabled: false, can_enable: false, window_end: end, interval_seconds: 300,
  window_seconds: 21600, points, ...flags,
} } })

describe('external metric trend series', () => {
  it('preserves zeros and gaps, selects the latest real reading per bucket, and limits the range', () => {
    const series = trendSeries([
      { timestamp: end - 630, cpu_cores: 5 },
      { timestamp: end - 620, cpu_cores: 0 },
      { timestamp: end - 629, cpu_cores: 3 },
      { timestamp: end - 5, cpu_cores: null },
      { timestamp: end - 10000, cpu_cores: 99 },
      { timestamp: end + 1, cpu_cores: 99 },
      { timestamp: 'invalid', cpu_cores: 99 },
    ], end, 60, ['cpu_cores'])
    expect(series).toHaveLength(12)
    expect(series.filter(row => row.cpu_cores != null).map(row => row.cpu_cores)).toEqual([0])
    expect(series.find(row => row.cpu_cores === 0).observedAt).toBe(end - 620)
    expect(series.find(row => row.observedAt === end - 5).cpu_cores).toBeNull()
    expect(series.some(row => row.observedAt === null && row.cpu_cores === null)).toBe(true)
    expect(trendSeries([], NaN, 60, ['cpu_cores'])).toEqual([])
    expect(trendSeries([], end, 360, ['cpu_cores'])).toHaveLength(72)
  })
})

describe('external metric history view', () => {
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

  async function render(projectId = '7') {
    await act(async () => root.render(createElement(ExternalProjectHistory, { key: projectId, projectId })))
  }

  async function click(label) {
    const button = [...container.querySelectorAll('button')].find(node => node.textContent.trim() === label)
    expect(button).toBeTruthy()
    await act(async () => button.click())
  }

  async function select(index, value) {
    const field = container.querySelectorAll('select')[index]
    await act(async () => {
      field.value = value
      field.dispatchEvent(new Event('change', { bubbles: true }))
    })
  }

  it('requires consent, displays actual trends and gaps, and clears history on opt-out', async () => {
    let state = data('disabled', { can_enable: true })
    const get = vi.spyOn(api, 'get').mockImplementation(async () => state)
    const post = vi.spyOn(api, 'post').mockImplementation(async () => {
      state = data('awaiting_data', { enabled: true })
      return state
    })
    const remove = vi.spyOn(api, 'delete').mockImplementation(async () => {
      state = data('disabled', { can_enable: true })
      return state
    })
    const confirm = vi.fn().mockReturnValue(false)
    vi.stubGlobal('confirm', confirm)
    await render()
    expect(get).toHaveBeenCalledWith(endpoint, expect.any(Object))
    expect(container.textContent).toContain('History retention is off')
    await click('Enable history')
    expect(post).not.toHaveBeenCalled()
    confirm.mockReturnValue(true)
    await click('Enable history')
    expect(post).toHaveBeenCalledWith(endpoint)
    expect(container.textContent).toContain('Waiting for the next report')

    state = data('live', { enabled: true }, [point])
    await click('Refresh history')
    expect(container.textContent).toContain('1 of 72 buckets have measurements')
    expect(container.querySelector('[aria-label="Pod readiness history chart"]')).toBeTruthy()
    expect(container.querySelector('tbody').textContent).toContain('23')
    await select(0, 'cpu')
    await select(1, '60')
    expect(container.textContent).toContain('1 of 12 buckets have measurements')
    expect(container.querySelector('tbody').textContent).toContain('0 cores')
    await select(0, 'requests')
    expect(container.querySelector('tbody').textContent).toContain('120.5 req/min')
    await select(0, 'latency')
    expect(container.textContent).toContain('No measurements recorded for this metric')
    await select(0, 'cpu')
    state = data('stale', { enabled: true }, [point])
    await click('Refresh history')
    expect(container.textContent).toContain('historical only')
    expect(container.querySelector('tbody').textContent).toContain('0 cores')
    expect(container.querySelectorAll('select')[1].value).toBe('60')
    confirm.mockReturnValue(false)
    await click('Disable history')
    expect(remove).not.toHaveBeenCalled()
    confirm.mockReturnValue(true)
    await click('Disable history')
    expect(remove).toHaveBeenCalledWith(endpoint)
    expect(container.querySelector('table')).toBeNull()
    expect(container.textContent).toContain('History retention is off')
  })

  it('keeps projects isolated and shows unavailable, paused and mutation failure states', async () => {
    const get = vi.spyOn(api, 'get').mockResolvedValue(data('stale', { enabled: true }, [point]))
    await render()
    expect(container.textContent).toContain('historical only')
    get.mockResolvedValue(data('monitoring_disabled', { enabled: true }, [point]))
    await render('8')
    expect(container.textContent).toContain('History is hidden')
    expect(container.querySelector('table')).toBeNull()
    get.mockRejectedValue(new Error('private upstream diagnostic'))
    await render('9')
    expect(container.textContent).toContain('External metric history is unavailable')
    expect(container.textContent).not.toContain('private upstream diagnostic')
    get.mockResolvedValue(data('disabled', { can_enable: true }))
    await click('Refresh history')
    vi.stubGlobal('confirm', vi.fn().mockReturnValue(true))
    const post = vi.spyOn(api, 'post').mockRejectedValue(new Error('private upstream diagnostic'))
    await click('Enable history')
    expect(post).toHaveBeenCalledWith('/monitoring/projects/9/external-history')
    expect(container.querySelector('[role="alert"]').textContent).toContain('Could not update external history retention')
    expect(container.textContent).not.toContain('private upstream diagnostic')
  })
})
