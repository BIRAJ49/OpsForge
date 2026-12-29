import { useEffect, useId, useRef, useState } from 'react'
import { Button } from './Button'
import { answerQuestions } from './confirm'

/** Shows the questions of confirmAction. One of these belongs in the page. */
export function ConfirmDialog() {
  const dialog = useRef(null)
  const id = useId()
  const [question, setQuestion] = useState(null)

  useEffect(() => answerQuestions((asked) => new Promise((answer) => {
    setQuestion({ ...asked, answer })
    dialog.current.showModal()
  })), [])

  function answer(value) {
    question.answer(value)
    dialog.current.close()
  }

  function onCancel(event) {
    event.preventDefault()
    answer(false)
  }

  return (
    <dialog
      ref={dialog} onCancel={onCancel} className="forge-dialog forge-dialog-centered confirm-dialog"
      role="alertdialog" aria-labelledby={`${id}-title`} aria-describedby={`${id}-text`}
    >
      <h2 id={`${id}-title`} className="page-section-title">{question?.title}</h2>
      <p id={`${id}-text`} className="confirm-dialog-text">{question?.text}</p>
      <div className="confirm-dialog-actions">
        <Button variant="secondary" onClick={() => answer(false)}>Cancel</Button>
        <Button variant={question?.danger ? 'danger' : 'primary'} onClick={() => answer(true)}>{question?.action}</Button>
      </div>
    </dialog>
  )
}
