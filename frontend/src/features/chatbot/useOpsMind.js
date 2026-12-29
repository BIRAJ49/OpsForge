import { useEffect, useRef, useState } from 'react'
import { confirmAction } from '../../components/ui/confirm'
import { api, apiErrorMessage, unwrap } from '../../services/api'
import { chatbotApi } from './chatbotApi'
import { NO_CONTEXT, contextOf, contextRequest, conversationTitle } from './chatbotContext'

const NO_TURNS = []

/** Questions written while OpsMind still answers, in the order they were written. The ref is what counts
    for requests that end later; the state shows the same list on the page. */
function useQueue() {
  const waiting = useRef([])
  const [queue, setQueue] = useState([])

  function change(messages) {
    waiting.current = messages
    setQueue(messages)
  }

  return {
    queue,
    enqueue: message => change([...waiting.current, message]),
    dequeue: key => change(waiting.current.filter(item => item.key !== key)),
    forget: conversationId => change(waiting.current.filter(item => item.conversation.id !== conversationId)),
    takeNext() {
      const [next, ...others] = waiting.current
      if (next) change(others)
      return next
    },
  }
}

function useOpening() {
  const [round, setRound] = useState(0)
  const [loading, setLoading] = useState(true)
  const [failure, setFailure] = useState('')
  const [caps, setCaps] = useState(null)
  const [projects, setProjects] = useState([])
  const [conversations, setConversations] = useState([])

  useEffect(() => {
    let live = true
    async function load() {
      try {
        const capabilities = await chatbotApi.capabilities()
        if (!live) return
        setCaps(capabilities)
        if (!capabilities.enabled) return
        const [available, saved] = await Promise.all([api.get('/projects').then(unwrap), chatbotApi.list()])
        if (!live) return
        setProjects(available)
        setConversations(saved)
      } catch (error) {
        if (live) setFailure(apiErrorMessage(error, 'OpsMind could not be opened. Check your connection, then try again.'))
      } finally {
        if (live) setLoading(false)
      }
    }
    void load()
    return () => { live = false }
  }, [round])

  function reload() {
    setFailure('')
    setLoading(true)
    setRound(count => count + 1)
  }

  return { loading, failure, caps, projects, conversations, setConversations, reload }
}

function useProjectFiles(enabled, projectId, onFailure) {
  const [files, setFiles] = useState([])

  useEffect(() => {
    let live = true
    async function load() {
      if (!enabled || !projectId) return
      try {
        const loaded = unwrap(await api.get(`/projects/${projectId}/generated-files`))
        if (live) setFiles(loaded)
      } catch (error) {
        if (live) onFailure(apiErrorMessage(error, 'The files of this project could not be loaded. Choose the project again.'))
      }
    }
    void load()
    return () => { live = false }
  }, [enabled, projectId, onFailure])

  return files.filter(file => String(file.project_id) === projectId)
}

/** Everything the OpsMind page knows and can do. Turns and the unanswered
    question belong to their conversation, so an answer never lands in another. */
