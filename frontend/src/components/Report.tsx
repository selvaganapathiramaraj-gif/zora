import { useState } from 'react'
import { safeUrl } from '../api'
import { KIND_LABEL } from '../labels'
import type { Assessment, Notice, Requirement, Severity } from '../types'
import { PlanGrid } from './PlanGrid'
import { Summary } from './Summary'
import { Card, ExternalLink, Tag } from './ui'

const SEVERITY_STYLE: Record<Severity, string> = {
  high: 'border-zoho-red/30 bg-zoho-red/10 text-red-900',
  medium: 'border-zoho-yellow/50 bg-zoho-yellow/15 text-amber-950',
  info: 'border-slate-200 bg-slate-50 text-slate-700',
}
const SEVERITY_ORDER: Record<Severity, number> = { high: 0, medium: 1, info: 2 }

function Notices({ notices }: { notices: Notice[] }) {
  if (notices.length === 0) return null
  const sorted = [...notices].sort((a, b) => SEVERITY_ORDER[a.severity] - SEVERITY_ORDER[b.severity])
  return (
    <Card title={`All notes from the system (${notices.length})`}>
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

function Requirements({ requirements, notices }: { requirements: Requirement[]; notices: Notice[] }) {
  return (
    <Card title={`What we read from the notes (${requirements.length})`} aside={<span className="text-xs text-slate-500">Compare with the original notes</span>}>
      <div className="overflow-x-auto">
        <table className="w-full text-left text-sm">
          <thead className="text-slate-600">
            <tr className="border-b border-slate-200">
              <th className="p-2 font-medium">#</th>
              <th className="p-2 font-medium">Need</th>
              <th className="p-2 font-medium">How we know</th>
              <th className="p-2 font-medium">Must have?</th>
              <th className="p-2 font-medium">Number</th>
              <th className="p-2 font-medium">Zoho feature</th>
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
                    {r.quote && <div className="mt-0.5 text-xs italic text-slate-500">From the notes: “{r.quote}”</div>}
                    {own.map((n, i) => (
                      <div key={i} className="mt-1 text-xs text-amber-800">⚠ {n.message}</div>
                    ))}
                  </td>
                  <td className="p-2">
                    <Tag tone={r.kind === 'explicit' ? 'blue' : r.kind === 'assumption' ? 'amber' : 'slate'}>{KIND_LABEL[r.kind]}</Tag>
                  </td>
                  <td className="p-2">{r.mandatory ? 'Yes' : 'Nice to have'}</td>
                  <td className="p-2 whitespace-nowrap">{r.quantity !== null ? `${r.quantity} ${r.quantity_unit ?? ''}` : ''}</td>
                  <td className="p-2 text-slate-700">
                    {r.features.length === 0 ? (
                      <span className="text-slate-400">No match, not checked</span>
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

function HelpArticles({ assessment }: { assessment: Assessment }) {
  return (
    <Card title="Zoho help articles" aside={<span className="text-xs text-slate-500">For reading; they never decide the plan</span>}>
      <div className="divide-y divide-slate-100">
        {assessment.evidence.map((e) => (
          <details key={e.requirement} className="py-2">
            <summary className="cursor-pointer text-sm">
              {assessment.requirements[e.requirement - 1]?.text}{' '}
              {e.good ? <Tag tone="blue">{e.results.length} article(s)</Tag> : <Tag>No matching article</Tag>}
            </summary>
            {e.good && (
              <ul className="mt-2 space-y-1 pl-4 text-sm">
                {e.results.map((hit, i) => (
                  <li key={i}>
                    <ExternalLink href={safeUrl(hit.url)}>{hit.heading_path ?? hit.url}</ExternalLink>{' '}
                    <span className="text-xs text-slate-500">{hit.product}</span>
                    {hit.example_amounts && <div className="text-xs text-amber-800">Its amounts are examples, not Zoho prices.</div>}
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

function AboutThisDraft({ assessment }: { assessment: Assessment }) {
  const v = assessment.data_version
  const date = (value: string | null) => (value ? value.slice(0, 16).replace('T', ' ') : 'never')
  const seconds = Object.entries(assessment.timings).map(([k, s]) => `${k} ${s.toFixed(0)}s`).join(', ')
  return (
    <Card title="About this draft">
      <ul className="list-disc space-y-1 pl-5 text-sm text-slate-600">
        <li>No prices or costs are calculated yet.</li>
        <li>Amounts in help articles are examples, not Zoho prices.</li>
        <li>An AI read the notes and can miss or misread things: compare “What we read from the notes” with the original.</li>
        <li>
          Plan data: {v.plan_facts} facts, last checked on Zoho’s pages {v.latest_verified_at ?? 'n/a'}
          {v.plan_facts_needing_review > 0 && `, ${v.plan_facts_needing_review} waiting to be re-checked`}.
        </li>
        <li>Help articles last updated {date(v.last_documents_run)}.</li>
        <li className="text-xs text-slate-400">
          Technical: {v.llm_model}, {v.embedding_model} (threshold {v.min_similarity ?? 'n/a'}); {seconds}; reference {assessment.notes_fingerprint}.
        </li>
      </ul>
    </Card>
  )
}

export function Report({ assessment }: { assessment: Assessment }) {
  const [details, setDetails] = useState(false)
  return (
    <div className="space-y-4">
      <div className="rounded-lg border border-zoho-yellow/60 bg-zoho-yellow/15 px-4 py-2.5 text-sm text-amber-950">
        <strong>Draft for you to review.</strong> Check it before sharing anything with the client.
      </div>

      <Summary assessment={assessment} />

      <button
        type="button"
        aria-expanded={details}
        onClick={() => setDetails(!details)}
        className="w-full rounded-lg border border-slate-200 bg-white px-4 py-2.5 text-left text-sm font-medium text-zoho-blue hover:bg-slate-50"
      >
        {details ? '▾ Hide full details' : '▸ Show full details'}
        <span className="ml-2 font-normal text-slate-500">compare all plans, sources, what we read, help articles</span>
      </button>

      {details && (
        <div className="space-y-4">
          {assessment.products
            .filter((p) => p.plans.length > 0)
            .map((p) => (
              <Card key={p.product} title={`${p.product}: compare all plans`}>
                <PlanGrid product={p} requirements={assessment.requirements} />
              </Card>
            ))}
          <Requirements requirements={assessment.requirements} notices={assessment.notices} />
          <Notices notices={assessment.notices} />
          <HelpArticles assessment={assessment} />
          <AboutThisDraft assessment={assessment} />
        </div>
      )}
    </div>
  )
}
