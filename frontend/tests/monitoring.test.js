// @vitest-environment happy-dom
import { act, createElement } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import Monitoring from '../src/pages/Monitoring'
import { api } from '../src/services/api'
import { chartState, mergeMetricSeries } from '../src/utils/metricSeries'
import { later, refused, response, setUpPage, switchTab, unreachable } from './page'

const at = '2026-12-25T00:00:00Z'
const alertId = 'a'.repeat(64)
const projects = [{ id: 1, name: 'Checkout', environment: 'prod' }, { id: 2, name: 'Billing', environment: 'dev' }]
const measured = (value) => ({ mode: 'prometheus', data: [{ timestamp: at, value }] })
const live = {
  mode: 'argocd_api',
  observed_at: at,
  application: { health_status: 'Degraded', sync_status: 'OutOfSync', last_synced_revision: 'b'.repeat(40), destination_namespace: 'checkout', failure_reason: 'The last sync failed.' },
  resources: [{ kind: 'Deployment', name: 'checkout-api', namespace: 'checkout', sync_status: 'Synced', health_status: 'Progressing' }],
  metrics: { cpu_cores: measured(0.25), memory_mib: { mode: 'empty', data: [] } },
  http_metrics_mode: 'prometheus',
  http_metrics: { requests_per_minute: measured(0), p95_latency_ms: measured(48.5) },
  alerts_mode: 'prometheus',
  alerts: [{ id: alertId, name: 'Replica unavailable', severity: 'warning', service: 'checkout', summary: '1 of 2 ready', active_at: at }, { name: 'Not verified' }],
}

