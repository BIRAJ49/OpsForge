/* A PDF from headings, paragraphs and lists. It uses the fonts that every PDF reader has, so none is embedded. */

const PAGE = { width: 595, height: 842, margin: 60 }
const INDENT = 18

// `space` is above a block, `keep` is the room that must be left below its line on the page.
const styles = {
  title: { font: 'F2', size: 20, line: 26, space: 0, keep: 0 },
  heading: { font: 'F2', size: 13, line: 18, space: 18, keep: 24 },
  text: { font: 'F1', size: 10.5, line: 15, space: 6, keep: 0 },
  code: { font: 'F3', size: 9.5, line: 14, space: 2, keep: 0 },
}

// How wide the characters from space to ~ are in Helvetica, in thousandths of the font size.
const widths = [
  278, 278, 355, 556, 556, 889, 667, 191, 333, 333, 389, 584, 278, 333, 278, 278, 556, 556, 556, 556, 556, 556, 556, 556,
  556, 556, 278, 278, 584, 584, 584, 556, 1015, 667, 667, 722, 722, 667, 611, 778, 722, 278, 500, 667, 556, 833, 722, 778,
  667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611, 278, 278, 278, 469, 556, 333, 556, 556, 500, 556, 556, 278, 556,
  556, 222, 222, 500, 222, 833, 556, 556, 556, 556, 333, 500, 278, 556, 500, 722, 500, 500, 500, 334, 260, 334, 584,
]
const OTHER_WIDTH = 600

function widthOf(text, { font, size }) {
  if (font === 'F3') return text.length * 0.6 * size
  let sum = 0
  for (const character of text) sum += widths[character.codePointAt(0) - 32] ?? OTHER_WIDTH
  return (sum / 1000) * size * (font === 'F2' ? 1.12 : 1)
}

// The 256 characters of the fonts, by their number. Anything else is written as a question mark.
const characters = new TextDecoder('windows-1252').decode(Uint8Array.from({ length: 256 }, (_, code) => code))

function escaped(text) {
  return Array.from(text, (character) => {
    const code = characters.indexOf(character)
    if (code === -1) return '?'
    if (code > 126) return `\\${code.toString(8)}`
    return '\\()'.includes(character) ? `\\${character}` : character
  }).join('')
}

function linesOf(text, width, style) {
  const lines = []
  let line = ''
  // Something without spaces, such as an address, is divided when it is longer than a line.
  for (const word of text.match(/\S{1,60}/gu) ?? []) {
    const longer = line ? `${line} ${word}` : word
    if (line && widthOf(longer, style) > width) {
      lines.push(line)
      line = word
    } else {
      line = longer
    }
  }
  return line ? [...lines, line] : lines
}

function layOut(blocks) {
  const pages = [[]]
  let y = PAGE.height - PAGE.margin

  function write(text, { font, size }, x) {
    pages.at(-1).push(`BT /${font} ${size} Tf ${x} ${y} Td (${escaped(text)}) Tj ET`)
  }

  for (const { style: name, text, mark } of blocks) {
    const style = styles[name]
    const x = PAGE.margin + (mark ? INDENT : 0)
    y -= style.space
    for (const [index, line] of linesOf(text, PAGE.width - PAGE.margin - x, style).entries()) {
      if (y - style.line - style.keep < PAGE.margin) {
        pages.push([])
        y = PAGE.height - PAGE.margin
      }
      y -= style.line
      if (mark && index === 0) write(mark, style, PAGE.margin)
      write(line, style, x)
    }
  }
  return pages.map((lines) => lines.join('\n'))
}

/** A document from blocks of { style, text, mark }. The mark is what a list shows before an entry. */
export function buildPdf(title, blocks) {
  const pages = layOut(blocks)
  const firstPage = 6
  const references = pages.map((_, index) => `${firstPage + index * 2} 0 R`)
  const objects = [
    '<< /Type /Catalog /Pages 2 0 R /Lang (en) /ViewerPreferences << /DisplayDocTitle true >> >>',
    `<< /Type /Pages /Kids [${references.join(' ')}] /Count ${pages.length} >>`,
    ...['Helvetica', 'Helvetica-Bold', 'Courier'].map((name) => `<< /Type /Font /Subtype /Type1 /BaseFont /${name} /Encoding /WinAnsiEncoding >>`),
    ...pages.flatMap((page, index) => [
      `<< /Type /Page /Parent 2 0 R /MediaBox [0 0 ${PAGE.width} ${PAGE.height}] /Resources << /Font << /F1 3 0 R /F2 4 0 R /F3 5 0 R >> >> /Contents ${firstPage + index * 2 + 1} 0 R >>`,
      `<< /Length ${page.length} >>\nstream\n${page}\nendstream`,
    ]),
    `<< /Title (${escaped(title)}) /Producer (OpsForge) >>`,
  ]

  // Everything above is plain ASCII, so a position in the text is also the position in the file.
  let file = '%PDF-1.4\n'
  let index = ''
  for (const [number, object] of objects.entries()) {
    index += `${String(file.length).padStart(10, '0')} 00000 n \n`
    file += `${number + 1} 0 obj\n${object}\nendobj\n`
  }
  const size = objects.length + 1
  const end = `xref\n0 ${size}\n0000000000 65535 f \n${index}trailer\n<< /Size ${size} /Root 1 0 R /Info ${objects.length} 0 R >>\nstartxref\n${file.length}\n%%EOF\n`
  return new Blob([file, end], { type: 'application/pdf' })
}
