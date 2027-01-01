import { useState } from 'react'
import { Link } from 'react-router-dom'
import { Eye, FileCode2, Plus, Rocket, Settings, Trash2, UploadCloud } from 'lucide-react'
import { GitHubPushLink } from '../components/GitHubPushLink'
import { NoProjects } from '../components/ProjectPicker'
import { Button, ButtonLink } from '../components/ui/Button'
import { Card, CardContent } from '../components/ui/Card'
import { confirmAction } from '../components/ui/confirm'
import { Modal } from '../components/ui/Modal'
import { Notice } from '../components/ui/Notice'
import { PanelError, PanelLoading, SkeletonText } from '../components/ui/PanelState'
import { SearchField } from '../components/ui/SearchField'
import { useLoad } from '../hooks/useLoad'
import { useSearchText } from '../hooks/useSearchText'
import { api, apiErrorMessage } from '../services/api'
import { absoluteTime, environmentLabel, projectTypeLabel, relativeTime } from '../utils/format'
import { forgetProject } from '../utils/generator'
import { canDeploy, loadProjects, projectHome } from '../utils/projects'
import ProjectSettingsForm from './ProjectSettingsForm'
import './projects.css'

/* Below this, the whole list fits on one screen. */
const SEARCH_FROM = 7

function ProjectFacts({ facts }) {
  return (
    <dl className="project-card-facts">
      {facts.map(([term, value]) => <div key={term}><dt>{term}</dt><dd>{value}</dd></div>)}
    </dl>
  )
}

function ProjectCard({ project, onSettings, onDeploy, onDelete }) {
  const { id, name } = project
  return (
    <Card className="flex h-full flex-col">
      <CardContent className="grid flex-1 content-start gap-4 p-4 sm:p-5">
        <div className="flex items-start justify-between gap-3">
          <h2 className="page-section-title min-w-0 wrap-anywhere"><Link to={projectHome(project)} className="project-card-name">{name}</Link></h2>
          <div className="project-card-tools">
            <Button size="icon" variant="ghost" icon={Settings} aria-label={`Settings of ${name}`} title="Settings" onClick={() => onSettings(project)} />
            <Button size="icon" variant="ghost" icon={Trash2} aria-label={`Delete ${name}`} title="Delete" onClick={() => onDelete(project)} />
          </div>
        </div>
        <ProjectFacts facts={[
          ['Stack', project.stack],
          ['Environment', environmentLabel(project.environment)],
          ['Deployment', projectTypeLabel(project.deployment_type)],
          ['Changed', <time key="changed" dateTime={project.updated_at} title={absoluteTime(project.updated_at)}>{relativeTime(project.updated_at)}</time>],
        ]} />
      </CardContent>
      <div className="project-card-footer border-t border-slate-800 px-3 py-3 sm:px-5">
        <fieldset aria-label={`Actions for ${name}`} className="project-card-actions">
          <ButtonLink size="sm" variant="secondary" icon={Eye} to={projectHome(project)}>View</ButtonLink>
          <ButtonLink size="sm" variant="secondary" icon={FileCode2} to={`/app/generated-files?project=${id}`}>Files</ButtonLink>
          <GitHubPushLink size="sm" projectId={id} title="Push the generated files to GitHub">Push</GitHubPushLink>
          {canDeploy(project) && <Button size="sm" variant="secondary" icon={Rocket} onClick={() => onDeploy(project)}>Deploy</Button>}
        </fieldset>
      </div>
    </Card>
  )
}

function ProjectsLoading() {
  const line = <SkeletonText width="6rem" />
  return (
    <PanelLoading label="Loading projects…">
      <div className="project-cards">
        {['7rem', '10rem', '8rem', '6rem'].map((width) => (
          <Card key={width}>
            <CardContent className="grid gap-4 p-4 sm:p-5">
              <p className="page-section-title"><SkeletonText width={width} /></p>
              <ProjectFacts facts={[['Stack', <SkeletonText key="stack" width="11rem" />], ['Environment', line], ['Deployment', line], ['Changed', line]]} />
            </CardContent>
          </Card>
        ))}
      </div>
    </PanelLoading>
  )
}

