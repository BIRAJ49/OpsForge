import { RefreshCw } from 'lucide-react'
import { useCallback, useEffect, useId, useRef, useState } from 'react'
import { useLoad } from '../../hooks/useLoad'
import { api, clusterErrorMessage, unwrap } from '../../services/api'
import { isNotLive } from '../../utils/liveMode'
import { Button } from '../ui/Button'
import { Field } from '../ui/Field'
import { Notice } from '../ui/Notice'
import { PanelError } from '../ui/PanelState'
import { SearchField } from '../ui/SearchField'
import LogTerminal from './LogTerminal'
import { NotLive } from './NotLive'

const unreadable = 'The pods cannot be read right now. Try again in a moment.'
const nothingYet = { rows: null, truncated: false, problem: '', loading: false }

/** The latest lines of one container. A new request stops the one before it. */
function useTail(projectId) {
  const request = useRef(null)
  const [tail, setTail] = useState(nothingYet)
  useEffect(() => () => request.current?.abort(), [])

  function clear() {
    request.current?.abort()
    setTail(nothingYet)
  }

  async function load(query) {
    request.current?.abort()
    const controller = new AbortController()
    request.current = controller
    setTail({ ...nothingYet, loading: true })
    let next
    try {
      const { mode, rows = [], truncated } = unwrap(await api.get(`/logs/projects/${projectId}/pod?${new URLSearchParams(query)}`, { signal: controller.signal }))
      next = mode === 'kubernetes' ? { rows, truncated } : { problem: unreadable }
    } catch (error) {
      next = { problem: clusterErrorMessage(error, unreadable) }
    }
    if (!controller.signal.aborted) setTail({ ...nothingYet, ...next })
  }

  return { ...tail, clear, load }
}

function Choice({ label, value, onChange, options }) {
  const id = useId()
  return (
    <Field id={id} label={label}>
      <select id={id} className="forge-field" value={value} onChange={(event) => onChange(event.target.value)}>
        {options.map(([option, name = option]) => <option key={option} value={option}>{name}</option>)}
      </select>
    </Field>
  )
}

const periods = [['5', 'Last 5 minutes'], ['15', 'Last 15 minutes'], ['60', 'Last hour']]

function PodTail({ project, pods, onRefresh }) {
  const [choice, setChoice] = useState({ pod: '', container: '', previous: false, minutes: '15' })
  const [search, setSearch] = useState('')
  const { rows, truncated, problem, loading, clear, load } = useTail(project.id)
  const { pod, containers } = pods.find((item) => item.pod === choice.pod) || pods[0]
  const container = containers.includes(choice.container) ? choice.container : containers[0]
  const shown = (rows || []).filter(({ message }) => message.toLowerCase().includes(search.toLowerCase()))

  function choose(values) {
    clear()
    setChoice((now) => ({ ...now, ...values }))
  }

  function submit(event) {
    event.preventDefault()
    if (!loading) void load({ pod, container, previous: String(choice.previous), minutes: choice.minutes, limit: '200' })
  }

  let empty = 'Choose a pod, then load its logs.'
  if (rows) empty = rows.length ? 'No line contains this text.' : 'This container wrote nothing in the chosen period.'

  return (
    <>
      <form className="grid gap-4" onSubmit={submit}>
        <div className="grid gap-3 md:grid-cols-[minmax(0,2fr)_minmax(0,1fr)_minmax(0,1fr)]">
          <Choice label="Pod" value={pod} options={pods.map((item) => [item.pod])} onChange={(value) => choose({ pod: value, container: '' })} />
          <Choice label="Container" value={container} options={containers.map((name) => [name])} onChange={(value) => choose({ container: value })} />
          <Choice label="Period" value={choice.minutes} options={periods} onChange={(value) => choose({ minutes: value })} />
        </div>
        <div className="flex flex-wrap items-center gap-x-5 gap-y-3">
          <Button type="submit" loading={loading}>Load logs</Button>
          <Button type="button" variant="secondary" icon={RefreshCw} onClick={onRefresh}>Refresh pods</Button>
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={choice.previous} onChange={(event) => choose({ previous: event.target.checked })} />From before the last restart
          </label>
        </div>
      </form>
      {rows?.length > 0 && <SearchField label="Search these lines" value={search} onChange={setSearch} />}
      {truncated && <Notice tone="warning">Only the latest lines are here. Choose a shorter period to be sure that none is missing.</Notice>}
      {problem ? <Notice tone="error">{problem}</Notice> : <LogTerminal title={pod} note={rows ? 'Up to 200 lines' : undefined} rows={shown} loading={loading} empty={empty} />}
    </>
  )
}

/** The logs of a running pod, read from Kubernetes at this moment. */
export default function ProjectPodLogs({ project }) {
  const request = useCallback(async () => unwrap(await api.get(`/logs/projects/${project.id}/targets`)), [project.id])
  const { data, loading, problem, retry, refresh } = useLoad(request, unreadable, clusterErrorMessage)
  const { mode, targets: pods = [], truncated } = data || {}

  const failed = problem || (mode === 'unavailable' ? unreadable : '')
  const error = failed && <PanelError onRetry={retry}>{failed}</PanelError>

  if (failed && !pods.length) return error
  if (isNotLive(mode)) return <NotLive mode={mode} project={project} what="logs" />
  return (
    <section className="grid gap-4" aria-label="Pod logs">
      {error}
      {truncated && <Notice tone="warning">Only the first 100 pods are listed.</Notice>}
      {pods.length > 0
        ? <PodTail project={project} pods={pods} onRefresh={refresh} />
        : <LogTerminal title={project.name} rows={[]} loading={loading} empty="No pod of this project is running." />}
    </section>
  )
}
