/* The setup OpsForge read from a repository. One list drives both the facts and the form to correct them. */

export const parts = [
  ['frontend', 'Frontend', [
    ['framework', 'Framework'],
    ['root', 'Folder'],
    ['install_command', 'Install command'],
    ['build_command', 'Build command'],
    ['output_dir', 'Output folder'],
    ['port', 'Port'],
  ]],
  ['backend', 'Backend', [
    ['framework', 'Framework'],
    ['root', 'Folder'],
    ['install_command', 'Install command'],
    ['start_command', 'Start command'],
    ['health_path', 'Health path'],
    ['port', 'Port'],
  ]],
]

export const lists = [
  ['databases', 'Databases'],
  ['cache', 'Cache'],
  ['environment_variables', 'Environment variables'],
]

function splitList(text) {
  return text.split(',').map((item) => item.trim()).filter(Boolean)
}

/** A changed field as it is stored. Undefined when nobody touched it, so that the known value stays. */
function changed(key, text, known) {
  if (text === null || text === String(known ?? '')) return undefined
  return key === 'port' ? Number(text) || '' : text
}

function readPart(values, name, fields, known = {}) {
  const next = { ...known, enabled: values.has(`${name}.enabled`) }
  for (const [key] of fields) {
    const value = changed(key, values.get(`${name}.${key}`), known[key])
    if (value !== undefined) next[key] = value
  }
  return next
}

/** The profile with the values of the form. */
export function readSetup(form, profile) {
  const values = new FormData(form)
  const next = { ...profile }
  for (const [name, , fields] of parts) next[name] = readPart(values, name, fields, profile[name])
  for (const [name] of lists) next[name] = splitList(values.get(name))
  return next
}

/** The files that the repository has at a path of OpsForge. Older analyses only know the Dockerfiles. */
export function filesInRepository({ existing_paths: paths = [], dockerfiles = {} }) {
  return [...paths, ...Object.keys(dockerfiles)]
}

/** Everything except the workflow, which runs in the user's own repository, and files that would replace theirs. */
export function recommendedFiles(options, existing) {
  return options
    .filter(({ file_type: type, file_path: path }) => type !== 'github_actions' && !existing.includes(path))
    .map(({ file_path: path }) => path)
}

/** The choice after the setup changed: it stays, and only files that were not possible before are recommended. */
export function updatedChoice(selected, options, nextOptions, existing) {
  const known = new Set(options.map(({ file_path: path }) => path))
  const added = new Set(recommendedFiles(nextOptions, existing).filter((path) => !known.has(path)))
  return nextOptions.map(({ file_path: path }) => path).filter((path) => selected.includes(path) || added.has(path))
}
