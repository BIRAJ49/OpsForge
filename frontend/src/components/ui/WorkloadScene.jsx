import { Canvas, useThree } from '@react-three/fiber'
import { createElement, useEffect } from 'react'
import { POD_COLORS, podKey, podTone } from '../../utils/workloadStatus'

export function PodGrid({ pods, selected, onSelect }) {
  const size = useThree((state) => state.size)
  const get = useThree((state) => state.get)
  const columns = Math.max(1, Math.ceil(Math.sqrt(pods.length)))
  const rows = Math.ceil(pods.length / columns)
  useEffect(() => {
    const { camera, invalidate } = get()
    const scale = Math.max(columns, rows, 2)
    camera.zoom = Math.max(10, Math.min(size.width, size.height) / (scale * 1.35 + 1))
    camera.updateProjectionMatrix()
    invalidate()
  }, [get, size.width, size.height, columns, rows])
  // These elements are Three.js scene objects created by React Three Fiber's
  // custom renderer, not DOM elements. Their props configure the 3D objects.
  const light = createElement('ambientLight', { intensity: 1.55, key: 'ambient' })
  const directional = createElement('directionalLight', { position: [5, 9, 4], intensity: 2.2, key: 'directional' })
  const ground = createElement('mesh', { rotation: [-Math.PI / 2, 0, 0], position: [0, -0.08, 0], key: 'ground' },
    createElement('planeGeometry', { args: [columns + 0.5, rows + 0.5] }),
    createElement('meshStandardMaterial', { color: '#24252b', roughness: 0.9 }),
  )
  const workloadMeshes = pods.map((pod, index) => {
    const key = podKey(pod)
    const active = selected === key
    const position = [(index % columns) - (columns - 1) / 2, 0, Math.floor(index / columns) - (rows - 1) / 2]
    const box = createElement('mesh', {
      position: [0, active ? 0.58 : 0.38, 0],
      onClick: (event) => { event.stopPropagation(); onSelect(pod) },
    },
      createElement('boxGeometry', { args: [0.74, active ? 0.95 : 0.56, 0.74] }),
      createElement('meshStandardMaterial', { color: POD_COLORS[podTone(pod.status)], roughness: 0.54, metalness: 0.12 }),
    )
    const highlight = active && createElement('mesh', { position: [0, 0.015, 0] },
      createElement('boxGeometry', { args: [0.9, 0.045, 0.9] }),
      createElement('meshStandardMaterial', { color: '#b9e2f4' }),
    )
    return createElement('group', { key, position }, box, highlight)
  })
  return [light, directional, ground, ...workloadMeshes]
}

export default function WorkloadScene({ pods, selected, onSelect }) {
  return <Canvas orthographic frameloop="demand" dpr={[1, 1.5]} camera={{ position: [8, 11, 10], zoom: 35, near: 0.1, far: 100 }} gl={{ antialias: true, powerPreference: 'low-power' }} fallback={<p className="workload-empty">This browser cannot show the 3D view. The pods below work without it.</p>}><PodGrid pods={pods} selected={selected} onSelect={onSelect} /></Canvas>
}
