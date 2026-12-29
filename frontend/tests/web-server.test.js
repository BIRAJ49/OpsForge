import { readFileSync } from 'node:fs'
import { describe, expect, it } from 'vitest'

const read = (path) => readFileSync(new URL(`../${path}`, import.meta.url), 'utf8')

const listed = Array.from(
  read('nginx.conf').matchAll(/location ~\* (\^\S+) \{\s+try_files \/index\.html =404;/g),
  ([, pattern]) => new RegExp(pattern, 'i'),
)
const opens = (address) => listed.some((pattern) => pattern.test(address))
const routes = Array.from(read('src/App.jsx').matchAll(/<Route path="(\/[^"]+)"/g), ([, path]) => path.replaceAll(/:\w+/g, '12'))

describe('addresses that the web server knows', () => {
  it('finds the routes and the list', () => {
    expect(routes).toEqual(expect.arrayContaining(['/dashboard', '/app/projects/12/github/push', '/admin/monitoring']))
    expect(listed).toHaveLength(3)
  })

  it.each(routes)('opens %s after a reload or from a bookmark', (path) => {
    expect(opens(path)).toBe(true)
    expect(opens(`${path}/`)).toBe(true)
  })

  it.each(['/nowhere', '/app/nowhere', '/admin/nowhere', '/app/projects/12', '/assets/index-old.js'])('answers 404 for %s', (path) => {
    expect(opens(path)).toBe(false)
  })
})
