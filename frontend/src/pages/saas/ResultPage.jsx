import { useCallback, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { Check, Download, FileText as DocumentIcon } from 'lucide-react'
import { GitHubPushLink } from '../../components/GitHubPushLink'
import { Button, ButtonLink } from '../../components/ui/Button'
import { Card, CardContent } from '../../components/ui/Card'
import { CopyButton } from '../../components/ui/CopyButton'
import { FileBrowser, FileText } from '../../components/ui/FileBrowser'
import { Notice } from '../../components/ui/Notice'
import { PanelError, PanelLoading, SkeletonText } from '../../components/ui/PanelState'
import { useLoad } from '../../hooks/useLoad'
import { api, unwrap } from '../../services/api'
import { absoluteTime, counted, projectTypeLabel, relativeTime } from '../../utils/format'
import { downloadProject, draftAgain, getProjects } from '../../utils/generator'
import { storedUser } from '../../utils/session'

function savedInBrowser(id) {
  return getProjects().find((project) => project.id === id)
}

/** The result as the server has it, or as it was saved in this browser. */
async function loadResult(id) {
  const local = savedInBrowser(id)
  const serverId = id.startsWith('backend-') ? id.slice('backend-'.length) : local?.backendProjectId
  if (!serverId) return local || null
  const result = unwrap(await api.get(`/projects/${serverId}/result`))
  return {
    ...result,
    id: `backend-${serverId}`,
    title: result.project?.name || result.title,
    backendProjectId: Number(serverId),
    downloads: local?.downloads || { zip: 0, pdf: 0 },
    createdAt: result.project?.created_at,
  }
}

function lineCount(text) {
  return counted(String(text || '').split('\n').length, 'line')
}

function Overview({ project, files }) {
  const downloads = (project.downloads?.zip || 0) + (project.downloads?.pdf || 0)
  return (
    <div className="grid gap-6 xl:grid-cols-[minmax(0,1fr)_14rem]">
      <p className="max-w-[68ch] leading-7 whitespace-pre-line text-slate-300">{project.requirement}</p>
      <dl className="grid grid-cols-[repeat(3,auto)] divide-x divide-slate-800 rounded-md border border-slate-800 xl:grid-cols-1 xl:divide-x-0 xl:divide-y">
        {[['Files', files.length], ['Steps', project.steps?.length || 0], ['Downloads', downloads]].map(([term, value]) => (
          <div key={term} className="px-4 py-3">
            <dt className="text-sm text-slate-400">{term}</dt>
            <dd className="mt-0.5 text-2xl font-bold text-white tabular">{value}</dd>
          </div>
        ))}
      </dl>
    </div>
  )
}

function Features({ project }) {
  if (!project.features?.length) return <p className="text-sm text-slate-400">This project has no feature list.</p>
  return (
    <ul className="grid gap-x-8 sm:grid-cols-2">
      {project.features.map((feature) => (
        <li key={feature} className="flex gap-3 border-b border-slate-800 py-3 text-sm leading-6 text-slate-300">
          <Check className="mt-1 h-4 w-4 shrink-0 text-emerald-400" aria-hidden="true" />
          {feature}
        </li>
      ))}
    </ul>
  )
}

function Architecture({ project }) {
  return <p className="max-w-[68ch] leading-7 text-slate-300">{project.architecture}</p>
}

function Tools({ project }) {
  return (
    <ul className="flex flex-wrap gap-2">
      {(project.tools || []).map((tool) => <li key={tool} className="rounded border border-slate-800 bg-slate-950 px-2.5 py-1 text-sm font-medium text-slate-200">{tool}</li>)}
    </ul>
  )
}

function Steps({ project }) {
  return (
    <ol className="grid text-slate-300">
      {(project.steps || []).map((step, index) => (
        <li key={step} className="grid grid-cols-[2.25rem_minmax(0,1fr)] border-b border-slate-800 py-3 last:border-b-0">
          <span className="font-mono text-sm font-semibold text-cyan-300">{String(index + 1).padStart(2, '0')}</span>
          <span className="leading-6">{step}</span>
        </li>
      ))}
    </ol>
  )
}

function CodeFiles({ files, onProblem }) {
  const [path, setPath] = useState(files[0]?.[0])
  if (!files.length) return <p className="text-sm text-slate-400">This project has no files.</p>
  const [, text] = files.find(([name]) => name === path)
  return (
    <FileBrowser
      groups={[{ files: files.map(([name, content]) => ({ path: name, note: lineCount(content) })) }]}
      selected={path} onSelect={setPath}
      actions={<CopyButton key={path} size="sm" variant="ghost" text={text || ''} onProblem={onProblem}>Copy code</CopyButton>}
    >
      <FileText>{text || ''}</FileText>
    </FileBrowser>
  )
}

function Readme({ project, onProblem }) {
  const text = project.files?.['README.md']
  if (!text) return <p className="text-sm text-slate-400">This project has no README.</p>
  return (
    <div className="overflow-hidden rounded-md border border-slate-800">
      <div className="file-browser-bar">
        <h3 className="font-mono">README.md</h3>
        <CopyButton size="sm" variant="ghost" text={text} onProblem={onProblem}>Copy code</CopyButton>
      </div>
      <FileText>{text}</FileText>
    </div>
  )
}

const downloads = [
  ['zip', 'ZIP archive', 'Every generated file, in its folder layout.', Download],
  ['pdf', 'PDF document', 'The plan, the architecture and the steps.', DocumentIcon],
]

function downloadedText(count) {
  if (!count) return ''
  return count === 1 ? ' Downloaded once.' : ` Downloaded ${count} times.`
}

function Downloads({ project, onDownload }) {
  return (
    <ul className="divide-y divide-slate-800 rounded-md border border-slate-800">
      {downloads.map(([format, label, text, Icon]) => (
        <li key={format} className="flex flex-wrap items-center justify-between gap-3 px-4 py-3.5">
          <div>
            <p className="font-semibold text-white">{label}</p>
            <p className="text-sm text-slate-400">{text}{downloadedText(project.downloads?.[format])}</p>
          </div>
          <Button variant="secondary" size="sm" icon={Icon} onClick={() => onDownload(format)}>Download {format.toUpperCase()}</Button>
        </li>
      ))}
    </ul>
  )
}

const sections = {
  Overview,
  Features,
  Architecture,
  Tools,
  Steps,
  'Code files': CodeFiles,
  README: Readme,
  Downloads,
}

function ResultLoading() {
  return (
    <div className="mx-auto grid max-w-7xl gap-6">
      <header className="page-intro mb-0" aria-hidden="true">
        <div>
          <p className="page-title"><SkeletonText width="15rem" /></p>
          <p className="page-description"><SkeletonText width="30rem" /></p>
        </div>
      </header>
      <div className="ruled-panel"><PanelLoading label="Loading the generated project…" rows={6} /></div>
    </div>
  )
}

/** A project from a repository gets its files only when somebody has chosen them. */
function NoFiles({ project }) {
  return (
    <Card className="mx-auto max-w-xl">
      <CardContent className="p-6 sm:p-8">
        <h1 className="page-title">{project.title}</h1>
        <p className="page-description">This project has no generated files yet. Its analysis shows which ones OpsForge can write.</p>
        <ButtonLink to={`/app/projects/${project.backendProjectId}/analysis`} className="mt-6">Choose the files</ButtonLink>
      </CardContent>
    </Card>
  )
}

function NoResult() {
  return (
    <Card className="mx-auto max-w-xl">
      <CardContent className="p-6 sm:p-8">
        <h1 className="page-title">Project not found</h1>
        <p className="page-description">It may have been deleted, or it was generated in another browser.</p>
        <ButtonLink to="/generate" className="mt-6">Generate a project</ButtonLink>
      </CardContent>
    </Card>
  )
}

function PushAccess({ project }) {
  if (project.backendProjectId) return <GitHubPushLink projectId={project.backendProjectId} className="w-full" />
  const [text, address] = storedUser() ? ['Open it in the generator', '/generate'] : ['Create an account', '/signup']
  return (
    <p className="max-w-72 text-sm text-slate-400">
      Saved in this browser only. To push the files to GitHub, generate the project from your account.{' '}
      <Link to={address} state={{ from: '/generate' }} className="text-link" onClick={() => draftAgain(project)}>{text}</Link>
    </p>
  )
}

function Result({ project, onChanged }) {
  const [section, setSection] = useState('Overview')
  const [message, setMessage] = useState('')
  const files = Object.entries(project.files || {})
  const Section = sections[section]
  const facts = [
    ['Type', project.projectType && projectTypeLabel(project.projectType)],
    ['Depth', project.difficulty],
    ['Generated', project.createdAt && <time dateTime={project.createdAt} title={absoluteTime(project.createdAt)}>{relativeTime(project.createdAt)}</time>],
  ]

  async function download(format) {
    setMessage('')
    try {
      onChanged(await downloadProject(project, format))
    } catch {
      setMessage('The download could not be created. Try again in a moment.')
    }
  }

  return (
    <div className="mx-auto grid max-w-7xl gap-6">
      <header className="page-intro mb-0 items-start">
        <div>
          <h1 className="page-title">{project.title}</h1>
          <dl className="mt-4 flex flex-wrap gap-x-6 gap-y-2 text-sm">
            {facts.filter(([, value]) => value).map(([term, value]) => (
              <div key={term} className="flex gap-1.5">
                <dt className="text-slate-400">{term}</dt>
                <dd className="font-semibold text-white tabular">{value}</dd>
              </div>
            ))}
          </dl>
        </div>
        <div className="grid w-full gap-2 sm:w-auto sm:min-w-72">
          <PushAccess project={project} />
          <div className="grid grid-cols-2 gap-2">
            <Button variant="secondary" icon={Download} onClick={() => download('zip')}>ZIP</Button>
            <Button variant="secondary" icon={DocumentIcon} onClick={() => download('pdf')}>PDF</Button>
          </div>
        </div>
      </header>

      {message && <Notice tone="error">{message}</Notice>}

      <div className="grid gap-6 lg:grid-cols-[13rem_minmax(0,1fr)]">
        <nav aria-label="Project sections" className="section-nav">
          <ul className="choice-group">
            {Object.keys(sections).map((name) => (
              <li key={name}><button type="button" onClick={() => setSection(name)} aria-pressed={section === name}>{name}</button></li>
            ))}
          </ul>
        </nav>

        <section className="ruled-panel min-w-0" aria-labelledby="result-section-title">
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-800 px-5 py-4">
            <h2 id="result-section-title" className="page-section-title">{section}</h2>
            {section === 'Code files' && files.length > 0 && (
              <CopyButton size="sm" variant="secondary" done="All files copied" onProblem={setMessage} text={files.map(([name, text]) => `# ${name}\n${text || ''}`).join('\n\n')}>Copy all</CopyButton>
            )}
          </div>
          <div className="p-5"><Section project={project} files={files} onProblem={setMessage} onDownload={download} /></div>
        </section>
      </div>
    </div>
  )
}

export default function ResultPage() {
  const { id } = useParams()
  const request = useCallback(() => loadResult(id), [id])
  const { data: project, loading, problem, retry, update } = useLoad(request, 'The project could not be loaded. Check your connection, then try again.')

  if (loading) return <ResultLoading />
  if (problem) {
    return (
      <div className="mx-auto grid max-w-3xl gap-5">
        <h1 className="page-title">Generated project</h1>
        <PanelError onRetry={retry}>{problem}</PanelError>
      </div>
    )
  }
  if (!project) return <NoResult />
  if (project.backendProjectId && !Object.keys(project.files || {}).length) return <NoFiles project={project} />
  return <Result project={project} onChanged={(changed) => update(() => changed)} />
}
