/** The items by key, as a list of [key, items]. Safari only has `Map.groupBy` since version 17.4. */
export function groupBy(items, keyOf) {
  const groups = new Map()
  for (const item of items) {
    const key = keyOf(item)
    const members = groups.get(key)
    if (members) members.push(item)
    else groups.set(key, [item])
  }
  return Array.from(groups)
}
