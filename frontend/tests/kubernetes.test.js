// @vitest-environment happy-dom
import { createElement } from 'react'
import { describe, expect, it, vi } from 'vitest'
import { WorkloadMap } from '../src/components/ui/WorkloadMap'
import Kubernetes from '../src/pages/Kubernetes'
import { api } from '../src/services/api'
import { podTone, workloadCounts } from '../src/utils/workloadStatus'
import { refused, response, setUpPage, unreachable } from './page'

// The real one needs WebGL. Its meshes are tested in workload-scene.test.js.
let sceneFails = false
vi.mock('../src/components/ui/WorkloadScene', () => ({
  default: function Scene({ pods: shown, onSelect }) {
    if (sceneFails) throw new Error('private diagnostic')
    return createElement('button', { id: 'scene', onClick: () => onSelect(shown[1]) }, `${shown.length} in 3D`)
  },
}))

const pods = [
  { name: 'api', namespace: 'shop', node: 'worker-a', status: 'Running', ready: '1/1', restarts: 0, age: '3d' },
  { name: 'worker', namespace: 'shop', status: 'CrashLoopBackOff', restarts: 7 },
  { name: 'cache', namespace: 'shared', status: 'Pending', restarts: 1 },
]
const projects = [
  { id: 2, name: 'Shop', namespace: 'shop' },
  { id: 3, name: 'Old', namespace: 'shared' },
  { id: 4, name: 'Older', namespace: 'shared' },
]

