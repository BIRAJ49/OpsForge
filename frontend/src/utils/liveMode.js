const reasons = new Set(['disabled', 'not_connected'])

/** Whether a project has no live data on purpose, and not because something failed. */
export function isNotLive(mode) {
  return reasons.has(mode)
}
