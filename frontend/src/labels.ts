import type { Check, Kind, Outcome } from './types'

// Plain words for consultants. The system's own terms stay in the API.
export const OUTCOME_LABEL: Record<Outcome, string> = {
  pass: 'Fits',
  conditional: 'Fits, check',
  fail: "Doesn't fit",
}

export const KIND_LABEL: Record<Kind, string> = {
  explicit: 'Said in the notes',
  inferred: 'Our reading',
  assumption: 'A guess',
}

/** One short plain sentence for a plan check, built only from the stored fact. */
export function plainReason(check: Check): string {
  if (check.unverified || check.availability === null || check.availability === 'unknown') {
    return 'Not confirmed yet in our plan data.'
  }
  const limit = /Limited to ([^;]+);/.exec(check.reason)?.[1]
  switch (check.availability) {
    case 'included':
      return 'Included.'
    case 'limited': {
      const need = /the client needs (\d+)/.exec(check.reason)?.[1]
      const unpublished = /covers ([^.]+)\./.exec(check.reason)?.[1]
      if (check.outcome === 'conditional' && unpublished) {
        return `No published limit. Confirm with Zoho that it covers ${unpublished}.`
      }
      if (check.outcome === 'conditional' && !limit) return 'Only partly included. Check the source for what it covers.'
      if (check.outcome === 'conditional') return `Allows ${limit ?? 'a limited number'}. Confirm the client's number.`
      return need ? `Allows ${limit}; the client needs ${need}.` : `Allows ${limit}.`
    }
    case 'available_as_addon':
      return 'Needs a paid add-on.'
    case 'requires_integration':
      return 'Needs another app connected.'
    case 'requires_custom_development':
      return 'Needs custom development.'
    case 'not_included':
      return 'Not in this plan.'
    case 'not_applicable':
      return 'Does not apply to this product.'
    default:
      return check.reason
  }
}
