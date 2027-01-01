import { useEffect, useState } from 'react'
import { api, unwrap } from '../../services/api'
import { whenVisible } from '../../utils/whenVisible'

const askAgain = 30_000

/**
 * Asks for `path` now and every 30 seconds while the tab is visible. After a failure the last
 * answer stays, with the error beside it.
 */
export function usePolling(path, revision) {
  const [state, setState] = useState({ data: null, error: null })
  useEffect(() => {
    const controller = new AbortController()
    let cancel = () => {}

    async function load(quiet) {
      let change
      try {
        change = { data: unwrap(await api.get(path, { signal: controller.signal, quiet })), error: null }
      } catch (error) {
        change = { error }
      }
      if (controller.signal.aborted) return
      setState((now) => ({ ...now, ...change }))
      cancel = whenVisible(() => { void load(true) }, askAgain)
    }

    void load(false)
    return () => {
      controller.abort()
      cancel()
    }
  }, [path, revision])
  return [state, setState]
}

/** The same for answers with a `mode`: a failure is the mode "unavailable". */
export function usePollingSnapshot(path, revision) {
  const [{ data, error }, setState] = usePolling(path, revision)
  return [error ? { mode: 'unavailable' } : data, (next) => setState({ data: next, error: null })]
}
