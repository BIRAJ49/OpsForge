// @vitest-environment happy-dom
import { act, createElement } from 'react'
import { Link, Route, Routes } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import ProjectAnalysis from '../src/pages/ProjectAnalysis'
import UploadProject from '../src/pages/UploadProject'
import { api } from '../src/services/api'
import { later, refused, response, setUpPage, unreachable } from './page'

describe('pages for a repository', () => {
  const page = setUpPage()
  const base = '/projects/7/analysis'
  let answers, get, post

  beforeEach(() => {
    sessionStorage.clear()
    answers = { '/users/me/settings': { preferences: { default_environment: 'staging' } } }
    get = vi.spyOn(api, 'get').mockImplementation(async (path) => {
      if (answers[path] instanceof Error) throw answers[path]
      return response(answers[path])
    })
    post = vi.spyOn(api, 'post')
  })

  const open = (path) => page.show(createElement('div', null, createElement(Routes, null,
    createElement(Route, { path: '/app/upload-project', element: createElement(UploadProject) }),
    createElement(Route, { path: '/app/project-analysis', element: createElement(ProjectAnalysis) }),
    createElement(Route, { path: '/app/projects/:projectId/analysis', element: createElement(ProjectAnalysis) }),
    createElement(Route, { path: '*', element: null }),
  ), createElement(Link, { to: '/elsewhere' }, 'Somewhere else')), path)

  describe('upload', () => {
    const start = () => open('/app/upload-project')
    const starting = (text) => page.all('button').find((node) => node.textContent.startsWith(text))
    const choose = (file) => act(async () => {
      const input = page.find('input[type="file"]')
      const files = new DataTransfer()
      if (file) files.items.add(file)
      input.files = files.files
      input.dispatchEvent(new Event('change', { bubbles: true }))
    })

    it('names the project after the file until somebody types a name', async () => {
      await start()
      const name = () => page.find('[name="project_name"]').value
      await choose(new File(['x'], 'shop-main.zip'))
      expect(name()).toBe('shop')
      await page.type('[name="project_name"]', 'my-shop')
      await choose(new File(['x'], 'other.zip'))
      expect(name()).toBe('my-shop')
      await page.type('[name="project_name"]', '')
      await page.click(starting('Import from GitHub'))
      await page.type('[name="github_repo_url"]', 'https://github.com/me/blog.git')
      expect(name()).toBe('blog')
    })

    it('sends the ZIP, shows the progress and opens the analysis', async () => {
      let finish
      post.mockReturnValue(new Promise((done) => { finish = done }))
      await start()
      await choose(new File(['x'], 'shop.zip'))
      expect(page.find('[name="environment"]').value).toBe('staging')
      await page.submit()
      await page.submit()
      expect(post).toHaveBeenCalledOnce()
      const [path, payload, { onUploadProgress }] = post.mock.calls[0]
      expect(path).toBe('/projects/upload')
      expect(Object.fromEntries(payload)).toMatchObject({
        project_name: 'shop', description: '', environment: 'staging', deployment_type: 'gitops', monitoring_enabled: 'true', security_scan_enabled: 'true', upload_type: 'zip',
      })
      expect(payload.get('file').name).toBe('shop.zip')
      await act(async () => onUploadProgress({ progress: 0.426 }))
      expect(page.find('.form-footer output').textContent).toBe('Uploading, 42%')
      await act(async () => onUploadProgress({ progress: 1 }))
      expect(page.find('.form-footer output').textContent).toBe('Reading your files. This can take up to a minute.')
      Object.assign(answers, { '/projects/7': { id: 7, name: 'shop' }, [base]: refused('NOT_FOUND', 404) })
      await act(async () => finish(response({ project: { id: 7 } })))
      expect(page.address()).toBe('/app/projects/7/analysis')
    })

    it('leaves somebody alone who has opened another page in the meantime', async () => {
      const { promise, arrive } = later({ project: { id: 7 } })
      post.mockReturnValue(promise)
      await start()
      await choose(new File(['x'], 'shop.zip'))
      await page.submit()
      await page.press('Somewhere else')
      await arrive()
      expect(page.address()).toBe('/elsewhere')
    })

    it('imports from GitHub', async () => {
      post.mockRejectedValue(refused('GITHUB_IMPORT_FAILED'))
      await start()
      await page.click(starting('Import from GitHub'))
      await page.type('[name="github_repo_url"]', ' https://github.com/me/shop ')
      page.find('[name="description"]').value = ' A shop '
      page.find('[name="monitoring_enabled"]').checked = false
      await page.submit()
      expect(post).toHaveBeenCalledWith('/projects/import-from-github', expect.objectContaining({
        project_name: 'shop', description: 'A shop', github_repo_url: 'https://github.com/me/shop', branch_name: null, monitoring_enabled: false,
      }))
      expect(page.find('[role="alert"]').textContent).toBe('The repository could not be imported. Check its address and branch. For a private repository, connect GitHub first.')
      expect(page.find('.form-footer output').textContent).toBe('')
      post.mockRejectedValue(refused('GITHUB_IMPORT_BRANCH_NOT_FOUND', 404))
      await page.type('[name="branch_name"]', 'mian')
      await page.submit()
      expect(post.mock.lastCall[1].branch_name).toBe('mian')
      expect(page.find('[role="alert"]').textContent).toBe('This repository has no branch with that name. Check the spelling, or leave the field empty for the default branch.')
    })

    it('still knows what was entered after connecting GitHub, until the import', async () => {
      post.mockResolvedValue(response({ project: { id: 7 } }))
      answers[base] = refused('NOT_FOUND', 404)
      await start()
      await page.click(starting('Import from GitHub'))
      await page.type('[name="github_repo_url"]', 'https://github.com/me/shop')
      await page.type('[name="branch_name"]', 'next')
      page.find('[name="environment"]').value = 'prod'
      page.find('[name="security_scan_enabled"]').checked = false
      await page.press('Connect GitHub')
      expect(page.address()).toBe('/app/connect-github')
      await page.show(null, '/away')
      await start()
      await page.submit()
      expect(post.mock.calls).toEqual([['/projects/import-from-github', {
        project_name: 'shop', description: null, environment: 'prod', deployment_type: 'gitops', monitoring_enabled: true, security_scan_enabled: false,
        github_repo_url: 'https://github.com/me/shop', branch_name: 'next',
      }]])
      expect(sessionStorage).toHaveLength(0)
    })

    it('starts empty when what was kept cannot be read', async () => {
      sessionStorage.setItem('opsforge_import_form', '{')
      await start()
      expect(page.find('[name="project_name"]').value).toBe('')
      expect(page.find('[name="monitoring_enabled"]').checked).toBe(true)
    })

    it.each([
      ['ZIP_ENCRYPTED', 400, 'This ZIP is protected with a password. Create it again without one, then upload it.'],
      ['ANALYSIS_BUSY', 429, 'OpsForge is still reading another project. Try again in a minute.'],
      ['ANALYSIS_TOO_LARGE', 413, 'This code is too large to read. Leave out folders that are not source code, then try again.'],
      ['PROJECT_LIMIT', 409, 'Your account has no room for another project. Delete one that you no longer need, then try again.'],
      ['REQUEST_TIMEOUT', 408, 'The upload stopped or was too slow. Check your connection, then try again.'],
    ])('says why a ZIP was not read: %s', async (code, status, text) => {
      post.mockRejectedValue(refused(code, status))
      await start()
      await choose(new File(['x'], 'shop.zip'))
      await page.submit()
      expect(page.find('[role="alert"]').textContent).toBe(text)
    })

    it('tells the limit that only the server knows', async () => {
      post.mockRejectedValue(refused('TOO_MANY_FILES', 413, 'This code has more than 2000 files.'))
      await start()
      await choose(new File(['x'], 'shop.zip'))
      await page.submit()
      expect(page.find('[role="alert"]').textContent).toBe('This code has more than 2000 files.')
    })

    it('refuses a ZIP that is too large before sending it', async () => {
      answers['/users/me/settings'] = unreachable()
      await start()
      expect(page.find('[name="environment"]').value).toBe('dev')
      const large = new File(['x'], 'large.zip')
      Object.defineProperty(large, 'size', { value: 51 * 1024 * 1024 })
      vi.spyOn(FormData.prototype, 'get').mockImplementation(() => large)
      await page.submit()
      expect(page.find('[role="alert"]').textContent).toBe('This ZIP is larger than 50 MB. Leave out folders such as node_modules, .venv or build output.')
      expect(post).not.toHaveBeenCalled()
      await choose(null)
      expect(page.find('[role="alert"]')).toBeNull()
    })
  })

  describe('list of analyses', () => {
    it('leaves out projects that were not made from a repository', async () => {
      answers['/projects'] = [
        { id: 7, name: 'shop', deployment_type: 'gitops', environment: 'dev', has_analysis: true, github_repo_url: 'https://github.com/me/shop', updated_at: new Date().toISOString() },
        { id: 8, name: 'idea', deployment_type: 'docker', environment: 'dev', has_analysis: false },
      ]
      await open('/app/project-analysis')
      expect(page.texts('.row-link')).toEqual(['shopGitOpsDevelopmentme/shopChanged just now'])
      expect(page.find('.row-link').getAttribute('href')).toBe('/app/projects/7/analysis')
    })

    it('explains when there is none, or when it cannot be loaded', async () => {
      answers['/projects'] = []
      await open('/app/project-analysis')
      expect(page.text()).toContain('No repository analyzed yet. Upload a ZIP or import one from GitHub to start.')
      answers['/projects'] = unreachable()
      await open('/app/project-analysis?again')
      expect(page.find('[role="alert"]').textContent).toBe('Your projects could not be loaded. Check your connection, then try again.')
    })
  })

  describe('analysis', () => {
    const profile = {
      confidence: 'high', ai_assisted: false,
      frontend: { enabled: true, framework: 'React', root: 'web', package_manager: 'npm', build_command: 'npm run build', port: 80 },
      backend: { enabled: true, framework: 'FastAPI', root: 'api', package_manager: 'pip', port: 8000 },
      databases: ['PostgreSQL'], cache: [], environment_variables: ['DATABASE_URL'], notes: ['Two Dockerfiles were found.'],
    }
    const options = [
      { file_path: 'web/Dockerfile', file_type: 'docker' }, { file_path: 'api/Dockerfile', file_type: 'docker' },
      { file_path: '.github/workflows/ci-cd.yml', file_type: 'github_actions' },
    ]
    const box = (path) => page.all('.analysis-group label').find((node) => node.textContent.includes(path)).querySelector('input')
    const generated = (...paths) => { answers['/projects/7/generated-files'] = paths.map((path) => ({ file_path: path })) }
    const keepOthers = () => page.all('label').find((node) => node.textContent.startsWith('Also keep'))
    const checked = () => page.all('.analysis-group label:not(.analysis-group-head) input').map((node) => node.checked)

    beforeEach(() => Object.assign(answers, {
      '/projects/7': { id: 7, name: 'shop' },
      [base]: {
        detected_project_type: 'fullstack', detected_stack: ['React', 'FastAPI'], risk_score: 31, recommended_deployment_strategy: 'Rolling update',
        security_warnings: ['A secret is in .env'], existing_devops_files: [], missing_devops_files: ['Dockerfile'],
        analysis_json: { project_profile: profile, file_count: 1240, existing_paths: ['.github/workflows/ci-cd.yml'], recommended_next_steps: ['Add tests'] },
      },
      [`${base}/files`]: [{ id: 1, file_path: 'api/main.py', language: 'Python', summary: 'Starts the server' }],
      [`${base}/generate/options`]: options,
      '/projects/7/generated-files': [],
    }))
    const start = () => open('/app/projects/7/analysis')

    it('tells what was found', async () => {
      await start()
      expect(page.find('.page-description').textContent).toBe('OpsForge read 1,240 files and worked out how to build and run this project.')
      expect(page.texts('.stat-strip .dashboard-metric-value')).toEqual(['Full stack', 'npm and pip', 'High confidence', '31'])
      expect(page.texts('.analysis-parts dd')).toEqual(['React', 'web', 'npm run build', '80', 'FastAPI', 'api', '8000'])
      expect(page.text()).toContain('Two Dockerfiles were found.')
      expect(page.text()).toContain('Recommended rolloutRolling update')
      expect(page.texts('.analysis-list li')).toEqual(['A secret is in .env', 'Add tests', 'Dockerfile'])
      expect(page.text()).toContain('No deployment files found.')
      expect(page.find('tbody').textContent).toBe('api/main.pyPythonStarts the server')
    })

    it('selects everything except the workflow, which would replace one of theirs', async () => {
      await start()
      expect(checked()).toEqual([true, true, false])
      expect(page.text()).toContain('Optional. Replaces the workflow your repository already has at this path once you push it.')
      expect(page.control('Generate 2 files')).toBeDefined()
      await page.click(box('ci-cd.yml'))
      expect(page.control('Generate 3 files')).toBeDefined()
      await page.click(box('web/Dockerfile'))
      expect(page.find('.analysis-group-head input').indeterminate).toBe(true)
      await page.click(page.find('.analysis-group-head input'))
      expect(checked()).toEqual([true, true, true])
      await page.click(page.find('.analysis-group-head input'))
      expect(checked()).toEqual([false, false, true])
      await page.press('None')
      expect(page.control('Generate files').disabled).toBe(true)
      await page.press('All')
      expect(checked()).toEqual([true, true, true])
      await page.press('Recommended')
      expect(checked()).toEqual([true, true, false])
    })

    it('leaves out files that the repository has already', async () => {
      Object.assign(answers[base].analysis_json, { existing_paths: ['web/Dockerfile'], dockerfiles: { 'api/Dockerfile': 'digest' } })
      await start()
      expect(checked()).toEqual([false, false, false])
      expect(page.texts('.analysis-group small')).toEqual([
        'Your repository already has this file. Pushing this one replaces it.',
        'Your repository already has this file. Pushing this one replaces it.',
        'Optional. Builds and publishes your images on GitHub once you push it.',
      ])
      await page.press('All')
      await page.press('Recommended')
      expect(checked()).toEqual([false, false, false])
    })

    it('keeps the files of an earlier visit, unless somebody does not want them', async () => {
      post.mockResolvedValue(response([]))
      generated('web/Dockerfile', 'api/Dockerfile', 'old/Dockerfile')
      await start()
      expect(keepOthers()).toBeUndefined()
      await page.click(box('api/Dockerfile'))
      expect(keepOthers().textContent).toContain('Also keep 1 file generated earlier')
      await page.press('None')
      await page.click(box('ci-cd.yml'))
      expect(keepOthers().textContent).toContain('Also keep 2 files generated earlier')
      await page.press('Generate 1 file')
      const sent = { selected_file_paths: ['.github/workflows/ci-cd.yml'], keep_other_files: true, project_profile: profile }
      expect(post).toHaveBeenLastCalledWith('/projects/7/generate-from-analysis', sent)
      await open('/app/projects/7/analysis?again')
      await page.press('None')
      await page.click(box('ci-cd.yml'))
      await page.click(keepOthers().querySelector('input'))
      await page.press('Generate 1 file')
      expect(post).toHaveBeenLastCalledWith('/projects/7/generate-from-analysis', { ...sent, keep_other_files: false })
    })

    it('writes the chosen files and opens them', async () => {
      post.mockRejectedValueOnce(unreachable()).mockResolvedValue(response([]))
      await start()
      await page.press('Generate 2 files')
      expect(page.find('.notice-floating').textContent).toBe('The files could not be generated. Try again in a moment.')
      await page.press('Dismiss')
      expect(page.find('.notice-floating')).toBeNull()
      await page.press('Generate 2 files')
      expect(post).toHaveBeenLastCalledWith('/projects/7/generate-from-analysis', {
        selected_file_paths: ['web/Dockerfile', 'api/Dockerfile'], keep_other_files: true, project_profile: profile,
      })
      expect(page.address()).toBe('/app/generated-files?project=7')
    })

    it('lets people correct the setup, and nothing else changes', async () => {
      const put = vi.spyOn(api, 'put').mockRejectedValueOnce(unreachable()).mockImplementation(async (_, { project_profile: next }) => response({ analysis_json: { project_profile: next } }))
      await start()
      await page.press('Edit setup')
      await page.type('[name="backend.port"]', '9000')
      await page.type('[name="frontend.framework"]', '')
      await page.type('[name="databases"]', 'PostgreSQL, , Redis ')
      await page.press('Generate 2 files')
      expect(page.find('.notice-floating').textContent).toBe('Save or cancel your changes to the setup first.')
      expect(post).not.toHaveBeenCalled()
      await page.submit()
      expect(page.find('form [role="alert"]').textContent).toBe('The setup could not be saved. Try again in a moment.')
      answers[`${base}/generate/options`] = options.slice(0, 1)
      await page.submit()
      expect(put).toHaveBeenLastCalledWith(`${base}/profile`, { project_profile: {
        ...profile, frontend: { ...profile.frontend, framework: '' }, backend: { ...profile.backend, port: 9000 }, databases: ['PostgreSQL', 'Redis'],
      } })
      expect(page.find('.notice-floating').textContent).toBe('Setup saved. The files to generate are up to date with it.')
      expect(page.find('form')).toBeNull()
      expect(page.control('Generate 1 file')).toBeDefined()
    })

    it('keeps the choice of files when the setup changes', async () => {
      vi.spyOn(api, 'put').mockResolvedValue(response({ analysis_json: { project_profile: profile } }))
      await start()
      await page.click(box('web/Dockerfile'))
      await page.click(box('ci-cd.yml'))
      await page.press('Edit setup')
      answers[`${base}/generate/options`] = [{ file_path: 'server/Dockerfile', file_type: 'docker' }, ...options]
      await page.submit()
      expect(checked()).toEqual([true, false, true, true])
    })

    it('can leave out a part of the project', async () => {
      const put = vi.spyOn(api, 'put').mockResolvedValue(response({ analysis_json: {} }))
      await start()
      await page.press('Edit setup')
      await page.press('Cancel')
      expect(page.find('form')).toBeNull()
      await page.press('Edit setup')
      await page.click(page.find('[name="frontend.enabled"]'))
      expect(page.find('[name="frontend.port"]')).toBeNull()
      await page.submit()
      expect(put.mock.calls[0][1].project_profile.frontend).toEqual({ ...profile.frontend, enabled: false })
    })

    describe('with several backends', () => {
      const users = { backend: { enabled: true, framework: 'Flask', root: 'users', port: 5000 }, databases: [], cache: ['Redis'], environment_variables: ['USER_KEY'], notes: [] }
      const top = { ...users, backend: { ...users.backend, root: '.' } }
      const api_ = { backend: profile.backend, databases: profile.databases, cache: [], environment_variables: profile.environment_variables, notes: profile.notes }
      const choice = () => page.find('[aria-label="Choose the backend"]')
      const show = (...backends) => {
        answers[base].analysis_json.backends = backends
        return start()
      }
      const save = () => vi.spyOn(api, 'put').mockImplementation(async (_, { project_profile: next }) => (
        response({ analysis_json: { project_profile: next, backends: [api_, users, top] } })
      ))

      it('says which one gets the files, and changes it', async () => {
        const put = save()
        await show(api_, users, top)
        expect(choice().querySelector('p').textContent).toBe('This repository has 3 backends. The files are only for the one in api.')
        expect(page.control('Use the top folder (Flask)')).toBeDefined()
        answers[`${base}/generate/options`] = [options[0], { file_path: 'users/Dockerfile', file_type: 'docker' }]
        await page.press('Use users (Flask)')
        expect(put).toHaveBeenLastCalledWith(`${base}/profile`, { project_profile: { ...profile, ...users } })
        expect(choice().querySelector('p').textContent).toContain('only for the one in users.')
        expect(page.find('.notice-floating').textContent).toBe('Setup saved. The files to generate are up to date with it.')
        expect(checked()).toEqual([true, true])
        await page.press('Use api (FastAPI)')
        expect(put).toHaveBeenLastCalledWith(`${base}/profile`, { project_profile: profile })
      })

      it('says when the change did not work', async () => {
        vi.spyOn(api, 'put').mockRejectedValue(unreachable())
        await show(api_, users)
        await page.press('Use users (Flask)')
        expect(choice().querySelector('[role="alert"]').textContent).toBe('The other backend could not be chosen. Try again in a moment.')
        expect(page.control('Use users (Flask)').disabled).toBe(false)
      })

      it('does not ask when there is nothing to choose', async () => {
        await show(api_)
        expect(choice()).toBeNull()
        answers[base].analysis_json.project_profile = { ...profile, backend: { enabled: false } }
        await show(api_, users)
        expect(choice()).toBeNull()
      })
    })

    it('stays useful when little was found', async () => {
      Object.assign(answers, {
        [base]: { package_manager: 'poetry', analysis_json: { project_profile: { ai_assisted: true, frontend: { enabled: false } } } },
        [`${base}/files`]: [], [`${base}/generate/options`]: [],
      })
      await start()
      expect(page.texts('.stat-strip .dashboard-metric-value')).toEqual(['Project', 'poetry', 'Not rated', '—'])
      expect(page.text()).toContain('Rules, checked by AI')
      expect(page.text()).toContain('Not part of this project.')
      expect(page.text()).toContain('OpsForge has no files to suggest for this project. Check the detected setup above.')
      expect(page.text()).toContain('Nothing to warn about.')
      await page.press('Edit setup')
      expect(page.find('[name="backend.enabled"]').checked).toBe(false)
    })

    describe('without a template', () => {
      const php = 'OpsForge has no template for PHP yet.'
      const off = { enabled: false }
      const show = (projectProfile, files) => {
        Object.assign(answers[base].analysis_json, { without_template: { backend: php }, project_profile: projectProfile })
        answers[`${base}/generate/options`] = files
        return start()
      }
      const notices = () => page.texts('output.notice').filter((text) => text.startsWith('OpsForge has'))

      it('says that a project gets no files', async () => {
        await show({ ...profile, frontend: off, backend: off }, [])
        expect(notices()).toEqual([`${php} There are no files to generate.`])
        expect(page.find('.page-description').textContent).toBe('OpsForge read 1,240 files of this project.')
        expect(page.control('Generate files').disabled).toBe(true)
      })

      it('says that only a part of the project gets files', async () => {
        await show({ ...profile, backend: off }, options.slice(0, 1))
        expect(notices()).toEqual([`${php} The files below are for the rest of the project.`])
        expect(page.control('Generate 1 file').disabled).toBe(false)
      })

      it('says nothing once somebody described that part', async () => {
        await show(profile, options)
        expect(notices()).toEqual([])
      })

      it('explains why the server refused', async () => {
        post.mockRejectedValue(refused('STACK_NOT_SUPPORTED', 409))
        await start()
        await page.press('Generate 2 files')
        expect(page.find('.notice-floating').textContent).toBe('OpsForge has no template for this project, so there are no files to generate.')
      })
    })

    describe('of a project on GitHub', () => {
      beforeEach(() => {
        answers['/projects/7'].github_repo_url = 'https://github.com/me/shop'
        vi.stubGlobal('confirm', vi.fn().mockReturnValueOnce(false).mockReturnValue(true))
      })

      it('reads the repository again, once somebody agrees', async () => {
        post.mockResolvedValue(response({}))
        await start()
        await page.press('Read again')
        expect(confirm.mock.calls[0][0]).toContain('Changes you made to the setup are replaced by what it finds.')
        expect(post).not.toHaveBeenCalled()
        answers[base] = { ...answers[base], risk_score: 12 }
        await page.press('Read again')
        expect(post.mock.calls).toEqual([['/projects/7/analyze-github-repo', {}]])
        expect(page.find('.notice-floating').textContent).toBe('The repository was read again. This is what OpsForge found in it now.')
        expect(page.texts('.stat-strip .dashboard-metric-value')).toContain('12')
      })

      it('keeps the result when the repository cannot be read', async () => {
        confirm.mockReset().mockReturnValue(true)
        post.mockRejectedValue(refused('GITHUB_IMPORT_FAILED', 404))
        await start()
        await page.press('Read again')
        expect(page.find('.notice-floating').textContent).toContain('The repository could not be imported.')
        expect(page.texts('.stat-strip .dashboard-metric-value')).toContain('31')
        expect(page.control('Read again').disabled).toBe(false)
      })
    })

    it('offers to read only what is on GitHub', async () => {
      await start()
      expect(page.control('Read again')).toBeUndefined()
    })

    it('says so when a project has none', async () => {
      answers[base] = refused('NOT_FOUND', 404)
      await start()
      expect(page.text()).toContain('This project was generated from a description, so there is no repository to analyze.')
      expect(page.control('Open project').getAttribute('href')).toBe('/result/backend-7')
      expect(get).not.toHaveBeenCalledWith(`${base}/files`)
    })

    it('offers another try after a failure', async () => {
      const analysis = answers[base]
      answers[base] = unreachable()
      await start()
      expect(page.find('[role="alert"]').textContent).toBe('The analysis could not be loaded. Check your connection, then try again.')
      answers[base] = analysis
      await page.press('Retry')
      expect(page.find('h1').textContent).toBe('shop')
    })
  })
})
