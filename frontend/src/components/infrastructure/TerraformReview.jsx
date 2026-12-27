import { useEffect, useState } from 'react'
import { Button } from '../ui/Button'
import { Card, CardContent, CardHeader } from '../ui/Card'
import { api, apiErrorMessage, unwrap } from '../../services/api'
import { summarizeTerraformPlan } from '../../utils/terraformPlan'

const PATH = '/infrastructure/plan-summary'
const MAX_PLAN_BYTES = 5 * 1024 * 1024

export default function TerraformReview() {
  const [plan, setPlan] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    let active = true
    api.get(PATH).then(unwrap).then(data => { if (active) setPlan(data.plan) })
      .catch(failure => { if (active) setError(apiErrorMessage(failure, 'Could not load plan summary.')) })
      .finally(() => { if (active) setLoading(false) })
    return () => { active = false }
  }, [])

  async function importPlan(event) {
    const file = event.target.files?.[0]
    event.target.value = ''
    if (!file) return
    setError('')
    if (file.size > MAX_PLAN_BYTES) {
      setError('Plan JSON must be 5 MiB or smaller.')
      return
    }
    setBusy(true)
    try {
      // Parse locally. Only resource types, action names and counts leave the browser.
      const summary = summarizeTerraformPlan(JSON.parse(await file.text()))
      setPlan(unwrap(await api.put(PATH, summary)).plan)
    } catch (failure) {
      setError(apiErrorMessage(failure, 'Could not import the plan. Use a valid Terraform plan JSON with supported resource changes.'))
    } finally {
      setBusy(false)
    }
  }

  async function remove() {
    if (!window.confirm('Remove this saved plan summary?')) return
    setBusy(true)
    setError('')
    try {
      await api.delete(PATH)
      setPlan(null)
    } catch (failure) {
      setError(apiErrorMessage(failure, 'Could not remove plan summary.'))
    } finally {
      setBusy(false)
    }
  }

  return <Card>
    <CardHeader title="Terraform plan review" description="Import an actual saved plan using terraform show -json. Raw plan values stay in your browser; only a bounded summary is saved." />
    <CardContent className="space-y-3">
      <label className="block text-sm">Plan JSON<input className="mt-2 block w-full text-sm" type="file" accept=".json,application/json" disabled={busy || loading} onChange={importPlan} /></label>
      <p className="text-xs text-slate-400">Generate the plan in your trusted Terraform workspace. OpsForge does not execute Terraform, transmit configuration values, or apply changes. Imported summaries are user-reported, not independently verified.</p>
      {error && <p role="alert" className="text-amber-200">{error}</p>}
      {loading && <p role="status">Loading plan summary…</p>}
      {plan && <>
        <p className="text-sm text-slate-400">Terraform {plan.summary.terraform_version} · Imported {new Date(plan.received_at).toLocaleString()}</p>
        <table className="w-full text-left text-sm">
          <thead><tr><th className="p-2">Resource type</th><th>Change</th><th>Count</th></tr></thead>
          <tbody>{plan.summary.changes.map(row => <tr className="border-t border-slate-800" key={`${row.resource_type}:${row.action}`}><td className="p-2 font-mono break-all">{row.resource_type}</td><td>{row.action}</td><td>{row.count}</td></tr>)}</tbody>
        </table>
        {plan.summary.changes.length === 0 && <p>No resource changes reported.</p>}
        <Button variant="secondary" disabled={busy} onClick={remove}>Remove plan summary</Button>
      </>}
    </CardContent>
  </Card>
}
