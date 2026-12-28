import { AlertCircle, Bot, CheckCircle2, RotateCcw, RotateCw } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { Button, ButtonLink } from '../components/ui/Button'
import { incidents } from '../data/mockData'
import { api, unwrap, apiErrorMessage } from '../services/api'
import { incidentSourceLabel, isExternalIncident } from '../utils/incidentSource'
import './incidents.css'

const actions = [
  { endpoint: 'analyze', label: 'Analyze with AI', icon: Bot, variant: 'primary', success: 'Analysis complete.' },
  { endpoint: 'resolve', label: 'Resolve', icon: CheckCircle2, variant: 'secondary', success: 'Incident resolved.' },
  { endpoint: 'restart', label: 'Restart', icon: RotateCw, variant: 'secondary' },
  { endpoint: 'rollback', label: 'Rollback', icon: RotateCcw, variant: 'warning' },
]

function healingMessage({ id, parameters, requires_admin_approval: needsApproval }) {
  const { workload, revision } = parameters
  const target = workload ? `Restart of ${workload}` : `Rollback to ${revision.slice(0, 12)}`
  return `${target} recorded as request #${id}. ${needsApproval ? 'An administrator must approve it' : 'Execute it'} on the Healing Actions page.`
}

function incidentKey(incident) {
  return incident.id ?? incident.title
}

function IncidentStatus({ status }) {
  return <span className="incident-status" data-status={status?.toLowerCase()}>{status}</span>
}

function IncidentSeverity({ severity }) {
  return <span className="incident-severity" data-severity={severity?.toLowerCase()}>{severity}</span>
}

