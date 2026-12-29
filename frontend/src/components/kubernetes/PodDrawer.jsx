import { RefreshCw } from 'lucide-react'
import { useCallback } from 'react'
import { useLoad } from '../../hooks/useLoad'
import { api, clusterErrorMessage, unwrap } from '../../services/api'
import LogTerminal from '../monitoring/LogTerminal'
import { Button } from '../ui/Button'
import { Modal } from '../ui/Modal'
import { PanelError } from '../ui/PanelState'
import { StatusBadge } from '../ui/StatusBadge'
import { Table } from '../ui/Table'
import { Time } from '../ui/Time'
import { ViewSwitch } from '../ui/ViewSwitch'

const views = [['logs', 'Logs'], ['events', 'Events']]

const eventColumns = [
  { key: 'type', header: 'Kind', render: (row) => <StatusBadge status={row.type || 'Normal'} /> },
  { key: 'reason', header: 'What', render: (row) => row.reason || 'Event' },
  { key: 'message', header: 'Details', render: (row) => row.message || '—' },
  { key: 'last_seen', header: 'Last seen', render: (row) => <Time value={row.last_seen} /> },
  { key: 'count', header: 'Times', render: (row) => row.count || 1 },
]

function PodRecords({ pod, view, onView }) {
  const request = useCallback(async () => {
    const data = unwrap(await api.get(`/kubernetes/pods/${encodeURIComponent(pod.name)}/${view}`))
    // The server finds the pod by its name alone, so another project could answer.
    if (data.namespace && data.namespace !== pod.namespace) throw new Error('The answer is about another pod')
    return { view, records: data[view] || [] }
  }, [pod, view])
  const { data, loading, problem, retry, refresh } = useLoad(request, `The ${view} of this pod cannot be read right now. Try again in a moment.`, clusterErrorMessage)
  const records = data?.view === view ? data.records : []
  const waiting = loading || (Boolean(data) && data.view !== view)

  return (
    <div className="grid gap-4">
      <div className="page-actions justify-between">
        <ViewSwitch label="What to show" views={views} value={view} onChange={onView} />
        <Button size="sm" variant="secondary" icon={RefreshCw} onClick={refresh}>Refresh</Button>
      </div>
      {problem && <PanelError onRetry={retry}>{problem}</PanelError>}
      {!problem && view === 'logs' && (
        <LogTerminal title={pod.name} note="Up to 200 lines, newest last" rows={records.map((message) => ({ message }))} loading={waiting} empty="This pod has not written anything yet." />
      )}
      {!problem && view === 'events' && (
        <Table label="Pod events" columns={eventColumns} data={records.map((event, index) => ({ ...event, id: `${event.reason}:${index}` }))} loading={waiting} emptyMessage="Kubernetes has no recent events for this pod." />
      )}
    </div>
  )
}

/** The logs and events of a pod, next to the list. */
export function PodDrawer({ pod, view, onView, onClose }) {
  return (
    <Modal open={Boolean(pod)} title={pod?.name} onClose={onClose} drawer>
      <PodRecords key={`${pod?.namespace}/${pod?.name}`} pod={pod} view={view} onView={onView} />
    </Modal>
  )
}
