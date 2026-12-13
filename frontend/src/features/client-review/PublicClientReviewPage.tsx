import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from 'react'
import {
  AlertCircle,
  CheckCircle2,
  Clock,
  HelpCircle,
  Info,
  Loader2,
  Lock,
  MessageSquareText,
  Plus,
  RefreshCw,
  Reply,
  Send,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  X,
} from 'lucide-react'
import { formatBriefSourceLabel } from '@/lib/brief-version-helpers'
import {
  consumeAndScrubShareTokenFromBrowserUrl,
  formatApprovalStatusMeta,
  formatClientClarificationStatusMeta,
  formatClientReviewError,
  formatReviewDateTime,
  validateClarificationRequestSubmission,
  validateCommentSubmission,
  validateReviewerSubmission,
  validateShareClarificationAnswer,
} from '@/lib/client-review-helpers'
import { cn } from '@/lib/utils'
import { BriefReadyApiError, publicClientReviewApi } from '@/services'
import type {
  ReviewDecision,
  SharedClarificationItem,
  SharedCommentItem,
  SharedReviewWorkspace,
} from '@/types'

interface PendingDecisionConfirmation {
  decision: ReviewDecision
  reviewer_name: string
  reviewer_email: string | null
  feedback: string | null
}

function BrandWordmark() {
  return (
    <div className="flex items-center gap-2.5">
      <div className="flex size-8 items-center justify-center rounded-[8px] border border-champagne/40 bg-sidebar-surface text-champagne">
        <Sparkles className="size-4" aria-hidden="true" />
      </div>
      <div className="leading-tight">
        <span className="block text-[15px] font-semibold tracking-tight text-ivory">
          BriefReady
        </span>
        <span className="block text-[11px] tracking-wide text-champagne/90 uppercase">
          Client Review Portal
        </span>
      </div>
    </div>
  )
}

