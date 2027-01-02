import { CheckCircle2, Lightbulb, RotateCcw, RotateCw } from 'lucide-react'
import { useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { AskOpsMind } from '../components/AskOpsMind'
import { githubProblem } from '../components/githubProblem'
import { Button } from '../components/ui/Button'
import { Notice } from '../components/ui/Notice'
import { PanelError, PanelLoading } from '../components/ui/PanelState'
import { Snippet } from '../components/ui/Snippet'
import { Time } from '../components/ui/Time'
import { useLoad } from '../hooks/useLoad'
import { api, clusterErrorMessage, unwrap } from '../services/api'
import { counted } from '../utils/format'
import { incidentSourceLabel, isExternalIncident } from '../utils/incidentSource'
import { canDeploy, loadProjects } from '../utils/projects'
import { statusLabel } from '../utils/status'
import './incidents.css'

const suggest = { endpoint: 'analyze', label: 'Suggest a cause', icon: Lightbulb, failed: 'No cause could be suggested. Try again in a moment.' }
const restart = { endpoint: 'restart', label: 'Request restart', icon: RotateCw, failed: 'The restart could not be requested. Try again in a moment.' }
const rollback = { endpoint: 'rollback', label: 'Request rollback', icon: RotateCcw, failed: 'The rollback could not be requested. Try again in a moment.' }
const resolve = { endpoint: 'resolve', label: 'Mark as resolved', icon: CheckCircle2, failed: 'The incident could not be marked as resolved. Try again in a moment.' }

/* What another system reports about itself cannot justify a change, so only a person can close it. */
function actionsFor(incident, deployable) {
  const advice = deployable ? [suggest, restart, rollback] : [suggest]
  const changes = isExternalIncident(incident) ? [] : advice
  return incident.status === 'resolved' ? changes : [...changes, resolve]
}

function HealingRequested({ request: { id, parameters: { workload, revision }, requires_admin_approval: needsApproval } }) {
  const target = workload ? `Restart of ${workload}` : `Rollback to ${revision.slice(0, 12)}`
  return <>{target} recorded as request #{id}. {needsApproval ? 'An admin has to approve it first.' : 'It waits until you execute it.'} <Link className="text-link" to="/app/healing-actions">Open healing actions</Link></>
}

function IncidentStatus({ status }) {
  return <span className="incident-status" data-status={status?.toLowerCase()}>{statusLabel(status)}</span>
}

function IncidentSeverity({ severity }) {
  return <span className="incident-severity" data-severity={severity?.toLowerCase()}>{statusLabel(severity)}</span>
}

function IncidentQueue({ incidents, selectedId, onSelect }) {
  return (
    <section className="incident-queue" aria-labelledby="incident-queue-title">
      <div className="incident-queue-header">
        <h2 id="incident-queue-title">Newest first</h2>
        <span>{counted(incidents.length, 'incident')}</span>
      </div>
      <ul className="incident-queue-list custom-scrollbar">
        {incidents.map((incident) => (
          <li key={incident.id}>
            <button type="button" className="incident-queue-row" aria-pressed={incident.id === selectedId} aria-controls="incident-detail" onClick={() => onSelect(incident.id)}>
              <span className="incident-queue-row-top">
                <span className="incident-queue-title">{incident.title}</span>
                <IncidentSeverity severity={incident.severity} />
              </span>
              <span className="incident-queue-row-meta">
                <span className="incident-service">{incident.affected_service}</span>
                <IncidentStatus status={incident.status} />
              </span>
            </button>
          </li>
        ))}
      </ul>
    </section>
  )
}

function Cause({ incident, onProblem }) {
  const { root_cause_summary: cause, ai_analysis: advice } = incident
  return (
    <div className="incident-detail-body">
      <h3>Likely cause</h3>
      <p>{cause || 'Not known yet.'}</p>
      {advice?.suggested_fix && (
        <>
          <h3>Suggested fix</h3>
          <p>{advice.suggested_fix}</p>
          {advice.prevention_advice && <><h3>To prevent it</h3><p>{advice.prevention_advice}</p></>}
          {advice.recommended_command && <Snippet label="Command" text={advice.recommended_command} onProblem={onProblem} />}
          <p className="text-sm">Suggested by fixed rules from the title and the recorded evidence. Check it before you act.</p>
        </>
      )}
      {isExternalIncident(incident) && <p>An external reporter sent this, and OpsForge cannot verify it. Look into it by hand: marking it as resolved only closes this record.</p>}
    </div>
  )
}

function IncidentDetail({ incident, deployable, onChange }) {
  const [notice, setNotice] = useState(null)
  const facts = [
    ['Severity', <IncidentSeverity key="severity" severity={incident.severity} />],
    ['Status', <IncidentStatus key="status" status={incident.status} />],
    ['Service', <span key="service" className="incident-service">{incident.affected_service}</span>],
    ['Source', incidentSourceLabel(incident)],
    ['Reported', <Time key="reported" value={incident.created_at} />],
    ...(incident.resolved_at ? [['Resolved', <Time key="resolved" value={incident.resolved_at} />]] : []),
  ]
  const warn = (text) => setNotice({ tone: 'error', text })

  async function run({ endpoint, failed }) {
    setNotice(null)
    try {
      const result = unwrap(await api.post(`/incidents/${incident.id}/${endpoint}`))
      if (endpoint === 'analyze') onChange({ ai_analysis: result, root_cause_summary: result.root_cause })
      else if (endpoint === 'resolve') onChange({ status: result.status, resolved_at: result.resolved_at })
      else setNotice({ tone: 'success', text: <HealingRequested request={result} /> })
    } catch (error) {
      warn(githubProblem(error, failed, clusterErrorMessage))
    }
  }

  return (
    <section id="incident-detail" className="incident-detail" aria-labelledby="incident-detail-title">
      <header className="incident-detail-header">
        <h2 id="incident-detail-title">{incident.title}</h2>
        <dl className="incident-metadata">{facts.map(([term, value]) => <div key={term}><dt>{term}</dt><dd>{value}</dd></div>)}</dl>
      </header>
      <Cause incident={incident} onProblem={warn} />
      <footer className="incident-detail-footer">
        <fieldset aria-label="Incident actions" className="flex flex-wrap gap-2">
          {actionsFor(incident, deployable).map((action, index) => (
            <Button key={action.endpoint} size="sm" variant={index ? 'secondary' : 'primary'} icon={action.icon} onClick={() => run(action)}>{action.label}</Button>
          ))}
        </fieldset>
        {notice && <Notice tone={notice.tone} className="mt-3">{notice.text}</Notice>}
      </footer>
    </section>
  )
}

/** The page works without the list of projects; then it only offers no choice. */
async function loadPage() {
  const [incidents, projects] = await Promise.all([api.get('/incidents').then(unwrap), loadProjects().catch(() => [])])
  return { incidents, projects }
}

export default function Incidents() {
  const { data, loading, problem, retry, update } = useLoad(loadPage, 'The incidents could not be loaded. Check your connection, then try again.')
  const { incidents, projects = [] } = data || {}
  const [params, setParams] = useSearchParams()
  const [selectedId, setSelectedId] = useState(null)
  const chosen = params.get('project') || ''
  const shown = (incidents || []).filter((incident) => !chosen || String(incident.project_id) === chosen)
  const selected = shown.find((incident) => incident.id === selectedId) || shown[0]
  const otherPlace = projects.some((project) => canDeploy(project)) ? ' or from a pod on the Kubernetes page' : ''

  function change(id, values) {
    update((now) => ({ ...now, incidents: now.incidents.map((incident) => (incident.id === id ? { ...incident, ...values } : incident)) }))
  }

  return (
    <div className="dashboard">
      <header className="page-intro mb-0">
        <div>
          <h1 className="page-title">Incidents</h1>
          <p className="page-description">What went wrong in your projects, why, and what was done about it.</p>
        </div>
        <AskOpsMind projectId={selected?.project_id} source="diagnosis" record={selected?.id} loading={loading} />
      </header>
      {projects.length > 1 && (
        <select aria-label="Project" className="forge-field project-select" value={chosen} onChange={(event) => setParams(event.target.value ? { project: event.target.value } : {}, { replace: true })}>
          <option value="">All projects</option>
          {projects.map(({ id, name }) => <option key={id} value={id}>{name}</option>)}
        </select>
      )}
      {problem && <PanelError onRetry={retry}>{problem}</PanelError>}
      {loading && <div className="ruled-panel"><PanelLoading label="Loading incidents…" rows={4} /></div>}
      {incidents && !selected && (
        <div className="ruled-panel ruled-panel-empty">
          <p>{chosen && incidents.length ? 'This project has no incidents.' : `No incidents. You can record one from an alert on the Monitoring page${otherPlace}.`}</p>
        </div>
      )}
      {selected && (
        <div className="incident-workbench">
          <div className="incident-layout">
            <IncidentQueue incidents={shown} selectedId={selected.id} onSelect={setSelectedId} />
            <IncidentDetail key={selected.id} incident={selected} deployable={canDeploy(projects.find(({ id }) => id === selected.project_id) || {})} onChange={(values) => change(selected.id, values)} />
          </div>
        </div>
      )}
    </div>
  )
}
