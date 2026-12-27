import { useEffect, useState } from 'react'
import { Card, CardContent, CardHeader } from '../components/ui/Card'
import { api, apiErrorMessage, unwrap } from '../services/api'
import AwsInventory from '../components/infrastructure/AwsInventory'
import TerraformReview from '../components/infrastructure/TerraformReview'

function TerraformTemplates() {
  const [templates, setTemplates] = useState(null)
  const [selected, setSelected] = useState('')
  const [error, setError] = useState('')

  useEffect(() => {
    let active = true
    api.get('/infrastructure/templates').then(unwrap).then(rows => {
      if (active) { setTemplates(rows); setSelected(rows[0]?.id || '') }
    }).catch(failure => { if (active) setError(apiErrorMessage(failure, 'Terraform templates unavailable.')) })
    return () => { active = false }
  }, [])

  const template = templates?.find(item => item.id === selected)
  return <Card>
    <CardHeader title="Terraform templates" description="Starter configuration from OpsForge, not currently deployed resources." />
    <CardContent className="space-y-3">
      {error && <p role="alert" className="text-amber-200">{error}</p>}
      {!templates && !error && <p role="status">Loading templates…</p>}
      {templates && <label className="grid gap-1">Template<select className="forge-field" value={selected} onChange={event => setSelected(event.target.value)}>
        {templates.map(item => <option value={item.id} key={item.id}>{item.name}</option>)}
      </select></label>}
      {template && <><h3 className="text-sm font-semibold">Terraform Template Preview</h3><pre className="overflow-auto whitespace-pre-wrap rounded border border-slate-800 bg-slate-950 p-3 text-xs"><code>{template.content}</code></pre></>}
      {templates?.length === 0 && <p>No templates available.</p>}
    </CardContent>
  </Card>
}

export default function Infrastructure() {
  return <section className="space-y-5" aria-label="Infrastructure">
    <header className="page-intro mb-0"><div><h1 className="page-title">Infrastructure</h1><p className="page-description">AWS inventory, Terraform plan review, and cloud cost estimates.</p></div></header>
    <AwsInventory />
    <TerraformReview />
    <TerraformTemplates />
  </section>
}
