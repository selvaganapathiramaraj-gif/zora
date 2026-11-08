import type { Assessment, Health, Stats } from './types'

export class ApiError extends Error {}

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response
  try {
    response = await fetch(path, init)
  } catch {
    throw new ApiError('Cannot reach the ZORA server. Check that it is running.')
  }
  const body = await response.json().catch(() => null)
  if (!response.ok && !(path.endsWith('/health') && body)) {
    throw new ApiError(body?.detail ?? `The server returned an error (${response.status}).`)
  }
  return body as T
}

export const createDraft = (notes: string) =>
  call<Assessment>('/api/drafts', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ notes }),
  })

export const getStats = () => call<Stats>('/api/stats')

export const getHealth = () => call<Health>('/api/health')

/** Only http(s) links are rendered; anything else is shown as plain text. */
export const safeUrl = (url: string | null | undefined): string | null =>
  url && /^https?:\/\//i.test(url) ? url : null
