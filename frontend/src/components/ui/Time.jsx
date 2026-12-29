import { absoluteTime, lineTime, relativeTime } from '../../utils/format'

/**
 * When something happened: "5 minutes ago", with the date on hover.
 * `exact` shows the date itself, `seconds` a short date with the seconds, for long lists.
 */
export function Time({ value, exact = false, seconds = false, missing = 'Not recorded' }) {
  const date = absoluteTime(value)
  if (!date) return missing
  const shown = exact ? date : relativeTime(value)
  return <time dateTime={new Date(value).toISOString()} title={date}>{seconds ? lineTime(value) : shown}</time>
}
