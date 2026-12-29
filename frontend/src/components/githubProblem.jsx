import { Link } from 'react-router-dom'
import { apiErrorMessage } from '../services/api'

/** Why something that needs GitHub failed. Without a connected account it links to where to connect one. */
export function githubProblem(error, fallback, describe = apiErrorMessage) {
  if (error.response?.data?.error_code === 'GITHUB_CONNECTION_REQUIRED') {
    return <>Connect your GitHub account to continue. <Link to="/app/connect-github" state={{ from: window.location.pathname + window.location.search }} className="text-link">Connect GitHub</Link></>
  }
  return <>{describe(error, fallback)}</>
}
