import { GitBranch } from 'lucide-react'
import { ButtonLink } from '../ui/Button'

/**
 * Says why a project has no live data, for the modes that isNotLive accepts. `what` is what would be here.
 * `linked` adds the way to change that, which admins cannot open.
 */
export function NotLive({ mode, project, what = 'health, metrics and alerts', linked = true }) {
  const off = mode === 'disabled'
  return (
    <div className="ruled-panel">
      <div className="ruled-panel-empty">
        <p>
          {off
            ? `Monitoring is switched off for ${project.name}. You can switch it on in the settings of the project.`
            : `${project.name} is not registered in GitOps yet. Once it is, you find its ${what} here.`}
        </p>
        {linked && (
          <div>
            {off
              ? <ButtonLink to="/app/projects" size="sm" variant="secondary">Open projects</ButtonLink>
              : <ButtonLink to={`/app/gitops?project=${project.id}`} size="sm" variant="secondary" icon={GitBranch}>Open GitOps</ButtonLink>}
          </div>
        )}
      </div>
    </div>
  )
}
