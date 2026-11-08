import { safeUrl } from '../api'
import type { Assessment, Notice, ProductResult, Requirement, Severity } from '../types'
import { PlanGrid } from './PlanGrid'
import { Card, ExternalLink, OutcomeBadge, Tag } from './ui'

const SEVERITY_STYLE: Record<Severity, string> = {
  high: 'border-zoho-red/30 bg-zoho-red/10 text-red-900',
  medium: 'border-zoho-yellow/50 bg-zoho-yellow/15 text-amber-950',
  info: 'border-slate-200 bg-slate-50 text-slate-700',
}
const SEVERITY_ORDER: Record<Severity, number> = { high: 0, medium: 1, info: 2 }
const KIND_LABEL = { explicit: 'Stated', inferred: 'Inferred', assumption: 'Assumption' } as const

function Notices({ notices }: { notices: Notice[] }) {
  if (notices.length === 0) return null
  const sorted = [...notices].sort((a, b) => SEVERITY_ORDER[a.severity] - SEVERITY_ORDER[b.severity])
  return (
    <Card title={`Warnings (${notices.length})`}>
      <ul className="space-y-2">
        {sorted.map((n, i) => (
          <li key={i} className={`rounded-md border px-3 py-2 text-sm ${SEVERITY_STYLE[n.severity]}`}>
            {n.message}
          </li>
        ))}
      </ul>
    </Card>
  )
}

function productSummary(product: ProductResult): string {
  if (product.mandatory.length === 0) return 'Only optional requirements map here, so no plan is suggested.'
  if (product.plans.length === 0) return 'No plans are loaded for this product.'
  if (!product.recommended) return 'No plan meets every must-have requirement with verified facts.'
  return product.recommended_outcome === 'pass'
    ? 'The lowest plan that meets every must-have requirement.'
    : 'The lowest plan that fits, with conditions: see the plan check.'
}

function Recommendations({ assessment }: { assessment: Assessment }) {
  const caution = assessment.notices.some((n) => n.code === 'unused_count')
  return (
    <Card title="Recommendation">
      {assessment.products.length === 0 ? (
        <p className="text-sm text-slate-600">No product could be checked: no requirement matched a verified catalogue feature.</p>
      ) : (
        <div className="grid gap-3 sm:grid-cols-2">
          {assessment.products.map((p) => (
            <div key={p.product} className="rounded-md border border-slate-200 p-3">
              <div className="text-sm text-slate-500">{p.product}</div>
              <div className="mt-0.5 flex items-center gap-2">
                <span className="text-lg font-semibold">{p.recommended ?? 'No plan'}</span>
                {p.recommended_outcome && <OutcomeBadge outcome={p.recommended_outcome} />}
              </div>
              <p className="mt-1 text-sm text-slate-600">{productSummary(p)}</p>
            </div>
          ))}
        </div>
      )}
      {caution && (
        <p className="mt-3 rounded-md border border-zoho-red/30 bg-zoho-red/10 px-3 py-2 text-sm text-red-900">
          <strong>Caution:</strong> the notes mention a number of users or locations that the plan check did not use.
          A higher plan may be needed. See Warnings.
        </p>
      )}
    </Card>
  )
}

