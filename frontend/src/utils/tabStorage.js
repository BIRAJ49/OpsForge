/** What was typed on the generator page and is not generated yet. */
export const DRAFT = 'opsforge_generator_draft'
/** The page to go back to after GitHub. */
export const RETURN_TO = 'opsforge_after_github'
/** What was entered in the import form before leaving it to connect GitHub. */
export const IMPORT_FORM = 'opsforge_import_form'

/** What this tab keeps of a person. It outlives a login that expired, but not logging out. */
export function forgetTab() {
  for (const item of [DRAFT, RETURN_TO, IMPORT_FORM]) sessionStorage.removeItem(item)
}

/** How often this browser generated without an account. It says nothing about a person. */
export const GUEST_COUNT = 'opsforge_guest_generation_count'
export const GUEST_ID = 'opsforge_guest_id'

/** Everything of a person that this browser keeps, for logging out on a shared computer. */
export function forgetBrowser() {
  forgetTab()
  const items = Array.from({ length: localStorage.length }, (_, place) => localStorage.key(place))
  for (const item of items) {
    if (item.startsWith('opsforge_') && item !== GUEST_COUNT && item !== GUEST_ID) localStorage.removeItem(item)
  }
}
