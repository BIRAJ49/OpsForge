import { GitBranch } from 'lucide-react'
import { useLocation } from 'react-router-dom'
import { ButtonLink } from './ui/Button'

/** Leads to the page where the branch is chosen, and from there back here. */
export function GitHubPushLink({ projectId, children = 'Push to GitHub', ...link }) {
  const { pathname, search } = useLocation()
  return <ButtonLink variant="secondary" icon={GitBranch} {...link} to={`/app/projects/${projectId}/github/push`} state={{ from: pathname + search }}>{children}</ButtonLink>
}
