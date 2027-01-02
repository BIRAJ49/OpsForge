import { ArrowLeft, GitBranch } from 'lucide-react'
import { useCallback, useEffect, useState } from 'react'
import { Link, useLocation, useParams } from 'react-router-dom'
import { githubProblem } from '../components/githubProblem'
import { Button, ButtonLink } from '../components/ui/Button'
import { Card, CardContent } from '../components/ui/Card'
import { Field } from '../components/ui/Field'
import { Notice } from '../components/ui/Notice'
import { PanelError, PanelLoading } from '../components/ui/PanelState'
import { useLoad } from '../hooks/useLoad'
import { api, unwrap } from '../services/api'
import { counted, environmentLabel, repositoryName } from '../utils/format'
import { canDeploy } from '../utils/projects'

function branchPath(branch) {
  return branch.split('/').map((part) => encodeURIComponent(part)).join('/')
}

/** GitHub builds and publishes the app only from the default branch. */
function OtherBranch({ repository, branch, main }) {
  return (
    <p className="text-sm leading-6 text-slate-400">
      The app is only published from {main}, so these files do nothing there yet. <a className="text-link" href={`${repository}/compare/${branchPath(main)}...${branchPath(branch)}?expand=1`} target="_blank" rel="noreferrer">Open a pull request on GitHub</a> and merge it when you are happy with them.
    </p>
  )
}

function Pushed({ result, project, onAgain }) {
  const { repo_url: repository, branch, default_branch: main } = result
  const target = <a className="text-link" href={`${repository}/tree/${branchPath(branch)}`} target="_blank" rel="noreferrer">{repositoryName(repository)} on {branch}</a>
  return (
    <div className="grid gap-4">
      <Notice tone="success">
        {result.changed === false
          ? <>No changes: {target} already has these files, so nothing was committed.</>
          : <>Pushed {counted(result.files_pushed, 'file')} to {target}.</>}
      </Notice>
      {main && main !== branch && <OtherBranch repository={repository} branch={branch} main={main} />}
      <p className="text-sm leading-6 text-slate-400">
        If the repository has a workflow, GitHub starts it on its own. <a className="text-link" href={`${repository}/actions`} target="_blank" rel="noreferrer">See the workflow runs on GitHub</a>
      </p>
      <div className="flex flex-wrap gap-2">
        {canDeploy(project) && <ButtonLink to={`/app/gitops?project=${project.project_id}`} variant="secondary">Continue in GitOps</ButtonLink>}
        <Button variant="ghost" onClick={onAgain}>Push to another branch</Button>
      </div>
    </div>
  )
}

/** Files that somebody else wrote, or changed since the last push. */
function FilesInTheWay({ paths, branch, pushing, onReplace, onNewBranch }) {
  const files = paths.length === 1 ? 'this file' : `these ${paths.length} files`
  return (
    <div className="grid gap-3">
      <Notice tone="warning">Nothing was pushed yet. The branch {branch} has another version of {files}:</Notice>
      <ul className="grid gap-1 font-mono text-sm wrap-anywhere">{paths.map((path) => <li key={path}>{path}</li>)}</ul>
      <p className="text-sm leading-6 text-slate-400">A push replaces {paths.length === 1 ? 'it' : 'them'}. What was there stays in the Git history. To compare first, push to a new branch.</p>
      <div className="flex flex-wrap gap-2">
        <Button type="button" icon={GitBranch} loading={pushing} onClick={onReplace}>Replace and push</Button>
        <Button type="button" variant="secondary" disabled={pushing} onClick={onNewBranch}>Push to a new branch</Button>
      </div>
    </div>
  )
}

