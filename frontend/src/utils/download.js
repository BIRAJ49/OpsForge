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
    // Let the browser start reading the URL before releasing it.
    window.setTimeout(() => URL.revokeObjectURL(url), 1000)
  }
}
