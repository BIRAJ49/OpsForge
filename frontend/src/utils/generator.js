import { api, unwrap } from '../services/api'
import { downloadBlob } from './download'
import { buildPdf } from './pdf'
import { DRAFT, GUEST_COUNT, GUEST_ID } from './tabStorage'
import { zipFiles } from './zip'

export const PROJECT_TYPES = [
  'Docker',
  'Kubernetes',
  'CI/CD',
  'Terraform',
  'AWS Deployment',
  'Monitoring',
  'Self-Healing DevOps',
]

export const DIFFICULTIES = ['Beginner', 'Intermediate', 'Advanced']

const TOOLS_BY_TYPE = {
  Docker: ['Docker', 'Docker Compose'],
  Kubernetes: ['Docker', 'Kubernetes'],
  'CI/CD': ['GitHub Actions', 'GHCR', 'Kubernetes'],
  Terraform: ['Terraform', 'AWS'],
  'AWS Deployment': ['Terraform', 'AWS', 'K3s'],
  Monitoring: ['Docker', 'Kubernetes'],
  'Self-Healing DevOps': ['Kubernetes', 'Argo CD'],
}

export const MAX_GUEST_PROJECTS = 3
const PROJECTS_KEY = 'opsforge_generated_projects'

let fallbackIdCounter = 0

function createLocalId() {
  if (globalThis.crypto?.randomUUID) {
    return globalThis.crypto.randomUUID()
  }
  const randomPart = globalThis.crypto?.getRandomValues
    ? Array.from(globalThis.crypto.getRandomValues(new Uint32Array(2)), (value) => value.toString(36)).join('')
    : (++fallbackIdCounter).toString(36)
  return `${Date.now().toString(36)}-${randomPart}`
}

/** A name for a file or a project. Titles without plain letters get the fallback. */
export function slugify(value, fallback = 'generated-project') {
  const slug = String(value || '')
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/(^-|-$)/g, '')
  return slug.length > 1 ? slug : fallback
}

export function getGuestId() {
  let guestId = localStorage.getItem(GUEST_ID)
  if (!guestId) {
    guestId = createLocalId()
    localStorage.setItem(GUEST_ID, guestId)
  }
  return guestId
}

export function getGuestCount() {
  return Number(localStorage.getItem(GUEST_COUNT) || 0)
}

/** The server counts. This copy only tells the page before the next try. */
function saveGuestCount(count) {
  localStorage.setItem(GUEST_COUNT, String(count))
}

export function guestLimitReached() {
  return getGuestCount() >= MAX_GUEST_PROJECTS
}

export function getProjects() {
  try {
    return JSON.parse(localStorage.getItem(PROJECTS_KEY) || '[]')
  } catch {
    return []
  }
}

/** The browser refuses to keep more for this site. */
export class StorageFull extends Error {
  message = 'This browser has no room left for the files. Delete the data that it keeps for this site, or log in to save projects in your account.'
}

export function saveProject(project) {
  const projects = getProjects()
  const existingIndex = projects.findIndex((item) => item.id === project.id)
  if (existingIndex >= 0) {
    projects[existingIndex] = project
  } else {
    projects.unshift(project)
  }
  try {
    localStorage.setItem(PROJECTS_KEY, JSON.stringify(projects))
  } catch (error) {
    throw new StorageFull('', { cause: error })
  }
  return project
}

const serverIdOf = (project) => project.backendProjectId || project.backendId

/** Removes the copy in this browser of a project that is no longer in the account. */
export function forgetProject(serverId) {
  localStorage.setItem(PROJECTS_KEY, JSON.stringify(getProjects().filter((project) => serverIdOf(project) !== serverId)))
}

export function projectsForUser(user) {
  return getProjects().filter((project) => {
    if (!user) return project.owner === 'guest'
    return project.owner === user.email
  })
}

export const draftText = () => sessionStorage.getItem(DRAFT)

/** What was entered on the generator page and is not generated yet, for as long as this tab is open. */
export function readDraft() {
  const text = draftText()
  try {
    return { ...JSON.parse(text) }
  } catch {
    // Before the other choices were kept, a draft was only the text.
    return { requirement: text }
  }
}

export function saveDraft(draft) {
  sessionStorage.setItem(DRAFT, JSON.stringify(draft))
}

