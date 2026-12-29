import { repositoryName } from './format'

const pullRequest = /^https:\/\/github\.com\/[\w.-]+\/[\w.-]+\/pull\/\d+$/

const repository = /^[\w.-]+\/[\w.-]+$/
const commit = /^[a-f0-9]{40}$/

/** Only link to GitHub pull requests, whatever a stored record contains. */
export function isPullRequestUrl(url) {
  return typeof url === 'string' && pullRequest.test(url)
}

export function pullRequestNumber(url) {
  return url.split('/').at(-1)
}

/** The page of a commit on GitHub, or null when the repository is somewhere else. */
export function commitUrl(repositoryUrl, sha) {
  const name = repositoryName(repositoryUrl || '')
  return repository.test(name) && commit.test(sha) ? `https://github.com/${name}/commit/${sha}` : null
}
