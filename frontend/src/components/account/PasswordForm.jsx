import { useId, useState } from 'react'
import { Link } from 'react-router-dom'
import { api, apiErrorMessage, unwrap } from '../../services/api'
import { saveSession } from '../../utils/session'
import { Button } from '../ui/Button'
import { Card, CardContent, CardHeader } from '../ui/Card'
import { Field } from '../ui/Field'
import { Notice } from '../ui/Notice'

const NEW_PASSWORD = { type: 'password', className: 'forge-field', autoComplete: 'new-password', required: true, minLength: 8, maxLength: 128 }

export function PasswordForm({ email }) {
  const id = useId()
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState(null)

  async function submit(event) {
    event.preventDefault()
    if (busy) return
    const form = event.currentTarget
    const { current, password, repeated } = Object.fromEntries(new FormData(form))
    if (password !== repeated) {
      setNotice({ tone: 'error', text: 'The two new passwords are not the same.' })
      return
    }
    setBusy(true)
    setNotice(null)
    try {
      // The old login ends with the old password. The answer has the new one for this browser.
      saveSession(unwrap(await api.post('/users/me/password', { current_password: current, new_password: password })))
      form.reset()
      setNotice({ tone: 'success', text: 'Password changed. Other devices have to log in again.' })
    } catch (failure) {
      setNotice({ tone: 'error', text: apiErrorMessage(failure, 'Your password could not be changed. Try again in a moment.') })
    }
    setBusy(false)
  }

  return (
    <Card>
      <CardHeader title="Password" />
      <CardContent>
        <form className="grid gap-5" aria-label="Password" onSubmit={(event) => { void submit(event) }}>
          {notice && <Notice tone={notice.tone} onClose={() => setNotice(null)}>{notice.text}</Notice>}
          <input hidden readOnly name="email" autoComplete="username" value={email} />
          <div className="grid items-start gap-5 md:grid-cols-2">
            <Field id={`${id}-current`} label="Current password" hint={<Link className="text-link" to="/forgot-password">Forgot your password?</Link>}>
              <input id={`${id}-current`} name="current" type="password" className="forge-field" autoComplete="current-password" required maxLength={128} />
            </Field>
            <Field id={`${id}-new`} label="New password" hint="At least 8 characters.">
              <input id={`${id}-new`} name="password" aria-describedby={`${id}-new-hint`} {...NEW_PASSWORD} />
            </Field>
            <div className="md:col-start-2">
              <Field id={`${id}-repeated`} label="Confirm new password">
                <input id={`${id}-repeated`} name="repeated" {...NEW_PASSWORD} />
              </Field>
            </div>
          </div>
          <Button type="submit" className="justify-self-start" loading={busy}>Change password</Button>
        </form>
      </CardContent>
    </Card>
  )
}
