import { useId, useState } from 'react'
import { api, apiErrorMessage } from '../../services/api'
import { Button } from '../ui/Button'
import { Card, CardContent, CardHeader } from '../ui/Card'
import { confirmAction } from '../ui/confirm'
import { Field } from '../ui/Field'
import { Notice } from '../ui/Notice'

export function DeleteAccount({ email, onDeleted }) {
  const id = useId()
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState('')

  async function submit(event) {
    event.preventDefault()
    if (busy) return
    const password = new FormData(event.currentTarget).get('password')
    const agreed = await confirmAction({
      title: 'Delete your account?', text: 'Your projects, files, chats and connections are removed for good. This cannot be undone. Copies in the backups of this server go within 90 days.', action: 'Delete account', danger: true,
    })
    if (!agreed) return
    setBusy(true)
    setProblem('')
    try {
      await api.post('/users/me/delete', { password })
      onDeleted()
    } catch (failure) {
      setProblem(apiErrorMessage(failure, 'Your account could not be deleted. Try again in a moment.'))
      setBusy(false)
    }
  }

  return (
    <Card>
      <CardHeader title="Delete account" description="Removes your account and everything in it. Your GitHub repositories and apps you deployed yourself stay as they are." />
      <CardContent>
        <form className="grid gap-5" aria-label="Delete account" onSubmit={(event) => { void submit(event) }}>
          {problem && <Notice tone="error" onClose={() => setProblem('')}>{problem}</Notice>}
          <input hidden readOnly name="email" autoComplete="username" value={email} />
          <div className="max-w-sm">
            <Field id={`${id}-password`} label="Your password">
              <input id={`${id}-password`} name="password" type="password" className="forge-field" autoComplete="current-password" required maxLength={128} />
            </Field>
          </div>
          <Button type="submit" variant="danger" className="justify-self-start" loading={busy}>Delete account</Button>
        </form>
      </CardContent>
    </Card>
  )
}
