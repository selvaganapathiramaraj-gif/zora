import { useEffect, useState } from 'react'
import { ApiError, getStats } from '../api'
import type { Stats } from '../types'
import { Card } from './ui'

const pct = (value: number | null) => (value === null ? '–' : `${Math.round(value * 100)}%`)

function Tile({ label, value, hint }: { label: string; value: string; hint?: string }) {
  return (
    <div className="rounded-lg border border-slate-200 bg-white p-3 shadow-sm">
      <div className="text-xs text-slate-500">{label}</div>
      <div className="mt-1 text-xl font-semibold">{value}</div>
      {hint && <div className="mt-0.5 text-xs text-slate-500">{hint}</div>}
    </div>
  )
}

export function StatsPage() {
  const [stats, setStats] = useState<Stats | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    getStats()
      .then(setStats)
      .catch((exc) => setError(exc instanceof ApiError ? exc.message : 'Could not load the stats.'))
  }, [])

  if (error) return <div className="rounded-lg border border-zoho-red/30 bg-zoho-red/10 p-4 text-sm text-red-900">{error}</div>
  if (!stats) return <p className="text-sm text-slate-600">Loading…</p>

  return (
    <div className="space-y-4">
      <p className="text-sm text-slate-600">From the last {stats.count} runs. No client notes, questions or requirement wording are stored.</p>
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        <Tile label="Drafts" value={String(stats.count)} />
        <Tile label="Not client notes" value={String(stats.routed ?? 0)} hint="Router: no draft made" />
        <Tile
          label="Questions answered"
          value={String(stats.answered ?? 0)}
          hint={stats.answered ? `${stats.answered_without_evidence ?? 0} without a matching help page` : undefined}
        />
        <Tile label="Failed" value={String(stats.failed)} hint={Object.entries(stats.failed_steps).map(([k, v]) => `${k}: ${v}`).join(', ')} />
        <Tile label="Median time" value={stats.median_seconds === null ? '–' : `${stats.median_seconds} s`} />
        <Tile label="Median reading time" value={stats.median_extract === null ? '–' : `${stats.median_extract} s`} />
        <Tile label="Requirements read" value={String(stats.requirements)} />
        <Tile label="Matched no feature" value={pct(stats.unmapped_share)} hint="High: plan facts are missing" />
        <Tile label="No good evidence" value={pct(stats.weak_evidence_share)} hint="High: help pages are missing" />
      </div>

      <div className="grid gap-4 md:grid-cols-2">
        <Card title="Guardrails and warnings">
          {stats.notices.length === 0 ? (
            <p className="text-sm text-slate-600">None yet.</p>
          ) : (
            <table className="w-full text-sm">
              <tbody>
                {stats.notices.map((n) => (
                  <tr key={n.code} className="border-b border-slate-100">
                    <td className="py-1.5">{n.label}</td>
                    <td className="py-1.5 text-right font-medium">{n.count}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Card>
        <Card title="Recommendations">
          {stats.recommendations.length === 0 ? (
            <p className="text-sm text-slate-600">None yet.</p>
          ) : (
            <table className="w-full text-sm">
              <tbody>
                {stats.recommendations.map((r) => (
                  <tr key={r.label} className="border-b border-slate-100">
                    <td className="py-1.5">{r.label}</td>
                    <td className="py-1.5 text-right font-medium">{r.count}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Card>
      </div>

      <Card title="Recent drafts">
        {stats.recent.length === 0 ? (
          <p className="text-sm text-slate-600">No drafts yet.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="text-slate-600">
                <tr className="border-b border-slate-200">
                  <th className="p-2 font-medium">When (local)</th>
                  <th className="p-2 font-medium">Result</th>
                  <th className="p-2 font-medium">Time</th>
                  <th className="p-2 font-medium">Requirements</th>
                  <th className="p-2 font-medium">No good evidence</th>
                  <th className="p-2 font-medium">Warnings</th>
                  <th className="p-2 font-medium">Suggested plans</th>
                </tr>
              </thead>
              <tbody>
                {stats.recent.map((r) => (
                  <tr key={r.created_at + r.notes_fingerprint} className="border-b border-slate-100 align-top">
                    <td className="p-2 whitespace-nowrap">{new Date(r.created_at).toLocaleString()}</td>
                    <td className="p-2">{r.status === 'succeeded' ? 'OK' : r.status === 'routed' ? 'Not client notes' : r.status === 'answered' ? 'Question answered' : `Failed at ${r.failed_step} (${r.error_kind})`}</td>
                    <td className="p-2">{Math.round(r.duration_seconds)} s</td>
                    <td className="p-2">{r.requirements ?? '–'}{r.unmapped ? ` (${r.unmapped} unmatched)` : ''}</td>
                    <td className="p-2">{r.evidence_weak ?? '–'}</td>
                    <td className="p-2">{r.notices}</td>
                    <td className="p-2">{r.results.map((x) => `${x.product}: ${x.recommended ?? 'none'}`).join('; ') || '–'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </div>
  )
}
