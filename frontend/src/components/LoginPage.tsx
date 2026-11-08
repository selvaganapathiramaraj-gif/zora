import { useState } from 'react'
import { ApiError, signIn } from '../api'
import type { User } from '../types'
import { ColourStripe, Disclaimer, Wordmark } from './Brand'

export function LoginPage({ onSignedIn, expired = false }: { onSignedIn: (user: User) => void; expired?: boolean }) {
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function submit(event: React.FormEvent) {
    event.preventDefault()
    setBusy(true)
    setError(null)
    try {
      onSignedIn(await signIn(username, password))
    } catch (exc) {
      setError(exc instanceof ApiError ? exc.message : 'Could not sign in.')
      setPassword('')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="flex min-h-screen items-center justify-center bg-slate-50 px-4">
      <div className="w-full max-w-sm overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm">
        <ColourStripe className="h-1.5" />
        <form onSubmit={submit} className="space-y-4 p-6">
          <Wordmark />
          <h1 className="text-base font-semibold">Sign in</h1>
          {expired && !error && (
            <p className="rounded-md bg-zoho-yellow/15 px-3 py-2 text-sm text-slate-800">Your session ended. Please sign in again.</p>
          )}
          <div>
            <label htmlFor="username" className="block text-sm font-medium text-slate-700">
              Username
            </label>
            <input
              id="username"
              autoComplete="username"
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              required
              className="mt-1 w-full rounded-md border border-slate-300 px-3 py-2 text-sm focus:border-zoho-blue focus:outline-none focus:ring-2 focus:ring-zoho-blue/20"
            />
          </div>
          <div>
            <label htmlFor="password" className="block text-sm font-medium text-slate-700">
              Password
            </label>
            <input
              id="password"
              type="password"
              autoComplete="current-password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              required
              className="mt-1 w-full rounded-md border border-slate-300 px-3 py-2 text-sm focus:border-zoho-blue focus:outline-none focus:ring-2 focus:ring-zoho-blue/20"
            />
          </div>
          {error && (
            <p className="rounded-md border border-zoho-red/30 bg-zoho-red/10 px-3 py-2 text-sm text-zoho-red" role="alert">
              {error}
            </p>
          )}
          <button
            type="submit"
            disabled={busy || !username || !password}
            className="w-full rounded-md bg-zoho-blue px-4 py-2 text-sm font-medium text-white hover:bg-zoho-blue-dark disabled:cursor-not-allowed disabled:bg-slate-300"
          >
            {busy ? 'Signing in…' : 'Sign in'}
          </button>
          <p className="text-xs text-slate-500">No account? Ask your administrator to create one.</p>
          <Disclaimer />
        </form>
      </div>
    </div>
  )
}
