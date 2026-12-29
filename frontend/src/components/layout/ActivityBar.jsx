import { useLayoutEffect, useState } from 'react'

/* Requests that follow each other this closely count as one wait. */
const samePause = 250

/** A thin line at the top of the window while data or a page loads. Short waits stay invisible. */
export function ActivityBar() {
  const [activity, setActivity] = useState({ pending: 0, run: 0, endedAt: 0 })
  const { pending, run } = activity

  // Listening from the first frame on, so the download of the first page counts too.
  useLayoutEffect(() => {
    function start() {
      const time = Date.now()
      setActivity((now) => {
        const continues = now.pending > 0 || time - now.endedAt < samePause
        return { ...now, pending: now.pending + 1, run: continues ? now.run : now.run + 1 }
      })
    }
    function end() {
      const endedAt = Date.now()
      setActivity((now) => ({ ...now, pending: Math.max(0, now.pending - 1), endedAt }))
    }
    window.addEventListener('opsforge:api-start', start)
    window.addEventListener('opsforge:api-end', end)
    return () => {
      window.removeEventListener('opsforge:api-start', start)
      window.removeEventListener('opsforge:api-end', end)
    }
  }, [])

  return (
    <div className="activity-bar" data-busy={pending > 0 || undefined}>
      <span key={run} aria-hidden="true" />
      {pending > 0 && <progress className="sr-only" aria-label="Loading data" />}
    </div>
  )
}
