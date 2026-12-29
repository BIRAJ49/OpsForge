// Align independently sampled series by timestamp; missing measurements stay missing.
export function mergeMetricSeries(series) {
  const points = new Map()
  for (const [key, values] of Object.entries(series)) {
    for (const point of Array.isArray(values) ? values : []) {
      const time = new Date(point.timestamp).getTime()
      if (!Number.isFinite(time)) continue
      if (!points.has(time)) points.set(time, {})
      points.get(time)[key] = point.value ?? null
    }
  }
  return [...points].sort(([a], [b]) => a - b).map(([timestamp, values]) => ({
    time: new Date(timestamp).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }),
    ...values,
  }))
}

// Distinguish pending / unreachable requests from a successful but empty series.
export function chartState(source, hasData) {
  if (source === 'loading') return 'loading'
  if (source === 'unavailable') return 'unavailable'
  return hasData ? 'ready' : 'empty'
}

// The same for data that useLoad brings.
export function loadedChartState({ loading, problem }, hasData) {
  return chartState((loading && 'loading') || (problem && 'unavailable'), hasData)
}
