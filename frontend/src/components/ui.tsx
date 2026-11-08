import type { ReactNode } from 'react'
import { OUTCOME_LABEL } from '../labels'
import type { Outcome } from '../types'

const OUTCOME_STYLE: Record<Outcome, string> = {
  pass: 'bg-emerald-50 text-emerald-800 ring-emerald-200',
  conditional: 'bg-amber-50 text-amber-800 ring-amber-200',
  fail: 'bg-rose-50 text-rose-800 ring-rose-200',
}

export function OutcomeBadge({ outcome }: { outcome: Outcome }) {
  return (
    <span className={`inline-flex items-center rounded-full px-2 py-0.5 text-xs font-medium ring-1 ${OUTCOME_STYLE[outcome]}`}>
      {OUTCOME_LABEL[outcome]}
    </span>
  )
}

export function Tag({ children, tone = 'slate' }: { children: ReactNode; tone?: 'slate' | 'blue' | 'amber' }) {
  const tones = {
    slate: 'bg-slate-100 text-slate-700',
    blue: 'bg-blue-50 text-blue-800',
    amber: 'bg-amber-50 text-amber-800',
  }
  return <span className={`inline-flex rounded px-1.5 py-0.5 text-xs font-medium ${tones[tone]}`}>{children}</span>
}

export function Card({ title, children, aside }: { title?: string; children: ReactNode; aside?: ReactNode }) {
  return (
    <section className="rounded-lg border border-slate-200 bg-white p-4 shadow-sm sm:p-5">
      {title && (
        <div className="mb-3 flex items-baseline justify-between gap-3">
          <h2 className="text-base font-semibold text-slate-900">{title}</h2>
          {aside}
        </div>
      )}
      {children}
    </section>
  )
}

export function ExternalLink({ href, children }: { href: string | null; children: ReactNode }) {
  if (!href) return <span>{children}</span>
  return (
    <a href={href} target="_blank" rel="noreferrer noopener" className="text-blue-700 underline-offset-2 hover:underline">
      {children}
    </a>
  )
}
