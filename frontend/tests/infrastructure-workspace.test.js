// @vitest-environment happy-dom
import { act, createElement } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import Infrastructure from '../src/pages/Infrastructure'
import { api } from '../src/services/api'
import { summarizeTerraformPlan } from '../src/utils/terraformPlan'
import { later, refused, response, setUpPage, unreachable } from './page'

const CONNECTION = '/infrastructure/aws-connection'
const INVENTORY = '/infrastructure/aws-inventory'
const PLAN = '/infrastructure/plan-summary'
const hidden = ['private', 'value'].join('-')
const role = { role_arn: 'arn:aws:iam::123456789012:role/OpsForgeReadOnly', region: 'eu-north-1' }
const connected = { enabled: true, connection: role, default_region: 'us-east-1', external_id: 'workspace-specific-external-id' }
const observedAt = '2026-12-26T00:00:00Z'
const inventory = {
  account: '123456789012', region: 'eu-north-1', observed_at: observedAt, groups: [
    { kind: 'EC2', status: 'partial', items: [{ id: 'i-live', state: 'shutting-down', detail: 't3.micro' }] },
    { kind: 'EBS', status: 'ok', items: [] },
    { kind: 'VPC', status: 'unavailable', items: [] },
    { kind: 'Queue', status: 'ok', items: [{ id: 'q-1', state: 'available', detail: 'standard' }] },
  ],
}
const plan = {
  format_version: '1.2',
  terraform_version: '1.9.0',
  resource_changes: [
    { address: 'aws_instance.secret', type: 'aws_instance', change: { actions: ['delete', 'create'], before: { password: hidden } } },
    { type: 'aws_instance', change: { actions: ['create', 'delete'] } },
    { type: 'aws_vpc', change: { actions: ['update'] } },
  ],
}
const summary = summarizeTerraformPlan(plan)
const templates = [{ id: 'network', name: 'AWS network', content: 'module "network" {}' }, { id: 'bucket', name: 'S3 bucket', content: 'module "bucket" {}' }]

