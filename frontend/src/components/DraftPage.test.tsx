import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { answer, assessment } from '../test/fixtures'
import { DraftPage, MAX_NOTES_CHARS } from './DraftPage'

function respond(status: number, body: unknown) {
  const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify(body), { status }))
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
}

afterEach(() => vi.unstubAllGlobals())

describe('DraftPage', () => {
  it('sends the notes and shows the report', async () => {
    const fetchMock = respond(200, assessment())
    render(<DraftPage />)
    await userEvent.type(screen.getByLabelText('Client notes'), 'Managers approve orders')
    await userEvent.click(screen.getByRole('button', { name: 'Create draft' }))

    expect(await screen.findByText(/Draft for you to review/)).toBeInTheDocument()
    const [url, init] = fetchMock.mock.calls[0]
    expect(url).toBe('/api/drafts')
    expect(JSON.parse(init.body)).toEqual({ notes: 'Managers approve orders' })
  })

  it('explains when the text is not client notes, and can send it anyway', async () => {
    const routed = { kind: 'routed', route: 'zoho_question', notes_fingerprint: 'x', created_at: '2026-11-11T00:00:00Z', notices: [] }
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(new Response(JSON.stringify(routed), { status: 200 }))
      .mockResolvedValueOnce(new Response(JSON.stringify(assessment()), { status: 200 }))
    vi.stubGlobal('fetch', fetchMock)
    render(<DraftPage />)
    await userEvent.type(screen.getByLabelText('Client notes'), 'What is the difference between Billing and Books?')
    await userEvent.click(screen.getByRole('button', { name: 'Create draft' }))

    expect(await screen.findByText(/looks like a question about Zoho/)).toBeInTheDocument()
    expect(screen.queryByText(/Draft for you to review/)).not.toBeInTheDocument()

    await userEvent.click(screen.getByRole('button', { name: 'Treat as client notes anyway' }))
    expect(await screen.findByText(/Draft for you to review/)).toBeInTheDocument()
    expect(JSON.parse(fetchMock.mock.calls[1][1].body)).toEqual({
      notes: 'What is the difference between Billing and Books?',
      as_notes: true,
    })
  })

  it('asks a question directly and shows the answer', async () => {
    const fetchMock = respond(200, answer())
    render(<DraftPage />)
    await userEvent.type(screen.getByLabelText('Client notes'), 'Does Billing support coupons?')
    await userEvent.click(screen.getByRole('button', { name: 'Ask a question' }))

    expect(await screen.findByText(/Answer from Zoho's help pages/)).toBeInTheDocument()
    expect(JSON.parse(fetchMock.mock.calls[0][1].body)).toEqual({ notes: 'Does Billing support coupons?', as_question: true })
  })

  it('shows the server message when the draft fails', async () => {
    respond(502, { detail: 'The draft could not be created. Check that Ollama is running.' })
    render(<DraftPage />)
    await userEvent.type(screen.getByLabelText('Client notes'), 'notes')
    await userEvent.click(screen.getByRole('button', { name: 'Create draft' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Check that Ollama is running')
  })

  it('does not submit empty or oversized notes', async () => {
    const fetchMock = respond(200, assessment())
    render(<DraftPage />)
    const button = screen.getByRole('button', { name: 'Create draft' })
    expect(button).toBeDisabled()
    const box = screen.getByLabelText('Client notes')
    await userEvent.click(box)
    await userEvent.paste('x'.repeat(MAX_NOTES_CHARS + 1))
    expect(button).toBeDisabled()
    expect(fetchMock).not.toHaveBeenCalled()
  })

  it('never saves the notes in browser storage', async () => {
    respond(200, assessment())
    const setItem = vi.spyOn(Storage.prototype, 'setItem')
    render(<DraftPage />)
    await userEvent.type(screen.getByLabelText('Client notes'), 'secret client notes')
    await userEvent.click(screen.getByRole('button', { name: 'Create draft' }))
    await screen.findByText(/Draft for you to review/)
    expect(setItem).not.toHaveBeenCalled()
  })
})
