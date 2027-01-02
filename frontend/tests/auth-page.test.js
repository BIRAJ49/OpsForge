// @vitest-environment happy-dom
import { act, createElement } from 'react'
import { Route, Routes, useLocation } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import AuthPage from '../src/pages/saas/AuthPage'
import { api } from '../src/services/api'
import { refused, response, setUpPage, stubStorage, unreachable } from './page'

const email = 'operator@example.com'
const password = ['long', 'enough', 'word'].join('-')
const user = { id: 11, role: 'USER', name: 'Test Operator', email }
const session = { access_token: ['access', 'example'].join('-'), refresh_token: ['refresh', 'example'].join('-'), user }

describe('sign-in pages', () => {
  const page = setUpPage()
  let post, stored, onAuthenticated

  beforeEach(() => {
    stored = stubStorage()
    onAuthenticated = vi.fn()
    post = vi.spyOn(api, 'post').mockResolvedValue(response({}))
  })

  function Steps() {
    const { key } = useLocation()
    const modes = { login: 'login', signup: 'signup', 'forgot-password': 'forgot', 'reset-password': 'reset' }
    return createElement(Routes, null, ...Object.entries(modes).map(([path, mode]) => (
      createElement(Route, { key: path, path, element: createElement(AuthPage, { key, mode, onAuthenticated }) })
    )), createElement(Route, { path: '*', element: createElement('h1', null, 'Inside') }))
  }
  const open = (path) => page.show(createElement(Steps), path)
  const title = () => page.find('h1').textContent
  const problem = () => page.find('[role="alert"]')?.textContent
  const enter = async (values) => {
    for (const [name, value] of Object.entries(values)) await page.type(`[name="${name}"]`, value)
    await page.submit()
    await act(async () => vi.dynamicImportSettled())
  }

  describe('log in', () => {
    it('opens the dashboard and keeps the login', async () => {
      post.mockResolvedValue(response(session))
      await open('/login')
      await enter({ email, password })
      expect(post).toHaveBeenCalledWith('/auth/login', { email, password })
      expect(onAuthenticated).toHaveBeenCalledWith(user)
      expect(page.address()).toBe('/dashboard')
      expect(JSON.parse(stored.get('opsforge_user'))).toEqual(user)
      expect(stored.get('opsforge_access_token')).toBe(session.access_token)
    })

    it.each([
      [refused('UNAUTHORIZED', 401), 'That email and password do not match. Check both, or reset your password.'],
      [refused('FORBIDDEN', 403), 'This account has been disabled.'],
      [refused('RATE_LIMITED', 429), 'Too many requests. Try again later.'],
      [unreachable(), 'OpsForge did not answer. Check your connection and try again.'],
    ])('says why it did not work and keeps the address %#', async (error, text) => {
      post.mockRejectedValue(error)
      await open('/login')
      await enter({ email, password })
      expect(problem()).toBe(text)
      expect(page.find('[name="email"]').value).toBe(email)
      expect(stored.size).toBe(0)
    })

    it('verifies an address that was never verified, then goes on', async () => {
      post.mockRejectedValueOnce(refused('EMAIL_VERIFICATION_REQUIRED', 403))
      await open('/login')
      await enter({ email, password })
      expect(title()).toBe('Verify your email')
      expect(page.text()).toContain(`${email} is not verified yet.`)
      expect(page.control('Resend code').disabled).toBe(false)
      post.mockResolvedValueOnce(response({})).mockResolvedValueOnce(response(session))
      await enter({ code: '12 34-56' })
      expect(post.mock.calls.slice(1)).toEqual([
        ['/auth/verify-email', { email, code: '123456', password }], ['/auth/login', { email, password }],
      ])
      expect(page.address()).toBe('/dashboard')
    })

    it('takes the typed address along to the other pages', async () => {
      await open('/login')
      await page.type('[name="email"]', email)
      await page.press('Forgot your password?')
      expect(title()).toBe('Reset your password')
      expect(page.find('[name="email"]').value).toBe(email)
      await page.press('Log in')
      expect(page.find('[name="email"]').value).toBe(email)
      expect(document.activeElement.name).toBe('password')
    })
  })

  describe('sign up', () => {
    const account = { name: 'Test Operator', email, password, confirm_password: password }

    it('needs the same password twice', async () => {
      await open('/signup')
      await enter({ ...account, confirm_password: `${password}!` })
      expect(problem()).toBe('Passwords do not match')
      expect(post).not.toHaveBeenCalled()
    })

    it('verifies the address and opens the dashboard without another login', async () => {
      await open('/signup')
      await enter(account)
      expect(post).toHaveBeenLastCalledWith('/auth/register', { name: 'Test Operator', email, password })
      expect(page.text()).toContain(`Enter the 6-digit code we sent to ${email}. It works for 15 minutes.`)
      post.mockRejectedValueOnce(refused('BAD_REQUEST', 400))
      await enter({ code: '000000' })
      expect(problem()).toBe('This code is wrong or has expired. Use the one from the newest email.')
      post.mockResolvedValueOnce(response({})).mockResolvedValueOnce(response(session))
      await enter({ code: '123456' })
      expect(post.mock.calls.at(-2)).toEqual(['/auth/verify-email', { email, code: '123456', password, name: 'Test Operator' }])
      expect(page.address()).toBe('/dashboard')
    })

    it('goes back to correct the address', async () => {
      await open('/signup')
      await enter(account)
      await page.press('Change it')
      expect(title()).toBe('Create your account')
      expect(page.find('[name="email"]').value).toBe(email)
      expect(page.find('[name="name"]').value).toBe('Test Operator')
    })

    it('asks to log in when the login after the code does not work', async () => {
      await open('/signup')
      await enter(account)
      post.mockResolvedValueOnce(response({})).mockRejectedValueOnce(unreachable())
      await enter({ code: '123456' })
      expect(title()).toBe('Log in to OpsForge')
      expect(page.find('.notice').textContent).toBe('Email verified. You can log in now.')
      expect(page.find('[name="email"]').value).toBe(email)
      post.mockRejectedValueOnce(refused('UNAUTHORIZED', 401))
      await enter({ password })
      expect(page.texts('.notice')).toEqual(['That email and password do not match. Check both, or reset your password.'])
    })

    it('sends another code after a short wait', async () => {
      vi.useFakeTimers()
      await open('/signup')
      for (const [name, value] of Object.entries(account)) await page.type(`[name="${name}"]`, value)
      await page.submit()
      expect(page.control('Resend code in 30s').disabled).toBe(true)
      for (let second = 0; second < 30; second += 1) await act(async () => vi.advanceTimersByTimeAsync(1000))
      await page.press('Resend code')
      expect(post).toHaveBeenLastCalledWith('/auth/resend-verification-code', { email })
      expect(page.text()).toContain('A new code is on its way.')
      expect(page.control('Resend code in 30s')).toBeDefined()
      for (let second = 0; second < 30; second += 1) await act(async () => vi.advanceTimersByTimeAsync(1000))
      post.mockRejectedValueOnce(refused('RATE_LIMITED', 429))
      await page.press('Resend code')
      expect(page.text()).toContain('Too many requests. Try again later.')
      expect(page.control('Resend code').disabled).toBe(false)
    })
  })

  describe('forgotten password', () => {
    const token = ['link', 'from', 'the', 'email'].join('-')

    it('sends a link and says where to look', async () => {
      await open('/forgot-password')
      expect(document.activeElement.name).toBe('email')
      await enter({ email })
      expect(post).toHaveBeenLastCalledWith('/auth/forgot-password', { email })
      expect(page.address()).toBe('/reset-password')
      expect(title()).toBe('Check your email')
      expect(page.text()).toContain(`If ${email} has an account, a link is on its way to it.`)
      expect(page.control('Resend link in 30s').disabled).toBe(true)
    })

    it('takes a new password from whoever opens the link', async () => {
      const clean = vi.spyOn(window.history, 'replaceState')
      await open(`/reset-password#${token}`)
      expect(title()).toBe('Choose a new password')
      expect(clean.mock.calls.at(-1)[2]).not.toContain(token)
      await enter({ password, confirm_password: `${password}-other` })
      expect(problem()).toBe('Passwords do not match')
      post.mockResolvedValueOnce(response({ email })).mockResolvedValueOnce(response(session))
      await enter({ password, confirm_password: password })
      expect(post.mock.calls).toEqual([
        ['/auth/reset-password', { token, new_password: password }], ['/auth/login', { email, password }],
      ])
      expect(page.address()).toBe('/dashboard')
    })

    it.each([
      ['RESET_LINK_INVALID', 'This link was already used or has expired. Ask for a new one.'],
      ['PASSWORD_TOO_COMMON', 'This password is one of those that are tried first. Choose another one.'],
    ])('says why the password was not saved: %s', async (code, text) => {
      post.mockRejectedValue(refused(code, 400))
      await open(`/reset-password#${token}`)
      await enter({ password, confirm_password: password })
      expect(problem()).toBe(text)
      await page.press('Ask for a new one')
      expect(title()).toBe('Reset your password')
    })

    it('asks for the address when the page is opened without a link', async () => {
      await open('/reset-password')
      expect(title()).toBe('Reset your password')
      expect(document.activeElement.name).toBe('email')
    })
  })
})
