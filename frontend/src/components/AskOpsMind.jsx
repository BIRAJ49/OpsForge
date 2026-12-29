import { Bot } from 'lucide-react'
import { Button, ButtonLink } from './ui/Button'

/**
 * Opens OpsMind with what a page shows: a project, and with `source`, `record` or `file` a part of it.
 * While `loading` it keeps its place. Without a project there is nothing to ask about.
 */
export function AskOpsMind({ projectId, loading = false, variant = 'secondary', size, ...about }) {
  if (!projectId) return loading ? <Button variant={variant} size={size} icon={Bot} disabled>Ask OpsMind</Button> : null
  const link = new URLSearchParams({ project: projectId, ...about })
  return <ButtonLink to={`/app/opsmind?${link}`} variant={variant} size={size} icon={Bot}>Ask OpsMind</ButtonLink>
}
