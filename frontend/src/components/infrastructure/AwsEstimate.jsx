import { Calculator } from 'lucide-react'
import { useId, useState } from 'react'
import { api, apiErrorMessage, isUnreachable, unwrap } from '../../services/api'
import { Button } from '../ui/Button'
import { Card, CardContent, CardHeader } from '../ui/Card'
import { FactGrid } from '../ui/FactGrid'
import { Field } from '../ui/Field'
import { Notice } from '../ui/Notice'
import { Time } from '../ui/Time'

const NO_PRICE = 'AWS did not return a public price for this instance type in your region. Check the type, then try again.'
const numbers = [
  { name: 'instance_count', label: 'Instances', min: 1, max: 100, value: 1 },
  { name: 'hours', label: 'Hours per instance', min: 1, max: 744, value: 730, hint: '730 hours are one month.' },
  { name: 'gp3_gib', label: 'gp3 storage in GiB', min: 0, max: 100000, value: 30, hint: 'Priced for one month.' },
]
const dollars = new Intl.NumberFormat('en', { style: 'currency', currency: 'USD' })

function NumberField({ id, name, label, hint, value, ...limits }) {
  return (
    <Field id={id} label={label} hint={hint}>
      <input id={id} name={name} type="number" className="forge-field" required defaultValue={value} aria-describedby={hint && `${id}-hint`} {...limits} />
    </Field>
  )
}

export default function AwsEstimate({ connected }) {
  const id = useId()
  const [result, setResult] = useState(null)
  const [problem, setProblem] = useState('')
  const [busy, setBusy] = useState(false)

  async function estimate(event) {
    event.preventDefault()
    if (busy) return
    const form = new FormData(event.currentTarget)
    const inputs = { instance_type: form.get('instance_type').trim(), ...Object.fromEntries(numbers.map(({ name }) => [name, Number(form.get(name))])) }
    setBusy(true)
    setResult(null)
    setProblem('')
    try {
      setResult(unwrap(await api.post('/infrastructure/aws-estimate', inputs, { timeout: 45000 })))
    } catch (failure) {
      setProblem(isUnreachable(failure) ? NO_PRICE : apiErrorMessage(failure, NO_PRICE))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Card>
      <CardHeader title="Cost estimate" description="Public AWS prices in US dollars for Linux on-demand instances with gp3 storage." />
      <CardContent className="grid gap-5">
        <form className="grid gap-5" onChange={() => setResult(null)} onSubmit={(event) => { void estimate(event) }}>
          <div className="grid items-start gap-5 sm:grid-cols-2 xl:grid-cols-4">
            <Field id={`${id}-type`} label="Instance type">
              <input id={`${id}-type`} name="instance_type" className="forge-field" required pattern="[a-z0-9]+\.[a-z0-9]+" title="For example t3.micro" defaultValue="t3.micro" />
            </Field>
            {numbers.map((field) => <NumberField key={field.name} id={`${id}-${field.name}`} {...field} />)}
          </div>
          <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
            <Button type="submit" icon={Calculator} loading={busy} disabled={!connected}>Estimate cost</Button>
            {!connected && <p className="text-sm text-slate-400">Save a role first. OpsForge asks AWS for prices with it.</p>}
          </div>
        </form>
        {problem && <Notice tone="error">{problem}</Notice>}
        {result && (
          <output className="grid gap-3 border-t border-slate-800 pt-5">
            <FactGrid items={[
              ['Instances', dollars.format(result.compute)],
              ['Storage', dollars.format(result.storage)],
              ['Total', <strong key="total">{dollars.format(result.total)}</strong>],
              ['Prices', <span key="prices">{result.region}, <Time value={result.observed_at} /></span>],
            ]} />
            <p className="max-w-prose text-sm text-slate-400">Not included: extra IOPS and throughput, snapshots, public IP addresses, traffic, other services, taxes and your discounts.</p>
          </output>
        )}
      </CardContent>
    </Card>
  )
}
