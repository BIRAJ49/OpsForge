// @vitest-environment happy-dom
import { createElement } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import Overview from '../src/pages/Overview'
import { api } from '../src/services/api'
import { groupBy } from '../src/utils/groupBy'
import { findingsBySeverity, incidentsBySeverity, projectsByEnvironment } from '../src/utils/overview'
import { later, refused, response, setUpPage, unreachable } from './page'

const at = '2026-12-25T00:00:00Z'
const projects = [
  { id: 1, name: 'Checkout', deployment_type: 'gitops', environment: 'prod' },
  { id: 2, name: 'Billing', deployment_type: 'helm', environment: 'prod' },
  { id: 3, name: 'Notes', deployment_type: 'terraform', environment: 'dev' },
]
const incidents = [{ severity: 'high', status: 'open' }, { severity: 'HIGH', status: 'resolved' }, { severity: 'low', status: 'investigating' }]
const scans = [
  { project_id: 1, scan_type: 'source', status: 'completed', critical_count: 1, high_count: 2, result_json: { UnknownCount: 1 } },
  { project_id: 1, scan_type: 'source', status: 'completed', critical_count: 9 },
  { project_id: 1, scan_type: 'image', status: 'failed' },
]

describe('Overview page', () => {
  const page = setUpPage()
  let answers

  beforeEach(() => {
    answers = {
      '/projects': projects,
      '/incidents': incidents,
      '/security/scans': scans,
      '/monitoring/projects/1': {
        mode: 'argocd_api', alerts_mode: 'prometheus', alerts: [{}],
        metrics: { cpu_cores: { data: [{ timestamp: at, value: 0.25 }] }, memory_mib: { data: [{ timestamp: at, value: 64 }] } },
      },
    }
    vi.spyOn(api, 'get').mockImplementation(async (path) => {
      if (answers[path] instanceof Error) throw answers[path]
      return response(answers[path])
    })
  })

  const open = () => page.show(createElement(Overview))
  const figures = (label) => page.texts(`[aria-label="${label}"] .dashboard-metric-value`)

  it('adds up the records and shows the live figures of the latest project', async () => {
    await open()
    expect(figures('Workspace summary')).toEqual(['3', '3', '2', '4'])
    expect(page.texts('.dashboard-metric-detail')).toEqual(['Latest: Checkout', 'Across all projects', '3 in total', '1 scan did not finish', 'In the last 5 minutes'])
    expect(figures('Latest project summary')).toEqual(['1', '0.25 cores', '64 MiB', '—'])
    expect(page.text()).toContain('Latest project: Checkout')
    expect(page.control('Open monitoring').getAttribute('href')).toBe('/app/monitoring?project=1')
    expect(page.all('.recharts-responsive-container')).toHaveLength(4)
    expect(vi.mocked(api.get).mock.calls.some(([path]) => path === '/monitoring/overview')).toBe(false)
  })

  it('keeps the place of the latest project free until it is known', async () => {
    const list = later(projects)
    vi.mocked(api.get).mockImplementation((path) => (path === '/projects' ? list.promise : Promise.resolve(response(answers[path]))))
    await open()
    expect(page.find('[aria-label="Latest project summary"]').getAttribute('aria-busy')).toBe('true')
    expect(page.control('Open monitoring')).toBeUndefined()
    await list.arrive()
    expect(page.texts('h2')[0]).toBe('Latest project: Checkout')
    expect(page.control('Open monitoring')).toBeDefined()
  })

  it('explains charts that have nothing to show', async () => {
    Object.assign(answers, { '/incidents': [], '/security/scans': [], '/monitoring/projects/1': { mode: 'argocd_api' } })
    await open()
    expect(page.text()).toContain('No incidents so far.')
    expect(page.text()).toContain('No scans yet. Start one on the Security page.')
    expect(page.text()).toContain('No measurements yet.')
    expect(figures('Latest project summary')).toEqual(['—', '—', '—', '—'])
  })

  it('leads an empty account to its first project', async () => {
    Object.assign(answers, { '/projects': [], '/incidents': [], '/security/scans': [] })
    await open()
    expect(figures('Workspace summary')).toEqual(['0', '0', '0', '0'])
    expect(page.control('New project').getAttribute('href')).toBe('/generate')
    expect(page.find('.forge-chart-card')).toBeNull()
  })

  it('says why there are no live figures', async () => {
    answers['/monitoring/projects/1'] = { mode: 'not_connected' }
    await open()
    expect(page.text()).toContain('Checkout is not registered in GitOps yet.')
    expect(page.find('[aria-label="Latest project summary"]')).toBeNull()
  })

  it('leads to the own cluster where the server runs no apps', async () => {
    answers['/projects'] = answers['/projects'].map((project) => ({ ...project, can_deploy: false }))
    answers['/monitoring/projects/1'] = { mode: 'not_connected' }
    await open()
    expect(page.text()).toContain('This server does not run apps. When Checkout runs in your own cluster, connect it on the Monitoring page.')
    expect(page.control('Open Monitoring').getAttribute('href')).toBe('/app/monitoring?project=1')
  })

  it('shows the records even when the cluster cannot be reached', async () => {
    answers['/monitoring/projects/1'] = refused('SERVICE_UNAVAILABLE', 503)
    await open()
    expect(page.find('[role="alert"]').textContent).toContain('cannot reach')
    expect(figures('Workspace summary')).toEqual(['3', '3', '2', '4'])
    expect(page.text()).toContain('These numbers cannot be read right now.')
  })

  it('offers another try when the records cannot be loaded', async () => {
    const list = answers['/incidents']
    answers['/incidents'] = unreachable()
    await open()
    expect(page.find('[role="alert"]').textContent).toBe('The overview could not be loaded. Check your connection, then try again.')
    expect(page.find('.stat-strip')).toBeNull()
    answers['/incidents'] = list
    await page.press('Retry')
    expect(figures('Workspace summary')).toEqual(['3', '3', '2', '4'])
  })

  it('groups without what older browsers do not have', () => {
    const { groupBy: native } = Map
    Map.groupBy = undefined
    try {
      expect(groupBy([3, 4, 5], (number) => number % 2)).toEqual([[1, [3, 5]], [0, [4]]])
      expect(projectsByEnvironment(projects)).toHaveLength(2)
    } finally {
      Map.groupBy = native
    }
  })

  it('groups the records for the charts', () => {
    expect(projectsByEnvironment(projects)).toEqual([{ label: 'Production', gitops: 1, kubernetes: 1 }, { label: 'Development', other: 1 }])
    expect(incidentsBySeverity(incidents)).toEqual([
      { label: 'Low', open: 1, resolved: 0 }, { label: 'Medium', open: 0, resolved: 0 },
      { label: 'High', open: 1, resolved: 1 }, { label: 'Critical', open: 0, resolved: 0 },
    ])
    expect(findingsBySeverity(scans).map(({ count }) => count)).toEqual([1, 2, 0, 0, 1])
  })
})
