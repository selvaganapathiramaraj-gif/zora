import { useEffect, useState } from 'react'
import { getHealth, getMe, setSignedOutHandler, signOut } from './api'
import { ColourStripe, Disclaimer, Wordmark } from './components/Brand'
import { DraftPage } from './components/DraftPage'
import { LoginPage } from './components/LoginPage'
import { StatsPage } from './components/StatsPage'
import type { Health, User } from './types'

type Page = 'draft' | 'stats'

const pageFromHash = (): Page => (window.location.hash === '#stats' ? 'stats' : 'draft')

function HealthDot() {
  const [health, setHealth] = useState<Health | null>(null)
  useEffect(() => {
    getHealth().then(setHealth).catch(() => setHealth({ status: 'degraded', database: false, ollama: false }))
  }, [])
  if (!health) return null
  const ok = health.status === 'ok'
  const missing = Object.entries(health)
    .filter(([key, value]) => key !== 'status' && value === false)
    .map(([key]) => key.replace('_', ' '))
  return (
    <span className="flex items-center gap-1.5 text-xs text-slate-600" title={ok ? 'Everything is available' : `Not available: ${missing.join(', ')}`}>
      <span className={`h-2 w-2 rounded-full ${ok ? 'bg-zoho-green' : 'bg-zoho-red'}`} />
      {ok ? 'Ready' : `Not ready: ${missing.join(', ')}`}
    </span>
  )
}

export default function App() {
  // undefined: still checking; null: signed out.
  const [user, setUser] = useState<User | null | undefined>(undefined)
  const [expired, setExpired] = useState(false)
  const [page, setPage] = useState<Page>(pageFromHash)

  useEffect(() => {
    setSignedOutHandler(() => {
      setUser((current) => {
        if (current) setExpired(true)
        return null
      })
    })
    getMe().then(setUser).catch(() => setUser(null))
  }, [])

  useEffect(() => {
    const onHash = () => setPage(pageFromHash())
    window.addEventListener('hashchange', onHash)
    return () => window.removeEventListener('hashchange', onHash)
  }, [])

  if (user === undefined) return null
  if (user === null) {
    return (
      <LoginPage
        expired={expired}
        onSignedIn={(signedIn) => {
          setExpired(false)
          setUser(signedIn)
        }}
      />
    )
  }

  const tab = (target: Page, label: string) => (
    <a
      href={target === 'stats' ? '#stats' : '#'}
      className={`rounded-md px-3 py-1.5 text-sm font-medium ${page === target ? 'bg-zoho-blue text-white' : 'text-slate-700 hover:bg-slate-100'}`}
    >
      {label}
    </a>
  )

  return (
    <div className="flex min-h-screen flex-col">
      <header className="bg-white shadow-sm">
        <ColourStripe />
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-3 px-4 py-3">
          <Wordmark />
          <nav className="flex flex-wrap items-center gap-2">
            {tab('draft', 'New draft')}
            {tab('stats', 'Stats')}
            <span className="mx-2">
              <HealthDot />
            </span>
            <span className="text-sm text-slate-600">{user.display_name}</span>
            <button
              type="button"
              onClick={() => signOut().finally(() => setUser(null))}
              className="rounded-md px-2 py-1 text-sm text-slate-600 hover:bg-slate-100 hover:text-slate-900"
            >
              Sign out
            </button>
          </nav>
        </div>
      </header>
      <main className="mx-auto w-full max-w-6xl flex-1 px-4 py-6">{page === 'draft' ? <DraftPage /> : <StatsPage />}</main>
      <footer className="mx-auto w-full max-w-6xl px-4 pb-6">
        <Disclaimer />
      </footer>
    </div>
  )
}
