// @vitest-environment happy-dom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { api } from '../src/services/api'
import {
  StorageFull,
  downloadProject,
  planProject,
  getGuestCount,
  forgetProject,
  getProjects,
  guestLimitReached,
  generateForVisitor,
  projectsForUser,
  saveProject,
} from '../src/utils/generator'
import { recordDownloads, refused } from './page'

function createStorage() {
  const values = new Map()

  return {
    getItem: vi.fn((key) => values.get(key) ?? null),
    removeItem: vi.fn((key) => values.delete(key)),
    setItem: vi.fn((key, value) => values.set(key, String(value))),
  }
}

describe('project generation and local persistence', () => {
  beforeEach(() => {
    vi.stubGlobal('localStorage', createStorage())
  })

  afterEach(() => {
    vi.restoreAllMocks()
    vi.unstubAllGlobals()
  })

  it('infers a production Kubernetes blueprint from a detailed request', () => {
    const project = planProject({
      projectType: 'Docker',
      difficulty: 'Intermediate',
      requirement: 'Build a production Kubernetes dashboard with React, FastAPI, PostgreSQL, and security scans',
      user: { email: 'owner@example.com' },
    })

    expect(project.owner).toBe('owner@example.com')
    expect(project.projectType).toBe('Kubernetes')
    expect(project.difficulty).toBe('Advanced')
    expect(project.tools).toEqual(expect.arrayContaining(['React', 'FastAPI', 'PostgreSQL', 'Kubernetes', 'Trivy']))
    expect(project.files).toEqual({})
  })

  it('names a template project after its template', () => {
    const project = planProject({
      projectType: 'CI/CD',
      difficulty: 'Beginner',
      requirement: 'A safe delivery pipeline',
      generationMode: 'template',
    })

    expect(project.title).toBe('Beginner CI/CD Project')
    expect(project.generationMode).toBe('template')
    expect(project.tools).toEqual(['GitHub Actions', 'GHCR', 'Kubernetes'])
  })

  it.each([
    ['A frontend for therapists in Miami, with laws and rapid answers', ['React']],
    ['A MySQL shop with a helmet configurator', ['Docker']],
    ['Dockerized APIs with PostgreSQL, cached pages and container scanning', ['FastAPI', 'PostgreSQL', 'Redis', 'Docker', 'Trivy']],
    ['An API on AWS, with alerts', ['FastAPI', 'Terraform']],
  ])('reads whole words in "%s"', (requirement, tools) => {
    const project = planProject({ projectType: 'Terraform', difficulty: 'Beginner', requirement })
    expect(project.tools).toEqual(tools)
  })

  describe('of visitors', () => {
    const shop = { projectType: 'Docker', difficulty: 'Beginner', requirement: 'A shop' }
    const made = (count) => ({ data: { data: { files: {}, tools: [], features: [], usage: { count, limit: 3, remaining: 3 - count } } } })

    it('counts as the server does', async () => {
      const post = vi.spyOn(api, 'post').mockResolvedValue(made(2))
      expect([getGuestCount(), guestLimitReached()]).toEqual([0, false])
      await generateForVisitor(shop)
      expect([getGuestCount(), guestLimitReached()]).toEqual([2, false])
      post.mockResolvedValue(made(3))
      await generateForVisitor(shop)
      expect([getGuestCount(), guestLimitReached()]).toEqual([3, true])
    })

    it.each([['GUEST_LIMIT', true], ['RATE_LIMITED', false]])('learns from the answer %s whether all tries are used', async (code, used) => {
      vi.spyOn(api, 'post').mockRejectedValue(refused(code, 429))
      await expect(generateForVisitor(shop)).rejects.toThrow('private diagnostic')
      expect(guestLimitReached()).toBe(used)
    })
  })

  it('says when the browser has no room left, and downloads all the same', async () => {
    const names = recordDownloads()
    const project = { id: 'guest-project', owner: 'guest', title: 'Guest', files: {} }
    localStorage.setItem.mockImplementation(() => { throw new DOMException('full', 'QuotaExceededError') })
    expect(() => saveProject(project)).toThrow(StorageFull)
    expect(() => saveProject(project)).toThrow('This browser has no room left for the files.')
    expect((await downloadProject(project, 'zip')).downloads.zip).toBe(1)
    expect(names).toEqual(['guest.zip'])
  })

  it('saves projects in this browser and forgets those that were deleted in the account', () => {
    saveProject({ id: 'guest-project', owner: 'guest', title: 'Guest' })
    saveProject({ id: 'user-project', owner: 'owner@example.com', title: 'First', backendProjectId: 7 })
    saveProject({ id: 'user-project', owner: 'owner@example.com', title: 'Updated', backendProjectId: 7 })

    expect(getProjects()).toHaveLength(2)
    expect(projectsForUser(null).map((project) => project.id)).toEqual(['guest-project'])
    expect(projectsForUser({ email: 'owner@example.com' })[0].title).toBe('Updated')

    forgetProject(8)
    expect(getProjects()).toHaveLength(2)
    forgetProject(7)
    expect(getProjects().map((project) => project.id)).toEqual(['guest-project'])
  })
})
