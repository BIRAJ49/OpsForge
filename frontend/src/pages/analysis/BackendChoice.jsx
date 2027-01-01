import { useState } from 'react'
import { Button } from '../../components/ui/Button'
import { Notice } from '../../components/ui/Notice'
import { apiErrorMessage } from '../../services/api'

function folderName(root) {
  return root === '.' ? 'the top folder' : root
}

/** The files are for one backend. In a repository with several, this says which one, and changes it. */
export function BackendChoice({ profile, backends = [], onSave }) {
  const [saving, setSaving] = useState(null)
  const [problem, setProblem] = useState('')
  const used = profile.backend
  if (backends.length < 2 || !used?.enabled) return null
  const others = backends.filter(({ backend }) => backend.root !== used.root || backend.framework !== used.framework)

  async function choose(setup) {
    setSaving(setup)
    setProblem('')
    try {
      await onSave({ ...profile, ...setup })
    } catch (error) {
      setProblem(apiErrorMessage(error, 'The other backend could not be chosen. Try again in a moment.'))
    }
    setSaving(null)
  }

  return (
    <section className="analysis-choice" aria-label="Choose the backend">
      <p>This repository has {backends.length} backends. The files are only for the one in <strong>{folderName(used.root)}</strong>.</p>
      <div className="flex flex-wrap gap-2">
        {others.map((setup) => (
          <Button key={`${setup.backend.root} ${setup.backend.framework}`} size="sm" variant="secondary" loading={saving === setup} disabled={Boolean(saving)} onClick={() => choose(setup)}>
            Use {folderName(setup.backend.root)} ({setup.backend.framework})
          </Button>
        ))}
      </div>
      {problem && <Notice tone="error">{problem}</Notice>}
    </section>
  )
}
