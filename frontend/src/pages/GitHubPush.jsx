import { ArrowLeft, GitBranch } from 'lucide-react'
import { useCallback, useEffect, useState } from 'react'
import { Link, useLocation, useParams } from 'react-router-dom'
import { Button, ButtonLink } from '../components/ui/Button'
import { Card, CardContent } from '../components/ui/Card'
import { api, apiErrorMessage, unwrap } from '../services/api'

const fieldClass = 'min-w-0 w-full rounded-md border border-slate-700 bg-slate-950 px-3 py-2 text-slate-100'

function pushError(error, fallback) {
  if (error.response?.data?.error_code === 'GITHUB_CONNECTION_REQUIRED') {
    return <>Connect your GitHub account to continue. <Link to="/app/connect-github" className="underline">Connect GitHub</Link></>
  }
  return <>{apiErrorMessage(error, fallback)}</>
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
    if (!signal?.aborted) setMessage(pushError(error, 'Could not load GitHub branches.'))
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
  }

  async function push(event) {
    event.preventDefault()
    if (!canPush || pushing || loading) return
    setMessage('')
    setPushing(true)
    try {
      setResult(unwrap(await api.post(`${endpoint}/push-generated-files`, {
        github_repo_url: branchData.repo_url,
        branch_name: destination,
        ...(creating ? { new_branch_name: newName.trim() } : {}),
      })))
    } catch (error) {
      setMessage(pushError(error, 'Could not push the generated files.'))
    } finally {
      setPushing(false)
    }
  }

  if (result) {
    const branchPath = result.branch.split('/').map(encodeURIComponent).join('/')
    const target = <a className="underline" href={`${result.repo_url}/tree/${branchPath}`} target="_blank" rel="noreferrer">{result.repo_url.replace('https://github.com/', '')} on {result.branch}</a>
    return (
      <output className="block rounded-lg border border-emerald-500/30 bg-emerald-500/10 p-4 text-sm wrap-anywhere">
        {result.changed === false
          ? <>No changes: {target} already has these files, so nothing was committed.</>
          : <>Pushed {result.files_pushed} {result.files_pushed === 1 ? 'file' : 'files'} to {target}.</>}
        <p className="mt-2 text-slate-300">File push status is not CI status. GitHub runs workflows according to the repository’s triggers. <a className="underline" href={`${result.repo_url}/actions`} target="_blank" rel="noreferrer">View workflow runs on GitHub</a>.</p>
      </output>
    )
  }

  return (
    <div className="space-y-4">
      {!project.github_repo_url && (
        <form className="flex flex-wrap items-end gap-3" onSubmit={(event) => {
          event.preventDefault()
          if (repoInput.trim() && !loading && !pushing) void requestBranches(repoInput.trim())
        }}>
          <label className="grid min-w-0 flex-1 basis-64 gap-2 text-sm font-medium">
            <span>Existing GitHub repository URL</span>
            <input type="url" name="github_repo_url" required maxLength={500} className={fieldClass} placeholder="https://github.com/owner/repo" value={repoInput} onChange={changeRepository} disabled={loading || pushing} />
          </label>
          <Button type="submit" variant="secondary" loading={loading && !branchData} disabled={loading || pushing}>Load branches</Button>
        </form>
      )}
      {loading && !branchData && <output className="block text-sm text-slate-400">Loading branches from GitHub…</output>}
      {message && <p role="alert" className="rounded-md border border-rose-500/30 bg-rose-500/10 p-3 text-sm">{message}</p>}
      {!loading && !branchData && project.github_repo_url && (
        <Button variant="secondary" onClick={() => requestBranches(project.github_repo_url)}>Retry loading branches</Button>
      )}
      {branchData && (
        <form onSubmit={push}>
          <fieldset disabled={pushing} className="min-w-0 space-y-4">
            {!project.github_repo_url && <p className="text-sm wrap-anywhere">Branches for {branchData.repo_url.replace('https://github.com/', '')}</p>}
            {branches.length ? (
              <>
                <label className="grid min-w-0 gap-2 text-sm font-medium">
                  <span>Target branch</span>
                  <select name="target_branch" required value={selection} className={fieldClass} onChange={(event) => {
                    setSelection(event.target.value)
                    setMessage('')
                  }}>
                    <option value="" disabled>Choose a branch</option>
                    {branches.map(branch => <option key={branch} value={`branch:${branch}`}>{branch}{branch === project.branch_name ? ' (project branch)' : ''}</option>)}
                    <option value="new">Create a new branch…</option>
                  </select>
                </label>
                {creating && (
                  <div className="grid min-w-0 gap-4 sm:grid-cols-2">
                    <label className="grid min-w-0 gap-2 text-sm font-medium">
                      <span>New branch name</span>
                      <input name="new_branch_name" required maxLength={255} value={newName} onChange={event => setNewName(event.target.value)} placeholder="opsforge/generated-files" className={fieldClass} />
                    </label>
                    <label className="grid min-w-0 gap-2 text-sm font-medium">
                      <span>Base branch</span>
                      <select name="base_branch" required value={base} onChange={event => setBase(event.target.value)} className={fieldClass}>
                        <option value="" disabled>Choose a base branch</option>
                        {branches.map(branch => <option key={branch} value={branch}>{branch}</option>)}
                      </select>
                    </label>
                  </div>
                )}
              </>
            ) : <p className="text-sm text-slate-400">Create an initial commit on GitHub to make a branch available.</p>}
            {branchData.next_page && (
              <Button type="button" size="sm" variant="secondary" loading={loading} onClick={() => requestBranches(branchData.repo_url, branchData.next_page)}>Load more branches</Button>
            )}
            {branches.length > 0 && <div><Button icon={GitBranch} type="submit" loading={pushing} disabled={!canPush || loading}>{creating ? 'Create branch and push' : 'Push files'}</Button></div>}
          </fieldset>
        </form>
      )}
    </div>
  )
}

