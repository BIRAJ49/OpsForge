import { GitBranch } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { api, apiErrorMessage, unwrap } from '../services/api'
import { Button } from './ui/Button'
import { Modal } from './ui/Modal'

const fieldClass = 'min-w-0 w-full rounded-md border border-slate-700 bg-slate-950 px-3 py-2'

export function GitHubPushButton({ projectId, onMessage, authorize, children = 'Push to GitHub', ...buttonProps }) {
  const [target, setTarget] = useState(null)
  const [branchMode, setBranchMode] = useState('project')
  const [message, setMessage] = useState('')
  const [pushing, setPushing] = useState(false)

  async function openPush(event) {
    if (authorize && !authorize(event)) return
    if (!projectId) {
      onMessage('Save this project before pushing files to GitHub.', 'info')
      return
    }
    onMessage('')
    try {
      const details = unwrap(await api.get(`/projects/${projectId}/github/push-target`))
      setBranchMode('project')
      setMessage('')
      setTarget(details)
    } catch (error) {
      onMessage(apiErrorMessage(error, 'Could not load the GitHub push options'), 'error')
    }
  }

  async function push(event) {
    event.preventDefault()
    if (pushing) return
    const form = new FormData(event.currentTarget)
    const repository = form.get('github_repo_url')?.trim()
    const branch = form.get('branch_name')?.trim()
    const base = form.get('base_branch')?.trim()
    if (branchMode !== 'project' && !branch) {
      setMessage('Enter a branch name.')
      return
    }
    const payload = {}
    if (repository) payload.github_repo_url = repository
    if (branchMode === 'existing') payload.branch_name = branch
    if (branchMode === 'new') {
      payload.new_branch_name = branch
      if (base) payload.branch_name = base
    }

    setMessage('')
    setPushing(true)
    try {
      const endpoint = `/projects/${projectId}/github/push-generated-files`
      const result = unwrap(await (Object.keys(payload).length
        ? api.post(endpoint, payload)
        : api.post(endpoint)))
      setTarget(null)
      onMessage(
        <>Pushed {result.files_pushed} {result.files_pushed === 1 ? 'file' : 'files'} to <a className="underline" href={result.repo_url} target="_blank" rel="noreferrer">{result.repo_url.replace('https://github.com/', '')}</a> on <strong>{result.branch}</strong>.</>,
        'success',
      )
    } catch (error) {
      setMessage(error.response?.data?.error_code === 'GITHUB_CONNECTION_REQUIRED'
        ? <>Connect your GitHub account to continue. <Link to="/app/connect-github" className="underline">Connect GitHub</Link></>
        : apiErrorMessage(error, 'Could not push the generated files'))
    } finally {
      setPushing(false)
    }
  }

  const projectBranch = target?.branch_name

  return (
    <>
      <Button variant="secondary" icon={GitBranch} {...buttonProps} onClick={openPush}>{children}</Button>
      <Modal open={Boolean(target)} title="Push to GitHub" description={target?.github_repo_url} onClose={() => !pushing && setTarget(null)}>
        <form onSubmit={push}>
          <fieldset disabled={pushing} className="min-w-0 space-y-4">
            {!target?.github_repo_url && (
              <label className="grid min-w-0 gap-2 text-sm font-medium">
                Existing GitHub repository URL
                <input name="github_repo_url" type="url" maxLength={500} required placeholder="https://github.com/owner/repo" className={fieldClass} />
              </label>
            )}
            <label className="grid min-w-0 gap-2 text-sm font-medium">
              Target branch
              <select name="branch_mode" className={fieldClass} value={branchMode} onChange={(event) => {
                setBranchMode(event.target.value)
                setMessage('')
              }}>
                <option value="project">{projectBranch ? `Project branch (${projectBranch})` : 'Repository default branch'}</option>
                <option value="existing">Use another existing branch</option>
                <option value="new">Create a new branch</option>
              </select>
            </label>
            {branchMode !== 'project' && (
              <label key={branchMode} className="grid min-w-0 gap-2 text-sm font-medium">
                {branchMode === 'new' ? 'New branch name' : 'Existing branch name'}
                <input name="branch_name" required maxLength={255} placeholder={branchMode === 'new' ? 'opsforge/generated-files' : 'develop'} className={fieldClass} />
              </label>
            )}
            {branchMode === 'new' && (
              <label className="grid min-w-0 gap-2 text-sm font-medium">
                Base branch (optional)
                <input name="base_branch" maxLength={255} placeholder={projectBranch || 'Repository default branch'} className={fieldClass} />
              </label>
            )}
            {message ? <p role="alert" className="text-sm text-slate-100">{message}</p> : null}
            <Button type="submit" className="file-action" loading={pushing}>{branchMode === 'new' ? 'Create branch and push' : 'Push files'}</Button>
          </fieldset>
        </form>
      </Modal>
    </>
  )
}
