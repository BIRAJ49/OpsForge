/** A setting that is on or off, with what it does underneath. */
export function Toggle({ name, label, hint, checked }) {
  return (
    <label className="flex items-start gap-3 rounded-lg border border-slate-800 bg-slate-950/60 p-4 text-sm text-slate-200">
      <input name={name} type="checkbox" defaultChecked={checked} className="mt-0.5 h-4 w-4 shrink-0 accent-cyan-400" />
      <span>{label}<span className="mt-1 block text-[.8125rem] text-slate-400">{hint}</span></span>
    </label>
  )
}
