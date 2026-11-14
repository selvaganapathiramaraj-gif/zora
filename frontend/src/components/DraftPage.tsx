import { useEffect, useState } from 'react'
import { ApiError, createDraft, type SendAs } from '../api'
import type { DraftResult } from '../types'
import { AnswerView } from './AnswerView'
import { Report } from './Report'
import { RoutedNotice } from './RoutedNotice'

export const MAX_NOTES_CHARS = 20_000

// The model reading the notes takes most of the time (often 30–60 s on the
// development Mac); the other steps take a few seconds. The server does not
// report progress yet, so these steps are an estimate shown with the timer.
const STEPS = [
  { until: 50, label: 'Reading the notes (AI model)' },
  { until: 55, label: 'Checking plans against verified facts' },
  { until: Infinity, label: 'Finding evidence in help pages' },
]

// Answering a question: one short model call for features, a search, and one for the answer.
const QUESTION_STEPS = [
  { until: 6, label: 'Reading the question (AI model)' },
  { until: 9, label: 'Looking up verified plan facts and help pages' },
  { until: Infinity, label: 'Writing a short answer from the help pages (AI model)' },
]

function Progress({ seconds, question }: { seconds: number; question: boolean }) {
  const steps = question ? QUESTION_STEPS : STEPS
  const current = steps.findIndex((s) => seconds < s.until)
  return (
    <div className="rounded-lg border border-zoho-blue/30 bg-zoho-blue/5 p-4 text-sm text-slate-800" role="status" aria-live="polite">
      <div className="font-medium">{question ? 'Answering' : 'Creating the draft'}… {seconds}s</div>
      <ol className="mt-2 space-y-1">
        {steps.map((step, i) => (
          <li key={step.label} className={i === current ? 'font-medium text-zoho-blue' : i < current ? 'text-zoho-green' : 'text-slate-400'}>
            {i < current ? '✓' : i === current ? '…' : '○'} {step.label}
          </li>
        ))}
      </ol>
      <p className="mt-2 text-xs text-slate-500">
        {question ? 'Usually under 30 seconds.' : 'Usually about a minute.'} Steps are estimated from the time taken.
      </p>
    </div>
  )
}

export function DraftPage() {
  // Notes live only in this component's memory: never saved in the browser.
  const [notes, setNotes] = useState('')
  const [running, setRunning] = useState(false)
  const [asking, setAsking] = useState(false)
  const [seconds, setSeconds] = useState(0)
  const [error, setError] = useState<string | null>(null)
  const [assessment, setAssessment] = useState<DraftResult | null>(null)

  useEffect(() => {
    if (!running) return
    setSeconds(0)
    const timer = setInterval(() => setSeconds((s) => s + 1), 1000)
    return () => clearInterval(timer)
  }, [running])

  async function submit(event: React.FormEvent) {
    event.preventDefault()
    await run('auto')
  }

  async function run(sendAs: SendAs) {
    if (!notes.trim() || running) return
    setRunning(true)
    setAsking(sendAs === 'question')
    setError(null)
    setAssessment(null)
    try {
      setAssessment(await createDraft(notes, sendAs))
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
          Meeting notes, MOM or requirement text for Zoho Books, Billing or Procurement (India), or a question about
          those products. Anonymised notes only; they are not stored.
        </p>
        <textarea
          id="notes"
          value={notes}
          onChange={(e) => setNotes(e.target.value)}
          disabled={running}
          rows={12}
          className="mt-3 w-full rounded-md border border-slate-300 p-3 text-sm focus:border-zoho-blue focus:outline-none focus:ring-2 focus:ring-zoho-blue/20 disabled:bg-slate-50"
          placeholder="Paste the client notes here…"
        />
        <div className="mt-2 flex flex-wrap items-center justify-between gap-3">
          <span className={`text-xs ${tooLong ? 'font-medium text-zoho-red' : 'text-slate-500'}`}>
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
              type="button"
              onClick={() => run('question')}
              disabled={running || !notes.trim() || tooLong}
              className="rounded-md border border-zoho-blue px-4 py-2 text-sm font-medium text-zoho-blue hover:bg-zoho-blue/10 disabled:cursor-not-allowed disabled:border-slate-300 disabled:text-slate-400"
            >
              Ask a question
            </button>
            <button
              type="submit"
              disabled={running || !notes.trim() || tooLong}
              className="rounded-md bg-zoho-blue px-4 py-2 text-sm font-medium text-white hover:bg-zoho-blue-dark disabled:cursor-not-allowed disabled:bg-slate-300"
            >
              {running ? 'Working…' : 'Create draft'}
            </button>
          </div>
        </div>
      </form>

      {running && <Progress seconds={seconds} question={asking} />}
      {error && (
        <div className="rounded-lg border border-zoho-red/30 bg-zoho-red/10 px-4 py-3 text-sm text-red-900" role="alert">
          {error}
        </div>
      )}
      {assessment?.kind === 'routed' && <RoutedNotice result={assessment} onSendAnyway={() => run('notes')} />}
      {assessment?.kind === 'answer' && <AnswerView answer={assessment} onSendAsNotes={() => run('notes')} />}
      {assessment?.kind === 'assessment' && <Report assessment={assessment} />}
    </div>
  )
}
