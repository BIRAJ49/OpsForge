import { Plus, Trash2 } from 'lucide-react'
import { Button } from '../../components/ui/Button'
import { PanelLoading, SkeletonText } from '../../components/ui/PanelState'
import { groupByDay } from './chatbotContext'

function Conversation({ conversation, project, current, waiting, queued, busy, onOpen, onDelete }) {
  const state = (waiting && 'Writing an answer') || (queued && 'Question queued') || project
  return (
    <li className="opsmind-conversation">
      <button type="button" disabled={busy} aria-current={current || undefined} onClick={onOpen}>
        <span title={conversation.title}>{conversation.title}</span>
        <small>{state}</small>
      </button>
      <button type="button" className="opsmind-delete" disabled={busy || waiting}
        aria-label={`Delete ${conversation.title}`} onClick={onDelete}>
        <Trash2 size={16} aria-hidden="true" />
      </button>
    </li>
  )
}

function ConversationsLoading() {
  return (
    <PanelLoading label="Loading conversations…">
      <ul>
        {['11rem', '8rem', '10rem'].map(width => (
          <li key={width} className="opsmind-conversation-loading"><SkeletonText width={width} /><small><SkeletonText width="4rem" /></small></li>
        ))}
      </ul>
    </PanelLoading>
  )
}

export function ConversationList({ loading, failed, conversations, projects, activeId, waitingFor, queuedFor, busy, hasOlder, onNew, onOpen, onDelete, onOlder }) {
  const projectName = id => (id ? projects.find(project => project.id === id)?.name || 'Project' : 'No project')

  return (
    <>
      <Button variant="secondary" size="sm" icon={Plus} disabled={busy} onClick={onNew}>New conversation</Button>
      {loading && <ConversationsLoading />}
      {!loading && !failed && conversations.length === 0 && <p className="opsmind-quiet">No conversations yet.</p>}
      {groupByDay(conversations).map(([day, items]) => (
        <section key={day}>
          <h2>{day}</h2>
          <ul>
            {items.map(conversation => (
              <Conversation key={conversation.id} conversation={conversation} busy={busy}
                project={projectName(conversation.project_id)}
                current={conversation.id === activeId}
                waiting={conversation.id === waitingFor}
                queued={queuedFor.has(conversation.id)}
                onOpen={() => { void onOpen(conversation) }}
                onDelete={() => { void onDelete(conversation) }} />
            ))}
          </ul>
        </section>
      ))}
      {hasOlder && <Button variant="secondary" size="sm" disabled={busy} onClick={() => { void onOlder() }}>Show older conversations</Button>}
      {conversations.length > 0 && <p className="opsmind-quiet">A conversation is deleted 90 days after its last question.</p>}
    </>
  )
}
