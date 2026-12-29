import { commitUrl } from '../../utils/links'

/** The short form of a commit, linked when its repository is on GitHub. */
export function Commit({ sha, repository, missing = 'None yet' }) {
  if (!sha) return missing
  const short = <code title={sha}>{sha.slice(0, 12)}</code>
  const url = commitUrl(repository, sha)
  return url ? <a href={url} target="_blank" rel="noreferrer" className="text-link">{short}</a> : short
}
