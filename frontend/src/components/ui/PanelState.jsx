export function PanelLoading({ label = 'Loading records…', rows = 3 }) {
  return (
    <div className="forge-panel-loading" role="status">
      <span className="sr-only">{label}</span>
      <div aria-hidden="true">
        {Array.from({ length: rows }, (_, index) => (
          <div className="forge-skeleton-row" key={index}>
            <span className="forge-skeleton" /><span className="forge-skeleton" /><span className="forge-skeleton" />
          </div>
        ))}
      </div>
    </div>
  )
}

export function PanelEmpty({ children }) {
  return <p className="forge-panel-empty" role="status">{children}</p>
}
