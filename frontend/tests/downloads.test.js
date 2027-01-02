// @vitest-environment happy-dom

import { crc32 } from 'node:zlib'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { api } from '../src/services/api'
import { downloadProject, getProjects, planProject } from '../src/utils/generator'
import { buildPdf } from '../src/utils/pdf'
import { zipFiles } from '../src/utils/zip'

/** The files of an archive, found through its directory as every program does it. */
async function unzip(blob) {
  const bytes = new Uint8Array(await blob.arrayBuffer())
  const view = new DataView(bytes.buffer)
  const textAt = (start, length) => new TextDecoder().decode(bytes.subarray(start, start + length))
  const end = bytes.length - 22
  expect(textAt(end, 4)).toBe('PK\u0005\u0006')
  const files = {}
  let entry = view.getUint32(end + 16, true)
  for (let left = view.getUint16(end + 10, true); left > 0; left -= 1) {
    expect(textAt(entry, 4)).toBe('PK\u0001\u0002')
    const nameLength = view.getUint16(entry + 28, true)
    const size = view.getUint32(entry + 24, true)
    const header = view.getUint32(entry + 42, true)
    expect(textAt(header, 4)).toBe('PK\u0003\u0004')
    const start = header + 30 + view.getUint16(header + 26, true)
    expect(crc32(bytes.subarray(start, start + size))).toBe(view.getUint32(entry + 16, true))
    files[textAt(entry + 46, nameLength)] = textAt(start, size)
    entry += 46 + nameLength
  }
  expect(entry).toBe(end)
  return files
}

/** The lines on every page of a PDF, after a check that its index leads to the right places. */
async function readPdf(blob) {
  const file = await blob.text()
  const index = Number(/startxref\n(\d+)\n%%EOF\n$/.exec(file)[1])
  expect(file.slice(index, index + 5)).toBe('xref\n')
  const positions = file.slice(index).match(/^\d{10} 00000 n $/gm).map((line) => Number(line.slice(0, 10)))
  expect(positions.map((position) => /^(\d+) 0 obj\n/.exec(file.slice(position, position + 20))[1])).toEqual(positions.map((_, number) => String(number + 1)))
  const pages = [...file.matchAll(/\/Length (\d+) >>\nstream\n([\s\S]*?)\nendstream/g)].map(([, length, page]) => {
    expect(page).toHaveLength(Number(length))
    return [...page.matchAll(/ Td \((.*)\) Tj ET$/gm)].map(([, text]) => text)
  })
  expect(file).toContain(`/Count ${pages.length} >>`)
  return pages
}

describe('ZIP archives', () => {
  it('keeps every file with its folder and its characters', async () => {
    const files = [['README.md', '# Café – नेपाली\n'], ['k8s/deployment.yaml', 'kind: Deployment\n'], ['empty.txt', '']]
    const archive = zipFiles(files, new Date(2026, 11, 29, 15, 56, 42))
    expect(archive.type).toBe('application/zip')
    expect(await unzip(archive)).toEqual(Object.fromEntries(files))
    const header = new DataView(await archive.arrayBuffer())
    expect([header.getUint16(10, true), header.getUint16(12, true)]).toEqual([(15 << 11) | (56 << 5) | 21, (46 << 9) | (12 << 5) | 29])
  })

  it('can be empty', async () => {
    expect(await unzip(zipFiles([]))).toEqual({})
  })
})

describe('PDF documents', () => {
  const words = 'A small shop where people order bread online and pick it up in the morning. '

  it('breaks long texts into lines and pages without losing a word', async () => {
    const [first, ...others] = await readPdf(buildPdf('Shop', [{ style: 'title', text: 'Shop' }, { style: 'text', text: words.repeat(90) }]))
    expect(first[0]).toBe('Shop')
    expect(others).toHaveLength(1)
    expect([...first.slice(1), ...others[0]].join(' ')).toBe(words.repeat(90).trim())
  })

  it('never leaves a heading alone at the end of a page', async () => {
    for (let lines = 44; lines < 50; lines += 1) {
      const pages = await readPdf(buildPdf('Shop', [...Array.from({ length: lines }, () => ({ style: 'code', text: 'line' })), { style: 'heading', text: 'Steps' }, { style: 'text', text: 'First', mark: '1.' }]))
      expect(pages.find((page) => page.includes('Steps')).slice(-3)).toEqual(['Steps', '1.', 'First'])
    }
  })

  it('writes special characters so that a reader shows them, and marks those it cannot show', async () => {
    const [[text]] = await readPdf(buildPdf('Shop', [{ style: 'text', text: String.raw`Café (50 €) C:\temp नेपाली` }]))
    expect(text).toBe(String.raw`Caf\351 \(50 \200\) C:\\temp ??????`)
  })

  it('divides a word that is longer than a line', async () => {
    const [lines] = await readPdf(buildPdf('Shop', [{ style: 'code', text: 'x'.repeat(150) }]))
    expect(lines).toEqual(['x'.repeat(60), 'x'.repeat(60), 'x'.repeat(30)])
  })
})