function PushDestination({ endpoint, project }) {
  const [repoInput, setRepoInput] = useState('')
  const [branchData, setBranchData] = useState(null)
  const [selection, setSelection] = useState('')
  const [base, setBase] = useState('')
  const [newName, setNewName] = useState('')
  const [loading, setLoading] = useState(Boolean(project.github_repo_url))
  const [pushing, setPushing] = useState(false)
  const [message, setMessage] = useState('')
  const [inTheWay, setInTheWay] = useState([])
  const [result, setResult] = useState(null)
  const branches = branchData?.branches ?? []
  const creating = selection === 'new'
  const destination = creating ? base : selection.slice('branch:'.length)
  const canPush = branches.includes(destination) && (!creating || Boolean(newName.trim()))

  const loadBranches = useCallback((repository, page, signal) => api.get(`${endpoint}/branches`, {
    params: { github_repo_url: repository, page }, signal,
  }).then(response => {
    if (signal?.aborted) return
    const data = unwrap(response)
    setBranchData(previous => page === 1 ? data : {
      ...data,
      branches: [...new Set([...previous.branches, ...data.branches])],
    })
  }).catch(error => {
    if (!signal?.aborted) setMessage(githubProblem(error, 'The branches could not be loaded. Try again in a moment.'))
  }).finally(() => {
    if (!signal?.aborted) setLoading(false)
  }), [endpoint])

  useEffect(() => {
    if (!project.github_repo_url) return
    const controller = new AbortController()
    void loadBranches(project.github_repo_url, 1, controller.signal)
    return () => controller.abort()
  }, [loadBranches, project.github_repo_url])

  function requestBranches(repository, page = 1) {
    setLoading(true)
    setMessage('')
    return loadBranches(repository, page)
  }

  function changeRepository(event) {
    setRepoInput(event.target.value)
    setBranchData(null)
    setSelection('')
    setBase('')
    setNewName('')
    setMessage('')
    setInTheWay([])
  }

  function changeBranch(next, from = base) {
    setSelection(next)
    setBase(from)
    setMessage('')
    setInTheWay([])
  }

  async function push(replaced = []) {
    if (!canPush || pushing || loading) return
    setMessage('')
    setPushing(true)
    try {
      setResult(unwrap(await api.post(`${endpoint}/push-generated-files`, {
        github_repo_url: branchData.repo_url,
        branch_name: destination,
        ...(creating ? { new_branch_name: newName.trim() } : {}),
        ...(replaced.length ? { replace_files: replaced } : {}),
      })))
      setInTheWay([])
    } catch (error) {
      const { error_code: code, data } = error.response?.data ?? {}
      if (code === 'GITHUB_FILES_EXIST') setInTheWay(data.files)
      else setMessage(githubProblem(error, 'The files could not be pushed. Try again in a moment.'))
    } finally {
      setPushing(false)
    }
  }

  if (result) return <Pushed result={result} project={project} onAgain={() => setResult(null)} />

  return (
    <div className="space-y-4">
      {!project.github_repo_url && (
        <form className="flex flex-wrap items-end gap-3" onSubmit={(event) => {
          event.preventDefault()
          if (repoInput.trim() && !loading && !pushing) void requestBranches(repoInput.trim())
        }}>
          <div className="min-w-0 flex-1 basis-64">
            <Field id="push-repository" label="Repository address">
              <input id="push-repository" type="url" name="github_repo_url" required maxLength={500} className="forge-field" placeholder="https://github.com/owner/repo" value={repoInput} onChange={changeRepository} disabled={loading || pushing} />
            </Field>
          </div>
          <Button type="submit" variant="secondary" loading={loading && !branchData} disabled={pushing}>Load branches</Button>
        </form>
      )}
      {loading && !branchData && <output className="block text-sm text-slate-400">Loading branches from GitHub…</output>}
      {message && <Notice tone="error">{message}</Notice>}
      {!loading && !branchData && project.github_repo_url && (
        <Button variant="secondary" onClick={() => requestBranches(project.github_repo_url)}>Retry loading branches</Button>
      )}
      {branchData && (
        <form onSubmit={(event) => {
          event.preventDefault()
          void push()
        }}>
          <fieldset disabled={pushing} className="min-w-0 space-y-4">
            {!project.github_repo_url && <p className="text-sm wrap-anywhere">Branches of {repositoryName(branchData.repo_url)}</p>}
            {branches.length ? (
              <>
                <Field id="push-branch" label="Target branch">
                  <select id="push-branch" name="target_branch" required value={selection} className="forge-field" onChange={(event) => changeBranch(event.target.value)}>
                    <option value="" disabled>Choose a branch</option>
                    {branches.map(branch => <option key={branch} value={`branch:${branch}`}>{branch}{branch === project.branch_name ? ' (project branch)' : ''}</option>)}
                    <option value="new">Create a new branch…</option>
                  </select>
                </Field>
                {creating && (
                  <div className="grid min-w-0 gap-4 sm:grid-cols-2">
                    <Field id="push-new-branch" label="New branch name">
                      <input id="push-new-branch" name="new_branch_name" required maxLength={255} value={newName} onChange={event => setNewName(event.target.value)} placeholder="opsforge/generated-files" className="forge-field" />
                    </Field>
                    <Field id="push-base" label="Start it from">
                      <select id="push-base" name="base_branch" required value={base} onChange={event => setBase(event.target.value)} className="forge-field">
                        <option value="" disabled>Choose a branch</option>
                        {branches.map(branch => <option key={branch} value={branch}>{branch}</option>)}
                      </select>
                    </Field>
                  </div>
                )}
              </>
            ) : <p className="text-sm text-slate-400">This repository is empty. Make a first commit on GitHub, then load the branches again.</p>}
            {branchData.next_page && (
              <Button type="button" size="sm" variant="secondary" loading={loading} onClick={() => requestBranches(branchData.repo_url, branchData.next_page)}>Load more branches</Button>
            )}
            {inTheWay.length > 0 && <FilesInTheWay paths={inTheWay} branch={destination} pushing={pushing} onReplace={() => push(inTheWay)} onNewBranch={() => changeBranch('new', destination)} />}
            {branches.length > 0 && !inTheWay.length && <div><Button icon={GitBranch} type="submit" loading={pushing} disabled={!canPush || loading}>{creating ? 'Create branch and push' : 'Push files'}</Button></div>}
          </fieldset>
        </form>
      )}
    </div>
  )
}

