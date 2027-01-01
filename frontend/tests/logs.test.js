// @vitest-environment happy-dom
import { act, createElement } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import Logs from '../src/pages/Logs'
import { api } from '../src/services/api'
import { refused, response, setUpPage, unreachable } from './page'

const shop = { id: 1, name: 'Shop', environment: 'dev', namespace: 'opsforge-tenant-1-dev' }
const blog = { id: 2, name: 'Blog', environment: 'prod', namespace: 'opsforge-tenant-2-prod' }
const line = { timestamp: '2026-12-26T03:00:00Z', severity: 'ERROR', service: 'api', pod: 'api-1', message: 'Request failed' }

describe('logs', () => {
  const page = setUpPage()
  let answers
  beforeEach(() => {
    answers = {
      projects: () => [shop, blog],
      services: () => ['api', 'worker'],
      stored: () => ({ mode: 'loki', rows: [line, line] }),
      targets: () => ({ mode: 'kubernetes', targets: [{ pod: 'api-pod', containers: ['api', 'sidecar'] }, { pod: 'worker-pod', containers: ['worker'] }] }),
      pod: () => ({ mode: 'kubernetes', rows: [{ timestamp: '2026-12-26T03:00:00Z', message: 'Ready' }, { message: 'Request failed' }] }),
    }
    vi.spyOn(api, 'get').mockImplementation(async (path) => {
      if (path === '/projects') return response(answers.projects())
      if (path.startsWith('/logs/services?')) return response(answers.services())
      if (path.startsWith('/logs?')) return response(answers.stored(path))
      return response(answers[path.endsWith('/targets') ? 'targets' : 'pod'](path))
    })
  })
  const open = (path = '/app/logs') => page.show(createElement(Logs), path)
  const asked = (start) => api.get.mock.calls.map(([path]) => path).filter((path) => path.startsWith(start))
  const lines = () => page.texts('.log-line-message')

  describe('stored for searching', () => {
    it('shows the last hour of the first project with time, severity and service', async () => {
      await open()
      expect(asked('/logs?')).toEqual(['/logs?project_id=1&limit=500'])
      expect(asked('/logs/services')).toEqual(['/logs/services?namespace=opsforge-tenant-1-dev'])
      expect(page.find('.log-terminal-header').textContent).toBe('ShopLast hour, newest first2 lines')
      expect(lines()).toEqual(['Request failed', 'Request failed'])
      expect(page.find('.log-line-context time').textContent).toMatch(/^Dec 2[56], \d\d:\d\d:00$/)
      expect(page.find('.log-line-context').textContent).toContain('ERRORapiapi-1')
      expect(page.control('Ask OpsMind').getAttribute('href')).toBe('/app/opsmind?project=1&source=diagnosis')
    })

    it.each([['2', ['/logs?project_id=2&limit=500']], ['99', []]])('keeps to the project in the address (%s)', async (project, requests) => {
      await open(`/app/logs?project=${project}`)
      expect(asked('/logs?')).toEqual(requests)
      expect(page.text().includes('This project does not exist any more')).toBe(project === '99')
    })

    it('filters on the server, a moment after the last letter', async () => {
      vi.useFakeTimers()
      await open()
      await page.choose('select[aria-label="Service"]', 'worker')
      await page.choose('select[aria-label="Severity"]', 'ERROR')
      await page.type('input[aria-label="Search logs"]', 'tim')
      await page.type('input[aria-label="Search logs"]', 'timeout')
      const before = asked('/logs?').length
      answers.stored = () => ({ mode: 'loki', rows: [] })
      await act(async () => vi.advanceTimersByTimeAsync(300))
      expect(asked('/logs?')).toHaveLength(before + 1)
      expect(asked('/logs?').at(-1)).toBe('/logs?project_id=1&search=timeout&service=worker&severity=ERROR&limit=500')
      expect(page.text()).toContain('No line of the last hour matches.')
      await page.press('Clear the filters')
      await act(async () => vi.advanceTimersByTimeAsync(300))
      expect(asked('/logs?').at(-1)).toBe('/logs?project_id=1&limit=500')
      expect(page.text()).toContain('Nothing was logged in the last hour.')
    })

    it('tells a project without a deployment from a log store that is out of reach', async () => {
      answers.stored = () => { throw refused('GITOPS_REGISTRATION_REQUIRED', 409) }
      await open()
      expect(page.text()).toContain('Shop is not registered in GitOps yet. Once it is, you find its logs here.')
      expect(page.control('Open GitOps').getAttribute('href')).toBe('/app/gitops?project=1')
      answers.stored = () => ({ mode: 'unavailable', error: 'private diagnostic' })
      await page.choose('select[aria-label="Project"]', '2')
      expect(page.find('[role="alert"]').textContent).toBe('The stored logs cannot be read right now. Try again in a moment, or switch to the pod logs.')
      expect(page.text()).not.toContain('private diagnostic')
      answers.stored = () => ({ mode: 'loki', rows: [{ message: 'Back' }] })
      await page.press('Retry')
      expect(lines()).toEqual(['Back'])
      expect(page.find('.log-line-context')).toBeNull()
    })

    it('asks for nothing without a project', async () => {
      answers.projects = () => []
      await open()
      expect(page.find('select')).toBeNull()
      expect(page.control('New project')).toBeDefined()
      answers.projects = () => { throw unreachable() }
      await open('/again')
      expect(page.find('[role="alert"]').textContent).toBe('The projects could not be loaded. Check your connection, then try again.')
      expect(asked('/logs')).toEqual([])
    })
  })

  describe('straight from a pod', () => {
    it('loads the chosen container and searches its lines', async () => {
      answers.targets = () => ({ mode: 'kubernetes', truncated: true, targets: [{ pod: 'api-pod', containers: ['api', 'sidecar'] }, { pod: 'worker-pod', containers: ['worker'] }] })
      answers.pod = () => ({ mode: 'kubernetes', truncated: true, rows: [{ message: 'Ready' }, { message: 'Request failed' }] })
      await open()
      await page.press('Pod logs')
      expect(asked('/logs/projects/')).toEqual(['/logs/projects/1/targets'])
      expect(page.text()).toContain('Only the first 100 pods are listed.')
      expect(page.text()).toContain('Choose a pod, then load its logs.')
      const [pod, container, period] = page.all('form select').map((node) => `#${CSS.escape(node.id)}`)
      await page.choose(container, 'sidecar')
      await page.choose(period, '5')
      await page.click(page.find('input[type="checkbox"]'))
      await page.submit()
      expect(asked('/logs/projects/1/pod').at(-1)).toBe('/logs/projects/1/pod?pod=api-pod&container=sidecar&previous=true&minutes=5&limit=200')
      expect(page.find('.log-terminal-header').textContent).toBe('api-podUp to 200 lines2 lines')
      expect(page.text()).toContain('Only the latest lines are here.')
      await page.type('input[aria-label="Search these lines"]', 'FAILED')
      expect(lines()).toEqual(['Request failed'])
      await page.type('input[aria-label="Search these lines"]', 'nothing')
      expect(page.text()).toContain('No line contains this text.')
      await page.choose(pod, 'worker-pod')
      expect(page.text()).toContain('Choose a pod, then load its logs.')
      answers.pod = () => ({ mode: 'kubernetes', rows: [] })
      await page.submit()
      expect(asked('/logs/projects/1/pod').at(-1)).toContain('pod=worker-pod&container=worker')
      expect(page.text()).toContain('This container wrote nothing in the chosen period.')
      await page.press('Refresh pods')
      expect(asked('/logs/projects/1/targets')).toHaveLength(2)
    })

    it('keeps the loaded lines when the pods cannot be read again', async () => {
      await open()
      await page.press('Pod logs')
      await page.submit()
      answers.targets = () => { throw refused('UPSTREAM_FAILURE', 502) }
      await page.press('Refresh pods')
      expect(page.texts('[role="alert"]')).toEqual(['OpsForge cannot reach the cluster right now. Try again in a moment.'])
      expect(lines()).toEqual(['Ready', 'Request failed'])
    })

    it('forgets the lines when the project changes and explains a refused read', async () => {
      await open()
      await page.press('Pod logs')
      await page.submit()
      expect(lines()).toEqual(['Ready', 'Request failed'])
      await page.choose('select[aria-label="Project"]', '2')
      expect(lines()).toEqual([])
      answers.pod = () => { throw refused('SERVICE_UNAVAILABLE', 503) }
      await page.submit()
      expect(page.find('[role="alert"]').textContent).toBe('OpsForge cannot reach the cluster right now. Try again in a moment.')
      answers.pod = () => ({ mode: 'unavailable' })
      await page.submit()
      expect(page.find('[role="alert"]').textContent).toBe('The pods cannot be read right now. Try again in a moment.')
      await page.press('Stored logs')
      expect(page.find('select[aria-label="Service"]')).not.toBeNull()
    })

    it.each([
      [() => ({ mode: 'disabled' }), 'Monitoring is switched off for Shop.'],
      [() => ({ mode: 'not_connected' }), 'Shop is not registered in GitOps yet.'],
      [() => ({ mode: 'unavailable' }), 'The pods cannot be read right now. Try again in a moment.'],
      [() => ({ mode: 'kubernetes', targets: [] }), 'No pod of this project is running.'],
      [() => { throw unreachable() }, 'The pods cannot be read right now. Try again in a moment.'],
    ])('explains why there is no pod to read %#', async (targets, text) => {
      answers.targets = targets
      await open()
      await page.press('Pod logs')
      expect(page.text()).toContain(text)
      expect(page.text()).not.toContain('private diagnostic')
      expect(page.control('Load logs')).toBeUndefined()
    })
  })
})
