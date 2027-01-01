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

/** The name that the server gives a download. One that is more than plain letters also comes encoded. */
export function downloadName({ headers }, fallback) {
  const header = headers?.['content-disposition'] || ''
  const encoded = /filename\*=UTF-8''([^;]+)/.exec(header)?.[1]
  return encoded ? decodeURIComponent(encoded) : /filename="([^"]+)"/.exec(header)?.[1] || fallback
}
