import { useState } from 'react'
import { Badge } from '../../components/ui/Badge'
import { Button } from '../../components/ui/Button'
import { confirmAction } from '../../components/ui/confirm'
import { Notice } from '../../components/ui/Notice'
import { PanelError } from '../../components/ui/PanelState'
import { Email } from '../../components/ui/Person'
import { Table } from '../../components/ui/Table'
import { Time } from '../../components/ui/Time'
import { useLoad } from '../../hooks/useLoad'
import { api, apiErrorMessage, unwrap } from '../../services/api'
import { loadUsers } from '../../utils/people'

function AccountAction({ account, own, onDisable, onEnable }) {
  if (own) return <span className="text-slate-400">You</span>
  const [action, run] = account.is_active ? ['Disable', onDisable] : ['Enable', onEnable]
  return <Button size="sm" variant="secondary" aria-label={`${action} ${account.name || account.email}`} onClick={() => run(account)}>{action}</Button>
}

function userColumns(ownId, actions) {
  return [
    { key: 'name', header: 'Name', render: (account) => <span className="font-semibold text-white">{account.name}</span> },
    { key: 'email', header: 'Email', render: (account) => <span className="wrap-anywhere"><Email>{account.email}</Email></span> },
    { key: 'role', header: 'Role', render: (account) => (account.role === 'ADMIN' ? 'Admin' : 'User') },
    { key: 'status', header: 'Status', render: (account) => <Badge tone={account.is_active ? 'green' : 'slate'}>{account.is_active ? 'Active' : 'Disabled'}</Badge> },
    { key: 'created_at', header: 'Joined', render: (account) => <Time value={account.created_at} exact missing="Unknown" /> },
    { key: 'action', header: <span className="sr-only">Actions</span>, headerClassName: 'text-right', className: 'text-right', render: (account) => <AccountAction account={account} own={account.id === ownId} {...actions} /> },
  ]
}

function summary(users) {
  if (!users) return 'Everybody who has an account on this server.'
  const active = users.filter((account) => account.is_active).length
  return `${users.length} registered, ${active} active.`
}

export default function UserManagement({ user }) {
  const { data: users, loading, problem, retry, update } = useLoad(loadUsers, 'The users could not be loaded. Check your connection, then try again.')
  const [notice, setNotice] = useState(null)

  async function change(account, action, done) {
    setNotice(null)
    try {
      const changed = unwrap(await api.patch(`/admin/users/${account.id}/${action}`))
      update((now) => now.map((item) => (item.id === changed.id ? changed : item)))
      setNotice({ tone: 'success', text: done })
    } catch (error) {
      setNotice({ tone: 'error', text: apiErrorMessage(error, `The account could not be ${action}d. Try again in a moment.`) })
    }
  }

  async function disable(account) {
    const agreed = await confirmAction({
      title: `Disable ${account.name || account.email}?`,
      text: `${account.email} is logged out at once and cannot log in again. The projects stay. You can enable the account again later.`,
      action: 'Disable account',
      danger: true,
    })
    if (agreed) await change(account, 'disable', `${account.email} is disabled.`)
  }

  const enable = (account) => change(account, 'enable', `${account.email} is enabled and can log in again.`)

  return (
    <div className="dashboard">
      <header className="page-intro mb-0">
        <div>
          <h1 className="page-title">Users</h1>
          <p className="page-description">{summary(users)}</p>
        </div>
      </header>
      {notice && <Notice tone={notice.tone} onClose={() => setNotice(null)}>{notice.text}</Notice>}
      {problem
        ? <PanelError onRetry={retry}>{problem}</PanelError>
        : <Table label="Users" tableClassName="even-rows" columns={userColumns(user.id, { onDisable: disable, onEnable: enable })} data={users} loading={loading} loadingLabel="Loading users…" />}
    </div>
  )
}
