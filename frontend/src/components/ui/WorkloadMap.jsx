import { Component, lazy, Suspense, useState } from 'react'
import { Box, Boxes, Grid2X2, FileText } from 'lucide-react'
import { Card, CardContent, CardHeader } from './Card'
import { Badge } from './Badge'
import { Button } from './Button'
import { Breakdown, DataSource } from './DashboardPanels'
import { POD_COLORS, podKey, podTone, workloadCounts } from '../../utils/workloadStatus'

const Scene = lazy(() => import('./WorkloadScene'))
const MAX_VISIBLE = 72

class SceneBoundary extends Component {
  state = { failed: false }
  static getDerivedStateFromError() { return { failed: true } }
  render() {
    return this.state.failed ? <p className="workload-empty">The 3D view could not load. Switch to the 2D inventory.</p> : this.props.children
  }
}

export function WorkloadMap({ pods, source, onInspect }) {
  const [namespace, setNamespace] = useState('')
  const [view, setView] = useState('grid')
  const [selection, setSelection] = useState('')
  const namespaces = Array.from(new Set(pods.map((pod) => pod.namespace).filter(Boolean))).sort((a, b) => a.localeCompare(b))
  const filtered = namespace && namespaces.includes(namespace) ? pods.filter((pod) => pod.namespace === namespace) : pods
  const shown = filtered.slice(0, MAX_VISIBLE)
  const selected = shown.find((pod) => podKey(pod) === selection)
  const counts = workloadCounts(filtered)
  const selectedKey = selected ? podKey(selected) : ''
  const data = [
    { label: 'Healthy / complete', value: counts.healthy, tone: 'green' },
    { label: 'Pending / waiting', value: counts.warning, tone: 'amber' },
    { label: 'Failed', value: counts.failed, tone: 'rose' },
    { label: 'Unknown', value: counts.unknown, tone: 'muted' },
  ]
  const selectPod = (pod) => setSelection(podKey(pod))
  return (
    <Card className="workload-map">
      <CardHeader title="Workload inventory" description="Inspect the status of pods by namespace. The 3D layout is a status grid, not a network topology." action={<DataSource source={source} />} />
      <CardContent>
        <div className="workload-toolbar">
          <label><span>Namespace</span><select value={namespaces.includes(namespace) ? namespace : ''} onChange={(event) => { setNamespace(event.target.value); setSelection('') }}><option value="">All namespaces</option>{namespaces.map((name) => <option key={name} value={name}>{name}</option>)}</select></label>
          <fieldset className="workload-toggle" aria-label="Inventory view">
            <button type="button" aria-pressed={view === 'grid'} onClick={() => setView('grid')}><Grid2X2 size={16} aria-hidden="true" /> 2D</button>
            <button type="button" aria-pressed={view === '3d'} onClick={() => setView('3d')}><Box size={16} aria-hidden="true" /> 3D</button>
          </fieldset>
        </div>
        <Breakdown items={data} label="Pod status distribution" />
        {!shown.length ? <div className="workload-empty"><Boxes size={25} aria-hidden="true" /><p>{source === 'loading' ? 'Loading pod inventory…' : 'No pods in this namespace.'}</p></div> : (
          <>
            {view === '3d' ? <div className="workload-scene" aria-label="3D pod status visualization"><SceneBoundary><Suspense fallback={<div className="workload-empty">Loading 3D inventory…</div>}><Scene pods={shown} selected={selectedKey} onSelect={selectPod} /></Suspense></SceneBoundary></div> : null}
            <section className="workload-grid" aria-label="Select a pod">
              {shown.map((pod) => (
                <button key={podKey(pod)} className="workload-tile" data-selected={podKey(pod) === selectedKey} aria-pressed={podKey(pod) === selectedKey} aria-label={podKey(pod) + ', ' + pod.status} type="button" onClick={() => selectPod(pod)}>
                  <span style={{ backgroundColor: POD_COLORS[podTone(pod.status)] }} aria-hidden="true" /><span>{pod.name}</span><small>{pod.namespace} · {pod.status}</small>
                </button>
              ))}
            </section>
            {filtered.length > MAX_VISIBLE && <p className="workload-limit">Showing {MAX_VISIBLE} of {filtered.length} pods here. All pods remain available in the table.</p>}
          </>
        )}
        {selected && <div className="workload-inspector"><div><strong>{selected.name}</strong><p>{selected.namespace} · {selected.node || 'Node not reported'}</p></div><Badge tone={{ healthy: 'green', warning: 'amber', failed: 'rose', unknown: 'slate' }[podTone(selected.status)]}>{selected.status}</Badge><span>{selected.restarts ?? 0} restarts</span>{selected.ready && <span>{selected.ready} ready</span>}{source === 'live' && <Button variant="secondary" size="sm" icon={FileText} onClick={() => onInspect?.(selected)}>Inspect pod logs</Button>}</div>}
      </CardContent>
    </Card>
  )
}
