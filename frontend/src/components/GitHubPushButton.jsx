import { GitBranch } from 'lucide-react'
import { useLocation, useNavigate } from 'react-router-dom'
import { Button } from './ui/Button'

export function GitHubPushButton({ projectId, onMessage, authorize, children = 'Push to GitHub', ...buttonProps }) {
  const navigate = useNavigate()
  const location = useLocation()

  function openReview(event) {
    if (authorize && !authorize(event)) return
    if (!projectId) {
      onMessage('Save this project before pushing files to GitHub.', 'info')
      return
    }
    void navigate(`/app/projects/${projectId}/github/push`, {
      state: { from: location.pathname + location.search },
    })
  }

  return <Button variant="secondary" icon={GitBranch} {...buttonProps} onClick={openReview}>{children}</Button>
}
