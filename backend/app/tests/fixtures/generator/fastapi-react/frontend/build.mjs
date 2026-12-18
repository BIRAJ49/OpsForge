// Writes the page the way `vite build` would inline VITE_API_URL at build time.
import { mkdirSync, writeFileSync } from 'node:fs'

const apiUrl = process.env.VITE_API_URL ?? ''
mkdirSync('dist', { recursive: true })
writeFileSync('dist/index.html', `<!doctype html>\n<html><body data-api-url="${apiUrl}">fixture</body></html>\n`)
