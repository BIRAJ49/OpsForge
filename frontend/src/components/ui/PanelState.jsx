import { RefreshCw } from 'lucide-react'
import { Button } from './Button'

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

export function PanelError({ children, onRetry }) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-3 rounded-md border border-amber-400/30 bg-amber-500/10 p-4 text-sm text-amber-100">
      <p role="alert">{children}</p>
      <Button size="sm" variant="secondary" icon={RefreshCw} onClick={onRetry}>Retry</Button>
    </div>
  )
}
