// @vitest-environment happy-dom
import { act, createElement } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import ExternalProjectAlerts from '../src/components/monitoring/ExternalProjectAlerts'
import ExternalProjectHistory from '../src/components/monitoring/ExternalProjectHistory'
import ExternalProjectTelemetry from '../src/components/monitoring/ExternalProjectTelemetry'
import { api } from '../src/services/api'
import { trendSeries } from '../src/utils/externalMetricHistory'
import { response, setUpPage, stubStorage, unreachable } from './page'

const base = '/monitoring/projects/7'
const receivedAt = '2026-12-25T09:00:00Z'
const report = { ready_pods: 2, pod_count: 3, container_restarts: 4, cpu_cores: 0.3, memory_mib: 200, requests_per_minute: 120.5, error_rate_percent: 2.5, p95_latency_ms: 0 }
const alert = { id: 'a'.repeat(64), title: '1 of 3 pods ready', summary: 'The cause is not verified.', severity: 'medium' }
const end = 1_800_000_000
const point = { timestamp: end - 5, pod_count: 3, ready_pods: 2, cpu_cores: 0, requests_per_minute: 120.5 }

describe('a reporter outside OpsForge', () => {
  const page = setUpPage()
  let states
  beforeEach(() => {
    states = { connection: { mode: 'not_connected' }, alerts: { mode: 'awaiting_data' }, history: { mode: 'disabled' } }
    vi.spyOn(api, 'get').mockImplementation(async (path) => {
      const state = states[path.split('-').at(-1)]
      if (state instanceof Error) throw state
      return response(state)
    })
    vi.stubGlobal('confirm', vi.fn(() => true))
    stubStorage()
  })
  const values = (label) => page.texts(`[aria-label="${label}"] .dashboard-metric-value`)

  describe('connection', () => {
    const open = (properties) => page.show(createElement(ExternalProjectTelemetry, { projectId: 7, ...properties }))

    it('shows a new token once, replaces it and disconnects, each after asking', async () => {
      const token = ['write', 'only', 'example'].join('-')
      const writeText = vi.spyOn(navigator.clipboard, 'writeText').mockRejectedValueOnce(new Error('denied')).mockResolvedValue()
      const post = vi.spyOn(api, 'post').mockImplementation(async () => { states.connection = { mode: 'awaiting_data' }; return response({ token }) })
      const remove = vi.spyOn(api, 'delete').mockImplementation(async () => { states.connection = { mode: 'not_connected' }; return response({}) })
      await open()
      await page.press('Connect your cluster')
      expect(confirm).not.toHaveBeenCalled()
      expect(post).toHaveBeenCalledWith(`${base}/external-connection`)
      expect(page.text()).toContain('Waiting for the first report')
      expect(page.find('[aria-label="Reporter token"]').textContent).toBe(token)
      // This test runs at an address that no cluster can report to.
      expect(page.text()).toContain('A cluster can only report to an address that starts with https.')
      expect(page.find('pre')).toBeNull()
      await page.press('Copy token')
      expect(page.text()).toContain('did not allow copying')
      await page.press('Copy token')
      expect(writeText).toHaveBeenLastCalledWith(token)
      expect(page.control('Token copied')).toBeDefined()
      await page.press('Hide command')
      expect(page.text()).not.toContain(token)
      vi.mocked(confirm).mockReturnValueOnce(false)
      await page.press('Create new token')
      expect(post).toHaveBeenCalledTimes(1)
      await page.press('Create new token')
      expect(confirm.mock.calls[1][0]).toContain('The current reporter stops working until it gets the new token.')
      expect(post).toHaveBeenCalledTimes(2)
      await page.press('Disconnect reporter')
      expect(remove).toHaveBeenCalledWith(`${base}/external-connection`)
      expect(page.text()).toContain('Not connected')
      expect(page.text()).not.toContain(token)
    })

    it('gives the command that installs the reporter, and the one that removes it', async () => {
      vi.spyOn(api.defaults, 'baseURL', 'get').mockReturnValue('https://opsforge.example/api')
      vi.spyOn(api, 'post').mockImplementation(async () => { states.connection = { mode: 'awaiting_data', namespace: 'shop-dev' }; return response({ token: 'example-token' }) })
      vi.spyOn(api, 'delete').mockImplementation(async () => { states.connection = { mode: 'not_connected', namespace: 'shop-dev' }; return response({}) })
      states.connection = { mode: 'not_connected', namespace: 'shop-dev' }
      await open()
      await page.press('Connect your cluster')
      const namespace = () => page.find('input')
      expect(namespace().value).toBe('shop-dev')
      await page.type(namespace(), 'my-shop ')
      const command = page.find('pre').textContent
      expect(command.split('\n').slice(0, 2)).toEqual([
        "(printf 'Token: '; read -rs token; echo",
        'kubectl apply -f - <<YAML && kubectl apply -f https://opsforge.example/api/monitoring/reporter/my-shop.yaml',
      ])
      expect(command).toContain('  namespace: my-shop\nstringData:\n  token: "$token"\n  url: https://opsforge.example/api/monitoring/external/7/snapshots\n')
      // The command asks for it, so that it does not stay in the history of the terminal.
      expect(command).not.toContain('example-token')
      expect(page.find('[aria-label="Reporter token"]').textContent).toBe('example-token')
      expect(page.control('Read what it installs').getAttribute('href')).toBe('https://opsforge.example/api/monitoring/reporter/my-shop.yaml')
      await page.type(namespace(), 'My shop; ls')
      expect(page.find('pre')).toBeNull()
      expect(page.text()).toContain('Small letters, digits and hyphens')
      await page.press('Disconnect reporter')
      expect(page.find('pre').textContent).toBe('kubectl -n my-shop delete deployment,configmap,secret,rolebinding,role,serviceaccount opsforge-reporter')
      await page.press('Done')
      expect(page.find('pre')).toBeNull()
      expect(page.control('Connect your cluster')).toBeDefined()
    })

    it('suggests the namespace of the project when the one in the cluster is not known', async () => {
      vi.spyOn(api, 'delete').mockResolvedValue(response({}))
      states.connection = { mode: 'awaiting_data', namespace: 'shop-dev' }
      await open()
      await page.press('Disconnect reporter')
      expect(page.find('input').value).toBe('shop-dev')
    })

    it.each([
      [{ workload_count: 3, ready_workloads: 1 }, ['2 of 3 parts without a ready pod']],
      [{ workload_count: 2, ready_workloads: 2 }, []],
      [{}, []],
    ])('says how many parts of the app do not run (%o)', async (parts, texts) => {
      states.connection = { mode: 'live', snapshot: { ...report, ...parts } }
      await open()
      expect(page.texts('[aria-label="Reported workload"] .dashboard-metric-detail')).toEqual(texts)
    })

    it('shows the reported numbers, with a dash where one is missing', async () => {
      states.connection = { mode: 'live', snapshot: report, received_at: receivedAt }
      await open()
      expect(page.text()).toContain('Receiving reports')
      expect(values('Reported workload')).toEqual(['2/3', '4', '0.3 cores', '200 MiB'])
      expect(values('Reported requests')).toEqual(['120.5 per minute', '2.5%', '0 ms'])
      expect(page.text()).toContain('Last report')
      expect(page.control('External logs').getAttribute('href')).toBe('/app/logs/external/7')
      states.connection = { mode: 'live', snapshot: { ready_pods: 1, pod_count: 1 } }
      await page.show(createElement(ExternalProjectTelemetry, { projectId: 7, linked: false }), '/admin')
      expect(values('Reported workload')).toEqual(['1/1', '—', '—', '—'])
      expect(page.control('External logs')).toBeUndefined()
    })

    it('hides numbers that are too old', async () => {
      states.connection = { mode: 'stale', snapshot: report, received_at: receivedAt }
      await open()
      expect(page.text()).toContain('No recent report')
      expect(page.text()).toContain('so the current numbers are not known')
      expect(values('Reported workload')).toEqual([])
    })

    it('says what is wrong without internals', async () => {
      states.connection = unreachable()
      await open()
      expect(page.text()).toContain('Not available right now')
      expect(page.find('button')).toBeNull()
      states.connection = { mode: 'not_connected' }
      vi.spyOn(api, 'post').mockRejectedValue(unreachable())
      await page.show(createElement(ExternalProjectTelemetry, { projectId: 7 }), '/again')
      await page.press('Connect your cluster')
      expect(page.find('[role="alert"]').textContent).toBe('The connection could not be changed. Try again in a moment.')
      expect(page.text()).not.toContain('private diagnostic')
    })
  })

  describe('alerts', () => {
    const open = (properties) => page.show(createElement(ExternalProjectAlerts, { projectId: 7, reload: 0, ...properties }), `/${JSON.stringify(properties || {})}`)

    it('records one as an incident only after asking', async () => {
      const post = vi.spyOn(api, 'post').mockRejectedValueOnce(unreachable()).mockResolvedValue(response({ id: 83 }))
      states.alerts = { mode: 'live', received_at: receivedAt, items: [alert] }
      await open()
      expect(page.find('article').textContent).toContain('1 of 3 pods readyMediumThe cause is not verified.')
      vi.mocked(confirm).mockReturnValueOnce(false)
      await page.press('Record incident')
      expect(post).not.toHaveBeenCalled()
      await page.press('Record incident')
      expect(page.find('[role="alert"]').textContent).toBe('The incident could not be recorded. Check the latest report, then try again.')
      await page.press('Record incident')
      expect(post).toHaveBeenLastCalledWith(`${base}/external-alerts/${alert.id}/incident`)
      expect(page.find('.notice').textContent).toBe('Incident recorded. Nothing was restarted or changed. Open incidents')
      expect(page.find('.notice a').getAttribute('href')).toBe('/app/incidents?project=7')
    })

    it('does not send admins to a page they cannot open', async () => {
      vi.spyOn(api, 'post').mockResolvedValue(response({}))
      states.alerts = { mode: 'live', items: [alert] }
      await open({ linked: false })
      await page.press('Record incident')
      expect(page.find('.notice').textContent).toBe('Incident recorded. Nothing was restarted or changed.')
    })

    it.each([
      [{ mode: 'awaiting_data' }, 'Waiting for the first report.'],
      [{ mode: 'live', items: [] }, 'The reporter says that all pods are ready.'],
      [{ mode: 'stale', items: [alert] }, 'The last report is too old, so the current state is not known.'],
      [unreachable(), 'The alerts cannot be read right now.'],
    ])('explains an empty list %#', async (state, text) => {
      states.alerts = state
      await open()
      expect(page.text()).toContain(text)
      expect(page.find('article')).toBeNull()
    })
  })

  describe('history', () => {
    const open = (project = 7) => page.show(createElement(ExternalProjectHistory, { projectId: project }), `/${project}`)
    const history = (mode, more) => ({ mode, enabled: true, can_enable: false, window_end: end, points: [point], ...more })
    const choose = async (index, value) => page.choose(`#${CSS.escape(page.all('select')[index].id)}`, value)

    it('starts and ends only after asking', async () => {
      const post = vi.spyOn(api, 'post').mockImplementation(async () => response(history('awaiting_data', { points: [] })))
      const remove = vi.spyOn(api, 'delete').mockImplementation(async () => response({ mode: 'disabled', can_enable: true }))
      states.history = { mode: 'disabled', can_enable: true }
      vi.mocked(confirm).mockReturnValueOnce(false)
      await open()
      expect(page.text()).toContain('The history is switched off. Only the latest report is kept.')
      await page.press('Switch on history')
      expect(post).not.toHaveBeenCalled()
      await page.press('Switch on history')
      expect(post).toHaveBeenCalledWith(`${base}/external-history`)
      expect(page.text()).toContain('Waiting for the next report. Earlier reports are not added.')
      await page.press('Switch off history')
      expect(confirm.mock.calls[2][0]).toContain('The numbers kept so far are deleted.')
      expect(remove).toHaveBeenCalledWith(`${base}/external-history`)
      expect(page.control('Switch off history')).toBeUndefined()
    })

    it('shows the chosen metric and period, also after a refresh', async () => {
      states.history = history('live')
      await open()
      expect(page.text()).toContain('1 of 72 five-minute steps have a report.')
      expect(page.find('[role="img"]').getAttribute('aria-label')).toBe('Pods over time')
      expect(page.find('tbody').textContent).toMatch(/23$/)
      await choose(0, 'cpu')
      await choose(1, '60')
      expect(page.text()).toContain('1 of 12 five-minute steps have a report.')
      expect(page.find('tbody').textContent).toContain('0 cores')
      states.history = history('stale')
      await page.press('Refresh history')
      expect(page.text()).toContain('There is no recent report. These are earlier numbers.')
      expect(page.all('select').map((node) => node.value)).toEqual(['cpu', '60'])
      expect(page.find('tbody').textContent).toContain('0 cores')
      await choose(0, 'latency')
      expect(page.text()).toContain('The reporter sent no value for this in the chosen period.')
    })

    it('hides the numbers of a project that is not monitored', async () => {
      states.history = history('monitoring_disabled')
      await open()
      expect(page.text()).toContain('Monitoring is switched off for this project, so its history is hidden.')
      expect(page.find('table')).toBeNull()
    })

    it('explains failures without internals', async () => {
      states.history = unreachable()
      await open()
      expect(page.find('[role="alert"]').textContent).toBe('The history could not be loaded. Check your connection, then try again.')
      states.history = { mode: 'disabled', can_enable: true }
      await page.press('Retry')
      vi.spyOn(api, 'post').mockRejectedValue(unreachable())
      await page.press('Switch on history')
      expect(page.find('[role="alert"]').textContent).toBe('The history setting could not be changed. Try again in a moment.')
      expect(page.text()).not.toContain('private diagnostic')
    })

    it('keeps gaps and real zeros and takes the last report of each step', () => {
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
      expect(series.filter((row) => row.cpu_cores != null).map((row) => row.cpu_cores)).toEqual([0])
      expect(series.find((row) => row.cpu_cores === 0).observedAt).toBe(end - 620)
      expect(series.find((row) => row.observedAt === end - 5).cpu_cores).toBeNull()
      expect(series.some((row) => row.observedAt === null && row.cpu_cores === null)).toBe(true)
      expect(trendSeries([], NaN, 60, ['cpu_cores'])).toEqual([])
      expect(trendSeries([], end, 360, ['cpu_cores'])).toHaveLength(72)
    })
  })

  it('asks again every 30 seconds and keeps the last answer when that fails', async () => {
    vi.useFakeTimers()
    states.alerts = { mode: 'live', items: [alert] }
    await page.show(createElement(ExternalProjectAlerts, { projectId: 7, reload: 0 }))
    states.alerts = { mode: 'live', items: [] }
    await act(async () => vi.advanceTimersByTimeAsync(30_000))
    expect(page.text()).toContain('The reporter says that all pods are ready.')
    states.alerts = unreachable()
    await act(async () => vi.advanceTimersByTimeAsync(30_000))
    expect(page.text()).toContain('The alerts cannot be read right now.')
  })
})
