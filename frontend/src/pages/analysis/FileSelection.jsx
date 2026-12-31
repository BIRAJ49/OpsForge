import { Button } from '../../components/ui/Button'
import { Card, CardContent, CardHeader } from '../../components/ui/Card'
import { Path } from '../../components/ui/Path'
import { counted, fileTypeLabel, groupByFileType } from '../../utils/format'
import { recommendedFiles } from './setup'

const REPLACES = 'Your repository already has this file. Pushing this one replaces it.'

function hintFor(type, replaces) {
  if (type !== 'github_actions') return replaces ? REPLACES : ''
  return replaces
    ? 'Optional. Replaces the workflow your repository already has at this path once you push it.'
    : 'Optional. Builds and publishes your images on GitHub once you push it.'
}

function FileChoice({ path, hint, checked, onChange }) {
  return (
    <label>
      <input type="checkbox" checked={checked} onChange={(event) => onChange(event.target.checked)} />
      <span className="font-mono"><Path>{path}</Path>{hint && <small>{hint}</small>}</span>
    </label>
  )
}

function FileGroup({ type, options, selected, existing, onChange }) {
  const paths = options.map(({ file_path: path }) => path)
  const count = paths.filter((path) => selected.includes(path)).length
  const all = count === paths.length

  function toggle(changed, on) {
    const rest = selected.filter((path) => !changed.includes(path))
    onChange(on ? [...rest, ...changed] : rest)
  }

  return (
    <fieldset className="analysis-group" aria-label={fileTypeLabel(type)}>
      <label className="analysis-group-head">
        <input
          type="checkbox" checked={all} ref={(box) => { if (box) box.indeterminate = count > 0 && !all }}
          onChange={() => toggle(paths, !all)}
        />
        <strong>{fileTypeLabel(type)}</strong>
        <span className="tabular">{count} of {paths.length}</span>
      </label>
      {paths.map((path) => (
        <FileChoice key={path} path={path} hint={hintFor(type, existing.includes(path))} checked={selected.includes(path)} onChange={(on) => toggle([path], on)} />
      ))}
    </fieldset>
  )
}

/** Files from an earlier visit that are not selected now. */
function KeepOthers({ count, keep, onKeep }) {
  return (
    <label className="mr-auto flex items-start gap-3 text-sm text-slate-200">
      <input type="checkbox" checked={keep} onChange={(event) => onKeep(event.target.checked)} className="mt-0.5 h-4 w-4 shrink-0 accent-cyan-400" />
      <span>
        Also keep {counted(count, 'file')} generated earlier
        <span className="mt-1 block text-[.8125rem] text-slate-400">Without this, the project only has the files selected above.</span>
      </span>
    </label>
  )
}

/** Choose which files to create. `selected` is a list of paths, and `others` counts the files from before that are not in it. */
export function FileSelection({ options, selected, existing, others, keep, onKeep, onChange, action }) {
  return (
    <Card>
      <CardHeader
        title="Files to generate" description={options.length ? `${selected.length} of ${options.length} selected. Only these are created.` : undefined}
        action={options.length > 0 && (
          <fieldset className="flex flex-wrap gap-1" aria-label="Select files">
            <Button size="sm" variant="ghost" onClick={() => onChange(recommendedFiles(options, existing))}>Recommended</Button>
            <Button size="sm" variant="ghost" onClick={() => onChange(options.map(({ file_path: path }) => path))}>All</Button>
            <Button size="sm" variant="ghost" onClick={() => onChange([])}>None</Button>
          </fieldset>
        )}
      />
      <CardContent className="grid gap-5">
        {options.length ? (
          <div className="analysis-files">
            {groupByFileType(options).map(([type, members]) => (
              <FileGroup key={type} type={type} options={members} selected={selected} existing={existing} onChange={onChange} />
            ))}
          </div>
        ) : <p className="text-sm text-slate-400">OpsForge has no files to suggest for this project. Check the detected setup above.</p>}
        <div className="flex flex-wrap items-center justify-end gap-3">
          {others > 0 && <KeepOthers count={others} keep={keep} onKeep={onKeep} />}
          {action}
        </div>
      </CardContent>
    </Card>
  )
}
