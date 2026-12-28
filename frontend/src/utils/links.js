const pullRequest = /^https:\/\/github\.com\/[\w.-]+\/[\w.-]+\/pull\/\d+$/

/** Only link to GitHub pull requests, whatever a stored record contains. */
export function isPullRequestUrl(url) {
  return typeof url === 'string' && pullRequest.test(url)
}
