import { useState } from 'react'
import { Check, CheckCircle2, HelpCircle, Loader2, RefreshCw, RotateCcw } from 'lucide-react'
import { formatClientClarificationStatusMeta, formatReviewDateTime } from '@/lib/client-review-helpers'
import { cn } from '@/lib/utils'
import type {
  ClarificationPriority,
  ClientClarificationStatus,
  OwnerClarificationRequestItem,
  OwnerClarificationRequestUpdateRequest,
  PersistedClarificationItem,
} from '@/types'

interface ClarificationQuestionsViewProps {
  questions: PersistedClarificationItem[]
  clientRequests?: OwnerClarificationRequestItem[]
  projectTitle: string
  mutatingIds: Set<string>
  mutatingClientRequestIds?: Set<string>
  isRegeneratingBrief: boolean
  onSaveAnswer: (
    clarificationDbId: string,
    payload: { answered: boolean; answer: string | null },
  ) => Promise<void>
  onUpdateClientRequest?: (
    requestId: string,
    payload: OwnerClarificationRequestUpdateRequest,
  ) => Promise<boolean>
  onRegenerateBrief: () => Promise<void>
}

type QuestionFilter = 'all' | 'pending' | 'resolved'
type ClientRequestFilter = 'ALL' | ClientClarificationStatus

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
  clientRequests = [],
  projectTitle,
  mutatingIds,
  mutatingClientRequestIds = new Set(),
  isRegeneratingBrief,
  onSaveAnswer,
  onUpdateClientRequest,
  onRegenerateBrief,
}: ClarificationQuestionsViewProps) {
  const [filter, setFilter] = useState<QuestionFilter>('all')
  const [drafts, setDrafts] = useState<Record<string, string>>({})
  const [editingId, setEditingId] = useState<string | null>(null)
  const [inlineErrors, setInlineErrors] = useState<Record<string, string>>({})

  const [clientFilter, setClientFilter] = useState<ClientRequestFilter>('ALL')
  const [clientDrafts, setClientDrafts] = useState<Record<string, string>>({})
  const [clientEditingId, setClientEditingId] = useState<string | null>(null)
  const [clientErrors, setClientErrors] = useState<Record<string, string>>({})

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

  function getClientDraftValue(item: OwnerClarificationRequestItem): string {
    if (item.id in clientDrafts) {
      return clientDrafts[item.id]
    }
    return item.owner_response ?? ''
  }

  async function handleSaveClientRequest(
    item: OwnerClarificationRequestItem,
    nextStatus: ClientClarificationStatus,
  ) {
    if (!onUpdateClientRequest) {
      return
    }
    const raw = getClientDraftValue(item).trim()
    if (nextStatus === 'ANSWERED' && !raw) {
      setClientErrors((prev) => ({
        ...prev,
        [item.id]: 'Please enter an owner response before saving an answer.',
      }))
      return
    }
    if (raw.length > 4000) {
      setClientErrors((prev) => ({
        ...prev,
        [item.id]: 'Response must be 4,000 characters or fewer.',
      }))
      return
    }

    setClientErrors((prev) => {
      const next = { ...prev }
      delete next[item.id]
      return next
    })

    const ok = await onUpdateClientRequest(item.id, {
      status: nextStatus,
      owner_response: nextStatus === 'OPEN' ? null : raw || null,
    })
    if (ok) {
      setClientEditingId(null)
    }
  }

  const visibleClientRequests = clientRequests.filter((item) =>
    clientFilter === 'ALL' ? true : item.status === clientFilter,
  )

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

      {/* Client-Initiated Clarification Requests Section */}
      <section
        aria-labelledby="client-clarification-requests-heading"
        className="flex min-w-0 flex-col gap-4 border-t border-outline pt-6"
      >
        <div className="flex min-w-0 flex-col justify-between gap-3 sm:flex-row sm:items-center">
          <div className="space-y-1">
            <div className="flex items-center gap-2">
              <HelpCircle className="size-4 text-champagne" aria-hidden="true" />
              <h2
                id="client-clarification-requests-heading"
                className="text-[18px] font-semibold tracking-[-0.2px] text-ink"
              >
                Client-Initiated Clarification Requests ({clientRequests.length})
              </h2>
            </div>
            <p className="text-[13px] text-ink-muted">
              Questions submitted directly by clients from shared review invitations. Responses and
              statuses sync back to the client portal.
            </p>
          </div>

          <div
            className="flex flex-wrap items-center gap-1.5"
            role="tablist"
            aria-label="Filter client clarification requests"
          >
            {(['ALL', 'OPEN', 'ANSWERED', 'RESOLVED'] as const).map((statusKey) => {
              const count =
                statusKey === 'ALL'
                  ? clientRequests.length
                  : clientRequests.filter((item) => item.status === statusKey).length
              return (
                <button
                  key={statusKey}
                  type="button"
                  role="tab"
                  aria-selected={clientFilter === statusKey}
                  onClick={() => setClientFilter(statusKey)}
                  className={cn(
                    'rounded-[6px] px-3 py-1.5 text-[12px] font-medium tabular-nums transition-colors',
                    clientFilter === statusKey
                      ? 'bg-primary text-ivory'
                      : 'border border-outline bg-ivory text-ink-muted hover:text-ink',
                  )}
                >
                  {statusKey === 'ALL'
                    ? `All (${count})`
                    : `${formatClientClarificationStatusMeta(statusKey).label} (${count})`}
                </button>
              )
            })}
          </div>
        </div>

        {visibleClientRequests.length === 0 ? (
          <div className="rounded-[14px] border border-dashed border-outline bg-ivory p-6 text-center text-[13px] text-ink-muted">
            {clientRequests.length === 0
              ? 'No client-initiated clarification requests submitted yet.'
              : 'No client clarification requests match this status filter.'}
          </div>
        ) : (
          <div className="flex flex-col gap-3.5">
            {visibleClientRequests.map((item) => {
              const isBusy = mutatingClientRequestIds.has(item.id)
              const statusMeta = formatClientClarificationStatusMeta(item.status)
              const showEditor = item.status === 'OPEN' || clientEditingId === item.id
              const draft = getClientDraftValue(item)
              const errMsg = clientErrors[item.id]

              return (
                <article
                  key={item.id}
                  className="flex min-w-0 flex-col gap-3 rounded-[14px] border border-outline bg-ivory p-4 shadow-[0_2px_12px_rgba(23,23,23,0.04)] sm:p-5"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="rounded-full border border-outline bg-cream-low px-2.5 py-0.5 text-[11px] font-medium text-ink">
                        Client · {item.requester_name}
                      </span>
                      {item.share_link_label ? (
                        <span className="rounded bg-ivory-high px-2 py-0.5 text-[11px] text-ink-muted">
                          {item.share_link_label}
                        </span>
                      ) : null}
                      <span className="text-[11px] text-ink-muted">
                        Asked {formatReviewDateTime(item.created_at)}
                      </span>
                    </div>

                    <span
                      className={cn(
                        'rounded-full border px-2.5 py-0.5 text-[11px] font-semibold uppercase',
                        statusMeta.badgeClass,
                      )}
                    >
                      {statusMeta.label}
                    </span>
                  </div>

                  <p className="text-[15px] font-medium leading-[22px] text-ink break-words">
                    {item.question}
                  </p>

                  {item.context_note ? (
                    <div className="rounded-[8px] border border-outline-soft bg-ivory-high px-3.5 py-2 text-[13px] text-ink-muted">
                      Context: {item.context_note}
                    </div>
                  ) : null}

                  {showEditor && onUpdateClientRequest ? (
                    <div className="flex flex-col gap-2.5">
                      <textarea
                        rows={2}
                        maxLength={4000}
                        disabled={isBusy}
                        value={draft}
                        onChange={(e) =>
                          setClientDrafts((prev) => ({
                            ...prev,
                            [item.id]: e.target.value,
                          }))
                        }
                        placeholder="Write your response to the client's clarification request..."
                        aria-label={`Owner response for client question from ${item.requester_name}`}
                        className="w-full rounded-[8px] border border-outline bg-ivory px-3.5 py-2 text-[14px] text-ink placeholder:text-ink-muted/70 focus:border-primary focus:outline-none"
                      />

                      {errMsg ? (
                        <p role="alert" className="text-[12px] font-medium text-terracotta-fg">
                          {errMsg}
                        </p>
                      ) : null}

                      <div className="flex flex-wrap items-center justify-end gap-2">
                        {clientEditingId === item.id ? (
                          <button
                            type="button"
                            disabled={isBusy}
                            onClick={() => setClientEditingId(null)}
                            className="rounded-[8px] border border-outline bg-ivory px-3 py-1.5 text-[12px] font-medium text-ink-muted hover:text-ink"
                          >
                            Cancel
                          </button>
                        ) : null}
                        <button
                          type="button"
                          disabled={isBusy}
                          onClick={() => {
                            void handleSaveClientRequest(item, 'ANSWERED')
                          }}
                          className="inline-flex items-center gap-1.5 rounded-[8px] bg-primary px-3.5 py-1.5 text-[12px] font-medium text-ivory hover:bg-sidebar-surface disabled:opacity-60"
                        >
                          {isBusy ? (
                            <Loader2 className="size-3.5 animate-spin text-champagne" aria-hidden="true" />
                          ) : (
                            <Check className="size-3.5 text-champagne" aria-hidden="true" />
                          )}
                          <span>Save Answer</span>
                        </button>
                        <button
                          type="button"
                          disabled={isBusy}
                          onClick={() => {
                            void handleSaveClientRequest(item, 'RESOLVED')
                          }}
                          className="inline-flex items-center gap-1.5 rounded-[8px] border border-olive/40 bg-olive-bg px-3.5 py-1.5 text-[12px] font-medium text-olive-fg hover:opacity-90 disabled:opacity-60"
                        >
                          <CheckCircle2 className="size-3.5" aria-hidden="true" />
                          <span>{draft.trim() ? 'Answer & Mark Resolved' : 'Mark Resolved'}</span>
                        </button>
                      </div>
                    </div>
                  ) : (
                    <div className="flex flex-col gap-2.5 rounded-[8px] border border-outline-soft bg-ivory-high p-3.5">
                      {item.owner_response ? (
                        <p className="break-words whitespace-pre-wrap text-[14px] text-ink">
                          {item.owner_response}
                        </p>
                      ) : (
                        <p className="text-[13px] italic text-ink-muted">
                          Marked resolved without additional text response.
                        </p>
                      )}

                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span className="text-[11px] text-ink-muted">
                          {item.resolved_at
                            ? `Resolved ${formatReviewDateTime(item.resolved_at)}`
                            : item.responded_at
                              ? `Answered ${formatReviewDateTime(item.responded_at)}`
                              : ''}
                        </span>

                        {onUpdateClientRequest ? (
                          <div className="flex flex-wrap items-center gap-2">
                            <button
                              type="button"
                              disabled={isBusy}
                              onClick={() => {
                                setClientDrafts((prev) => ({
                                  ...prev,
                                  [item.id]: item.owner_response ?? '',
                                }))
                                setClientEditingId(item.id)
                              }}
                              className="rounded-[6px] border border-outline bg-ivory px-2.5 py-1 text-[12px] font-medium text-ink hover:bg-cream-low"
                            >
                              Edit Response
                            </button>
                            {item.status !== 'RESOLVED' ? (
                              <button
                                type="button"
                                disabled={isBusy}
                                onClick={() => {
                                  void onUpdateClientRequest(item.id, {
                                    status: 'RESOLVED',
                                    owner_response: item.owner_response,
                                  })
                                }}
                                className="inline-flex items-center gap-1 rounded-[6px] border border-olive/40 bg-olive-bg px-2.5 py-1 text-[12px] font-medium text-olive-fg hover:opacity-90 disabled:opacity-60"
                              >
                                <CheckCircle2 className="size-3.5" aria-hidden="true" />
                                <span>Mark Resolved</span>
                              </button>
                            ) : (
                              <button
                                type="button"
                                disabled={isBusy}
                                onClick={() => {
                                  void onUpdateClientRequest(item.id, {
                                    status: 'OPEN',
                                  })
                                }}
                                className="inline-flex items-center gap-1 rounded-[6px] border border-outline bg-ivory px-2.5 py-1 text-[12px] font-medium text-ink-muted hover:text-ink disabled:opacity-60"
                              >
                                <RotateCcw className="size-3.5" aria-hidden="true" />
                                <span>Reopen</span>
                              </button>
                            )}
                          </div>
                        ) : null}
                      </div>
                    </div>
                  )}
                </article>
              )
            })}
          </div>
        )}
      </section>
    </div>
  )
}
