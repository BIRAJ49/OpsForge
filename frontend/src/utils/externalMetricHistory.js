const BUCKET_SECONDS = 300

// A complete bucket axis preserves outages and missing observations as gaps.
export function trendSeries(points, windowEnd, minutes, keys) {
  if (!Number.isFinite(windowEnd)) return []
  const endBucket = Math.floor(windowEnd / BUCKET_SECONDS) * BUCKET_SECONDS
  const count = minutes * 60 / BUCKET_SECONDS
  const firstBucket = endBucket - (count - 1) * BUCKET_SECONDS
  const observations = new Map()
  for (const point of points) {
    if (!Number.isFinite(point.timestamp) || point.timestamp > windowEnd) continue
    const bucket = Math.floor(point.timestamp / BUCKET_SECONDS) * BUCKET_SECONDS
    if (bucket < firstBucket) continue
    const previous = observations.get(bucket)
    if (!previous || point.timestamp > previous.timestamp) observations.set(bucket, point)
  }
  return Array.from({ length: count }, (_, index) => {
    const bucket = firstBucket + index * BUCKET_SECONDS
    const point = observations.get(bucket)
    return {
      bucket,
      observedAt: point?.timestamp ?? null,
      ...Object.fromEntries(keys.map(key => [key, point?.[key] ?? null])),
    }
  })
}
