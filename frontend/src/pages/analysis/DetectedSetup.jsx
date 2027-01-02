import { Pencil, Save } from 'lucide-react'
import { Fragment, useId, useState } from 'react'
import { Button } from '../../components/ui/Button'
import { Card, CardContent, CardHeader } from '../../components/ui/Card'
import { Field } from '../../components/ui/Field'
import { Notice } from '../../components/ui/Notice'
import { apiErrorMessage } from '../../services/api'
import { BackendChoice } from './BackendChoice'
import { lists, parts, readSetup } from './setup'

function Names({ values }) {
  if (!values?.length) return 'None'
  return <ul className="analysis-names">{values.map((value) => <li key={value}>{value}</li>)}</ul>
}

/** A long command only breaks between its words, so an option such as --port stays in one piece. */
function Command({ children }) {
  const words = children.split(' ')
  return (
    <span className="font-mono">
      {words.map((word, index) => (
        <Fragment key={words.slice(0, index + 1).join(' ')}>{index > 0 && ' '}<span className="inline-block max-w-full">{word}</span></Fragment>
      ))}
    </span>
  )
}

function PartFacts({ title, fields, part }) {
  return (
    <section>
      <h3>{title}</h3>
      {part?.enabled ? (
        <dl className="analysis-facts">
          {fields.filter(([key]) => part[key]).map(([key, label]) => (
            <div key={key}><dt>{label}</dt><dd>{key.endsWith('command') ? <Command>{part[key]}</Command> : part[key]}</dd></div>
          ))}
        </dl>
      ) : <p className="text-sm text-slate-400">Not part of this project.</p>}
    </section>
  )
}

function Facts({ profile, strategy }) {
  return (
    <div className="grid gap-6">
      <div className="analysis-parts">
        {parts.map(([name, title, fields]) => <PartFacts key={name} title={title} fields={fields} part={profile[name]} />)}
      </div>
      <dl className="analysis-facts border-t border-slate-800 pt-5">
        {lists.map(([name, label]) => <div key={name}><dt>{label}</dt><dd><Names values={profile[name]} /></dd></div>)}
        {strategy && <div><dt>Recommended rollout</dt><dd>{strategy}</dd></div>}
      </dl>
      {profile.notes?.length > 0 && <Notice tone="warning">{profile.notes.join(' ')}</Notice>}
    </div>
  )
}

function PartForm({ name, title, fields, part = {} }) {
  const id = useId()
  const [enabled, setEnabled] = useState(Boolean(part.enabled))
  return (
    <fieldset className="grid content-start gap-3">
      <legend className="mb-3 font-semibold text-white">{title}</legend>
      <label className="flex items-center gap-2 text-sm text-slate-200">
        <input type="checkbox" name={`${name}.enabled`} checked={enabled} onChange={(event) => setEnabled(event.target.checked)} className="h-4 w-4 accent-cyan-400" />
        This project has a {title.toLowerCase()}
      </label>
      {enabled && fields.map(([key, label]) => (
        <Field key={key} id={`${id}-${key}`} label={label}>
          <input id={`${id}-${key}`} name={`${name}.${key}`} className="forge-field" inputMode={key === 'port' ? 'numeric' : undefined} pattern={key === 'port' ? '[0-9]*' : undefined} defaultValue={part[key] ?? ''} />
        </Field>
      ))}
    </fieldset>
  )
}

function SetupForm({ profile, onSave, onCancel }) {
  const id = useId()
  const [saving, setSaving] = useState(false)
  const [problem, setProblem] = useState('')

  async function submit(event) {
    event.preventDefault()
    setSaving(true)
    setProblem('')
    try {
      await onSave(readSetup(event.currentTarget, profile))
    } catch (error) {
      setProblem(apiErrorMessage(error, 'The setup could not be saved. Try again in a moment.'))
      setSaving(false)
    }
  }

  return (
    <form className="grid gap-6" aria-label="Detected setup" onSubmit={submit}>
      <div className="analysis-parts">
        {parts.map(([name, title, fields]) => <PartForm key={name} name={name} title={title} fields={fields} part={profile[name]} />)}
      </div>
      <div className="grid gap-4 border-t border-slate-800 pt-5 lg:grid-cols-3">
        {lists.map(([name, label]) => (
          <Field key={name} id={`${id}-${name}`} label={label} hint="Separate names with commas.">
            <input id={`${id}-${name}`} name={name} aria-describedby={`${id}-${name}-hint`} className="forge-field" defaultValue={(profile[name] || []).join(', ')} />
          </Field>
        ))}
      </div>
      {problem && <Notice tone="error">{problem}</Notice>}
      <div className="flex flex-wrap justify-end gap-2">
        <Button variant="secondary" onClick={onCancel}>Cancel</Button>
        <Button type="submit" icon={Save} loading={saving}>Save setup</Button>
      </div>
    </form>
  )
}

/** What OpsForge found in the repository, and the form to correct it. */
export function DetectedSetup({ profile, backends, strategy, editing, onEdit, onSave }) {
  return (
    <Card>
      <CardHeader
        title="Detected setup" description="Read from your files; none of your code was executed. Correct anything that is wrong before you generate."
        action={!editing && <Button size="sm" variant="secondary" icon={Pencil} onClick={() => onEdit(true)}>Edit setup</Button>}
      />
      <CardContent>
        {editing
          ? <SetupForm profile={profile} onSave={onSave} onCancel={() => onEdit(false)} />
          : <><BackendChoice profile={profile} backends={backends} onSave={onSave} /><Facts profile={profile} strategy={strategy} /></>}
      </CardContent>
    </Card>
  )
}
