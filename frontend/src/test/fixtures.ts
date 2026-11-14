import type { Answer, Assessment } from '../types'

// Invented test data, never real Zoho facts.
export function assessment(overrides: Partial<Assessment> = {}): Assessment {
  const check = (outcome: 'pass' | 'fail' | 'conditional', unverified = false) => ({
    requirement: 1,
    feature: 'Approvals',
    outcome,
    reason: outcome === 'pass' ? 'Included.' : 'Not included in this plan.',
    unverified,
    availability: outcome === 'pass' ? 'included' : 'not_included',
    source_url: 'https://www.zoho.com/in/test-plans',
    verified_at: '2026-11-01',
  })
  return {
    kind: 'assessment',
    notes_fingerprint: 'abc123',
    created_at: '2026-11-08T10:00:00+00:00',
    notices: [{ code: 'quote_not_found', message: 'Requirement 1 quote not found.', requirement: 1, severity: 'medium' }],
    requirements: [
      {
        number: 1,
        text: 'Managers approve sales orders',
        quote: 'managers approve',
        quote_found: true,
        kind: 'explicit',
        mandatory: true,
        quantity: null,
        quantity_unit: null,
        features: [{ product: 'Zoho Books', feature: 'Approvals' }],
      },
    ],
    products: [
      {
        product: 'Zoho Books',
        mandatory: [1],
        optional: [],
        recommended: 'Test Plan 2',
        recommended_outcome: 'pass',
        plans: [
          { plan: 'Test Plan 1', plan_order: 1, outcome: 'fail', checks: [check('fail')], optional_checks: [] },
          { plan: 'Test Plan 2', plan_order: 2, outcome: 'pass', checks: [check('pass')], optional_checks: [] },
        ],
      },
    ],
    evidence: [
      {
        requirement: 1,
        good: true,
        results: [
          { product: 'Zoho Books', url: 'https://www.zoho.com/in/books/help/x/', heading_path: 'Approvals > Set up', similarity: 0.81, example_amounts: true },
        ],
      },
    ],
    questions: [{ question: 'How many users?', why: 'Plans limit users.' }],
    unknowns: ['Number of branches'],
    data_version: {
      plan_facts: 2,
      plan_facts_needing_review: 0,
      latest_verified_at: '2026-11-01',
      last_plan_facts_load: null,
      last_documents_run: null,
      last_embeddings_run: null,
      llm_model: 'fake-llm',
      embedding_model: 'fake-model',
      min_similarity: 0.65,
    },
    timings: { extract: 1, eligibility: 0, evidence: 0.1 },
    ...overrides,
  }
}

// Invented test data, never real Zoho facts.
export function answer(overrides: Partial<Answer> = {}): Answer {
  return {
    kind: 'answer',
    notes_fingerprint: 'abc',
    created_at: '2026-11-14T00:00:00Z',
    notices: [],
    good_evidence: true,
    sentences: [{ text: 'Coupons give discounts on plans.', sources: [1] }],
    sources: [
      { number: 1, product: 'Zoho Billing', url: 'https://www.zoho.com/in/billing/help/coupons/', title: 'Coupons', heading_path: 'Coupons > New', example_amounts: true },
      { number: 2, product: 'Zoho Billing', url: 'https://www.zoho.com/in/billing/help/other/', title: 'Other', heading_path: null, example_amounts: false },
    ],
    facts: [
      {
        product: 'Zoho Billing',
        feature: 'Coupon management',
        plans: [
          { plan: 'Test Plan 1', availability: 'not_included', limit_value: null, limit_unit: null, needs_review: false, source_url: 'https://www.zoho.com/in/billing/test-plans', verified_at: '2026-11-01' },
          { plan: 'Test Plan 2', availability: 'limited', limit_value: 10, limit_unit: 'users', needs_review: false, source_url: 'javascript:alert(1)', verified_at: '2026-11-01' },
          { plan: 'Test Plan 3', availability: 'included', limit_value: null, limit_unit: null, needs_review: true, source_url: null, verified_at: '2026-11-01' },
        ],
      },
    ],
    timings: {},
    ...overrides,
  }
}
