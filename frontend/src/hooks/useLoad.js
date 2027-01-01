import { useCallback, useEffect, useState } from 'react'
import { apiErrorMessage } from '../services/api'

const waiting = { data: undefined, problem: '', loading: true, answers: 0 }

/**
 * Load the data of a page when it opens, and once more on `retry`.
 *
 * `request` returns the data. It has to stay the same function between renders, so define it
 * outside the component or with useCallback. As long as it is null, loading waits for it.
 * `fallback` is the message for errors the server does not explain. `describe` turns an error
 * and the fallback into the message. `answers` counts the answers so far, good or bad.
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
        next = { data: await request(), problem: '', source: request }
      } catch (error) {
        next = { problem: describe(error, fallback) }
      }
      if (!current) return
      setState(({ data, source, answers }) => ({
        // What is known stays when it only could not be read again. The answer to another request is no use here.
        data: source === request ? data : undefined, source, ...next, loading: false, answers: answers + 1,
      }))
    }
    void load()
    return () => { current = false }
  }, [request, fallback, describe, attempt])

  /** Load once more, and keep what is there until the answer comes. It also stays if that fails, next to the `problem`. */
  const refresh = useCallback(() => setAttempt((count) => count + 1), [])

  /** Load again after a problem. What is known stays here as well. */
  function retry() {
    setState((now) => (now.problem && now.data ? { ...now, problem: '' } : { ...waiting, answers: now.answers }))
    refresh()
  }

  /** Change the loaded data in place, for example after saving. */
  function update(change) {
    setState((now) => ({ ...now, data: change(now.data) }))
  }

  const { data, problem, loading, answers } = state
  return { data, problem, loading, answers, answered: answers > 0, retry, refresh, update }
}
