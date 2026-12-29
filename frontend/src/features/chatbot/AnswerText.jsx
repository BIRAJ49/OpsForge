import { Fragment, useState } from 'react'
import { Button } from '../../components/ui/Button'
import { answerBlocks, inlineParts } from './answerBlocks'

function Inline({ text }) {
  return inlineParts(text).map(part => {
    if (part.kind === 'code') return <code key={part.id}>{part.text}</code>
    if (part.kind === 'strong') return <strong key={part.id}>{part.text}</strong>
    return <Fragment key={part.id}>{part.text}</Fragment>
  })
}

function Code({ code }) {
  const [label, setLabel] = useState('Copy')

  async function copy() {
    try {
      await navigator.clipboard.writeText(code)
      setLabel('Copied')
    } catch {
      setLabel('Could not copy')
    }
  }

  return (
    <div className="opsmind-code">
      <pre className="custom-scrollbar" tabIndex={0}><code>{code}</code></pre>
      <Button variant="ghost" size="sm" onClick={() => { void copy() }}>{label}</Button>
    </div>
  )
}

function Block({ kind, start, lines, code }) {
  if (kind === 'code') return <Code code={code} />
  if (kind === 'text') return <p><Inline text={lines.map(line => line.text).join('\n')} /></p>
  if (kind === 'heading') return <p><strong>{lines.map(line => line.text).join(' ')}</strong></p>
  const items = lines.map(line => <li key={line.id}><Inline text={line.text} /></li>)
  return kind === 'steps' ? <ol start={start}>{items}</ol> : <ul>{items}</ul>
}

export function AnswerText({ text }) {
  return (
    <div className="opsmind-text">
      {answerBlocks(text).map(({ id, ...block }) => <Block key={id} {...block} />)}
    </div>
  )
}
