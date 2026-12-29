/** Switch between two or three views of the same page. `views` is a list of [value, label]. */
export function ViewSwitch({ label, views, value, onChange }) {
  return (
    <fieldset className="choice-group view-switch">
      <legend className="sr-only">{label}</legend>
      {views.map(([view, name]) => (
        <button key={view} type="button" aria-pressed={view === value} onClick={() => onChange(view)}>{name}</button>
      ))}
    </fieldset>
  )
}
