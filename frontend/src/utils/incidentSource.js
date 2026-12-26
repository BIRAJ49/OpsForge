export function isExternalIncident(incident) {
  return incident?.source === 'external_reporter'
}

export function incidentSourceLabel(incident) {
  return isExternalIncident(incident) ? 'External · self-reported' : incident?.source || 'Not reported'
}
