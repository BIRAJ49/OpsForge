/** Short facts side by side, each term above its value. `items` is a list of [term, value]. */
export function FactGrid({ items }) {
  return (
    <dl className="fact-grid">
      {items.map(([term, value]) => <div key={term}><dt>{term}</dt><dd>{value}</dd></div>)}
    </dl>
  )
}
