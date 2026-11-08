import { useEffect, useState } from 'react'
import { ApiError, createDraft } from '../api'
import type { Assessment } from '../types'
import { Report } from './Report'

export const MAX_NOTES_CHARS = 20_000

// The model reading the notes takes most of the time (often 30–60 s on the
// development Mac); the other steps take a few seconds. The server does not
// report progress yet, so these steps are an estimate shown with the timer.
const STEPS = [
  { until: 50, label: 'Reading the notes (AI model)' },
  { until: 55, label: 'Checking plans against verified facts' },
  { until: Infinity, label: 'Finding evidence in help pages' },
]

function Progress({ seconds }: { seconds: number }) {
  const current = STEPS.findIndex((s) => seconds < s.until)
  return (
    <div className="rounded-lg border border-blue-200 bg-blue-50 p-4 text-sm text-blue-900" role="status" aria-live="polite">
      <div className="font-medium">Creating the draft… {seconds}s</div>
      <ol className="mt-2 space-y-1">
        {STEPS.map((step, i) => (
          <li key={step.label} className={i === current ? 'font-medium' : i < current ? 'text-blue-700/70' : 'text-blue-700/50'}>
            {i < current ? '✓' : i === current ? '…' : '○'} {step.label}
          </li>
        ))}
      </ol>
      <p className="mt-2 text-xs text-blue-800/80">Usually about a minute. Steps are estimated from the time taken.</p>
    </div>
  )
}

export function DraftPage() {
  // Notes live only in this component's memory: never saved in the browser.
  const [notes, setNotes] = useState('')
  const [running, setRunning] = useState(false)
  const [seconds, setSeconds] = useState(0)
  const [error, setError] = useState<string | null>(null)
  const [assessment, setAssessment] = useState<Assessment | null>(null)

  useEffect(() => {
    if (!running) return
    setSeconds(0)
    const timer = setInterval(() => setSeconds((s) => s + 1), 1000)
    return () => clearInterval(timer)
  }, [running])

  async function submit(event: React.FormEvent) {
    event.preventDefault()
    if (!notes.trim() || running) return
    setRunning(true)
    setError(null)
    setAssessment(null)
    try {
      setAssessment(await createDraft(notes))
    } catch (exc) {
      setError(exc instanceof ApiError ? exc.message : 'Something went wrong while creating the draft.')
    } finally {
      setRunning(false)
    }
  }

  const tooLong = notes.length > MAX_NOTES_CHARS
  return (
    <div className="space-y-4">
      <form onSubmit={submit} className="rounded-lg border border-slate-200 bg-white p-4 shadow-sm sm:p-5">
        <label htmlFor="notes" className="block text-base font-semibold">
          Client notes
        </label>
        <p className="mt-0.5 text-sm text-slate-600">
          Meeting notes, MOM or requirement text for Zoho Books, Billing or Procurement (India). Anonymised notes only; they are not stored.
        </p>
        <textarea
          id="notes"
          value={notes}
          onChange={(e) => setNotes(e.target.value)}
          disabled={running}
          rows={12}
          className="mt-3 w-full rounded-md border border-slate-300 p-3 text-sm focus:border-blue-500 focus:outline-none focus:ring-2 focus:ring-blue-200 disabled:bg-slate-50"
          placeholder="Paste the client notes here…"
        />
        <div className="mt-2 flex flex-wrap items-center justify-between gap-3">
          <span className={`text-xs ${tooLong ? 'font-medium text-rose-700' : 'text-slate-500'}`}>
            {notes.length.toLocaleString()} / {MAX_NOTES_CHARS.toLocaleString()} characters
          </span>
          <div className="flex gap-2">
            {(assessment || notes) && !running && (
              <button
                type="button"
                onClick={() => {
                  setNotes('')
                  setAssessment(null)
                  setError(null)
                }}
                className="rounded-md px-3 py-2 text-sm text-slate-700 hover:bg-slate-100"
              >
                Clear
              </button>
            )}
            <button
              type="submit"
              disabled={running || !notes.trim() || tooLong}
              className="rounded-md bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700 disabled:cursor-not-allowed disabled:bg-slate-300"
            >
              {running ? 'Working…' : 'Create draft'}
            </button>
          </div>
        </div>
      </form>

      {running && <Progress seconds={seconds} />}
      {error && (
        <div className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-900" role="alert">
          {error}
        </div>
      )}
      {assessment && <Report assessment={assessment} />}
    </div>
  )
}
