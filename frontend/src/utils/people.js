import { api, unwrap } from '../services/api'

/** "Alex Morgan" becomes "AM". Without a name it is the first letter of the email address. */
export function initials({ name, email }) {
  const words = (name || email || 'O').trim().split(/\s+/)
  return words.slice(0, 2).map(([letter]) => letter).join('').toUpperCase()
}

export async function loadUsers() {
  return unwrap(await api.get('/admin/users'))
}

/**
 * Records that hold only ids of people, together with the people by id.
 * Without the list of people the records are still worth showing.
 */
export async function withPeople(request) {
  const [records, users] = await Promise.all([request, loadUsers().catch(() => [])])
  return { records, people: new Map(users.map((user) => [user.id, user])) }
}
