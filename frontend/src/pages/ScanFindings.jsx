import { useCallback } from 'react'
import { Notice } from '../components/ui/Notice'
import { PanelError, PanelLoading } from '../components/ui/PanelState'
import { StatusBadge } from '../components/ui/StatusBadge'
import { useLoad } from '../hooks/useLoad'
import { api, unwrap } from '../services/api'
import { severities } from '../utils/scans'

function updateAdvice({ PkgName: name = 'this package', InstalledVersion: installed = '', FixedVersion: fixed }) {
  const current = `${name} ${installed}`.trim()
  return fixed ? `Update ${current} to ${fixed}.` : `No fixed version of ${current} is known yet.`
}

const categories = {
  Vulnerabilities: { id: 'VulnerabilityID', advice: updateAdvice },
  Misconfigurations: { id: 'ID', advice: finding => finding.Resolution || 'Review this setting.' },
  Secrets: { id: 'RuleID', advice: () => 'Revoke this credential, then remove it from the code and the Git history.' },
}
const failures = {
  image: 'Not every image could be read, so this result is incomplete. Check that each image is published and public, then scan again.',
  other: 'The scan did not finish, so it says nothing about the project. Try again, or ask the operator to check the server log.',
}
// Images can have thousands of findings: the browser renders those below the fold when they come near.
const VISIBLE_AT_FIRST = 12
const deferred = '[content-visibility:auto] [contain-intrinsic-size:auto_none_auto_9rem]'

function rank({ severity }) {
  return severities.indexOf(severity.toLowerCase())
}

function describe(group, finding, { id, advice }) {
  const severity = (finding.Severity || 'UNKNOWN').toLowerCase()
  const line = finding.StartLine ? `, line ${finding.StartLine}` : ''
  return {
    id: finding[id],
    title: finding.Title || finding[id] || 'Finding without a name',
    severity: severities.includes(severity) ? severity : 'unknown',
    location: group.Target ? `${group.Target}${line}` : 'Location not recorded',
    advice: advice(finding),
  }
}

function findingsOf(report) {
  const findings = (report?.Results || []).flatMap(group => Object.entries(categories).flatMap(
    ([name, category]) => (group[name] || []).map(finding => describe(group, finding, category)),
  ))
  // A saved report never changes, so the position identifies a finding. The same problem can be listed twice.
  return findings.sort((first, second) => rank(first) - rank(second)).map((finding, index) => ({ ...finding, position: index + 1 }))
}

function Finding({ finding, className }) {
  return (
    <li className={`grid gap-1.5 py-4 first:pt-0 last:pb-0 ${className}`}>
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <StatusBadge status={finding.severity} />
        <span className="font-mono text-[.8125rem] text-slate-400">{finding.id}</span>
      </div>
      <h3 className="text-base font-semibold wrap-anywhere text-slate-100">{finding.title}</h3>
      <p className="font-mono text-[.8125rem] wrap-anywhere text-slate-300">{finding.location}</p>
      <p className="max-w-prose text-sm wrap-anywhere text-slate-300">{finding.advice}</p>
    </li>
  )
}

export default function ScanFindings({ scan }) {
  const request = useCallback(async () => findingsOf(unwrap(await api.get(`/security/scans/${scan.id}`)).result_json), [scan.id])
  const { data: findings, loading, problem, retry } = useLoad(request, 'The findings could not be loaded. Check your connection, then try again.')

  if (problem) return <PanelError onRetry={retry}>{problem}</PanelError>
  if (loading) return <PanelLoading label="Loading findings…" />
  return (
    <div className="grid gap-4">
      {scan.status !== 'completed' && <Notice tone="warning">{failures[scan.scan_type] || failures.other}</Notice>}
      {scan.status === 'completed' && !findings.length && <p className="text-sm text-slate-300">Nothing found. Scans only know published problems, so this does not prove that the project is secure.</p>}
      {findings.length > 0 && (
        <ul className="divide-y divide-slate-800">
          {findings.map(finding => <Finding key={finding.position} finding={finding} className={finding.position > VISIBLE_AT_FIRST ? deferred : ''} />)}
        </ul>
      )}
    </div>
  )
}
