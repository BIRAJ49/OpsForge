import { CopyButton } from './CopyButton'

/** A command or a piece of a file, with a button to copy it. */
export function Snippet({ label, text, onProblem }) {
  return (
    <figure className="grid min-w-0 gap-2">
      <figcaption className="flex items-center justify-between gap-3 text-sm font-semibold text-slate-200">
        {label}
        <CopyButton size="sm" variant="ghost" text={text} onProblem={onProblem} />
      </figcaption>
      <pre tabIndex={0} className="custom-scrollbar max-h-60 overflow-auto rounded-md border border-slate-800 bg-slate-950 p-3 text-sm text-slate-200">{text}</pre>
    </figure>
  )
}