function ConnectFirst() {
  const { pathname } = useLocation()
  return (
    <div className="grid justify-items-start gap-4">
      <p className="text-sm leading-6 text-slate-400">Connect your GitHub account first. OpsForge needs it to list the branches and to commit the files.</p>
      <ButtonLink to="/app/connect-github" state={{ from: pathname }} icon={GitBranch}>Connect GitHub</ButtonLink>
    </div>
  )
}

function Destination({ endpoint, project }) {
  if (!project.file_count) return <p className="text-sm text-slate-400">There is nothing to push yet. Generate the project files first.</p>
  if (!project.connected) return <ConnectFirst />
  return <PushDestination key={endpoint} endpoint={endpoint} project={project} />
}

function Target({ endpoint, project }) {
  return (
    <>
      <dl className="flex flex-wrap gap-x-10 gap-y-4 text-sm">
        {project.github_repo_url && <div className="min-w-0"><dt className="text-slate-400">Repository</dt><dd className="mt-1 font-medium wrap-anywhere">{repositoryName(project.github_repo_url)}</dd></div>}
        <div><dt className="text-slate-400">Environment</dt><dd className="mt-1 font-medium">{environmentLabel(project.environment)}</dd></div>
        <div><dt className="text-slate-400">Generated files</dt><dd className="mt-1 font-medium tabular">{project.file_count}</dd></div>
      </dl>
      <Destination endpoint={endpoint} project={project} />
    </>
  )
}

/** What would be pushed, and whether GitHub is connected. If that is not known, the list of branches will tell. */
async function loadTarget(projectId) {
  const [target, github] = await Promise.all([
    api.get(`/projects/${projectId}/github/push-target`),
    api.get('/integrations/github/status').catch(() => null),
  ])
  return { ...unwrap(target), project_id: projectId, connected: !github || unwrap(github).status === 'configured' }
}

export default function GitHubPush() {
  const { projectId } = useParams()
  const { state } = useLocation()
  const endpoint = `/projects/${projectId}/github`
  const request = useCallback(() => loadTarget(projectId), [projectId])
  const { data: project, loading, problem, retry } = useLoad(request, 'The project could not be loaded. Check your connection, then try again.')

  return (
    <div className="mx-auto min-w-0 max-w-3xl">
      <header className="page-intro">
        <div className="min-w-0">
          <Link to={state?.from || '/app/projects'} className="back-link"><ArrowLeft size={16} aria-hidden="true" />Back</Link>
          <h1 className="page-title">Push to GitHub</h1>
          <p className="page-description wrap-anywhere">{project ? `Commit the generated files of ${project.project_name} to a branch you choose.` : 'Commit the generated files to a branch you choose.'}</p>
        </div>
      </header>
      {problem ? <PanelError onRetry={retry}>{problem}</PanelError> : (
        <Card>
          {loading && <PanelLoading label="Loading project…" />}
          {project && <CardContent className="grid min-w-0 gap-6 p-4 sm:p-6"><Target endpoint={endpoint} project={project} /></CardContent>}
        </Card>
      )}
    </div>
  )
}
