import { Card, CardHeader, CardContent } from './Card'

export function ChartCard({ title, description, action, children, className = '' }) {
  return (
    <Card className={`forge-chart-card ${className}`}>
      <CardHeader title={title} description={description} action={action} />
      <CardContent className="min-w-0">{children}</CardContent>
    </Card>
  )
}
