/* A ZIP archive without compression. That is enough for a few text files, and every program can open it. */

const FILE_HEADER = 0x04034b50
const DIRECTORY_ENTRY = 0x02014b50
const DIRECTORY_END = 0x06054b50
const VERSION = 20
const UTF8_NAMES = 0x0800
const NOT_COMPRESSED = 0

const encoder = new TextEncoder()

// The table behind CRC-32, the checksum that a ZIP keeps of every file.
const checksums = Uint32Array.from({ length: 256 }, (_, byte) => {
  let value = byte
  for (let bit = 0; bit < 8; bit += 1) value = value % 2 === 0 ? value >>> 1 : ((value >>> 1) ^ 0xedb88320) >>> 0
  return value
})

function checksum(bytes) {
  let value = 0xffffffff
  for (const byte of bytes) value = (value >>> 8) ^ checksums[(value ^ byte) & 0xff]
  return (value ^ 0xffffffff) >>> 0
}

/** Numbers in the byte order of a ZIP, each given as [value, number of bytes]. */
function record(...fields) {
  const view = new DataView(new ArrayBuffer(fields.reduce((sum, [, size]) => sum + size, 0)))
  let position = 0
  for (const [value, size] of fields) {
    if (size === 2) view.setUint16(position, value, true)
    else view.setUint32(position, value, true)
    position += size
  }
  return new Uint8Array(view.buffer)
}

function timeFields(date) {
  const time = (date.getHours() << 11) | (date.getMinutes() << 5) | (date.getSeconds() >> 1)
  const day = ((date.getFullYear() - 1980) << 9) | ((date.getMonth() + 1) << 5) | date.getDate()
  return [[time, 2], [day, 2]]
}

/** An archive with the given files. `files` is a list of [path, text]. */
export function zipFiles(files, date = new Date()) {
  const contents = []
  const directory = []
  let contentSize = 0
  let directorySize = 0

  for (const [path, text] of files) {
    const name = encoder.encode(path)
    const bytes = encoder.encode(text)
    const about = [
      [VERSION, 2], [UTF8_NAMES, 2], [NOT_COMPRESSED, 2], ...timeFields(date),
      [checksum(bytes), 4], [bytes.length, 4], [bytes.length, 4], [name.length, 2], [0, 2],
    ]
    const header = record([FILE_HEADER, 4], ...about)
    const entry = record([DIRECTORY_ENTRY, 4], [VERSION, 2], ...about, [0, 2], [0, 2], [0, 2], [0, 4], [contentSize, 4])
    contents.push(header, name, bytes)
    directory.push(entry, name)
    contentSize += header.length + name.length + bytes.length
    directorySize += entry.length + name.length
  }

  const end = record(
    [DIRECTORY_END, 4], [0, 2], [0, 2], [files.length, 2], [files.length, 2],
    [directorySize, 4], [contentSize, 4], [0, 2],
  )
  return new Blob([...contents, ...directory, end], { type: 'application/zip' })
}
