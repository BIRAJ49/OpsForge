const isOutside = ({ clientX, clientY, currentTarget }) => {
  const box = currentTarget.getBoundingClientRect()
  return clientX < box.left || clientX > box.right || clientY < box.top || clientY > box.bottom
}

let pressedOutside = false

function press(event) {
  pressedOutside = isOutside(event)
}

function release(event) {
  const dialog = event.currentTarget
  // The press has to start and end outside, so that marking a text does not count.
  if (pressedOutside && isOutside(event) && dialog.dispatchEvent(new Event('cancel', { cancelable: true }))) dialog.close()
  pressedOutside = false
}

/**
 * For a dialog that only shows something: a press next to it closes it.
 * Not for forms, where a slip of the finger would throw away what was typed.
 */
export function closeOutside() {
  // Safari does not know closedby yet.
  return 'closedBy' in HTMLDialogElement.prototype ? { closedby: 'any' } : { onPointerDown: press, onClick: release }
}
