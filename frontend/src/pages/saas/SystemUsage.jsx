import { useEffect, useState } from 'react'
import { Badge } from '../../components/ui/Badge'
import { Breakdown, DashboardMetric, StatStrip } from '../../components/ui/DashboardPanels'
import { Table } from '../../components/ui/Table'
import { api, apiErrorMessage, unwrap } from '../../services/api'
import { getGuestCount } from '../../utils/generator'

export default function SystemUsage() {
  const [usage, setUsage] = useState(null)
  const [message, setMessage] = useState('')

  useEffect(() => {
    async function loadUsage() {
      try {
        setUsage(unwrap(await api.get('/admin/system-usage')))
      } catch (error) {
        setMessage(apiErrorMessage(error, 'Platform usage could not be loaded, so guest generations below come from this browser only.'))
      }
    }
    void loadUsage()
  }, [])

  const guestGenerations = usage?.guest_generations ?? getGuestCount()
  const registeredGenerations = usage?.registered_generations ?? 0
  const totalDownloads = usage?.total_downloads ?? 0
  const rows = usage?.suspicious_usage ?? []

  return (
    <div className="grid gap-6">
      <header className="page-intro mb-0">
        <div>
          <h1 className="page-title">System usage</h1>
          <p className="page-description">How much the generator is used, and which projects are downloaded most.</p>
        </div>
      </header>
      {message ? <p role="status" className="rounded-md border border-amber-400/40 bg-amber-400/8 p-3 text-sm text-amber-200">{message}</p> : null}
      <StatStrip label="Usage totals">
        <DashboardMetric label="Guest generations" value={guestGenerations} detail="Without an account" />
        <DashboardMetric label="Registered generations" value={registeredGenerations} detail="By signed-in users" />
        <DashboardMetric label="Downloads" value={totalDownloads} detail="ZIP and PDF exports" />
      </StatStrip>
      <section className="dashboard-section" aria-labelledby="generation-mix-title">
        <div className="dashboard-section-head"><h2 id="generation-mix-title" className="page-section-title">Generation mix</h2></div>
        <div className="ruled-panel"><Breakdown label="Generation mix" items={[{ label: 'Guest', value: guestGenerations, tone: 'muted' }, { label: 'Registered', value: registeredGenerations }]} /></div>
      </section>
      <section aria-labelledby="usage-projects-title" className="grid gap-3">
        <div>
          <h2 id="usage-projects-title" className="page-section-title">Most downloaded projects</h2>
          <p className="mt-1 text-sm text-slate-400">More than five downloads of one project is flagged for a closer look.</p>
        </div>
        <Table
          label="Most downloaded projects"
          columns={[
            { key: 'project_name', header: 'Project', render: (row) => <span className="font-mono text-[0.8125rem] text-white">{row.project_name}</span> },
            { key: 'owner_id', header: 'Owner ID', render: (row) => <span className="tabular">{row.owner_id}</span> },
            {
              key: 'downloads', header: 'Downloads', headerClassName: 'text-right', className: 'text-right',
              render: (row) => row.downloads > 5
                ? <Badge tone="amber">{row.downloads}, high volume</Badge>
                : <span className="tabular">{row.downloads}</span>,
            },
          ]}
          data={rows}
          emptyMessage="No downloads recorded yet."
        />
      </section>
    </div>
  )
}
