import { describe, expect, it } from 'vitest'
import { answerBlocks, inlineParts } from '../src/features/chatbot/answerBlocks'
import { citedNames, missingIn, sourcesIn, sourceState, sourcesSummary, suggestionsIn } from '../src/features/chatbot/evidence'
import {
  NO_CONTEXT, contextFromLink, contextHint, contextOf, contextRequest, conversationTitle, examplesFor, groupByDay,
} from '../src/features/chatbot/chatbotContext'

const shape = answer => answerBlocks(answer).map(({ kind, code, lines, start }) => ({
  kind, ...(start && { start }), content: code ?? lines.map(line => line.text),
}))

describe('answer formatting', () => {
  it('separates paragraphs, lists, headings and commands', () => {
    const answer = '## Roll back\nFirst look at the history.\nThen undo it.\n\n- one\n* two\n\n```bash\nkubectl rollout undo deployment/web\n```\n2. Check the pods'
    expect(shape(answer)).toEqual([
      { kind: 'heading', content: ['Roll back'] },
      { kind: 'text', content: ['First look at the history.', 'Then undo it.'] },
      { kind: 'bullets', content: ['one', 'two'] },
      { kind: 'code', content: 'kubectl rollout undo deployment/web' },
      { kind: 'steps', start: 2, content: ['Check the pods'] },
    ])
  })

  it('keeps commands whole when the fence is short, unnamed, empty or never closed', () => {
    expect(shape('Run ```kubectl get pods``` now')).toEqual([
      { kind: 'text', content: ['Run'] }, { kind: 'code', content: 'kubectl get pods' }, { kind: 'text', content: ['now'] },
    ])
    expect(shape('```\n  indented: true\n```')).toEqual([{ kind: 'code', content: '  indented: true' }])
    expect(shape('```kubectl get pods\nkubectl get nodes')).toEqual([{ kind: 'code', content: 'kubectl get pods\nkubectl get nodes' }])
    expect(shape('``````')).toEqual([])
  })

  it('finds code and bold text and leaves unmatched marks alone', () => {
    const parts = text => inlineParts(text).map(({ kind, text: value }) => [kind, value])
    expect(parts('Use `latest` or **pin** it')).toEqual([
      ['text', 'Use '], ['code', 'latest'], ['text', ' or '], ['strong', 'pin'], ['text', ' it'],
    ])
    expect(parts('2 ** 3 and one ` mark')).toEqual([['text', '2 ** 3 and one ` mark']])
  })
})

describe('what an answer is based on', () => {
  it('hides entries without words and the note about the model itself', () => {
    expect(suggestionsIn({ repair_suggestions: [{ title: '...', guidance: '…' }, { title: 'Pin the tag', guidance: '...' }] }))
      .toEqual([{ title: 'Pin the tag', guidance: '...' }])
    expect(missingIn({ missing_evidence: ['...', 'A configured and responsive OpsMind model', 'Pod status'] })).toEqual(['Pod status'])
    expect(suggestionsIn({})).toEqual([])
    expect(missingIn({})).toEqual([])
  })

  it('leaves out the guides of OpsForge, but not the material of other people', () => {
    const own = { id: 'kb-1', name: 'Pod stays Pending', source_type: 'knowledge', license_spdx: 'LicenseRef-Operator-Owned' }
    const others = { ...own, id: 'kb-2', name: 'Helm examples', license_spdx: 'Apache-2.0' }
    const logs = { id: 'logs', name: 'Logs' }
    expect(sourcesIn({ evidence: [own, others, logs] })).toEqual([others, logs])
    expect(sourcesIn({})).toEqual([])
  })

  it('names the sources and says how far they can be trusted', () => {
    const file = { id: 'file', path: 'Dockerfile', status: 'ok' }
    expect(sourcesSummary([{ name: 'shop' }, file])).toBe('Looked at shop and Dockerfile')
    expect(sourcesSummary([file, file, file])).toBe('Looked at 3 sources')
    expect(citedNames(['file', 'unknown'], [file, { id: 'project', name: 'shop' }])).toEqual(['Dockerfile'])
    expect(sourceState(file)).toBe('Saved in OpsForge')
    expect(sourceState({ status: 'ok', origin: 'live' })).toBe('Live data')
    expect(sourceState({ status: 'sensitive_file' })).toBe('Sensitive file')
    expect(sourceState({ status: 'ok', source_type: 'knowledge' })).toBe('Approved reference guide')
    expect(sourceState({ status: 'partial', origin: 'self_reported' })).toBe('Reported by your app, not verified, partial')
  })
})

