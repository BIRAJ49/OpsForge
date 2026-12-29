import { ChevronRight, Plus, UploadCloud } from 'lucide-react'
import { Link } from 'react-router-dom'
import { absoluteTime, environmentLabel, projectTypeLabel, relativeTime, repositoryName } from '../utils/format'
import { ButtonLink } from './ui/Button'
import { PanelError, PanelLoading, SkeletonText } from './ui/PanelState'

/** Without `actions` on pages that have the same buttons in their header. */
export function NoProjects({ actions = true }) {
  if (!actions) return <p className="ruled-panel-empty">No projects yet. The first one will appear here.</p>
  return (
    <div className="ruled-panel-empty">
      <p>No projects yet.</p>
      <div className="flex flex-wrap gap-2">
        <ButtonLink to="/generate" size="sm" icon={Plus}>New project</ButtonLink>
        <ButtonLink to="/app/upload-project" size="sm" variant="secondary" icon={UploadCloud}>Upload repository</ButtonLink>
      </div>
    </div>
  )
}

function PickerLoading() {
  return (
    <PanelLoading label="Loading projects…">
      <ul className="row-list">
        {['8rem', '12rem', '6rem', '10rem'].map((width) => (
          <li key={width} className="row-link">
            <span><strong><SkeletonText width={width} /></strong><span className="row-facts"><SkeletonText width="14rem" /></span></span>
          </li>
        ))}
      </ul>
    </PanelLoading>
  )
}

/** A list to choose a project from. Takes the result of useLoad; `linkTo` turns a project into an address. */
export function ProjectPicker({ data: projects, loading, problem, retry, linkTo, empty = <NoProjects /> }) {
  if (problem) return <PanelError onRetry={retry}>{problem}</PanelError>
  return (
    <div className="ruled-panel" aria-busy={loading || undefined}>
      {loading && <PickerLoading />}
      {projects?.length === 0 && empty}
      {projects?.length > 0 && (
        <ul className="row-list">
          {projects.map((project) => (
            <li key={project.id}>
              <Link to={linkTo(project)} className="row-link">
                <span>
                  <strong>{project.name}</strong>
                  <span className="row-facts">
                    <span>{projectTypeLabel(project.deployment_type)}</span>
                    <span>{environmentLabel(project.environment)}</span>
                    {project.github_repo_url && <span>{repositoryName(project.github_repo_url)}</span>}
                    {project.updated_at && <time dateTime={project.updated_at} title={absoluteTime(project.updated_at)}>Changed {relativeTime(project.updated_at)}</time>}
                  </span>
                </span>
                <ChevronRight size={16} aria-hidden="true" />
              </Link>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