describe('download of a project', () => {
  const saved = []

  beforeEach(() => {
    const stored = new Map()
    vi.stubGlobal('localStorage', { getItem: (key) => stored.get(key) ?? null, setItem: (key, value) => stored.set(key, value) })
    saved.length = 0
    vi.spyOn(URL, 'createObjectURL').mockImplementation((blob) => { saved.push({ blob }); return 'blob:file' })
    vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => {})
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function click() { saved.at(-1).name = this.download })
  })
  afterEach(() => {
    vi.restoreAllMocks()
    vi.unstubAllGlobals()
  })

  const visitor = () => ({
    ...planProject({ projectType: 'Kubernetes', difficulty: 'Intermediate', requirement: 'A link shortener called Tiny Links with FastAPI.\n\nIt counts visits.' }),
    features: ['Docker Compose file'],
    files: { 'README.md': '# Tiny Links\n', 'backend/Dockerfile': 'FROM python:3.12-slim\n' },
  })

  it('gives a visitor an archive that can be opened, and counts it', async () => {
    const project = visitor()
    const get = vi.spyOn(api, 'get')
    const updated = await downloadProject(project, 'zip')
    expect(get).not.toHaveBeenCalled()
    expect(saved[0].name).toBe('tiny-links.zip')
    expect(await unzip(saved[0].blob)).toEqual(project.files)
    expect(updated.downloads).toEqual({ zip: 1, pdf: 0 })
    expect(getProjects()[0].downloads.zip).toBe(1)
  })

  it('gives a visitor the whole plan as a PDF', async () => {
    const project = visitor()
    await downloadProject(project, 'pdf')
    expect(saved[0].name).toBe('tiny-links.pdf')
    expect(saved[0].blob.type).toBe('application/pdf')
    const text = (await readPdf(saved[0].blob)).flat()
    expect(text.slice(0, 6)).toEqual(['Tiny Links', 'A link shortener called Tiny Links with FastAPI.', 'It counts visits.', 'Type: Kubernetes', 'Depth: Intermediate', 'Features'])
    expect(text).toEqual(expect.arrayContaining(['Architecture', 'Tools', 'Steps', '1.', '5.', 'Files', ...Object.keys(project.files)]))
  })

  it('leaves out chapters without content', async () => {
    await downloadProject({ id: 'old', title: 'Old', requirement: 'Saved long ago', projectType: 'Docker', difficulty: 'Beginner' }, 'pdf')
    expect((await readPdf(saved[0].blob)).flat()).toEqual(['Old', 'Saved long ago', 'Type: Docker', 'Depth: Beginner'])
    await downloadProject({ id: 'older', title: 'Older', requirement: 'No depth was saved', projectType: 'Docker', difficulty: null }, 'pdf')
    expect((await readPdf(saved[1].blob)).flat()).toEqual(['Older', 'No depth was saved', 'Type: Docker'])
    await downloadProject({ id: 'old', title: '!!!' }, 'zip')
    expect(saved[2].name).toBe('generated-project.zip')
  })

  it('takes the file of the server for a saved project, or makes it here when the server fails', async () => {
    const project = { ...visitor(), backendProjectId: 7 }
    const file = new Blob(['from the server'])
    const get = vi.spyOn(api, 'get').mockResolvedValueOnce({ data: file })
    await downloadProject(project, 'zip')
    expect(get).toHaveBeenCalledWith('/projects/7/download/zip', { responseType: 'blob' })
    expect(saved[0].blob).toBe(file)
    get.mockRejectedValueOnce(new Error('No answer'))
    await downloadProject(project, 'zip')
    expect(await unzip(saved[1].blob)).toEqual(project.files)
    // The account has it already, so this browser keeps no copy.
    expect(getProjects()).toEqual([])
  })
})

describe('title of a project', () => {
  it.each([
    ['A link shortener called Tiny Links with FastAPI and Redis', 'Tiny Links'],
    ['Something named “Bread for Berlin” that sells bread', 'Bread for Berlin'],
    ['Create a FastAPI billing service using PostgreSQL', 'FastAPI Billing Service'],
    ['A place to share recipes', 'Docker Project'],
  ])('reads it from “%s”', (requirement, title) => {
    expect(planProject({ projectType: 'Docker', difficulty: 'Beginner', requirement }).title).toBe(title)
  })
})