/** Forgets the draft that was generated, but not one that was entered while that took its time. */
export function clearDraft(generated) {
  if (draftText() === generated) sessionStorage.removeItem(DRAFT)
}

const withoutText = (projectType) => `Generated from the ${projectType} template.`

/** Enters a project of this browser on the generator page again, to generate it in an account. */
export function draftAgain({ requirement, projectType, difficulty, generationMode }) {
  const text = requirement === withoutText(projectType) ? '' : requirement
  saveDraft({ requirement: text, projectType, difficulty, generationMode, again: true })
}

/** Words as a title. Names such as FastAPI keep their capital letters. */
function titleOf(text) {
  return text
    .replace(/\b(with|using|for|that|which)\b.*$/i, '')
    .trim()
    .split(/\s+/)
    .slice(0, 7)
    .map((word) => word.charAt(0).toUpperCase() + word.slice(1))
    .join(' ')
}

function inferTitle(description, projectType) {
  const text = description.trim()
  const quoted = /(?:called|named)\s+["'“‘]([^"'”’]{2,40})["'”’]/i.exec(text)?.[1]
  if (quoted) return quoted.trim()
  const named = /(?:called|named)\s+([a-z0-9][a-z0-9\s-]{2,40})/i.exec(text)?.[1]
  const built = /(?:build|create|generate|make)\s+(?:an?\s+)?([^,.]{8,55})/i.exec(text)?.[1]
  return titleOf(named || '') || titleOf(built || '') || `${projectType} Project`
}

/* What a description is about. The first match counts. */
const TYPE_WORDS = [
  ['AWS Deployment', ['terraform', 'ec2', 'aws', 'vpc', 'iam']],
  ['Monitoring', ['monitoring', 'grafana', 'prometheus', 'alert', 'alerting']],
  ['Self-Healing DevOps', ['self healing', 'self-healing', 'auto heal', 'auto-heal', 'rollback']],
  ['Kubernetes', ['kubernetes', 'k8s', 'helm', 'ingress']],
  ['CI/CD', ['pipeline', 'ci/cd', 'github actions', 'deploy workflow']],
  ['Docker', ['docker', 'compose', 'container']],
]
const DIFFICULTY_WORDS = [
  ['Advanced', ['production', 'enterprise', 'multi environment', 'multi-environment', 'advanced', 'scalable']],
  ['Beginner', ['simple', 'basic', 'starter', 'beginner']],
]

function inferBlueprint(description, selectedProjectType, selectedDifficulty) {
  const text = description.toLowerCase()
  // Whole words only: "therapist" is no API, and "laws" are no AWS.
  const has = (...words) => new RegExp(String.raw`\b(?:${words.join('|')})(?:s|d|ized)?\b`).test(text)
  const firstNamed = (choices) => choices.find(([, words]) => has(...words))?.[0]
  const projectType = firstNamed(TYPE_WORDS) || selectedProjectType
  const difficulty = firstNamed(DIFFICULTY_WORDS) || selectedDifficulty

  const tools = [
    has('react', 'reactjs', 'frontend', 'dashboard') && 'React',
    has('fastapi', 'api', 'backend') && 'FastAPI',
    has('postgres', 'postgresql', 'database', 'sql') && 'PostgreSQL',
    has('redis', 'cache', 'caching', 'queue') && 'Redis',
    (projectType === 'Docker' || has('docker', 'container', 'compose')) && 'Docker',
    (projectType === 'Kubernetes' || has('kubernetes', 'k8s')) && 'Kubernetes',
    has('helm') && 'Helm',
    (projectType === 'CI/CD' || has('github', 'pipeline', 'ci/cd')) && 'GitHub Actions',
    (projectType === 'AWS Deployment' || has('aws', 'terraform')) && 'Terraform',
    has('monitoring', 'prometheus') && 'Prometheus',
    has('grafana') && 'Grafana',
    has('security', 'trivy', 'scan', 'scanner', 'scanning') && 'Trivy',
  ].filter(Boolean)

  return {
    title: inferTitle(description, projectType),
    projectType,
    difficulty,
    tools: tools.length ? tools : ['Docker'],
  }
}

function templateBlueprint(projectType, difficulty) {
  return {
    title: `${difficulty} ${projectType} Project`,
    projectType,
    difficulty,
    tools: TOOLS_BY_TYPE[projectType],
  }
}

