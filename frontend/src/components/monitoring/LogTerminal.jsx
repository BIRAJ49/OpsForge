import { TerminalSquare } from 'lucide-react'
import { absoluteTime, counted, lineTime } from '../../utils/format'
import { PanelLoading, SkeletonText } from '../ui/PanelState'
import './log-terminal.css'

function LogContext({ timestamp, severity, service, pod }) {
  const level = severity?.toLowerCase()
  return (
    <div className="log-line-context">
      <time dateTime={timestamp} title={absoluteTime(timestamp)}>{lineTime(timestamp)}</time>
      {level && <span className="log-line-level" data-level={level}>{level.toUpperCase()}</span>}
      {service && <span className="log-line-service">{service}{pod && <span>{pod}</span>}</span>}
    </div>
  )
}

function LogLine({ log }) {
  const { timestamp, message } = log
  return (
    <li className="log-line">
      {timestamp && <LogContext {...log} />}
      <pre className="log-line-message">{message}</pre>
    </li>
  )
}

/* The same line can appear more than once, so its place among its copies is part of the key. */
function keyedLines(rows) {
  const copies = new Map()
  return rows.map((log) => {
    const line = JSON.stringify([log.timestamp, log.service, log.pod, log.container, log.message])
    copies.set(line, (copies.get(line) || 0) + 1)
    return { log, key: `${line}:${copies.get(line)}` }
  })
}

function LoadingLines() {
  return (
    <PanelLoading label="Loading logs…">
      <div className="grid gap-3 py-2">
        {['58%', '42%', '66%', '50%', '37%'].map((width) => <SkeletonText key={width} width={width} />)}
      </div>
    </PanelLoading>
  )
}

/** Log lines. `title` says what they are from, `note` how they were chosen, `empty` why there are none. */
export default function LogTerminal({ title, note, rows, loading = false, empty }) {
  return (
    <section className="log-terminal" aria-label="Log lines">
      <div className="log-terminal-header">
        <p><TerminalSquare size={17} aria-hidden="true" /><strong>{title}</strong></p>
        {note && <p>{note}</p>}
        {rows.length > 0 && <output>{counted(rows.length, 'line')}</output>}
      </div>
      <section className="log-terminal-lines" aria-label="Log output" aria-busy={loading || undefined} tabIndex={0}>
        {loading && !rows.length && <LoadingLines />}
        {!loading && !rows.length && <output className="log-terminal-empty">{empty}</output>}
        {rows.length > 0 && <ul>{keyedLines(rows).map(({ log, key }) => <LogLine key={key} log={log} />)}</ul>}
      </section>
    </section>
  )
}
