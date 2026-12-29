import { Search } from 'lucide-react'

export function SearchField({ label, placeholder = label, value, onChange }) {
  return (
    <label className="search-field">
      <Search size={16} aria-hidden="true" />
      <input type="search" aria-label={label} placeholder={placeholder} value={value} onChange={(event) => onChange(event.target.value)} />
    </label>
  )
}
