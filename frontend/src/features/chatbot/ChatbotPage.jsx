import { useEffect, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { Bot, FileCode2, Plus, Send, Trash2 } from 'lucide-react'
import { Button } from '../../components/ui/Button'
import { api, apiErrorMessage, unwrap } from '../../services/api'
import { chatbotApi } from './chatbotApi'
import './chatbot.css'

const SOURCES = {
  configuration: 'Project and generated file',
  deployments: 'Deployment records',
  ci: 'GitHub Actions workflow runs',
  gitops: 'Argo CD status',
  kubernetes: 'Kubernetes workload health',
  diagnosis: 'Deployment diagnosis (metrics, logs and incidents)',
  monitoring: 'Scoped monitoring metrics',
  logs: 'Scoped runtime logs',
  incidents: 'Incident records',
  security: 'Security scan records',
}
const LIVE_SOURCES = new Set(['ci', 'gitops', 'kubernetes', 'monitoring', 'logs'])
const RECORD_SOURCES = new Set(['ci', 'deployments', 'incidents', 'security', 'diagnosis'])

const LOOKBACK_SOURCES = new Set(['diagnosis', 'monitoring', 'logs'])

function evidenceLabel(item) {
  if (item.source_type === 'knowledge') return 'Approved reference guidance'
  if (item.origin === 'self_reported') {
    return `Self-reported · ${item.status.replaceAll('_', ' ')}`
  }
  if (item.status !== 'ok') return item.status.replaceAll('_', ' ')
  return item.origin === 'live' ? 'Verified live snapshot' : 'Stored context'
}

function scopeLabel(source, caps) {
  if (source === 'diagnosis') return 'managed, self-reported and stored evidence'
  if (!LIVE_SOURCES.has(source)) return 'stored context'
  return caps.live_telemetry ? 'live evidence requires verified ownership' : 'live evidence disabled'
}

function Evidence({ items = [] }) {
  if (items.length === 0) return null
  return (
    <details className="chatbot-evidence">
      <summary>Context and evidence ({items.length})</summary>
      <ul>
        {items.map(item => (
          <li key={item.id}>
            <span>{item.path || item.name || item.source_type}</span>
            <span className="chatbot-muted">{evidenceLabel(item)}</span>
            {item.source_type === 'knowledge' && <span className="chatbot-muted">{item.id} · {item.source_uri} · revision {item.source_revision} · index {item.index_version} · {item.license_spdx}</span>}
            {item.record_ids?.length > 0 && <span className="chatbot-muted">Record IDs: {item.record_ids.join(', ')}</span>}
            {item.window_start && item.window_end && <span className="chatbot-muted">Window: {new Date(item.window_start).toLocaleString()} – {new Date(item.window_end).toLocaleString()}</span>}
            {item.reason && <span className="chatbot-muted">{item.reason}</span>}
            {item.observed_at && <time dateTime={item.observed_at}>{new Date(item.observed_at).toLocaleString()}</time>}
          </li>
        ))}
      </ul>
    </details>
  )
}

export default function ChatbotPage() {
  const [params] = useSearchParams()
  const initialProject = params.get('project') || ''
  const initialFile = params.get('file') || ''
  const initialSource = Object.hasOwn(SOURCES, params.get('source')) ? params.get('source') : 'configuration'
  const initialRecord = RECORD_SOURCES.has(initialSource) && /^\d+$/.test(params.get('record') || '') ? params.get('record') : ''
  const [caps, setCaps] = useState(null)
  const [projects, setProjects] = useState([])
  const [files, setFiles] = useState([])
  const [conversations, setConversations] = useState([])
  const [active, setActive] = useState(null)
  const [projectId, setProjectId] = useState(initialProject)
  const [fileId, setFileId] = useState(initialFile)
  const [source, setSource] = useState(initialSource)
  const [recordId, setRecordId] = useState(initialRecord)
  const [lookback, setLookback] = useState(30)
  const [turns, setTurns] = useState([])
  const [question, setQuestion] = useState('')
  const [pending, setPending] = useState(false)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(null)

  useEffect(() => {
    let live = true
    async function load() {
      try {
        const capabilities = await chatbotApi.capabilities()
        if (!live) return
        setCaps(capabilities)
        if (capabilities.enabled) {
          const [available, saved] = await Promise.all([api.get('/projects').then(unwrap), chatbotApi.list()])
          if (live) {
            setProjects(available)
            setConversations(saved)
          }
        }
      } catch (failure) {
        if (live) setError(apiErrorMessage(failure, 'Could not open OpsMind.'))
      } finally {
        if (live) setLoading(false)
      }
    }
    void load()
    return () => { live = false }
  }, [])

  useEffect(() => {
    let live = true
    async function loadFiles() {
      if (!caps?.enabled || !projectId) return
      try {
        const result = unwrap(await api.get(`/projects/${projectId}/generated-files`))
        if (live) setFiles(result)
      } catch (failure) {
        if (live) setError(apiErrorMessage(failure, 'Could not load project files.'))
      }
    }
    void loadFiles()
    return () => { live = false }
  }, [caps, projectId])

  function reset() {
    setActive(null)
    setTurns([])
    setQuestion('')
    setError('')
    setAttempt(null)
    setProjectId('')
    setFileId('')
    setSource('configuration')
    setRecordId('')
    setLookback(30)
    setFiles([])
  }

  async function open(conversation) {
    setPending(true)
    setError('')
    try {
      const history = await chatbotApi.messages(conversation.id)
      setActive(conversation)
      setProjectId(String(conversation.project_id || ''))
      setFileId(String(conversation.file_id || ''))
      setFiles([])
      setTurns(history)
      const last = history.at(-1)?.context
      setSource(last?.source || 'configuration')
      setRecordId(String(last?.record_id || ''))
      setLookback(last?.lookback_minutes || 30)
      setQuestion('')
      setAttempt(null)
    } catch (failure) {
      setError(apiErrorMessage(failure, 'Could not load the conversation.'))
    } finally {
      setPending(false)
    }
  }

  async function send(event) {
    event.preventDefault()
    const text = question.trim()
    if (pending || !caps?.enabled || !text || text.length > 2000 || (source !== 'configuration' && !projectId)) return
    setPending(true)
    setError('')
    try {
      let conversation = active
      if (!conversation) {
        conversation = await chatbotApi.create({
          project_id: projectId ? Number(projectId) : null,
          file_id: fileId ? Number(fileId) : null,
          title: fileId ? `File #${fileId}` : projectId ? `Project #${projectId}` : 'General DevOps chat',
        })
        setActive(conversation)
        setConversations(items => [conversation, ...items])
      }
      const context = {
        source,
        record_id: recordId && RECORD_SOURCES.has(source) ? Number(recordId) : null,
        lookback_minutes: lookback,
      }
      // Retrying an ambiguous network failure uses the same key only for the same context.
      const message = attempt?.message === text && attempt?.conversationId === conversation.id && JSON.stringify(attempt.context) === JSON.stringify(context)
        ? attempt
        : { message: text, conversationId: conversation.id, client_message_id: crypto.randomUUID(), context }
      setAttempt(message)
      const turn = await chatbotApi.send(conversation.id, {
        message: message.message, client_message_id: message.client_message_id, context: message.context,
      })
      setTurns(items => [...items.filter(item => item.id !== turn.id), turn])
      setQuestion('')
      setAttempt(null)
      if (turn.status === 'running') {
        setError('This turn is still running. Reopen the conversation to refresh its result.')
      }
    } catch (failure) {
      setError(apiErrorMessage(failure, 'Could not send the message. Retry or reopen the conversation.'))
    } finally {
      setPending(false)
    }
  }

  async function remove(conversation) {
    if (!window.confirm('Delete this conversation and its stored messages?')) return
    setPending(true)
    setError('')
    try {
      await chatbotApi.remove(conversation.id)
      setConversations(items => items.filter(item => item.id !== conversation.id))
      if (active?.id === conversation.id) reset()
    } catch (failure) {
      setError(apiErrorMessage(failure, 'Could not delete the conversation.'))
    } finally {
      setPending(false)
    }
  }

  const currentProject = projects.find(item => String(item.id) === projectId)
  const currentFiles = files.filter(item => String(item.project_id) === projectId)
  const currentFile = currentFiles.find(item => String(item.id) === fileId)
  return (
    <div className="chatbot-page">
      <header className="page-intro mb-0">
        <div>
          <h1 className="page-title">OpsMind</h1>
          <p className="page-description">Ask questions about configuration, deployments, GitOps, and runtime evidence.</p>
        </div>
      </header>
      {error && <p role="alert" className="chatbot-notice">{error}</p>}
      {loading && <p role="status" className="chatbot-muted">Loading OpsMind…</p>}
      {!loading && caps && !caps.enabled && (
        <section className="chatbot-notice">OpsMind is disabled. Existing AI and DevOps tools are unaffected.</section>
      )}
      {caps?.enabled && (
        <>
          {!caps.model_configured && (
            <p className="chatbot-notice" role="status">OpsMind inference is not configured. Evidence summaries remain available; AI diagnosis is unavailable.</p>
          )}
          <div className="chatbot-workspace">
            <aside className="chatbot-history" aria-label="Conversation history">
              <Button variant="secondary" icon={Plus} onClick={reset} disabled={pending}>New conversation</Button>
              <div className="chatbot-list">
                <h2>Conversations</h2>
                {conversations.length === 0 && <p className="chatbot-muted">No conversations yet.</p>}
                {conversations.map(conversation => (
                  <div className="chatbot-history-row" key={conversation.id}>
                    <button type="button" disabled={pending} className={active?.id === conversation.id ? 'selected' : ''}
                      aria-current={active?.id === conversation.id ? 'true' : undefined} onClick={() => open(conversation)}>
                      {conversation.title}
                      <small>{conversation.project_id ? projects.find(p => p.id === conversation.project_id)?.name || 'Project' : 'General chat'}</small>
                    </button>
                    <button type="button" className="chatbot-icon" disabled={pending} onClick={() => remove(conversation)} aria-label="Delete conversation"><Trash2 size={16}/></button>
                  </div>
                ))}
              </div>
            </aside>
            <section className="chatbot-panel" aria-label="Chat">
              <div className="chatbot-context">
                <label>Project<select value={projectId} disabled={Boolean(active) || pending}
                  onChange={event => { setProjectId(event.target.value); setFileId(''); setRecordId(''); setFiles([]) }}>
                  <option value="">General knowledge</option>
                  {projects.map(project => <option key={project.id} value={project.id}>{project.name} · {project.environment}</option>)}
                </select></label>
                <label>Generated file<select value={fileId} disabled={!projectId || Boolean(active) || pending}
                  onChange={event => setFileId(event.target.value)}>
                  <option value="">No file selected</option>
                  {fileId && !currentFile && <option value={fileId}>Selected file #{fileId}</option>}
                  {currentFiles.map(file => <option key={file.id} value={file.id}>{file.file_path}</option>)}
                </select></label>
                <label>Evidence source<select value={source} disabled={pending}
                  onChange={event => { setSource(event.target.value); setRecordId('') }}>
                  {Object.entries(SOURCES).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
                </select></label>
                {LOOKBACK_SOURCES.has(source) && <label>Lookback<select value={lookback} disabled={pending}
                  onChange={event => setLookback(Number(event.target.value))}>
                  {[15, 30, 60].map(minutes => <option key={minutes} value={minutes}>{minutes} minutes</option>)}
                </select></label>}
              </div>
              <div className="chatbot-scope">
                {currentProject ? <span>{currentProject.name} · {currentProject.environment}</span> : <span>General chat</span>}
                {fileId && <span><FileCode2 size={14}/>{currentFile?.file_path || `File #${fileId}`}</span>}
                {recordId && <span>Record #{recordId}</span>}
                <span className="chatbot-muted">Read-only · {scopeLabel(source, caps)}</span>
                {!projectId && source !== 'configuration' && <span className="chatbot-muted">Select a project to request evidence.</span>}
              </div>
              {source === 'diagnosis' && <p className="chatbot-notice">Diagnosis uses available project metrics, shared redacted log excerpts and incident records. Evidence may be sent to the configured OpsMind model; answers are saved in the conversation. External reports are not independently verified.</p>}
              <div className="chatbot-messages" aria-live="polite" aria-busy={pending}>
                {turns.length === 0 && <div className="chatbot-empty">
                  <Bot size={28}/>
                  <h2>What are you working on?</h2>
                  <p>Select a project or generated file, then ask for an explanation or guidance.</p>
                  <div>{(source === 'diagnosis' ? ['Diagnose this deployment using the available evidence.'] : ['Explain this configuration.', 'What should I check before deploying?']).map(prompt => (
                    <button type="button" key={prompt} disabled={pending} onClick={() => setQuestion(prompt)}>{prompt}</button>
                  ))}</div>
                </div>}
                {turns.map(turn => (
                  <div className="chatbot-turn" key={turn.id}>
                    <div className="chatbot-user"><span>You</span><p>{turn.question}</p></div>
                    <div className="chatbot-answer">
                      <span><Bot size={15}/> OpsMind</span>
                      {turn.response ? <>
                        <p>{turn.response.answer}</p>
                        {turn.response.repair_suggestions?.length > 0 && <section className="chatbot-evidence">
                          <h3>Proposed repairs · not executed or validated</h3>
                          <ul>{turn.response.repair_suggestions.map((suggestion, index) => <li key={index}><strong>{suggestion.title}</strong><p>{suggestion.guidance}</p><span className="chatbot-muted">Evidence: {suggestion.evidence_ids.join(', ')}</span></li>)}</ul>
                        </section>}
                        <p className="chatbot-muted">{turn.status === 'degraded' ? 'Limited response' : 'AI-generated suggestion'} · not validated</p>
                        {turn.response.missing_evidence?.length > 0 && <p className="chatbot-muted">Missing evidence: {turn.response.missing_evidence.join('; ')}</p>}
                        <Evidence items={turn.response.evidence}/>
                      </> : <p className="chatbot-muted">{turn.status === 'running' ? 'Answer pending. Reopen this conversation to refresh.' : 'This turn was interrupted. Send a new message to retry.'}</p>}
                    </div>
                  </div>
                ))}
                {pending && <p className="chatbot-muted" role="status">Working…</p>}
              </div>
              <form className="chatbot-compose" onSubmit={send}>
                <label htmlFor="chatbot-message">Message</label>
                <textarea id="chatbot-message" rows={3} maxLength={2000} value={question}
                  disabled={pending} placeholder="Ask a DevOps question. Do not enter credentials or secrets."
                  onChange={event => setQuestion(event.target.value)}/>
                <div><span className="chatbot-muted">{question.length}/2000 · Advisory only</span>
                  <Button icon={Send} type="submit" disabled={pending || !question.trim() || question.length > 2000 || (!projectId && source !== 'configuration')}>Send</Button>
                </div>
              </form>
            </section>
          </div>
        </>
      )}
    </div>
  )
}