export default function GitHubPush() {
  const { projectId } = useParams()
  const location = useLocation()
  const endpoint = `/projects/${projectId}/github`
  const [project, setProject] = useState(null)
  const [loadError, setLoadError] = useState('')

  useEffect(() => {
    const controller = new AbortController()
    api.get(`${endpoint}/push-target`, { signal: controller.signal })
      .then(response => { if (!controller.signal.aborted) setProject(unwrap(response)) })
      .catch(error => {
        if (!controller.signal.aborted) setLoadError(apiErrorMessage(error, 'Could not open the GitHub push page.'))
      })
    return () => controller.abort()
  }, [endpoint])

  return (
    <div className="mx-auto min-w-0 max-w-3xl">
      <header className="page-intro">
        <div className="min-w-0">
          <h1 className="page-title">Push to GitHub</h1>
          {project && <p className="page-description wrap-anywhere">{project.project_name}</p>}
        </div>
        <ButtonLink to={location.state?.from || '/app/projects'} variant="secondary" icon={ArrowLeft}>Back</ButtonLink>
      </header>
      <Card>
        <CardContent className="min-w-0 space-y-5 p-4 sm:p-6">
          {loadError && <p role="alert">{loadError}</p>}
          {!project && !loadError && <output className="block text-sm text-slate-400">Loading project…</output>}
          {project && (
            <>
              <dl className="grid grid-cols-2 gap-4 text-sm">
                <div><dt className="text-slate-400">Environment</dt><dd className="mt-1 font-medium">{project.environment}</dd></div>
                <div><dt className="text-slate-400">Generated files</dt><dd className="mt-1 font-medium">{project.file_count}</dd></div>
                {project.github_repo_url && (
                  <div className="col-span-2 min-w-0">
                    <dt className="text-slate-400">Repository</dt>
                    <dd className="mt-1 wrap-anywhere">{project.github_repo_url.replace('https://github.com/', '')}</dd>
                  </div>
                )}
              </dl>
              {project.file_count ? <PushDestination key={endpoint} endpoint={endpoint} project={project} /> : (
                <output className="block text-sm text-slate-400">Generate project files before pushing.</output>
              )}
            </>
          )}
        </CardContent>
      </Card>
    </div>
  )
}
