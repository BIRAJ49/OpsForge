import { beforeEach, describe, expect, it, vi } from 'vitest'

import {
  planProject,
  getGuestCount,
  forgetProject,
  getProjects,
  guestLimitReached,
  incrementGuestCount,
  projectsForUser,
  saveProject,
} from '../src/utils/generator'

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

  it('tracks guest usage and enforces the guest limit', () => {
    expect(getGuestCount()).toBe(0)
    expect(guestLimitReached()).toBe(false)

    incrementGuestCount()
    incrementGuestCount()
    expect(incrementGuestCount()).toBe(3)
    expect(guestLimitReached()).toBe(true)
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
