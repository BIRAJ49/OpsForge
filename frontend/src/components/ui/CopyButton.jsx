import { Check, Copy } from 'lucide-react'
import { useState } from 'react'
import { Button } from './Button'

const DONE_FOR_MS = 1800

/** Copies `text` and says so for a moment. `onProblem` hears it when the browser refuses. */
export function CopyButton({ text, children = 'Copy', done = 'Copied', onProblem, ...button }) {
  const [copied, setCopied] = useState(false)

  async function copy() {
    try {
      await navigator.clipboard.writeText(text)
      setCopied(true)
      window.setTimeout(() => setCopied(false), DONE_FOR_MS)
    } catch {
      onProblem('Your browser did not allow copying. Select the text and copy it by hand.')
    }
  }

  return (
    <Button {...button} icon={copied ? Check : Copy} onClick={() => { void copy() }}>
      <span aria-live="polite">{copied ? done : children}</span>
    </Button>
  )
}
