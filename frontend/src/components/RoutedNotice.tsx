import type { Routed } from '../types'

// Fixed wording per label: the router's own words are never shown.
const MESSAGES = {
  zoho_question: {
    title: 'This looks like a question about Zoho, not client notes',
    body: 'ZORA drafts plan recommendations from notes about a client’s business and needs. It does not answer questions about Zoho products yet. Paste the client’s meeting notes or requirements to get a draft.',
  },
  off_topic: {
    title: 'This does not seem to be about Zoho Books, Billing or Procurement',
    body: 'ZORA covers accounting, invoicing, subscription billing and purchasing needs. If these are client notes for those products, send them anyway.',
  },
} as const

export function RoutedNotice({ result, onSendAnyway }: { result: Routed; onSendAnyway: () => void }) {
  const message = MESSAGES[result.route]
  const warnings = result.notices.filter((n) => n.severity === 'high')
  return (
    <div className="space-y-3 rounded-lg border border-zoho-blue/30 bg-zoho-blue/5 p-4 sm:p-5" role="status">
      <div className="text-base font-semibold text-slate-900">{message.title}</div>
      <p className="text-sm text-slate-700">{message.body}</p>
      {warnings.length > 0 && (
        <ul className="space-y-1 pl-5 text-sm text-red-900">
          {warnings.map((n, i) => (
            <li key={i} className="list-disc">
              {n.message}
            </li>
          ))}
        </ul>
      )}
      <div className="flex flex-wrap items-center gap-3">
        <button
          type="button"
          onClick={onSendAnyway}
          className="rounded-md border border-zoho-blue px-3 py-1.5 text-sm font-medium text-zoho-blue hover:bg-zoho-blue/10"
        >
          Treat as client notes anyway
        </button>
        <span className="text-xs text-slate-500">This check is made by AI and can be wrong.</span>
      </div>
    </div>
  )
}
