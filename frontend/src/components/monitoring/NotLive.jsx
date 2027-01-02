import { GitBranch } from 'lucide-react'
import { canDeploy } from '../../utils/projects'
import { ButtonLink } from '../ui/Button'

function textFor(off, here, { name }, what) {
  if (off) return `Monitoring is switched off for ${name}. You can switch it on in the settings of the project.`
  if (here) return `${name} is not registered in GitOps yet. Once it is, you find its ${what} here.`
  return `This server does not run apps. When ${name} runs in your own cluster, connect it on the Monitoring page.`
}

function WayOut({ off, here, project }) {
  if (off) return <ButtonLink to="/app/projects" size="sm" variant="secondary">Open projects</ButtonLink>
  if (here) return <ButtonLink to={`/app/gitops?project=${project.id}`} size="sm" variant="secondary" icon={GitBranch}>Open GitOps</ButtonLink>
  return <ButtonLink to={`/app/monitoring?project=${project.id}`} size="sm" variant="secondary">Open Monitoring</ButtonLink>
}

/**
 * Says why a project has no live data, for the modes that isNotLive accepts. `what` is what would be here.
 * `linked` adds the way to change that, which admins cannot open.
 */
export function NotLive({ mode, project, what = 'health, metrics and alerts', linked = true }) {
  const off = mode === 'disabled'
  const here = canDeploy(project)
  return (
    <div className="ruled-panel">
      <div className="ruled-panel-empty">
        <p>{textFor(off, here, project, what)}</p>
        {linked && <div><WayOut off={off} here={here} project={project} /></div>}
      </div>
    </div>
  )
}
