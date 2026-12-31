import { ArrowLeft, Download, FileSearch, GitBranch, Maximize2, RefreshCw } from 'lucide-react'
import { useCallback, useEffect, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { AskOpsMind } from '../components/AskOpsMind'
import { GitHubPushLink } from '../components/GitHubPushLink'
import { ProjectPicker } from '../components/ProjectPicker'
import { Button, ButtonLink } from '../components/ui/Button'
import { CopyButton } from '../components/ui/CopyButton'
import { FileBrowser, FileText } from '../components/ui/FileBrowser'
import { Notice } from '../components/ui/Notice'
import { PanelError, PanelLoading, SkeletonText } from '../components/ui/PanelState'
import { useLoad } from '../hooks/useLoad'
import { api, apiErrorMessage, projectAnalyzerApi, unwrap } from '../services/api'
import { downloadBlob } from '../utils/download'
import { counted, fileTypeLabel, groupByFileType } from '../utils/format'
import { loadProjects, projectHome } from '../utils/projects'

function listGroups(files) {
  return groupByFileType(files).map(([type, members]) => ({
    name: fileTypeLabel(type),
    files: members.map(({ file_path: path }) => ({ path })),
  }))
}

/** The text of the files by id. Each one is fetched when it is opened, and only once. */
function useFileTexts(file) {
  const [texts, setTexts] = useState({})
  const [problem, setProblem] = useState('')
  const requested = useRef(new Set())
  const { id, content } = file || {}

  useEffect(() => {
    if (!id || content != null || requested.current.has(id)) return
    async function load() {
      requested.current.add(id)
      try {
        const loaded = unwrap(await api.get(`/generated-files/${id}`))
        setTexts((known) => ({ ...known, [id]: loaded.content }))
        setProblem('')
      } catch (error) {
        requested.current.delete(id)
        setProblem(apiErrorMessage(error, 'This file could not be loaded. Check your connection, then open it again.'))
      }
    }
    void load()
  }, [id, content])

  return { text: texts[id] ?? content, problem, replace: (changed) => setTexts((known) => ({ ...known, [changed.id]: changed.content })) }
}

function FileActions({ projectId, analyzed, file, text, onChanged, onMessage }) {
  async function download() {
    try {
      const response = await api.get(`/generated-files/${file.id}/download`, { responseType: 'blob' })
      downloadBlob(response.data, file.file_name)
    } catch {
      onMessage({ tone: 'error', text: 'The file could not be downloaded. Try again in a moment.' })
    }
  }

  async function regenerate() {
    try {
      onChanged(unwrap(await projectAnalyzerApi.regenerateFile(projectId, file.file_path)))
      onMessage({ tone: 'success', text: `Regenerated ${file.file_name}.` })
    } catch (error) {
      onMessage({ tone: 'error', text: apiErrorMessage(error, 'The file could not be regenerated. Try again in a moment.') })
    }
  }

  return (
    <fieldset className="file-browser-actions" aria-label={`Actions for ${file.file_name}`}>
      <CopyButton size="sm" variant="ghost" text={text} disabled={text === undefined} onProblem={(problem) => onMessage({ tone: 'error', text: problem })} />
      <Button size="sm" variant="ghost" icon={Download} onClick={download}>Download</Button>
      {analyzed && <Button size="sm" variant="ghost" icon={RefreshCw} onClick={regenerate}>Regenerate</Button>}
      <AskOpsMind projectId={projectId} file={file.id} size="sm" variant="ghost" />
      <ButtonLink size="sm" variant="ghost" icon={Maximize2} to={`/app/generated-files/${file.id}`}>Full page</ButtonLink>
    </fieldset>
  )
}

function Files({ projectId, analyzed, files }) {
  const groups = listGroups(files)
  const [path, setPath] = useState(groups[0].files[0].path)
  const [message, setMessage] = useState(null)
  const file = files.find(({ file_path: name }) => name === path)
  const { text, problem, replace } = useFileTexts(file)

  function open(next) {
    setPath(next)
    setMessage(null)
  }

  return (
    <FileBrowser
      groups={groups} selected={path} onSelect={open}
      actions={<FileActions key={file.id} projectId={projectId} analyzed={analyzed} file={file} text={text} onChanged={replace} onMessage={setMessage} />}
    >
      {message && <Notice tone={message.tone}>{message.text}</Notice>}
      {problem && text === undefined ? <Notice tone="error">{problem}</Notice> : <FileText>{text}</FileText>}
    </FileBrowser>
  )
}

function ProjectFiles({ projectId, project, name }) {
  const request = useCallback(async () => unwrap(await projectAnalyzerApi.getGeneratedFiles(projectId)), [projectId])
  const { data: files, loading, problem, retry } = useLoad(request, 'The files could not be loaded. Check your connection, then try again.')
  const [message, setMessage] = useState('')

  async function downloadAll() {
    setMessage('')
    try {
      const response = await api.get(`/projects/${projectId}/download/zip`, { responseType: 'blob' })
      const [, name] = /filename="?([^"]+)"?/.exec(response.headers?.['content-disposition']) || []
      downloadBlob(response.data, name || 'opsforge-generated-files.zip')
    } catch (error) {
      setMessage(apiErrorMessage(error, 'The ZIP could not be downloaded. Try again in a moment.'))
    }
  }

  const count = files?.length
  const analyzed = project?.has_analysis !== false
  return (
    <div className="grid gap-5">
      <header className="page-intro mb-0">
        <div>
          <Link to="/app/generated-files" className="back-link"><ArrowLeft size={16} aria-hidden="true" />All projects</Link>
          <h1 className="page-title">{name || <SkeletonText width="12rem" />}</h1>
          <p className="page-description">
            {count > 0 && `${counted(count, 'generated file')}. Pick one to ${analyzed ? 'read, copy or regenerate' : 'read or copy'} it.`}
            {count === 0 && 'Nothing has been generated for this project yet.'}
            {loading && <SkeletonText width="22rem" />}
          </p>
        </div>
        <div className="page-actions">
          {analyzed && <ButtonLink to={`/app/projects/${projectId}/analysis`} variant="secondary" icon={FileSearch}>Open analysis</ButtonLink>}
          <Button variant="secondary" icon={Download} onClick={downloadAll} disabled={!count}>Download ZIP</Button>
          {count ? <GitHubPushLink variant="primary" projectId={projectId} /> : <Button icon={GitBranch} disabled>Push to GitHub</Button>}
        </div>
      </header>

      {message && <Notice tone="error">{message}</Notice>}
      {problem && <PanelError onRetry={retry}>{problem}</PanelError>}
      {loading && <div className="ruled-panel"><PanelLoading label="Loading generated files…" rows={6} /></div>}
      {count > 0 && <><h2 className="sr-only">Files</h2><Files projectId={projectId} analyzed={analyzed} files={files} /></>}
      {count === 0 && (
        <div className="ruled-panel ruled-panel-empty">
          <p>{analyzed ? 'Open the analysis, choose the files you want and generate them there.' : 'Open the project once and OpsForge writes its files.'}</p>
          <div><ButtonLink to={projectHome({ id: projectId, has_analysis: analyzed })} size="sm">{analyzed ? 'Choose files' : 'Open project'}</ButtonLink></div>
        </div>
      )}
    </div>
  )
}

export default function GeneratedFiles() {
  const [params] = useSearchParams()
  const projectId = params.get('project')
  const projects = useLoad(loadProjects, 'Your projects could not be loaded. Check your connection, then try again.')

  if (projectId) {
    const project = projects.data?.find(({ id }) => String(id) === projectId)
    return <ProjectFiles key={projectId} projectId={projectId} project={project} name={projects.loading ? '' : project?.name || 'Generated files'} />
  }
  return (
    <>
      <header className="page-intro">
        <div>
          <h1 className="page-title">Generated files</h1>
          <p className="page-description">Choose a project to read, copy, download or push its files.</p>
        </div>
      </header>
      <ProjectPicker {...projects} linkTo={({ id }) => `/app/generated-files?project=${id}`} />
    </>
  )
}
