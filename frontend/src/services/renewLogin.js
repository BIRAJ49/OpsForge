const accessItem = 'opsforge_access_token'
const refreshItem = 'opsforge_refresh_token'

let lastTurn = Promise.resolve()

/** One after the other, over all tabs: a refresh token works only once. */
function inTurn(work) {
  if (navigator.locks) return navigator.locks.request('opsforge:renew-login', work)
  // Browsers offer locks only on secure addresses. Without them the requests of this tab still wait for each other.
  lastTurn = lastTurn.then(work, work)
  return lastTurn
}

/** Replaces the access token that the server refused. `ask` gets new tokens for a refresh token.
 * The answer says whether there is a login to go on with. */
export function renewLogin(refusedToken, ask) {
  return inTurn(async () => {
    const accessToken = localStorage.getItem(accessItem)
    // Another request or tab was faster, or the person has logged out.
    if (accessToken !== refusedToken) return Boolean(accessToken)
    const refreshToken = localStorage.getItem(refreshItem)
    if (!refreshToken) return false
    const renewed = await ask(refreshToken)
    // Whoever logged out while the answer was on its way stays logged out.
    if (localStorage.getItem(refreshItem) === refreshToken) {
      localStorage.setItem(accessItem, renewed.access_token)
      localStorage.setItem(refreshItem, renewed.refresh_token)
    }
    return Boolean(localStorage.getItem(accessItem))
  })
}
