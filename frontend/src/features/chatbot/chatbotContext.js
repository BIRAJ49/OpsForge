// What OpsMind can look at, in the order the menu shows it.
export const SOURCES = {
  configuration: 'Project and file',
  deployments: 'Deployments',
  ci: 'GitHub Actions runs',
  gitops: 'Argo CD status',
  kubernetes: 'Kubernetes health',
  diagnosis: 'Metrics, logs and incidents',
  monitoring: 'Metrics',
  logs: 'Logs',
  incidents: 'Incidents',
  security: 'Security scans',
}
export const PERIOD_SOURCES = new Set(['diagnosis', 'monitoring', 'logs'])
export const MESSAGE_LIMIT = 2000
export const NO_CONTEXT = { projectId: '', fileId: '', source: 'configuration', recordId: '', lookback: 30 }

/* They come from the cluster of this server. */
const LIVE_SOURCES = new Set(['gitops', 'kubernetes', 'monitoring', 'logs'])
const RECORD_SOURCES = new Set(['ci', 'deployments', 'incidents', 'security', 'diagnosis'])
const TITLE_LENGTH = 80

/** What can be chosen. A source without data stays while an older conversation uses it. */
export function sourcesFor(liveData, chosen) {
  return Object.entries(SOURCES).filter(([key]) => liveData || key === chosen || !LIVE_SOURCES.has(key))
}

/** The project, file, source and record that another page linked to. */
export function contextFromLink(params) {
  const source = Object.hasOwn(SOURCES, params.get('source')) ? params.get('source') : NO_CONTEXT.source
  const record = params.get('record') || ''
  return {
    ...NO_CONTEXT,
    projectId: params.get('project') || '',
    fileId: params.get('file') || '',
    source,
    recordId: RECORD_SOURCES.has(source) && /^\d+$/.test(record) ? record : '',
  }
}

/** A saved conversation continues with the context of its last question. */
export function contextOf(conversation, history) {
  const last = history.at(-1)?.context
  return {
    projectId: String(conversation.project_id || ''),
    fileId: String(conversation.file_id || ''),
    source: last?.source || NO_CONTEXT.source,
    recordId: String(last?.record_id || ''),
    lookback: last?.lookback_minutes || NO_CONTEXT.lookback,
  }
}

export function contextRequest({ source, recordId, lookback }) {
  return {
    source,
    record_id: recordId && RECORD_SOURCES.has(source) ? Number(recordId) : null,
    lookback_minutes: lookback,
  }
}

export function needsProject({ source, projectId }) {
  return source !== NO_CONTEXT.source && !projectId
}

/** What to know before asking, or nothing when there is nothing to know. */
export function contextHint(context, liveData) {
  if (needsProject(context)) return 'Choose a project first. These records belong to one project.'
  if (context.source === 'diagnosis') {
    return 'OpsMind will use this project’s metrics, redacted log excerpts and incidents. They are sent to the configured model, and the answer is saved here. Data reported by your app is not verified.'
  }
  if (!LIVE_SOURCES.has(context.source)) return ''
  return liveData
    ? 'Live data only works for projects whose ownership OpsForge has verified.'
    : 'This server does not run your app, so there is nothing to look at here.'
}

export function examplesFor({ projectId, source }) {
  if (source === 'diagnosis') return ['Diagnose this deployment using the available evidence.']
  if (source !== NO_CONTEXT.source) return ['What needs attention here?']
  const beforeDeploying = 'What should I check before deploying?'
  return projectId
    ? ['Explain this configuration.', beforeDeploying]
    : [beforeDeploying, 'How do I roll back a Kubernetes deployment?']
}

/** Names a conversation after its first question. */
export function conversationTitle(question) {
  const letters = [...question.trim().split('\n')[0].trim()]
  return letters.length > TITLE_LENGTH
    ? `${letters.slice(0, TITLE_LENGTH - 1).join('').trimEnd()}…`
    : letters.join('')
}

export function groupByDay(conversations, now = new Date()) {
  const midnight = daysAgo => new Date(now.getFullYear(), now.getMonth(), now.getDate() - daysAgo)
  const days = [['Today', midnight(0)], ['Yesterday', midnight(1)]]
  const groups = new Map()
  for (const conversation of conversations) {
    const used = new Date(conversation.updated_at)
    const day = days.find(([, start]) => used >= start)?.[0] ?? 'Earlier'
    groups.set(day, [...(groups.get(day) ?? []), conversation])
  }
  return [...groups]
}