export default function Incidents() {
  const [rows, setRows] = useState([])
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState('')
  const [selectedKey, setSelectedKey] = useState(null)
  const [feedback, setFeedback] = useState({})
  const [pendingActions, setPendingActions] = useState([])
  const selected = rows.find((incident) => incidentKey(incident) === selectedKey) || rows[0]
  const notice = selected && feedback[incidentKey(selected)]
  const external = isExternalIncident(selected)
  const availableActions = external ? actions.filter(action => action.endpoint === 'resolve') : actions

  useEffect(() => {
    async function loadIncidents() {
      const requested = new URLSearchParams(window.location.search).get('project')
      try {
        const data = unwrap(await api.get('/incidents'))
        const scoped = requested ? data.filter(incident => String(incident.project_id) === requested) : data
        setRows(scoped.map((incident) => ({
          id: incident.id,
          projectId: incident.project_id,
          title: incident.title,
          severity: incident.severity,
          source: incident.source,
          service: incident.affected_service,
          status: incident.status,
          rootCause: incident.root_cause_summary || 'No root cause recorded yet.',
          created: new Date(incident.created_at).toLocaleString(),
        })))
      } catch (error) {
        setRows(requested ? [] : incidents)
        setLoadError(apiErrorMessage(error, 'Could not load incidents'))
      } finally {
        setLoading(false)
      }
    }
    void loadIncidents()
  }, [])

  async function runAction(incident, action) {
    const { endpoint, success } = action
    const requestKey = `${incident.id}:${endpoint}`
    if (!incident.id || pendingActions.includes(requestKey)) return

    setPendingActions((current) => [...current, requestKey])
    setFeedback((current) => ({ ...current, [incident.id]: null }))
    try {
      const result = unwrap(await api.post(`/incidents/${incident.id}/${endpoint}`))
      if (endpoint === 'analyze' && result?.root_cause) {
        setRows((current) => current.map((row) => row.id === incident.id ? { ...row, rootCause: result.root_cause } : row))
      }
      if (endpoint === 'resolve' && result?.status) {
        setRows((current) => current.map((row) => row.id === incident.id ? { ...row, status: result.status } : row))
      }
      const message = success || healingMessage(result)
      setFeedback((current) => ({ ...current, [incident.id]: { message, tone: 'success', healing: !success } }))
    } catch (error) {
      const message = apiErrorMessage(error, `Could not ${endpoint} incident.`)
      setFeedback((current) => ({ ...current, [incident.id]: { message, tone: 'error' } }))
    } finally {
      setPendingActions((current) => current.filter((key) => key !== requestKey))
    }
  }

  return (
    <div className="min-w-0 space-y-6">
      <header className="page-intro">
        <div><h1 className="page-title">Incidents</h1>
          <p className="page-description">Review incidents, request restarts and rollbacks, and track resolution work.</p></div>
        {!loadError && selected?.projectId && <ButtonLink to={`/app/opsmind?project=${selected.projectId}&source=diagnosis&record=${selected.id}`} variant="secondary" icon={Bot}>Ask OpsMind</ButtonLink>}
      </header>

      {loadError && (
        <div role="status" className="incident-load-notice">
          <AlertCircle size={17} aria-hidden="true" />
          <span>{loadError}{rows.length ? '. Showing sample incidents.' : '. Incident history unavailable.'}</span>
        </div>
      )}

      <div className="incident-workbench">
        <div className="incident-layout">
          <section className="incident-queue" aria-labelledby="incident-queue-title">
            <div className="incident-queue-header">
              <h2 id="incident-queue-title">Incident queue</h2>
              {!loading && <span>{rows.length} {rows.length === 1 ? 'incident' : 'incidents'}</span>}
            </div>

            {selected ? (
              <ul className="incident-queue-list custom-scrollbar">
                {rows.map((incident) => (
                  <li key={incidentKey(incident)}>
                    <button
                      type="button"
                      className="incident-queue-row"
                      aria-pressed={incidentKey(incident) === incidentKey(selected)}
                      aria-controls="incident-detail"
                      onClick={() => setSelectedKey(incidentKey(incident))}
                    >
                      <span className="incident-queue-row-top">
                        <span className="incident-queue-title">{incident.title}</span>
                        <IncidentSeverity severity={incident.severity} />
                      </span>
                      <span className="incident-queue-row-meta">
                        <span className="incident-service">{incident.service}</span>
                        <IncidentStatus status={incident.status} />
                      </span>
                    </button>
                  </li>
                ))}
              </ul>
            ) : (
              <p role="status" className="incident-empty">{loading ? 'Loading incidents…' : 'No incidents to review.'}</p>
            )}
          </section>

          {selected && (
            <section id="incident-detail" key={incidentKey(selected)} className="incident-detail" aria-labelledby="incident-detail-title">
              <header className="incident-detail-header">
                <h2 id="incident-detail-title">{selected.title}</h2>
                <dl className="incident-metadata">
                  <div>
                    <dt>Severity</dt>
                    <dd><IncidentSeverity severity={selected.severity} /></dd>
                  </div>
                  <div>
                    <dt>Status</dt>
                    <dd><IncidentStatus status={selected.status} /></dd>
                  </div>
                  <div>
                    <dt>Service</dt>
                    <dd className="incident-service">{selected.service}</dd>
                  </div>
                  <div>
                    <dt>Source</dt>
                    <dd>{incidentSourceLabel(selected)}</dd>
                  </div>
                  <div>
                    <dt>Reported</dt>
                    <dd>{selected.created}</dd>
                  </div>
                </dl>
              </header>
              <div className="incident-detail-body">
                <h3>Root cause</h3>
                <p>{selected.rootCause}</p>
                {external && <p className="mt-2 text-sm text-slate-400">This is an unverified external observation for manual investigation. Resolving the record does not verify recovery or trigger remediation.</p>}
              </div>
              <footer className="incident-detail-footer">
                <div role="group" aria-label="Incident actions" className="incident-actions">
                  {availableActions.map((action) => (
                    <Button
                      key={action.endpoint}
                      size="sm"
                      variant={action.variant}
                      icon={action.icon}
                      disabled={!selected.id}
                      loading={pendingActions.includes(`${selected.id}:${action.endpoint}`)}
                      onClick={() => runAction(selected, action)}
                    >
                      {action.label}
                    </Button>
                  ))}
                </div>
                {notice && <output className="incident-feedback" data-tone={notice.tone}>{notice.message}{notice.healing && <> <Link className="underline" to="/app/healing-actions">Open Healing Actions</Link></>}</output>}
              </footer>
            </section>
          )}
        </div>
      </div>
    </div>
  )
}
