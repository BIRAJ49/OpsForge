// Safari asks for permission before the first download, and the file has to be there until that is answered.
const KEEP_FOR = 60_000

export function downloadBlob(blob, filename) {
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  document.body.append(link)
  try {
    link.click()
  } finally {
    link.remove()
    window.setTimeout(() => URL.revokeObjectURL(url), KEEP_FOR)
  }
}