export function useOpsMind(linkedContext) {
  const { setConversations, ...opening } = useOpening()
  const [active, setActive] = useState(null)
  const [turnsByConversation, setTurnsByConversation] = useState({})
  const [context, setContext] = useState(linkedContext)
  const [question, setQuestion] = useState('')
  const [attempt, setAttempt] = useState(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const files = useProjectFiles(opening.caps?.enabled, context.projectId, setError)

  const turns = turnsByConversation[active?.id] ?? NO_TURNS
  const waiting = Boolean(attempt && !attempt.failure)
  const attemptIsHere = attempt?.conversation?.id === active?.id
    && !turns.some(turn => turn.client_message_id === attempt?.key)
  const { queue, enqueue, dequeue, forget, takeNext } = useQueue()
  const sending = useRef(false)

  function startOver() {
    setActive(null)
    setContext(NO_CONTEXT)
    setQuestion('')
    setError('')
    if (attempt?.failure) {
      forget(attempt.conversation?.id)
      setAttempt(null)
      sendNext()
    }
  }

  async function open(conversation) {
    setBusy(true)
    setError('')
    try {
      const history = await chatbotApi.messages(conversation.id)
      setTurnsByConversation(saved => ({ ...saved, [conversation.id]: history }))
      setContext(contextOf(conversation, history))
      setActive(conversation)
      // Checking for a late answer keeps what was typed in the meantime.
      if (conversation.id !== active?.id) setQuestion('')
    } catch (failure) {
      setError(apiErrorMessage(failure, 'The conversation could not be loaded. Try again in a moment.'))
    } finally {
      setBusy(false)
    }
  }

  async function remove(conversation) {
    const agreed = await confirmAction({ title: 'Delete this conversation?', text: `“${conversation.title}” and all its messages are deleted for good.`, action: 'Delete conversation', danger: true })
    if (!agreed) return
    setBusy(true)
    setError('')
    try {
      await chatbotApi.remove(conversation.id)
      setConversations(items => items.filter(item => item.id !== conversation.id))
      forget(conversation.id)
      if (active?.id === conversation.id) startOver()
    } catch (failure) {
      setError(apiErrorMessage(failure, 'The conversation could not be deleted. Try again in a moment.'))
    } finally {
      setBusy(false)
    }
  }

  async function begin(message) {
    setBusy(true)
    try {
      const conversation = await chatbotApi.create({ ...message.scope, title: conversationTitle(message.text) })
      setActive(conversation)
      setConversations(items => [conversation, ...items])
      return conversation
    } finally {
      setBusy(false)
    }
  }

  // A retry sends the same message with the same key, so the server never answers it twice.
  async function deliver(message) {
    let sent = { ...message, failure: '' }
    sending.current = true
    setError('')
    setAttempt(sent)
    try {
      sent = { ...sent, conversation: message.conversation ?? await begin(message) }
      setAttempt(sent)
      const { conversation } = sent
      const turn = await chatbotApi.send(conversation.id, {
        message: message.text, client_message_id: message.key, context: message.context,
      })
      setTurnsByConversation(saved => ({
        ...saved,
        [conversation.id]: [...(saved[conversation.id] ?? NO_TURNS).filter(item => item.id !== turn.id), turn],
      }))
      setConversations(items => [
        { ...conversation, updated_at: turn.created_at },
        ...items.filter(item => item.id !== conversation.id),
      ])
      setAttempt(null)
      sending.current = false
      sendNext()
    } catch (failure) {
      sending.current = false
      setAttempt({ ...sent, failure: apiErrorMessage(failure, 'No answer arrived. Check your connection, then try again.') })
    }
  }

  function sendNext() {
    const next = takeNext()
    if (next) void deliver(next)
  }

  async function ask(text) {
    const message = {
      conversation: active,
      scope: { project_id: Number(context.projectId) || null, file_id: Number(context.fileId) || null },
      text: text.trim(),
      key: crypto.randomUUID(),
      context: contextRequest(context),
    }
    if (!waiting && queue.length === 0) return deliver(message)
    try {
      enqueue({ ...message, conversation: active ?? await begin(message) })
      // The answer can have arrived by now, or the question before failed: then this one goes on.
      if (!sending.current) sendNext()
    } catch (failure) {
      setQuestion(text)
      setError(apiErrorMessage(failure, 'The question could not be queued. Check your connection, then try again.'))
    }
  }

  return {
    ...opening,
    active, turns, files, busy, error, waiting,
    dismissError: () => setError(''),
    context, setContext, question, setQuestion,
    pending: attempt && attemptIsHere ? attempt : null,
    waitingFor: waiting ? attempt.conversation?.id : undefined,
    queue: queue.filter(message => message.conversation.id === active?.id),
    queuedFor: new Set(queue.map(message => message.conversation.id)),
    dequeue,
    open, remove, startOver, ask,
    retry: () => deliver(attempt),
    refresh: () => open(active),
  }
}
