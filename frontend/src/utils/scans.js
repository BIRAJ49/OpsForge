import { counted } from './format'

export const scanTypes = [
  { value: 'source', label: 'All code', help: 'Checks code for vulnerable dependencies, leaked secrets and unsafe settings. Terraform files are only checked for secrets.' },
  { value: 'dependencies', label: 'Dependencies', help: 'Finds known vulnerabilities in the packages your code uses.' },
  { value: 'secrets', label: 'Secrets', help: 'Finds passwords, keys and tokens left in your code.' },
  { value: 'configuration', label: 'Generated files', help: 'Checks the deployment files OpsForge generated for unsafe settings and secrets.' },
  { value: 'image', label: 'Container images', help: 'Finds known vulnerabilities in the images your workflow publishes. They must be public.' },
]
const counts = {
  critical: scan => scan.critical_count,
  high: scan => scan.high_count,
  medium: scan => scan.medium_count,
  low: scan => scan.low_count,
  unknown: scan => scan.result_json?.UnknownCount,
}
export const severities = Object.keys(counts)

const codeTypes = ['source', 'dependencies', 'secrets']

export function readsCode(scanType) {
  return codeTypes.includes(scanType)
}

export function scanLabel(scanType) {
  return scanTypes.find(type => type.value === scanType)?.label || scanType
}

/** The newest finished scan of each project and type, so a fixed problem stops counting. */
export function latestScans(newestFirst) {
  const covered = new Set()
  const latest = []
  for (const scan of newestFirst) {
    const { project_id: project, scan_type: type } = scan
    if (scan.status === 'completed' && !covered.has(`${project} ${type}`)) {
      latest.push(scan)
      // A scan of all code also replaces older scans of its dependencies and secrets.
      const replaced = type === 'source' ? codeTypes : [type]
      for (const name of replaced) covered.add(`${project} ${name}`)
    }
  }
  return latest
}

export function severityTotals(scans) {
  return Object.fromEntries(severities.map(severity => [
    severity, scans.reduce((total, scan) => total + (counts[severity](scan) || 0), 0),
  ]))
}

export function findingTotal(scans) {
  return Object.values(severityTotals(scans)).reduce((total, count) => total + count, 0)
}

export function findingCount(scan) {
  const total = findingTotal([scan])
  return total ? counted(total, 'finding') : 'no findings'
}
