import { statusLabel, statusTone } from '../../utils/status'
import { Badge } from './Badge'

export function StatusBadge({ status }) {
  return <Badge tone={statusTone(status) || 'slate'} className="forge-status-badge">{statusLabel(status)}</Badge>
}
