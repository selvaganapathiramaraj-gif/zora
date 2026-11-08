import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { assessment } from '../test/fixtures'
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

    expect(await screen.findByText(/Draft for consultant review/)).toBeInTheDocument()
    const [url, init] = fetchMock.mock.calls[0]
    expect(url).toBe('/api/drafts')
    expect(JSON.parse(init.body)).toEqual({ notes: 'Managers approve orders' })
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
    await screen.findByText(/Draft for consultant review/)
    expect(setItem).not.toHaveBeenCalled()
  })
})
