import { useEffect, useState } from 'react'
import { api, unwrap } from '../../services/api'

/** Asks for `path` now and every 30 seconds. After a failure the last answer stays, with the error beside it. */
export function usePolling(path, revision) {
  const [state, setState] = useState({ data: null, error: null })
  useEffect(() => {
    const controller = new AbortController()
    let running = false

    async function load() {
      if (running) return
      running = true
      let change
      try {
        change = { data: unwrap(await api.get(path, { signal: controller.signal })), error: null }
      } catch (error) {
        change = { error }
      }
      running = false
      if (!controller.signal.aborted) setState((now) => ({ ...now, ...change }))
    }

    void load()
    const timer = window.setInterval(load, 30_000)
    return () => {
      controller.abort()
      window.clearInterval(timer)
    }
  }, [path, revision])
  return [state, setState]
}

/** The same for answers with a `mode`: a failure is the mode "unavailable". */
export function usePollingSnapshot(path, revision) {
  const [{ data, error }, setState] = usePolling(path, revision)
  return [error ? { mode: 'unavailable' } : data, (next) => setState({ data: next, error: null })]
}
