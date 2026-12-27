import { useEffect, useState } from 'react'
import { Button } from '../ui/Button'
import { Card, CardContent, CardHeader } from '../ui/Card'
import { api, apiErrorMessage, unwrap } from '../../services/api'
import { regions } from '../../utils/terraformPlan'
import AwsEstimate from './AwsEstimate'

const CONNECTION = '/infrastructure/aws-connection'

function InventoryRows({ snapshot }) {
  if (!snapshot) return <p className="text-sm text-slate-400">No AWS inventory fetched.</p>
  return <div className="space-y-3">
    <p className="text-sm text-slate-400">Account {snapshot.account} · {snapshot.region} · {new Date(snapshot.observed_at).toLocaleString()}</p>
    {snapshot.groups.map(group => <section key={group.kind} className="space-y-2">
      <h3 className="text-sm font-semibold">{group.kind} · {group.status === 'unavailable' ? 'Unavailable' : group.items.length}</h3>
      {group.status === 'partial' && <p className="text-xs text-amber-200">Partial inventory — more resources exist.</p>}
      {group.status === 'ok' && group.items.length === 0 && <p className="text-sm text-slate-400">No resources returned.</p>}
      {group.items.length > 0 && <div className="overflow-auto"><table className="w-full text-left text-sm">
        <thead><tr><th className="p-2">Resource ID</th><th>State</th><th>Details</th></tr></thead>
        <tbody>{group.items.map(row => <tr className="border-t border-slate-800" key={row.id}>
          <td className="p-2 font-mono">{row.id}</td><td>{row.state}</td><td>{row.detail}</td>
        </tr>)}</tbody>
      </table></div>}
    </section>)}
  </div>
}

export default function AwsInventory() {
  const [data, setData] = useState(null)
  const [role, setRole] = useState('')
  const [region, setRegion] = useState('us-east-1')
  const [snapshot, setSnapshot] = useState(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [reload, setReload] = useState(0)

  function apply(value) {
    setData(value)
    setRole(value.connection?.role_arn || '')
    setRegion(value.connection?.region || value.default_region)
    setSnapshot(null)
  }

  useEffect(() => {
    let active = true
    api.get(CONNECTION).then(unwrap).then(value => { if (active) apply(value) })
      .catch(failure => { if (active) setError(apiErrorMessage(failure, 'Could not load AWS connection.')) })
    return () => { active = false }
  }, [reload])

  async function run(operation, message) {
    setBusy(true)
    setError('')
    try { await operation() }
    catch (failure) { setError(apiErrorMessage(failure, message)) }
    finally { setBusy(false) }
  }

  function save(event) {
    event.preventDefault()
    return run(async () => apply(unwrap(await api.put(CONNECTION, { role_arn: role, region }))), 'Could not save the AWS role.')
  }

  function disconnect() {
    if (!window.confirm('Remove this account’s saved role connection? Revoke access in AWS separately if needed.')) return
    return run(async () => apply(unwrap(await api.delete(CONNECTION))), 'Could not remove the AWS role.')
  }

  function refresh() {
    setSnapshot(null)
    return run(async () => setSnapshot(unwrap(await api.get('/infrastructure/aws-inventory', { timeout: 45000 }))), 'Could not fetch AWS inventory. Verify the role, trust and read permissions.')
  }

  const connected = data?.connection
  return <>
    <Card>
      <CardHeader title="AWS read-only inventory" description="Connect a role in your own AWS account. OpsForge does not request access keys or change cloud resources." />
      <CardContent className="space-y-4">
        {error && <p role="alert" className="text-amber-200">{error}</p>}
        {data ? <>
          {!data.enabled && <p role="status" className="text-amber-200">Live AWS access is disabled by the platform operator. You may save the role, but inventory and pricing require activation.</p>}
          <form className="grid gap-3" onSubmit={save}>
            <label className="grid gap-1">Read-only role ARN<input className="forge-field" placeholder="arn:aws:iam::123456789012:role/OpsForgeReadOnly" required value={role} onChange={event => setRole(event.target.value)} /></label>
            <label className="grid gap-1">Region<select className="forge-field" value={region} onChange={event => setRegion(event.target.value)}>{regions.map(item => <option key={item}>{item}</option>)}</select></label>
            <p className="text-xs text-slate-400">The role trust must require this workspace’s external ID and trust only the operator-approved OpsForge AWS principal.</p>
            <code className="block break-all text-sm" aria-label="Role external ID">{data.external_id}</code>
            <div className="page-actions justify-start">
              <Button type="submit" loading={busy}>Save read-only role</Button>
              {connected && <Button type="button" variant="secondary" disabled={busy} onClick={disconnect}>Disconnect AWS</Button>}
              <Button type="button" variant="secondary" disabled={busy || !connected || !data.enabled} onClick={refresh}>Fetch inventory</Button>
            </div>
          </form>
          <InventoryRows snapshot={snapshot} />
        </> : error ? <Button variant="secondary" onClick={() => { setError(''); setReload(value => value + 1) }}>Retry connection status</Button> : <p role="status">Loading connection…</p>}
      </CardContent>
    </Card>
    <AwsEstimate key={connected ? `${connected.role_arn}:${connected.region}` : 'disconnected'} connection={connected} enabled={data?.enabled} />
  </>
}
