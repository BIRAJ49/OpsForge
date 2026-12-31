/* A text file for a question. The browser reads it, so a picture or an archive is refused before anything is sent. */

// The server takes this many characters, and no character needs less than a byte.
export const READ_BYTES = 200 * 1024

const REPLACED = '\uFFFD'
const NUL = '\0'

async function bytesOf(blob) {
  return new Uint8Array(await blob.arrayBuffer())
}

/** PowerShell writes logs as UTF-16. Everything else is read as UTF-8. */
async function encodingOf(file) {
  const [first, second] = await bytesOf(file.slice(0, 2))
  if (first === 0xFF && second === 0xFE) return 'utf-16le'
  if (first === 0xFE && second === 0xFF) return 'utf-16be'
  return 'utf-8'
}

function isText(text) {
  const unreadable = text.split(REPLACED).length - 1
  return !text.includes(NUL) && unreadable <= text.length / 20
}

/** The end of a big file: that is where a log says what happened. */
async function endOf(file) {
  const encoding = await encodingOf(file)
  // An even start keeps the two bytes of a UTF-16 character together.
  const start = Math.ceil(Math.max(0, file.size - READ_BYTES) / 2) * 2
  const text = new TextDecoder(encoding).decode(await bytesOf(file.slice(start)))
  // The first line is most likely incomplete.
  return start > 0 ? text.slice(text.indexOf('\n') + 1) : text
}

/** What goes with the question, or the problem that the person should know about. */
export async function readAttachment(file) {
  const { name, size, type } = file
  if (type.startsWith('image/')) return { problem: 'OpsMind cannot read pictures. Copy the text and paste it into your question.' }
  let content
  try {
    content = await endOf(file)
  } catch {
    return { problem: `${name} could not be read. Choose it again.` }
  }
  if (!isText(content)) return { problem: `${name} is not a text file. Attach a log, a YAML file, a Dockerfile or other text.` }
  if (!content.trim()) return { problem: `${name} is empty. Choose another file.` }
  return { file: { name: name.slice(-255), content, size, shortened: size > READ_BYTES } }
}
