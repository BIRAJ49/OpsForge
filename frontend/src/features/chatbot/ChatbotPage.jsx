import { useRef, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { MessagesSquare, Plus } from 'lucide-react'
import { Button } from '../../components/ui/Button'
import { Modal } from '../../components/ui/Modal'
import { Notice } from '../../components/ui/Notice'
import { PanelError } from '../../components/ui/PanelState'
import { MESSAGE_LIMIT, contextFromLink, contextHint, examplesFor, needsProject } from './chatbotContext'
import { Composer } from './Composer'
import { ConversationList } from './ConversationList'
import { Thread } from './Thread'
import { useOpsMind } from './useOpsMind'
import './chatbot.css'

function Closed({ failure, reload }) {
  return (
    <div className="opsmind-closed">
      <h1 className="page-title">OpsMind</h1>
      {failure
        ? <PanelError onRetry={reload}>{failure}</PanelError>
        : <p>OpsMind is switched off on this server. Everything else in OpsForge works as usual.</p>}
    </div>
  )
}

function Examples({ context, onPick }) {
  return (
    <ul className="opsmind-examples" aria-label="Example questions">
      {examplesFor(context).map(text => (
        <li key={text}><button type="button" onClick={() => onPick(text)}>{text}</button></li>
      ))}
    </ul>
  )
}

function composerHint(chat) {
  if (chat.loading) return ''
  if (chat.waiting && !chat.pending) return 'OpsMind is still answering your other question. Yours is sent after that.'
  if (!chat.caps.model_configured) return 'No model is connected, so OpsMind can only list what it finds.'
  return contextHint(chat.context, chat.caps.live_telemetry)
}

function placeholderFor(started, file) {
  if (file) return 'What do you want to know about this file?'
  return started ? 'Ask a follow-up question' : 'Ask about a project, a file or any DevOps topic'
}

/** Ready to type in from the start. Sending waits until the lists are loaded. */
function Chat({ chat }) {
  const field = useRef(null)
  const [listOpen, setListOpen] = useState(false)
  const started = chat.turns.length > 0 || Boolean(chat.pending)
  const text = chat.question.trim()
  const canSend = Boolean(text) && text.length <= MESSAGE_LIMIT && !chat.loading && !chat.busy && !needsProject(chat.context)

  function pick(example) {
    chat.setQuestion(example)
    field.current.focus()
  }

  function startOver() {
    chat.startOver()
    setListOpen(false)
    field.current.focus()
  }

  async function attach(chosen) {
    await chat.attach(chosen)
    field.current?.focus()
  }

  function removeFile() {
    chat.removeFile()
    field.current.focus()
  }

  async function open(conversation) {
    setListOpen(false)
    await chat.open(conversation)
  }

  const list = (
    <ConversationList loading={chat.loading} failed={Boolean(chat.failure)} conversations={chat.conversations} projects={chat.projects} busy={chat.busy}
      activeId={chat.active?.id} waitingFor={chat.waitingFor} queuedFor={chat.queuedFor}
      hasOlder={chat.hasOlder} onNew={startOver} onOpen={open} onDelete={chat.remove} onOlder={chat.showOlder} />
  )

  return (
    <div className="opsmind">
      <div className="opsmind-layout">
        <aside className="opsmind-history custom-scrollbar" aria-label="Conversations">{list}</aside>
        <Modal open={listOpen} drawer title="Conversations" onClose={() => setListOpen(false)}>
          <div className="opsmind-list">{list}</div>
        </Modal>
        <section className="opsmind-chat" aria-label="Chat" data-started={started || undefined}>
          <div className="opsmind-toolbar">
            <Button variant="secondary" size="sm" icon={MessagesSquare} onClick={() => setListOpen(true)}>Conversations</Button>
            {started && <Button variant="secondary" size="sm" icon={Plus} disabled={chat.busy} onClick={startOver}>New</Button>}
          </div>
          {chat.failure && <PanelError onRetry={chat.reload}>{chat.failure}</PanelError>}
          {chat.error && <Notice tone="error" onClose={chat.dismissError}>{chat.error}</Notice>}
          <h1 className={started ? 'sr-only' : 'page-title'}>{started ? chat.active?.title || 'New conversation' : 'What are you working on?'}</h1>
          {started && (
            <Thread key={chat.active?.id} turns={chat.turns} pending={chat.pending} disabled={chat.busy || chat.waiting}
              onOlder={chat.hasOlderTurns && chat.showOlderTurns} onAskAgain={chat.askAgain} onRefresh={chat.refresh} onRetry={chat.retry} />
          )}
          <Composer question={chat.question} onQuestion={chat.setQuestion} onSend={() => { void chat.send() }}
            attachment={chat.file} problem={chat.fileProblem} onAttach={attach} onDetach={removeFile}
            canSend={canSend} queues={chat.waiting} queue={chat.queue} onDequeue={chat.dequeue} hint={composerHint(chat)} fieldRef={field}
            placeholder={placeholderFor(started, chat.file)}
            context={chat.context} liveData={chat.caps?.live_telemetry} started={Boolean(chat.active)} projects={chat.projects} files={chat.files} disabled={chat.busy}
            onChange={change => chat.setContext(current => ({ ...current, ...change }))} />
          {!started && <Examples context={chat.context} onPick={pick} />}
        </section>
      </div>
    </div>
  )
}

export default function ChatbotPage() {
  const [params] = useSearchParams()
  const chat = useOpsMind(() => contextFromLink(params))
  // When only the lists cannot be loaded, questions still work.
  const closed = chat.caps ? !chat.caps.enabled : Boolean(chat.failure)
  return closed ? <Closed {...chat} /> : <Chat chat={chat} />
}
