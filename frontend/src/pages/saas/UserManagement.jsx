import { useEffect, useState } from 'react'
import { Button } from '../../components/ui/Button'
import { Badge } from '../../components/ui/Badge'
import { Table } from '../../components/ui/Table'
import { api, apiErrorMessage, unwrap } from '../../services/api'
import { absoluteTime } from '../../utils/format'

export default function UserManagement() {
  const [users, setUsers] = useState([])
  const [message, setMessage] = useState('')
  const [loading, setLoading] = useState(true)
  const active = users.filter((user) => user.is_active).length

  async function loadUsers() {
    setLoading(true)
    try {
      setUsers(unwrap(await api.get('/admin/users')) || [])
    } catch (error) {
      setMessage(apiErrorMessage(error, 'Users could not be loaded. Check that the API is running, then reload.'))
    } finally {
      setLoading(false)
    }
  }

  async function disableUser(userId) {
    try {
      await api.patch(`/admin/users/${userId}/disable`)
      await loadUsers()
    } catch (error) {
      setMessage(apiErrorMessage(error, 'The account could not be disabled. Try again.'))
    }
  }

  useEffect(() => {
    void Promise.resolve().then(loadUsers)
  }, [])

  return (
    <div className="grid gap-6">
      <header className="page-intro mb-0">
        <div>
          <h1 className="page-title">Users</h1>
          <p className="page-description">
            {users.length ? `${users.length} registered, ${active} active. ` : ''}Disabling an account signs the person out and blocks new logins.
          </p>
        </div>
      </header>
      {message ? <p role="status" className="rounded-md border border-amber-400/40 bg-amber-400/8 p-3 text-sm text-amber-200">{message}</p> : null}
      <Table
        label="Users"
        columns={[
          { key: 'name', header: 'Name', render: (user) => <span className="font-semibold text-white">{user.name}</span> },
          { key: 'email', header: 'Email' },
          { key: 'role', header: 'Role', render: (user) => (user.role === 'ADMIN' ? 'Admin' : 'User') },
          { key: 'status', header: 'Status', render: (user) => <Badge tone={user.is_active ? 'green' : 'rose'}>{user.is_active ? 'Active' : 'Disabled'}</Badge> },
          { key: 'created_at', header: 'Joined', render: (user) => <span className="tabular">{absoluteTime(user.created_at) || 'Unknown'}</span> },
          {
            key: 'action', header: <span className="sr-only">Actions</span>, headerClassName: 'text-right', className: 'text-right',
            render: (user) => (
              <Button size="sm" variant="danger" disabled={user.is_active === false} onClick={() => disableUser(user.id)} aria-label={`Disable ${user.name || user.email}`}>
                Disable
              </Button>
            ),
          },
        ]}
        data={users}
        loading={loading}
        loadingLabel="Loading users…"
        emptyMessage="No users yet. Accounts appear here once people sign up."
      />
    </div>
  )
}
