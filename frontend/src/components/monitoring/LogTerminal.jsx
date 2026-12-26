import { TerminalSquare } from 'lucide-react'

const sourceLabels = {
  loki: 'Loki connected',
  kubernetes: 'Kubernetes pod tail',
  disabled: 'Disabled',
  idle: 'Select a pod and load logs',
  unavailable: 'Unavailable',
  loading: 'Loading',
  not_connected: 'Not connected',
}

function LogLine({ log }) {
  const level = log.severity?.toLowerCase()
  return <li className="logs-terminal-line">
    <div className="logs-terminal-context">
      <time dateTime={log.timestamp}>{log.timestamp}</time>
      {level && <span className="logs-terminal-level" data-level={level}>[{level.toUpperCase()}]</span>}
      <span className="logs-terminal-service">
        {log.service}
        {log.pod && <span className="logs-terminal-pod">{log.pod}</span>}
      </span>
    </div>
    <pre className="logs-terminal-message">{log.message}</pre>
  </li>
}

function keyedLines(rows) {
  const occurrences = new Map()
  return rows.map(log => {
    const signature = JSON.stringify([log.timestamp, log.service, log.pod, log.container, log.message])
    const occurrence = (occurrences.get(signature) || 0) + 1
    occurrences.set(signature, occurrence)
    return { log, key: `${signature}:${occurrence}` }
  })
}

function LogOutput({ loading, rows, emptyMessage }) {
  if (loading) return <output className="logs-terminal-state">Loading logs…</output>
  if (!rows.length) return <output className="logs-terminal-state">{emptyMessage}</output>
  return <ul className="logs-terminal-lines">
    {keyedLines(rows).map(({ log, key }) => <LogLine key={key} log={log} />)}
  </ul>
}

export default function LogTerminal({ namespace, mode, rows, loading, emptyMessage }) {
  return <section className="logs-terminal" aria-label="Project log terminal">
    <div className="logs-terminal-header">
      <div className="logs-terminal-namespace">
        <TerminalSquare size={18} aria-hidden="true" />
        <span>{namespace || 'No isolated project'}</span>
      </div>
      <div className="logs-terminal-status">
        <span className="logs-terminal-source" data-mode={mode}>{sourceLabels[mode] || mode}</span>
        <span>{rows.length} {rows.length === 1 ? 'line' : 'lines'} loaded</span>
      </div>
    </div>
    <div className="logs-terminal-viewport" role="region" aria-label="Log output" aria-busy={loading}>
      <LogOutput loading={loading} rows={rows} emptyMessage={emptyMessage} />
    </div>
  </section>
}
