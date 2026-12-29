import { Boxes, FileText } from 'lucide-react'
import { Component, lazy, Suspense, useState } from 'react'
import { counted } from '../../utils/format'
import { statusLabel } from '../../utils/status'
import { POD_COLORS, podKey, podTone, workloadCounts } from '../../utils/workloadStatus'
import { Button } from './Button'
import { Card, CardContent, CardHeader } from './Card'
import { Breakdown } from './DashboardPanels'
import { PanelLoading, SkeletonText } from './PanelState'
import { StatusBadge } from './StatusBadge'
import { ViewSwitch } from './ViewSwitch'

const Scene = lazy(() => import('./WorkloadScene'))
const MAX_VISIBLE = 72
const views = [['grid', '2D'], ['3d', '3D']]

class SceneBoundary extends Component {
  state = { failed: false }
  static getDerivedStateFromError() { return { failed: true } }
  render() {
    return this.state.failed ? <p className="workload-empty">The 3D view could not be loaded. The pods below work without it.</p> : this.props.children
  }
}

function PodScene({ pods, selected, onSelect }) {
  return (
    <section className="workload-scene" aria-label="3D view of the pods">
      <SceneBoundary>
        <Suspense fallback={<output className="workload-empty">Loading the 3D view…</output>}><Scene pods={pods} selected={selected} onSelect={onSelect} /></Suspense>
      </SceneBoundary>
    </section>
  )
}

/** One row of tiles, which is what most projects need. */
function TilesLoading() {
  return (
    <PanelLoading label="Loading pods…">
      <div className="workload-grid">
        {['11rem', '9rem', '12rem'].map((width) => <div key={width} className="workload-tile"><span /><span><SkeletonText width={width} /></span><small><SkeletonText width="4rem" /></small></div>)}
      </div>
    </PanelLoading>
  )
}

function Inspector({ pod, name, onInspect }) {
  return (
    <div className="workload-inspector">
      <div>
        <strong>{pod.name}</strong>
        <p>{name}{pod.node && ` on ${pod.node}`}</p>
      </div>
      <StatusBadge status={pod.status} />
      <span>{counted(pod.restarts ?? 0, 'restart')}</span>
      {pod.ready && <span>{pod.ready} ready</span>}
      <Button variant="secondary" size="sm" icon={FileText} onClick={() => onInspect(pod)}>Open logs</Button>
    </div>
  )
}

/** All pods at a glance. `nameOf` turns a namespace into the name of its project. */
export function WorkloadMap({ pods, loading = false, nameOf = (namespace) => namespace, onInspect }) {
  const [namespace, setNamespace] = useState('')
  const [view, setView] = useState('grid')
  const [selection, setSelection] = useState('')
  const namespaces = Array.from(new Set(pods.map((pod) => pod.namespace))).sort((a, b) => nameOf(a).localeCompare(nameOf(b)))
  const filtered = namespaces.includes(namespace) ? pods.filter((pod) => pod.namespace === namespace) : pods
  const shown = filtered.slice(0, MAX_VISIBLE)
  const selected = shown.find((pod) => podKey(pod) === selection)
  const counts = workloadCounts(filtered)
  const selectPod = (pod) => setSelection(podKey(pod))

  return (
    <Card className="workload-map">
      <CardHeader
        title="Pods at a glance"
        description="Choose a pod to see where it runs and how often it restarted."
        action={<ViewSwitch label="View of the pods" views={views} value={view} onChange={setView} />}
      />
      <CardContent className="grid gap-4">
        {namespaces.length > 1 && (
          <select aria-label="Project" className="forge-field project-select" value={namespaces.includes(namespace) ? namespace : ''} onChange={(event) => setNamespace(event.target.value)}>
            <option value="">All projects</option>
            {namespaces.map((name) => <option key={name} value={name}>{nameOf(name)}</option>)}
          </select>
        )}
        <Breakdown
          label="Pods by status" loading={loading}
          items={[
            { label: 'Healthy', value: counts.healthy, tone: 'green' },
            { label: 'Waiting', value: counts.warning, tone: 'amber' },
            { label: 'Failed', value: counts.failed, tone: 'rose' },
            { label: 'Unknown', value: counts.unknown, tone: 'muted' },
          ]}
        />
        {loading && <TilesLoading />}
        {!loading && shown.length === 0 && <div className="workload-empty"><Boxes size={25} aria-hidden="true" /><p>No pods are running.</p></div>}
        {shown.length > 0 && (
          <>
            {view === '3d' && <PodScene pods={shown} selected={selection} onSelect={selectPod} />}
            <section className="workload-grid" aria-label="Choose a pod">
              {shown.map((pod) => {
                const key = podKey(pod)
                const active = key === selection
                return (
                  <button key={key} className="workload-tile" data-selected={active} aria-pressed={active} type="button" onClick={() => selectPod(pod)}>
                    <span style={{ backgroundColor: POD_COLORS[podTone(pod.status)] }} aria-hidden="true" /><span><span className="sr-only">{nameOf(pod.namespace)}, </span>{pod.name}</span><small>{statusLabel(pod.status)}</small>
                  </button>
                )
              })}
            </section>
            {filtered.length > MAX_VISIBLE && <p className="workload-limit">{MAX_VISIBLE} of {filtered.length} pods are shown here. The table below has all of them.</p>}
          </>
        )}
        {selected && <Inspector pod={selected} name={nameOf(selected.namespace)} onInspect={onInspect} />}
      </CardContent>
    </Card>
  )
}