describe('Kubernetes page', () => {
  const page = setUpPage()

  function serve(answers = {}) {
    const all = { '/projects': projects, '/kubernetes/pods': { items: pods }, ...answers }
    return vi.spyOn(api, 'get').mockImplementation(async (path) => {
      const answer = all[path] ?? { items: [] }
      if (answer instanceof Error) throw answer
      return response(answer)
    })
  }
  const open = () => page.show(createElement(Kubernetes))
  const numbers = () => page.texts('.stat-strip .dashboard-metric-value')

  it('shows what runs in the cluster, by project', async () => {
    serve({ '/kubernetes/services': { items: [{}, {}] } })
    await open()
    expect(numbers()).toEqual(['3', '0', '2', '0', '0', '0'])
    expect(page.texts('[aria-label="Pods"] tbody tr')).toHaveLength(3)
    expect(page.find('[aria-label="Pods"] tbody tr').textContent).toContain('apiShopRunning1/103d')
    expect(page.texts('.workload-tile')).toEqual(['Shop, apiRunning', 'Shop, workerCrashLoopBackOff', 'shared, cachePending'])
    expect(page.control('Ask OpsMind').getAttribute('href')).toBe('/app/opsmind?source=kubernetes')
  })

  it('opens the logs and events of a pod, and refuses those of another namespace', async () => {
    const get = serve({
      '/kubernetes/pods/api/logs': { namespace: 'shop', logs: ['ready to serve'] },
      '/kubernetes/pods/api/events': { namespace: 'other', events: [{ message: 'not yours' }] },
      '/kubernetes/pods/worker/events': { events: [{ type: 'Warning', reason: 'BackOff', message: 'restarting failed container', count: 4 }, {}] },
      '/kubernetes/pods/worker/logs': unreachable(),
    })
    await open()
    await page.click(page.find('.workload-tile'))
    expect(page.find('.workload-inspector').textContent).toContain('Shop on worker-a')
    await page.press('Open logs')
    expect(page.find('dialog').textContent).toContain('ready to serve')
    const views = () => page.all('dialog [role="group"] button, dialog fieldset button').find((node) => node.textContent === 'Events')
    await page.click(views())
    expect(page.find('dialog [role="alert"]').textContent).toBe('The events of this pod cannot be read right now. Try again in a moment.')
    expect(page.text()).not.toContain('not yours')
    await page.press('Close dialog')
    const events = page.all('[aria-label="Pods"] button').filter((node) => node.textContent === 'Events')
    await page.click(events[1])
    expect(page.find('dialog tbody').textContent).toContain('WarningBackOffrestarting failed container')
    expect(page.texts('dialog tbody tr')[1]).toContain('NormalEvent—')
    await page.click(page.all('dialog button').find((node) => node.textContent === 'Logs'))
    expect(page.find('dialog [role="alert"]').textContent).toContain('The logs of this pod cannot be read right now.')
    get.mockImplementation(async () => response({ namespace: 'shop', logs: [] }))
    await page.press('Retry')
    expect(page.find('dialog').textContent).toContain('This pod has not written anything yet.')
  })

  it('says how a first project gets into the cluster', async () => {
    serve({ '/kubernetes/pods': { items: [] } })
    await open()
    expect(page.text()).toContain('None of your projects runs in the cluster yet.')
    expect(page.find('.ruled-panel a').getAttribute('href')).toBe('/app/gitops')
    expect(page.control('Check for problems').disabled).toBe(true)
    expect(page.find('.stat-strip')).toBeNull()
  })

  it('shows an error instead of made-up pods and loads them on Retry', async () => {
    serve({ '/kubernetes/pods': unreachable() })
    await open()
    expect(page.find('[role="alert"]').textContent).toBe('The cluster could not be read. Check your connection, then try again.')
    expect(page.find('.workload-map')).toBeNull()
    expect(page.text()).not.toContain('private diagnostic')
    serve()
    await page.press('Retry')
    expect(page.find('[role="alert"]')).toBeNull()
    expect(page.texts('.workload-tile')).toHaveLength(3)
  })

  it('shows the pods also when another list cannot be read', async () => {
    serve({ '/kubernetes/hpa': unreachable() })
    await open()
    expect(numbers()).toEqual(['3', '0', '0', '0', '0', '—'])
    expect(page.texts('.workload-tile')).toHaveLength(3)
  })

  it('names the namespace when the projects cannot be read', async () => {
    serve({ '/projects': unreachable() })
    await open()
    expect(page.find('[role="alert"]')).toBeNull()
    expect(page.find('.workload-tile').textContent).toBe('shop, apiRunning')
  })

  describe('check for problems', () => {
    const found = { id: 'web', pod_name: 'worker', namespace: 'shop', status: 'CrashLoopBackOff', phase: 'Running', ready: '0/1', restarts: 7, severity: 'High', likely_cause: 'Bad configuration', suggested_fix: 'Set DATABASE_URL', recommended_command: 'kubectl describe pod worker', events: ['BackOff: restarting'] }

    it('offers an incident and a restart to the project that owns the namespace', async () => {
      serve()
      const post = vi.spyOn(api, 'post')
        .mockResolvedValueOnce(response({ summary: { pods_checked: 3 }, incidents: [found] }))
        .mockResolvedValueOnce(response({ id: 11 }))
        .mockResolvedValueOnce(response({ id: 12, parameters: { workload: 'shop-backend' } }))
      await open()
      await page.press('Check for problems')
      expect(page.text()).toContain('1 of 3 pods needs attention')
      expect(page.text()).toContain('Shop: CrashLoopBackOff, 0/1 containers ready, 7 restarts')
      expect(page.text()).toContain('Likely causeBad configuration')
      await page.press('Create incident')
      expect(post.mock.calls[1]).toEqual(['/incidents', expect.objectContaining({ project_id: 2, affected_service: 'shop/worker', severity: 'high', source: 'kubernetes' })])
      expect(post.mock.calls[1][1].evidence).toContain('Restarts: 7\nSuggested fix: Set DATABASE_URL')
      expect(post.mock.calls[1][1].evidence).toContain('Event: BackOff: restarting')
      expect(page.find('.notice').textContent).toBe('Incident #11 created. Open incidents')
      await page.press('Request restart')
      expect(post.mock.calls[2]).toEqual(['/healing/actions', {
        project_id: 2, incident_id: 11, action_type: 'restart deployment',
        parameters: { namespace: 'shop', pod_name: 'worker', status: 'CrashLoopBackOff' },
      }])
      expect(page.find('.notice').textContent).toBe('Restart of shop-backend recorded as request #12. It waits until you execute it. Open healing actions')
      expect(page.control('Incident created').disabled).toBe(true)
      expect(page.control('Restart requested').disabled).toBe(true)
    })

    it('offers neither for a namespace that two projects share', async () => {
      serve()
      vi.spyOn(api, 'post').mockResolvedValue(response({ summary: { pods_checked: 3, ai: { assisted_incidents: 1 } }, incidents: [{ ...found, namespace: 'shared' }, { ...found, id: 'job' }] }))
      await open()
      await page.press('Check for problems')
      expect(page.text()).toContain('2 of 3 pods need attention')
      expect(page.text()).toContain('suggestions from the AI model')
      expect(page.text()).toContain('No single project owns this namespace')
      expect(page.texts('button').filter((text) => text === 'Create incident')).toHaveLength(1)
    })

    it('explains one pod in detail', async () => {
      serve()
      const post = vi.spyOn(api, 'post')
        .mockResolvedValueOnce(response({ summary: { pods_checked: 1 }, incidents: [found] }))
        .mockRejectedValueOnce(unreachable())
        .mockResolvedValueOnce(response({ ai_assisted: false, fix: { likely_cause: 'A variable is missing', suggested_fix: 'Add it', patch_preview: 'env: []', evidence_used: ['Logs', 'Events'], risk_level: 'low', confidence: 'high' } }))
        .mockResolvedValueOnce(response({ ai_assisted: true, fix: {} }))
      await open()
      await page.press('Check for problems')
      await page.press('Analyze in detail')
      expect(page.find('[role="alert"]').textContent).toBe('The pod could not be analyzed. Try again in a moment.')
      await page.press('Analyze in detail')
      expect(post).toHaveBeenLastCalledWith('/kubernetes/incidents/worker/ai-fix', null, { params: { namespace: 'shop' } })
      const details = () => page.find('[aria-label="Detailed analysis"]').textContent
      expect(details()).toContain('A variable is missing')
      expect(details()).toContain('Change to the manifest')
      expect(details()).toContain('Risk of the changeLowConfidenceHighBased onLogs, EventsSuggested byFixed rules')
      await page.press('Analyze again')
      expect(details()).toContain('Likely causeNot knownSuggested fixNone')
      expect(details()).toContain('Risk of the changeMediumConfidenceMediumBased onPod statusSuggested byThe AI model')
    })

    it('reports what did not work and leaves the buttons', async () => {
      serve()
      const post = vi.spyOn(api, 'post').mockRejectedValueOnce(unreachable())
      await open()
      await page.press('Check for problems')
      expect(page.find('[role="alert"]').textContent).toContain('The pods could not be checked. Try again in a moment.')
      post.mockResolvedValueOnce(response({ summary: { pods_checked: 3 }, incidents: [found] }))
      await page.press('Check for problems')
      post.mockRejectedValue(unreachable())
      await page.press('Create incident')
      expect(page.find('[role="alert"]').textContent).toBe('The incident could not be created. Try again in a moment.')
      post.mockRejectedValue(refused('FORBIDDEN', 403))
      await page.press('Request restart')
      expect(page.find('[role="alert"]').textContent).toBe('Access denied.')
      expect(page.control('Create incident').disabled).toBe(false)
    })

    it('says so when all is well', async () => {
      serve()
      vi.spyOn(api, 'post').mockResolvedValue(response({ summary: { pods_checked: 1 }, incidents: [] }))
      await open()
      await page.press('Check for problems')
      expect(page.text()).toContain('No problems foundOpsForge checked 1 pod. Nothing keeps restarting, waiting or failing.')
    })
  })

  describe('pods at a glance', () => {
    const show = (properties) => page.show(createElement(WorkloadMap, { pods, onInspect: vi.fn(), ...properties }), `/${JSON.stringify(Object.keys(properties || {}))}`)

    it('narrows to one project and opens the chosen pod', async () => {
      const onInspect = vi.fn()
      await show({ onInspect, nameOf: (namespace) => namespace.toUpperCase() })
      expect(page.texts('select option')).toEqual(['All projects', 'SHARED', 'SHOP'])
      await page.choose('select', 'shop')
      expect(page.texts('.workload-tile')).toHaveLength(2)
      await page.press('SHOP, workerCrashLoopBackOff')
      expect(page.find('.workload-inspector').textContent).toContain('7 restarts')
      await page.press('Open logs')
      expect(onInspect).toHaveBeenCalledWith(pods[1])
      await page.choose('select', '')
      expect(page.texts('.workload-tile')).toHaveLength(3)
    })

    it('says whether it waits or has nothing to show', async () => {
      await show({ pods: [], loading: true })
      expect(page.find('output').textContent).toBe('Loading pods…')
      expect(page.find('.dashboard-breakdown').getAttribute('aria-busy')).toBe('true')
      expect(page.texts('.dashboard-breakdown dt')).toEqual(['Healthy', 'Waiting', 'Failed', 'Unknown'])
      expect(page.find('.dashboard-breakdown').textContent).not.toContain('0')
      expect(page.find('.workload-empty')).toBeNull()
      await show({ pods: [] })
      expect(page.find('.workload-empty').textContent).toBe('No pods are running.')
      expect(page.find('select')).toBeNull()
    })

    it('keeps the pods usable next to the 3D view, even when that fails', async () => {
      await show({ nameOf: (namespace) => namespace })
      await page.press('3D')
      await page.wait(0)
      expect(page.find('#scene').textContent).toBe('3 in 3D')
      await page.press('3 in 3D')
      expect(page.find('.workload-inspector').textContent).toContain('worker')
      expect(page.find('.workload-tile[aria-pressed="true"]').textContent).toBe('shop, workerCrashLoopBackOff')
      const logged = vi.spyOn(console, 'error').mockImplementation(() => {})
      sceneFails = true
      await page.press('2D')
      await page.press('3D')
      expect(page.find('.workload-scene').textContent).toBe('The 3D view could not be loaded. The pods below work without it.')
      expect(page.texts('.workload-tile')).toHaveLength(3)
      expect(logged).toHaveBeenCalled()
      sceneFails = false
    })

    it('limits a large cluster and says so', async () => {
      await show({ pods: Array.from({ length: 75 }, (_, index) => ({ name: `worker-${index}`, namespace: 'dev', status: 'Running' })) })
      expect(page.texts('.workload-tile')).toHaveLength(72)
      expect(page.find('.workload-limit').textContent).toBe('72 of 75 pods are shown here. The table below has all of them.')
    })

    it('judges states carefully', () => {
      expect(['NotReady', 'ImagePullBackOff', 'ContainerCreating', 'Unknown', undefined].map(podTone)).toEqual(['failed', 'failed', 'warning', 'unknown', 'unknown'])
      expect(workloadCounts(pods)).toEqual({ healthy: 1, warning: 1, failed: 1, unknown: 0 })
    })
  })
})
