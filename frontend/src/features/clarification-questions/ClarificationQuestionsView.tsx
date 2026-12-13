import { useState } from 'react'
import { Check, Loader2, RefreshCw } from 'lucide-react'
import { cn } from '@/lib/utils'
import type { ClarificationPriority, PersistedClarificationItem } from '@/types'

interface ClarificationQuestionsViewProps {
  questions: PersistedClarificationItem[]
  projectTitle: string
  mutatingIds: Set<string>
  isRegeneratingBrief: boolean
  onSaveAnswer: (
    clarificationDbId: string,
    payload: { answered: boolean; answer: string | null },
  ) => Promise<void>
  onRegenerateBrief: () => Promise<void>
}

type QuestionFilter = 'all' | 'pending' | 'resolved'

const PRIORITY_STYLES: Record<
  ClarificationPriority,
  { label: string; badgeClass: string; dotClass: string | null }
> = {
  HIGH: {
    label: 'High Impact',
    badgeClass: 'border-crimson/30 bg-crimson-bg text-crimson-fg',
    dotClass: 'bg-crimson',
  },
  MEDIUM: {
    label: 'Medium Impact',
    badgeClass: 'border-outline bg-ivory-high text-ink-muted',
    dotClass: null,
  },
  LOW: {
    label: 'Low Impact',
    badgeClass: 'border-outline bg-ivory-high text-ink-muted',
    dotClass: null,
  },
}

