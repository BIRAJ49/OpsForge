import { PanelEmpty, PanelLoading } from './PanelState'

const MANY_COLUMNS = 6

function cell(column, row) {
  return column.render ? column.render(row) : row[column.key]
}

/** Rows as a table, and as one card per row where the table would be too narrow. */
export function Table({ columns, data, emptyMessage = 'No records found', tableClassName = '', label, loading = false, loadingLabel = 'Loading records…' }) {
  const wide = columns.length >= MANY_COLUMNS || undefined
  const rows = loading ? [] : data.map((row, index) => [row.id ?? row.name ?? index, row])
  const placeholder = loading ? <PanelLoading label={loadingLabel} /> : <PanelEmpty>{emptyMessage}</PanelEmpty>

  return (
    <div className="forge-table" aria-busy={loading || undefined}>
      <div className="forge-table-cards divide-y divide-slate-800" data-wide={wide}>
        {rows.map(([key, row]) => (
          <article key={key} className="grid gap-2.5 p-4">
            {columns.map((column) => (
              <div key={column.key} className="grid grid-cols-[minmax(6.5rem,35%)_minmax(0,1fr)] items-baseline gap-3">
                <p className="text-[.8125rem] font-semibold text-slate-400">{column.header}</p>
                <div className="min-w-0 break-words text-sm text-slate-200">{cell(column, row)}</div>
              </div>
            ))}
          </article>
        ))}
        {!rows.length && placeholder}
      </div>

      <section className="forge-table-scroll custom-scrollbar" data-wide={wide} aria-label={label} tabIndex={label ? 0 : undefined}>
        <table className={`w-full text-left text-sm ${tableClassName}`}>
          <thead className="border-b border-slate-800">
            <tr>
              {columns.map((column) => (
                <th scope="col" key={column.key} className={`px-4 py-2.5 ${column.headerClassName || ''}`}>{column.header}</th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-800">
            {rows.map(([key, row]) => (
              <tr key={key}>
                {columns.map((column) => (
                  <td key={column.key} className={`px-4 py-3 align-baseline text-slate-300 ${column.className || ''}`}>{cell(column, row)}</td>
                ))}
              </tr>
            ))}
            {!rows.length && <tr><td colSpan={columns.length}>{placeholder}</td></tr>}
          </tbody>
        </table>
      </section>
    </div>
  )
}
