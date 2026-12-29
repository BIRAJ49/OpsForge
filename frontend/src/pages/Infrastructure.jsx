import { useId, useState } from 'react'
import AwsInventory from '../components/infrastructure/AwsInventory'
import TerraformReview from '../components/infrastructure/TerraformReview'
import { Card, CardContent, CardHeader } from '../components/ui/Card'
import { Field } from '../components/ui/Field'
import { Notice } from '../components/ui/Notice'
import { PanelError, PanelLoading } from '../components/ui/PanelState'
import { Snippet } from '../components/ui/Snippet'
import { useLoad } from '../hooks/useLoad'
import { loadConnection, loadPlan, loadTemplates } from '../utils/infrastructure'

function TerraformTemplates({ data: templates, loading, problem, retry }) {
  const id = useId()
  const [chosen, setChosen] = useState('')
  const [copyProblem, setCopyProblem] = useState('')
  const template = templates?.find((item) => item.id === chosen) || templates?.[0]

  return (
    <Card>
      <CardHeader title="Terraform templates" description="Starting points to copy into your own Terraform code. OpsForge deploys none of them." />
      <CardContent className="grid gap-5">
        {problem && <PanelError onRetry={retry}>{problem}</PanelError>}
        {loading && <PanelLoading label="Loading templates…" />}
        {template && (
          <>
            <Field id={`${id}-template`} label="Template">
              <select id={`${id}-template`} className="forge-field sm:max-w-sm" value={template.id} onChange={(event) => setChosen(event.target.value)}>
                {templates.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
              </select>
            </Field>
            <Snippet label="main.tf" text={template.content} onProblem={setCopyProblem} />
            {copyProblem && <Notice tone="error">{copyProblem}</Notice>}
          </>
        )}
      </CardContent>
    </Card>
  )
}

export default function Infrastructure() {
  const connection = useLoad(loadConnection, 'The AWS connection could not be loaded. Check your connection, then try again.')
  const plan = useLoad(loadPlan, 'Your last plan could not be loaded. Check your connection, then try again.')
  const templates = useLoad(loadTemplates, 'The templates could not be loaded. Check your connection, then try again.')

  // The cards mostly fail together, so one press loads all of them again.
  function retry() {
    for (const card of [connection, plan, templates]) if (card.problem) card.retry()
  }

  return (
    <div className="dashboard">
      <header className="page-intro mb-0">
        <div>
          <h1 className="page-title">Infrastructure</h1>
          <p className="page-description">See what runs in your AWS account, estimate costs and review Terraform plans.</p>
        </div>
      </header>
      <AwsInventory {...connection} retry={retry} />
      {/* The first card grows when its answer arrives. What is below it waits, so that nothing jumps. */}
      {connection.answered && (
        <>
          <TerraformReview {...plan} retry={retry} />
          <TerraformTemplates {...templates} retry={retry} />
        </>
      )}
    </div>
  )
}
