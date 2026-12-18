import { GitBranch } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { api, apiErrorMessage, unwrap } from '../services/api'
import { Button } from './ui/Button'
import { Modal } from './ui/Modal'

export function GitHubPushButton({ projectId, onMessage, authorize, children = 'Push to GitHub', ...buttonProps }) {
  const [linkOpen, setLinkOpen] = useState(false)
  const [linkMessage, setLinkMessage] = useState('')
  const [linkPending, setLinkPending] = useState(false)

  async function push(repoUrl) {
    if (!projectId) {
      onMessage('Save this project before pushing files to GitHub.', 'info')
      return
    }
    onMessage('')
    setLinkMessage('')
    try {
      const endpoint = `/projects/${projectId}/github/push-generated-files`
      const result = unwrap(await (repoUrl
        ? api.post(endpoint, { github_repo_url: repoUrl })
        : api.post(endpoint)))
      setLinkOpen(false)
      onMessage(
        <>Pushed {result.files_pushed} {result.files_pushed === 1 ? 'file' : 'files'} to <a className="underline" href={result.repo_url} target="_blank" rel="noreferrer">{result.repo_url.replace('https://github.com/', '')}</a> on <strong>{result.branch}</strong>.</>,
        'success',
      )
    } catch (error) {
      const code = error.response?.data?.error_code
      if (code === 'GITHUB_REPO_REQUIRED') {
        setLinkOpen(true)
        return
      }
      const message = code === 'GITHUB_CONNECTION_REQUIRED'
        ? <>Connect your GitHub account to continue. <Link to="/app/connect-github" className="underline">Connect GitHub</Link></>
        : apiErrorMessage(error, 'Could not push the generated files')
      if (repoUrl) setLinkMessage(message)
      else onMessage(message, code === 'GITHUB_CONNECTION_REQUIRED' ? 'info' : 'error')
    }
  }

  async function linkAndPush(event) {
    event.preventDefault()
    const repository = new FormData(event.currentTarget).get('github_repo_url').trim()
    if (!repository || linkPending) return
    setLinkPending(true)
    try {
      await push(repository)
    } finally {
      setLinkPending(false)
    }
  }

  return (
    <>
      <Button variant="secondary" icon={GitBranch} {...buttonProps} onClick={(event) => {
        if (!authorize || authorize(event)) return push()
      }}>{children}</Button>
      <Modal open={linkOpen} title="Link an existing GitHub repository" onClose={() => !linkPending && setLinkOpen(false)}>
        <form className="space-y-4" onSubmit={linkAndPush}>
          <label className="grid gap-2 text-sm font-medium">
            GitHub repository URL
            <input name="github_repo_url" type="url" maxLength={500} required placeholder="https://github.com/owner/repo" className="w-full rounded-md border border-slate-700 bg-slate-950 px-3 py-2" />
          </label>
          {linkMessage ? <p role="alert" className="text-sm text-rose-100">{linkMessage}</p> : null}
          <Button type="submit" className="file-action" loading={linkPending}>Link and push</Button>
        </form>
      </Modal>
    </>
  )
}
