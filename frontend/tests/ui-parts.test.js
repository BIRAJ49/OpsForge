// @vitest-environment happy-dom
import { act, createElement } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { AskOpsMind } from '../src/components/AskOpsMind'
import { Button, ButtonLink } from '../src/components/ui/Button'
import { ChartCard, ChartTooltip, SeriesGradient } from '../src/components/ui/ChartCard'
import { Commit } from '../src/components/ui/Commit'
import { confirmAction } from '../src/components/ui/confirm'
import { ConfirmDialog } from '../src/components/ui/ConfirmDialog'
import { CopyButton } from '../src/components/ui/CopyButton'
import { BarList, Breakdown, DashboardActivity, DashboardMetric, StatStrip } from '../src/components/ui/DashboardPanels'
import { FileDrop } from '../src/components/ui/FileDrop'
import { Modal } from '../src/components/ui/Modal'
import { ModeChoice } from '../src/components/ui/ModeChoice'
import { Notice } from '../src/components/ui/Notice'
import { SeriesChart } from '../src/components/ui/SeriesChart'
import { StatusBadge } from '../src/components/ui/StatusBadge'
import { Table } from '../src/components/ui/Table'
import { Time } from '../src/components/ui/Time'
import { counted, environmentLabel, fileSize, lineTime, projectTypeLabel, relativeTime } from '../src/utils/format'
import { setUpPage } from './page'

