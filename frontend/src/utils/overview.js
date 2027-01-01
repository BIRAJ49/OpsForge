import { api, unwrap } from '../services/api'
import { environmentLabel, projectTypeLabel } from './format'
import { groupBy } from './groupBy'
import { mergeMetricSeries } from './metricSeries'
import { latestScans, severityTotals } from './scans'

async function loadList(path) {
  return unwrap(await api.get(path)) || []
}

export async function loadRecords() {
  const [projects, incidents, scans] = await Promise.all([loadList('/projects'), loadList('/incidents'), loadList('/security/scans')])
  return { projects, incidents, scans }
}

function latest(metric) {
  return metric?.data?.at(-1)?.value
}

/** The current figures of one project. */
export async function loadProjectFigures(projectId) {
  const { mode, metrics = {}, alerts, alerts_mode: alertsMode } = unwrap(await api.get(`/monitoring/projects/${projectId}`)) || {}
  return {
    mode,
    alerts: alertsMode === 'prometheus' ? alerts.length : undefined,
    cpu: latest(metrics.cpu_cores),
    memory: latest(metrics.memory_mib),
    restarts: latest(metrics.restarts),
    series: mergeMetricSeries({ cpu: metrics.cpu_cores?.data }),
  }
}

const targetGroups = { gitops: 'gitops', kubernetes: 'kubernetes', helm: 'kubernetes', docker: 'docker' }

/** Each environment with its number of projects per deployment target. */
export function projectsByEnvironment(projects) {
  return groupBy(projects, (project) => project.environment).map(([environment, members]) => {
    const row = { label: environmentLabel(environment) }
    for (const { deployment_type: type } of members) {
      const group = targetGroups[type] || 'other'
      row[group] = (row[group] || 0) + 1
    }
    return row
  })
}

export function openIncidents(incidents) {
  return incidents.filter(({ status }) => status !== 'resolved')
}

export function incidentsBySeverity(incidents) {
  return ['low', 'medium', 'high', 'critical'].map((severity) => {
    const all = incidents.filter((incident) => String(incident.severity || '').toLowerCase() === severity)
    const open = openIncidents(all).length
    return { label: projectTypeLabel(severity), open, resolved: all.length - open }
  })
}

export function findingsBySeverity(scans) {
  return Object.entries(severityTotals(latestScans(scans))).map(([severity, count]) => ({ label: projectTypeLabel(severity), count }))
}
