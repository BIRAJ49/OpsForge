import { ArrowLeft, Files, RefreshCw, Rocket, UploadCloud } from 'lucide-react'
import { useCallback, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { ProjectPicker } from '../components/ProjectPicker'
import { Button, ButtonLink } from '../components/ui/Button'
import { Card, CardContent, CardHeader } from '../components/ui/Card'
import { DashboardMetric, StatStrip } from '../components/ui/DashboardPanels'
import { confirmAction } from '../components/ui/confirm'
import { Notice } from '../components/ui/Notice'
import { PanelError, PanelLoading, SkeletonText } from '../components/ui/PanelState'
import { Path } from '../components/ui/Path'
import { Table } from '../components/ui/Table'
import { useLoad } from '../hooks/useLoad'
import { useNavigateFromHere } from '../hooks/useNavigateFromHere'
import { api, apiErrorMessage, projectAnalyzerApi, unwrap } from '../services/api'
import { counted, projectTypeLabel } from '../utils/format'
import { loadProjects, projectHome } from '../utils/projects'
import { DetectedSetup } from './analysis/DetectedSetup'
import { FileSelection } from './analysis/FileSelection'
import { filesInRepository, recommendedFiles, updatedChoice } from './analysis/setup'
import './analysis/analysis.css'

const loadProblem = 'The analysis could not be loaded. Check your connection, then try again.'

async function loadAnalyzedProjects() {
  return (await loadProjects()).filter(({ has_analysis: analyzed }) => analyzed !== false)
}

/** Only projects from a repository have an analysis. For the others, `analysis` is null. */
async function loadAnalysis(projectId) {
  const [project, analysis] = await Promise.all([
    api.get(`/projects/${projectId}`).then(unwrap),
    projectAnalyzerApi.getProjectAnalysis(projectId).then(unwrap).catch((error) => {
      if (error.response?.status === 404) return null
      throw error
    }),
  ])
  if (!analysis) return { project, analysis }
  const [files, options, generated] = await Promise.all([
    projectAnalyzerApi.getAnalysisFiles(projectId).then(unwrap),
    projectAnalyzerApi.getAnalysisGenerationOptions(projectId).then(unwrap),
    projectAnalyzerApi.getGeneratedFiles(projectId).then(unwrap),
  ])
  return { project, analysis, files, options, generated }
}

function ChooseAnalysis() {
  const projects = useLoad(loadAnalyzedProjects, 'Your projects could not be loaded. Check your connection, then try again.')
  return (
    <>
      <header className="page-intro">
        <div>
          <h1 className="page-title">Project analysis</h1>
          <p className="page-description">What OpsForge read from your repositories, and the files it can write for them.</p>
        </div>
        <ButtonLink to="/app/upload-project" icon={UploadCloud}>Upload repository</ButtonLink>
      </header>
      <ProjectPicker
        {...projects} linkTo={projectHome}
        empty={<p className="ruled-panel-empty">No repository analyzed yet. Upload a ZIP or import one from GitHub to start.</p>}
      />
    </>
  )
}

function NoAnalysis({ project }) {
  return (
    <div className="ruled-panel ruled-panel-empty">
      <p>This project was generated from a description, so there is no repository to analyze.</p>
      <div className="flex flex-wrap gap-2">
        <ButtonLink to={projectHome({ ...project, has_analysis: false })} size="sm">Open project</ButtonLink>
        <ButtonLink to="/app/upload-project" size="sm" variant="secondary">Upload repository</ButtonLink>
      </div>
    </div>
  )
}

function TextList({ title, values, empty }) {
  return (
    <Card>
      <CardHeader title={title} />
      <CardContent>
        {values?.length
          ? <ul className="analysis-list">{values.map((value) => <li key={value}>{value}</li>)}</ul>
          : <p className="text-sm text-slate-400">{empty}</p>}
      </CardContent>
    </Card>
  )
}

const fileColumns = [
  { key: 'file_path', header: 'Path', render: (file) => <span className="font-mono text-slate-100"><Path>{file.file_path}</Path></span> },
  { key: 'language', header: 'Language' },
  { key: 'summary', header: 'Purpose' },
]

function packageManagers(analysis, profile) {
  const used = [profile?.frontend, profile?.backend].filter((part) => part?.enabled && part.package_manager)
  const names = new Set(used.map((part) => part.package_manager))
  return Array.from(names).join(' and ') || analysis.package_manager || 'Not detected'
}

function Figures({ analysis, profile }) {
  const level = profile?.confidence
  return (
    <StatStrip label="Analysis summary">
      <DashboardMetric label="Type" value={projectTypeLabel(analysis.detected_project_type)} detail={analysis.detected_stack?.join(', ')} />
      <DashboardMetric label="Package manager" value={packageManagers(analysis, profile)} detail="Installs the dependencies" />
      <DashboardMetric label="Detection" value={level ? `${projectTypeLabel(level)} confidence` : 'Not rated'} detail={profile?.ai_assisted ? 'Rules, checked by AI' : 'Read by rules'} />
      <DashboardMetric label="Risk score" value={analysis.risk_score ?? '—'} detail="Of 100, lower is better" />
    </StatStrip>
  )
}

/** Messages for the parts of the project that OpsForge cannot write files for. */
function missingTemplates(details, options) {
  const parts = Object.entries(details.without_template || {})
  // Somebody can add a part by hand in the setup, and it then gets its files.
  return parts.filter(([part]) => !options.length || !details.project_profile?.[part]?.enabled).map(([, text]) => text)
}

function describeResult(details, missing) {
  if (!details.file_count) return 'How OpsForge would build and run this project.'
  const read = `OpsForge read ${counted(details.file_count, 'file')}`
  return missing.length ? `${read} of this project.` : `${read} and worked out how to build and run this project.`
}

function AnalysisHeader({ title, description, children }) {
  return (
    <header className="page-intro mb-0">
      <div>
        <Link to="/app/project-analysis" className="back-link"><ArrowLeft size={16} aria-hidden="true" />All analyses</Link>
        <h1 className="page-title">{title}</h1>
        {description && <p className="page-description">{description}</p>}
      </div>
      {children && <div className="page-actions">{children}</div>}
    </header>
  )
}

const readAgainQuestion = {
  title: 'Read the repository again?',
  text: 'OpsForge fetches the newest code from GitHub. Changes you made to the setup are replaced by what it finds. Generated files stay as they are.',
  action: 'Read again',
}

/** For a project whose code is on GitHub, where it may have changed since. */
function ReadAgain({ projectId, disabled, onRead, onProblem }) {
  const [reading, setReading] = useState(false)

  async function read() {
    if (!await confirmAction(readAgainQuestion)) return
    setReading(true)
    try {
      await projectAnalyzerApi.readRepositoryAgain(projectId)
      onRead()
    } catch (error) {
      onProblem({ tone: 'error', text: apiErrorMessage(error, 'The repository could not be read. Try again in a moment.') })
      setReading(false)
    }
  }

  return <Button variant="ghost" icon={RefreshCw} loading={reading} disabled={disabled} onClick={read}>Read again</Button>
}

function Analysis({ projectId, project, analysis, files, options, generated, note, onSaved, onRead }) {
  const navigate = useNavigateFromHere()
  const details = analysis.analysis_json || {}
  const existing = filesInRepository(details)
  const [selected, setSelected] = useState(() => recommendedFiles(options, existing))
  const [keep, setKeep] = useState(true)
  const [editing, setEditing] = useState(false)
  const [generating, setGenerating] = useState(false)
  const [message, setMessage] = useState(note)
  const profile = details.project_profile || null
  const count = selected.length
  const missing = missingTemplates(details, options)
  const earlier = new Set(generated.map(({ file_path: path }) => path))
  const others = options.filter(({ file_path: path }) => earlier.has(path) && !selected.includes(path)).length

  async function generate() {
    if (editing) {
      setMessage({ tone: 'warning', text: 'Save or cancel your changes to the setup first.' })
      return
    }
    setGenerating(true)
    setMessage({ tone: 'info', text: `Writing ${counted(count, 'file')}. This can take up to a minute.` })
    try {
      await projectAnalyzerApi.generateFromAnalysis(projectId, { selected_file_paths: selected, keep_other_files: keep, project_profile: profile })
      void navigate(`/app/generated-files?project=${projectId}`)
    } catch (error) {
      setMessage({ tone: 'error', text: apiErrorMessage(error, 'The files could not be generated. Try again in a moment.') })
      setGenerating(false)
    }
  }

  async function saveSetup(changed) {
    const saved = unwrap(await projectAnalyzerApi.updateProjectProfile(projectId, changed))
    // The folders decide which files are possible.
    const nextOptions = unwrap(await projectAnalyzerApi.getAnalysisGenerationOptions(projectId))
    onSaved({ analysis: saved, options: nextOptions })
    setSelected(updatedChoice(selected, options, nextOptions, existing))
    setEditing(false)
    setMessage({ tone: 'success', text: 'Setup saved. The files to generate are up to date with it.' })
  }

  const action = (
    <Button icon={Rocket} loading={generating} disabled={!count} onClick={generate}>
      {count ? `Generate ${counted(count, 'file')}` : 'Generate files'}
    </Button>
  )
  return (
    <>
      <AnalysisHeader title={project.name} description={describeResult(details, missing)}>
        {project.github_repo_url && <ReadAgain projectId={projectId} disabled={generating} onRead={onRead} onProblem={setMessage} />}
        <ButtonLink to={`/app/generated-files?project=${projectId}`} variant="secondary" icon={Files}>Generated files</ButtonLink>
        {action}
      </AnalysisHeader>
      {message && <Notice tone={message.tone} onClose={() => setMessage(null)}>{message.text}</Notice>}
      {missing.length > 0 && (
        <Notice tone="warning">
          {missing.join(' ')} {options.length ? 'The files below are for the rest of the project.' : 'There are no files to generate.'}
        </Notice>
      )}
      <Figures analysis={analysis} profile={profile} />
      {profile && <DetectedSetup profile={profile} backends={details.backends} strategy={analysis.recommended_deployment_strategy} editing={editing} onEdit={setEditing} onSave={saveSetup} />}
      <FileSelection
        options={options} selected={selected} existing={existing} onChange={setSelected}
        others={others} keep={keep} onKeep={setKeep} action={action}
      />
      <div className="analysis-lists">
        <TextList title="Warnings" values={analysis.security_warnings} empty="Nothing to warn about." />
        <TextList title="Next steps" values={details.recommended_next_steps} empty="No open steps." />
        <TextList title="Already in the repository" values={analysis.existing_devops_files} empty="No deployment files found." />
        <TextList title="Missing in the repository" values={analysis.missing_devops_files} empty="Nothing is missing." />
      </div>
      <Card>
        <CardHeader title="Files that decided the result" />
        <CardContent><Table label="Files that decided the result" columns={fileColumns} data={files} emptyMessage="No single file stood out." /></CardContent>
      </Card>
    </>
  )
}

function AnalysisLoading() {
  return (
    <>
      <AnalysisHeader title={<SkeletonText width="12rem" />} description={<SkeletonText width="24rem" />} />
      <StatStrip label="Analysis summary" loading>
        {['Type', 'Package manager', 'Detection', 'Risk score'].map((label) => <DashboardMetric key={label} label={label} detail="" loading />)}
      </StatStrip>
      <Card><PanelLoading label="Loading the analysis…" rows={6} /></Card>
    </>
  )
}

function ProjectResult({ projectId }) {
  const request = useCallback(() => loadAnalysis(projectId), [projectId])
  const { data, loading, problem, retry, update } = useLoad(request, loadProblem)
  const [note, setNote] = useState(null)

  function showNewAnalysis() {
    setNote({ tone: 'success', text: 'The repository was read again. This is what OpsForge found in it now.' })
    retry()
  }

  return (
    <div className="grid gap-6">
      {loading && <AnalysisLoading />}
      {problem && <><AnalysisHeader title="Project analysis" /><PanelError onRetry={retry}>{problem}</PanelError></>}
      {data && !data.analysis && <><AnalysisHeader title={data.project.name} /><NoAnalysis project={data.project} /></>}
      {data?.analysis && <Analysis projectId={projectId} {...data} note={note} onRead={showNewAnalysis} onSaved={(changed) => update((known) => ({ ...known, ...changed }))} />}
    </div>
  )
}

export default function ProjectAnalysis() {
  const { projectId } = useParams()
  return projectId ? <ProjectResult key={projectId} projectId={projectId} /> : <ChooseAnalysis />
}
