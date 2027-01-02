import { groupBy } from './groupBy'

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

const lineFormat = new Intl.DateTimeFormat('en', { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit', second: '2-digit', hourCycle: 'h23' })

/** The time of a log line, to the second: "Dec 29, 07:38:12". */
export function lineTime(value) {
  const date = new Date(value)
  return value && Number.isFinite(date.getTime()) ? lineFormat.format(date) : 'No time'
}

const numberFormat = new Intl.NumberFormat('en')

/** 12345 becomes 12,345. */
export function formatNumber(value) {
  return numberFormat.format(value)
}

/** "1 file", "12,345 files". For words that only need an s. */
export function counted(count, word) {
  return `${formatNumber(count)} ${word}${count === 1 ? '' : 's'}`
}

const KILOBYTE = 1024
const MEGABYTE = KILOBYTE * KILOBYTE

/** 5452595 becomes 5.2 MB. */
export function fileSize(bytes) {
  return bytes < MEGABYTE ? `${Math.ceil(bytes / KILOBYTE)} KB` : `${(bytes / MEGABYTE).toFixed(1)} MB`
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

const environmentLabels = { dev: 'Development', staging: 'Staging', prod: 'Production' }

export function environmentLabel(value) {
  return environmentLabels[value] || value || 'Not set'
}

/** https://github.com/owner/repo.git becomes owner/repo. */
export function repositoryName(url) {
  return url.replace(/^https?:\/\/(www\.)?github\.com\//, '').replace(/(\.git)?\/?$/, '')
}

/* The groups of generated files, in the order in which they are used. */
const fileTypeLabels = {
  docker: 'Docker',
  compose: 'Docker Compose',
  env: 'Environment',
  github_actions: 'GitHub Actions',
  kubernetes: 'Kubernetes',
  helm: 'Helm',
  argocd: 'Argo CD',
  terraform: 'Terraform',
  security: 'Security',
  docs: 'Documentation',
}
const fileTypes = Object.keys(fileTypeLabels)

export function fileTypeLabel(value = 'other') {
  return fileTypeLabels[value] || projectTypeLabel(value)
}

/** Files or file options by type, as a list of [type, members]. */
export function groupByFileType(files) {
  const place = (type) => (fileTypes.includes(type) ? fileTypes.indexOf(type) : fileTypes.length)
  return groupBy(files, (file) => file.file_type || 'other').sort(([a], [b]) => place(a) - place(b))
}

export function projectTypeLabel(value) {
  if (!value) return 'Project'
  const known = typeLabels[value.toLowerCase()]
  // Written with capitals it is a name already, such as "Self-Healing DevOps".
  if (known || /[A-Z]/.test(value)) return known || value
  return value.replaceAll(/[_-]+/g, ' ').replace(/^\w/, (letter) => letter.toUpperCase())
}
