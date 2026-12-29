// @vitest-environment happy-dom

import { act, createElement } from 'react'
import { createRoot } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import Security from '../src/pages/Security'
import { api } from '../src/services/api'

const response = data => ({ data: { data } })
const refused = code => ({ response: { data: { error_code: code } } })
const scan = (id, values = {}) => ({
  id, project_id: 7, scan_type: 'source', status: 'completed', created_at: '2026-12-20T10:00:00Z',
  critical_count: 0, high_count: 0, medium_count: 0, low_count: 0,
  result_json: { ArtifactName: 'team/shop (default branch)', Results: [] }, ...values,
})
const report = {
  Results: [
    {
      Target: 'k8s/backend.yaml',
      Misconfigurations: [
        { ID: 'KSV-0014', Title: 'Root file system is not read-only', Resolution: "Change 'readOnlyRootFilesystem' to 'true'.", Severity: 'HIGH', StartLine: 19 },
        { ID: 'KSV-0099', Severity: 'STRANGE' },
      ],
    },
    { Target: 'src/settings.py', Secrets: [{ RuleID: 'aws-access-key-id', Title: 'AWS Access Key ID', Severity: 'CRITICAL', StartLine: 2 }] },
    {
      Vulnerabilities: [
        { VulnerabilityID: 'CVE-2026-0001', PkgName: 'openssl', InstalledVersion: '3.1.0', FixedVersion: '3.1.2', Severity: 'LOW' },
        { VulnerabilityID: 'CVE-2026-0002', PkgName: 'zlib', InstalledVersion: '1.3', Severity: 'MEDIUM' },
        {},
      ],
    },
  ],
}

