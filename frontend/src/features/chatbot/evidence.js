// The server lists the model itself as missing when it gave no answer; the page already says so.
const MODEL_MISSING = 'A configured and responsive OpsMind model'

// Early answers copied "..." from the model's instructions. Those entries say nothing.
const hasWords = text => /[\p{L}\p{N}]/u.test(text || '')

export function suggestionsIn(response) {
  return (response.repair_suggestions ?? []).filter(item => hasWords(item.title) || hasWords(item.guidance))
}

export function missingIn(response) {
  return (response.missing_evidence ?? []).filter(item => hasWords(item) && item !== MODEL_MISSING)
}

export function sourceName(item) {
  return item.path || item.name || item.source_type
}

export function citedNames(ids, evidence = []) {
  return ids.map(id => {
    const item = evidence.find(source => source.id === id)
    return item ? sourceName(item) : id
  })
}

export function sourcesSummary(items) {
  return items.length > 2 ? `Looked at ${items.length} sources` : `Looked at ${items.map(item => sourceName(item)).join(' and ')}`
}

function attachmentState({ status, lines_read: read, line_count: total }) {
  if (status === 'partial' && read < total) return `Attached by you, the ${read} most useful of ${total} lines were read`
  return status === 'partial' ? 'Attached by you, very long lines were cut' : 'Attached by you'
}

export function sourceState(item) {
  if (item.source_type === 'attachment') return attachmentState(item)
  const problem = item.status === 'ok' ? '' : item.status.replaceAll('_', ' ')
  if (item.source_type === 'knowledge') return 'Approved reference guide'
  if (item.origin === 'self_reported') return ['Reported by your app, not verified', problem].filter(Boolean).join(', ')
  if (problem) return problem.replace(/^\w/, letter => letter.toUpperCase())
  return item.origin === 'live' ? 'Live data' : 'Saved in OpsForge'
}