describe('conversation context', () => {
  const link = query => contextFromLink(new URLSearchParams(query))

  it('accepts only known sources and numeric records from a link', () => {
    expect(link('project=12&source=deployments&record=7')).toEqual({ ...NO_CONTEXT, projectId: '12', source: 'deployments', recordId: '7' })
    expect(link('source=toString&record=7')).toEqual(NO_CONTEXT)
    expect(link('source=deployments&record=7x').recordId).toBe('')
    expect(link('source=logs&record=7').recordId).toBe('')
  })

  it('continues with the context of the last question and sends records only where they belong', () => {
    const history = [{ context: { source: 'logs' } }, { context: { source: 'ci', record_id: 5, lookback_minutes: 60 } }]
    const context = contextOf({ project_id: 12, file_id: null }, history)
    expect(context).toEqual({ projectId: '12', fileId: '', source: 'ci', recordId: '5', lookback: 60 })
    expect(contextRequest(context)).toEqual({ source: 'ci', record_id: 5, lookback_minutes: 60 })
    expect(contextRequest({ ...context, source: 'logs' }).record_id).toBeNull()
    expect(contextOf({}, [])).toEqual(NO_CONTEXT)
  })

  it('explains what a source needs before the question is sent', () => {
    const project = { ...NO_CONTEXT, projectId: '12' }
    expect(contextHint(project, true)).toBe('')
    expect(contextHint({ ...project, source: 'incidents' }, true)).toBe('')
    expect(contextHint({ ...NO_CONTEXT, source: 'logs' }, true)).toContain('Choose a project first.')
    expect(contextHint({ ...project, source: 'logs' }, true)).toContain('ownership OpsForge has verified')
    expect(contextHint({ ...project, source: 'logs' }, false)).toContain('This server does not run your app')
    expect(contextHint({ ...project, source: 'diagnosis' }, false)).toContain('They are sent to the configured model')
  })

  it('suggests questions that fit the selection', () => {
    expect(examplesFor(NO_CONTEXT)).toContain('How do I roll back a Kubernetes deployment?')
    expect(examplesFor({ ...NO_CONTEXT, projectId: '12' })).toContain('Explain this configuration.')
    expect(examplesFor({ ...NO_CONTEXT, source: 'security' })).toEqual(['What needs attention here?'])
  })

  it('names a conversation after the first line of its question', () => {
    expect(conversationTitle('  Why did it fail?\nHere is the log')).toBe('Why did it fail?')
    const long = conversationTitle(`${'🚀'.repeat(100)}`)
    expect([...long]).toHaveLength(80)
    expect(long.endsWith('🚀…')).toBe(true)
  })

  it('groups conversations by the day they were last used', () => {
    const now = new Date(2026, 11, 29, 0, 30)
    const at = (day, hour) => new Date(2026, 11, day, hour).toISOString()
    const items = [{ id: 1, updated_at: at(29, 0) }, { id: 2, updated_at: at(28, 23) }, { id: 3, updated_at: at(28, 1) }, { id: 4, updated_at: at(20, 9) }, { id: 5 }]
    expect(groupByDay(items, now).map(([day, found]) => [day, found.map(item => item.id)]))
      .toEqual([['Today', [1]], ['Yesterday', [2, 3]], ['Earlier', [4, 5]]])
    expect(groupByDay([])).toEqual([])
  })
})
