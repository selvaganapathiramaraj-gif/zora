import { useEffect, useState } from 'react'
import { getHealth } from './api'
import { DraftPage } from './components/DraftPage'
import { StatsPage } from './components/StatsPage'
import type { Health } from './types'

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
      <span className={`h-2 w-2 rounded-full ${ok ? 'bg-emerald-500' : 'bg-rose-500'}`} />
      {ok ? 'Ready' : `Not ready: ${missing.join(', ')}`}
    </span>
  )
}

export default function App() {
  const [page, setPage] = useState<Page>(pageFromHash)

  useEffect(() => {
    const onHash = () => setPage(pageFromHash())
    window.addEventListener('hashchange', onHash)
    return () => window.removeEventListener('hashchange', onHash)
  }, [])

  const tab = (target: Page, label: string) => (
    <a
      href={target === 'stats' ? '#stats' : '#'}
      className={`rounded-md px-3 py-1.5 text-sm font-medium ${page === target ? 'bg-slate-900 text-white' : 'text-slate-700 hover:bg-slate-200'}`}
    >
      {label}
    </a>
  )

  return (
    <div className="min-h-screen">
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-3 px-4 py-3">
          <div>
            <div className="text-lg font-semibold">ZORA</div>
            <div className="text-xs text-slate-500">Zoho product recommendations · Books, Billing, Procurement · India</div>
          </div>
          <nav className="flex items-center gap-2">
            {tab('draft', 'New draft')}
            {tab('stats', 'Stats')}
            <span className="ml-2">
              <HealthDot />
            </span>
          </nav>
        </div>
      </header>
      <main className="mx-auto max-w-6xl px-4 py-6">{page === 'draft' ? <DraftPage /> : <StatsPage />}</main>
    </div>
  )
}
