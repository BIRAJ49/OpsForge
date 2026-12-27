// @vitest-environment happy-dom
import { act, createElement } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import Infrastructure from '../src/pages/Infrastructure'
import { api } from '../src/services/api'
import { summarizeTerraformPlan } from '../src/utils/terraformPlan'

const connection = { role_arn: 'arn:aws:iam::123456789012:role/OpsForgeReadOnly', region: 'eu-north-1' }
const view = { enabled: true, connection, default_region: 'us-east-1', external_id: 'workspace-specific-external-id' }
const timestamp = '2026-12-26T00:00:00Z'
const plan = {
  format_version: '1.2',
  terraform_version: '1.9.0',
  resource_changes: [
    { address: 'aws_instance.secret', type: 'aws_instance', change: { actions: ['delete', 'create'], before: { password: 'private-value' } } },
    { type: 'aws_instance', change: { actions: ['create', 'delete'] } },
    { type: 'aws_vpc', change: { actions: ['update'] } },
  ],
}
const summary = summarizeTerraformPlan(plan)
const response = data => ({ data: { data } })
const snapshot = { account: '123456789012', region: 'eu-north-1', observed_at: timestamp, groups: [
  { kind: 'EC2', status: 'partial', items: [{ id: 'i-live', state: 'running', detail: 't3.micro' }] },
  { kind: 'EBS', status: 'ok', items: [] },
  { kind: 'VPC', status: 'unavailable', items: [] },
] }

describe('infrastructure workspace', () => {
  let root
  let container
  beforeEach(() => {
    vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
    vi.stubGlobal('confirm', vi.fn(() => true))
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
  const button = (container, label) => [...container.querySelectorAll('button')].find(item => item.textContent.includes(label))
  async function click(label) {
    await act(async () => button(container, label).click())
  }
  async function submit(label) {
    await act(async () => button(container, label).closest('form').dispatchEvent(new Event('submit', { bubbles: true, cancelable: true })))
  }
  async function file(value) {
    const input = container.querySelector('input[type="file"]')
    Object.defineProperty(input, 'files', { configurable: true, value: value ? [value] : [] })
    await act(async () => input.dispatchEvent(new Event('change', { bubbles: true })))
  }
  function mockGet(connectionView = view, savedPlan = null) {
    return vi.spyOn(api, 'get').mockImplementation(async path => response(
      path.endsWith('/aws-connection') ? connectionView :
        path.endsWith('/plan-summary') ? { plan: savedPlan } :
          path.endsWith('/aws-inventory') ? snapshot : [],
    ))
  }
  async function render() {
    await act(async () => root.render(createElement(Infrastructure)))
  }

  it('saves connections, fetches scoped observations, quotes public rates and disconnects', async () => {
    const get = mockGet()
    const put = vi.spyOn(api, 'put').mockResolvedValue(response(view))
    const post = vi.spyOn(api, 'post').mockResolvedValue(response({
      region: connection.region, observed_at: timestamp, compute: '8.00', storage: '2.40', total: '10.40',
    }))
    const remove = vi.spyOn(api, 'delete').mockResolvedValue(response({ ...view, connection: null }))
    await render()
    expect(container.textContent).toContain(view.external_id)
    await submit('Save read-only role')
    expect(put).toHaveBeenCalledWith('/infrastructure/aws-connection', connection)
    await click('Fetch inventory')
    expect(get).toHaveBeenCalledWith('/infrastructure/aws-inventory', { timeout: 45000 })
    expect(container.textContent).toContain('i-live')
    expect(container.textContent).toContain('Partial inventory')
    expect(container.textContent).toContain('No resources returned.')
    expect(container.textContent).toContain('VPC · Unavailable')
    await submit('Get public price estimate')
    expect(post).toHaveBeenCalledWith('/infrastructure/aws-estimate', { instance_type: 't3.micro', instance_count: 1, hours: 730, gp3_gib: 30 }, { timeout: 45000 })
    expect(container.textContent).toContain('$10.40 USD')
    await click('Disconnect AWS')
    expect(remove).toHaveBeenCalledWith('/infrastructure/aws-connection')
    expect(container.textContent).not.toContain('i-live')
    expect(container.textContent).not.toContain('$10.40')
    expect(button(container, 'Fetch inventory').disabled).toBe(true)
  })

  it('imports only safe summary data and removes it', async () => {
    mockGet()
    const put = vi.spyOn(api, 'put').mockResolvedValue(response({ plan: { summary, received_at: timestamp } }))
    const remove = vi.spyOn(api, 'delete').mockResolvedValue(response({ plan: null }))
    await render()
    await file(null)
    await file({ size: 6 * 1024 * 1024 })
    expect(container.textContent).toContain('5 MiB')
    expect(put).not.toHaveBeenCalled()
    await file({ size: 100, text: async () => 'not-json' })
    expect(container.querySelector('[role="alert"]')).toBeTruthy()
    await file({ size: 500, text: async () => JSON.stringify(plan) })
    expect(put).toHaveBeenCalledWith('/infrastructure/plan-summary', summary)
    expect(JSON.stringify(put.mock.calls)).not.toContain('private-value')
    expect(container.textContent).toContain('aws_instance')
    expect(container.textContent).toContain('replace')
    await click('Remove plan summary')
    expect(remove).toHaveBeenCalledWith('/infrastructure/plan-summary')
    expect(container.textContent).not.toContain('aws_instance')
  })

  it('does not display fabricated prices or inventory after failed requests', async () => {
    const get = mockGet()
    const post = vi.spyOn(api, 'post').mockRejectedValue(new Error('Unavailable'))
    vi.spyOn(api, 'put').mockRejectedValue(new Error('Unavailable'))
    vi.spyOn(api, 'delete').mockRejectedValue(new Error('Unavailable'))
    await render()
    get.mockRejectedValue(new Error('Unavailable'))
    await submit('Save read-only role')
    expect(container.querySelector('[role="alert"]')).toBeTruthy()
    await click('Fetch inventory')
    expect(container.textContent).toContain('No AWS inventory fetched.')
    await submit('Get public price estimate')
    expect(post).toHaveBeenCalled()
    expect(container.textContent).not.toContain('Estimated total')
    await click('Disconnect AWS')
    expect(button(container, 'Disconnect AWS')).toBeTruthy()
  })

  it('validates plan types, actions, and bounds', () => {
    expect(summary.changes).toEqual([
      { resource_type: 'aws_instance', action: 'replace', count: 2 },
      { resource_type: 'aws_vpc', action: 'update', count: 1 },
    ])
    for (const invalid of [
      null, { ...plan, format_version: '2.0' }, { ...plan, terraform_version: 'invalid' },
      { ...plan, resource_changes: null }, { ...plan, resource_changes: Array(1001).fill(plan.resource_changes[0]) },
      { ...plan, errored: true }, { ...plan, resource_changes: [{ type: 'aws_instance', change: { actions: ['unknown'] } }] },
      { ...plan, resource_changes: [{ type: 'arbitrary private', change: { actions: ['create'] } }] },
      { ...plan, resource_changes: Array.from({ length: 201 }, (_, i) => ({ type: 'aws_type_' + i, change: { actions: ['create'] } })) },
    ]) expect(() => summarizeTerraformPlan(invalid)).toThrow()
    expect(summarizeTerraformPlan({ ...plan, resource_changes: [] }).changes).toEqual([])
  })
})