export function ClarificationQuestionsView({
  questions,
  projectTitle,
  mutatingIds,
  isRegeneratingBrief,
  onSaveAnswer,
  onRegenerateBrief,
}: ClarificationQuestionsViewProps) {
  const [filter, setFilter] = useState<QuestionFilter>('all')
  const [drafts, setDrafts] = useState<Record<string, string>>({})
  const [editingId, setEditingId] = useState<string | null>(null)
  const [inlineErrors, setInlineErrors] = useState<Record<string, string>>({})

  const answeredCount = questions.filter((q) => q.answered).length
  const pendingCount = questions.length - answeredCount

  const visibleQuestions = questions.filter((q) => {
    if (filter === 'pending') {
      return !q.answered
    }
    if (filter === 'resolved') {
      return q.answered
    }
    return true
  })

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
    <div className="flex min-w-0 flex-col gap-6">
      {/* Header & Filter Tabs */}
      <section className="flex min-w-0 flex-col justify-between gap-4 sm:flex-row sm:items-center">
        <div className="flex min-w-0 flex-col gap-1">
          <h1 className="break-words text-[20px] font-semibold leading-[28px] tracking-[-0.4px] text-ink sm:text-[24px] sm:leading-[32px]">
            Clarification Questions
          </h1>
          <p className="break-words text-[14px] text-ink-muted">
            Resolve scope ambiguities surfaced from {projectTitle}.
          </p>
        </div>

        <div className="flex min-w-0 flex-wrap items-center gap-2">
          <div
            className="flex flex-wrap items-center gap-1.5"
            role="tablist"
            aria-label="Filter questions"
          >
            <button
              type="button"
              role="tab"
              aria-selected={filter === 'all'}
              onClick={() => setFilter('all')}
              className={cn(
                'rounded-[6px] px-3 py-1.5 text-[12px] font-medium tabular-nums transition-colors',
                filter === 'all'
                  ? 'bg-primary text-ivory'
                  : 'border border-outline bg-ivory text-ink-muted hover:text-ink',
              )}
            >
              All ({questions.length})
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={filter === 'pending'}
              onClick={() => setFilter('pending')}
              className={cn(
                'rounded-[6px] px-3 py-1.5 text-[12px] font-medium tabular-nums transition-colors',
                filter === 'pending'
                  ? 'bg-primary text-ivory'
                  : 'border border-outline bg-ivory text-ink-muted hover:text-ink',
              )}
            >
              Pending ({pendingCount})
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={filter === 'resolved'}
              onClick={() => setFilter('resolved')}
              className={cn(
                'rounded-[6px] px-3 py-1.5 text-[12px] font-medium tabular-nums transition-colors',
                filter === 'resolved'
                  ? 'bg-primary text-ivory'
                  : 'border border-outline bg-ivory text-ink-muted hover:text-ink',
              )}
            >
              Resolved ({answeredCount})
            </button>
          </div>

          {questions.length > 0 ? (
            <button
              type="button"
              disabled={isRegeneratingBrief || answeredCount === 0}
              onClick={() => {
                void onRegenerateBrief()
              }}
              className="inline-flex items-center gap-1.5 rounded-[8px] bg-primary px-4 py-2 text-[13px] font-medium text-ivory transition-colors hover:bg-sidebar-surface disabled:opacity-50"
            >
              {isRegeneratingBrief ? (
                <Loader2 className="size-4 animate-spin text-champagne" aria-hidden="true" />
              ) : (
                <RefreshCw className="size-4 text-champagne" aria-hidden="true" />
              )}
              <span>Regenerate Brief ({answeredCount})</span>
            </button>
          ) : null}
        </div>
      </section>

      {/* Questions List */}
      <section className="flex flex-col gap-4">
        {visibleQuestions.map((item) => {
          const isBusy = mutatingIds.has(item.db_id)
          const showEditor = !item.answered || editingId === item.db_id
          const draft = getDraftValue(item)
          const inlineError = inlineErrors[item.db_id]
          const priorityMeta = PRIORITY_STYLES[item.priority]

          return (
            <article
              key={item.db_id}
              className={cn(
                'flex min-w-0 flex-col gap-4 rounded-[14px] border border-outline p-4 shadow-[0_2px_12px_rgba(23,23,23,0.04)] sm:p-6',
                item.answered ? 'bg-ivory/75' : 'bg-ivory',
              )}
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-mono text-[12px] font-medium text-ink-muted tabular-nums">
                    {item.id}
                  </span>
                  <span
                    className={cn(
                      'inline-flex items-center gap-1.5 rounded-[6px] border px-2.5 py-1 text-[12px] font-medium',
                      priorityMeta.badgeClass,
                    )}
                  >
                    {priorityMeta.dotClass ? (
                      <span
                        className={cn('size-1.5 rounded-full', priorityMeta.dotClass)}
                        aria-hidden="true"
                      />
                    ) : null}
                    <span>{priorityMeta.label}</span>
                  </span>
                  {item.related_requirement_ids.map((reqId) => (
                    <span
                      key={reqId}
                      className="rounded-[6px] border border-outline bg-ivory-high px-2 py-0.5 font-mono text-[11px] text-ink-muted"
                    >
                      {reqId}
                    </span>
                  ))}
                </div>

                {item.answered ? (
                  <span className="inline-flex items-center gap-1.5 rounded-[6px] border border-olive/30 bg-olive-bg px-2.5 py-1 text-[12px] font-medium text-olive-fg">
                    <span className="size-1.5 rounded-full bg-olive" aria-hidden="true" />
                    <span>Resolved</span>
                  </span>
                ) : (
                  <span className="inline-flex items-center gap-1.5 rounded-[6px] border border-terracotta/30 bg-terracotta-bg px-2.5 py-1 text-[12px] font-medium text-terracotta-fg">
                    <span className="size-1.5 rounded-full bg-terracotta" aria-hidden="true" />
                    <span>Pending Client Answer</span>
                  </span>
                )}
              </div>

              <h2 className="text-[15px] font-medium leading-[22px] text-ink text-balance">
                {item.question}
              </h2>

              <div className="rounded-[8px] border border-outline-soft bg-ivory-high px-4 py-2.5">
                <p className="text-[13px] italic text-ink-muted">
                  Why it matters: {item.reason}
                </p>
              </div>

              {showEditor ? (
                <div className="flex flex-col gap-2.5">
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
                    placeholder="Record client response or internal decision..."
                    aria-label={`Answer for ${item.id}`}
                    className="w-full rounded-[8px] border border-outline bg-ivory px-4 py-2.5 text-[14px] text-ink placeholder:text-ink-muted/70 focus:border-primary focus:outline-none focus:ring-1 focus:ring-primary"
                  />
                  {inlineError ? (
                    <p role="alert" className="text-[12px] font-medium text-crimson">
                      {inlineError}
                    </p>
                  ) : null}
                  <div className="flex flex-wrap items-center justify-end gap-2">
                    {item.answered ? (
                      <button
                        type="button"
                        disabled={isBusy}
                        onClick={() => setEditingId(null)}
                        className="rounded-[8px] border border-outline bg-ivory px-3.5 py-1.5 text-[13px] font-medium text-ink transition-colors hover:bg-cream-low"
                      >
                        Cancel
                      </button>
                    ) : null}
                    <button
                      type="button"
                      disabled={isBusy}
                      onClick={() => {
                        void handleSave(item)
                      }}
                      className="inline-flex items-center gap-1.5 rounded-[8px] bg-primary px-4 py-1.5 text-[13px] font-medium text-ivory transition-colors hover:bg-sidebar-surface disabled:opacity-60"
                    >
                      {isBusy ? (
                        <Loader2
                          className="size-4 animate-spin text-champagne"
                          aria-hidden="true"
                        />
                      ) : (
                        <Check className="size-4 text-champagne" aria-hidden="true" />
                      )}
                      <span>Resolve Question</span>
                    </button>
                  </div>
                </div>
              ) : (
                <div className="flex flex-col gap-2.5 rounded-[8px] border border-outline-soft bg-ivory-high p-4">
                  <p className="text-[14px] text-ink">{item.answer}</p>
                  <div className="flex flex-wrap items-center gap-2">
                    <button
                      type="button"
                      disabled={isBusy}
                      onClick={() => {
                        setDrafts((prev) => ({
                          ...prev,
                          [item.db_id]: item.answer ?? '',
                        }))
                        setEditingId(item.db_id)
                      }}
                      className="rounded-[6px] border border-outline bg-ivory px-2.5 py-1 text-[12px] font-medium text-ink transition-colors hover:bg-cream-low"
                    >
                      Edit
                    </button>
                    <button
                      type="button"
                      disabled={isBusy}
                      onClick={() => {
                        void handleClear(item)
                      }}
                      className="rounded-[6px] px-2.5 py-1 text-[12px] font-medium text-ink-muted transition-colors hover:bg-cream-low hover:text-ink"
                    >
                      Clear Answer
                    </button>
                  </div>
                </div>
              )}
            </article>
          )
        })}

        {visibleQuestions.length === 0 ? (
          <div className="rounded-[14px] border border-dashed border-outline bg-ivory p-8 text-center text-[14px] text-ink-muted">
            {questions.length === 0
              ? 'All requirements in this analysis are already confirmed—no follow-up questions needed.'
              : 'No clarification questions match this filter.'}
          </div>
        ) : null}
      </section>
    </div>
  )
}
