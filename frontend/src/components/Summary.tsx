import { plainReason } from '../labels'
import { alternatives } from '../products'
import type { Assessment, Check, Notice, ProductResult } from '../types'
import { OutcomeBadge } from './ui'

interface Line {
  requirement: number
  text: string
  reason: string
}

/** Sort each need in the suggested plan into fits / check / doesn't fit, in plain words. */
function sortNeeds(product: ProductResult, assessment: Assessment) {
  const plan = product.plans.find((p) => p.plan === product.recommended)
  const fits: Line[] = []
  const check: Line[] = []
  const missing: Line[] = []
  if (!plan) return { fits, check, missing }
  const byRequirement = new Map<number, Check[]>()
  for (const c of [...plan.checks, ...plan.optional_checks]) {
    byRequirement.set(c.requirement, [...(byRequirement.get(c.requirement) ?? []), c])
  }
  for (const [requirement, checks] of [...byRequirement].sort(([a], [b]) => a - b)) {
    const text = assessment.requirements[requirement - 1]?.text ?? checks[0].feature
    const worst = checks.find((c) => c.outcome === 'fail') ?? checks.find((c) => c.outcome === 'conditional') ?? checks[0]
    const line = { requirement, text, reason: plainReason(worst) }
    if (worst.outcome === 'pass') fits.push(line)
    else if (worst.outcome === 'conditional') check.push(line)
    else missing.push(line)
  }
  return { fits, check, missing }
}

// What the consultant should do, in plain words. Corrections the system made
// on its own are summed up in one line; the details stay in "full details".
const SELF_CORRECTIONS = new Set(['quote_not_found', 'quantity_dropped', 'unknown_feature', 'model_product_claim'])

function pleaseCheck(notices: Notice[]): string[] {
  const lines = notices
    .filter((n) => n.severity !== 'info' && !SELF_CORRECTIONS.has(n.code))
    .map((n) => n.message)
  if (notices.some((n) => SELF_CORRECTIONS.has(n.code))) {
    lines.push('The system corrected parts of the AI’s reading of the notes. Check the needs in full details.')
  }
  return lines
}

function NeedList({ title, tone, items }: { title: string; tone: 'fit' | 'check' | 'miss'; items: Line[] }) {
  if (items.length === 0) return null
  const style = { fit: 'text-zoho-green', check: 'text-amber-700', miss: 'text-zoho-red' }[tone]
  const mark = { fit: '✔', check: '⚠', miss: '✖' }[tone]
  return (
    <div>
      <div className={`text-sm font-semibold ${style}`}>
        {mark} {title}
      </div>
      <ul className="mt-1 space-y-1 pl-5 text-sm">
        {items.map((item) => (
          <li key={item.requirement} className="list-disc">
            {item.text}
            {tone !== 'fit' && <span className="text-slate-500"> – {item.reason}</span>}
          </li>
        ))}
      </ul>
    </div>
  )
}

function ProductSummary({ product, assessment }: { product: ProductResult; assessment: Assessment }) {
  if (!product.recommended) {
    const why =
      product.mandatory.length === 0
        ? 'Only nice-to-have needs point to this product, so no plan is suggested.'
        : product.plans.length === 0
          ? 'We have no plan data for this product yet.'
          : 'No plan meets every must-have need with confirmed plan data. A consultant needs to decide.'
    return (
      <div className="rounded-lg border border-slate-200 bg-white p-4">
        <div className="text-sm text-slate-500">{product.product}</div>
        <div className="mt-1 text-base font-semibold">No plan suggested</div>
        <p className="mt-1 text-sm text-slate-600">{why}</p>
      </div>
    )
  }
  const { fits, check, missing } = sortNeeds(product, assessment)
  const total = fits.length + check.length + missing.length
  return (
    <div className="rounded-lg border border-zoho-blue/30 bg-white p-4 shadow-sm">
      <div className="text-sm text-slate-500">{product.product}</div>
      <div className="mt-0.5 flex flex-wrap items-center gap-2">
        <span className="text-xl font-semibold">{product.recommended}</span>
        {product.recommended_outcome && <OutcomeBadge outcome={product.recommended_outcome} />}
      </div>
      <p className="mt-1 text-sm text-slate-600">
        The lowest plan that fits. It covers {fits.length} of {total} needs from the notes
        {check.length > 0 ? `; ${check.length} to check` : ''}.
      </p>
      <div className="mt-3 space-y-3">
        <NeedList title="Fits" tone="fit" items={fits} />
        <NeedList title="Check with the client" tone="check" items={check} />
        <NeedList title="Not covered by this plan" tone="miss" items={missing} />
      </div>
    </div>
  )
}

export function Summary({ assessment }: { assessment: Assessment }) {
  const checks = pleaseCheck(assessment.notices)
  const unmatched = assessment.requirements.filter((r) => r.features.length === 0)
  const choices = alternatives(assessment.products)
  return (
    <div className="space-y-4">
      {checks.length > 0 && (
        <div className="rounded-lg border border-zoho-red/30 bg-zoho-red/5 p-4">
          <div className="text-sm font-semibold text-red-900">Please check</div>
          <ul className="mt-1 space-y-1 pl-5 text-sm text-red-900">
            {checks.map((line, i) => (
              <li key={i} className="list-disc">
                {line}
              </li>
            ))}
          </ul>
        </div>
      )}

      {assessment.products.length === 0 ? (
        <div className="rounded-lg border border-slate-200 bg-white p-4 text-sm text-slate-600">
          None of the needs matched a Zoho feature in our plan data, so no plan could be suggested.
        </div>
      ) : (
        <>
        {choices.map((names) => (
          <div key={names.join()} className="rounded-lg border border-zoho-blue/30 bg-zoho-blue/5 p-4 text-sm text-slate-800">
            <span className="font-semibold">Choose one: </span>
            {names.join(' and ')} each cover the same needs from the notes, so they are alternatives. The client
            probably needs only one of them. Decide with the client which suits their business.
          </div>
        ))}
        <div className="grid gap-4 md:grid-cols-2">
          {assessment.products.map((p) => (
            <ProductSummary key={p.product} product={p} assessment={assessment} />
          ))}
        </div>
        </>
      )}

      {unmatched.length > 0 && (
        <div className="rounded-lg border border-slate-200 bg-white p-4">
          <div className="text-sm font-semibold">Not checked against any plan</div>
          <p className="mt-0.5 text-xs text-slate-500">We could not match these to a Zoho feature in our plan data. Check them yourself.</p>
          <ul className="mt-1 space-y-1 pl-5 text-sm">
            {unmatched.map((r) => (
              <li key={r.number} className="list-disc">
                {r.text}
              </li>
            ))}
          </ul>
        </div>
      )}

      {(assessment.questions.length > 0 || assessment.unknowns.length > 0) && (
        <div className="rounded-lg border border-slate-200 bg-white p-4">
          <div className="text-sm font-semibold">Ask the client</div>
          <ul className="mt-1 space-y-1 pl-5 text-sm">
            {assessment.questions.map((q, i) => (
              <li key={i} className="list-disc">
                {q.question}
              </li>
            ))}
            {assessment.unknowns.map((u, i) => (
              <li key={`u${i}`} className="list-disc text-slate-700">
                {u}
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  )
}