export function PublicClientReviewPage() {
  // Capture token from URL fragment strictly into heap memory & scrub location.hash right away.
  const [shareToken] = useState<string | null>(() =>
    consumeAndScrubShareTokenFromBrowserUrl(),
  )
  const shareTokenRef = useRef<string | null>(shareToken)

  const [workspace, setWorkspace] = useState<SharedReviewWorkspace | null>(null)
  const [isLoading, setIsLoading] = useState<boolean>(Boolean(shareToken))
  const [loadErrorStatus, setLoadErrorStatus] = useState<number | null>(null)
  const [loadErrorMessage, setLoadErrorMessage] = useState<string | null>(null)

  const [clarificationDrafts, setClarificationDrafts] = useState<Record<string, string>>({})
  const [clarificationNotices, setClarificationNotices] = useState<Record<string, string>>({})
  const [clarificationErrors, setClarificationErrors] = useState<Record<string, string>>({})
  const [savingClarificationIds, setSavingClarificationIds] = useState<Set<string>>(
    () => new Set(),
  )

  const [reviewerName, setReviewerName] = useState('')
  const [reviewerEmail, setReviewerEmail] = useState('')
  const [feedback, setFeedback] = useState('')
  const [formError, setFormError] = useState<string | null>(null)
  const [submitSuccess, setSubmitSuccess] = useState<string | null>(null)
  const [pendingDecision, setPendingDecision] =
    useState<PendingDecisionConfirmation | null>(null)
  const [isSubmittingDecision, setIsSubmittingDecision] = useState(false)

  // Two-way comment thread state
  const [commentAuthorName, setCommentAuthorName] = useState('')
  const [commentBody, setCommentBody] = useState('')
  const [replyParentComment, setReplyParentComment] = useState<SharedCommentItem | null>(null)
  const [isLoadingComments, setIsLoadingComments] = useState(false)
  const [isPostingComment, setIsPostingComment] = useState(false)
  const [commentError, setCommentError] = useState<string | null>(null)
  const [commentSuccess, setCommentSuccess] = useState<string | null>(null)

  // Client-initiated clarification request state
  const [isAskFormOpen, setIsAskFormOpen] = useState(false)
  const [clarificationRequesterName, setClarificationRequesterName] = useState('')
  const [clarificationQuestionText, setClarificationQuestionText] = useState('')
  const [clarificationContextNote, setClarificationContextNote] = useState('')
  const [isSubmittingClarificationReq, setIsSubmittingClarificationReq] = useState(false)
  const [clarificationReqError, setClarificationReqError] = useState<string | null>(null)
  const [clarificationReqSuccess, setClarificationReqSuccess] = useState<string | null>(null)

  const syncDrafts = useCallback((items: SharedClarificationItem[]) => {
    setClarificationDrafts((prev) => {
      const next: Record<string, string> = { ...prev }
      for (const item of items) {
        if (next[item.id] === undefined) {
          next[item.id] = item.answer ?? ''
        }
      }
      return next
    })
  }, [])

  const fetchSharedWorkspace = useCallback(
    async (signal?: AbortSignal) => {
      const token = shareTokenRef.current
      if (!token) {
        setIsLoading(false)
        return
      }
      setIsLoading(true)
      setLoadErrorMessage(null)
      setLoadErrorStatus(null)
      try {
        const data = await publicClientReviewApi.getSharedWorkspace(token, signal)
        if (signal?.aborted) {
          return
        }
        setWorkspace(data)
        setLoadErrorMessage(null)
        setLoadErrorStatus(null)
        syncDrafts(data.clarifications)
      } catch (err) {
        if (
          signal?.aborted ||
          (err instanceof Error && err.name === 'AbortError')
        ) {
          return
        }
        const status = err instanceof BriefReadyApiError ? err.status : null
        setLoadErrorStatus(status)
        setLoadErrorMessage(
          formatClientReviewError(
            err,
            'public',
            'Unable to open this shared project brief.',
          ),
        )
      } finally {
        if (!signal?.aborted) {
          setIsLoading(false)
        }
      }
    },
    [syncDrafts],
  )

  useEffect(() => {
    if (!shareToken) {
      return
    }
    const controller = new AbortController()
    void fetchSharedWorkspace(controller.signal)
    return () => controller.abort()
  }, [fetchSharedWorkspace, shareToken])

  useEffect(() => {
    if (!pendingDecision) {
      return
    }
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && !isSubmittingDecision) {
        setPendingDecision(null)
      }
    }
    window.addEventListener('keydown', handleKeyDown)
    return () => window.removeEventListener('keydown', handleKeyDown)
  }, [isSubmittingDecision, pendingDecision])

  async function handleSaveClarificationAnswer(item: SharedClarificationItem) {
    const token = shareTokenRef.current
    if (!token || savingClarificationIds.has(item.id)) {
      return
    }
    const draft = clarificationDrafts[item.id] ?? ''
    const validationErr = validateShareClarificationAnswer(draft)
    if (validationErr) {
      setClarificationErrors((prev) => ({ ...prev, [item.id]: validationErr }))
      return
    }

    setClarificationErrors((prev) => {
      const next = { ...prev }
      delete next[item.id]
      return next
    })
    setClarificationNotices((prev) => {
      const next = { ...prev }
      delete next[item.id]
      return next
    })
    setSavingClarificationIds((prev) => new Set(prev).add(item.id))

    try {
      const updated = await publicClientReviewApi.answerSharedClarification(token, item.id, {
        answered: true,
        answer: draft.trim(),
      })
      setWorkspace((prev) =>
        prev
          ? {
              ...prev,
              clarifications: prev.clarifications.map((q) =>
                q.id === updated.id ? updated : q,
              ),
            }
          : prev,
      )
      setClarificationDrafts((prev) => ({ ...prev, [item.id]: updated.answer ?? '' }))
      setClarificationNotices((prev) => ({
        ...prev,
        [item.id]: 'Answer saved for your project lead.',
      }))
    } catch (err) {
      setClarificationErrors((prev) => ({
        ...prev,
        [item.id]: formatClientReviewError(err, 'public', 'Unable to save clarification answer.'),
      }))
    } finally {
      setSavingClarificationIds((prev) => {
        const next = new Set(prev)
        next.delete(item.id)
        return next
      })
    }
  }

  function handleOpenDecisionDialog(decision: ReviewDecision) {
    setFormError(null)
    setSubmitSuccess(null)
    const validation = validateReviewerSubmission({
      decision,
      reviewerName,
      reviewerEmail,
      feedback,
    })
    if (!validation.valid) {
      setFormError(validation.error)
      return
    }
    setPendingDecision({
      decision,
      reviewer_name: validation.normalized.reviewer_name,
      reviewer_email: validation.normalized.reviewer_email,
      feedback: validation.normalized.feedback,
    })
  }

  async function handleConfirmDecision() {
    const token = shareTokenRef.current
    if (!token || !pendingDecision || isSubmittingDecision) {
      return
    }
    setIsSubmittingDecision(true)
    setFormError(null)
    try {
      const result =
        pendingDecision.decision === 'APPROVED'
          ? await publicClientReviewApi.approveSharedBrief(token, {
              reviewer_name: pendingDecision.reviewer_name,
              reviewer_email: pendingDecision.reviewer_email,
              feedback: pendingDecision.feedback,
            })
          : await publicClientReviewApi.requestChangesOnSharedBrief(token, {
              reviewer_name: pendingDecision.reviewer_name,
              reviewer_email: pendingDecision.reviewer_email,
              feedback: pendingDecision.feedback ?? '',
            })

      setWorkspace((prev) =>
        prev
          ? {
              ...prev,
              approval_status: result.approval_status,
              reviews: [result.review, ...prev.reviews],
            }
          : prev,
      )
      setFeedback('')
      setPendingDecision(null)
      setSubmitSuccess(
        result.review.decision === 'APPROVED'
          ? `Brief v${result.review.brief_version} approved. Your confirmation has been recorded.`
          : `Change request recorded for brief v${result.review.brief_version}. Your feedback has been sent to the project lead.`,
      )
    } catch (err) {
      setPendingDecision(null)
      setFormError(
        formatClientReviewError(err, 'public', 'Unable to submit your review decision.'),
      )
    } finally {
      setIsSubmittingDecision(false)
    }
  }

  const brief = workspace?.brief ?? null
  const approvalMeta = formatApprovalStatusMeta(workspace?.approval_status)
  const comments = useMemo(() => workspace?.comments ?? [], [workspace?.comments])
  const clarificationRequests = useMemo(
    () => workspace?.clarification_requests ?? [],
    [workspace?.clarification_requests],
  )
  const commentsById = useMemo(
    () => new Map(comments.map((item) => [item.id, item])),
    [comments],
  )

  function handleSyncParticipantName(nextName: string) {
    setReviewerName(nextName)
    if (!commentAuthorName.trim()) {
      setCommentAuthorName(nextName)
    }
    if (!clarificationRequesterName.trim()) {
      setClarificationRequesterName(nextName)
    }
  }

  async function handleRefreshComments() {
    const token = shareTokenRef.current
    if (!token || isLoadingComments) {
      return
    }
    setIsLoadingComments(true)
    setCommentError(null)
    try {
      const resp = await publicClientReviewApi.listSharedComments(token)
      setWorkspace((prev) =>
        prev
          ? {
              ...prev,
              comments: resp.items,
            }
          : prev,
      )
    } catch (err) {
      setCommentError(
        formatClientReviewError(err, 'public', 'Unable to refresh conversation comments.'),
      )
    } finally {
      setIsLoadingComments(false)
    }
  }

  async function handleSubmitComment(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const token = shareTokenRef.current
    if (!token || isPostingComment) {
      return
    }
    setCommentError(null)
    setCommentSuccess(null)
    const effectiveAuthor = commentAuthorName || reviewerName
    const validation = validateCommentSubmission({
      authorName: effectiveAuthor,
      body: commentBody,
      requireAuthorName: true,
    })
    if (!validation.valid) {
      setCommentError(validation.error)
      return
    }

    setIsPostingComment(true)
    try {
      const created = await publicClientReviewApi.createSharedComment(token, {
        author_name: validation.normalized.author_name,
        body: validation.normalized.body,
        parent_comment_id: replyParentComment?.id ?? null,
      })
      setWorkspace((prev) =>
        prev
          ? {
              ...prev,
              comments: [...(prev.comments ?? []), created],
            }
          : prev,
      )
      setCommentAuthorName(validation.normalized.author_name)
      if (!reviewerName.trim()) {
        setReviewerName(validation.normalized.author_name)
      }
      setCommentBody('')
      setReplyParentComment(null)
      setCommentSuccess('Your comment has been posted to the project lead.')
    } catch (err) {
      setCommentError(formatClientReviewError(err, 'public', 'Unable to post your comment.'))
    } finally {
      setIsPostingComment(false)
    }
  }

  async function handleSubmitClarificationRequest(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const token = shareTokenRef.current
    if (!token || isSubmittingClarificationReq) {
      return
    }
    setClarificationReqError(null)
    setClarificationReqSuccess(null)
    const effectiveRequester = clarificationRequesterName || reviewerName
    const validation = validateClarificationRequestSubmission({
      requesterName: effectiveRequester,
      question: clarificationQuestionText,
      contextNote: clarificationContextNote,
    })
    if (!validation.valid) {
      setClarificationReqError(validation.error)
      return
    }

    setIsSubmittingClarificationReq(true)
    try {
      const created = await publicClientReviewApi.createSharedClarificationRequest(token, {
        requester_name: validation.normalized.requester_name,
        question: validation.normalized.question,
        context_note: validation.normalized.context_note,
      })
      setWorkspace((prev) =>
        prev
          ? {
              ...prev,
              clarification_requests: [created, ...(prev.clarification_requests ?? [])],
            }
          : prev,
      )
      setClarificationRequesterName(validation.normalized.requester_name)
      if (!reviewerName.trim()) {
        setReviewerName(validation.normalized.requester_name)
      }
      setClarificationQuestionText('')
      setClarificationContextNote('')
      setIsAskFormOpen(false)
      setClarificationReqSuccess(
        'Clarification request submitted. You can track its status and the owner response below.',
      )
    } catch (err) {
      setClarificationReqError(
        formatClientReviewError(err, 'public', 'Unable to submit your clarification request.'),
      )
    } finally {
      setIsSubmittingClarificationReq(false)
    }
  }

  return (
    <div className="min-h-screen bg-canvas text-ink">
      <header className="border-b border-sidebar-border bg-primary text-ivory">
        <div className="mx-auto flex max-w-5xl items-center justify-between gap-4 px-4 py-3.5 sm:px-6">
          <BrandWordmark />
          <div className="inline-flex items-center gap-1.5 rounded-full border border-champagne/30 bg-sidebar-surface px-3 py-1 text-[11px] font-medium text-champagne">
            <Lock className="size-3.5" aria-hidden="true" />
            <span>Private Read-Only Invitation</span>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-5xl px-4 py-6 sm:px-6 lg:py-8">
        {!shareToken ? (
          <section className="mx-auto max-w-xl rounded-[14px] border border-outline bg-ivory p-6 text-center shadow-[0_6px_28px_rgba(23,23,23,0.06)] sm:p-8">
            <div className="mx-auto flex size-12 items-center justify-center rounded-full border border-champagne/50 bg-champagne/15 text-ink">
              <Lock className="size-5 text-champagne" aria-hidden="true" />
            </div>
            <h1 className="mt-4 text-[20px] font-semibold tracking-[-0.2px] text-ink">
              Original Invitation Link Required
            </h1>
            <p className="mt-2 text-[14px] leading-[22px] text-ink-muted">
              For security, BriefReady never saves your private review token in browser storage or
              URL history after loading. If you refreshed this tab or opened{' '}
              <code className="rounded bg-cream-low px-1.5 py-0.5 font-mono text-[12px] text-ink">
                /review
              </code>{' '}
              without a token, please open the original invitation link shared by your project lead
              again.
            </p>
          </section>
        ) : isLoading ? (
          <section className="flex flex-col items-center justify-center gap-3 rounded-[14px] border border-outline bg-ivory p-12 text-center">
            <Loader2 className="size-6 animate-spin text-champagne" aria-hidden="true" />
            <p className="text-[14px] font-medium text-ink">Loading shared project brief...</p>
            <p className="text-[12px] text-ink-muted">
              Verifying your invitation and fetching the read-only brief snapshot.
            </p>
          </section>
        ) : loadErrorMessage || !workspace ? (
          <section className="mx-auto max-w-xl rounded-[14px] border border-terracotta/40 bg-ivory p-6 shadow-[0_6px_28px_rgba(23,23,23,0.06)] sm:p-8">
            <div className="flex items-start gap-3">
              <AlertCircle className="mt-0.5 size-6 shrink-0 text-terracotta-fg" aria-hidden="true" />
              <div className="space-y-2">
                <h1 className="text-[18px] font-semibold text-ink">
                  {loadErrorStatus === 429
                    ? 'Review Request Limit Reached'
                    : loadErrorStatus === 0
                      ? 'Connection Unavailable'
                      : 'Review Link Unavailable'}
                </h1>
                <p className="text-[14px] leading-[21px] text-ink-muted">
                  {loadErrorMessage ||
                    'This invitation link could not be verified. It may have expired or been revoked.'}
                </p>
                {loadErrorStatus === 0 || loadErrorStatus === 429 ? (
                  <button
                    type="button"
                    onClick={() => {
                      void fetchSharedWorkspace()
                    }}
                    className="mt-2 inline-flex items-center gap-1.5 rounded-[8px] bg-primary px-4 py-2 text-[13px] font-medium text-ivory hover:bg-sidebar-surface"
                  >
                    <RefreshCw className="size-3.5 text-champagne" aria-hidden="true" />
                    <span>Try Again</span>
                  </button>
                ) : (
                  <p className="text-[12px] text-ink-muted">
                    Ask your project contact for a fresh invitation link if you still need access.
                  </p>
                )}
              </div>
            </div>
          </section>
        ) : (
          <div className="flex flex-col gap-6">
            {/* Project Context Header */}
            <section className="rounded-[14px] border border-outline bg-ivory p-5 shadow-[0_4px_24px_rgba(23,23,23,0.05)] sm:p-6">
              <div className="flex flex-col justify-between gap-4 sm:flex-row sm:items-start">
                <div className="min-w-0 space-y-1.5">
                  <div className="flex flex-wrap items-center gap-2">
                    <span
                      className={cn(
                        'inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-[11px] font-medium tracking-wide uppercase',
                        approvalMeta.badgeClass,
                      )}
                    >
                      {workspace.approval_status === 'APPROVED' ? (
                        <ShieldCheck className="size-3.5" aria-hidden="true" />
                      ) : workspace.approval_status === 'CHANGES_REQUESTED' ? (
                        <ShieldAlert className="size-3.5" aria-hidden="true" />
                      ) : (
                        <Clock className="size-3.5" aria-hidden="true" />
                      )}
                      <span>{approvalMeta.label}</span>
                    </span>
                    {brief ? (
                      <span className="rounded-[6px] border border-outline bg-ivory-high px-2 py-0.5 font-mono text-[11px] text-ink-muted">
                        Brief v{brief.version} · {formatBriefSourceLabel(brief.source_type)}
                      </span>
                    ) : null}
                  </div>

                  <h1 className="break-words text-[22px] font-semibold tracking-[-0.3px] text-ink sm:text-[26px]">
                    {workspace.project_title}
                  </h1>
                  <p className="text-[13px] text-ink-muted">
                    Link valid until {formatReviewDateTime(workspace.expires_at)} · Read-only brief
                    review
                  </p>
                </div>
              </div>
            </section>

            {/* Read-Only Project Brief */}
            {brief ? (
              <article className="flex flex-col gap-6 rounded-[14px] border border-outline bg-ivory p-5 shadow-[0_4px_24px_rgba(23,23,23,0.04)] sm:p-7">
                <header className="border-b border-outline-soft pb-4">
                  <p className="text-[11px] font-semibold tracking-wider text-ink-muted uppercase">
                    Read-Only Project Brief Snapshot
                  </p>
                  <h2 className="mt-1 break-words text-[20px] font-semibold tracking-[-0.2px] text-ink">
                    {brief.title}
                  </h2>
                  {brief.revision_note ? (
                    <p className="mt-1.5 text-[12px] text-ink-muted">
                      Revision note: {brief.revision_note}
                    </p>
                  ) : null}
                </header>

                <section className="space-y-2">
                  <h3 className="text-[16px] font-semibold text-ink">1. Executive Summary</h3>
                  <p className="max-w-prose break-words whitespace-pre-wrap text-[14px] leading-[22px] text-ink-muted">
                    {brief.summary}
                  </p>
                </section>

                <section className="space-y-4 border-t border-outline-soft pt-5">
                  <h3 className="text-[16px] font-semibold text-ink">2. Scope &amp; Objectives</h3>
                  <div className="space-y-1.5">
                    <h4 className="text-[12px] font-semibold tracking-wide text-ink-muted uppercase">
                      Objectives
                    </h4>
                    {brief.objectives.length > 0 ? (
                      <ul className="list-disc space-y-1.5 pl-5 text-[14px] leading-[21px] text-ink-muted">
                        {brief.objectives.map((item, idx) => (
                          <li key={`obj-${idx}`} className="break-words">
                            {item}
                          </li>
                        ))}
                      </ul>
                    ) : (
                      <p className="text-[13px] text-ink-muted">No objectives listed.</p>
                    )}
                  </div>

                  <div className="grid gap-4 sm:grid-cols-2">
                    <div className="rounded-[10px] border border-outline bg-ivory-high p-4">
                      <h4 className="text-[13px] font-semibold text-ink">In Scope</h4>
                      {brief.scope_in.length > 0 ? (
                        <ul className="mt-2 list-disc space-y-1.5 pl-4 text-[14px] text-ink-muted">
                          {brief.scope_in.map((item, idx) => (
                            <li key={`in-${idx}`} className="break-words">
                              {item}
                            </li>
                          ))}
                        </ul>
                      ) : (
                        <p className="mt-2 text-[13px] text-ink-muted">No in-scope items listed.</p>
                      )}
                    </div>

                    <div className="rounded-[10px] border border-outline bg-ivory-high p-4">
                      <h4 className="text-[13px] font-semibold text-ink">Out of Scope</h4>
                      {brief.scope_out.length > 0 ? (
                        <ul className="mt-2 list-disc space-y-1.5 pl-4 text-[14px] text-ink-muted">
                          {brief.scope_out.map((item, idx) => (
                            <li key={`out-${idx}`} className="break-words">
                              {item}
                            </li>
                          ))}
                        </ul>
                      ) : (
                        <p className="mt-2 text-[13px] text-ink-muted">
                          No explicit exclusions listed.
                        </p>
                      )}
                    </div>
                  </div>
                </section>

                <section className="space-y-3 border-t border-outline-soft pt-5">
                  <h3 className="text-[16px] font-semibold text-ink">3. Target Users</h3>
                  {brief.target_users.length > 0 ? (
                    <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                      {brief.target_users.map((persona, idx) => (
                        <div
                          key={`user-${idx}`}
                          className="rounded-[8px] border border-outline bg-ivory-high p-3.5 text-[14px] font-medium text-ink"
                        >
                          {persona}
                        </div>
                      ))}
                    </div>
                  ) : (
                    <p className="text-[13px] text-ink-muted">No user personas specified.</p>
                  )}
                </section>

                <section className="space-y-2 border-t border-outline-soft pt-5">
                  <h3 className="text-[16px] font-semibold text-ink">4. Constraints</h3>
                  {brief.constraints.length > 0 ? (
                    <ul className="list-disc space-y-1.5 pl-5 text-[14px] leading-[21px] text-ink-muted">
                      {brief.constraints.map((item, idx) => (
                        <li key={`con-${idx}`} className="break-words">
                          {item}
                        </li>
                      ))}
                    </ul>
                  ) : (
                    <p className="text-[13px] text-ink-muted">No constraints listed.</p>
                  )}
                </section>

                <section className="space-y-2.5 border-t border-outline-soft pt-5">
                  <h3 className="text-[16px] font-semibold text-ink">5. Working Assumptions</h3>
                  {brief.assumptions.length > 0 ? (
                    <div className="space-y-2">
                      {brief.assumptions.map((item, idx) => (
                        <div
                          key={`asm-${idx}`}
                          className="flex items-start gap-2.5 rounded-[8px] border border-terracotta/30 bg-terracotta-bg p-3 text-[14px] text-terracotta-fg"
                        >
                          <Info className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
                          <p className="break-words">{item}</p>
                        </div>
                      ))}
                    </div>
                  ) : (
                    <p className="text-[13px] text-ink-muted">No open assumptions listed.</p>
                  )}
                </section>
              </article>
            ) : (
              <section className="rounded-[14px] border border-outline bg-ivory p-6 text-[14px] text-ink-muted">
                No brief snapshot is currently attached to this project.
              </section>
            )}

            {/* Outstanding Clarification Questions & Client-Initiated Requests */}
            {workspace.allow_clarifications ? (
              <section
                aria-labelledby="shared-clarifications-heading"
                className="rounded-[14px] border border-outline bg-ivory p-5 shadow-[0_4px_24px_rgba(23,23,23,0.04)] sm:p-6"
              >
                <div className="flex flex-col justify-between gap-3 border-b border-outline-soft pb-3 sm:flex-row sm:items-center">
                  <div>
                    <h2
                      id="shared-clarifications-heading"
                      className="text-[17px] font-semibold text-ink"
                    >
                      Clarification Questions ({workspace.clarifications.length})
                    </h2>
                    <p className="mt-1 text-[13px] text-ink-muted">
                      Answer open questions or request clarification directly from the project lead.
                    </p>
                  </div>

                  <button
                    type="button"
                    onClick={() => {
                      setClarificationReqError(null)
                      setIsAskFormOpen((prev) => !prev)
                    }}
                    className="inline-flex shrink-0 items-center justify-center gap-1.5 rounded-[8px] bg-primary px-3.5 py-2 text-[12px] font-medium text-ivory transition-colors hover:bg-sidebar-surface"
                  >
                    {isAskFormOpen ? (
                      <X className="size-3.5 text-champagne" aria-hidden="true" />
                    ) : (
                      <Plus className="size-3.5 text-champagne" aria-hidden="true" />
                    )}
                    <span>{isAskFormOpen ? 'Close Question Form' : 'Ask a Question'}</span>
                  </button>
                </div>

                {clarificationReqSuccess ? (
                  <div
                    role="status"
                    className="mt-4 flex items-start gap-2 rounded-[10px] border border-olive/40 bg-olive-bg px-3.5 py-2.5 text-[13px] text-olive-fg"
                  >
                    <CheckCircle2 className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
                    <span>{clarificationReqSuccess}</span>
                  </div>
                ) : null}

                {isAskFormOpen ? (
                  <form
                    onSubmit={handleSubmitClarificationRequest}
                    className="mt-4 rounded-[12px] border border-champagne/60 bg-ivory-high p-4"
                  >
                    <div className="flex items-center gap-2 text-[13px] font-semibold text-ink">
                      <HelpCircle className="size-4 text-champagne" aria-hidden="true" />
                      <span>Request Clarification from Project Owner</span>
                    </div>

                    <div className="mt-3 grid gap-3 sm:grid-cols-2">
                      <div className="flex flex-col gap-1">
                        <label
                          htmlFor="clarification-requester-name"
                          className="text-[12px] font-medium text-ink"
                        >
                          Your Name <span className="text-terracotta-fg">*</span>
                        </label>
                        <input
                          id="clarification-requester-name"
                          type="text"
                          maxLength={120}
                          placeholder="e.g., Claire Morgan"
                          value={clarificationRequesterName}
                          disabled={isSubmittingClarificationReq}
                          onChange={(e) => setClarificationRequesterName(e.target.value)}
                          className="w-full rounded-[8px] border border-outline bg-ivory px-3 py-2 text-[13px] text-ink outline-none focus:border-primary disabled:opacity-60"
                        />
                      </div>

                      <div className="flex flex-col gap-1">
                        <label
                          htmlFor="clarification-context-note"
                          className="text-[12px] font-medium text-ink"
                        >
                          Brief Section / Context <span className="text-ink-muted">(optional)</span>
                        </label>
                        <input
                          id="clarification-context-note"
                          type="text"
                          maxLength={2000}
                          placeholder="e.g., Scope & Objectives · Mobile Offline Mode"
                          value={clarificationContextNote}
                          disabled={isSubmittingClarificationReq}
                          onChange={(e) => setClarificationContextNote(e.target.value)}
                          className="w-full rounded-[8px] border border-outline bg-ivory px-3 py-2 text-[13px] text-ink outline-none focus:border-primary disabled:opacity-60"
                        />
                      </div>
                    </div>

                    <div className="mt-3 flex flex-col gap-1">
                      <label
                        htmlFor="clarification-question-text"
                        className="text-[12px] font-medium text-ink"
                      >
                        Clarification Question <span className="text-terracotta-fg">*</span>
                      </label>
                      <textarea
                        id="clarification-question-text"
                        rows={3}
                        maxLength={2000}
                        placeholder="What requirement, assumption, or deliverable needs further clarification?"
                        value={clarificationQuestionText}
                        disabled={isSubmittingClarificationReq}
                        onChange={(e) => setClarificationQuestionText(e.target.value)}
                        className="w-full rounded-[8px] border border-outline bg-ivory px-3 py-2 text-[13px] text-ink outline-none focus:border-primary disabled:opacity-60"
                      />
                    </div>

                    {clarificationReqError ? (
                      <p role="alert" className="mt-2 text-[12px] text-terracotta-fg">
                        {clarificationReqError}
                      </p>
                    ) : null}

                    <div className="mt-3 flex justify-end gap-2">
                      <button
                        type="button"
                        disabled={isSubmittingClarificationReq}
                        onClick={() => setIsAskFormOpen(false)}
                        className="rounded-[8px] border border-outline bg-ivory px-3 py-1.5 text-[12px] font-medium text-ink-muted hover:text-ink"
                      >
                        Cancel
                      </button>
                      <button
                        type="submit"
                        disabled={isSubmittingClarificationReq}
                        className="inline-flex items-center gap-1.5 rounded-[8px] bg-primary px-4 py-1.5 text-[12px] font-medium text-ivory hover:bg-sidebar-surface disabled:opacity-60"
                      >
                        {isSubmittingClarificationReq ? (
                          <Loader2 className="size-3.5 animate-spin" aria-hidden="true" />
                        ) : (
                          <Send className="size-3.5 text-champagne" aria-hidden="true" />
                        )}
                        <span>Submit Clarification Request</span>
                      </button>
                    </div>
                  </form>
                ) : null}

                {/* Client-Initiated Requests & Owner Responses */}
                {clarificationRequests.length > 0 ? (
                  <div className="mt-4 space-y-2.5 border-b border-outline-soft pb-4">
                    <h3 className="text-[13px] font-semibold tracking-wide text-ink-muted uppercase">
                      Submitted Clarification Requests ({clarificationRequests.length})
                    </h3>
                    <ul className="space-y-3">
                      {clarificationRequests.map((reqItem) => {
                        const reqStatusMeta = formatClientClarificationStatusMeta(reqItem.status)
                        return (
                          <li
                            key={reqItem.id}
                            className="rounded-[12px] border border-outline bg-ivory-high p-4"
                          >
                            <div className="flex flex-wrap items-center justify-between gap-2">
                              <div className="flex flex-wrap items-center gap-2">
                                <span className="text-[12px] font-medium text-ink">
                                  Asked by {reqItem.requester_name}
                                </span>
                                <span className="text-[11px] text-ink-muted">
                                  {formatReviewDateTime(reqItem.created_at)}
                                </span>
                              </div>
                              <span
                                className={cn(
                                  'rounded-full border px-2.5 py-0.5 text-[10px] font-semibold uppercase',
                                  reqStatusMeta.badgeClass,
                                )}
                              >
                                {reqStatusMeta.label}
                              </span>
                            </div>

                            <p className="mt-2 text-[14px] font-medium text-ink break-words">
                              {reqItem.question}
                            </p>

                            {reqItem.context_note ? (
                              <p className="mt-1 text-[12px] text-ink-muted">
                                Context: {reqItem.context_note}
                              </p>
                            ) : null}

                            {reqItem.owner_response ? (
                              <div className="mt-2.5 rounded-[8px] border border-olive/35 bg-ivory p-3">
                                <p className="text-[11px] font-semibold tracking-wide text-olive-fg uppercase">
                                  Project Owner Response
                                </p>
                                <p className="mt-1 break-words whitespace-pre-wrap text-[13px] text-ink">
                                  {reqItem.owner_response}
                                </p>
                              </div>
                            ) : (
                              <p className="mt-2 text-[12px] italic text-ink-muted">
                                Awaiting project owner response.
                              </p>
                            )}
                          </li>
                        )
                      })}
                    </ul>
                  </div>
                ) : null}

                {workspace.clarifications.length === 0 ? (
                  <p className="mt-4 text-[13px] text-ink-muted">
                    No outstanding clarification questions for this brief.
                  </p>
                ) : (
                  <ul className="mt-4 space-y-4">
                    {workspace.clarifications.map((item) => {
                      const isSaving = savingClarificationIds.has(item.id)
                      const draftValue = clarificationDrafts[item.id] ?? ''
                      return (
                        <li
                          key={item.id}
                          className="rounded-[12px] border border-outline bg-ivory-high p-4"
                        >
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <div className="flex items-center gap-2">
                              <span className="rounded bg-cream-low px-2 py-0.5 font-mono text-[11px] font-medium text-ink">
                                {item.question_code}
                              </span>
                              <span className="rounded-full border border-outline px-2 py-0.5 text-[10px] font-semibold uppercase text-ink-muted">
                                {item.priority}
                              </span>
                            </div>
                            <span
                              className={cn(
                                'rounded-full border px-2 py-0.5 text-[10px] font-semibold uppercase',
                                item.answered
                                  ? 'border-olive/40 bg-olive-bg text-olive-fg'
                                  : 'border-champagne/50 bg-champagne/15 text-ink',
                              )}
                            >
                              {item.answered ? 'Answered' : 'Open'}
                            </span>
                          </div>

                          <p className="mt-2.5 text-[14px] font-medium text-ink">
                            {item.question}
                          </p>
                          <p className="mt-1 text-[12px] text-ink-muted">{item.reason}</p>

                          <div className="mt-3 space-y-2">
                            <label
                              htmlFor={`clarification-${item.id}`}
                              className="sr-only"
                            >
                              Answer for {item.question_code}
                            </label>
                            <textarea
                              id={`clarification-${item.id}`}
                              rows={2}
                              maxLength={2000}
                              placeholder="Type your clarification answer..."
                              value={draftValue}
                              disabled={isSaving}
                              onChange={(e) =>
                                setClarificationDrafts((prev) => ({
                                  ...prev,
                                  [item.id]: e.target.value,
                                }))
                              }
                              className="w-full rounded-[8px] border border-outline bg-ivory px-3 py-2 text-[13px] text-ink outline-none focus:border-primary disabled:opacity-60"
                            />

                            {clarificationErrors[item.id] ? (
                              <p className="text-[12px] text-terracotta-fg" role="alert">
                                {clarificationErrors[item.id]}
                              </p>
                            ) : null}

                            {clarificationNotices[item.id] ? (
                              <p className="text-[12px] text-olive-fg" role="status">
                                {clarificationNotices[item.id]}
                              </p>
                            ) : null}

                            <div className="flex justify-end">
                              <button
                                type="button"
                                disabled={isSaving}
                                onClick={() => {
                                  void handleSaveClarificationAnswer(item)
                                }}
                                className="inline-flex items-center gap-1.5 rounded-[8px] border border-outline bg-ivory px-3.5 py-1.5 text-[12px] font-medium text-ink hover:border-champagne hover:bg-cream-low disabled:opacity-60"
                              >
                                {isSaving ? (
                                  <Loader2 className="size-3.5 animate-spin" aria-hidden="true" />
                                ) : (
                                  <Send className="size-3.5 text-champagne" aria-hidden="true" />
                                )}
                                <span>{item.answered ? 'Update Answer' : 'Save Answer'}</span>
                              </button>
                            </div>
                          </div>
                        </li>
                      )
                    })}
                  </ul>
                )}
              </section>
            ) : (
              <section className="rounded-[12px] border border-outline bg-ivory-high px-4 py-3 text-[13px] text-ink-muted">
                This invitation is configured for read-only brief review and approval (clarification
                replies are disabled on this link).
              </section>
            )}

            {/* Standalone Two-Way Comment Thread */}
            <section
              aria-labelledby="shared-comments-heading"
              className="rounded-[14px] border border-outline bg-ivory p-5 shadow-[0_4px_24px_rgba(23,23,23,0.04)] sm:p-6"
            >
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-outline-soft pb-3">
                <div>
                  <h2 id="shared-comments-heading" className="text-[17px] font-semibold text-ink">
                    Project Discussion Thread ({comments.length})
                  </h2>
                  <p className="mt-1 text-[13px] text-ink-muted">
                    Collaborate directly with the project owner on scope notes, questions, and
                    feedback.
                  </p>
                </div>

                <button
                  type="button"
                  disabled={isLoadingComments}
                  onClick={() => {
                    void handleRefreshComments()
                  }}
                  className="inline-flex items-center gap-1.5 rounded-[8px] border border-outline bg-ivory-high px-3 py-1.5 text-[12px] font-medium text-ink hover:bg-cream-low disabled:opacity-60"
                >
                  <RefreshCw
                    className={cn('size-3.5', isLoadingComments && 'animate-spin')}
                    aria-hidden="true"
                  />
                  <span>Refresh Thread</span>
                </button>
              </div>

              {commentSuccess ? (
                <div
                  role="status"
                  className="mt-4 flex items-start gap-2 rounded-[10px] border border-olive/40 bg-olive-bg px-3.5 py-2.5 text-[13px] text-olive-fg"
                >
                  <CheckCircle2 className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
                  <span>{commentSuccess}</span>
                </div>
              ) : null}

              {commentError ? (
                <div
                  role="alert"
                  className="mt-4 flex items-start gap-2 rounded-[10px] border border-terracotta/40 bg-terracotta-bg px-3.5 py-2.5 text-[13px] text-terracotta-fg"
                >
                  <AlertCircle className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
                  <span>{commentError}</span>
                </div>
              ) : null}

              {isLoadingComments ? (
                <div className="mt-4 flex items-center gap-2 text-[13px] text-ink-muted">
                  <Loader2 className="size-4 animate-spin text-champagne" aria-hidden="true" />
                  <span>Refreshing conversation...</span>
                </div>
              ) : comments.length === 0 ? (
                <div className="mt-4 rounded-[10px] border border-dashed border-outline bg-ivory-high p-4 text-[13px] text-ink-muted">
                  No comments yet. Start the conversation with your project lead below.
                </div>
              ) : (
                <ul className="mt-4 space-y-2.5">
                  {comments.map((item) => {
                    const parent = item.parent_comment_id
                      ? commentsById.get(item.parent_comment_id)
                      : undefined
                    return (
                      <li
                        key={item.id}
                        className={cn(
                          'rounded-[10px] border p-3.5',
                          item.author_role === 'OWNER'
                            ? 'border-champagne/60 bg-ivory-high'
                            : 'border-outline bg-ivory',
                        )}
                      >
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <div className="flex flex-wrap items-center gap-2">
                            <span
                              className={cn(
                                'rounded-full border px-2 py-0.5 text-[10px] font-semibold tracking-wide uppercase',
                                item.author_role === 'OWNER'
                                  ? 'border-primary bg-primary text-ivory'
                                  : 'border-outline bg-cream-low text-ink',
                              )}
                            >
                              {item.author_role === 'OWNER' ? 'Project Owner' : 'Client'}
                            </span>
                            <span className="text-[13px] font-medium text-ink">
                              {item.author_name}
                            </span>
                          </div>

                          <div className="flex items-center gap-2">
                            <span className="text-[11px] text-ink-muted">
                              {formatReviewDateTime(item.created_at)}
                            </span>
                            <button
                              type="button"
                              onClick={() => {
                                setReplyParentComment(item)
                                setCommentError(null)
                              }}
                              className="inline-flex items-center gap-1 rounded-[6px] border border-outline bg-ivory-high px-2 py-0.5 text-[11px] font-medium text-ink hover:bg-cream-low"
                            >
                              <Reply className="size-3" aria-hidden="true" />
                              <span>Reply</span>
                            </button>
                          </div>
                        </div>

                        {parent ? (
                          <div className="mt-2 rounded-[6px] border-l-2 border-champagne bg-cream-low/60 px-2.5 py-1.5 text-[12px] text-ink-muted">
                            <span className="font-medium text-ink">
                              Replying to {parent.author_name}:
                            </span>{' '}
                            <span className="line-clamp-2">{parent.body}</span>
                          </div>
                        ) : null}

                        <p className="mt-2 break-words whitespace-pre-wrap text-[14px] leading-[21px] text-ink">
                          {item.body}
                        </p>
                      </li>
                    )
                  })}
                </ul>
              )}

              <form
                onSubmit={handleSubmitComment}
                className="mt-4 rounded-[12px] border border-outline bg-ivory-high p-4"
              >
                {replyParentComment ? (
                  <div className="mb-3 flex items-center justify-between gap-2 rounded-[8px] border border-champagne/50 bg-ivory px-3 py-1.5 text-[12px] text-ink">
                    <span className="truncate">
                      Replying to <strong>{replyParentComment.author_name}</strong>:{' '}
                      {replyParentComment.body}
                    </span>
                    <button
                      type="button"
                      onClick={() => setReplyParentComment(null)}
                      aria-label="Cancel reply"
                      className="rounded p-0.5 text-ink-muted hover:text-ink"
                    >
                      <X className="size-3.5" aria-hidden="true" />
                    </button>
                  </div>
                ) : null}

                <div className="grid gap-3">
                  <div className="flex flex-col gap-1">
                    <label
                      htmlFor="shared-comment-author-input"
                      className="text-[12px] font-medium text-ink"
                    >
                      Your Name <span className="text-terracotta-fg">*</span>
                    </label>
                    <input
                      id="shared-comment-author-input"
                      type="text"
                      maxLength={120}
                      placeholder="e.g., Claire Morgan"
                      value={commentAuthorName}
                      disabled={isPostingComment}
                      onChange={(e) => setCommentAuthorName(e.target.value)}
                      className="w-full rounded-[8px] border border-outline bg-ivory px-3 py-2 text-[13px] text-ink outline-none focus:border-primary disabled:opacity-60 sm:max-w-xs"
                    />
                  </div>

                  <div className="flex flex-col gap-1">
                    <label
                      htmlFor="shared-comment-body-input"
                      className="text-[12px] font-medium text-ink"
                    >
                      Comment <span className="text-terracotta-fg">*</span>
                    </label>
                    <textarea
                      id="shared-comment-body-input"
                      rows={3}
                      maxLength={4000}
                      placeholder="Leave a note, ask a follow-up, or reply to an owner message..."
                      value={commentBody}
                      disabled={isPostingComment}
                      onChange={(e) => setCommentBody(e.target.value)}
                      className="w-full rounded-[8px] border border-outline bg-ivory px-3 py-2 text-[13px] text-ink outline-none focus:border-primary disabled:opacity-60"
                    />
                  </div>
                </div>

                <div className="mt-3 flex justify-end">
                  <button
                    type="submit"
                    disabled={isPostingComment}
                    className="inline-flex items-center gap-1.5 rounded-[8px] bg-primary px-4 py-2 text-[12px] font-medium text-ivory hover:bg-sidebar-surface disabled:opacity-60"
                  >
                    {isPostingComment ? (
                      <Loader2 className="size-3.5 animate-spin" aria-hidden="true" />
                    ) : (
                      <Send className="size-3.5 text-champagne" aria-hidden="true" />
                    )}
                    <span>{replyParentComment ? 'Send Reply' : 'Post Comment'}</span>
                  </button>
                </div>
              </form>
            </section>

            {/* Client Decision & Feedback Section */}
            <section
              aria-labelledby="decision-heading"
              className="rounded-[14px] border border-outline bg-ivory p-5 shadow-[0_4px_24px_rgba(23,23,23,0.05)] sm:p-6"
            >
              <div className="border-b border-outline-soft pb-3">
                <h2 id="decision-heading" className="text-[17px] font-semibold text-ink">
                  Submit Review Decision
                </h2>
                <p className="mt-1 text-[13px] text-ink-muted">
                  Confirm that this brief is ready to move forward or request revisions with
                  specific feedback.
                </p>
              </div>

              {submitSuccess ? (
                <div
                  role="status"
                  className="mt-4 flex items-start gap-2.5 rounded-[10px] border border-olive/40 bg-olive-bg px-4 py-3 text-[13px] text-olive-fg"
                >
                  <CheckCircle2 className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
                  <span>{submitSuccess}</span>
                </div>
              ) : null}

              {formError ? (
                <div
                  role="alert"
                  className="mt-4 flex items-start gap-2.5 rounded-[10px] border border-terracotta/40 bg-terracotta-bg px-4 py-3 text-[13px] text-terracotta-fg"
                >
                  <AlertCircle className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
                  <span>{formError}</span>
                </div>
              ) : null}

              <div className="mt-4 grid gap-4 sm:grid-cols-2">
                <div className="flex flex-col gap-1.5">
                  <label htmlFor="reviewer-name-input" className="text-[13px] font-medium text-ink">
                    Your Name <span className="text-terracotta-fg">*</span>
                  </label>
                  <input
                    id="reviewer-name-input"
                    type="text"
                    maxLength={120}
                    placeholder="e.g., Claire Morgan"
                    value={reviewerName}
                    disabled={isSubmittingDecision}
                    onChange={(e) => handleSyncParticipantName(e.target.value)}
                    className="w-full rounded-[8px] border border-outline bg-ivory px-3 py-2 text-[14px] text-ink outline-none focus:border-primary disabled:opacity-60"
                  />
                </div>

                <div className="flex flex-col gap-1.5">
                  <label
                    htmlFor="reviewer-email-input"
                    className="text-[13px] font-medium text-ink"
                  >
                    Email Address <span className="text-ink-muted">(optional)</span>
                  </label>
                  <input
                    id="reviewer-email-input"
                    type="email"
                    maxLength={320}
                    placeholder="claire@company.com"
                    value={reviewerEmail}
                    disabled={isSubmittingDecision}
                    onChange={(e) => setReviewerEmail(e.target.value)}
                    className="w-full rounded-[8px] border border-outline bg-ivory px-3 py-2 text-[14px] text-ink outline-none focus:border-primary disabled:opacity-60"
                  />
                </div>
              </div>

              <div className="mt-4 flex flex-col gap-1.5">
                <label
                  htmlFor="reviewer-feedback-input"
                  className="text-[13px] font-medium text-ink"
                >
                  Review Feedback{' '}
                  <span className="text-ink-muted">
                    (required when requesting changes, optional when approving)
                  </span>
                </label>
                <textarea
                  id="reviewer-feedback-input"
                  rows={4}
                  maxLength={5000}
                  placeholder="Share approval notes or list exact changes required before sign-off..."
                  value={feedback}
                  disabled={isSubmittingDecision}
                  onChange={(e) => setFeedback(e.target.value)}
                  className="w-full rounded-[8px] border border-outline bg-ivory px-3 py-2 text-[14px] text-ink outline-none focus:border-primary disabled:opacity-60"
                />
              </div>

              <div className="mt-5 flex flex-col-reverse gap-2.5 sm:flex-row sm:justify-end">
                <button
                  type="button"
                  disabled={isSubmittingDecision}
                  onClick={() => handleOpenDecisionDialog('CHANGES_REQUESTED')}
                  className="inline-flex items-center justify-center gap-1.5 rounded-[8px] border border-terracotta/50 bg-ivory px-4 py-2.5 text-[13px] font-medium text-terracotta-fg transition-colors hover:bg-terracotta-bg disabled:opacity-60"
                >
                  <ShieldAlert className="size-4" aria-hidden="true" />
                  <span>Request Changes</span>
                </button>

                <button
                  type="button"
                  disabled={isSubmittingDecision}
                  onClick={() => handleOpenDecisionDialog('APPROVED')}
                  className="inline-flex items-center justify-center gap-1.5 rounded-[8px] bg-primary px-5 py-2.5 text-[13px] font-medium text-ivory transition-colors hover:bg-sidebar-surface disabled:opacity-60"
                >
                  <ShieldCheck className="size-4 text-champagne" aria-hidden="true" />
                  <span>Approve Brief</span>
                </button>
              </div>
            </section>

            {/* Link-Scoped Historical Decisions */}
            {workspace.reviews.length > 0 ? (
              <section
                aria-labelledby="link-review-history-heading"
                className="rounded-[14px] border border-outline bg-ivory p-5 shadow-[0_4px_24px_rgba(23,23,23,0.04)] sm:p-6"
              >
                <h2
                  id="link-review-history-heading"
                  className="text-[16px] font-semibold text-ink"
                >
                  Submitted Decisions on This Link ({workspace.reviews.length})
                </h2>
                <ul className="mt-3 space-y-2.5">
                  {workspace.reviews.map((item) => (
                    <li
                      key={item.id}
                      className="rounded-[10px] border border-outline bg-ivory-high p-3.5"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex items-center gap-2">
                          <span
                            className={cn(
                              'rounded-full border px-2 py-0.5 text-[10px] font-semibold uppercase',
                              item.decision === 'APPROVED'
                                ? 'border-olive/40 bg-olive-bg text-olive-fg'
                                : 'border-terracotta/40 bg-terracotta-bg text-terracotta-fg',
                            )}
                          >
                            {item.decision === 'APPROVED' ? 'Approved' : 'Changes Requested'}
                          </span>
                          <span className="font-mono text-[11px] text-ink-muted">
                            v{item.brief_version}
                          </span>
                          <span className="text-[13px] font-medium text-ink">
                            {item.reviewer_name}
                          </span>
                        </div>
                        <span className="text-[11px] text-ink-muted">
                          {formatReviewDateTime(item.created_at)}
                        </span>
                      </div>
                      {item.feedback ? (
                        <div className="mt-2 flex items-start gap-2 rounded-[8px] border border-outline-soft bg-ivory p-2.5 text-[13px] text-ink">
                          <MessageSquareText
                            className="mt-0.5 size-3.5 shrink-0 text-ink-muted"
                            aria-hidden="true"
                          />
                          <p className="break-words whitespace-pre-wrap">{item.feedback}</p>
                        </div>
                      ) : null}
                    </li>
                  ))}
                </ul>
              </section>
            ) : null}
          </div>
        )}
      </main>

      {/* Decision Confirmation Modal */}
      {pendingDecision ? (
        <div
          role="dialog"
          aria-modal="true"
          aria-labelledby="confirm-decision-title"
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/55 p-4 backdrop-blur-[2px]"
        >
          <div className="w-full max-w-md rounded-[14px] border border-outline bg-ivory p-5 shadow-xl sm:p-6">
            <h2 id="confirm-decision-title" className="text-[17px] font-semibold text-ink">
              {pendingDecision.decision === 'APPROVED'
                ? 'Confirm Brief Approval'
                : 'Confirm Change Request'}
            </h2>
            <p className="mt-2 text-[13px] leading-[20px] text-ink-muted">
              {pendingDecision.decision === 'APPROVED'
                ? `You are about to record official approval for ${workspace?.project_title ?? 'this brief'}${brief ? ` (v${brief.version})` : ''} under the name "${pendingDecision.reviewer_name}".`
                : `You are about to request revisions for ${workspace?.project_title ?? 'this brief'}${brief ? ` (v${brief.version})` : ''} under the name "${pendingDecision.reviewer_name}".`}
            </p>
            {pendingDecision.feedback ? (
              <div className="mt-3 rounded-[8px] border border-outline bg-ivory-high p-3 text-[13px] text-ink">
                <p className="text-[11px] font-semibold tracking-wide text-ink-muted uppercase">
                  Included Feedback
                </p>
                <p className="mt-1 break-words whitespace-pre-wrap">{pendingDecision.feedback}</p>
              </div>
            ) : null}

            <div className="mt-5 flex justify-end gap-2">
              <button
                type="button"
                disabled={isSubmittingDecision}
                onClick={() => setPendingDecision(null)}
                className="rounded-[8px] border border-outline bg-ivory-high px-3.5 py-2 text-[13px] font-medium text-ink-muted hover:text-ink disabled:opacity-60"
              >
                Go Back
              </button>
              <button
                type="button"
                disabled={isSubmittingDecision}
                onClick={() => {
                  void handleConfirmDecision()
                }}
                className={cn(
                  'inline-flex items-center gap-1.5 rounded-[8px] px-4 py-2 text-[13px] font-medium text-ivory disabled:opacity-60',
                  pendingDecision.decision === 'APPROVED'
                    ? 'bg-primary hover:bg-sidebar-surface'
                    : 'bg-terracotta hover:opacity-90',
                )}
              >
                {isSubmittingDecision ? (
                  <Loader2 className="size-3.5 animate-spin" aria-hidden="true" />
                ) : null}
                <span>
                  {pendingDecision.decision === 'APPROVED'
                    ? 'Submit Approval'
                    : 'Submit Change Request'}
                </span>
              </button>
            </div>
          </div>
        </div>
      ) : null}
    </div>
  )
}
