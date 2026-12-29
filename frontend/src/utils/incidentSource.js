export function isExternalIncident(incident) {
  return incident?.source === 'external_reporter'
}

const sourceLabels = {
  external_reporter: 'External reporter, not verified',
  manual: 'Recorded by hand',
  prometheus: 'Prometheus alert',
  kubernetes: 'Kubernetes check',
  security: 'Security scan',
}

export function incidentSourceLabel(incident) {
  const source = incident?.source
  return sourceLabels[source] || source || 'Not recorded'
}
