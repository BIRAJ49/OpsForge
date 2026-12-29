import { api } from '../services/api'

const items = ['opsforge_access_token', 'opsforge_refresh_token', 'opsforge_user']

/** Sent to the window when this browser gives up the login. */
export const SIGNED_OUT = 'opsforge:signed-out'

export function storedUser() {
  try {
    return JSON.parse(localStorage.getItem('opsforge_user'))
  } catch {
    return null
  }
}

export function clearSession() {
  for (const item of items) localStorage.removeItem(item)
  globalThis.dispatchEvent?.(new CustomEvent(SIGNED_OUT))
}

export function saveSession({ access_token: accessToken, refresh_token: refreshToken, user }) {
  localStorage.setItem('opsforge_access_token', accessToken)
  localStorage.setItem('opsforge_refresh_token', refreshToken)
  localStorage.setItem('opsforge_user', JSON.stringify(user))
}

/** Log out here at once. The server is told in the background; its tokens also expire on their own. */
export async function endSession() {
  const accessToken = localStorage.getItem('opsforge_access_token')
  const refreshToken = localStorage.getItem('opsforge_refresh_token')
  clearSession()
  if (!refreshToken) return
  try {
    await api.post('/auth/logout', { refresh_token: refreshToken }, { headers: { Authorization: `Bearer ${accessToken}` } })
  } catch {
    // Nothing to do for the person: this browser no longer holds the login.
  }
}

/** Where someone lands after logging in: the page they asked for, or else their dashboard. */
export function startPage(user, state) {
  return state?.from || (user.role === 'ADMIN' ? '/admin/dashboard' : '/dashboard')
}
