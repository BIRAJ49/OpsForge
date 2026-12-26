import { useEffect, useRef, useState } from 'react'
import { Button } from '../ui/Button'
import { api, apiErrorMessage, unwrap } from '../../services/api'
import LogTerminal from './LogTerminal'

const controlClass = 'h-10 w-full min-w-0 rounded-md border border-slate-700 bg-slate-900 px-3 text-sm text-slate-100'
const messages = {
  loading: 'Loading project pods…',
  disabled: 'Monitoring is disabled for this project.',
  not_connected: 'The project namespace is not connected or verified.',
  unavailable: 'Kubernetes pod logs are unavailable.',
  idle: 'Choose a pod and container, then load the log tail.',
  kubernetes: 'No log lines were returned for this selection.',
}

function useTargets(projectId) {
  const [result, setResult] = useState({ mode: 'loading', targets: [] })
  useEffect(() => {
    const controller = new AbortController()
    async function load() {
      try {
        const data = unwrap(await api.get(`/logs/projects/${projectId}/targets`, { signal: controller.signal }))
        if (!controller.signal.aborted) setResult(data)
      } catch {
        if (!controller.signal.aborted) setResult({ mode: 'unavailable', targets: [] })
      }
    }
    void load()
    return () => controller.abort()
  }, [projectId])
  return result
}

function useTail(projectId) {
  const request = useRef(null)
  const [result, setResult] = useState(null)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)
  useEffect(() => () => request.current?.abort(), [])

  function clear() {
    request.current?.abort()
    setResult(null)
    setError('')
    setLoading(false)
  }

  async function load(query) {
    clear()
    const controller = new AbortController()
    request.current = controller
    setLoading(true)
    try {
      const data = unwrap(await api.get(`/logs/projects/${projectId}/pod?${new URLSearchParams(query)}`, { signal: controller.signal }))
      if (!controller.signal.aborted) setResult(data)
    } catch (exception) {
      if (!controller.signal.aborted) {
        setResult({ mode: 'unavailable', rows: [] })
        setError(apiErrorMessage(exception, messages.unavailable))
      }
    } finally {
      if (!controller.signal.aborted) setLoading(false)
    }
  }
  return { result, error, loading, clear, load }
}

function TailControls({ targets, selection, update, loading, onLoad }) {
  const selectedPod = targets.find(item => item.pod === selection.pod) || targets[0]
  const containers = selectedPod?.containers || []
  const container = containers.includes(selection.container) ? selection.container : containers[0] || ''
  const pod = selectedPod?.pod || ''
  return <form className="space-y-3" onSubmit={event => {
    event.preventDefault()
    if (loading || !pod || !container) return
    void onLoad({ pod, container, previous: String(selection.previous), minutes: selection.minutes, limit: '200' })
  }}>
    <div className="grid gap-3 sm:grid-cols-3">
      <label className="space-y-1 text-sm">Pod
        <select aria-label="Pod" className={controlClass} value={pod} disabled={loading || !targets.length} onChange={event => update({ pod: event.target.value, container: '' })}>
          {targets.length ? targets.map(item => <option key={item.pod}>{item.pod}</option>) : <option value="">No pods available</option>}
        </select>
      </label>
      <label className="space-y-1 text-sm">Container
        <select aria-label="Container" className={controlClass} value={container} disabled={loading || !containers.length} onChange={event => update({ container: event.target.value })}>
          {containers.length ? containers.map(name => <option key={name}>{name}</option>) : <option value="">No containers</option>}
        </select>
      </label>
      <label className="space-y-1 text-sm">Time window
        <select aria-label="Time window" className={controlClass} value={selection.minutes} disabled={loading} onChange={event => update({ minutes: event.target.value })}>
          <option value="5">Last 5 minutes</option><option value="15">Last 15 minutes</option><option value="60">Last hour</option>
        </select>
      </label>
    </div>
    <div className="flex flex-wrap items-center gap-3">
      <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={selection.previous} disabled={loading} onChange={event => update({ previous: event.target.checked })} /> Previous container instance</label>
      <Button type="submit" disabled={!pod || !container} loading={loading}>Load log tail</Button>
    </div>
  </form>
}

function PodTail({ projectId, namespace, targets }) {
  const [selection, setSelection] = useState({ pod: '', container: '', previous: false, minutes: '15' })
  const [search, setSearch] = useState('')
  const tail = useTail(projectId)
  const mode = tail.loading ? 'loading' : tail.result?.mode || 'idle'
  const rows = (tail.result?.rows || []).filter(row => row.message.toLowerCase().includes(search.toLowerCase()))

  function update(values) {
    tail.clear()
    setSelection(current => ({ ...current, ...values }))
  }

  return <section className="space-y-3" aria-label="Project pod logs">
    <TailControls targets={targets} selection={selection} update={update} loading={tail.loading} onLoad={tail.load} />
    <label className="block max-w-md text-sm">Filter loaded lines
      <input aria-label="Filter loaded lines" className={controlClass} value={search} onChange={event => setSearch(event.target.value)} placeholder="Search log tail" />
    </label>
    {tail.result?.truncated && <p role="status" className="text-sm text-amber-200">The tail may be incomplete due to the time, line, or byte limit.</p>}
    {tail.error && <p role="alert" className="text-sm text-amber-200">{tail.error}</p>}
    <LogTerminal namespace={namespace} mode={mode} rows={rows} loading={tail.loading} emptyMessage={messages[mode] || messages.unavailable} />
  </section>
}

export default function ProjectPodLogs({ projectId, namespace }) {
  const result = useTargets(projectId)
  if (result.mode !== 'kubernetes') return <LogTerminal namespace={namespace} mode={result.mode} rows={[]} loading={result.mode === 'loading'} emptyMessage={messages[result.mode] || messages.unavailable} />
  if (!result.targets.length) return <LogTerminal namespace={namespace} mode="kubernetes" rows={[]} emptyMessage="No pods found in this project namespace." />
  return <div className="space-y-3">
    <p className="text-sm text-slate-400">Read the latest container logs directly from Kubernetes. This is a bounded tail, not stored Loki history.</p>
    {result.truncated && <p role="status" className="text-sm text-amber-200">Only the first 100 pods are listed.</p>}
    <PodTail projectId={projectId} namespace={namespace} targets={result.targets} />
  </div>
}
