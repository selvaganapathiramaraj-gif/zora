import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import App from './App'
import { assessment } from './test/fixtures'

type Handler = (path: string, init?: RequestInit) => [number, unknown]

function server(handler: Handler) {
  const fetchMock = vi.fn(async (path: string, init?: RequestInit) => {
    const [status, body] = handler(path, init)
    return new Response(JSON.stringify(body), { status })
  })
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
}

const health: [number, unknown] = [200, { status: 'ok', database: true, ollama: true }]

afterEach(() => vi.unstubAllGlobals())

describe('App sign-in', () => {
  it('shows the sign-in page when not signed in, then the app after signing in', async () => {
    let signedIn = false
    const fetchMock = server((path) => {
      if (path === '/api/health') return health
      if (path === '/api/me') return signedIn ? [200, { username: 'priya', display_name: 'Priya R' }] : [401, { detail: 'Please sign in.' }]
      if (path === '/api/login') {
        signedIn = true
        return [200, { username: 'priya', display_name: 'Priya R' }]
      }
      return [404, {}]
    })
    render(<App />)

    await userEvent.type(await screen.findByLabelText('Username'), 'priya')
    await userEvent.type(screen.getByLabelText('Password'), 'correct horse battery')
    await userEvent.click(screen.getByRole('button', { name: 'Sign in' }))

    expect(await screen.findByText('Priya R')).toBeInTheDocument()
    expect(screen.getByLabelText('Client notes')).toBeInTheDocument()
    const login = fetchMock.mock.calls.find(([path]) => path === '/api/login')!
    expect((login[1]!.headers as Record<string, string>)['X-ZORA-Request']).toBe('1')
  })

  it('shows the server message for a wrong password and clears the password', async () => {
    server((path) => {
      if (path === '/api/me') return [401, { detail: 'Please sign in.' }]
      if (path === '/api/login') return [401, { detail: 'Wrong username or password.' }]
      return [404, {}]
    })
    render(<App />)
    await userEvent.type(await screen.findByLabelText('Username'), 'priya')
    await userEvent.type(screen.getByLabelText('Password'), 'not the password')
    await userEvent.click(screen.getByRole('button', { name: 'Sign in' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Wrong username or password.')
    expect(screen.getByLabelText('Password')).toHaveValue('')
  })

  it('returns to sign-in with a message when the session ends during use', async () => {
    server((path) => {
      if (path === '/api/health') return health
      if (path === '/api/me') return [200, { username: 'priya', display_name: 'Priya R' }]
      if (path === '/api/drafts') return [401, { detail: 'Please sign in.' }]
      return [404, {}]
    })
    render(<App />)
    await userEvent.type(await screen.findByLabelText('Client notes'), 'notes')
    await userEvent.click(screen.getByRole('button', { name: 'Create draft' }))
    expect(await screen.findByText('Your session ended. Please sign in again.')).toBeInTheDocument()
  })

  it('signs out', async () => {
    let signedIn = true
    server((path) => {
      if (path === '/api/health') return health
      if (path === '/api/me') return signedIn ? [200, { username: 'priya', display_name: 'Priya R' }] : [401, {}]
      if (path === '/api/logout') {
        signedIn = false
        return [200, { ok: true }]
      }
      if (path === '/api/drafts') return [200, assessment()]
      return [404, {}]
    })
    render(<App />)
    await userEvent.click(await screen.findByRole('button', { name: 'Sign out' }))
    expect(await screen.findByRole('button', { name: 'Sign in' })).toBeInTheDocument()
  })
})
