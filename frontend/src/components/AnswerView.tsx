import { safeUrl } from '../api'
import type { Answer, AnswerPlanFact } from '../types'
import { Card, ExternalLink, Tag } from './ui'

// Plain words for a stored availability. Built only from the verified fact.
function planCell(fact: AnswerPlanFact): { mark: string; text: string; tone: string } {
  if (fact.needs_review) return { mark: '?', text: 'Needs re-checking', tone: 'text-amber-800' }
  switch (fact.availability) {
    case 'included':
      return { mark: '✓', text: 'Included', tone: 'text-zoho-green' }
    case 'limited':
      return {
        mark: '◐',
        text: fact.limit_value !== null ? `Up to ${fact.limit_value} ${fact.limit_unit ?? ''}`.trim() : 'Partly included',
        tone: 'text-amber-800',
      }
    case 'available_as_addon':
      return { mark: '+', text: 'Paid add-on', tone: 'text-amber-800' }
    case 'requires_integration':
      return { mark: '↔', text: 'Needs another app', tone: 'text-amber-800' }
    case 'requires_custom_development':
      return { mark: '⚙', text: 'Custom development', tone: 'text-amber-800' }
    case 'not_included':
      return { mark: '✗', text: 'Not included', tone: 'text-zoho-red' }
    case 'not_applicable':
      return { mark: '–', text: 'Does not apply', tone: 'text-slate-500' }
    default:
      return { mark: '?', text: 'Not confirmed', tone: 'text-slate-500' }
  }
}

export function AnswerView({ answer, onSendAsNotes }: { answer: Answer; onSendAsNotes: () => void }) {
  const cited = new Set(answer.sentences.flatMap((s) => s.sources))
  const sources = answer.sources.filter((s) => cited.has(s.number))
  const warnings = answer.notices.filter((n) => n.code !== 'sent_as_question')
  const found = answer.sentences.length > 0 || answer.facts.length > 0

  return (
    <div className="space-y-4">
      <Card title="Answer from Zoho's help pages" aside={<Tag tone="amber">AI summary, check the sources</Tag>}>
        {answer.sentences.length > 0 ? (
          <ul className="space-y-2 text-sm text-slate-800">
            {answer.sentences.map((s, i) => (
              <li key={i}>
                {s.text}{' '}
                <span className="text-xs text-slate-500">[{s.sources.join(', ')}]</span>
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-sm text-slate-700">
            {answer.good_evidence
              ? 'The help pages found do not answer this clearly, so no AI answer is shown.'
              : 'No Zoho help article matches this question closely enough, so no AI answer is shown.'}
            {answer.facts.length > 0 && ' The verified plan facts below may still help.'}
          </p>
        )}
        {sources.length > 0 && (
          <ol className="mt-3 space-y-1 border-t border-slate-100 pt-3 text-xs text-slate-600">
            {sources.map((s) => (
              <li key={s.number}>
                [{s.number}] {s.product}:{' '}
                <ExternalLink href={safeUrl(s.url)}>{s.heading_path ?? s.title ?? s.url}</ExternalLink>
                {s.example_amounts && <span className="ml-1 text-slate-500">(amounts on this page are examples, not prices)</span>}
              </li>
            ))}
          </ol>
        )}
      </Card>

      {answer.facts.map((feature) => (
        <Card key={`${feature.product}-${feature.feature}`} title={`${feature.product}: ${feature.feature}`} aside={<Tag tone="blue">Verified plan facts</Tag>}>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="text-xs text-slate-500">
                <tr>
                  <th className="py-1 pr-3 font-medium">Plan</th>
                  <th className="py-1 pr-3 font-medium">Availability</th>
                  <th className="py-1 font-medium">Source</th>
                </tr>
              </thead>
              <tbody>
                {feature.plans.map((fact) => {
                  const cell = planCell(fact)
                  return (
                    <tr key={fact.plan} className="border-t border-slate-100">
                      <td className="py-1.5 pr-3 font-medium">{fact.plan}</td>
                      <td className={`py-1.5 pr-3 ${cell.tone}`}>
                        {cell.mark} {cell.text}
                      </td>
                      <td className="py-1.5 text-xs text-slate-500">
                        <ExternalLink href={safeUrl(fact.source_url)}>Zoho</ExternalLink> · checked {fact.verified_at}
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        </Card>
      ))}

      {warnings.length > 0 && (
        <Card title="Please check">
          <ul className="space-y-1 pl-5 text-sm text-slate-700">
            {warnings.map((n, i) => (
              <li key={i} className="list-disc">
                {n.message}
              </li>
            ))}
          </ul>
        </Card>
      )}

      <div className="flex flex-wrap items-center gap-3">
        {!found && <span className="text-sm text-slate-600">ZORA only covers Zoho Books, Billing and Procurement (India).</span>}
        <button
          type="button"
          onClick={onSendAsNotes}
          className="rounded-md border border-zoho-blue px-3 py-1.5 text-sm font-medium text-zoho-blue hover:bg-zoho-blue/10"
        >
          These are client notes: create a draft
        </button>
        <span className="text-xs text-slate-500">Plan facts are checked by people; the summary is written by AI.</span>
      </div>
    </div>
  )
}