describe('security scans', () => {
  let container, root, post, scans, projects, available, detail
  beforeEach(() => {
    vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
    container = document.createElement('div')
    document.body.append(container)
    root = createRoot(container)
    scans = []
    projects = [{ id: 7, name: 'Shop', github_repo_url: 'https://github.com/team/shop', security_scan_enabled: true }, { id: 8, name: 'Blog', security_scan_enabled: true }]
    available = true
    detail = async () => response(scan(1, { result_json: report }))
    vi.spyOn(api, 'get').mockImplementation(async path => {
      if (path === '/security/scans') return response(scans)
      if (path === '/projects') return response(projects)
      return path === '/security/scanner' ? response({ available }) : detail(path)
    })
    post = vi.spyOn(api, 'post')
  })
  afterEach(async () => {
    await act(async () => root.unmount())
    container.remove()
    vi.restoreAllMocks()
    vi.unstubAllGlobals()
  })
  const button = text => [...container.querySelectorAll('button')].find(node => node.textContent.trim() === text)
  const click = text => act(async () => button(text).click())
  const metrics = () => [...container.querySelectorAll('.dashboard-metric-value')].map(node => node.textContent)
  const choose = (name, value) => act(async () => container.querySelector(`input[name="${name}"][value="${value}"]`).click())
  async function open() {
    await act(async () => root.render(createElement(MemoryRouter, null, createElement(Security))))
    await act(async () => new Promise(resolve => setTimeout(resolve, 5)))
  }
  async function chooseProject(id) {
    const select = container.querySelector('select[name="project"]')
    select.value = id
    await act(async () => select.dispatchEvent(new Event('change', { bubbles: true })))
  }

  it('counts the newest finished scan of each project and type', async () => {
    scans = [
      scan(5, { status: 'failed' }),
      scan(4, { high_count: 1, result_json: { UnknownCount: 2 } }),
      scan(3, { critical_count: 9 }),
      scan(2, { scan_type: 'image', critical_count: 1 }),
      scan(1, { project_id: 99, scan_type: 'older-type', low_count: 3 }),
      scan(0, { scan_type: 'secrets', critical_count: 5 }),
    ]
    await open()
    expect(metrics()).toEqual(['6', '7', '1', '1'])
    const text = container.textContent
    expect(text).toContain('Container images')
    expect(text).toContain('Project 99')
    expect(text).toContain('older-type')
    expect(text).toContain('Not recorded')
    expect(text).toContain('Not known')
    expect(text).toContain('1 finding')
    expect(container.querySelector('a[href="/app/opsmind?project=7&source=security"]')).not.toBeNull()
  })

  it('lists findings by severity, with the place and the fix', async () => {
    scans = [scan(1, { critical_count: 1 })]
    await open()
    await click('View findings')
    expect(api.get).toHaveBeenCalledWith('/security/scans/1')
    const items = [...container.querySelectorAll('dialog li')].map(node => node.textContent)
    expect(items.map(text => /^(Critical|High|Medium|Low|Unknown)/.exec(text)[0])).toEqual(['Critical', 'High', 'Medium', 'Low', 'Unknown', 'Unknown'])
    expect(items[0]).toContain('AWS Access Key ID')
    expect(items[0]).toContain('src/settings.py, line 2')
    expect(items[0]).toContain('Revoke this credential')
    expect(items[1]).toContain("Change 'readOnlyRootFilesystem' to 'true'.")
    expect(items[2]).toContain('No fixed version of zlib 1.3 is known yet.')
    expect(items[3]).toContain('Update openssl 3.1.0 to 3.1.2.')
    expect(items[3]).toContain('Location not recorded')
    expect(items[4]).toContain('Review this setting.')
    expect(items[5]).toContain('Finding without a name')
    await act(async () => container.querySelector('dialog[open] [aria-label="Close dialog"]').click())
    expect(container.querySelector('dialog li')).toBeNull()
  })

  it('leaves findings below the fold to the browser', async () => {
    const many = Array.from({ length: 14 }, (_, index) => ({ RuleID: `rule-${index}`, Severity: 'HIGH' }))
    detail = async () => response(scan(1, { result_json: { Results: [{ Secrets: many }] } }))
    scans = [scan(1, { high_count: 14 })]
    await open()
    await click('View findings')
    const items = [...container.querySelectorAll('dialog li')]
    expect(items.map(node => node.className.includes('content-visibility'))).toEqual(many.map((_, index) => index >= 12))
  })

  it.each([
    [{}, 'does not prove that the project is secure'],
    [{ status: 'failed' }, 'says nothing about the project'],
    [{ status: 'failed', scan_type: 'image' }, 'Check that each image is published and public'],
  ])('explains a scan without findings %#', async (values, text) => {
    scans = [scan(1, values)]
    detail = async () => response(scan(1, { ...values, result_json: null }))
    await open()
    await click('View findings')
    expect(container.querySelector('dialog[open]').textContent).toContain(text)
  })

  it('says when findings cannot be loaded', async () => {
    scans = [scan(1)]
    detail = async () => { throw refused('NOT_FOUND') }
    await open()
    await click('View findings')
    expect(container.querySelector('[role="alert"]').textContent).toBe('This does not exist any more, or it belongs to another account.')
    detail = async () => { throw new Error('private detail') }
    await click('Retry')
    expect(container.querySelector('[role="alert"]').textContent).toBe('The findings could not be loaded. Check your connection, then try again.')
    detail = async () => response(scan(1, { result_json: report }))
    await click('Retry')
    expect(container.querySelectorAll('dialog li')).toHaveLength(6)
  })

  it.each([[0, 'no findings'], [1, '1 finding'], [3, '3 findings']])('scans the linked repository and adds the result (%i)', async (count, text) => {
    post.mockResolvedValue(response(scan(2, { high_count: count })))
    await open()
    await click('Run a scan')
    expect(container.querySelector('input[type="file"]')).toBeNull()
    await click('Run scan')
    expect(post).toHaveBeenCalledWith('/security/scan/project/7?scan_type=source')
    expect(container.querySelector('dialog form')).toBeNull()
    expect(container.textContent).toContain(`All code: scan finished, ${text}.`)
    expect(metrics()).toEqual(['1', `${count}`, '0', `${count}`])
  })

  it('uploads a ZIP when the project has no repository', async () => {
    post.mockResolvedValue(response(scan(2, { project_id: 8, scan_type: 'secrets', status: 'failed' })))
    await open()
    await click('Run a scan')
    await choose('source', 'zip')
    expect(container.textContent).toContain('Deleted after the scan.')
    await chooseProject('8')
    await choose('scan', 'secrets')
    expect(container.querySelector('input[name="source"]')).toBeNull()
    expect(container.textContent).toContain('This project has no linked repository.')
    const archive = new File(['code'], 'blog.zip', { type: 'application/zip' })
    container.querySelector('input[type="file"]').files = [archive]
    await click('Run scan')
    const [url, form] = post.mock.calls[0]
    expect(url).toBe('/security/scan/project/8?scan_type=secrets')
    expect(form.get('archive').name).toBe('blog.zip')
    expect(container.querySelector('.notice').textContent).toBe('Secrets: the scan did not finish. Open it for details.')
    await act(async () => container.querySelector('[aria-label="Dismiss"]').click())
    expect(container.querySelector('.notice')).toBeNull()
  })

  it('keeps the form open and says why a scan was refused', async () => {
    post.mockRejectedValue(refused('SCAN_FILES_REQUIRED'))
    await open()
    await click('Run a scan')
    await choose('scan', 'configuration')
    expect(container.querySelector('input[name="source"]')).toBeNull()
    await click('Run scan')
    expect(container.querySelector('[role="alert"]').textContent).toBe('Generate deployment files for this project first.')
    await choose('scan', 'image')
    expect(container.querySelector('[role="alert"]')).toBeNull()
  })

  it('does not offer a scan that cannot run', async () => {
    projects = [{ id: 7, name: 'Shop', security_scan_enabled: false }]
    await open()
    await click('Run a scan')
    expect(container.textContent).toContain('Security scans are switched off for this project.')
    expect(container.querySelector('dialog a[href="/app/projects"]').textContent).toBe('Projects page')
    expect(button('Run scan').disabled).toBe(true)
    await act(async () => container.querySelector('dialog[open] [aria-label="Close dialog"]').click())
    expect(container.querySelector('dialog form')).toBeNull()
  })

  it('explains a server without a scanner', async () => {
    available = false
    await open()
    expect(button('Run a scan')).toBeUndefined()
    expect(container.textContent).toContain('this server has no scanner')
    expect(container.textContent).toContain('Nothing scanned yet.')
    expect(container.textContent).not.toContain('Run a scan to find')
  })

  it('shows no numbers when the scans cannot be loaded', async () => {
    api.get.mockRejectedValue(new Error('private detail'))
    await open()
    expect(metrics()).toEqual([])
    expect(container.querySelector('table')).toBeNull()
    expect(container.querySelector('[role="alert"]').textContent).toBe('The scans could not be loaded. Check your connection, then try again.')
    expect(container.textContent).not.toContain('private detail')
  })

  it('says how to start without scans or projects', async () => {
    await open()
    expect(container.textContent).toContain('Nothing scanned yet. Run a scan to find vulnerable packages, leaked secrets and unsafe settings.')
    expect(metrics()).toEqual([])
    projects = []
    await act(async () => root.render(createElement(MemoryRouter, { key: 'new' }, createElement(Security))))
    expect(container.querySelector('a[href="/generate"]').textContent).toBe('New project')
    expect(button('Run a scan')).toBeUndefined()
  })
})
