/**
 * Call `run` once after `delay` milliseconds. In a hidden tab this waits until the tab is shown
 * again, so a forgotten tab asks the server for nothing. Returns a function that cancels it.
 */
export function whenVisible(run, delay) {
  function look() {
    if (document.hidden) return
    document.removeEventListener('visibilitychange', look)
    run()
  }
  const timer = window.setTimeout(() => {
    document.addEventListener('visibilitychange', look)
    look()
  }, delay)
  return () => {
    window.clearTimeout(timer)
    document.removeEventListener('visibilitychange', look)
  }
}
