import axios from 'axios'
import { renewLogin } from './renewLogin'

export const API_BASE_URL = import.meta.env.VITE_API_URL || 'http://localhost:8000/api'

export const api = axios.create({
  baseURL: API_BASE_URL,
  headers: {
    'Content-Type': 'application/json',
  },
})

/** Reports loading to the line at the top of the window. An action like sending or saving shows its own progress
 * where it was started, and a request with `quiet` refreshes data that is already on the page. */
function report(event, config) {
  const method = config?.method ?? 'get'
  if (method === 'get' && !config?.quiet) window.dispatchEvent(new CustomEvent(event))
}

api.interceptors.request.use((config) => {
  const token = localStorage.getItem('opsforge_access_token')
  if (token) {
    config.headers.Authorization = `Bearer ${token}`
  }
  report('opsforge:api-start', config)
  return config
})

// These answer 401 for what was sent to them, not because the login ran out.
const loginRequests = new Set(['/auth/login', '/auth/refresh'])

function loginRefused({ config, response }) {
  return response?.status === 401 && !loginRequests.has(config.url) && Boolean(localStorage.getItem('opsforge_access_token'))
}

async function askForTokens(refreshToken) {
  return unwrap(await api.post('/auth/refresh', { refresh_token: refreshToken }, { timeout: 15000 }))
}

/** Access tokens are short-lived. Get a new one and send the request again; only without one the session has ended. */
async function sendAgain(error) {
  const { config } = error
  try {
    const refusedToken = config.headers.Authorization?.replace('Bearer ', '')
    if (!config.sentAgain && await renewLogin(refusedToken, askForTokens)) return api({ ...config, sentAgain: true })
  } catch (problem) {
    // A server that cannot be reached does not end the session.
    if (problem.response?.status !== 401) throw problem
  }
  if (localStorage.getItem('opsforge_access_token')) window.dispatchEvent(new CustomEvent('opsforge:session-ended'))
  throw error
}

api.interceptors.response.use(
  (response) => {
    report('opsforge:api-end', response.config)
    return response
  },
  (error) => {
    report('opsforge:api-end', error.config)
    return loginRefused(error) ? sendAgain(error) : Promise.reject(error)
  },
)

export function unwrap(response) {
  return response.data?.data ?? response.data
}

