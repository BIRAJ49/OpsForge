import { PanelEmpty, PanelLoading } from './PanelState'

export function Table({ columns, data, emptyMessage = 'No records found', tableClassName = '', label, loading = false, loadingLabel = 'Loading records…' }) {
  return (
    <div className="forge-table" aria-busy={loading || undefined}>
      <div className="forge-table-cards divide-y divide-slate-800" data-wide={columns.length >= 6 ? "true" : undefined}>
        {loading ? <PanelLoading label={loadingLabel} /> : data.length ? (
          data.map((row, rowIndex) => (
            <article key={row.id || row.name || rowIndex} className="grid gap-2.5 p-4">
              {columns.map((column) => (
                <div key={column.key} className="grid grid-cols-[minmax(6.5rem,35%)_minmax(0,1fr)] items-baseline gap-3">
                  <p className="text-xs font-semibold text-slate-400">{column.header}</p>
                  <div className="min-w-0 break-words text-sm text-slate-200">
                    {column.render ? column.render(row) : row[column.key]}
                  </div>
                </div>
              ))}
            </article>
          ))
        ) : (
          <PanelEmpty>{emptyMessage}</PanelEmpty>
        )}
      </div>

      <div className="forge-table-scroll custom-scrollbar" data-wide={columns.length >= 6 ? "true" : undefined} role={label ? 'region' : undefined} aria-label={label} tabIndex={label ? 0 : undefined}>
        <table className={`w-full text-left text-sm ${tableClassName}`}>
          <thead className="border-b border-slate-800">
            <tr>
              {columns.map((column) => (
                <th scope="col" key={column.key} className={`px-4 py-2.5 ${column.headerClassName || ''}`}>
                  {column.header}
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-800">
            {loading ? <tr><td colSpan={columns.length}><PanelLoading label={loadingLabel} /></td></tr> : data.length ? (
              data.map((row, rowIndex) => (
                <tr key={row.id || row.name || rowIndex}>
                  {columns.map((column) => (
                    <td key={column.key} className={`px-4 py-3 align-top text-slate-300 ${column.className || ''}`}>
                      {column.render ? column.render(row) : row[column.key]}
                    </td>
                  ))}
                </tr>
              ))
            ) : (
              <tr>
                <td colSpan={columns.length}>
                  <PanelEmpty>{emptyMessage}</PanelEmpty>
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </div>
  )
}
