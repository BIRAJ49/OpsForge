import { Play } from 'lucide-react'
import { useState } from 'react'
import { AskOpsMind } from '../components/AskOpsMind'
import { NoProjects } from '../components/ProjectPicker'
import { Button } from '../components/ui/Button'
import { Card, CardContent, CardHeader } from '../components/ui/Card'
import { Breakdown, DashboardMetric, StatStrip } from '../components/ui/DashboardPanels'
import { Modal } from '../components/ui/Modal'
import { Notice } from '../components/ui/Notice'
import { PanelError } from '../components/ui/PanelState'
import { StatusBadge } from '../components/ui/StatusBadge'
import { Table } from '../components/ui/Table'
import { Time } from '../components/ui/Time'
import { useLoad } from '../hooks/useLoad'
import { api, unwrap } from '../services/api'
import { loadProjects } from '../utils/projects'
import { findingCount, findingTotal, latestScans, scanLabel, severities, severityTotals } from '../utils/scans'
import { statusLabel } from '../utils/status'
import ScanFindings from './ScanFindings'
import ScanForm from './ScanForm'

const tones = { critical: 'rose', high: 'amber', low: 'muted', unknown: 'muted' }
const breakdown = totals => severities.map(severity => ({ label: statusLabel(severity), value: totals[severity], tone: tones[severity] }))

async function loadSecurity() {
  const [scans, projects, scanner] = await Promise.all([
    api.get('/security/scans').then(unwrap), loadProjects(), api.get('/security/scanner').then(unwrap),
  ])
  return { scans, projects, available: scanner.available }
}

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
    { key: 'type', header: 'Scan', render: scan => <><span className="block font-medium whitespace-nowrap text-slate-100">{scanLabel(scan.scan_type)}</span><span className="text-slate-400"><Time value={scan.created_at} /></span></> },
    { key: 'project', header: 'Project', render: scan => name(scan.project_id) },
    { key: 'target', header: 'Target', render: scan => <span className="wrap-anywhere">{scan.result_json?.ArtifactName || 'Not recorded'}</span> },
    { key: 'findings', header: 'Findings', render: scan => <FindingSummary scan={scan} /> },
    { key: 'status', header: 'Status', render: scan => <StatusBadge status={scan.status} /> },
    { key: 'open', header: 'Details', render: scan => <Button size="sm" variant="secondary" aria-label={`View findings of scan ${scan.id}`} onClick={() => onOpen(scan)}>View findings</Button> },
  ]
}

function outcome(scan) {
  const label = scanLabel(scan.scan_type)
  return scan.status === 'completed'
    ? { tone: 'success', text: `${label}: scan finished, ${findingCount(scan)}.` }
    : { tone: 'warning', text: `${label}: the scan did not finish. Open it for details.` }
}

function Summary({ scans, loading }) {
  const latest = latestScans(scans)
  const totals = severityTotals(latest)
  return (
    <>
      <StatStrip label="Security summary" loading={loading}>
        <DashboardMetric label="Recorded scans" loading={loading} value={scans.length} />
        <DashboardMetric label="Current findings" loading={loading} value={findingTotal(latest)} />
        <DashboardMetric label="Critical" loading={loading} value={totals.critical} tone={totals.critical ? 'rose' : undefined} />
        <DashboardMetric label="High" loading={loading} value={totals.high} tone={totals.high ? 'amber' : undefined} />
      </StatStrip>
      <Card>
        <CardHeader title="Findings by severity" description="From the latest finished scan of each project and type." />
        <Breakdown label="Security findings" loading={loading} items={breakdown(totals)} />
      </Card>
    </>
  )
}

function NoScans({ projects, available }) {
  if (!projects.length) return <NoProjects />
  return <p className="ruled-panel-empty">Nothing scanned yet.{available && ' Run a scan to find vulnerable packages, leaked secrets and unsafe settings.'}</p>
}

export default function Security() {
  const { data, loading, problem, retry, update } = useLoad(loadSecurity, 'The scans could not be loaded. Check your connection, then try again.')
  const [notice, setNotice] = useState(null)
  const [formOpen, setFormOpen] = useState(false)
  const [opened, setOpened] = useState(null)
  const { scans = [], projects = [], available = true } = data || {}
  const scanned = loading || scans.length > 0

  function finished(scan) {
    update(now => ({ ...now, scans: [scan, ...now.scans] }))
    setFormOpen(false)
    setNotice(outcome(scan))
  }

  return (
    <div className="dashboard">
      <header className="page-intro mb-0">
        <div>
          <h1 className="page-title">Security</h1>
          <p className="page-description">Scan code, generated files and container images for known problems.</p>
        </div>
        {(loading || projects.length > 0) && (
          <div className="page-actions">
            <AskOpsMind projectId={scans[0]?.project_id || projects[0]?.id} source="security" loading={loading} />
            {available && <Button icon={Play} disabled={loading} onClick={() => setFormOpen(true)}>Run a scan</Button>}
          </div>
        )}
      </header>
      {notice && <Notice tone={notice.tone} onClose={() => setNotice(null)}>{notice.text}</Notice>}
      {!available && <Notice>New scans cannot run here, because this server has no scanner. The GitHub Actions workflow that OpsForge generates scans your code on every pull request and on every push to the default branch.</Notice>}
      {problem && <PanelError onRetry={retry}>{problem}</PanelError>}
      {!problem && scanned && <Summary scans={scans} loading={loading} />}
      {!problem && (
        <Card>
          <CardHeader title="Scans" description="Newest first. Secret values are never stored or shown." />
          {scanned
            ? <CardContent><Table label="Security scans" columns={scanColumns(projects, setOpened)} data={scans} loading={loading} loadingLabel="Loading security scans…" /></CardContent>
            : <NoScans projects={projects} available={available} />}
        </Card>
      )}
      <Modal open={formOpen} title="Run a security scan" onClose={() => setFormOpen(false)}>
        <ScanForm projects={projects} onFinished={finished} />
      </Modal>
      <Modal open={Boolean(opened)} drawer title={opened ? `${scanLabel(opened.scan_type)}, scan #${opened.id}` : ''} description={opened?.result_json?.ArtifactName} onClose={() => setOpened(null)}>
        {opened && <ScanFindings scan={opened} />}
      </Modal>
    </div>
  )
}