describe('infrastructure', () => {
  const page = setUpPage()
  let answers
  beforeEach(() => {
    vi.stubGlobal('confirm', vi.fn(() => true))
    answers = {
      [CONNECTION]: () => connected,
      [INVENTORY]: () => inventory,
      [PLAN]: () => ({ plan: null }),
      '/infrastructure/templates': () => templates,
    }
    vi.spyOn(api, 'get').mockImplementation(async (path) => response(answers[path]()))
  })
  const open = () => page.show(createElement(Infrastructure))
  const card = (title) => page.all('.forge-card').find((node) => node.querySelector('h2')?.textContent === title)
  const alertOf = (title) => card(title).querySelector('[role="alert"]')?.textContent
  const estimateForm = () => card('Cost estimate').querySelector('form')
  const submit = (form) => act(async () => form.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true })))

  describe('AWS', () => {
    it('saves the role and lists what is in the account', async () => {
      const put = vi.spyOn(api, 'put').mockResolvedValue(response(connected))
      await open()
      expect(page.text()).toContain(connected.external_id)
      await page.submit('#aws-role')
      expect(put).toHaveBeenCalledWith(CONNECTION, role)
      expect(page.find('.notice').textContent).toBe('Role saved.')
      await page.press('List resources')
      expect(api.get).toHaveBeenCalledWith(INVENTORY, { timeout: 45000 })
      const groups = Object.fromEntries([...card('AWS resources').querySelectorAll('section:has(h3)')].map((node) => [node.querySelector('h3').textContent, node.textContent]))
      expect(groups['EC2 instances']).toContain('Only the first 1 are listed.')
      expect(groups['EC2 instances']).toContain('i-liveStateShutting downDetailst3.micro')
      expect(groups['EBS volumes']).toContain('None in this region.')
      expect(groups.VPCs).toContain('AWS did not return these. Check the read permissions of the role.')
      expect(groups.Queue).toContain('q-1')
    })

    it('estimates the cost from public prices and forgets it when the form changes', async () => {
      const post = vi.spyOn(api, 'post').mockResolvedValue(response({ region: 'eu-north-1', observed_at: observedAt, compute: '8.00', storage: '2.40', total: '10.40' }))
      await open()
      await submit(estimateForm())
      expect(post).toHaveBeenCalledWith('/infrastructure/aws-estimate', { instance_type: 't3.micro', instance_count: 1, hours: 730, gp3_gib: 30 }, { timeout: 45000 })
      expect(estimateForm().parentElement.querySelector('output').textContent).toContain('Instances$8.00Storage$2.40Total$10.40')
      await page.type('[name="hours"]', '100')
      expect(page.text()).not.toContain('$10.40')
      post.mockRejectedValueOnce(refused('SERVICE_UNAVAILABLE', 503)).mockRejectedValueOnce(refused('RATE_LIMITED', 429))
      await submit(estimateForm())
      expect(alertOf('Cost estimate')).toContain('AWS did not return a public price for this instance type')
      await submit(estimateForm())
      expect(alertOf('Cost estimate')).toBe('Too many requests. Try again later.')
    })

    it('forgets the role only after asking', async () => {
      const remove = vi.spyOn(api, 'delete').mockResolvedValue(response({ ...connected, connection: null }))
      vi.mocked(confirm).mockReturnValueOnce(false)
      await open()
      await page.press('List resources')
      await page.press('Disconnect')
      expect(remove).not.toHaveBeenCalled()
      await page.press('Disconnect')
      expect(remove).toHaveBeenCalledWith(CONNECTION)
      expect(page.find('.notice').textContent).toBe('AWS disconnected.')
      expect(page.text()).not.toContain('i-live')
      expect(page.control('List resources')).toBeUndefined()
      expect(page.find('#aws-role select').value).toBe('us-east-1')
      expect(page.control('Estimate cost').disabled).toBe(true)
      expect(page.text()).toContain('Save a role first. OpsForge asks AWS for prices with it.')
    })

    it('says what to check after a refusal and shows nothing made up', async () => {
      vi.spyOn(api, 'put').mockRejectedValue(refused('VALIDATION_ERROR', 422))
      vi.spyOn(api, 'delete').mockRejectedValue(unreachable())
      answers[INVENTORY] = () => { throw refused('SERVICE_UNAVAILABLE', 503) }
      await open()
      await page.submit('#aws-role')
      expect(alertOf('AWS resources')).toBe('Check the information you entered.')
      await page.press('List resources')
      expect(alertOf('AWS resources')).toContain('AWS did not accept the role.')
      expect(card('AWS resources').querySelector('table')).toBeNull()
      await page.press('Disconnect')
      expect(alertOf('AWS resources')).toBe('AWS could not be disconnected. Try again in a moment.')
      expect(page.control('Disconnect')).toBeDefined()
    })

    it('says when an admin has to switch it on', async () => {
      answers[CONNECTION] = () => ({ ...connected, enabled: false })
      await open()
      expect(page.text()).toContain('AWS access is switched off on this server.')
      expect(card('Cost estimate')).toBeUndefined()
      expect(page.control('List resources')).toBeUndefined()
      expect(page.control('Save role').disabled).toBe(false)
    })
  })

  describe('Terraform', () => {
    async function drop(file) {
      const input = page.find('input[type="file"]')
      Object.defineProperty(input, 'files', { configurable: true, value: file ? [file] : [] })
      await act(async () => input.dispatchEvent(new Event('change', { bubbles: true })))
    }

    it('reads a plan here and saves only types, actions and counts', async () => {
      const put = vi.spyOn(api, 'put').mockResolvedValue(response({ plan: { summary, received_at: observedAt } }))
      await open()
      await drop(null)
      await drop({ size: 6 * 1024 * 1024 })
      expect(alertOf('Terraform plan review')).toBe('This file is larger than 5 MB.')
      await drop({ size: 100, text: async () => 'not json' })
      expect(alertOf('Terraform plan review')).toContain('This is not a Terraform plan in JSON.')
      expect(put).not.toHaveBeenCalled()
      await drop({ size: 500, text: async () => JSON.stringify(plan) })
      expect(put).toHaveBeenCalledWith(PLAN, summary)
      expect(JSON.stringify(put.mock.calls)).not.toContain(hidden)
      expect(alertOf('Terraform plan review')).toBeUndefined()
      expect(page.texts('tbody tr')).toEqual(['aws_instanceReplace2', 'aws_vpcUpdate1'])
    })

    it('removes a saved plan only after asking', async () => {
      const remove = vi.spyOn(api, 'delete').mockRejectedValueOnce(unreachable()).mockResolvedValue(response({ plan: null }))
      vi.mocked(confirm).mockReturnValueOnce(false)
      answers[PLAN] = () => ({ plan: { summary, received_at: observedAt } })
      await open()
      expect(page.text()).toContain('Plan from Terraform 1.9.0')
      await page.press('Remove')
      expect(remove).not.toHaveBeenCalled()
      await page.press('Remove')
      expect(alertOf('Terraform plan review')).toBe('The plan could not be removed. Try again in a moment.')
      await page.press('Remove')
      expect(page.find('tbody')).toBeNull()
    })

    it('shows the chosen template to copy', async () => {
      vi.spyOn(navigator.clipboard, 'writeText').mockRejectedValue(new Error('denied'))
      await open()
      const box = card('Terraform templates')
      expect(box.querySelector('pre').textContent).toBe(templates[0].content)
      await page.choose('select[id$="-template"]', 'bucket')
      expect(box.querySelector('pre').textContent).toBe(templates[1].content)
      await page.click(box.querySelector('button'))
      expect(alertOf('Terraform templates')).toContain('did not allow copying')
    })

    it('refuses anything that is not a finished plan', () => {
      expect(summary.changes).toEqual([
        { resource_type: 'aws_instance', action: 'replace', count: 2 },
        { resource_type: 'aws_vpc', action: 'update', count: 1 },
      ])
      for (const invalid of [
        null, { ...plan, format_version: '2.0' }, { ...plan, terraform_version: 'invalid' },
        { ...plan, resource_changes: null }, { ...plan, resource_changes: Array(1001).fill(plan.resource_changes[0]) },
        { ...plan, errored: true }, { ...plan, resource_changes: [{ type: 'aws_instance', change: { actions: ['unknown'] } }] },
        { ...plan, resource_changes: [{ type: 'arbitrary private', change: { actions: ['create'] } }] },
        { ...plan, resource_changes: Array.from({ length: 201 }, (_, index) => ({ type: `aws_type_${index}`, change: { actions: ['create'] } })) },
      ]) expect(() => summarizeTerraformPlan(invalid)).toThrow()
      expect(summarizeTerraformPlan({ ...plan, resource_changes: [] }).changes).toEqual([])
    })
  })

  it('shows the other cards together with the first, so that nothing moves', async () => {
    const first = later(connected)
    api.get.mockImplementation((path) => (path === CONNECTION ? first.promise : Promise.resolve(response(answers[path]()))))
    await open()
    expect(page.texts('h2')).toEqual(['AWS resources'])
    await first.arrive()
    expect(page.texts('h2')).toEqual(['AWS resources', 'Cost estimate', 'Terraform plan review', 'Terraform templates'])
    expect(api.get).toHaveBeenCalledTimes(3)
  })

  it('names each part that cannot be loaded, and one retry loads all of them', async () => {
    api.get.mockRejectedValue(unreachable())
    await open()
    expect(page.texts('[role="alert"]')).toEqual([
      'The AWS connection could not be loaded. Check your connection, then try again.',
      'Your last plan could not be loaded. Check your connection, then try again.',
      'The templates could not be loaded. Check your connection, then try again.',
    ])
    api.get.mockClear().mockImplementation(async (path) => response(answers[path]()))
    await page.press('Retry')
    expect(api.get).toHaveBeenCalledTimes(3)
    expect(page.all('[role="alert"]')).toHaveLength(0)
    expect(page.find('#aws-role')).not.toBeNull()
  })
})
