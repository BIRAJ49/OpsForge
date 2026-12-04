import { useEffect, useState } from 'react'
import { Button } from '../../components/ui/Button'
import { Card, CardContent, CardHeader } from '../../components/ui/Card'
import { Badge } from '../../components/ui/Badge'
import { Table } from '../../components/ui/Table'
import { api, apiErrorMessage, unwrap } from '../../services/api'

export default function UserManagement() {
  const [users, setUsers] = useState([])
  const [message, setMessage] = useState('')

  async function loadUsers() {
    try {
      setUsers(unwrap(await api.get('/admin/users')) || [])
    } catch (error) {
      setMessage(apiErrorMessage(error, 'Admin API unavailable.'))
    }
  }

  async function disableUser(userId) {
    try {
      await api.patch(`/admin/users/${userId}/disable`)
      await loadUsers()
    } catch (error) {
      setMessage(apiErrorMessage(error, 'Could not disable user.'))
    }
  }

  useEffect(() => {
    void Promise.resolve().then(loadUsers)
  }, [])

  return (
    <div className="mx-auto max-w-7xl space-y-6">
      <h1 className="page-title">User Management</h1>
      {message ? <div className="rounded-md border border-amber-400/30 bg-amber-400/10 p-3 text-sm text-amber-100">{message}</div> : null}
      <Card>
        <CardHeader title="Users" description="View platform users and disable accounts when needed." />
        <CardContent>
          <Table
            columns={[
              { key: 'name', header: 'Name', render: (user) => <span className="font-semibold text-white">{user.name}</span> },
              { key: 'email', header: 'Email' },
              { key: 'role', header: 'Role', render: (user) => <Badge tone={user.role === 'ADMIN' ? 'purple' : 'cyan'}>{user.role}</Badge> },
              { key: 'status', header: 'Status', render: (user) => <Badge tone={user.is_active ? 'green' : 'rose'}>{user.is_active ? 'Active' : 'Disabled'}</Badge> },
              { key: 'created_at', header: 'Created', render: (user) => user.created_at ? new Date(user.created_at).toLocaleDateString() : '-' },
              {
                key: 'action', header: 'Action', headerClassName: 'text-right', className: 'text-right',
                render: (user) => <Button size="sm" variant="danger" onClick={() => disableUser(user.id)} aria-label={`Disable ${user.name || user.email}`}>Disable</Button>,
              },
            ]}
            data={users}
            emptyMessage="No users loaded."
          />
        </CardContent>
      </Card>
    </div>
  )
}