const publicErrors = new Map([
  ['EMAIL_VERIFICATION_REQUIRED', 'Email verification required'],
  ['VALIDATION_ERROR', 'Check the information you entered.'],
  ['UNAUTHORIZED', 'Authentication required.'],
  ['FORBIDDEN', 'Access denied.'],
  ['NOT_FOUND', 'This does not exist any more, or it belongs to another account.'],
  ['CONFLICT', 'Something changed in the meantime. Reload the page, then try again.'],
  ['RATE_LIMITED', 'Too many requests. Try again later.'],
  ['REQUEST_TIMEOUT', 'The upload stopped or was too slow. Check your connection, then try again.'],
  ['OPSMIND_BUSY', 'OpsMind is still answering other questions. Try again in a moment.'],
  ['PAYLOAD_TOO_LARGE', 'The upload is too large.'],
  ['UPLOAD_BUSY', 'Another upload is still being read. Try again in a moment.'],
  ['PROJECT_LIMIT', 'Your account has no room for another project. Delete one that you no longer need, then try again.'],
  ['GUEST_LIMIT', 'You have used all guest generations. Create an account or log in to go on.'],
  ['INCIDENT_LIMIT', 'Your account has no room for another incident.'],
  ['INVALID_UPLOAD', 'This ZIP could not be read. Check that it opens on your computer, contains your source code and is smaller than 50 MB.'],
  ['ANALYSIS_BUSY', 'OpsForge is still reading another project. Try again in a minute.'],
  ['ANALYSIS_TOO_LARGE', 'This code is too large to read. Leave out folders that are not source code, then try again.'],
  ['ZIP_ENCRYPTED', 'This ZIP is protected with a password. Create it again without one, then upload it.'],
  ['ANALYSIS_FAILED', 'Your files arrived, but the analysis did not finish. Try again in a moment.'],
  ['STACK_NOT_SUPPORTED', 'OpsForge has no template for this project, so there are no files to generate.'],
  ['SETUP_FOLDER_INVALID', 'Check the folder. It starts at the top of your repository, such as apps/web, and can have letters, digits, spaces and . _ - @ + ( ).'],
  ['SETUP_VARIABLE_INVALID', 'Check the environment variables. A name can only have letters, digits and _ . -'],
  ['GITHUB_IMPORT_FAILED', 'The repository could not be imported. Check its address and branch. For a private repository, connect GitHub first.'],
  ['GITHUB_IMPORT_BRANCH_NOT_FOUND', 'This repository has no branch with that name. Check the spelling, or leave the field empty for the default branch.'],
  ['SERVICE_UNAVAILABLE', 'Service temporarily unavailable.'],
  ['UPSTREAM_FAILURE', 'An external service failed.'],
  ['UPSTREAM_TIMEOUT', 'An external service timed out.'],
  ['GATEWAY_ERROR', 'The server is busy or took too long to respond. Try again in a moment.'],
  ['INTERNAL_SERVER_ERROR', 'Something went wrong on the server. Try again in a moment.'],
  ['GITHUB_CONNECTION_REQUIRED', 'Connect your GitHub account to continue.'],
  ['GITHUB_BUSY', 'GitHub allows no more requests for now. Try again in an hour. With your own GitHub account connected, you do not share the limit with others.'],
  ['GITHUB_PUSH_RUNNING', 'Another push of this project is still running. Try again when it has finished.'],
  ['NO_GENERATED_FILES', 'Generate the files of this project first.'],
  ['GITHUB_NO_GENERATED_FILES', 'Generate project files before pushing.'],
  ['GITHUB_REPO_REQUIRED', 'Enter an existing GitHub repository URL.'],
  ['GITHUB_REPO_INVALID', 'Enter a URL like https://github.com/owner/repo.'],
  ['GITHUB_REPO_MISMATCH', 'This project is already linked to a different repository.'],
  ['GITHUB_BRANCHES_UNAVAILABLE', 'Check that the repository exists and your GitHub account can read its branches.'],
  ['GITHUB_BRANCH_REQUIRED', 'Open the push page and select a GitHub branch first.'],
  ['GITHUB_BRANCH_INVALID', 'Enter a valid GitHub branch name.'],
  ['GITHUB_BRANCH_NOT_FOUND', 'Check that the target or base branch exists in the linked GitHub repository.'],
  ['GITHUB_BRANCH_EXISTS', 'That branch already exists. Choose it as an existing branch or enter a different name.'],
  ['GITHUB_WRITE_ACCESS_MISSING', 'Your GitHub account can read this repository but not change it. Ask its owner for write access. An archived repository has to be unarchived first.'],
  ['GITHUB_BRANCH_CREATE_REJECTED', 'GitHub rejected branch creation. Check repository permissions and branch rules.'],
  ['GITHUB_BRANCH_UPDATE_REJECTED', 'GitHub rejected the branch update. Check the branch permissions and try again.'],
  ['IMAGE_TAG_INVALID', 'Enter an image tag such as a commit SHA.'],
  ['GITOPS_MANIFESTS_NOT_FOUND', 'Push the generated Kubernetes files to the repository first.'],
  ['GITOPS_REGISTRATION_REQUIRED', 'Register this project on the GitOps page first.'],
  ['GITOPS_NOT_READY', 'Argo CD is not ready for this project. Check its status on the GitOps page.'],
  ['GITOPS_REPOSITORY_SHARED', 'Another registered application deploys from this repository.'],
  ['GITHUB_ACCESS_REJECTED', 'GitHub refused the request. Check your repository access and branch rules.'],
  ['APPLICATION_REGISTERED', 'An app is still registered with Argo CD and would keep running. Ask an admin to remove it there, then try again.'],
  ['GITHUB_REPO_CHANGED', 'This project is now linked to another repository. Check the pull request on GitHub.'],
  ['GIT_STATE_CHANGED', 'The repository changed in the meantime. Reload and try again.'],
  ['GIT_STATE_UNCHANGED', 'Git already has this value, so there is nothing to change.'],
  ['WORKLOAD_NOT_IN_GIT', 'That deployment is not in the k8s/ folder of the linked repository.'],
  ['AUTOSCALER_LIMIT', 'The autoscaler allows fewer replicas. Raise its maximum in Git first.'],
  ['MANIFEST_UNSUPPORTED', 'OpsForge cannot edit these manifests safely. Change them in GitHub.'],
  ['ACTION_ALREADY_HANDLED', 'This action was already handled. Reload the page to see the result.'],
  ['APPROVAL_REQUIRED', 'An admin must approve this production change first.'],
  ['HEALING_REQUEST_INCOMPLETE', 'This older request lacks details that are needed now. Create a new one.'],
  ['INCIDENT_TARGET_UNKNOWN', 'This incident does not name a deployment. Request the restart on the Healing actions page.'],
  ['ROLLBACK_UNAVAILABLE', 'Argo CD has not recorded an earlier version to restore.'],
  ['ROLLBACK_DISABLED', 'Rolling back is switched off on this server.'],
  ['POD_NOT_FOUND', 'That pod no longer exists. Reload the page.'],
  ['POD_WITHOUT_DEPLOYMENT', 'This pod does not belong to a deployment, so it cannot be restarted here.'],
  ['DEPLOYMENT_NOT_RUNNING', 'That deployment is not running in the project namespace.'],
  ['PASSWORD_TOO_COMMON', 'This password is one of those that are tried first. Choose another one.'],
  ['RESET_LINK_INVALID', 'This link was already used or has expired. Ask for a new one.'],
  ['WRONG_PASSWORD', 'That is not your current password.'],
  ['ADMIN_ACCOUNT', 'Admin accounts cannot be deleted here.'],
  ['SCANNER_UNAVAILABLE', 'Security scans are not available on this server.'],
  ['SCAN_RUNNING', 'Another scan is running. Try again when it has finished.'],
  ['SCAN_DISABLED', 'Security scans are switched off for this project.'],
  ['SCAN_FILES_REQUIRED', 'Generate deployment files for this project first.'],
  ['SCAN_SOURCE_REQUIRED', 'Link a GitHub repository to this project, or upload a ZIP of its code.'],
])

