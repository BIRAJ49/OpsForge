const FENCE = '```'
const MARKS = /`([^`\n]+)`|\*\*([^*\n]+)\*\*/g

function readLine(raw) {
  const line = raw.trim()
  if (/^[-*•] /.test(line)) return { kind: 'bullets', text: line.slice(2).trim() }
  const number = /^(\d{1,3})[.)] /.exec(line)
  if (number) return { kind: 'steps', start: Number(number[1]), text: line.slice(number[0].length).trim() }
  const heading = /^#{1,6} /.exec(line)
  if (heading) return { kind: 'heading', text: line.slice(heading[0].length).trim() }
  return { kind: line ? 'text' : 'gap', text: line }
}

function proseBlocks(prose) {
  const blocks = []
  let current = null
  for (const raw of prose.split('\n')) {
    const { kind, start, text } = readLine(raw)
    if (kind === 'gap') {
      current = null
      continue
    }
    if (current?.kind !== kind) {
      current = { kind, start, lines: [] }
      blocks.push(current)
    }
    current.lines.push({ id: `line-${current.lines.length}`, text })
  }
  return blocks
}

function codeBlocks(part) {
  const [opening, ...rest] = part.split('\n')
  // The opening line may only name the language, as in "```bash".
  const code = rest.length > 0 && !opening.trim().includes(' ') ? rest.join('\n').trimEnd() : part.trim()
  return code ? [{ kind: 'code', code }] : []
}

/** Splits an answer into paragraphs, lists and commands, so it can be shown without raw markup. */
export function answerBlocks(answer) {
  return answer
    .split(FENCE)
    .flatMap((part, index) => (index % 2 === 1 ? codeBlocks(part) : proseBlocks(part)))
    .map((block, index) => ({ ...block, id: `block-${index}` }))
}

/** Finds `code` and **bold** inside one piece of text. */
export function inlineParts(text) {
  const parts = []
  const add = (kind, value) => {
    if (value) parts.push({ id: `part-${parts.length}`, kind, text: value })
  }
  let end = 0
  for (const match of text.matchAll(MARKS)) {
    add('text', text.slice(end, match.index))
    add(match[1] ? 'code' : 'strong', match[1] || match[2])
    end = match.index + match[0].length
  }
  add('text', text.slice(end))
  return parts
}