export default function Projects() {
  const { data: projects, loading, problem, retry, update } = useLoad(loadProjects, 'Your projects could not be loaded. Check your connection, then try again.')
  const [editing, setEditing] = useState(null)
  const [message, setMessage] = useState(null)
  const [query, setQuery] = useSearchText()
  const wanted = query.trim().toLowerCase()
  const deploys = projects?.some((project) => canDeploy(project))
  const found = (projects || []).filter(({ name, stack }) => `${name} ${stack}`.toLowerCase().includes(wanted))

  async function deploy({ id, name }) {
    const agreed = await confirmAction({
      title: `Deploy ${name}?`,
      text: 'Argo CD brings the cluster to the state of the reviewed Git branch.',
      action: 'Deploy',
    })
    if (!agreed) return
    setMessage(null)
    try {
      await api.post(`/projects/${id}/deploy`, { confirmed: true })
      setMessage({ tone: 'success', text: <>Rollout of {name} requested. <Link to="/app/deployments" className="text-link">Follow it in Deployments</Link></> })
    } catch (error) {
      setMessage({ tone: 'error', text: apiErrorMessage(error, `${name} could not be deployed. Try again in a moment.`) })
    }
  }

  async function remove({ id, name }) {
    const agreed = await confirmAction({
      title: `Delete ${name}?`,
      text: 'Its files, analysis and history are removed from OpsForge for good. Your GitHub repository and anything you deployed yourself stay as they are.',
      action: 'Delete project',
      danger: true,
    })
    if (!agreed) return
    setMessage(null)
    try {
      await api.delete(`/projects/${id}`)
      forgetProject(id)
      update((current) => current.filter((project) => project.id !== id))
      setMessage({ tone: 'success', text: `${name} was deleted.` })
    } catch (error) {
      setMessage({ tone: 'error', text: apiErrorMessage(error, `${name} could not be deleted. Try again in a moment.`) })
    }
  }

  function saved(project) {
    // The answer has no has_analysis, so the known one stays.
    update((current) => current.map((known) => (known.id === project.id ? { ...known, ...project } : known)))
    setEditing(null)
    setMessage({ tone: 'success', text: `Settings of ${project.name} saved.` })
  }

  return (
    <div className="grid min-w-0 gap-5">
      <header className="page-intro mb-0">
        <div>
          <h1 className="page-title">Projects</h1>
          <p className="page-description">Everything you generated or uploaded. {deploys ? 'Open a project, push its files to GitHub or roll it out.' : 'Open a project or push its files to GitHub.'}</p>
        </div>
        <div className="page-actions">
          <ButtonLink to="/app/upload-project" variant="secondary" icon={UploadCloud}>Upload repository</ButtonLink>
          <ButtonLink to="/generate" icon={Plus}>New project</ButtonLink>
        </div>
      </header>

      {message && <Notice tone={message.tone} onClose={() => setMessage(null)}>{message.text}</Notice>}
      {problem && <PanelError onRetry={retry}>{problem}</PanelError>}
      {loading && <ProjectsLoading />}
      {projects?.length === 0 && <div className="ruled-panel"><NoProjects actions={false} /></div>}
      {(wanted || projects?.length >= SEARCH_FROM) && <SearchField label="Search projects" placeholder="Search by name or stack" value={query} onChange={setQuery} />}
      {found.length > 0 && (
        <ul className="project-cards" aria-label="Projects">
          {found.map((project) => (
            <li key={project.id} className="min-w-0"><ProjectCard project={project} onSettings={setEditing} onDeploy={deploy} onDelete={remove} /></li>
          ))}
        </ul>
      )}
      {projects?.length > 0 && !found.length && <output className="ruled-panel ruled-panel-empty">No projects match “{query.trim()}”.</output>}

      <Modal open={Boolean(editing)} title="Project settings" description={editing?.name} onClose={() => setEditing(null)}>
        {editing && <ProjectSettingsForm project={editing} onSaved={saved} />}
      </Modal>
    </div>
  )
}
