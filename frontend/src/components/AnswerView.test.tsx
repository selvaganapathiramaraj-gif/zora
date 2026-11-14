import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { answer } from '../test/fixtures'
import { AnswerView } from './AnswerView'

describe('AnswerView', () => {
  it('shows the AI sentences with their cited sources only', () => {
    render(<AnswerView answer={answer()} onSendAsNotes={() => {}} />)
    expect(screen.getByText(/Coupons give discounts on plans\./)).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Coupons > New' })).toHaveAttribute('href', 'https://www.zoho.com/in/billing/help/coupons/')
    expect(screen.queryByText('Other')).not.toBeInTheDocument() // not cited
    expect(screen.getByText(/amounts on this page are examples/)).toBeInTheDocument()
  })

  it('shows plan facts in plain words and links only http(s) sources', () => {
    render(<AnswerView answer={answer()} onSendAsNotes={() => {}} />)
    expect(screen.getByText(/Not included/)).toBeInTheDocument()
    expect(screen.getByText(/Up to 10 users/)).toBeInTheDocument()
    expect(screen.getByText(/Needs re-checking/)).toBeInTheDocument() // needs_review wins over "included"
    const links = screen.getAllByRole('link', { name: 'Zoho' })
    expect(links).toHaveLength(1)
    expect(links[0]).toHaveAttribute('href', 'https://www.zoho.com/in/billing/test-plans')
  })

  it('renders model text as text, never as HTML', () => {
    const { container } = render(
      <AnswerView answer={answer({ sentences: [{ text: '<img src=x onerror=alert(1)>', sources: [1] }] })} onSendAsNotes={() => {}} />,
    )
    expect(container.querySelector('img')).toBeNull()
    expect(screen.getByText(/<img src=x/)).toBeInTheDocument()
  })

  it('says so when no help page answers, and still shows the plan facts', () => {
    render(<AnswerView answer={answer({ sentences: [], sources: [], good_evidence: false })} onSendAsNotes={() => {}} />)
    expect(screen.getByText(/No Zoho help article matches this question closely enough/)).toBeInTheDocument()
    expect(screen.getByText('Zoho Billing: Coupon management')).toBeInTheDocument()
  })

  it('shows removal notices and can send the text as client notes', async () => {
    const onSend = vi.fn()
    const notice = { code: 'answer_absence_removed', message: 'Removed 1 sentence.', requirement: null, severity: 'medium' as const }
    render(<AnswerView answer={answer({ notices: [notice] })} onSendAsNotes={onSend} />)
    expect(screen.getByText('Removed 1 sentence.')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: /These are client notes/ }))
    expect(onSend).toHaveBeenCalled()
  })
})
