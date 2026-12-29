import { PlusCircle, RotateCcw, Sparkles } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { api, apiErrorMessage, clusterErrorMessage, unwrap } from '../../services/api'
import { counted } from '../../utils/format'
import { statusLabel } from '../../utils/status'
import { Button } from '../ui/Button'
import { Card, CardHeader } from '../ui/Card'
import { FactGrid } from '../ui/FactGrid'
import { Notice } from '../ui/Notice'
import { Snippet } from '../ui/Snippet'
import { StatusBadge } from '../ui/StatusBadge'

function evidenceOf(incident) {
  return [
    `Pod: ${incident.pod_name}`,
    `Namespace: ${incident.namespace}`,
    `Status: ${incident.status}`,
    `Phase: ${incident.phase}`,
    `Ready: ${incident.ready}`,
    `Restarts: ${incident.restarts}`,
    `Suggested fix: ${incident.suggested_fix}`,
    `Recommended command: ${incident.recommended_command}`,
    ...(incident.events || []).map((event) => `Event: ${event}`),
  ].join('\n')
}

function Advice({ cause, fix, command, onProblem }) {
  return (
    <>
      <FactGrid items={[['Likely cause', cause || 'Not known'], ['Suggested fix', fix || 'None']]} />
      {command && <Snippet label="Command" text={command} onProblem={onProblem} />}
    </>
  )
}

function DetailedFix({ result, onProblem }) {
  const { fix = {}, ai_assisted: assisted } = result
  const facts = [
    ['Risk of the change', statusLabel(fix.risk_level || 'medium')],
    ['Confidence', statusLabel(fix.confidence || 'medium')],
    ['Based on', (fix.evidence_used || []).join(', ') || 'Pod status'],
    ['Suggested by', assisted ? fix.ai_model || 'The AI model' : 'Fixed rules'],
  ]
  return (
    <section aria-label="Detailed analysis" className="grid gap-4 border-t border-slate-800 pt-4">
      <h3 className="font-semibold text-slate-100">Detailed analysis</h3>
      <Advice cause={fix.likely_cause} fix={fix.suggested_fix} command={fix.recommended_command} onProblem={onProblem} />
      {fix.patch_preview && <Snippet label="Change to the manifest" text={fix.patch_preview} onProblem={onProblem} />}
      <FactGrid items={facts} />
    </section>
  )
}

function Problem({ incident, project }) {
  const [incidentId, setIncidentId] = useState(null)
  const [restartId, setRestartId] = useState(null)
  const [detailed, setDetailed] = useState(null)
  const [notice, setNotice] = useState(null)
  const failed = (text) => setNotice({ tone: 'error', text })

  async function analyze() {
    setNotice(null)
    try {
      setDetailed(unwrap(await api.post(`/kubernetes/incidents/${encodeURIComponent(incident.pod_name)}/ai-fix`, null, { params: { namespace: incident.namespace } })))
    } catch (error) {
      failed(clusterErrorMessage(error, 'The pod could not be analyzed. Try again in a moment.'))
    }
  }

  async function createIncident() {
    setNotice(null)
    try {
      const created = unwrap(await api.post('/incidents', {
        project_id: project.id,
        title: `Kubernetes issue: ${incident.pod_name}`,
        severity: incident.severity.toLowerCase(),
        affected_service: `${incident.namespace}/${incident.pod_name}`,
        root_cause_summary: incident.likely_cause,
        source: 'kubernetes',
        evidence: evidenceOf(incident),
      }))
      setIncidentId(created.id)
      setNotice({ tone: 'success', text: <>Incident #{created.id} created. <Link className="text-link" to={`/app/incidents?project=${project.id}`}>Open incidents</Link></> })
    } catch (error) {
      failed(apiErrorMessage(error, 'The incident could not be created. Try again in a moment.'))
    }
  }

  async function requestRestart() {
    setNotice(null)
    try {
      const action = unwrap(await api.post('/healing/actions', {
        project_id: project.id,
        incident_id: incidentId,
        action_type: 'restart deployment',
        parameters: { namespace: incident.namespace, pod_name: incident.pod_name, status: incident.status },
      }))
      setRestartId(action.id)
      setNotice({ tone: 'success', text: <>Restart of {action.parameters.workload} recorded as request #{action.id}. It waits until you execute it. <Link className="text-link" to="/app/healing-actions">Open healing actions</Link></> })
    } catch (error) {
      failed(apiErrorMessage(error, 'The restart could not be requested. Try again in a moment.'))
    }
  }

  return (
    <li className="grid gap-4 px-5 py-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h3 className="font-mono text-sm font-semibold wrap-anywhere text-slate-100">{incident.pod_name}</h3>
          <p className="mt-1 text-sm text-slate-400">{project?.name || incident.namespace}: {statusLabel(incident.status)}, {incident.ready} containers ready, {counted(incident.restarts, 'restart')}</p>
        </div>
        <StatusBadge status={incident.severity} />
      </div>
      <Advice cause={incident.likely_cause} fix={incident.suggested_fix} command={incident.recommended_command} onProblem={failed} />
      {incident.events?.length > 0 && (
        <details className="text-sm">
          <summary className="cursor-pointer font-semibold text-slate-200">Recent events</summary>
          <ul className="mt-2 grid gap-1.5 text-slate-400">{incident.events.map((event) => <li key={event} className="wrap-anywhere">{event}</li>)}</ul>
        </details>
      )}
      {detailed && <DetailedFix result={detailed} onProblem={failed} />}
      {!project && <p className="text-sm text-slate-400">No single project owns this namespace, so incidents and restarts are not available here.</p>}
      <div className="flex flex-wrap gap-2">
        <Button size="sm" variant="secondary" icon={Sparkles} onClick={analyze}>{detailed ? 'Analyze again' : 'Analyze in detail'}</Button>
        {project && <Button size="sm" variant="secondary" icon={PlusCircle} disabled={Boolean(incidentId)} onClick={createIncident}>{incidentId ? 'Incident created' : 'Create incident'}</Button>}
        {project && <Button size="sm" variant="secondary" icon={RotateCcw} disabled={Boolean(restartId)} onClick={requestRestart}>{restartId ? 'Restart requested' : 'Request restart'}</Button>}
      </div>
      {notice && <Notice tone={notice.tone}>{notice.text}</Notice>}
    </li>
  )
}

/** What the check of the pods found. `ownerOf` gives the project of a namespace. */
export function ProblemCheck({ result, ownerOf }) {
  const { summary = {}, incidents = [] } = result
  const checked = counted(summary.pods_checked ?? 0, 'pod')
  if (!incidents.length) {
    return <Card><CardHeader title="No problems found" description={`OpsForge checked ${checked}. Nothing keeps restarting, waiting or failing.`} /></Card>
  }
  const need = incidents.length === 1 ? 'needs' : 'need'
  const source = summary.ai?.assisted_incidents > 0 ? 'the AI model' : 'fixed rules'
  return (
    <Card>
      <CardHeader
        title={`${incidents.length} of ${checked} ${need} attention`}
        description={`Found in pod states, restarts and events. Causes and fixes are suggestions from ${source}, so check them before you act.`}
      />
      <ul className="divide-y divide-slate-800">{incidents.map((incident) => <Problem key={incident.id} incident={incident} project={ownerOf(incident.namespace)} />)}</ul>
    </Card>
  )
}
