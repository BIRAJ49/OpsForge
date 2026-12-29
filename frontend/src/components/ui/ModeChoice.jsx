import { Check } from 'lucide-react'

/** Two ways to start a form, side by side. `modes` is a list of [value, title, text]. */
export function ModeChoice({ label, modes, value, onChange }) {
  return (
    <fieldset className="choice-group choice-outline mode-choice">
      <legend className="sr-only">{label}</legend>
      {modes.map(([mode, title, text]) => (
        <button key={mode} type="button" aria-pressed={mode === value} onClick={() => onChange(mode)}>
          <i aria-hidden="true">{mode === value && <Check size={11} strokeWidth={3} />}</i>
          <strong>{title}</strong>
          <span>{text}</span>
        </button>
      ))}
    </fieldset>
  )
}
