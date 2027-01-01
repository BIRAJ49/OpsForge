/** What was typed on the generator page and is not generated yet. */
export const DRAFT = 'opsforge_generator_draft'
/** The page to go back to after GitHub. */
export const RETURN_TO = 'opsforge_after_github'

/** What this tab keeps of a person. It outlives a login that expired, but not logging out. */
export function forgetTab() {
  for (const item of [DRAFT, RETURN_TO]) sessionStorage.removeItem(item)
}