describe('Monitoring page', () => {
  const page = setUpPage()
  let answers, get

  beforeEach(() => {
    answers = {
      '/projects': projects,
      '/monitoring/projects/1': live,
      '/monitoring/projects/2': { mode: 'not_connected' },
      '/monitoring/projects/1/incidents': [],
      '/monitoring/projects/2/incidents': [],
    }
    get = vi.spyOn(api, 'get').mockImplementation(async (path) => {
      const answer = answers[path] ?? { mode: 'not_connected' }
      if (answer instanceof Error) throw answer
      return response(answer)
    })
    vi.stubGlobal('confirm', vi.fn(() => true))
  })

  const open = (user, path) => page.show(createElement(Monitoring, { user }), path)
  const values = (label) => page.texts(`[aria-label="${label}"] .dashboard-metric-value`)
  const requests = (path) => get.mock.calls.filter(([called]) => called === path).length
  const card = (title) => page.all('.forge-chart-card').find((node) => node.textContent.startsWith(title)).textContent

  describe('of a project', () => {
    it('shows health, resources and measurements of the chosen project only', async () => {
      await open()
      expect(page.texts('select[aria-label="Project"] option')).toEqual(['Checkout (Production)', 'Billing (Development)'])
      expect(values('Deployment health')).toEqual(['Degraded', 'Out of sync', '2', 'b'.repeat(12)])
      expect(page.find('.notice').textContent).toBe('The last sync failed.')
      expect(page.find('[aria-label="Deployed resources"] tbody').textContent).toBe('Deploymentcheckout-apiSyncedProgressing')
      expect(values('CPU, memory and restarts')).toEqual(['0.25 cores', '—', '—'])
      expect(card('Memory usage')).toContain('No measurements yet.')
      expect(card('Container restarts')).toContain('These numbers cannot be read right now.')
      expect(values('Requests and response times')).toEqual(['0 per minute', '—', '48.5 ms'])
      expect(page.text()).toContain('Refreshes every 30 seconds.')
      expect(requests('/monitoring/overview')).toBe(0)
      await page.choose('select[aria-label="Project"]', '2')
      expect(page.address()).toBe('/?project=2')
      expect(page.text()).not.toContain('checkout-api')
      expect(page.text()).toContain('Billing is not registered in GitOps yet.')
      expect(page.control('Open GitOps').getAttribute('href')).toBe('/app/gitops?project=2')
      expect(page.control('Ask OpsMind').getAttribute('href')).toBe('/app/opsmind?project=2&source=diagnosis')
    })

    it('only speaks of an own cluster where the server runs no apps', async () => {
      answers['/projects'] = answers['/projects'].map((project) => ({ ...project, can_deploy: false }))
      answers['/monitoring/projects/1'] = { mode: 'not_connected' }
      await open()
      expect(page.text()).not.toContain('GitOps')
      expect(page.text()).toContain('For a project that runs in your own cluster')
    })

    it('says what is missing for the numbers of the application', async () => {
      answers['/monitoring/projects/1'] = { mode: 'argocd_api', http_metrics_mode: 'disabled' }
      await open()
      expect(page.text()).toContain('Your application does not report these yet.')
      expect(page.text()).toContain('Argo CD has not reported any resources yet.')
      expect(values('Deployment health')).toEqual(['Unknown', 'Unknown', '—', 'None yet'])
    })

    it.each([
      [{ mode: 'unavailable' }, 'OpsForge cannot reach Argo CD right now. Try again in a moment.'],
      [refused('SERVICE_UNAVAILABLE', 503), 'cannot reach'],
      [unreachable(), 'The live data of this project could not be loaded. Check your connection, then try again.'],
    ])('explains a failure and tries again %#', async (failure, text) => {
      answers['/monitoring/projects/1'] = failure
      await open()
      expect(page.find('[role="alert"]').textContent).toContain(text)
      expect(page.text()).not.toContain('private diagnostic')
      answers['/monitoring/projects/1'] = live
      await page.press('Retry')
      expect(page.find('[role="alert"]')).toBeNull()
      expect(page.text()).toContain('checkout-api')
    })

    it('keeps the last answer when a refresh fails and says how old it is', async () => {
      vi.useFakeTimers()
      await open()
      answers['/monitoring/projects/1'] = unreachable()
      await act(async () => vi.advanceTimersByTimeAsync(30_000))
      expect(page.find('[role="alert"]').textContent).toContain('Everything below is from')
      expect(page.text()).toContain('checkout-api')
    })

    it('asks for nothing in a hidden tab, and at once when it is shown again', async () => {
      vi.useFakeTimers()
      await open()
      await act(async () => vi.advanceTimersByTimeAsync(30_000))
      expect(requests('/monitoring/projects/1')).toBe(2)
      await switchTab(true)
      await act(async () => vi.advanceTimersByTimeAsync(600_000))
      expect(requests('/monitoring/projects/1')).toBe(2)
      await switchTab(false)
      expect(requests('/monitoring/projects/1')).toBe(3)
      await act(async () => vi.advanceTimersByTimeAsync(30_000))
      expect(requests('/monitoring/projects/1')).toBe(4)
    })

    it('does not ask early after a short look at another tab', async () => {
      vi.useFakeTimers()
      await open()
      await switchTab(true)
      await act(async () => vi.advanceTimersByTimeAsync(10_000))
      await switchTab(false)
      expect(requests('/monitoring/projects/1')).toBe(1)
      await act(async () => vi.advanceTimersByTimeAsync(20_000))
      expect(requests('/monitoring/projects/1')).toBe(2)
    })

    it('respects a project that is not to be monitored', async () => {
      answers['/monitoring/projects/1'] = { mode: 'disabled' }
      await open()
      expect(page.text()).toContain('Monitoring is switched off for Checkout.')
      expect(page.control('Open projects').getAttribute('href')).toBe('/app/projects')
      expect(requests('/monitoring/projects/1/workloads')).toBe(0)
      expect(page.control('Collect evidence')).toBeUndefined()
    })

    it('shows each part once, however often it is reloaded', async () => {
      await open()
      await page.press('Reload')
      await page.press('Reload')
      const titles = page.texts('h2')
      expect(titles).toContain('External deployment monitoring')
      expect(titles).toHaveLength(new Set(titles).size)
      expect(requests('/monitoring/projects/1')).toBe(3)
      // One request each time. A leftover copy would keep asking as well.
      expect(requests('/monitoring/projects/1/external-connection')).toBe(3)
      expect(requests('/monitoring/projects/1/workloads')).toBe(3)
      expect(requests('/monitoring/projects/1/incidents')).toBe(3)
    })

    it('keeps the page while it is reloaded', async () => {
      await open()
      const again = later({ ...live, application: { ...live.application, health_status: 'Healthy' } })
      get.mockImplementation((path) => (path === '/monitoring/projects/1' ? again.promise : Promise.resolve(response([]))))
      await page.press('Reload')
      expect(values('Deployment health')[0]).toBe('Degraded')
      await again.arrive()
      expect(values('Deployment health')[0]).toBe('Healthy')
    })

    it('shows the external part once the own data of the project is there', async () => {
      const first = later(live)
      const answers = { '/monitoring/projects/1': first.promise, '/projects': Promise.resolve(response(projects)) }
      get.mockImplementation((path) => answers[path] ?? Promise.resolve(response([])))
      await open()
      expect(page.find('.stat-strip').getAttribute('aria-busy')).toBe('true')
      expect(page.text()).not.toContain('External deployment monitoring')
      await first.arrive()
      expect(page.text()).toContain('External deployment monitoring')
    })

    it('offers a first project to an account without one', async () => {
      answers['/projects'] = []
      await open()
      expect(page.text()).toContain('No projects yet.')
      expect(page.control('Reload')).toBeUndefined()
      expect(get).toHaveBeenCalledTimes(1)
    })

    it('says when a linked project does not exist or the list cannot be read', async () => {
      await open(undefined, '/?project=99')
      expect(page.text()).toContain('This project does not exist any more, or it belongs to another account.')
      answers['/projects'] = unreachable()
      await open()
      expect(page.find('[role="alert"]').textContent).toBe('The projects could not be loaded. Check your connection, then try again.')
    })
  })

  describe('workloads', () => {
    it('lists replicas and pods as Kubernetes reports them', async () => {
      answers['/monitoring/projects/1/workloads'] = {
        mode: 'live', truncated: true,
        pods: [{ name: 'checkout-1', state: 'CrashLoopBackOff', ready: false, restarts: 3 }, { name: 'checkout-2', state: 'Running', ready: true }],
        controllers: [{ id: 'Deployment/checkout', name: 'checkout', kind: 'Deployment', desired: 2, ready: 1, state: 'Unavailable replicas' }],
      }
      await open()
      expect(page.texts('[aria-label="Pods"] tbody tr')).toEqual(['checkout-1CrashLoopBackOffNo3', 'checkout-2RunningYes—'])
      expect(page.texts('[aria-label="Deployments and StatefulSets"] tbody td')).toEqual(['Deployment', 'checkout', 'Unavailable replicas', '2', '1', '—'])
      expect(page.text()).toContain('Only the first 200 of each kind are listed.')
    })

    it('tells an unreadable cluster from an empty one', async () => {
      answers['/monitoring/projects/1/workloads'] = unreachable()
      await open()
      expect(page.text()).toContain('The pods cannot be read from the cluster right now.')
      answers['/monitoring/projects/1/workloads'] = { mode: 'live' }
      await open(undefined, '/?project=1')
      expect(page.text()).toContain('Kubernetes reports no pods for this project.')
    })

    it('are left out while there is nothing to say about them', async () => {
      await open(undefined, '/?project=2')
      expect(page.text()).not.toContain('Workloads')
    })
  })

  describe('alerts and incidents', () => {
    const recorded = { id: 9, title: 'Replica unavailable', affected_service: 'checkout', source: 'alert', severity: 'medium', status: 'open', created_at: at }

    it('records a firing alert once, after asking', async () => {
      const post = vi.spyOn(api, 'post').mockResolvedValue(response(recorded))
      vi.mocked(confirm).mockReturnValueOnce(false)
      await open()
      expect(page.text()).toContain('No incidents recorded for this project.')
      const [first, second] = page.all('[aria-label="Active alerts"] button')
      expect(second.disabled).toBe(true)
      await page.click(first)
      expect(confirm.mock.calls[0][0]).toContain('Record “Replica unavailable” as an incident?')
      expect(post).not.toHaveBeenCalled()
      await page.click(first)
      expect(post).toHaveBeenCalledWith(`/monitoring/projects/1/alerts/${alertId}/incident`)
      expect(page.text()).toContain('Incident recorded. Nothing was restarted or changed.')
      await page.click(first)
      expect(page.texts('[aria-label="Incident history"] tbody tr')).toHaveLength(1)
      expect(page.find('[aria-label="Incident history"] tbody').textContent).toContain('Replica unavailablecheckout')
      await page.choose('select[aria-label="Project"]', '2')
      expect(page.text()).not.toContain('Replica unavailable')
    })

    it('reports what did not work', async () => {
      vi.spyOn(api, 'post').mockRejectedValue(unreachable())
      answers['/monitoring/projects/1/incidents'] = unreachable()
      await open()
      expect(page.find('[role="alert"]').textContent).toBe('The recorded incidents could not be loaded. Check your connection, then try again.')
      await page.click(page.find('[aria-label="Active alerts"] button'))
      expect(page.texts('[role="alert"]')).toContain('The alert could not be recorded. Reload to check whether it is still firing.')
      expect(page.text()).not.toContain('private diagnostic')
    })

    it('does not call unreadable alerts quiet', async () => {
      answers['/monitoring/projects/1'] = { ...live, alerts_mode: 'unavailable', alerts: [] }
      await open()
      expect(page.text()).toContain('Alerts cannot be read right now.')
      expect(page.text()).not.toContain('No alert is firing.')
    })
  })

  describe('investigation evidence', () => {
    const packet = {
      mode: 'observed', observed_at: at,
      deployment: { health_status: 'Degraded', operation_phase: 'Failed', failure_reason: 'Sync failed', last_synced_revision: 'c'.repeat(40) },
      alerts: { mode: 'prometheus', observed_count: 1, items: [{ name: 'ReplicaUnavailable', severity: 'warning', service: 'api' }] },
      logs: { mode: 'loki', observed_count: 5, error_count: 1, items: [{ timestamp: at, severity: 'ERROR', service: 'api', pod: 'api-1' }] },
      incidents: [{ id: 3, title: 'Slow checkout', status: 'open', severity: 'high' }],
    }

    it('is collected only on request', async () => {
      answers['/monitoring/projects/1/evidence'] = packet
      await open()
      expect(requests('/monitoring/projects/1/evidence')).toBe(0)
      await page.press('Collect evidence')
      expect(page.text()).toContain('it is not a verified root cause')
      expect(page.find('[aria-label="Firing alerts"] tbody').textContent).toContain('ReplicaUnavailable')
      expect(page.find('[aria-label="Error lines"] tbody').textContent).toContain('api-1')
      expect(page.find('[aria-label="Recent incidents"] tbody').textContent).toContain('Slow checkout')
      expect(page.text()).toContain('Last synced commit' + 'c'.repeat(12))
      expect(page.all('[aria-label="Go on with this project"] a').map((node) => node.getAttribute('href'))).toEqual(['gitops', 'logs', 'incidents', 'opsmind'].map((name) => `/app/${name}?project=1`))
    })

    it('says what is not known', async () => {
      answers['/monitoring/projects/1/evidence'] = { mode: 'unavailable', deployment: {}, alerts: {}, logs: {} }
      await open()
      await page.press('Collect evidence')
      expect(page.text()).toContain('The cluster gave no live evidence for this project.')
      expect(page.text()).toContain('Deployment healthNot available')
      expect(page.text()).toContain('Logs cannot be read right now.')
      expect(page.text()).toContain('No recent incidents.')
    })

    it('reports a failure without internals', async () => {
      answers['/monitoring/projects/1/evidence'] = unreachable()
      await open()
      await page.press('Collect evidence')
      expect(page.find('[role="alert"]').textContent).toBe('The evidence could not be collected. Try again in a moment.')
    })
  })

  describe('of the cluster, for admins', () => {
    const admin = { role: 'ADMIN' }

    it('shows the numbers and tells failed from missing measurements', async () => {
      Object.assign(answers, {
        '/monitoring/overview': { mode: 'prometheus', cpu_usage: 41, memory_usage: null, request_rate: 0, active_alerts: 2, pod_restarts: 1 },
        '/monitoring/cpu': measured(41),
        '/monitoring/memory': { mode: 'empty', data: [] },
        '/monitoring/latency': { mode: 'unavailable', data: [] },
      })
      await open(admin)
      expect(values('Cluster summary')).toEqual(['41%', '—', '0', '2', '1'])
      expect(card('CPU usage')).not.toContain('No measurements yet.')
      expect(card('Memory usage')).toContain('No measurements yet.')
      expect(card('API response time')).toContain('These numbers cannot be read right now.')
    })

    it('draws one unbroken line per chart, although every answer has its own clock times', async () => {
      vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockReturnValue({ width: 600, height: 300 })
      const measuredFrom = (millisecond) => ({ mode: 'prometheus', data: [0, 5, 10].map((minute) => ({ timestamp: new Date(Date.UTC(2026, 0, 1, 12, minute, 0, millisecond)).toISOString(), value: 40 + minute })) })
      Object.assign(answers, { '/monitoring/overview': { mode: 'prometheus' }, '/monitoring/cpu': measuredFrom(1), '/monitoring/error-rate': measuredFrom(2) })
      await open(admin)
      const lines = page.all('.recharts-area-curve').map((line) => line.getAttribute('d'))
      expect(lines).toHaveLength(2)
      for (const line of lines) expect(line).toMatch(/^M[\d.,]+L[\d.,]+L[\d.,]+$/)
      const fills = page.all('linearGradient').map((fill) => fill.id)
      expect(new Set(fills).size).toBe(2)
    })

    it.each([
      [{ mode: 'disabled' }, 'Prometheus is not connected to this server, so there are no cluster metrics to show.'],
      [{ mode: 'mock' }, 'These are sample numbers.'],
      [{ mode: 'unavailable' }, 'OpsForge cannot reach Prometheus right now.'],
      [unreachable(), 'The cluster metrics could not be loaded.'],
    ])('explains the state %#', async (overview, text) => {
      answers['/monitoring/overview'] = overview
      await open(admin)
      expect(page.text()).toContain(text)
      expect(page.text()).not.toContain('private diagnostic')
    })

    it('also shows every project, without links to pages that admins cannot open', async () => {
      await open(admin)
      await page.press('Projects')
      expect(page.text()).toContain('checkout-api')
      expect(page.control('Ask OpsMind')).toBeUndefined()
      expect(page.find('[aria-label="Go on with this project"]')).toBeNull()
      await page.choose('select[aria-label="Project"]', '2')
      expect(page.text()).toContain('Billing is not registered in GitOps yet.')
      expect(page.control('Open GitOps')).toBeUndefined()
    })
  })

  it('puts measurements in order of time and invents none', () => {
    const later = '2026-12-25T01:00:00Z'
    const rows = mergeMetricSeries({ cpu: [{ timestamp: later, value: 0 }, { timestamp: at, value: 24 }], memory: [{ timestamp: later, value: 63 }] })
    expect(rows).toEqual([{ time: expect.any(String), cpu: 24 }, { time: expect.any(String), cpu: 0, memory: 63 }])
    expect(mergeMetricSeries({ cpu: [{ timestamp: 'invalid', value: 5 }, { timestamp: at }], memory: null })).toEqual([{ time: expect.any(String), cpu: null }])
    expect(['loading', 'unavailable', 'prometheus'].map((mode) => chartState(mode, false))).toEqual(['loading', 'unavailable', 'empty'])
  })
})
