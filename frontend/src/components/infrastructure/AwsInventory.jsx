import { CloudCog, Unplug } from 'lucide-react'
import { useId, useState } from 'react'
import { api, apiErrorMessage, isUnreachable, unwrap } from '../../services/api'
import { AWS_CONNECTION } from '../../utils/infrastructure'
import { awsRegions } from '../../utils/workspacePreferences'
import { Button } from '../ui/Button'
import { Card, CardContent, CardHeader } from '../ui/Card'
import { FactGrid } from '../ui/FactGrid'
import { Field } from '../ui/Field'
import { Notice } from '../ui/Notice'
import { PanelError, PanelLoading } from '../ui/PanelState'
import { Snippet } from '../ui/Snippet'
import { StatusBadge } from '../ui/StatusBadge'
import { Table } from '../ui/Table'
import { Time } from '../ui/Time'
import { confirmAction } from '../ui/confirm'
import AwsEstimate from './AwsEstimate'

const ROLE_REFUSED = 'AWS did not accept the role. Check its ARN, the external ID in its trust policy and its read permissions.'
const kinds = { EC2: 'EC2 instances', EBS: 'EBS volumes', VPC: 'VPCs', Subnet: 'Subnets' }
const columns = [
  { key: 'id', header: 'ID', render: ({ id }) => <span className="font-mono text-slate-200">{id}</span> },
  { key: 'state', header: 'State', render: ({ state }) => <StatusBadge status={state} /> },
  { key: 'detail', header: 'Details' },
]

function explainGroup({ status, items }) {
  if (status === 'unavailable') return 'AWS did not return these. Check the read permissions of the role.'
  if (status === 'partial') return `Only the first ${items.length} are listed.`
  return items.length ? '' : 'None in this region.'
}

function ResourceGroup({ group }) {
  const { kind, items } = group
  const note = explainGroup(group)
  return (
    <section className="grid gap-2">
      <h3 className="text-sm font-semibold text-slate-100">{kinds[kind] || kind}</h3>
      {note && <p className="text-sm text-slate-400">{note}</p>}
      {items.length > 0 && <Table label={kinds[kind] || kind} columns={columns} data={items} />}
    </section>
  )
}

function Resources({ snapshot }) {
  return (
    <CardContent className="grid gap-5 border-t border-slate-800">
      <FactGrid items={[['Account', snapshot.account], ['Region', snapshot.region], ['Read', <Time key="read" value={snapshot.observed_at} />]]} />
      {snapshot.groups.map((group) => <ResourceGroup key={group.kind} group={group} />)}
    </CardContent>
  )
}

function RoleForm({ data, onSave, onProblem }) {
  const id = useId()
  const { connection, default_region: defaultRegion, external_id: externalId } = data

  function submit(event) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    return onSave({ role_arn: form.get('role_arn').trim(), region: form.get('region') })
  }

  return (
    <form id="aws-role" className="grid gap-5" onSubmit={(event) => { void submit(event) }}>
      <div className="grid gap-5 lg:grid-cols-[2fr_1fr]">
        <Field id={`${id}-role`} label="Role ARN">
          <input id={`${id}-role`} name="role_arn" className="forge-field" placeholder="arn:aws:iam::123456789012:role/OpsForgeReadOnly" required defaultValue={connection?.role_arn} />
        </Field>
        <Field id={`${id}-region`} label="Region">
          <select id={`${id}-region`} name="region" className="forge-field" defaultValue={connection?.region || defaultRegion}>
            {awsRegions.map((region) => <option key={region}>{region}</option>)}
          </select>
        </Field>
      </div>
      <div className="grid gap-2">
        <Snippet label="External ID" text={externalId} onProblem={onProblem} />
        <p className="max-w-prose text-sm text-slate-400">Require this ID in the trust policy of the role, so that it only answers to your OpsForge account. Your OpsForge admin can tell you which AWS account the policy has to trust.</p>
      </div>
    </form>
  )
}

/** Takes the result of useLoad for the connection. */
export default function AwsInventory({ data, loading, problem, retry, update }) {
  const [snapshot, setSnapshot] = useState(null)
  const [notice, setNotice] = useState(null)
  const [busy, setBusy] = useState('')
  const connection = data?.connection
  const fail = (text) => setNotice({ tone: 'error', text })

  async function run(name, operation, message) {
    setBusy(name)
    setNotice(null)
    try {
      await operation()
    } catch (failure) {
      fail(isUnreachable(failure) ? message : apiErrorMessage(failure, message))
    } finally {
      setBusy('')
    }
  }

  function replace(view, text) {
    update(() => view)
    setSnapshot(null)
    setNotice({ tone: 'success', text })
  }

  const save = (values) => run('save', async () => {
    replace(unwrap(await api.put(AWS_CONNECTION, values)), 'Role saved.')
  }, 'The role could not be saved. Check the ARN, then try again.')

  const list = () => run('list', async () => {
    setSnapshot(null)
    setSnapshot(unwrap(await api.get('/infrastructure/aws-inventory', { timeout: 45000 })))
  }, ROLE_REFUSED)

  async function disconnect() {
    const agreed = await confirmAction({
      title: 'Disconnect AWS?', text: 'OpsForge forgets the role. The role itself stays in your AWS account until you delete it there.', action: 'Disconnect', danger: true,
    })
    if (agreed) await run('disconnect', async () => replace(unwrap(await api.delete(AWS_CONNECTION)), 'AWS disconnected.'), 'AWS could not be disconnected. Try again in a moment.')
  }

  return (
    <>
      <Card>
        <CardHeader title="AWS resources" description="Connect a read-only role to list your instances, volumes and networks. OpsForge never asks for access keys and changes nothing in AWS." />
        <CardContent className="grid gap-5">
          {problem && <PanelError onRetry={retry}>{problem}</PanelError>}
          {loading && <PanelLoading label="Loading the AWS connection…" />}
          {data?.enabled === false && <Notice tone="warning">AWS access is switched off on this server. You can save a role now, but resources and prices only load after an admin switches it on.</Notice>}
          {notice && <Notice tone={notice.tone}>{notice.text}</Notice>}
          {data && <RoleForm key={connection?.role_arn} data={data} onSave={save} onProblem={fail} />}
          {data && (
            <div className="flex flex-wrap gap-2">
              <Button type="submit" form="aws-role" loading={busy === 'save'} disabled={Boolean(busy)}>Save role</Button>
              {connection && data.enabled && <Button variant="secondary" icon={CloudCog} loading={busy === 'list'} disabled={Boolean(busy)} onClick={list}>List resources</Button>}
              {connection && <Button variant="ghost" icon={Unplug} loading={busy === 'disconnect'} disabled={Boolean(busy)} onClick={disconnect}>Disconnect</Button>}
            </div>
          )}
        </CardContent>
        {snapshot && <Resources snapshot={snapshot} />}
      </Card>
      {data?.enabled && <AwsEstimate key={connection ? `${connection.role_arn}:${connection.region}` : 'disconnected'} connected={Boolean(connection)} />}
    </>
  )
}
