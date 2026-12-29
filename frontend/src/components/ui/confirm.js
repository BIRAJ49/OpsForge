let askInPage = null

/** The dialog on the page takes the questions as long as it is there. */
export function answerQuestions(ask) {
  askInPage = ask
  return () => { askInPage = null }
}

/**
 * Ask before something that cannot be undone, or that reaches outside OpsForge. Resolves to true or false.
 * `action` is the button that goes ahead, named after what it does.
 */
export async function confirmAction({ title, text, action, danger = false }) {
  return askInPage ? askInPage({ title, text, action, danger }) : window.confirm(`${title}\n\n${text}`)
}
