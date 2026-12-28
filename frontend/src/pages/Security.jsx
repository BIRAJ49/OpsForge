import { Bot, Play } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Button, ButtonLink } from '../components/ui/Button'
import { Card, CardContent, CardHeader } from '../components/ui/Card'
import { Breakdown, DashboardMetric, StatStrip } from '../components/ui/DashboardPanels'
import { Modal } from '../components/ui/Modal'
import { PanelLoading } from '../components/ui/PanelState'
import { StatusBadge } from '../components/ui/StatusBadge'
import { Table } from '../components/ui/Table'
import { api, apiErrorMessage, unwrap } from '../services/api'
import { findingCount, findingTotal, latestScans, scanLabel, severities, severityTotals } from '../utils/scans'
import ScanFindings from './ScanFindings'
import ScanForm from './ScanForm'

const tones = { critical: 'rose', high: 'amber', low: 'muted', unknown: 'muted' }
const breakdown = totals => severities.map(severity => ({
  label: severity[0].toUpperCase() + severity.slice(1), value: totals[severity], tone: tones[severity],
}))

function FindingSummary({ scan }) {
  const totals = severityTotals([scan])
  const worst = severities.find(severity => totals[severity])
  if (!worst) return <span>{scan.status === 'completed' ? 'None found' : 'Not known'}</span>
  return (
    <span className="inline-flex items-center gap-2 whitespace-nowrap">
      <StatusBadge status={worst} />
      {findingCount(scan)}
    </span>
  )
}

function scanColumns(projects, onOpen) {
  const name = id => projects.find(project => project.id === id)?.name || `Project ${id}`
  return [
    { key: 'type', header: 'Scan', render: scan => <><span className="block font-medium text-slate-100">{scanLabel(scan.scan_type)}</span><span className="whitespace-nowrap text-xs text-slate-400">{new Date(scan.created_at).toLocaleString()}</span></> },
    { key: 'project', header: 'Project', render: scan => name(scan.project_id) },
    { key: 'target', header: 'Target', render: scan => <span className="break-words">{scan.result_json?.ArtifactName || 'Not recorded'}</span> },
    { key: 'findings', header: 'Findings', render: scan => <FindingSummary scan={scan} /> },
    { key: 'status', header: 'Status', render: scan => <StatusBadge status={scan.status} /> },
    { key: 'open', header: 'Details', render: scan => <Button size="sm" variant="secondary" aria-label={`View findings of scan ${scan.id}`} onClick={() => onOpen(scan)}>View findings</Button> },
  ]
}

function outcome(scan) {
  const label = scanLabel(scan.scan_type)
  if (scan.status !== 'completed') return `${label}: the scan did not finish. Open it for details.`
  return `${label}: scan finished, ${findingCount(scan)}.`
}

export default function Security() {
  const [scans, setScans] = useState([])
  const [projects, setProjects] = useState([])
  const [available, setAvailable] = useState(true)
  const [state, setState] = useState('loading')
  const [message, setMessage] = useState('')
  const [formOpen, setFormOpen] = useState(false)
  const [opened, setOpened] = useState(null)

  useEffect(() => {
    async function load() {
      try {
        const [scanData, projectData, scanner] = (await Promise.all([
          api.get('/security/scans'), api.get('/projects'), api.get('/security/scanner'),
        ])).map(unwrap)
        setScans(scanData)
        setProjects(projectData)
        setAvailable(scanner.available)
        setState('ready')
      } catch (error) {
        setMessage(apiErrorMessage(error, 'Could not load security scans.'))
        setState('unavailable')
      }
    }
    void load()
  }, [])

  function finished(scan) {
    setScans(current => [scan, ...current])
    setFormOpen(false)
    setMessage(outcome(scan))
  }

  const loading = state === 'loading'
  const ready = state === 'ready'
  const totals = severityTotals(latestScans(scans))
  const metric = value => (ready ? value : '—')

  return (
    <div className="space-y-6">
      <header className="page-intro">
        <div>
          <h1 className="page-title">Security</h1>
          <p className="page-description">Scan code, generated files and container images for known problems.</p>
        </div>
        <div className="page-actions">
          {projects.length > 0 && <ButtonLink to={`/app/opsmind?project=${(scans[0]?.project_id) || projects[0].id}&source=security`} variant="secondary" icon={Bot}>Ask OpsMind</ButtonLink>}
          {ready && available && <Button icon={Play} disabled={!projects.length} onClick={() => setFormOpen(true)}>Run a scan</Button>}
        </div>
      </header>
      {ready && !available && <p className="rounded-md border border-amber-400/30 bg-amber-400/10 p-3 text-sm text-amber-200">New scans cannot run here, because this server has no scanner. The GitHub Actions workflow that OpsForge generates scans your code on every pull request and on every push to the default branch.</p>}
      <StatStrip label="Security summary" loading={loading}>
        <DashboardMetric label="Recorded scans" loading={loading} value={metric(scans.length)} />
        <DashboardMetric label="Current findings" loading={loading} value={metric(findingTotal(latestScans(scans)))} />
        <DashboardMetric label="Critical" loading={loading} value={metric(totals.critical)} tone={totals.critical ? 'rose' : undefined} />
        <DashboardMetric label="High" loading={loading} value={metric(totals.high)} tone={totals.high ? 'amber' : undefined} />
      </StatStrip>
      <Card>
        <CardHeader title="Findings by severity" description="From the latest finished scan of each project and type. This is not a score or a claim of compliance." />
        {loading && <PanelLoading label="Loading findings…" rows={2} />}
        {ready && <Breakdown label="Security findings" items={breakdown(totals)} />}
        {state === 'unavailable' && <p className="ruled-panel-empty">Scan results are not available.</p>}
      </Card>
      <Card>
        <CardHeader title="Scans" description="Newest first. Secret values are never stored or shown." />
        <CardContent>
          <output className={message ? 'mb-4 block rounded-md border border-cyan-400/30 bg-cyan-400/10 p-3 text-sm text-cyan-100' : ''}>{message}</output>
          <Table
            label="Security scans"
            columns={scanColumns(projects, setOpened)}
            data={scans}
            loading={loading}
            loadingLabel="Loading security scans…"
            emptyMessage={ready ? 'No scans recorded.' : 'Scan results unavailable.'}
          />
        </CardContent>
      </Card>
      <Modal open={formOpen} title="Run a security scan" onClose={() => setFormOpen(false)}>
        <ScanForm projects={projects} onFinished={finished} />
      </Modal>
      <Modal open={Boolean(opened)} drawer title={opened ? `${scanLabel(opened.scan_type)}, scan #${opened.id}` : ''} description={opened?.result_json?.ArtifactName} onClose={() => setOpened(null)}>
        {opened && <ScanFindings scan={opened} />}
      </Modal>
    </div>
  )
}
