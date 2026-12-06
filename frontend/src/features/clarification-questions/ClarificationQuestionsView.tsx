import { useState } from 'react'
import { CheckCircle2, Loader2, RefreshCw } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { cn } from '@/lib/utils'
import type { ClarificationPriority, PersistedClarificationItem } from '@/types'

interface ClarificationQuestionsViewProps {
  questions: PersistedClarificationItem[]
  mutatingIds: Set<string>
  isRegeneratingBrief: boolean
  onSaveAnswer: (
    clarificationDbId: string,
    payload: { answered: boolean; answer: string | null },
  ) => Promise<void>
  onRegenerateBrief: () => Promise<void>
}

const PRIORITY_STYLES: Record<ClarificationPriority, string> = {
  HIGH: 'border-rose-500/30 bg-rose-500/10 text-rose-700 dark:text-rose-300',
  MEDIUM: 'border-amber-500/30 bg-amber-500/10 text-amber-700 dark:text-amber-300',
  LOW: 'border-border bg-muted text-muted-foreground',
}

export function ClarificationQuestionsView({
  questions,
  mutatingIds,
  isRegeneratingBrief,
  onSaveAnswer,
  onRegenerateBrief,
}: ClarificationQuestionsViewProps) {
  const [drafts, setDrafts] = useState<Record<string, string>>({})
  const [editingId, setEditingId] = useState<string | null>(null)
  const [inlineErrors, setInlineErrors] = useState<Record<string, string>>({})

  const answeredCount = questions.filter((q) => q.answered).length

  function getDraftValue(item: PersistedClarificationItem): string {
    if (item.db_id in drafts) {
      return drafts[item.db_id]
    }
    return item.answer ?? ''
  }

  async function handleSave(item: PersistedClarificationItem) {
    const raw = getDraftValue(item).trim()
    if (!raw) {
      setInlineErrors((prev) => ({
        ...prev,
        [item.db_id]: 'Please enter an answer before saving.',
      }))
      return
    }
    setInlineErrors((prev) => {
      const next = { ...prev }
      delete next[item.db_id]
      return next
    })
    await onSaveAnswer(item.db_id, { answered: true, answer: raw })
    setEditingId(null)
  }

  async function handleClear(item: PersistedClarificationItem) {
    setInlineErrors((prev) => {
      const next = { ...prev }
      delete next[item.db_id]
      return next
    })
    setDrafts((prev) => ({ ...prev, [item.db_id]: '' }))
    await onSaveAnswer(item.db_id, { answered: false, answer: null })
    setEditingId(item.db_id)
  }

  return (
    <section className="rounded-xl border border-border bg-card p-6 text-card-foreground shadow-xs sm:p-8">
      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-border pb-5">
        <div>
          <h1 className="text-xl font-semibold tracking-tight text-foreground sm:text-2xl">
            Clarification Questions
          </h1>
          <p className="mt-1 text-sm text-muted-foreground">
            {answeredCount} of {questions.length} answered · Answers feed into brief regeneration.
          </p>
        </div>

        {questions.length > 0 ? (
          <Button
            type="button"
            size="sm"
            disabled={isRegeneratingBrief || answeredCount === 0}
            onClick={() => {
              void onRegenerateBrief()
            }}
          >
            {isRegeneratingBrief ? (
              <Loader2 className="size-3.5 animate-spin" aria-hidden="true" />
            ) : (
              <RefreshCw className="size-3.5" aria-hidden="true" />
            )}
            <span>Regenerate Brief ({answeredCount})</span>
          </Button>
        ) : null}
      </div>

      <ul className="mt-6 space-y-4">
        {questions.map((item) => {
          const isBusy = mutatingIds.has(item.db_id)
          const showEditor = !item.answered || editingId === item.db_id
          const draft = getDraftValue(item)
          const inlineError = inlineErrors[item.db_id]

          return (
            <li
              key={item.db_id}
              className={cn(
                'rounded-lg border p-4',
                item.answered
                  ? 'border-emerald-500/30 bg-emerald-500/5'
                  : 'border-border bg-background',
              )}
            >
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="rounded bg-muted px-2 py-0.5 font-mono text-xs font-medium text-muted-foreground">
                    {item.id}
                  </span>
                  <span
                    className={cn(
                      'rounded-full border px-2 py-0.5 text-[11px] font-semibold',
                      PRIORITY_STYLES[item.priority],
                    )}
                  >
                    {item.priority}
                  </span>
                  {item.answered ? (
                    <span className="inline-flex items-center gap-1 text-xs font-medium text-emerald-700 dark:text-emerald-300">
                      <CheckCircle2 className="size-3.5" aria-hidden="true" />
                      Answered
                    </span>
                  ) : null}
                </div>

                {item.related_requirement_ids.length > 0 ? (
                  <div className="flex flex-wrap gap-1">
                    {item.related_requirement_ids.map((reqId) => (
                      <span
                        key={reqId}
                        className="rounded border border-border bg-muted/40 px-1.5 py-0.5 font-mono text-[11px] text-muted-foreground"
                      >
                        {reqId}
                      </span>
                    ))}
                  </div>
                ) : null}
              </div>

              <h2 className="mt-2.5 text-sm font-semibold text-foreground">
                {item.question}
              </h2>
              <p className="mt-1 text-xs leading-relaxed text-muted-foreground">
                Why it matters: {item.reason}
              </p>

              {showEditor ? (
                <div className="mt-3.5 space-y-2">
                  <textarea
                    rows={2}
                    maxLength={2000}
                    disabled={isBusy}
                    value={draft}
                    onChange={(e) =>
                      setDrafts((prev) => ({
                        ...prev,
                        [item.db_id]: e.target.value,
                      }))
                    }
                    placeholder="Record client confirmation or decision..."
                    aria-label={`Answer for ${item.id}`}
                    className="w-full rounded-md border border-input bg-background px-3 py-2 text-sm text-foreground outline-none placeholder:text-muted-foreground focus:border-ring focus:ring-2 focus:ring-ring/20"
                  />
                  {inlineError ? (
                    <p role="alert" className="text-xs text-destructive">
                      {inlineError}
                    </p>
                  ) : null}
                  <div className="flex flex-wrap gap-2">
                    <Button
                      type="button"
                      size="xs"
                      disabled={isBusy}
                      onClick={() => {
                        void handleSave(item)
                      }}
                    >
                      {isBusy ? (
                        <Loader2 className="size-3 animate-spin" aria-hidden="true" />
                      ) : null}
                      <span>Save Answer</span>
                    </Button>
                    {item.answered ? (
                      <Button
                        type="button"
                        size="xs"
                        variant="ghost"
                        disabled={isBusy}
                        onClick={() => setEditingId(null)}
                      >
                        Cancel
                      </Button>
                    ) : null}
                  </div>
                </div>
              ) : (
                <div className="mt-3.5 rounded-md border border-border bg-card p-3">
                  <p className="text-sm text-foreground">{item.answer}</p>
                  <div className="mt-2.5 flex flex-wrap gap-2">
                    <Button
                      type="button"
                      size="xs"
                      variant="outline"
                      disabled={isBusy}
                      onClick={() => {
                        setDrafts((prev) => ({
                          ...prev,
                          [item.db_id]: item.answer ?? '',
                        }))
                        setEditingId(item.db_id)
                      }}
                    >
                      Edit
                    </Button>
                    <Button
                      type="button"
                      size="xs"
                      variant="ghost"
                      disabled={isBusy}
                      onClick={() => {
                        void handleClear(item)
                      }}
                    >
                      Clear Answer
                    </Button>
                  </div>
                </div>
              )}
            </li>
          )
        })}

        {questions.length === 0 ? (
          <li className="rounded-lg border border-dashed border-border p-6 text-center text-sm text-muted-foreground">
            All requirements in this analysis are already confirmed—no follow-up questions needed.
          </li>
        ) : null}
      </ul>
    </section>
  )
}
