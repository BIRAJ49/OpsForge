import { Canvas, useThree } from '@react-three/fiber'
import { useEffect } from 'react'
import { POD_COLORS, podKey, podTone } from '../../utils/workloadStatus'

function PodGrid({ pods, selected, onSelect }) {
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
  return (
    <>
      <ambientLight intensity={1.55} />
      <directionalLight position={[5, 9, 4]} intensity={2.2} />
      <mesh rotation={[-Math.PI / 2, 0, 0]} position={[0, -0.08, 0]}>
        <planeGeometry args={[columns + 0.5, rows + 0.5]} />
        <meshStandardMaterial color="#e3eaf0" roughness={0.9} />
      </mesh>
      {pods.map((pod, index) => {
        const key = podKey(pod)
        const active = selected === key
        return (
          <group key={key} position={[(index % columns) - (columns - 1) / 2, 0, Math.floor(index / columns) - (rows - 1) / 2]}>
            <mesh position={[0, active ? 0.58 : 0.38, 0]} onClick={(event) => { event.stopPropagation(); onSelect(pod) }}>
              <boxGeometry args={[0.74, active ? 0.95 : 0.56, 0.74]} />
              <meshStandardMaterial color={POD_COLORS[podTone(pod.status)]} roughness={0.54} metalness={0.12} />
            </mesh>
            {active && <mesh position={[0, 0.015, 0]}><boxGeometry args={[0.9, 0.045, 0.9]} /><meshStandardMaterial color="#123e65" /></mesh>}
          </group>
        )
      })}
    </>
  )
}

export default function WorkloadScene({ pods, selected, onSelect }) {
  return <Canvas orthographic frameloop="demand" dpr={[1, 1.5]} camera={{ position: [8, 11, 10], zoom: 35, near: 0.1, far: 100 }} gl={{ antialias: true, powerPreference: 'low-power' }} fallback={<p className="workload-empty">WebGL unavailable. Use the 2D inventory or pod table.</p>}><PodGrid pods={pods} selected={selected} onSelect={onSelect} /></Canvas>
}
