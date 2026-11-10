import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import { assessment } from '../test/fixtures'
import type { Assessment, Check } from '../types'
import { Report } from './Report'

const openDetails = () => userEvent.click(screen.getByRole('button', { name: /Show full details/ }))

/** A plan with one need per outcome, to test the summary's three lists. */
function mixed(): Assessment {
  const a = assessment()
  const check = (requirement: number, outcome: Check['outcome'], availability: string, reason: string): Check => ({
    requirement, feature: `Feature ${requirement}`, outcome, reason, unverified: false, availability,
    source_url: 'https://www.zoho.com/in/test-plans', verified_at: '2026-11-01',
  })
  const need = (number: number, text: string) => ({ ...a.requirements[0], number, text, features: [{ product: 'Zoho Books', feature: `Feature ${number}` }] })
  a.requirements = [need(1, 'E-invoicing'), need(2, 'Two offices'), need(3, 'Batch tracking'), { ...need(4, 'A dashboard'), features: [] }]
  a.products[0].plans[1] = {
    plan: 'Test Plan 2', plan_order: 2, outcome: 'conditional',
    checks: [
      check(1, 'pass', 'included', 'Included.'),
      check(2, 'conditional', 'limited', "Limited to 3 locations; the client's need is not known in the same unit."),
    ],
    optional_checks: [check(3, 'fail', 'not_included', 'Not included in this plan.')],
  }
  a.products[0].recommended_outcome = 'conditional'
  return a
}

describe('Report summary (default view)', () => {
  it('shows the suggested plan and the review banner, with details hidden', () => {
    render(<Report assessment={assessment()} />)
    expect(screen.getByText(/Draft for you to review/)).toBeInTheDocument()
    expect(screen.getByText('Test Plan 2')).toBeInTheDocument()
    expect(screen.queryByText('Suggested')).not.toBeInTheDocument() // the plan grid is in full details
  })

  it('sorts needs into fits, check and not covered, in plain words', () => {
    render(<Report assessment={mixed()} />)
    expect(screen.getByText(/It covers 1 of 3 needs from the notes; 1 to check/)).toBeInTheDocument()
    const check = screen.getByText(/Check with the client/).parentElement!
    expect(check).toHaveTextContent("Two offices – Allows 3 locations. Confirm the client's number.")
    expect(screen.getByText(/Not covered by this plan/).parentElement!).toHaveTextContent('Batch tracking – Not in this plan.')
    expect(screen.getByText(/Not checked against any plan/).parentElement!).toHaveTextContent('A dashboard')
  })

  it('lists questions for the client and plain warnings', () => {
    const a = assessment({
      notices: [
        { code: 'unused_count', message: 'The notes mention 4 users, but no requirement uses it.', requirement: null, severity: 'high' },
        { code: 'quote_not_found', message: 'Requirement 1 quote not found.', requirement: 1, severity: 'medium' },
      ],
    })
    render(<Report assessment={a} />)
    const box = screen.getByText('Please check').parentElement!
    expect(box).toHaveTextContent('The notes mention 4 users')
    expect(box).toHaveTextContent('The system corrected parts of the AI’s reading')
    expect(box).not.toHaveTextContent('Requirement 1 quote not found.') // technical detail stays in full details
    expect(screen.getByText('Ask the client').parentElement!).toHaveTextContent('How many users?')
  })
})

describe('Report full details', () => {
  it('compares all plans and explains a box in plain words when clicked', async () => {
    render(<Report assessment={assessment()} />)
    await openDetails()
    expect(screen.getByText('Suggested')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: "Test Plan 1, Approvals: Doesn't fit" }))
    const detail = screen.getByRole('status')
    expect(detail).toHaveTextContent('Not in this plan.')
    expect(within(detail).getByRole('link')).toHaveAttribute('href', 'https://www.zoho.com/in/test-plans')
    expect(detail).toHaveTextContent('on 2026-11-01')
  })

  it('shows facts that are not confirmed as a question mark, never as fitting', async () => {
    const a = assessment()
    a.products[0].plans[1].checks[0] = { ...a.products[0].plans[1].checks[0], outcome: 'fail', unverified: true }
    render(<Report assessment={a} />)
    await openDetails()
    expect(screen.getByRole('button', { name: "Test Plan 2, Approvals: Doesn't fit, not confirmed" })).toHaveTextContent('?')
  })

  it('labels help articles with example amounts and shows warnings beside their need', async () => {
    render(<Report assessment={assessment()} />)
    await openDetails()
    expect(screen.getByText('Its amounts are examples, not Zoho prices.')).toBeInTheDocument()
    expect(screen.getByText('⚠ Requirement 1 quote not found.')).toBeInTheDocument()
  })
})

describe('Report safety', () => {
  it('renders text from notes or the model as text, never as HTML', async () => {
    const a = assessment()
    a.requirements[0].text = '<img src=x onerror="alert(1)">'
    a.questions = [{ question: '<script>alert(1)</script>', why: '' }]
    const { container } = render(<Report assessment={a} />)
    await openDetails()
    expect(container.querySelector('img')).toBeNull()
    expect(container.querySelector('script')).toBeNull()
    expect(screen.getAllByText('<img src=x onerror="alert(1)">').length).toBeGreaterThan(0)
  })

  it('never turns a non-http link into a clickable link', async () => {
    const a = assessment()
    a.evidence[0].results[0].url = 'javascript:alert(1)'
    const { container } = render(<Report assessment={a} />)
    await openDetails()
    expect(container.querySelector('a[href^="javascript"]')).toBeNull()
  })
})
