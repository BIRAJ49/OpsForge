import { RefreshCw } from 'lucide-react'
import { Button } from './Button'

/** Holds the place of one line of text. Put it where the text will be; it takes over size and line height. */
export function SkeletonText({ width }) {
  return <span className="forge-skeleton" style={{ '--width': width }} aria-hidden="true" />
}

/** Bars where the rows will be. Pass the shape of the real rows as children to keep their exact height. */
export function PanelLoading({ label = 'Loading records…', rows = 3, children }) {
  return (
    <div className="forge-panel-loading">
      <output className="sr-only">{label}</output>
      <div aria-hidden="true">
        {children || Array.from({ length: rows }, (_, index) => (
          <div className="forge-skeleton-row" key={index}>
            <SkeletonText /><SkeletonText /><SkeletonText />
          </div>
        ))}
      </div>
    </div>
  )
}

export function PanelEmpty({ children }) {
  return <output className="forge-panel-empty">{children}</output>
}

export function PanelError({ children, onRetry }) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-3 rounded-md border border-amber-400/30 bg-amber-500/10 p-4 text-sm text-amber-100">
      <p role="alert">{children}</p>
      <Button size="sm" variant="secondary" icon={RefreshCw} onClick={onRetry}>Retry</Button>
    </div>
  )
}
