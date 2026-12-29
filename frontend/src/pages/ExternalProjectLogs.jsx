import { ArrowLeft, RefreshCw } from 'lucide-react'
import { useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { AskOpsMind } from '../components/AskOpsMind'
import LogTerminal from '../components/monitoring/LogTerminal'
import { usePollingSnapshot } from '../components/monitoring/usePollingSnapshot'
import { Button, ButtonLink } from '../components/ui/Button'
import { confirmAction } from '../components/ui/confirm'
import { Notice } from '../components/ui/Notice'
import { PanelError } from '../components/ui/PanelState'
import { SearchField } from '../components/ui/SearchField'
import { Time } from '../components/ui/Time'
import { api, apiErrorMessage, unwrap } from '../services/api'

const states = {
  not_connected: 'No external reporter is connected to this project. Connect one on the Monitoring page first.',
  monitoring_disabled: 'Monitoring is switched off for this project. You can switch it on in its settings.',
  disabled: 'The reporter does not share its logs. Share them only when they contain no passwords and no personal data.',
  awaiting_data: 'Waiting for the reporter to send its first lines.',
  stale: 'The reporter has not sent anything for a while, so its last lines are hidden.',
}

const sharing = {
  title: 'Share the logs of this project?',
  text: 'The reporter may then send log lines to OpsForge. Known kinds of passwords are blanked out, but others can slip through. Only agree when the application does not log passwords or personal data.',
  action: 'Share logs',
}
const stopping = {
  title: 'Stop sharing the logs?',
  text: 'The lines that OpsForge has kept are deleted.',
  action: 'Stop sharing logs',
  danger: true,
}

function ReportedLines({ snapshot: { rows, pod, container, previous, truncated } }) {
  const [search, setSearch] = useState('')
  const shown = rows.filter(({ message }) => message.toLowerCase().includes(search.toLowerCase()))
  return (
    <>
      <SearchField label="Search these lines" value={search} onChange={setSearch} />
      {truncated && <Notice tone="warning">Some lines were too long or too many and were left out.</Notice>}
      <LogTerminal title={pod} note={`${container}, ${previous ? 'before the last restart' : 'running now'}`} rows={shown} empty={search ? 'No line contains this text.' : 'The reporter sent no lines.'} />
    </>
  )
}

function ProjectLogs({ projectId }) {
  const path = `/monitoring/projects/${projectId}/external-logs`
  const [revision, setRevision] = useState(0)
  const [status, setStatus] = usePollingSnapshot(path, revision)
  const [problem, setProblem] = useState('')
  const mode = status?.mode
  const shared = ['awaiting_data', 'live', 'stale'].includes(mode)
  const reload = () => setRevision((value) => value + 1)

  async function change(send, question) {
    if (!await confirmAction(question)) return
    setProblem('')
    try {
      setStatus(unwrap(await send(path)))
      reload()
    } catch (error) {
      setProblem(apiErrorMessage(error, 'Log sharing could not be changed. Try again in a moment.'))
    }
  }

  return (
    <div className="grid min-w-0 gap-5">
      <header className="page-intro mb-0">
        <div>
          <Link to={`/app/monitoring?project=${projectId}`} className="back-link"><ArrowLeft size={15} aria-hidden="true" />Monitoring</Link>
          <h1 className="page-title">External logs</h1>
          <p className="page-description">{status?.project_name ? `The latest lines that the reporter of ${status.project_name} sent.` : 'The latest lines that the reporter of this project sent.'}</p>
        </div>
        <div className="page-actions">
          <AskOpsMind projectId={projectId} source="diagnosis" />
          <Button variant="secondary" icon={RefreshCw} onClick={reload}>Refresh</Button>
        </div>
      </header>
      {problem && <Notice tone="error">{problem}</Notice>}
      {mode === 'unavailable' && <PanelError onRetry={reload}>The external logs could not be loaded. Check your connection, then try again.</PanelError>}
      {!status && <LogTerminal title="Reporter" rows={[]} loading />}
      {mode === 'live' && status.snapshot && <ReportedLines snapshot={status.snapshot} />}
      {(states[mode] || shared) && (
        <div className={states[mode] ? 'ruled-panel ruled-panel-empty' : undefined}>
          {states[mode] && <p>{states[mode]}</p>}
          <div className="flex flex-wrap items-center gap-3">
            {mode === 'not_connected' && <ButtonLink to={`/app/monitoring?project=${projectId}`} size="sm" variant="secondary">Open monitoring</ButtonLink>}
            {mode === 'monitoring_disabled' && <ButtonLink to="/app/projects" size="sm" variant="secondary">Open projects</ButtonLink>}
            {mode === 'disabled' && <Button size="sm" onClick={() => change((url) => api.post(url), sharing)}>Share logs</Button>}
            {shared && <Button size="sm" variant="secondary" onClick={() => change((url) => api.delete(url), stopping)}>Stop sharing logs</Button>}
            {status.received_at && <span className="text-sm text-slate-400">Last report <Time value={status.received_at} /></span>}
          </div>
        </div>
      )}
    </div>
  )
}

export default function ExternalProjectLogs() {
  const { projectId } = useParams()
  return <ProjectLogs key={projectId} projectId={projectId} />
}
