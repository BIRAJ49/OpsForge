import { useEffect, useState } from 'react'
import { confirmAction } from '../../components/ui/confirm'
import { api, apiErrorMessage, unwrap } from '../../services/api'
import { PAGE, chatbotApi } from './chatbotApi'
import { readAttachment } from './attachment'
import { NO_CONTEXT, contextOf, contextRequest, conversationTitle } from './chatbotContext'
import { deliver, dequeue, dropFailed, enqueue, followQueue, forgetConversation, queueNow, restoreQueue } from './chatbotQueue'

const NO_TURNS = []

/** A new item can move an older one to the next page, which then comes twice. */
const without = (items, known) => items.filter(item => !known.some(({ id }) => id === item.id))

function useOpening() {
  const [round, setRound] = useState(0)
  const [loading, setLoading] = useState(true)
  const [failure, setFailure] = useState('')
  const [caps, setCaps] = useState(null)
  const [projects, setProjects] = useState([])
  const [conversations, setConversations] = useState([])
  const [hasOlder, setHasOlder] = useState(false)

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
        setHasOlder(saved.length === PAGE)
        void restoreQueue(saved)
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

  async function loadOlder() {
    const older = await chatbotApi.list(conversations.length)
    setConversations(items => [...items, ...without(older, items)])
    setHasOlder(older.length === PAGE)
  }

  return { loading, failure, caps, projects, conversations, setConversations, hasOlder, loadOlder, reload }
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

/** The file that goes with the next question. */
function useAttachment() {
  const [file, setFile] = useState(null)
  const [fileProblem, setFileProblem] = useState('')

  async function attach(chosen) {
    if (!chosen) return
    const { file: attached, problem = '' } = await readAttachment(chosen)
    // A file that cannot be used leaves the one before in place.
    if (attached) setFile(attached)
    setFileProblem(problem)
  }

  function keepFile(kept) {
    setFile(kept)
    setFileProblem('')
  }

  return { file, fileProblem, attach, keepFile }
}

/** Everything the OpsMind page knows and can do. Turns and the unanswered
    question belong to their conversation, so an answer never lands in another. */
export function useOpsMind(linkedContext) {
  const { setConversations, loadOlder, ...opening } = useOpening()
  const [active, setActive] = useState(null)
  const [turnsByConversation, setTurnsByConversation] = useState({})
  const [hasOlderTurns, setHasOlderTurns] = useState(false)
  const [context, setContext] = useState(linkedContext)
  const [question, setQuestion] = useState('')
  const { file, fileProblem, attach, keepFile } = useAttachment()
  const [{ attempt, queue, checking }, setSending] = useState(queueNow)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const files = useProjectFiles(opening.caps?.enabled, context.projectId, setError)

  const turns = turnsByConversation[active?.id] ?? NO_TURNS
  const waiting = Boolean(checking || (attempt && !attempt.failure))
  const attemptIsHere = attempt?.conversation?.id === active?.id
    && !turns.some(turn => turn.client_message_id === attempt?.key)

  useEffect(() => followQueue((sending, answer) => {
    setSending(sending)
    if (!answer) return
    const { conversation, turn } = answer
    setTurnsByConversation(saved => ({
      ...saved,
      [conversation.id]: [...(saved[conversation.id] ?? NO_TURNS).filter(item => item.id !== turn.id), turn],
    }))
    setConversations(items => [
      { ...conversation, updated_at: turn.created_at },
      ...items.filter(item => item.id !== conversation.id),
    ])
  }), [setConversations])

  function clearDraft() {
    setQuestion('')
    keepFile(null)
  }

  function startOver() {
    setActive(null)
    setHasOlderTurns(false)
    setContext(NO_CONTEXT)
    clearDraft()
    setError('')
    dropFailed()
  }

  async function open(conversation) {
    setBusy(true)
    setError('')
    try {
      const history = await chatbotApi.messages(conversation.id)
      setTurnsByConversation(saved => ({ ...saved, [conversation.id]: history }))
      setHasOlderTurns(history.length === PAGE)
      setContext(contextOf(conversation, history))
      setActive(conversation)
      // Checking for a late answer keeps what was typed in the meantime.
      if (conversation.id !== active?.id) clearDraft()
    } catch (failure) {
      setError(apiErrorMessage(failure, 'The conversation could not be loaded. Try again in a moment.'))
    } finally {
      setBusy(false)
    }
  }

  async function showOlder(load) {
    setBusy(true)
    setError('')
    try {
      await load()
    } catch (failure) {
      setError(apiErrorMessage(failure, 'The older ones could not be loaded. Try again in a moment.'))
    } finally {
      setBusy(false)
    }
  }

  async function loadOlderTurns() {
    const older = await chatbotApi.messages(active.id, turns.length)
    setTurnsByConversation(saved => ({ ...saved, [active.id]: [...without(older, saved[active.id]), ...saved[active.id]] }))
    setHasOlderTurns(older.length === PAGE)
  }

  async function remove(conversation) {
    const agreed = await confirmAction({ title: 'Delete this conversation?', text: `“${conversation.title}” and all its messages are deleted for good.`, action: 'Delete conversation', danger: true })
    if (!agreed) return
    setBusy(true)
    setError('')
    try {
      await chatbotApi.remove(conversation.id)
      setConversations(items => items.filter(item => item.id !== conversation.id))
      forgetConversation(conversation.id)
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

  function send() {
    clearDraft()
    return ask(question, file)
  }

  /** Without a file the server goes on with the one of the questions before. */
  async function ask(text, withFile = null) {
    const message = {
      conversation: active,
      scope: { project_id: Number(context.projectId) || null, file_id: Number(context.fileId) || null },
      text: text.trim(),
      key: crypto.randomUUID(),
      context: contextRequest(context),
      ...(withFile && { attachment: { name: withFile.name, content: withFile.content } }),
    }
    setError('')
    if (!waiting && queue.length === 0) return deliver(message, begin)
    try {
      enqueue({ ...message, conversation: active ?? await begin(message) })
    } catch (failure) {
      setQuestion(text)
      keepFile(withFile)
      setError(apiErrorMessage(failure, 'The question could not be queued. Check your connection, then try again.'))
    }
  }

  return {
    ...opening,
    active, turns, files, busy, error, waiting,
    dismissError: () => setError(''),
    context, setContext, question, setQuestion,
    file, fileProblem, attach, removeFile: () => keepFile(null),
    pending: attempt && attemptIsHere ? attempt : null,
    waitingFor: waiting ? checking ?? attempt.conversation?.id : undefined,
    queue: queue.filter(message => message.conversation.id === active?.id),
    queuedFor: new Set(queue.map(message => message.conversation.id)),
    dequeue,
    open, remove, startOver, send,
    showOlder: () => showOlder(loadOlder),
    hasOlderTurns,
    showOlderTurns: () => showOlder(loadOlderTurns),
    askAgain: text => ask(text),
    retry: () => {
      setError('')
      return deliver(attempt, begin)
    },
    refresh: () => open(active),
  }
}
