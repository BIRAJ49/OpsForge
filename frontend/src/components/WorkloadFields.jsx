import { Link } from 'react-router-dom'
import { Field } from './ui/Field'

export function ProjectSelect({ id, projects, value, onChange }) {
  return (
    <Field id={`${id}-project`} label="Project">
      <select id={`${id}-project`} name="project" className="forge-field" value={value} onChange={event => onChange(event.target.value)}>
        {projects.map(project => <option key={project.id} value={project.id}>{project.name}</option>)}
      </select>
    </Field>
  )
}

export function RadioGroup({ name, legend, options, value, onChange }) {
  return (
    <fieldset>
      <legend className="forge-label mb-2">{legend}</legend>
      <div className="flex flex-wrap gap-x-6 gap-y-2 text-sm">
        {options.map(option => (
          <label key={option.value} className="inline-flex items-center gap-2">
            <input type="radio" name={name} value={option.value} checked={option.value === value} onChange={() => onChange(option.value)} />{option.label}
          </label>
        ))}
      </div>
    </fieldset>
  )
}

export function WorkloadFields({ id, workloads, withReplicas }) {
  return (
    <div className={withReplicas ? 'grid items-start gap-5 sm:grid-cols-[minmax(0,1fr)_10rem]' : undefined}>
      <Field id={`${id}-workload`} label="Deployment">
        <select id={`${id}-workload`} name="workload" className="forge-field" required>
          {workloads.map(name => <option key={name} value={name}>{name}</option>)}
        </select>
      </Field>
      {withReplicas && (
        <Field id={`${id}-replicas`} label="Replicas" hint="From 1 to 50">
          <input id={`${id}-replicas`} aria-describedby={`${id}-replicas-hint`} name="replicas" className="forge-field" type="number" min="1" max="50" defaultValue="2" required />
        </Field>
      )}
    </div>
  )
}

export function ApplicationProblem({ application, problem, projectId }) {
  return (
    <output className="text-sm text-amber-200">
      {problem}
      {application?.registered === false && <> <Link className="text-link" to={`/app/gitops?project=${projectId}`}>Open GitOps</Link></>}
    </output>
  )
}
