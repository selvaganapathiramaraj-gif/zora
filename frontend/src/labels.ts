import type { Outcome } from './types'

export const OUTCOME_LABEL: Record<Outcome, string> = {
  pass: 'Pass',
  conditional: 'Conditional',
  fail: 'Fail',
}
