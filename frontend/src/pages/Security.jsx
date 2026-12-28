import { Bot, Play } from 'lucide-react'
import { useCallback, useEffect, useState } from 'react'
import { Button, ButtonLink } from '../components/ui/Button'
import { Breakdown, DashboardMetric, StatStrip } from '../components/ui/DashboardPanels'
import { PanelLoading } from '../components/ui/PanelState'
import { Card, CardHeader, CardContent } from '../components/ui/Card'
import { StatusBadge } from '../components/ui/StatusBadge'
import { Table } from '../components/ui/Table'
import { api, apiErrorMessage, unwrap } from '../services/api'

export default function Security() {
  const [scans, setScans] = useState([])
  const [issues, setIssues] = useState([])
  const [projects, setProjects] = useState([])
  const [selectedProjectId, setSelectedProjectId] = useState('')
  const [scanType, setScanType] = useState('image')
  const [message, setMessage] = useState('')
  const [scanLoading, setScanLoading] = useState(false)
  const [loaded, setLoaded] = useState(false)
  const [loading, setLoading] = useState(true)

  const applyScans = useCallback((scanData, projectData = []) => {
    setScans(scanData)
    if (scanData.length) {
      setIssues(scanData.map((scan) => {
        const project = projectData.find((item) => item.id === scan.project_id)
        const total = scan.critical_count + scan.high_count + scan.medium_count + scan.low_count
        const target = scan.result_json?.ArtifactName || scan.result_json?.ArtifactID || scan.scan_type
        return {
          issue: `${scan.scan_type} scan ${scan.status}`,
          severity: scan.critical_count ? 'Critical' : scan.high_count ? 'High' : scan.medium_count ? 'Medium' : scan.low_count ? 'Low' : 'None reported',
          resource: project ? project.name : `Project ${scan.project_id}`,
          target,
          recommendation: scan.status === 'completed'
            ? `${total} findings. Review the finding IDs and remediate through a reviewed change.`
            : 'Scan failed or incomplete; check the selected source and scanner availability.',
          status: scan.status,
        }
      }))
    } else {
      setIssues([])
    }
  }, [])

  useEffect(() => {
    async function loadSecurityData() {
      try {
        const [scanResponse, projectResponse] = await Promise.all([
          api.get('/security/scans'),
          api.get('/projects'),
        ])
        const scanData = unwrap(scanResponse)
        const projectData = unwrap(projectResponse)
        setProjects(projectData)
        if (projectData.length) setSelectedProjectId((value) => value || String(projectData[0].id))
        applyScans(scanData, projectData)
        setLoaded(true)
      } catch (error) {
        setMessage(apiErrorMessage(error, 'Could not load security scans'))
      } finally {
        setLoading(false)
      }
    }
    void loadSecurityData()
  }, [applyScans])

  async function runScan() {
    if (!selectedProjectId) {
      setMessage('Select a project before running a scan.')
      return
    }
    setMessage('')
    setScanLoading(true)
    try {
      const created = unwrap(await api.post(`/security/scan/project/${selectedProjectId}?scan_type=${scanType}`))
      const nextScans = [created, ...scans.filter((scan) => scan.id !== created.id)]
      applyScans(nextScans, projects)
      setLoaded(true)
      setMessage(created.status === 'completed' ? 'Trivy scan completed.' : 'Trivy scan failed. Review the result details below.')
    } catch (error) {
      setMessage(apiErrorMessage(error, 'Could not run Trivy scan'))
    } finally {
      setScanLoading(false)
    }
  }

  const totals = scans.reduce((acc, scan) => ({
    critical: acc.critical + (scan.critical_count || 0),
    high: acc.high + (scan.high_count || 0),
    medium: acc.medium + (scan.medium_count || 0),
    low: acc.low + (scan.low_count || 0),
  }), { critical: 0, high: 0, medium: 0, low: 0 })

  return (
    <div className="space-y-6">
      <header className="col-span-full">
        <h1 className="page-title">Security</h1>
        <p className="page-description">Scan images, dependencies, configuration and secrets for your projects.</p>
      </header>
      <StatStrip label="Security summary" loading={loading}>
        <DashboardMetric label="Recorded scans" loading={loading} value={loaded ? scans.length : '—'} />
        <DashboardMetric label="Total findings" loading={loading} value={loaded ? totals.critical + totals.high + totals.medium + totals.low : '—'} />
        <DashboardMetric label="Critical" loading={loading} value={loaded ? totals.critical : '—'} tone={totals.critical ? 'rose' : undefined} />
        <DashboardMetric label="High" loading={loading} value={loaded ? totals.high : '—'} tone={totals.high ? 'amber' : undefined} />
      </StatStrip>
      <Card>
        <CardHeader title="Findings by severity" description="Counts across recorded scans; not a score or a claim of compliance." />
        {loading ? <PanelLoading label="Loading findings…" rows={2} /> : loaded ? <Breakdown label="Security findings" items={[{ label: 'Critical', value: totals.critical, tone: 'rose' }, { label: 'High', value: totals.high, tone: 'amber' }, { label: 'Medium', value: totals.medium }, { label: 'Low', value: totals.low, tone: 'muted' }]} /> : <p className="ruled-panel-empty">Scan results are not available.</p>}
      </Card>
      <Card>
        <CardHeader
          title="Security issues"
          description="Trivy scans the selected target; source scans use the linked GitHub repository."
          action={
            <div className="flex flex-col gap-2 sm:flex-row">
              <select
                value={selectedProjectId}
                onChange={(event) => setSelectedProjectId(event.target.value)}
                className="h-10 rounded-md border border-slate-700 bg-slate-950 px-3 text-sm text-slate-100 outline-none focus:border-cyan-400"
              >
                {projects.length ? projects.map((project) => (
                  <option key={project.id} value={project.id}>{project.name}</option>
                )) : <option value="">No projects</option>}
              </select>
              <select aria-label="Scan type" value={scanType} onChange={event => setScanType(event.target.value)} className="h-10 rounded-md border border-slate-700 bg-slate-950 px-3 text-sm">
                <option value="image">Container image</option>
                <option value="dependencies">Repository dependencies</option>
                <option value="configuration">Generated configuration</option>
                <option value="secrets">Repository secrets</option>
                <option value="source">Full repository scan</option>
              </select>
              {selectedProjectId && <ButtonLink to={`/app/opsmind?project=${selectedProjectId}&source=security`} variant="secondary" icon={Bot}>Ask OpsMind</ButtonLink>}
              <Button icon={Play} loading={scanLoading} onClick={runScan}>Run Trivy scan</Button>
            </div>
          }
        />
        <CardContent>
          {message ? <div className="mb-4 rounded-md border border-cyan-400/30 bg-cyan-400/10 p-3 text-sm text-cyan-100">{message}</div> : null}
          <Table
            columns={[
              { key: 'issue', header: 'Issue', render: (row) => <span className="font-medium text-slate-100">{row.issue}</span> },
              { key: 'severity', header: 'Severity', render: (row) => <StatusBadge status={row.severity} /> },
              { key: 'resource', header: 'Resource' },
              { key: 'target', header: 'Target' },
              { key: 'recommendation', header: 'Recommendation' },
              { key: 'status', header: 'Status', render: (row) => <StatusBadge status={row.status} /> },
            ]}
            data={issues}
            loading={loading}
            loadingLabel="Loading security scans…"
            emptyMessage={loaded ? 'No scans recorded.' : 'Scan results unavailable.'}
          />
        </CardContent>
      </Card>
      {scans.length > 0 && <Card>
        <CardHeader title="Finding details" description="Only safe finding identifiers and remediation metadata are retained. Secret values are never shown." />
        <CardContent>
          {scans.map(scan => <details key={scan.id} className="border-b border-slate-800 py-3">
            <summary className="cursor-pointer text-sm">Scan #{scan.id} · {scan.scan_type} · {scan.status}</summary>
            {(scan.result_json?.Results || []).map((group, index) => <div key={index} className="mt-2 text-xs text-slate-300">
              {['Vulnerabilities', 'Misconfigurations', 'Secrets'].flatMap(category => (group[category] || []).map((finding, itemIndex) => <p key={category + itemIndex}>{finding.VulnerabilityID || finding.ID || finding.RuleID || 'Finding'} · {finding.Severity}{finding.PkgName ? ` · ${finding.PkgName}` : ''}{finding.FixedVersion ? ` · Fix: ${finding.FixedVersion}` : ''}</p>))}
            </div>)}
          </details>)}
        </CardContent>
      </Card>}
    </div>
  )
}
