import { api } from '../services/api'

const userItem = 'opsforge_user'
const items = ['opsforge_access_token', 'opsforge_refresh_token', userItem]

/** Sent to the window when this browser gives up the login. */
export const SIGNED_OUT = 'opsforge:signed-out'

function readUser(text) {
  try {
    return JSON.parse(text)
  } catch {
    return null
  }
}

export const storedUser = () => readUser(localStorage.getItem(userItem))

const tellSignedOut = () => globalThis.dispatchEvent?.(new CustomEvent(SIGNED_OUT))

export function clearSession() {
  for (const item of items) localStorage.removeItem(item)
  tellSignedOut()
}

/** All tabs share one login. `follow` gets the account, or null, whenever another tab logs in or out or changes the profile. */
export function followOtherTabs(follow) {
  function read({ key, newValue }) {
    // Without a key everything was removed. New tokens alone change nothing for the person.
    if (key && key !== userItem) return
    const user = readUser(newValue)
    if (!user) tellSignedOut()
    follow(user)
  }
  window.addEventListener('storage', read)
  return () => window.removeEventListener('storage', read)
}

export function saveSession({ access_token: accessToken, refresh_token: refreshToken, user }) {
  localStorage.setItem('opsforge_access_token', accessToken)
  localStorage.setItem('opsforge_refresh_token', refreshToken)
  localStorage.setItem(userItem, JSON.stringify(user))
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
