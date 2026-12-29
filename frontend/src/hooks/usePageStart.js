import { useLayoutEffect, useRef } from 'react'
import { useLocation, useNavigationType } from 'react-router-dom'

const MOVES = ['wheel', 'touchstart', 'pointerdown', 'keydown']
const GIVE_UP_AFTER = 10_000

/* Goes to a place on the page. Its list may still be loading, so the page is followed while it
   grows, until the place is there or the person moves on their own. */
function goTo(top) {
  const go = () => window.scrollTo({ top, left: 0, behavior: 'instant' })
  const arrived = () => window.scrollY >= top - 1
  go()
  if (arrived()) return undefined

  const growth = new ResizeObserver(() => {
    go()
    if (arrived()) stop()
  })
  const limit = setTimeout(stop, GIVE_UP_AFTER)
  function stop() {
    growth.disconnect()
    clearTimeout(limit)
    for (const move of MOVES) window.removeEventListener(move, stop)
  }
  for (const move of MOVES) window.addEventListener(move, stop, { passive: true })
  growth.observe(document.body)
  return stop
}

/* Notes in the history of the browser how far down its page was read. */
function keepPlace(key) {
  let timer
  function note() {
    const entry = window.history.state
    // While the next page is on its way, the address already belongs to that one.
    if ((entry?.key ?? 'default') === key) window.history.replaceState({ ...entry, top: Math.round(window.scrollY) }, '')
  }
  function wait() {
    clearTimeout(timer)
    timer = setTimeout(note, 100)
  }
  wait()
  window.addEventListener('scroll', wait, { passive: true })
  return () => {
    clearTimeout(timer)
    window.removeEventListener('scroll', wait)
  }
}

/** Opens a new page at the top, and an earlier one (Back, Forward, a reload) where the person had stopped. */
export function usePageStart() {
  const { key, pathname, hash } = useLocation()
  const navigation = useNavigationType()
  const shown = useRef({ key, pathname })

  useLayoutEffect(() => {
    window.history.scrollRestoration = 'manual'
  }, [])

  useLayoutEffect(() => {
    const before = shown.current
    shown.current = { key, pathname }
    // Another search text or choice only replaces the address. The page stays where it is.
    if (hash || (navigation === 'REPLACE' && before.pathname === pathname)) return undefined

    const stop = goTo(navigation === 'POP' ? window.history.state?.top ?? 0 : 0)
    // The link that led here may be gone. Then the keyboard goes on from the start of the new page.
    if (before.key !== key && document.activeElement === document.body) {
      document.getElementById('main-content')?.focus({ preventScroll: true })
    }
    return stop
  }, [key, pathname, hash, navigation])

  useLayoutEffect(() => keepPlace(key), [key])
}
