import { useCallback, useEffect, useRef } from 'react'
import { useNavigate } from 'react-router-dom'

/** Like useNavigate, for after a wait: whoever has opened another page in the meantime stays there. */
export function useNavigateFromHere() {
  const navigate = useNavigate()
  const open = useRef(false)
  useEffect(() => {
    open.current = true
    return () => { open.current = false }
  }, [])
  return useCallback((...target) => open.current ? navigate(...target) : undefined, [navigate])
}
