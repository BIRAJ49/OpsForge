import { environmentLabel } from '../utils/format'
import { NoProjects } from './ProjectPicker'
import { PanelError } from './ui/PanelState'

/** Chooses the project that a page shows. Takes the result of useLoad and that of useProjectChoice. */
export function ProjectSelect({ data: projects, loading, project, onChoose, disabled = false }) {
  const placeholder = loading ? 'Loading projects…' : 'Choose a project'
  return (
    <select aria-label="Project" className="forge-field project-select" value={project?.id ?? ''} disabled={disabled || !projects?.length} onChange={(event) => onChoose(event.target.value)}>
      {!project && <option value="">{projects?.length === 0 ? 'No projects' : placeholder}</option>}
      {projects?.map(({ id, name, environment }) => <option key={id} value={id}>{name} ({environmentLabel(environment)})</option>)}
    </select>
  )
}

/** Why a page has no project to show, or nothing when it has one. */
export function ProjectMissing({ data: projects, problem, retry, project }) {
  if (problem) return <PanelError onRetry={retry}>{problem}</PanelError>
  if (!projects || project) return null
  return (
    <div className="ruled-panel">
      {projects.length ? <p className="ruled-panel-empty">This project does not exist any more, or it belongs to another account. Choose another one above.</p> : <NoProjects />}
    </div>
  )
}
