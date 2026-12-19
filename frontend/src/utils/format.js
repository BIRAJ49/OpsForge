const relativeFormat = new Intl.RelativeTimeFormat('en', { numeric: 'auto' })
const steps = [
  ['year', 31536000],
  ['month', 2592000],
  ['week', 604800],
  ['day', 86400],
  ['hour', 3600],
  ['minute', 60],
]

export function relativeTime(value, now = Date.now()) {
  const time = new Date(value).getTime()
  if (!value || !Number.isFinite(time)) return ''
  const seconds = Math.round((time - now) / 1000)
  for (const [unit, size] of steps) {
    if (Math.abs(seconds) >= size) return relativeFormat.format(Math.round(seconds / size), unit)
  }
  return 'just now'
}

export function absoluteTime(value) {
  const date = new Date(value)
  return value && Number.isFinite(date.getTime())
    ? date.toLocaleString('en', { dateStyle: 'medium', timeStyle: 'short' })
    : ''
}

const typeLabels = {
  gitops: 'GitOps',
  kubernetes: 'Kubernetes',
  docker: 'Docker',
  docker_compose: 'Docker Compose',
  helm: 'Helm',
  cicd: 'CI/CD',
  'ci/cd': 'CI/CD',
  terraform: 'Terraform',
  aws: 'AWS',
  fullstack: 'Full stack',
}

export function projectTypeLabel(value) {
  if (!value) return 'Project'
  const key = String(value).toLowerCase()
  return typeLabels[key] || key.replace(/[_-]+/g, ' ').replace(/^\w/, (letter) => letter.toUpperCase())
}
