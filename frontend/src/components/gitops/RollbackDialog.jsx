import { GitPullRequest } from 'lucide-react'
import { useCallback, useState } from 'react'
import { useLoad } from '../../hooks/useLoad'
import { api, apiErrorMessage, unwrap } from '../../services/api'
import { repositoryName } from '../../utils/format'
import { githubProblem } from '../githubProblem'
import { Button } from '../ui/Button'
import { Modal } from '../ui/Modal'
import { Notice } from '../ui/Notice'
import { PanelError, PanelLoading } from '../ui/PanelState'

const changeLabels = { added: 'Added again', removed: 'Removed', modified: 'Changed back' }

function describe(error, fallback) {
  return error.response?.data?.error_code === 'CONFLICT'
    ? 'This version cannot be restored from here. Its files are the same as now, or the branch was rewritten in the meantime. Compare the two commits on GitHub.'
    : apiErrorMessage(error, fallback)
}

function RollbackReview({ projectId, revision, onClose, onProposed }) {
  const [problem, setProblem] = useState(null)
  const request = useCallback(async () => unwrap(await api.get(`/projects/${projectId}/gitops/rollback-preview`, { params: { revision } })), [projectId, revision])
  const review = useCallback((error, fallback) => githubProblem(error, fallback, describe), [])
  const { data: preview, loading, problem: missing, retry } = useLoad(request, 'The files of this version could not be compared. Try again in a moment.', review)

  async function propose() {
    setProblem(null)
    try {
      onProposed(unwrap(await api.post(`/projects/${projectId}/gitops/rollback`, {
        revision: preview.revision, expected_head: preview.head, expected_path: preview.path,
        expected_repo: preview.repository, expected_branch: preview.branch, confirmed: true,
      })))
    } catch (error) {
      setProblem(githubProblem(error, 'The pull request could not be created. Try again in a moment.'))
    }
  }

  if (missing) return <PanelError onRetry={retry}>{missing}</PanelError>
  return (
    <div className="grid gap-4">
      <p className="text-sm text-slate-300">
        {preview
          ? `This puts the folder ${preview.path} of ${repositoryName(preview.repository)} back to how it was, on the branch ${preview.branch}. All other files stay as they are.`
          : 'Comparing this version with the current files…'}
      </p>
      {loading ? <PanelLoading label="Comparing the files…" /> : (
        <ul aria-label="Files that change" className="divide-y divide-slate-800 rounded-md border border-slate-800 text-sm">
          {preview.changes.map(({ path, change }) => (
            <li key={path} className="flex items-baseline justify-between gap-4 px-3 py-2">
              <code className="min-w-0 wrap-anywhere">{path}</code>
              <span className="shrink-0 text-slate-400">{changeLabels[change] || change}</span>
            </li>
          ))}
        </ul>
      )}
      <p className="text-sm text-slate-400">Before you merge, check that the older version still fits your database and that its images still exist.</p>
      {problem && <Notice tone="error">{problem}</Notice>}
      <div className="flex flex-wrap justify-end gap-2">
        <Button variant="secondary" onClick={onClose}>Cancel</Button>
        <Button icon={GitPullRequest} disabled={!preview} onClick={propose}>Create pull request</Button>
      </div>
    </div>
  )
}

/** Shows what going back to an earlier commit changes, and offers it as a pull request. */
export function RollbackDialog({ projectId, revision, onClose, onProposed }) {
  return (
    <Modal open={Boolean(revision)} title={`Roll back to ${revision?.slice(0, 12)}`} onClose={onClose}>
      <RollbackReview projectId={projectId} revision={revision} onClose={onClose} onProposed={onProposed} />
    </Modal>
  )
}
