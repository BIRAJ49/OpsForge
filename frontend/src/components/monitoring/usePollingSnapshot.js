import { useEffect, useState } from 'react'
import { api, unwrap } from '../../services/api'

export function usePollingSnapshot(path, revision) {
  const [snapshot, setSnapshot] = useState(null)
  useEffect(() => {
    const controller = new AbortController()
    let running = false

    async function load() {
      if (running) return
      running = true
      try {
        const result = unwrap(await api.get(path, { signal: controller.signal }))
        if (!controller.signal.aborted) setSnapshot(result)
      } catch {
        if (!controller.signal.aborted) setSnapshot({ mode: 'unavailable' })
      } finally {
        running = false
      }
    }

    void load()
    const timer = window.setInterval(load, 30_000)
    return () => {
      controller.abort()
      window.clearInterval(timer)
    }
  }, [path, revision])
  return [snapshot, setSnapshot]
}
