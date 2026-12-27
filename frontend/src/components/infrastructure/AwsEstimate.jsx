import { useState } from 'react'
import { Button } from '../ui/Button'
import { Card, CardContent, CardHeader } from '../ui/Card'
import { api, apiErrorMessage, unwrap } from '../../services/api'

export default function AwsEstimate({ connection, enabled }) {
  const [inputs, setInputs] = useState({ instance_type: 't3.micro', instance_count: 1, hours: 730, gp3_gib: 30 })
  const [result, setResult] = useState(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  async function estimate(event) {
    event.preventDefault()
    if (!connection || !enabled) return
    setBusy(true)
    setResult(null)
    setError('')
    try {
      setResult(unwrap(await api.post('/infrastructure/aws-estimate', inputs, { timeout: 45000 })))
    } catch (failure) {
      setError(apiErrorMessage(failure, 'Could not obtain AWS public prices.'))
    } finally {
      setBusy(false)
    }
  }

  function update(key, value) {
    setInputs(current => ({ ...current, [key]: value }))
    setResult(null)
  }

  return <Card>
    <CardHeader title="EC2 and EBS cost estimate" description="AWS public USD rates for Linux shared on-demand instances and gp3 storage. Not a bill or complete Terraform plan estimate." />
    <CardContent className="space-y-4">
      <form className="grid gap-3 sm:grid-cols-2" onSubmit={estimate}>
        <label className="grid gap-1">Instance type<input className="forge-field" disabled={busy} required pattern="[a-z0-9]+\.[a-z0-9]+" value={inputs.instance_type} onChange={event => update('instance_type', event.target.value)} /></label>
        {[
          ['instance_count', 'Instance count', 1, 100],
          ['hours', 'Hours per instance', 1, 744],
          ['gp3_gib', 'Total gp3 GiB-month', 0, 100000],
        ].map(([key, label, min, max]) => <label key={key} className="grid gap-1">{label}
          <input className="forge-field" disabled={busy} required type="number" min={min} max={max} value={inputs[key]} onChange={event => update(key, Number(event.target.value))} />
        </label>)}
        <Button type="submit" loading={busy} disabled={!enabled || !connection}>Get public price estimate</Button>
      </form>
      {error && <p role="alert" className="text-amber-200">{error}</p>}
      {result && <div className="space-y-2 border-t border-slate-800 pt-3">
        <p className="text-sm text-slate-400">{result.region} · {new Date(result.observed_at).toLocaleString()}</p>
        <dl className="grid grid-cols-2 gap-2">
          <dt>EC2 usage</dt><dd className="text-right tabular-nums">${result.compute}</dd>
          <dt>gp3 storage</dt><dd className="text-right tabular-nums">${result.storage}</dd>
          <dt className="font-semibold">Estimated total</dt><dd className="text-right font-semibold tabular-nums">${result.total} USD</dd>
        </dl>
      </div>}
      <p className="text-xs text-slate-400">Excludes extra IOPS and throughput, snapshots, public IPs, network transfer, taxes, other services and account discounts. Storage is a full GiB-month assumption.</p>
    </CardContent>
  </Card>
}
