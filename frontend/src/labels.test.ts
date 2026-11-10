import { describe, expect, it } from 'vitest'
import { plainReason } from './labels'
import type { Check } from './types'

const limited = (outcome: Check['outcome'], reason: string): Check => ({
  requirement: 1,
  feature: 'Users',
  outcome,
  reason,
  unverified: false,
  availability: 'limited',
  source_url: null,
  verified_at: null,
})

describe('plainReason for limits', () => {
  it('says to confirm with Zoho when the plan has no published limit', () => {
    const check = limited('conditional', 'No published limit for this plan; confirm with Zoho that it covers 5 users.')
    expect(plainReason(check)).toBe('No published limit. Confirm with Zoho that it covers 5 users.')
  })

  it("asks for the client's number when it is not known", () => {
    const check = limited('conditional', "Limited to 3 users; the client's need is not known in the same unit.")
    expect(plainReason(check)).toBe("Allows 3 users. Confirm the client's number.")
  })

  it('says a limit without a number is only partly included', () => {
    const check = limited('conditional', 'Only partly included in this plan; check the source for what it covers.')
    expect(plainReason(check)).toBe('Only partly included. Check the source for what it covers.')
  })

  it('compares the limit with the stated need', () => {
    expect(plainReason(limited('pass', 'Limited to 10 users; the client needs 5.'))).toBe('Allows 10 users; the client needs 5.')
  })
})
