import { createElement } from 'react'
import ReactThreeTestRenderer from '@react-three/test-renderer'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { PodGrid } from '../src/components/ui/WorkloadScene'
import { POD_COLORS } from '../src/utils/workloadStatus'

const pods = [
  { name: 'api', namespace: 'dev', status: 'Running' },
  { name: 'api', namespace: 'prod', status: 'CrashLoopBackOff' },
  { name: 'cache', namespace: 'prod', status: 'Pending' },
]

describe('3D workload inventory scene', () => {
  let renderer

  beforeEach(() => vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true))
  afterEach(async () => {
    await renderer?.unmount()
    renderer = undefined
    vi.unstubAllGlobals()
  })

  it('renders real Three.js meshes, matches status colors, selects by namespace and updates the highlight', async () => {
    const onSelect = vi.fn()
    renderer = await ReactThreeTestRenderer.create(createElement(PodGrid, { pods, selected: 'prod/api', onSelect }), {
      width: 640, height: 360, orthographic: true, frameloop: 'never',
    })
    const groups = renderer.scene.findAllByType('Group')
    expect(groups).toHaveLength(3)
    expect(groups.map(group => group.instance.position.toArray())).toEqual([[-0.5, 0, -0.5], [0.5, 0, -0.5], [-0.5, 0, 0.5]])
    expect(groups[0].children[0].instance.material.color.getHexString()).toBe(POD_COLORS.healthy.slice(1))
    expect(groups[1].children[0].instance.material.color.getHexString()).toBe(POD_COLORS.failed.slice(1))
    expect(groups[2].children[0].instance.material.color.getHexString()).toBe(POD_COLORS.warning.slice(1))
    expect(groups[1].children).toHaveLength(2)
    expect(groups[0].children).toHaveLength(1)
    await renderer.fireEvent(groups[0].children[0], 'click')
    expect(onSelect).toHaveBeenCalledWith(pods[0])

    await renderer.update(createElement(PodGrid, { pods, selected: 'dev/api', onSelect }))
    const updated = renderer.scene.findAllByType('Group')
    expect(updated[0].children).toHaveLength(2)
    expect(updated[1].children).toHaveLength(1)
    expect(updated[0].children[0].instance.geometry.parameters.height).toBe(0.95)
    expect(updated[1].children[0].instance.geometry.parameters.height).toBe(0.56)
  })
})
