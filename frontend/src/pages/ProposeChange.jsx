import { GitPullRequest } from 'lucide-react'
import { useState } from 'react'
import { Button } from '../components/ui/Button'
import { Modal } from '../components/ui/Modal'
import ProposeChangeForm from './ProposeChangeForm'

/** A button with the form that turns an image or replica change into a pull request. */
export default function ProposeChange({ projects, projectId, disabled = false, onCreated }) {
  const [open, setOpen] = useState(false)

  function created(deployment) {
    setOpen(false)
    onCreated(deployment)
  }

  return (
    <>
      <Button icon={GitPullRequest} disabled={disabled || !projects.length} onClick={() => setOpen(true)}>Propose a change</Button>
      <Modal open={open} title="Propose a change" onClose={() => setOpen(false)}>
        <ProposeChangeForm projects={projects} initialProjectId={projectId} onCreated={created} />
      </Modal>
    </>
  )
}
