import { useEffect, useRef } from 'react'
import { ChevronRight, RotateCcw } from 'lucide-react'
import { Button } from '../../components/ui/Button'
import { absoluteTime } from '../../utils/format'
import { AnswerText } from './AnswerText'
import { FileName } from './FileName'
import { citedNames, missingIn, sourceName, sourcesIn, sourceState, sourcesSummary, suggestionsIn } from './evidence'

function BasedOn({ names }) {
  return names.length > 0 && <p className="opsmind-quiet">Based on {names.join(' and ')}</p>
}

function Fixes({ items, sources }) {
  if (items.length === 0) return null
  return (
    <section className="opsmind-fixes">
      <h2>Suggested fixes</h2>
      <p className="opsmind-quiet">Not tested or applied. Check them before you use them.</p>
      <ul>
        {items.map(item => (
          <li key={`${item.title} ${item.guidance}`}>
            <strong>{item.title}</strong>
            <AnswerText text={item.guidance} />
            <BasedOn names={citedNames(item.evidence_ids, sources)} />
          </li>
        ))}
      </ul>
    </section>
  )
}

function Source({ item }) {
  const details = [
    item.reason,
    item.record_ids?.length > 0 && `Records ${item.record_ids.join(', ')}`,
    item.window_start && item.window_end && `From ${absoluteTime(item.window_start)} to ${absoluteTime(item.window_end)}`,
  ].filter(Boolean)
  return (
    <li>
      <strong>{sourceName(item)}</strong>
      <span>{sourceState(item)}{item.observed_at && <>, <time dateTime={item.observed_at}>{absoluteTime(item.observed_at)}</time></>}</span>
      {details.map(detail => <span key={detail}>{detail}</span>)}
      {item.source_type === 'knowledge' && (
        <code>{item.id} {item.source_uri} revision {item.source_revision} index {item.index_version} {item.license_spdx}</code>
      )}
    </li>
  )
}

function Sources({ items, missing }) {
  return (
    <div className="opsmind-sources">
      {missing.length > 0 && <p>Could not look at: {missing.join('; ')}</p>}
      {items.length > 0 && (
        <details>
          <summary><ChevronRight size={14} aria-hidden="true" />{sourcesSummary(items)}</summary>
          <ul>{items.map(item => <Source key={item.id} item={item} />)}</ul>
        </details>
      )}
    </div>
  )
}

function Outcome({ children, action, disabled, onAction }) {
  return (
    <div className="opsmind-outcome">
      <p>{children}</p>
      <Button variant="secondary" size="sm" icon={RotateCcw} disabled={disabled} onClick={() => { void onAction() }}>{action}</Button>
    </div>
  )
}

function Question({ file, children }) {
  return (
    <div className="opsmind-question">
      <p><span className="sr-only">You asked: </span>{children}</p>
      {file && <FileName name={file.name} />}
    </div>
  )
}

function Answer({ turn, disabled, onAskAgain, onRefresh }) {
  const { status, response, question } = turn
  if (status === 'running') {
    return <Outcome action="Check for the answer" disabled={disabled} onAction={onRefresh}>OpsMind is still working on this question.</Outcome>
  }
  const askAgain = { action: 'Ask again', disabled, onAction: () => onAskAgain(question) }
  if (!response) return <Outcome {...askAgain}>This question was interrupted before an answer was ready.</Outcome>
  const sources = sourcesIn(response)
  return (
    <>
      {status === 'degraded' && <Outcome {...askAgain}>OpsMind could not answer this question.</Outcome>}
      <AnswerText text={response.answer} />
      <Fixes items={suggestionsIn(response)} sources={sources} />
      <Sources items={sources} missing={missingIn(response)} />
    </>
  )
}

function Pending({ attempt, disabled, onRetry }) {
  if (attempt.failure) return <Outcome action="Try again" disabled={disabled} onAction={onRetry}>{attempt.failure}</Outcome>
  return (
    <p className="opsmind-waiting">
      <span className="opsmind-dots" aria-hidden="true"><i /><i /><i /></span>OpsMind is writing an answer. This can take up to a minute.
    </p>
  )
}

export function Thread({ turns, pending, disabled, onOlder, onAskAgain, onRefresh, onRetry }) {
  const log = useRef(null)
  const newest = turns.at(-1)

  // Show the newest question at the top, so its answer is read from the start.
  useEffect(() => {
    log.current.lastElementChild?.scrollIntoView({ block: 'start' })
  }, [newest, pending])

  return (
    <div className="opsmind-thread" role="log" aria-label="Conversation" ref={log}>
      {onOlder && <Button variant="secondary" size="sm" className="justify-self-center" disabled={disabled} onClick={() => { void onOlder() }}>Show older messages</Button>}
      {turns.map(turn => (
        <article key={turn.id} data-status={turn.status}>
          <Question file={turn.attachment}>{turn.question}</Question>
          <Answer turn={turn} disabled={disabled} onAskAgain={onAskAgain} onRefresh={onRefresh} />
        </article>
      ))}
      {pending && (
        <article>
          <Question file={pending.attachment}>{pending.text}</Question>
          <Pending attempt={pending} disabled={disabled} onRetry={onRetry} />
        </article>
      )}
    </div>
  )
}