describe('interface parts', () => {
  const page = setUpPage()
  const show = (part, properties, ...children) => page.show(createElement(part, properties, ...children))

  describe('button', () => {
    it('stays busy until its work is done and keeps the keyboard focus', async () => {
      let finish
      const work = vi.fn(() => new Promise((done) => { finish = done }))
      const onPointerDown = vi.fn()
      await show(Button, { onClick: work, onPointerDown }, 'Generate')
      const button = page.control('Generate')
      button.focus()
      button.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true }))
      expect(onPointerDown).toHaveBeenCalledOnce()
      await page.click(button)
      await page.click(button)
      expect(work).toHaveBeenCalledOnce()
      expect(button.disabled).toBe(false)
      expect(button.getAttribute('aria-disabled')).toBe('true')
      expect(button.getAttribute('aria-busy')).toBe('true')
      expect(document.activeElement).toBe(button)
      expect(page.find('.forge-button-spinner')).not.toBeNull()
      await act(async () => finish())
      expect(button.hasAttribute('aria-busy')).toBe(false)
      expect(page.find('.forge-button-spinner')).toBeNull()
    })

    it('does not send a form again while it is being sent', async () => {
      const onSubmit = vi.fn((event) => event.preventDefault())
      await show('form', { onSubmit }, createElement(Button, { loading: true }, 'Save'))
      await page.press('Save')
      expect(onSubmit).not.toHaveBeenCalled()
    })

    it('can be a real link', async () => {
      await show(ButtonLink, { to: '/generate', variant: 'secondary' }, 'New project')
      expect(page.find('a').getAttribute('href')).toBe('/generate')
      expect(page.find('a').className).toContain('forge-button--secondary')
      await page.press('New project')
      expect(page.address()).toBe('/generate')
    })
  })

  describe('questions before an action', () => {
    const question = { title: 'Delete the project?', text: 'This cannot be undone.', action: 'Delete project', danger: true }
    const ask = async () => {
      let answer
      await act(async () => { answer = confirmAction(question) })
      return answer
    }
    // Returned inside an object, so that waiting for the dialog does not wait for the answer.
    const open = async () => {
      let answer
      await act(async () => { answer = { given: confirmAction(question) } })
      return answer
    }

    it('are answered in the page', async () => {
      await show(ConfirmDialog)
      const dialog = page.find('dialog')
      expect(dialog.open).toBe(false)
      const first = await open()
      expect(dialog.open).toBe(true)
      expect(dialog.textContent).toBe('Delete the project?This cannot be undone.CancelDelete project')
      expect(page.control('Delete project').className).toContain('forge-button--danger')
      await page.press('Delete project')
      expect(await first.given).toBe(true)
      expect(dialog.open).toBe(false)
      const second = await open()
      await page.press('Cancel')
      expect(await second.given).toBe(false)
      const third = await open()
      await act(async () => dialog.dispatchEvent(new Event('cancel', { cancelable: true })))
      expect(await third.given).toBe(false)
      expect(dialog.open).toBe(false)
    })

    it('fall back to the browser when the page has no dialog', async () => {
      vi.stubGlobal('confirm', vi.fn(() => true))
      expect(await ask()).toBe(true)
      expect(confirm).toHaveBeenCalledWith('Delete the project?\n\nThis cannot be undone.')
    })
  })

  describe('copy button', () => {
    it('says that it copied, for a moment', async () => {
      vi.useFakeTimers()
      const write = vi.spyOn(navigator.clipboard, 'writeText').mockResolvedValue()
      await show(CopyButton, { text: 'kubectl get pods', onProblem: vi.fn() })
      await page.press('Copy')
      expect(write).toHaveBeenCalledWith('kubectl get pods')
      expect(page.text()).toBe('Copied')
      await act(async () => vi.advanceTimersByTimeAsync(2000))
      expect(page.text()).toBe('Copy')
    })

    it('says how to copy by hand when the browser refuses', async () => {
      const onProblem = vi.fn()
      vi.spyOn(navigator.clipboard, 'writeText').mockRejectedValue(new Error('denied'))
      await show(CopyButton, { text: 'text', onProblem })
      await page.press('Copy')
      expect(onProblem).toHaveBeenCalledWith('Your browser did not allow copying. Select the text and copy it by hand.')
      expect(page.text()).toBe('Copy')
    })
  })

  describe('file area', () => {
    const file = new File(['x'.repeat(2000)], 'shop.zip')
    const choose = (chosen) => act(async () => {
      const input = page.find('input')
      Object.defineProperty(input, 'files', { configurable: true, value: chosen })
      input.dispatchEvent(new Event('change', { bubbles: true }))
    })

    it('names the chosen file and lets go of it again', async () => {
      const onChoose = vi.fn()
      await show(FileDrop, { label: 'ZIP file', prompt: 'Drop a ZIP here', hint: 'Up to 50 MB', onChoose })
      expect(page.text()).toBe('Drop a ZIP hereUp to 50 MB')
      await choose([file])
      expect(onChoose).toHaveBeenCalledWith(file)
      expect(page.text()).toBe('shop.zip2 KB. Choose again to replace it.')
      await choose([])
      expect(page.text()).toBe('Drop a ZIP hereUp to 50 MB')
    })

    it('is free for the next file when it passes files on', async () => {
      const onChoose = vi.fn()
      await show(FileDrop, { label: 'Plan', prompt: 'Drop a plan here', passOn: true, onChoose })
      await choose([file])
      expect(onChoose).toHaveBeenCalledWith(file)
      expect(page.text()).toBe('Drop a plan here')
    })

    it('lights up while a file is over it', async () => {
      await show(FileDrop, { label: 'Plan', prompt: 'Drop a plan here' })
      const area = page.find('.drop-area')
      const drag = (type) => act(async () => page.find('input').dispatchEvent(new Event(type, { bubbles: true })))
      await drag('dragenter')
      expect(area.dataset.over).toBe('true')
      await drag('dragleave')
      expect(area.dataset.over).toBeUndefined()
      await drag('dragenter')
      await drag('drop')
      expect(area.dataset.over).toBeUndefined()
      await choose([])
      expect(page.text()).toBe('Drop a plan here')
    })
  })

  describe('dialog', () => {
    it('opens, closes and tells its page about Escape', async () => {
      const onClose = vi.fn()
      await show(Modal, { open: true, drawer: true, title: 'api-1', description: 'Up to 200 lines', onClose }, 'Runtime output')
      const dialog = page.find('dialog')
      expect(dialog.open).toBe(true)
      expect(dialog.classList.contains('forge-dialog-drawer')).toBe(true)
      expect(dialog.textContent).toBe('api-1Up to 200 linesRuntime output')
      const cancel = new Event('cancel', { cancelable: true })
      await act(async () => dialog.dispatchEvent(cancel))
      expect(cancel.defaultPrevented).toBe(true)
      expect(onClose).toHaveBeenCalledOnce()
      await show(Modal, { open: false, onClose })
      expect(dialog.open).toBe(false)
      expect(dialog.textContent).toBe('')
    })

    it('starts a form at its first field, but not where that would open a keyboard over it', async () => {
      const props = { title: 'Run a security scan', onClose: vi.fn() }
      const form = createElement('form', null, createElement('input', { disabled: true }), createElement('select', { id: 'project' }))
      let mouse = true
      vi.stubGlobal('matchMedia', () => ({ matches: mouse }))
      await show(Modal, { ...props, open: true }, form)
      expect(document.activeElement.id).toBe('project')
      await show(Modal, { ...props, open: false })
      mouse = false
      await show(Modal, { ...props, open: true }, form)
      expect(document.activeElement.getAttribute('aria-label')).toBe('Close dialog')
    })

    describe('closes with a press next to it', () => {
      const props = { open: true, title: 'api-1', onClose: vi.fn() }
      const press = (from, to = from) => act(async () => {
        const dialog = page.find('dialog')
        const event = (type, [clientX, clientY]) => dialog.dispatchEvent(new MouseEvent(type, { bubbles: true, clientX, clientY }))
        event('pointerdown', from)
        event('click', to)
      })
      const [inside, outside] = [[600, 300], [100, 300]]

      beforeEach(() => {
        props.onClose.mockClear()
        vi.spyOn(HTMLDialogElement.prototype, 'getBoundingClientRect').mockReturnValue({ left: 400, right: 800, top: 0, bottom: 600 })
      })

      it('when it only shows something', async () => {
        await show(Modal, { ...props, drawer: true }, 'Runtime output')
        await press(inside)
        await press(inside, outside)
        await press(outside, inside)
        expect(props.onClose).not.toHaveBeenCalled()
        await press(outside)
        expect(props.onClose).toHaveBeenCalledOnce()
      })

      it('but not while something is being filled in', async () => {
        await show(Modal, props, createElement('form', null, createElement('input')))
        await press(outside)
        expect(props.onClose).not.toHaveBeenCalled()
      })

      it('on its own in browsers that can do it', async () => {
        Object.defineProperty(HTMLDialogElement.prototype, 'closedBy', { configurable: true, value: '' })
        await show(Modal, { ...props, drawer: true }, 'Runtime output')
        delete HTMLDialogElement.prototype.closedBy
        expect(page.find('dialog').getAttribute('closedby')).toBe('any')
        await press(outside)
        expect(props.onClose).not.toHaveBeenCalled()
      })
    })
  })

  describe('choice between two ways', () => {
    it('marks the chosen one for everybody', async () => {
      const onChange = vi.fn()
      await show(ModeChoice, { label: 'Way to start', value: 'zip', onChange, modes: [['zip', 'Upload a ZIP', 'From your computer'], ['github', 'Import from GitHub', 'By its address']] })
      expect(page.all('button').map((node) => node.getAttribute('aria-pressed'))).toEqual(['true', 'false'])
      expect(page.find('legend').textContent).toBe('Way to start')
      await page.click(page.all('button')[1])
      expect(onChange).toHaveBeenCalledWith('github')
    })
  })

  describe('notice', () => {
    it('interrupts a screen reader only for an error', async () => {
      await show(Notice, { tone: 'error' }, 'Not saved.')
      expect(page.find('[role="alert"]').textContent).toBe('Not saved.')
      await show(Notice, { tone: 'success' }, 'Saved.')
      expect(page.find('[role="alert"]')).toBeNull()
      expect(page.find('output.notice').textContent).toBe('Saved.')
    })

    it('stays in view until it is dismissed when it can be closed', async () => {
      const onClose = vi.fn()
      await show(Notice, { onClose }, 'Deployed.')
      expect(page.find('.notice-floating')).not.toBeNull()
      await page.press('Dismiss')
      expect(onClose).toHaveBeenCalledOnce()
    })
  })

  describe('table', () => {
    const columns = [{ key: 'name', header: 'Name' }, { key: 'count', header: 'Count', render: (row) => `${row.count} times` }]

    it('keeps its columns while it loads and when it is empty', async () => {
      await show(Table, { columns, data: [], loading: true, loadingLabel: 'Loading deployments…', label: 'Deployments' })
      expect(page.find('.forge-table').getAttribute('aria-busy')).toBe('true')
      expect(page.texts('th')).toEqual(['Name', 'Count'])
      expect(page.all('.forge-panel-loading')).toHaveLength(2)
      expect(page.find('section[aria-label="Deployments"]').tabIndex).toBe(0)
      await show(Table, { columns, data: [], emptyMessage: 'No deployments yet.' })
      expect(page.texts('.forge-panel-empty')).toEqual(['No deployments yet.', 'No deployments yet.'])
      expect(page.find('.forge-table').hasAttribute('aria-busy')).toBe(false)
    })

    it('shows the same rows as a table and as cards', async () => {
      await show(Table, { columns, data: [{ id: 1, name: 'api', count: 2 }, { name: 'web', count: 0 }, { count: 5 }] })
      expect(page.texts('tbody tr')).toEqual(['api2 times', 'web0 times', '5 times'])
      expect(page.texts('article')).toEqual(['NameapiCount2 times', 'NamewebCount0 times', 'NameCount5 times'])
      expect(page.find('.forge-table-scroll').dataset.wide).toBeUndefined()
      await show(Table, { columns: Array.from({ length: 6 }, (_, index) => ({ key: `c${index}`, header: `C${index}` })), data: [] })
      expect(page.find('.forge-table-scroll').dataset.wide).toBe('true')
    })
  })

  describe('link to OpsMind', () => {
    it('passes on what the page shows', async () => {
      await show(AskOpsMind, { projectId: 7, source: 'diagnosis', record: 3 })
      expect(page.control('Ask OpsMind').getAttribute('href')).toBe('/app/opsmind?project=7&source=diagnosis&record=3')
    })

    it('keeps its place while the project is loading', async () => {
      await show(AskOpsMind, { source: 'logs', loading: true })
      expect(page.control('Ask OpsMind').disabled).toBe(true)
      await show(AskOpsMind, { source: 'logs' })
      expect(page.control('Ask OpsMind')).toBeUndefined()
    })
  })

  describe('figures', () => {
    const figure = (properties) => show(StatStrip, { label: 'Metrics' }, createElement(DashboardMetric, { label: 'Projects', ...properties }))
    const value = () => page.find('.dashboard-metric-value').textContent

    it('hold their place while they load, and show a real zero', async () => {
      await show(StatStrip, { label: 'Metrics', loading: true }, createElement(DashboardMetric, { label: 'Projects', value: 0, loading: true }))
      expect(page.find('dl').getAttribute('aria-busy')).toBe('true')
      expect(value()).toBe('Loading')
      expect(page.all('.forge-skeleton')).toHaveLength(1)
      await figure({ loading: true, detail: '' })
      expect(page.all('.dashboard-metric-detail .forge-skeleton')).toHaveLength(1)
      await figure({ value: 0, detail: '' })
      expect(page.find('.dashboard-metric-detail')).toBeNull()
      expect(page.find('dl').hasAttribute('aria-busy')).toBe(false)
      expect(value()).toBe('0')
    })

    it('are easy to read', async () => {
      await figure({ value: 12345, detail: 'In total' })
      expect(page.text()).toBe('Projects12,345In total')
      await figure({ value: 0.25, unit: ' cores' })
      expect(value()).toBe('0.25 cores')
      await figure({ value: undefined, unit: ' cores' })
      expect(value()).toBe('—')
      await figure({ value: '41.5%' })
      expect(page.find('.dashboard-metric-meter span').style.getPropertyValue('--share')).toBe('0.415')
      await figure({ value: 'Out of sync' })
      expect(page.find('.dashboard-metric').dataset.kind).toBe('text')
    })

    it('are drawn in proportion', async () => {
      await show(BarList, { label: 'Types', items: [['GitOps', 4], ['Docker', 1], ['Odd', -1]] })
      expect(page.all('.bar-list-fill').map((node) => node.style.getPropertyValue('--share'))).toEqual(['1', '0.25', '0'])
      await show(Breakdown, { label: 'Pods', items: [{ label: 'Healthy', value: 3, tone: 'green' }, { label: 'Failed', value: 1 }, { label: 'Waiting', value: 0 }] })
      expect(page.texts('.dashboard-breakdown-legend dd')).toEqual(['375%', '125%', '00%'])
      expect(page.all('.dashboard-breakdown-meter span')).toHaveLength(2)
      await show(Breakdown, { label: 'Pods', items: [{ label: 'Healthy', value: 0 }] })
      expect(page.texts('.dashboard-breakdown-legend dd')).toEqual(['00%'])
    })

    it('list what happened, with its time when it is known', async () => {
      const time = new Date(Date.now() - 2 * 3600 * 1000).toISOString()
      await show(DashboardActivity, { items: [{ id: 1, label: 'Project generated', time }, { label: 'Signed in', time: 'unknown' }] })
      expect(page.texts('li')).toEqual(['Project generated2 hours ago', 'Signed in'])
      expect(page.find('time').getAttribute('datetime')).toBe(time)
    })
  })

  describe('charts', () => {
    it.each([['loading', 'Loading CPU usage…'], ['empty', 'No measurements yet.'], ['unavailable', 'These numbers cannot be read right now.'], ['ready', 'the chart']])('say when they are %s', async (state, text) => {
      await show(ChartCard, { title: 'CPU usage', description: 'Cores', state }, 'the chart')
      expect(page.find('.forge-card-content').textContent).toBe(text)
    })

    it('explain a point without inventing values', async () => {
      const tip = (properties) => show(ChartTooltip, { active: true, ...properties })
      await tip({ active: false, payload: [{ name: 'CPU', value: 1 }] })
      expect(page.text()).toBe('')
      await tip({})
      expect(page.text()).toBe('')
      await tip({ payload: [{ name: 'CPU', value: null }] })
      expect(page.text()).toBe('')
      await tip({ label: '12:00', payload: [
        { name: 'CPU', dataKey: 'cpu', value: 0, unit: '%', color: 'red' }, { dataKey: 'latency', value: 12, unit: ' ms', stroke: 'blue' }, { name: 'Requests', value: 3 }, { name: 'Memory', value: null },
      ] })
      expect(page.text()).toBe('12:00CPU0%latency12 msRequests3')
      await show('svg', null, createElement(SeriesGradient, { id: 'test', color: 'red' }))
      expect(page.all('stop')).toHaveLength(3)
    })

    it('stand still for people who asked for less motion', async () => {
      const listeners = new Set()
      let reduce = true
      vi.stubGlobal('matchMedia', () => ({ get matches() { return reduce }, addEventListener: (_, change) => listeners.add(change), removeEventListener: (_, change) => listeners.delete(change) }))
      await show(SeriesChart, { data: [{ time: '12:00', cpu: 1 }], lines: [['cpu', 'CPU', 'red']] })
      expect(page.find('.recharts-responsive-container')).not.toBeNull()
      reduce = false
      await act(async () => listeners.forEach((change) => change()))
      expect(listeners.size).toBeGreaterThan(0)
      await show('p', null)
      expect(listeners.size).toBe(0)
    })
  })

  describe('words', () => {
    it.each([
      ['running', 'Running', 'text-emerald-200'], ['OutOfSync', 'Out of sync', 'text-amber-200'], ['CrashLoopBackOff', 'CrashLoopBackOff', 'text-rose-200'],
      ['crash_loop_back_off', 'Crash loop back off', 'text-rose-200'], ['pull_request_created', 'Pull request created', 'text-cyan-200'],
      ['shutting-down', 'Shutting down', 'text-slate-300'], [undefined, 'Unknown', 'text-slate-300'],
    ])('turn the status %s into %s', async (status, text, tone) => {
      await show(StatusBadge, { status })
      expect(page.text()).toBe(text)
      expect(page.find('.forge-status-badge').classList.contains(tone)).toBe(true)
    })

    it('tell the time as people do', async () => {
      const now = Date.parse('2026-12-25T12:00:00Z')
      const ago = (seconds) => relativeTime(now - seconds * 1000, now)
      expect([10, 60, 7200, 86400, 1209600, 5184000, 63072000].map(ago)).toEqual(['just now', '1 minute ago', '2 hours ago', 'yesterday', '2 weeks ago', '2 months ago', '2 years ago'])
      expect([relativeTime(''), relativeTime('soon')]).toEqual(['', ''])
      expect([lineTime('soon'), lineTime('')]).toEqual(['No time', 'No time'])
      await show('p', null, createElement(Time, { value: '2026-12-25T12:00:07Z', seconds: true }), createElement(Time, { value: null }), createElement(Time, { value: '', missing: 'Never' }))
      expect(page.text()).toMatch(/^Dec 2\d, \d\d:\d\d:07Not recordedNever$/)
      expect(page.find('time').title).toContain('Dec 2')
      await show(Time, { value: '2026-12-25T12:00:07Z', exact: true })
      expect(page.text()).toBe(page.find('time').title)
    })

    it('count and measure', () => {
      expect([counted(1, 'file'), counted(0, 'file'), counted(12345, 'file')]).toEqual(['1 file', '0 files', '12,345 files'])
      expect([fileSize(1), fileSize(5452595)]).toEqual(['1 KB', '5.2 MB'])
      expect([environmentLabel('prod'), environmentLabel('qa'), environmentLabel()]).toEqual(['Production', 'qa', 'Not set'])
      expect(['CI/CD', 'docker_compose', 'Self-Healing DevOps', 'web_app', ''].map(projectTypeLabel)).toEqual(['CI/CD', 'Docker Compose', 'Self-Healing DevOps', 'Web app', 'Project'])
    })

    it('link a commit only when its repository is known', async () => {
      const sha = 'a'.repeat(40)
      await show(Commit, { sha, repository: 'https://github.com/owner/shop.git' })
      expect(page.find('a').getAttribute('href')).toBe(`https://github.com/owner/shop/commit/${sha}`)
      expect(page.text()).toBe('a'.repeat(12))
      await show(Commit, { sha })
      expect(page.find('a')).toBeNull()
      await show(Commit, {})
      expect(page.text()).toBe('None yet')
    })
  })
})
