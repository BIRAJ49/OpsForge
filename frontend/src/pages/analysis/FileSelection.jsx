import { Button } from '../../components/ui/Button'
import { Card, CardContent, CardHeader } from '../../components/ui/Card'
import { Path } from '../../components/ui/Path'
import { fileTypeLabel, groupByFileType } from '../../utils/format'
import { recommendedFiles } from './setup'

function workflowHint(replaces) {
  return replaces
    ? 'Optional. Replaces the workflow your repository already has at this path once you push it.'
    : 'Optional. Builds and publishes your images on GitHub once you push it.'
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
        <label key={path}>
          <input type="checkbox" checked={selected.includes(path)} onChange={(event) => toggle([path], event.target.checked)} />
          <span className="font-mono"><Path>{path}</Path>{type === 'github_actions' && <small>{workflowHint(existing.includes(path))}</small>}</span>
        </label>
      ))}
    </fieldset>
  )
}

/** Choose which files to create. `selected` is a list of paths. */
export function FileSelection({ options, selected, existing, onChange, action }) {
  return (
    <Card>
      <CardHeader
        title="Files to generate" description={options.length ? `${selected.length} of ${options.length} selected. Only these are created.` : undefined}
        action={options.length > 0 && (
          <fieldset className="flex flex-wrap gap-1" aria-label="Select files">
            <Button size="sm" variant="ghost" onClick={() => onChange(recommendedFiles(options))}>Recommended</Button>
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
        <div className="flex flex-wrap items-center justify-end gap-3">{action}</div>
      </CardContent>
    </Card>
  )
}