/** What is known about a project before its files are made. */
export function planProject({ projectType, difficulty, requirement, user, generationMode = 'ai' }) {
  const template = generationMode === 'template'
  const blueprint = template ? templateBlueprint(projectType, difficulty) : inferBlueprint(requirement, projectType, difficulty)
  return {
    id: createLocalId(),
    owner: user?.email || 'guest',
    title: blueprint.title,
    projectType: blueprint.projectType,
    difficulty: blueprint.difficulty,
    generationMode,
    requirement: requirement || withoutText(blueprint.projectType),
    architecture: 'The application code, the files that run it and the files that deploy it are kept apart, so each can change on its own.',
    tools: blueprint.tools,
    steps: [
      'Read README.md. It says what the files expect from your code and what was assumed.',
      'Put your application into the folders named there.',
      'Try it on your own computer before you deploy it.',
      'Replace the example values, and keep passwords and keys out of Git.',
      'Push everything to your repository and deploy it.',
    ],
    files: {},
    downloads: { zip: 0, pdf: 0 },
    createdAt: new Date().toISOString(),
  }
}

/** Which files were chosen, as the server wants to know it. Without a template the description decides. */
export function fileChoice({ generationMode, projectType, difficulty }) {
  return { template: generationMode === 'template' ? projectType : null, depth: difficulty }
}

export function isGuestLimit(error) {
  return error.response?.data?.error_code === 'GUEST_LIMIT'
}

/** An earlier answer may have been lost, and then the server knows better that nothing is left. */
async function countedByServer(answer) {
  try {
    return await answer
  } catch (error) {
    if (isGuestLimit(error)) saveGuestCount(MAX_GUEST_PROJECTS)
    throw error
  }
}

/** The project of a visitor, with the files that the server made for it. */
export async function generateForVisitor(input) {
  const project = planProject(input)
  const made = unwrap(await countedByServer(api.post('/guest/generate', {
    name: project.title,
    description: input.requirement,
    ...fileChoice(project),
  }, { headers: { 'X-Guest-Id': getGuestId() } })))
  saveGuestCount(made.usage.count)
  return { ...project, files: made.files, features: made.features, tools: made.tools }
}

function paragraphs(text) {
  return String(text || '').split('\n').filter((line) => line.trim()).map((line) => ({ style: 'text', text: line }))
}

function chapter(heading, blocks) {
  return blocks.length ? [{ style: 'heading', text: heading }, ...blocks] : []
}

/** The plan of a project as a document: everything the result page tells, and the names of the files. */
function planDocument(project) {
  const { title, requirement, projectType, difficulty, architecture, features = [], tools = [], steps = [], files = {} } = project
  return buildPdf(title, [
    { style: 'title', text: title },
    ...paragraphs(requirement),
    { style: 'text', text: `Type: ${projectType}` },
    // Projects from before the choice was saved have none.
    ...paragraphs(difficulty && `Depth: ${difficulty}`),
    ...chapter('Features', features.map((text) => ({ style: 'text', text, mark: '•' }))),
    ...chapter('Architecture', paragraphs(architecture)),
    ...chapter('Tools', paragraphs(tools.join(', '))),
    ...chapter('Steps', steps.map((text, index) => ({ style: 'text', text, mark: `${index + 1}.` }))),
    ...chapter('Files', Object.keys(files).map((text) => ({ style: 'code', text }))),
  ])
}

async function requestDownload(project, format) {
  const serverId = serverIdOf(project)
  if (!serverId) return null
  try {
    const { data } = await api.get(`/projects/${serverId}/download/${format}`, { responseType: 'blob' })
    return data
  } catch {
    // The page has all files as well, so the download works without the server.
    return null
  }
}

export async function downloadProject(project, format) {
  const make = format === 'pdf' ? planDocument : ({ files = {} }) => zipFiles(Object.entries(files))
  const file = await requestDownload(project, format) ?? make(project)
  downloadBlob(file, `${slugify(project.title)}.${format}`)
  const updated = { ...project, downloads: { ...project.downloads, [format]: (project.downloads?.[format] || 0) + 1 } }
  // A project of an account stays on the server alone.
  if (!serverIdOf(project)) {
    try {
      saveProject(updated)
    } catch {
      // The file was downloaded. Only the count could not be kept.
    }
  }
  return updated
}
