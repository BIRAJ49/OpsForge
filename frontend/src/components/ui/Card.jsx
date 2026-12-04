export function Card({ children, className = '', hover = false }) {
  return (
    <div className={`forge-card${hover ? ' forge-card-interactive' : ''} ${className}`}>
      {children}
    </div>
  )
}

export function CardHeader({ title, description, action, heading: Heading = 'h2' }) {
  return (
    <div className="forge-card-header">
      <div className="min-w-0">
        <Heading className={Heading === 'h1' ? 'page-title' : undefined}>{title}</Heading>
        {description ? <p>{description}</p> : null}
      </div>
      {action ? <div className="min-w-0">{action}</div> : null}
    </div>
  )
}

export function CardContent({ children, className = '' }) {
  return <div className={`forge-card-content ${className}`}>{children}</div>
}
