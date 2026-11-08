import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import { assessment } from '../test/fixtures'
import { Report } from './Report'

describe('Report', () => {
  it('shows the suggested plan and always the draft banner', () => {
    render(<Report assessment={assessment()} />)
    expect(screen.getByText(/Draft for consultant review/)).toBeInTheDocument()
    const recommendation = screen.getByRole('heading', { name: 'Recommendation' }).closest('section')!
    expect(within(recommendation).getByText('Test Plan 2')).toBeInTheDocument()
  })

  it('marks the suggested plan column and explains a cell when clicked', async () => {
    render(<Report assessment={assessment()} />)
    expect(screen.getByText('Suggested')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Test Plan 1, Approvals: Fail' }))
    const detail = screen.getByRole('status')
    expect(detail).toHaveTextContent('Not included in this plan.')
    expect(within(detail).getByRole('link')).toHaveAttribute('href', 'https://www.zoho.com/in/test-plans')
    expect(detail).toHaveTextContent('verified 2026-11-01')
  })

  it('shows unverified facts as a question mark, never as supported', () => {
    const a = assessment()
    a.products[0].plans[1].checks[0] = { ...a.products[0].plans[1].checks[0], outcome: 'fail', unverified: true }
    render(<Report assessment={a} />)
    expect(screen.getByRole('button', { name: 'Test Plan 2, Approvals: Fail, unverified' })).toHaveTextContent('?')
  })

  it('renders text from notes or the model as text, never as HTML', () => {
    const a = assessment()
    a.requirements[0].text = '<img src=x onerror="alert(1)">'
    a.questions = [{ question: '<script>alert(1)</script>', why: '' }]
    const { container } = render(<Report assessment={a} />)
    expect(container.querySelector('img')).toBeNull()
    expect(container.querySelector('script')).toBeNull()
    expect(screen.getAllByText('<img src=x onerror="alert(1)">').length).toBeGreaterThan(0)
  })

  it('never turns a non-http link into a clickable link', () => {
    const a = assessment()
    a.evidence[0].results[0].url = 'javascript:alert(1)'
    const { container } = render(<Report assessment={a} />)
    expect(container.querySelector('a[href^="javascript"]')).toBeNull()
  })

  it('shows a caution under the recommendation when a count was not used', () => {
    const a = assessment({
      notices: [{ code: 'unused_count', message: 'The notes mention 4 users…', requirement: null, severity: 'high' }],
    })
    render(<Report assessment={a} />)
    const recommendation = screen.getByRole('heading', { name: 'Recommendation' }).closest('section')!
    expect(within(recommendation).getByText(/Caution:/)).toBeInTheDocument()
  })

  it('labels evidence with example amounts and shows warnings beside their requirement', () => {
    render(<Report assessment={assessment()} />)
    expect(screen.getByText('Contains example amounts, not Zoho prices.')).toBeInTheDocument()
    expect(screen.getByText('⚠ Requirement 1 quote not found.')).toBeInTheDocument()
  })
})
