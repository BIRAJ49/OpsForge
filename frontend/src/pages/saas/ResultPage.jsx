import { useEffect, useMemo, useState } from 'react'
import { useParams } from 'react-router-dom'
import { Check, ClipboardCopy, Copy, Download, FileText, Search } from 'lucide-react'
import { Button, ButtonLink } from '../../components/ui/Button'
import { Card, CardContent } from '../../components/ui/Card'
import { GitHubPushButton } from '../../components/GitHubPushButton'
import { downloadProject, getProjects } from '../../utils/generator'
import { api, apiErrorMessage, unwrap } from '../../services/api'

const sections = ['Overview', 'Features', 'Architecture', 'Tools', 'Steps', 'Code Files', 'README', 'Downloads']

export default function ResultPage() {
  const { id } = useParams()
  const initialProject = useMemo(() => getProjects().find((project) => project.id === id), [id])
  const [project, setProject] = useState(initialProject)
  const [loading, setLoading] = useState(!initialProject)
  const [section, setSection] = useState('Overview')
  const [copiedFile, setCopiedFile] = useState('')
  const [message, setMessage] = useState('')
  const [downloadFormat, setDownloadFormat] = useState('')
  const [selectedFileName, setSelectedFileName] = useState('')
  const [fileFilter, setFileFilter] = useState('')

  useEffect(() => {
    async function loadBackendResult() {
      const backendId = id?.startsWith('backend-') ? id.replace('backend-', '') : initialProject?.backendProjectId
      if (!backendId) {
        setLoading(false)
        return
      }
      try {
        const result = unwrap(await api.get(`/projects/${backendId}/result`))
        setProject({
          id: `backend-${backendId}`,
          backendProjectId: Number(backendId),
          title: result.title,
          projectType: result.projectType,
          difficulty: result.difficulty,
          requirement: result.requirement,
          overview: result.overview,
          features: result.features,
          architecture: result.architecture,
          tools: result.tools,
          steps: result.steps,
          folderStructure: result.folderStructure,
          files: result.files,
          downloads: initialProject?.downloads || { zip: 0, pdf: 0 },
          createdAt: result.project?.created_at,
        })
      } catch (error) {
        setMessage(apiErrorMessage(error, 'Could not load the generated project.'))
      } finally {
        setLoading(false)
      }
    }
    void loadBackendResult()
  }, [id, initialProject])

  const fileEntries = useMemo(() => Object.entries(project?.files || {}), [project])
  const filteredFiles = useMemo(() => {
    const query = fileFilter.trim().toLowerCase()
    if (!query) return fileEntries
    return fileEntries.filter(([fileName]) => fileName.toLowerCase().includes(query))
  }, [fileEntries, fileFilter])
  const selectedFile = useMemo(() => {
    if (!fileEntries.length) return null
    const preferred = selectedFileName || fileEntries[0][0]
    return fileEntries.find(([fileName]) => fileName === preferred) || fileEntries[0]
  }, [fileEntries, selectedFileName])

  if (loading) {
    return <p role="status" className="py-10 text-sm text-slate-400">Loading the generated project…</p>
  }

  if (!project) {
    return (
      <Card className="mx-auto max-w-xl">
        <CardContent className="p-6 sm:p-8">
          <h1 className="page-title">{message ? 'Project unavailable' : 'Project not found'}</h1>
          {message && <p className="page-description" role="alert">{message}</p>}
          <p className="page-description">Generate a new project, or open one from your project history.</p>
          <ButtonLink to="/generate" className="mt-6">Generate a project</ButtonLink>
        </CardContent>
      </Card>
    )
  }

  async function download(format) {
    setDownloadFormat(format)
    try {
      setProject(await downloadProject(project, format))
    } finally {
      setDownloadFormat('')
    }
  }

  async function copyCode(fileName, content) {
    try {
      await navigator.clipboard.writeText(content || '')
      setMessage('')
      setCopiedFile(fileName)
      window.setTimeout(() => setCopiedFile((current) => current === fileName ? '' : current), 1800)
    } catch {
      setMessage('Could not copy file content')
    }
  }

  async function copyAllFiles() {
    const payload = fileEntries.map(([fileName, content]) => `# ${fileName}\n${content || ''}`).join('\n\n')
    await copyCode('all-files', payload)
  }

  const selectedFileNameText = selectedFile?.[0] || ''
  const selectedFileContent = selectedFile?.[1] || ''
  const backendProjectId = project.backendProjectId || (project.id?.startsWith('backend-') ? project.id.slice('backend-'.length) : null)
  const createdDate = project.createdAt
    ? new Intl.DateTimeFormat(undefined, { month: 'short', day: 'numeric', year: 'numeric' }).format(new Date(project.createdAt))
    : 'Recently'
  const toolCount = project.tools?.length || 0
  const stepCount = project.steps?.length || 0
  const copyLabel = (name, idle) => (copiedFile === name ? 'Copied' : idle)
  const features = project.features || []

  return (
    <div className="mx-auto grid max-w-7xl gap-6">
      <header className="page-intro mb-0 items-start">
        <div>
          <h1 className="page-title">{project.title}</h1>
          {project.requirement && <p className="page-description">{project.requirement}</p>}
          <dl className="mt-4 flex flex-wrap gap-x-6 gap-y-2 text-sm">
            {[
              ['Type', project.projectType],
              ['Depth', project.difficulty],
              ['Generated', createdDate],
              ['Files', fileEntries.length],
              ['Steps', stepCount],
            ].filter(([, value]) => value !== undefined && value !== '').map(([term, value]) => (
              <div key={term} className="flex gap-1.5">
                <dt className="text-slate-400">{term}</dt>
                <dd className="font-semibold text-white tabular">{value}</dd>
              </div>
            ))}
          </dl>
        </div>
        <div className="grid w-full gap-2 sm:w-auto sm:min-w-72">
          <GitHubPushButton key={project.id} projectId={backendProjectId} onMessage={setMessage} className="file-action w-full" />
          <div className="grid grid-cols-2 gap-2">
            <Button className="file-action" variant="secondary" icon={Download} loading={downloadFormat === 'zip'} onClick={() => download('zip')}>ZIP</Button>
            <Button className="file-action" variant="secondary" icon={FileText} loading={downloadFormat === 'pdf'} onClick={() => download('pdf')}>PDF</Button>
          </div>
        </div>
      </header>

      {message ? <output className="block rounded-md border border-cyan-400/35 bg-cyan-400/8 p-3 text-sm text-cyan-200">{message}</output> : null}

      <div className="grid gap-6 lg:grid-cols-[13rem_minmax(0,1fr)]">
        <nav aria-label="Project sections" className="custom-scrollbar -mx-1 overflow-x-auto px-1 lg:sticky lg:top-24 lg:self-start">
          <ul className="flex gap-1 border-b border-slate-800 lg:grid lg:border-b-0 lg:border-l">
            {sections.map((item) => (
              <li key={item}>
                <button
                  type="button"
                  onClick={() => setSection(item)}
                  aria-pressed={section === item}
                  className={`-mb-px whitespace-nowrap border-b-2 px-3 py-2 text-left text-sm transition-colors lg:-ml-px lg:mb-0 lg:w-full lg:border-b-0 lg:border-l-2 ${section === item ? 'border-cyan-400 font-semibold text-white' : 'border-transparent text-slate-400 hover:text-white'}`}
                >
                  {item}
                </button>
              </li>
            ))}
          </ul>
        </nav>

        <section className="ruled-panel min-w-0" aria-labelledby="result-section-title">
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-800 px-5 py-4">
            <div>
              <h2 id="result-section-title" className="page-section-title">{section}</h2>
              {section === 'Code Files' && <p className="mt-0.5 text-sm text-slate-400">{fileEntries.length} files to inspect or copy.</p>}
            </div>
            {section === 'Code Files' && fileEntries.length ? (
              <Button className="file-action" size="sm" variant="secondary" icon={copiedFile === 'all-files' ? Check : ClipboardCopy} onClick={copyAllFiles}>
                <span aria-live="polite">{copiedFile === 'all-files' ? 'All files copied' : 'Copy all'}</span>
              </Button>
            ) : null}
          </div>
          <div className="p-5">
            {section === 'Overview' ? (
              <div className="grid gap-6 xl:grid-cols-[minmax(0,1fr)_14rem]">
                <p className="max-w-[68ch] leading-7 text-slate-300">{project.overview}</p>
                <dl className="grid grid-cols-3 divide-x divide-slate-800 rounded-md border border-slate-800 xl:grid-cols-1 xl:divide-x-0 xl:divide-y">
                  {[['Tools', toolCount], ['Files', fileEntries.length], ['Downloads', (project.downloads?.zip || 0) + (project.downloads?.pdf || 0)]].map(([term, value]) => (
                    <div key={term} className="px-4 py-3">
                      <dt className="text-sm text-slate-400">{term}</dt>
                      <dd className="mt-0.5 text-2xl font-bold text-white tabular">{value}</dd>
                    </div>
                  ))}
                </dl>
              </div>
            ) : null}
            {section === 'Features' && features.length > 0 && (
              <ul className="grid gap-x-8 sm:grid-cols-2">
                {features.map((feature) => (
                  <li key={feature} className="flex gap-3 border-b border-slate-800 py-3 text-sm leading-6 text-slate-300">
                    <Check className="mt-1 h-4 w-4 shrink-0 text-emerald-400" aria-hidden="true" />
                    {feature}
                  </li>
                ))}
              </ul>
            )}
            {section === 'Features' && !features.length && <p className="text-sm text-slate-400">No feature summary was generated for this project.</p>}
            {section === 'Architecture' ? <p className="max-w-[68ch] leading-7 text-slate-300">{project.architecture}</p> : null}
            {section === 'Tools' ? (
              <ul className="flex flex-wrap gap-2">{(project.tools || []).map((tool) => <li key={tool} className="rounded border border-slate-800 bg-slate-950 px-2.5 py-1 text-sm font-medium text-slate-200">{tool}</li>)}</ul>
            ) : null}
            {section === 'Steps' ? (
              <ol className="grid text-slate-300">
                {(project.steps || []).map((step, index) => (
                  <li key={step} className="grid grid-cols-[2.25rem_minmax(0,1fr)] border-b border-slate-800 py-3 last:border-b-0">
                    <span className="font-mono text-sm font-semibold text-cyan-300">{String(index + 1).padStart(2, '0')}</span>
                    <span className="leading-6">{step}</span>
                  </li>
                ))}
              </ol>
            ) : null}
            {section === 'Code Files' ? (
              <div className="grid min-h-[560px] overflow-hidden rounded-md border border-slate-800 xl:grid-cols-[18rem_minmax(0,1fr)]">
                <div className="border-b border-slate-800 bg-slate-950/60 xl:border-b-0 xl:border-r">
                  <div className="border-b border-slate-800 p-3">
                    <label className="flex h-9 items-center gap-2 rounded-md border border-slate-700 bg-slate-900 px-3 text-sm text-slate-400 focus-within:outline-2 focus-within:outline-cyan-400">
                      <Search className="h-4 w-4 shrink-0" aria-hidden="true" />
                      <input
                        type="search"
                        aria-label="Search files"
                        value={fileFilter}
                        onChange={(event) => setFileFilter(event.target.value)}
                        placeholder="Search files"
                        className="min-w-0 flex-1 bg-transparent text-slate-100 outline-none"
                      />
                    </label>
                  </div>
                  <ul className="custom-scrollbar max-h-72 overflow-y-auto p-1.5 xl:max-h-[500px]">
                    {filteredFiles.map(([fileName, content]) => (
                      <li key={fileName}>
                        <button
                          type="button"
                          onClick={() => setSelectedFileName(fileName)}
                          aria-pressed={selectedFileNameText === fileName}
                          className={`flex w-full items-center gap-3 rounded px-2.5 py-1.5 text-left transition-colors ${selectedFileNameText === fileName ? 'bg-cyan-950 text-white shadow-[inset_3px_0_0_var(--forge-primary)]' : 'text-slate-400 hover:bg-slate-900 hover:text-white'}`}
                        >
                          <span className="min-w-0 flex-1 truncate font-mono text-[0.8125rem]">{fileName}</span>
                          <span className="text-xs text-slate-400 tabular">{String(content || '').split('\n').length}</span>
                        </button>
                      </li>
                    ))}
                    {!filteredFiles.length ? <li className="px-3 py-4 text-sm text-slate-400">No files match that search.</li> : null}
                  </ul>
                </div>
                <div className="min-w-0">
                  <div className="flex flex-col gap-3 border-b border-slate-800 bg-slate-900 px-4 py-2.5 sm:flex-row sm:items-center sm:justify-between">
                    <div className="min-w-0">
                      <p className="truncate font-mono text-sm font-semibold text-white">{selectedFileNameText || 'No file selected'}</p>
                      <p className="text-xs text-slate-400 tabular">{selectedFileContent.split('\n').length} lines</p>
                    </div>
                    <Button className="file-action shrink-0 self-start" size="sm" variant="ghost" icon={copiedFile === selectedFileNameText ? Check : Copy} onClick={() => copyCode(selectedFileNameText, selectedFileContent)}>
                      <span aria-live="polite">{copyLabel(selectedFileNameText, 'Copy code')}</span>
                    </Button>
                  </div>
                  <pre className="custom-scrollbar max-h-[520px] overflow-auto bg-slate-950 p-4 text-[0.8125rem] leading-6 text-slate-100"><code>{selectedFileContent}</code></pre>
                </div>
              </div>
            ) : null}
            {section === 'README' ? (
              <div className="overflow-hidden rounded-md border border-slate-800">
                <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800 px-4 py-2">
                  <p className="min-w-0 truncate font-mono text-sm font-semibold text-white">README.md</p>
                  <Button className="file-action" size="sm" variant="ghost" icon={copiedFile === 'README.md' ? Check : Copy} onClick={() => copyCode('README.md', project.files?.['README.md'])}>
                    <span aria-live="polite">{copyLabel('README.md', 'Copy code')}</span>
                  </Button>
                </div>
                <pre className="custom-scrollbar overflow-x-auto bg-slate-950 p-4 text-[0.8125rem] leading-6 text-slate-100">
                  <code>{project.files?.['README.md'] || 'README.md was not generated for this project.'}</code>
                </pre>
              </div>
            ) : null}
            {section === 'Downloads' ? (
              <ul className="divide-y divide-slate-800 rounded-md border border-slate-800">
                {[['zip', 'Download ZIP', 'Every generated file, in its folder layout.', Download], ['pdf', 'Download PDF', 'The plan, architecture and steps as a document.', FileText]].map(([format, label, text, Icon]) => (
                  <li key={format} className="flex flex-wrap items-center justify-between gap-3 px-4 py-3.5">
                    <div>
                      <p className="font-semibold text-white">{label}</p>
                      <p className="text-sm text-slate-400">{text} Downloaded {project.downloads?.[format] || 0} times.</p>
                    </div>
                    <Button variant="secondary" size="sm" icon={Icon} loading={downloadFormat === format} disabled={Boolean(downloadFormat)} onClick={() => download(format)}>
                      {format.toUpperCase()}
                    </Button>
                  </li>
                ))}
              </ul>
            ) : null}
          </div>
        </section>
      </div>
    </div>
  )
}