// Only the server knows which stack it has no template for, and what its limits are.
const explainedByServer = new Set(['STACK_NOT_SUPPORTED', 'CODE_TOO_LARGE', 'TOO_MANY_FILES'])

export function apiErrorMessage(error, fallback = 'Request failed') {
  const { error_code: code, message } = error?.response?.data || {}
  if (explainedByServer.has(code) && message) return message
  return publicErrors.get(code) || fallback
}

const unreachable = new Set(['SERVICE_UNAVAILABLE', 'UPSTREAM_FAILURE', 'UPSTREAM_TIMEOUT'])

/** OpsForge answered, but the service behind it did not. */
export function isUnreachable(error) {
  return unreachable.has(error?.response?.data?.error_code)
}

/** For live data from the cluster, where these codes mean that the cluster did not answer. */
export function clusterErrorMessage(error, fallback) {
  return isUnreachable(error)
    ? 'OpsForge cannot reach the cluster right now. Try again in a moment.'
    : apiErrorMessage(error, fallback)
}

export const projectAnalyzerApi = {
  /** `onProgress` gets the uploaded part as a number from 0 to 1. */
  uploadProject(formData, onProgress) {
    return api.post('/projects/upload', formData, {
      headers: { 'Content-Type': 'multipart/form-data' },
      onUploadProgress: ({ progress = 0 }) => onProgress(progress),
    })
  },
  importGithubProject(payload) {
    return api.post('/projects/import-from-github', payload)
  },
  /** Fetches the repository of the project from GitHub once more. */
  readRepositoryAgain(projectId) {
    return api.post(`/projects/${projectId}/analyze-github-repo`, {})
  },
  getProjectAnalysis(projectId) {
    return api.get(`/projects/${projectId}/analysis`)
  },
  updateProjectProfile(projectId, projectProfile) {
    return api.put(`/projects/${projectId}/analysis/profile`, { project_profile: projectProfile })
  },
  getAnalysisFiles(projectId) {
    return api.get(`/projects/${projectId}/analysis/files`)
  },
  getAnalysisGenerationOptions(projectId) {
    return api.get(`/projects/${projectId}/analysis/generate/options`)
  },
  generateFromAnalysis(projectId, payload = {}) {
    return api.post(`/projects/${projectId}/generate-from-analysis`, payload)
  },
  regenerateFile(projectId, filePath) {
    return api.post(`/projects/${projectId}/regenerate-file`, { file_path: filePath })
  },
  getGeneratedFiles(projectId) {
    return api.get(`/projects/${projectId}/generated-files`)
  },
}
