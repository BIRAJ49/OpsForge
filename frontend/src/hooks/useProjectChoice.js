import { useSearchParams } from 'react-router-dom'

/**
 * The project that a page is about: the one in the address (?project=7), otherwise the first.
 * Choosing another one changes the address, so a reload or a shared link opens the same project.
 */
export function useProjectChoice(projects = []) {
  const [params, setParams] = useSearchParams()
  const requested = params.get('project')
  const project = requested ? projects.find(({ id }) => String(id) === requested) : projects[0]

  function choose(id) {
    setParams({ project: id }, { replace: true })
  }

  return [project, choose]
}
