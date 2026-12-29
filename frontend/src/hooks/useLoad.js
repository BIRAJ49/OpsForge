import { useCallback, useEffect, useState } from 'react'
import { apiErrorMessage } from '../services/api'

const waiting = { data: undefined, problem: '', loading: true, answered: false }

/**
 * Load the data of a page when it opens, and once more on `retry`.
 *
 * `request` returns the data. It has to stay the same function between renders, so define it
 * outside the component or with useCallback. As long as it is null, loading waits for it.
 * `fallback` is the message for errors the server does not explain. `describe` turns an error
 * and the fallback into the message. `answered` stays true after the first answer, good or bad.
 */
export function useLoad(request, fallback, describe = apiErrorMessage) {
  const [state, setState] = useState(waiting)
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    if (!request) return undefined
    let current = true
    async function load() {
      let next
      try {
        next = { data: await request(), problem: '' }
      } catch (error) {
        next = { data: undefined, problem: describe(error, fallback) }
      }
      if (current) setState({ ...next, loading: false, answered: true })
    }
    void load()
    return () => { current = false }
  }, [request, fallback, describe, attempt])

  /** Load once more, and keep what is there until the answer comes. */
  const refresh = useCallback(() => setAttempt((count) => count + 1), [])

  function retry() {
    setState((now) => ({ ...waiting, answered: now.answered }))
    refresh()
  }

  /** Change the loaded data in place, for example after saving. */
  function update(change) {
    setState((now) => ({ ...now, data: change(now.data) }))
  }

  return { ...state, retry, refresh, update }
}
