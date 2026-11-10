import { useState } from 'react'
import { safeUrl } from '../api'
import { OUTCOME_LABEL, plainReason } from '../labels'
import type { Check, Outcome, ProductResult, Requirement } from '../types'
import { ExternalLink, OutcomeBadge, Tag } from './ui'

const CELL: Record<Outcome, { symbol: string; style: string }> = {
  pass: { symbol: '✓', style: 'bg-zoho-green/10 text-zoho-green hover:bg-zoho-green/20' },
  conditional: { symbol: '!', style: 'bg-zoho-yellow/20 text-amber-800 hover:bg-zoho-yellow/35' },
  fail: { symbol: '✕', style: 'bg-zoho-red/10 text-zoho-red hover:bg-zoho-red/20' },
}

interface Row {
  key: string
  requirement: number
  feature: string
  optional: boolean
}

/** One row per (requirement, feature): must-haves first, then optional ones. */
function rows(product: ProductResult): Row[] {
  const seen = new Map<string, Row>()
  for (const plan of product.plans) {
    const all = [
      ...plan.checks.map((c) => [c, false] as const),
      ...plan.optional_checks.map((c) => [c, true] as const),
    ]
    for (const [check, optional] of all) {
      const key = `${check.requirement}|${check.feature}|${optional}`
      if (!seen.has(key)) seen.set(key, { key, requirement: check.requirement, feature: check.feature, optional })
    }
  }
  return [...seen.values()].sort((a, b) => Number(a.optional) - Number(b.optional) || a.requirement - b.requirement)
}

function findCheck(product: ProductResult, planName: string, row: Row): Check | undefined {
  const plan = product.plans.find((p) => p.plan === planName)
  const list = row.optional ? plan?.optional_checks : plan?.checks
  return list?.find((c) => c.requirement === row.requirement && c.feature === row.feature)
}

export function PlanGrid({ product, requirements }: { product: ProductResult; requirements: Requirement[] }) {
  const [selected, setSelected] = useState<{ plan: string; row: Row } | null>(null)
  const gridRows = rows(product)
  const detail = selected ? findCheck(product, selected.plan, selected.row) : undefined

  if (product.plans.length === 0) {
    return <p className="text-sm text-slate-600">No plans are loaded for {product.product}.</p>
  }

  return (
    <div>
      <div className="overflow-x-auto">
        <table className="w-full border-separate border-spacing-0 text-sm">
          <thead>
            <tr>
              <th className="sticky left-0 z-10 min-w-56 border-b border-slate-200 bg-white p-2 text-left font-medium text-slate-600">
                Need
              </th>
              {product.plans.map((plan) => {
                const suggested = plan.plan === product.recommended
                return (
                  <th
                    key={plan.plan}
                    scope="col"
                    className={`border-b border-slate-200 p-2 text-center align-bottom font-medium ${suggested ? 'bg-zoho-blue/10' : ''}`}
                  >
                    {suggested && <div className="mb-1 text-[11px] font-semibold uppercase tracking-wide text-zoho-blue">Suggested</div>}
                    <div className="whitespace-nowrap text-slate-900">{plan.plan}</div>
                    <div className="mt-1">
                      <OutcomeBadge outcome={plan.outcome} />
                    </div>
                  </th>
                )
              })}
            </tr>
          </thead>
          <tbody>
            {gridRows.map((row) => {
              const requirement = requirements[row.requirement - 1]
              return (
                <tr key={row.key}>
                  <th scope="row" className="sticky left-0 z-10 border-b border-slate-100 bg-white p-2 text-left font-normal">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className="text-slate-500">#{row.requirement}</span>
                      <span className="text-slate-900">{requirement?.text ?? row.feature}</span>
                      {row.optional && <Tag>Nice to have</Tag>}
                    </div>
                    <div className="text-xs text-slate-500">{row.feature}</div>
                  </th>
                  {product.plans.map((plan) => {
                    const check = findCheck(product, plan.plan, row)
                    if (!check) return <td key={plan.plan} className="border-b border-slate-100 p-1 text-center text-slate-300">–</td>
                    const cell = CELL[check.outcome]
                    const isSelected = selected?.plan === plan.plan && selected.row.key === row.key
                    const label = `${plan.plan}, ${row.feature}: ${OUTCOME_LABEL[check.outcome]}${check.unverified ? ', not confirmed' : ''}`
                    return (
                      <td
                        key={plan.plan}
                        className={`border-b border-slate-100 p-1 text-center ${plan.plan === product.recommended ? 'bg-zoho-blue/5' : ''}`}
                      >
                        <button
                          type="button"
                          aria-label={label}
                          aria-pressed={isSelected}
                          onClick={() => setSelected(isSelected ? null : { plan: plan.plan, row })}
                          className={`h-8 w-full min-w-10 rounded font-semibold ${cell.style} ${isSelected ? 'ring-2 ring-zoho-blue' : ''}`}
                        >
                          {check.unverified ? '?' : cell.symbol}
                        </button>
                      </td>
                    )
                  })}
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>

      {detail && selected ? (
        <div className="mt-3 rounded-md border border-slate-200 bg-slate-50 p-3 text-sm" role="status">
          <div className="flex flex-wrap items-center gap-2">
            <span className="font-medium">
              {selected.plan} · {detail.feature}
            </span>
            <OutcomeBadge outcome={detail.outcome} />
            {detail.unverified && <Tag tone="amber">Not confirmed</Tag>}
          </div>
          <p className="mt-1 text-slate-700">{plainReason(detail)}</p>
          {detail.source_url && (
            <p className="mt-1 text-slate-600">
              Checked on: <ExternalLink href={safeUrl(detail.source_url)}>{detail.source_url}</ExternalLink>
              {detail.verified_at && <> on {detail.verified_at}</>}
            </p>
          )}
        </div>
      ) : (
        <p className="mt-2 text-xs text-slate-500">
          ✓ fits · ! fits, check · ✕ doesn't fit · ? not confirmed yet (treated as doesn't fit). Click a box to see why.
        </p>
      )}
    </div>
  )
}
