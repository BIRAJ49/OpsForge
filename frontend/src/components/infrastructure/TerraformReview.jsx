import { Trash2 } from 'lucide-react'
import { useState } from 'react'
import { api, apiErrorMessage, unwrap } from '../../services/api'
import { PLAN_SUMMARY } from '../../utils/infrastructure'
import { summarizeTerraformPlan } from '../../utils/terraformPlan'
import { Badge } from '../ui/Badge'
import { Button } from '../ui/Button'
import { Card, CardContent, CardHeader } from '../ui/Card'
import { FileDrop } from '../ui/FileDrop'
import { Notice } from '../ui/Notice'
import { PanelError, PanelLoading } from '../ui/PanelState'
import { Snippet } from '../ui/Snippet'
import { Table } from '../ui/Table'
import { Time } from '../ui/Time'
import { confirmAction } from '../ui/confirm'

const MAX_PLAN_MB = 5
const COMMANDS = 'terraform plan -out=tfplan\nterraform show -json tfplan > plan.json'
const changes = {
  create: ['Create', 'green'], update: ['Update', 'amber'], delete: ['Delete', 'rose'], replace: ['Replace', 'rose'], read: ['Read', 'slate'], 'no-op': ['No change', 'slate'],
}
const columns = [
  { key: 'resource_type', header: 'Resource type', render: ({ resource_type: type }) => <span className="font-mono wrap-anywhere text-slate-200">{type}</span> },
  { key: 'action', header: 'Change', render: ({ action }) => <Badge tone={changes[action][1]}>{changes[action][0]}</Badge> },
  { key: 'count', header: 'Resources', className: 'tabular' },
]

function PlanSummary({ plan, busy, onRemove }) {
  const { terraform_version: version, changes: rows } = plan.summary
  return (
    <div className="grid gap-3 border-t border-slate-800 pt-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-sm text-slate-300">Plan from Terraform {version}, imported <Time value={plan.received_at} /></p>
        <Button size="sm" variant="ghost" icon={Trash2} disabled={busy} onClick={onRemove}>Remove</Button>
      </div>
      <Table label="Changes in the plan" columns={columns} data={rows.map((row) => ({ ...row, id: `${row.resource_type}:${row.action}` }))} emptyMessage="This plan changes nothing." />
    </div>
  )
}

/** Takes the result of useLoad for the last plan. */
export default function TerraformReview({ data: plan, loading, problem, retry, update }) {
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  async function run(operation, message) {
    setBusy(true)
    setError('')
    try {
      await operation()
    } catch (failure) {
      setError(apiErrorMessage(failure, message))
    } finally {
      setBusy(false)
    }
  }

  async function importPlan(file) {
    if (!file) return
    if (file.size > MAX_PLAN_MB * 1024 * 1024) {
      setError(`This file is larger than ${MAX_PLAN_MB} MB.`)
      return
    }
    await run(async () => {
      // Read here. Only resource types, action names and counts leave the browser.
      const summary = summarizeTerraformPlan(JSON.parse(await file.text()))
      const saved = unwrap(await api.put(PLAN_SUMMARY, summary)).plan
      update(() => saved)
    }, 'This is not a Terraform plan in JSON. Create it with the two commands below, then choose plan.json.')
  }

  async function remove() {
    const agreed = await confirmAction({ title: 'Remove this plan?', text: 'Only the summary saved in OpsForge is deleted. Your Terraform files and resources stay as they are.', action: 'Remove plan', danger: true })
    if (agreed) await run(async () => { await api.delete(PLAN_SUMMARY); update(() => null) }, 'The plan could not be removed. Try again in a moment.')
  }

  return (
    <Card>
      <CardHeader title="Terraform plan review" description="See what a plan creates, changes and deletes before you apply it. Names and values stay in your browser. OpsForge saves only resource types, actions and counts." />
      <CardContent className="grid gap-5">
        <FileDrop label="Terraform plan as JSON" accept=".json,application/json" prompt={busy ? 'Reading the plan…' : 'Choose plan.json or drop it here'} hint={`Up to ${MAX_PLAN_MB} MB`} passOn disabled={busy || loading} onChoose={(file) => { void importPlan(file) }} />
        {error && <Notice tone="error">{error}</Notice>}
        <Snippet label="How to create plan.json" text={COMMANDS} onProblem={setError} />
        {problem && <PanelError onRetry={retry}>{problem}</PanelError>}
        {loading && <PanelLoading label="Loading your last plan…" rows={2} />}
        {plan && <PlanSummary plan={plan} busy={busy} onRemove={remove} />}
      </CardContent>
    </Card>
  )
}
