import type { DraftResult, Health, Stats, User } from './types'

export class ApiError extends Error {}
export class SignedOutError extends ApiError {}

// The server refuses POSTs without this header, so other websites cannot send
// requests with the user's sign-in cookie (they cannot add custom headers).
const REQUEST_HEADER = { 'X-ZORA-Request': '1' }

let onSignedOut: () => void = () => {}
/** Called whenever the server says the session has ended. */
export const setSignedOutHandler = (handler: () => void) => {
  onSignedOut = handler
}

async function call<T>(path: string, init: RequestInit = {}, { allowError = false } = {}): Promise<T> {
  let response: Response
  try {
    response = await fetch(path, { credentials: 'same-origin', ...init })
  } catch {
    throw new ApiError('Cannot reach the ZORA server. Check that it is running.')
  }
  const body = await response.json().catch(() => null)
  if (response.status === 401 && path !== '/api/login') {
    onSignedOut()
    throw new SignedOutError('Please sign in.')
  }
  if (!response.ok && !allowError) {
    throw new ApiError(body?.detail ?? `The server returned an error (${response.status}).`)
  }
  return body as T
}

const post = <T>(path: string, body?: unknown) =>
  call<T>(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...REQUEST_HEADER },
    body: body === undefined ? undefined : JSON.stringify(body),
  })

export const signIn = (username: string, password: string) => post<User>('/api/login', { username, password })
export const signOut = () => post<{ ok: boolean }>('/api/logout')
export const getMe = () => call<User>('/api/me')
/** The consultant can skip the router: 'notes' drafts the text, 'question' answers it. */
export type SendAs = 'auto' | 'notes' | 'question'
export const createDraft = (notes: string, sendAs: SendAs = 'auto') => {
  const body = sendAs === 'notes' ? { notes, as_notes: true } : sendAs === 'question' ? { notes, as_question: true } : { notes }
  return post<DraftResult>('/api/drafts', body)
}
export const getStats = () => call<Stats>('/api/stats')
export const getHealth = () => call<Health>('/api/health', {}, { allowError: true })

/** Only http(s) links are rendered; anything else is shown as plain text. */
export const safeUrl = (url: string | null | undefined): string | null =>
  url && /^https?:\/\//i.test(url) ? url : null
