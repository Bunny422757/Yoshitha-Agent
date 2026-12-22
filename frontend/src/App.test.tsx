import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { App } from './App'

const json = (data: unknown, status = 200) => new Response(JSON.stringify(data), {
  status, headers: { 'Content-Type': 'application/json' },
})

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  history.replaceState(null, '', '/')
})

describe('workspace', () => {
  it('shows sign-in and displays an API error with no credential reflection', async () => {
    const fetch = vi.fn(() => Promise.resolve(json({ detail: 'Sign-in required or credentials invalid' }, 401)))
    vi.stubGlobal('fetch', fetch)
    render(<App />)
    await screen.findByRole('heading', { name: 'Sign in' })
    fireEvent.change(screen.getByLabelText('Workspace slug'), { target: { value: 'synthetic' } })
    fireEvent.change(screen.getByLabelText('Email'), { target: { value: 'viewer@example.com' } })
    fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'synthetic-test-input' } })
    fireEvent.submit(screen.getByRole('button', { name: 'Sign in' }).closest('form')!)
    const alert = await screen.findByRole('alert')
    expect(alert.textContent).toBe('Sign-in required or credentials invalid')
    expect(fetch).toHaveBeenLastCalledWith('/api/v1/auth/login', expect.objectContaining({ method: 'POST' }))
  })

  it('renders organization totals and distinguishes mock and planned features', async () => {
    vi.stubGlobal('fetch', vi.fn((path: string) => {
      if (path === '/api/v1/auth/me') return Promise.resolve(json({ organization: 'Synthetic Workspace', role: 'viewer' }))
      if (path === '/health/ready') return Promise.resolve(json({ status: 'ready', checks: { postgres: true, redis: true } }))
      return Promise.resolve(json({
        agents: 2, contacts: 0, call_sessions: 0, appointments: 0, providers: { stt: 'mock', tts: 'mock' },
        live_calling_enabled: false, recent_agents: [{ id: 'test-id', name: 'Enquiry Agent', language: 'te-IN' }],
      }))
    }))
    render(<App />)
    expect((await screen.findByText('Enquiry Agent')).closest('tr')?.textContent).toContain('Telugu')
    expect(screen.getByText('Synthetic Workspace')).toBeTruthy()
    expect(screen.getByText('Mock')).toBeTruthy()
    expect(screen.getByText('Disabled')).toBeTruthy()
    const nav = within(screen.getByRole('navigation', { name: 'Workspace' }))
    expect(nav.getByRole('link', { name: 'Dashboard' }).getAttribute('aria-current')).toBe('page')
    expect(nav.getByText('Site Visits').tagName).toBe('LI')
    expect(nav.queryByRole('link', { name: 'Campaigns' })).toBeNull()
    expect(nav.queryByRole('link', { name: 'Site Visits' })).toBeNull()
  })

  it('omits administration controls for viewers', async () => {
    history.replaceState(null, '', '/#agents')
    vi.stubGlobal('fetch', vi.fn((path: string) => Promise.resolve(json(path === '/api/v1/auth/me'
      ? { organization: 'Synthetic Workspace', role: 'viewer' } : []))))
    render(<App />)
    await screen.findByText('No agents on this page.')
    expect(screen.queryByRole('button', { name: 'New agent' })).toBeNull()
  })
})
