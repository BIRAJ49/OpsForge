export function Field({ id, label, hint, children }) {
  return (
    <div className="grid gap-1.5">
      <label className="forge-label" htmlFor={id}>{label}</label>
      {children}
      {hint && <p id={`${id}-hint`} className="text-xs text-slate-400">{hint}</p>}
    </div>
  )
}
