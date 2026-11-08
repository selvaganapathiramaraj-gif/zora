/** A four-colour stripe in the theme colours. Deliberately not Zoho's logo. */
export function ColourStripe({ className = 'h-1' }: { className?: string }) {
  return (
    <div className={`flex w-full ${className}`} aria-hidden="true">
      <div className="flex-1 bg-zoho-red" />
      <div className="flex-1 bg-zoho-green" />
      <div className="flex-1 bg-zoho-blue" />
      <div className="flex-1 bg-zoho-yellow" />
    </div>
  )
}

export function Wordmark() {
  return (
    <div>
      <div className="text-xl font-bold tracking-tight text-slate-900">
        ZOR<span className="text-zoho-blue">A</span>
      </div>
      <div className="text-xs text-slate-500">Zoho product recommendations · Books, Billing, Procurement · India</div>
    </div>
  )
}

export function Disclaimer() {
  return <p className="text-xs text-slate-400">An internal partner tool. Not an official Zoho product.</p>
}