function Requirements({ requirements, notices }: { requirements: Requirement[]; notices: Notice[] }) {
  return (
    <Card title={`Requirements read from the notes (${requirements.length})`} aside={<span className="text-xs text-slate-500">Check these against the notes</span>}>
      <div className="overflow-x-auto">
        <table className="w-full text-left text-sm">
          <thead className="text-slate-600">
            <tr className="border-b border-slate-200">
              <th className="p-2 font-medium">#</th>
              <th className="p-2 font-medium">Requirement</th>
              <th className="p-2 font-medium">Source</th>
              <th className="p-2 font-medium">Must have</th>
              <th className="p-2 font-medium">Quantity</th>
              <th className="p-2 font-medium">Mapped features</th>
            </tr>
          </thead>
          <tbody>
            {requirements.map((r) => {
              const own = notices.filter((n) => n.requirement === r.number)
              return (
                <tr key={r.number} className="border-b border-slate-100 align-top">
                  <td className="p-2 text-slate-500">{r.number}</td>
                  <td className="p-2">
                    <div>{r.text}</div>
                    {r.quote && <div className="mt-0.5 text-xs italic text-slate-500">“{r.quote}”</div>}
                    {own.map((n, i) => (
                      <div key={i} className="mt-1 text-xs text-amber-800">⚠ {n.message}</div>
                    ))}
                  </td>
                  <td className="p-2">
                    <Tag tone={r.kind === 'explicit' ? 'blue' : r.kind === 'assumption' ? 'amber' : 'slate'}>{KIND_LABEL[r.kind]}</Tag>
                    {r.quote_found && <div className="mt-1 text-xs text-zoho-green">quote checked</div>}
                  </td>
                  <td className="p-2">{r.mandatory ? 'Yes' : 'No'}</td>
                  <td className="p-2 whitespace-nowrap">{r.quantity !== null ? `${r.quantity} ${r.quantity_unit ?? ''}` : ''}</td>
                  <td className="p-2 text-slate-700">
                    {r.features.length === 0 ? (
                      <span className="text-slate-400">none (not checked)</span>
                    ) : (
                      r.features.map((f) => <div key={`${f.product}${f.feature}`}>{f.product}: {f.feature}</div>)
                    )}
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
    </Card>
  )
}

function EvidenceList({ assessment }: { assessment: Assessment }) {
  return (
    <Card title="Evidence from Zoho help pages" aside={<span className="text-xs text-slate-500">Supporting only; never decides a plan</span>}>
      <div className="divide-y divide-slate-100">
        {assessment.evidence.map((e) => (
          <details key={e.requirement} className="py-2">
            <summary className="cursor-pointer text-sm">
              <span className="text-slate-500">#{e.requirement}</span> {assessment.requirements[e.requirement - 1]?.text}{' '}
              {e.good ? <Tag tone="blue">{e.results.length} source(s)</Tag> : <Tag>No good evidence</Tag>}
            </summary>
            {e.good && (
              <ul className="mt-2 space-y-1 pl-4 text-sm">
                {e.results.map((hit, i) => (
                  <li key={i}>
                    <ExternalLink href={safeUrl(hit.url)}>{hit.heading_path ?? hit.url}</ExternalLink>{' '}
                    <span className="text-xs text-slate-500">
                      {hit.product}
                      {hit.similarity !== null && `, similarity ${hit.similarity.toFixed(2)}`}
                    </span>
                    {hit.example_amounts && <div className="text-xs text-amber-800">Contains example amounts, not Zoho prices.</div>}
                  </li>
                ))}
              </ul>
            )}
          </details>
        ))}
      </div>
    </Card>
  )
}

function Questions({ assessment }: { assessment: Assessment }) {
  return (
    <Card title="Questions for the client">
      {assessment.questions.length === 0 && assessment.unknowns.length === 0 ? (
        <p className="text-sm text-slate-600">None.</p>
      ) : (
        <ul className="list-disc space-y-1.5 pl-5 text-sm">
          {assessment.questions.map((q, i) => (
            <li key={i}>
              {q.question} {q.why && <span className="text-slate-500">Why: {q.why}</span>}
            </li>
          ))}
          {assessment.unknowns.map((u, i) => (
            <li key={`u${i}`} className="text-slate-700">
              {u} <Tag>Not in the notes</Tag>
            </li>
          ))}
        </ul>
      )}
    </Card>
  )
}

function DataUsed({ assessment }: { assessment: Assessment }) {
  const v = assessment.data_version
  const date = (value: string | null) => (value ? value.slice(0, 16).replace('T', ' ') : 'never')
  const seconds = Object.entries(assessment.timings).map(([k, s]) => `${k} ${s.toFixed(0)}s`).join(', ')
  return (
    <details className="rounded-lg border border-slate-200 bg-white p-4 text-sm text-slate-600">
      <summary className="cursor-pointer font-medium text-slate-800">Limitations and data used</summary>
      <ul className="mt-2 list-disc space-y-1 pl-5">
        <li>No prices or costs are calculated in this version.</li>
        <li>Amounts in help pages are examples (often for a sample company), not Zoho prices.</li>
        <li>Requirements were read by a local language model and may be incomplete; check them against the notes.</li>
        <li>
          Plan facts: {v.plan_facts} ({v.plan_facts_needing_review} needing review), latest verified {v.latest_verified_at ?? 'n/a'},
          last loaded {date(v.last_plan_facts_load)}
        </li>
        <li>Help pages: last fetched {date(v.last_documents_run)}, last embedded {date(v.last_embeddings_run)}</li>
        <li>
          Models: {v.llm_model} (reading notes), {v.embedding_model} (search, evidence threshold {v.min_similarity ?? 'n/a'})
        </li>
        <li>Time taken: {seconds}. Notes fingerprint {assessment.notes_fingerprint}.</li>
      </ul>
    </details>
  )
}

export function Report({ assessment }: { assessment: Assessment }) {
  return (
    <div className="space-y-4">
      <div className="rounded-lg border border-zoho-yellow/60 bg-zoho-yellow/15 px-4 py-3 text-sm text-amber-950">
        <strong>Draft for consultant review.</strong> Not a final proposal until a consultant approves it. Plan
        eligibility comes only from verified plan facts; help pages are supporting evidence.
      </div>
      <Notices notices={assessment.notices} />
      <Recommendations assessment={assessment} />
      {assessment.products
        .filter((p) => p.plans.length > 0)
        .map((p) => (
          <Card key={p.product} title={`${p.product}: plan check`}>
            <PlanGrid product={p} requirements={assessment.requirements} />
          </Card>
        ))}
      <Requirements requirements={assessment.requirements} notices={assessment.notices} />
      <Questions assessment={assessment} />
      <EvidenceList assessment={assessment} />
      <DataUsed assessment={assessment} />
    </div>
  )
}
