import { useEffect, useMemo, useState, type FormEvent } from 'react'
import {
  AlertCircle,
  Check,
  CheckCheck,
  CheckCircle2,
  Clock,
  Copy,
  HelpCircle,
  Link2,
  Loader2,
  MessageSquareText,
  Plus,
  RefreshCw,
  Reply,
  RotateCcw,
  Send,
  ShieldAlert,
  ShieldCheck,
  Trash2,
  X,
} from 'lucide-react'
import type { EphemeralShareInvite } from '@/hooks/useProjectClientReview'
import {
  formatApprovalStatusMeta,
  formatClientClarificationStatusMeta,
  formatReviewDateTime,
  formatShareLinkStatusMeta,
  validateCommentSubmission,
} from '@/lib/client-review-helpers'
import { cn } from '@/lib/utils'
import type {
  ApprovalStatus,
  OwnerBriefReviewItem,
  OwnerClarificationRequestItem,
  OwnerCommentCreateRequest,
  OwnerCommentItem,
  ShareLinkCreateRequest,
  ShareLinkSummary,
} from '@/types'

interface ProjectClientReviewSectionProps {
  approvalStatus: ApprovalStatus
  shareLinks: ShareLinkSummary[]
  reviews: OwnerBriefReviewItem[]
  comments: OwnerCommentItem[]
  unreadClientCommentCount: number
  clarificationRequests: OwnerClarificationRequestItem[]
  totalReviews: number
  hasMoreReviews: boolean
  isLoading: boolean
  isCreating: boolean
  isPostingComment: boolean
  isLoadingMoreReviews: boolean
  mutatingLinkIds: Set<string>
  loadError: string | null
  actionError: string | null
  actionNotice: string | null
  newlyCreatedInvite: EphemeralShareInvite | null
  onRefresh: () => Promise<void>
  onCreateShareLink: (payload: ShareLinkCreateRequest) => Promise<boolean>
  onRefreshLinkStatus: (shareLinkId: string) => Promise<void>
  onRevokeLink: (shareLinkId: string) => Promise<boolean>
  onLoadMoreReviews: () => Promise<void>
  onCreateOwnerComment: (payload: OwnerCommentCreateRequest) => Promise<boolean>
  onMarkCommentsRead: (shareLinkId?: string) => Promise<void>
  onNavigateToClarifications?: () => void
  onDismissInvite: () => void
  onClearFeedback: () => void
}

const EXPIRY_PRESETS = [7, 14, 30] as const

export function ProjectClientReviewSection({
  approvalStatus,
  shareLinks,
  reviews,
  comments,
  unreadClientCommentCount,
  clarificationRequests,
  totalReviews,
  hasMoreReviews,
  isLoading,
  isCreating,
  isPostingComment,
  isLoadingMoreReviews,
  mutatingLinkIds,
  loadError,
  actionError,
  actionNotice,
  newlyCreatedInvite,
  onRefresh,
  onCreateShareLink,
  onRefreshLinkStatus,
  onRevokeLink,
  onLoadMoreReviews,
  onCreateOwnerComment,
  onMarkCommentsRead,
  onNavigateToClarifications,
  onDismissInvite,
  onClearFeedback,
}: ProjectClientReviewSectionProps) {
  const [isComposerOpen, setIsComposerOpen] = useState(false)
  const [label, setLabel] = useState('')
  const [expiresInDays, setExpiresInDays] = useState<number>(14)
  const [allowClarifications, setAllowClarifications] = useState(true)
  const [resetApprovalStatus, setResetApprovalStatus] = useState(false)
  const [copiedInvite, setCopiedInvite] = useState(false)
  const [revokeCandidate, setRevokeCandidate] = useState<ShareLinkSummary | null>(null)
  const [formValidationError, setFormValidationError] = useState<string | null>(null)

  const [selectedThreadLinkId, setSelectedThreadLinkId] = useState<string>('all')
  const [replyTarget, setReplyTarget] = useState<OwnerCommentItem | null>(null)
  const [targetShareLinkId, setTargetShareLinkId] = useState<string>('')
  const [commentBody, setCommentBody] = useState('')
  const [commentError, setCommentError] = useState<string | null>(null)

  useEffect(() => {
    if (!revokeCandidate) {
      return
    }
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        setRevokeCandidate(null)
      }
    }
    window.addEventListener('keydown', handleKeyDown)
    return () => window.removeEventListener('keydown', handleKeyDown)
  }, [revokeCandidate])

  const statusMeta = formatApprovalStatusMeta(approvalStatus)
  const activeShareLinks = useMemo(
    () => shareLinks.filter((link) => link.status === 'ACTIVE'),
    [shareLinks],
  )
  const commentsById = useMemo(
    () => new Map(comments.map((comment) => [comment.id, comment])),
    [comments],
  )
  const visibleComments = useMemo(
    () =>
      selectedThreadLinkId === 'all'
        ? comments
        : comments.filter((item) => item.share_link_id === selectedThreadLinkId),
    [comments, selectedThreadLinkId],
  )
  const resolvedTargetLinkId =
    replyTarget?.share_link_id ??
    (targetShareLinkId && activeShareLinks.some((link) => link.id === targetShareLinkId)
      ? targetShareLinkId
      : activeShareLinks[0]?.id ?? '')
  const openClarificationReqCount = useMemo(
    () => clarificationRequests.filter((item) => item.status === 'OPEN').length,
    [clarificationRequests],
  )

  async function handleSubmitOwnerComment(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setCommentError(null)
    if (!resolvedTargetLinkId) {
      setCommentError('An active share link is required before posting a reply.')
      return
    }
    const validation = validateCommentSubmission({
      authorName: 'Project Owner',
      body: commentBody,
      requireAuthorName: false,
    })
    if (!validation.valid) {
      setCommentError(validation.error)
      return
    }
    const ok = await onCreateOwnerComment({
      share_link_id: resolvedTargetLinkId,
      parent_comment_id: replyTarget?.id ?? null,
      body: validation.normalized.body,
    })
    if (ok) {
      setCommentBody('')
      setReplyTarget(null)
    }
  }

  async function handleSubmitNewLink(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!Number.isInteger(expiresInDays) || expiresInDays < 1 || expiresInDays > 90) {
      setFormValidationError('Expiration must be between 1 and 90 days.')
      return
    }
    if (label.trim().length > 120) {
      setFormValidationError('Client label must be 120 characters or fewer.')
      return
    }
    setFormValidationError(null)
    const ok = await onCreateShareLink({
      label: label.trim() || null,
      allow_clarifications: allowClarifications,
      expires_in_days: expiresInDays,
      reset_approval_status:
        approvalStatus === 'CHANGES_REQUESTED' ? resetApprovalStatus : false,
    })
    if (ok) {
      setLabel('')
      setResetApprovalStatus(false)
      setIsComposerOpen(false)
      setCopiedInvite(false)
    }
  }

  async function handleCopyShareUrl(url: string) {
    try {
      await navigator.clipboard.writeText(url)
      setCopiedInvite(true)
      setTimeout(() => setCopiedInvite(false), 2500)
    } catch {
      // Clipboard API may be blocked in restricted browser tabs; link input remains selectable.
    }
  }

  async function handleConfirmRevoke() {
    if (!revokeCandidate) {
      return
    }
    const targetId = revokeCandidate.id
    const ok = await onRevokeLink(targetId)
    if (ok) {
      setRevokeCandidate(null)
    }
  }

  return (
    <section
      id="client-review-panel"
      aria-labelledby="client-review-heading"
      className="min-w-0 rounded-[14px] border border-outline bg-ivory p-4 shadow-[0_4px_24px_rgba(23,23,23,0.04)] sm:p-5 lg:p-7"
    >
      <div className="flex min-w-0 flex-col justify-between gap-4 border-b border-outline-soft pb-5 sm:flex-row sm:items-start">
        <div className="min-w-0 space-y-1.5">
          <div className="flex flex-wrap items-center gap-2.5">
            <h2
              id="client-review-heading"
              className="text-[18px] font-semibold tracking-[-0.2px] text-ink"
            >
              Client Review &amp; Approval
            </h2>
            <span
              className={cn(
                'inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-[11px] font-medium tracking-wide uppercase',
                statusMeta.badgeClass,
              )}
            >
              {approvalStatus === 'APPROVED' ? (
                <ShieldCheck className="size-3.5" aria-hidden="true" />
              ) : approvalStatus === 'CHANGES_REQUESTED' ? (
                <ShieldAlert className="size-3.5" aria-hidden="true" />
              ) : (
                <Clock className="size-3.5" aria-hidden="true" />
              )}
              <span>{statusMeta.label}</span>
            </span>
          </div>
          <p className="text-[13px] text-ink-muted">{statusMeta.description}</p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            disabled={isLoading}
            onClick={() => {
              void onRefresh()
            }}
            className="inline-flex items-center gap-1.5 rounded-[8px] border border-outline bg-ivory-high px-3 py-2 text-[13px] font-medium text-ink transition-colors hover:bg-cream-low disabled:opacity-60"
          >
            <RefreshCw
              className={cn('size-3.5', isLoading && 'animate-spin')}
              aria-hidden="true"
            />
            <span>Refresh</span>
          </button>

          <button
            type="button"
            onClick={() => {
              onClearFeedback()
              setFormValidationError(null)
              setIsComposerOpen((prev) => !prev)
            }}
            className="inline-flex items-center gap-1.5 rounded-[8px] bg-primary px-3.5 py-2 text-[13px] font-medium text-ivory transition-colors hover:bg-sidebar-surface"
          >
            <Plus className="size-4 text-champagne" aria-hidden="true" />
            <span>{isComposerOpen ? 'Close Share Form' : 'Create Share Link'}</span>
          </button>
        </div>
      </div>

      {/* Notifications & Errors */}
      {actionError ? (
        <div
          role="alert"
          className="mt-4 flex items-start justify-between gap-3 rounded-[10px] border border-terracotta/40 bg-terracotta-bg px-4 py-3 text-[13px] text-terracotta-fg"
        >
          <div className="flex items-start gap-2">
            <AlertCircle className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
            <span>{actionError}</span>
          </div>
          <button
            type="button"
            onClick={onClearFeedback}
            aria-label="Dismiss error message"
            className="rounded p-0.5 hover:bg-terracotta/10"
          >
            <X className="size-4" aria-hidden="true" />
          </button>
        </div>
      ) : null}

      {actionNotice ? (
        <div
          role="status"
          className="mt-4 flex items-start justify-between gap-3 rounded-[10px] border border-olive/35 bg-olive-bg px-4 py-3 text-[13px] text-olive-fg"
        >
          <div className="flex items-start gap-2">
            <CheckCircle2 className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
            <span>{actionNotice}</span>
          </div>
          <button
            type="button"
            onClick={onClearFeedback}
            aria-label="Dismiss notice"
            className="rounded p-0.5 hover:bg-olive/10"
          >
            <X className="size-4" aria-hidden="true" />
          </button>
        </div>
      ) : null}

      {/* One-Time Newly Minted Share URL Banner (Memory-Only) */}
      {newlyCreatedInvite ? (
        <div className="mt-4 rounded-[12px] border border-champagne bg-ivory-high p-4 shadow-[0_2px_12px_rgba(197,174,131,0.16)]">
          <div className="flex items-start justify-between gap-3">
            <div className="space-y-1">
              <div className="flex items-center gap-2 text-[13px] font-semibold text-ink">
                <Link2 className="size-4 text-champagne" aria-hidden="true" />
                <span>
                  One-Time Client Review Link
                  {newlyCreatedInvite.shareLink.label
                    ? ` · ${newlyCreatedInvite.shareLink.label}`
                    : ''}
                </span>
              </div>
              <p className="text-[12px] text-ink-muted">
                Copy this link now. For client privacy, BriefReady hashes tokens on save and will
                not display this raw invitation link again after dismissal or reload.
              </p>
            </div>
            <button
              type="button"
              onClick={onDismissInvite}
              aria-label="Hide one-time invitation link"
              className="rounded p-1 text-ink-muted hover:bg-cream-low hover:text-ink"
            >
              <X className="size-4" aria-hidden="true" />
            </button>
          </div>

          <div className="mt-3 flex flex-col gap-2 sm:flex-row sm:items-center">
            <label htmlFor="generated-share-url" className="sr-only">
              Generated client review URL
            </label>
            <input
              id="generated-share-url"
              type="text"
              readOnly
              value={newlyCreatedInvite.shareUrl}
              onFocus={(e) => e.currentTarget.select()}
              className="w-full rounded-[8px] border border-outline bg-ivory px-3 py-2 font-mono text-[12px] text-ink outline-none"
            />
            <button
              type="button"
              onClick={() => {
                void handleCopyShareUrl(newlyCreatedInvite.shareUrl)
              }}
              className="inline-flex shrink-0 items-center justify-center gap-1.5 rounded-[8px] bg-primary px-4 py-2 text-[13px] font-medium text-ivory transition-colors hover:bg-sidebar-surface"
            >
              {copiedInvite ? (
                <Check className="size-4 text-champagne" aria-hidden="true" />
              ) : (
                <Copy className="size-4 text-champagne" aria-hidden="true" />
              )}
              <span>{copiedInvite ? 'Copied Link' : 'Copy Link'}</span>
            </button>
          </div>
        </div>
      ) : null}

      {/* Create Share Link Composer */}
      {isComposerOpen ? (
        <form
          onSubmit={handleSubmitNewLink}
          className="mt-4 rounded-[12px] border border-outline bg-ivory-high p-4 sm:p-5"
        >
          <div className="grid gap-4 sm:grid-cols-2">
            <div className="flex flex-col gap-1.5">
              <label htmlFor="share-link-label" className="text-[13px] font-medium text-ink">
                Recipient or Round Label <span className="text-ink-muted">(optional)</span>
              </label>
              <input
                id="share-link-label"
                type="text"
                maxLength={120}
                placeholder="e.g., Acme Product Lead Review"
                value={label}
                onChange={(e) => setLabel(e.target.value)}
                className="w-full rounded-[8px] border border-outline bg-ivory px-3 py-2 text-[13px] text-ink outline-none focus:border-primary"
              />
            </div>

            <div className="flex flex-col gap-1.5">
              <label htmlFor="share-link-expiry" className="text-[13px] font-medium text-ink">
                Expires After (Days, 1–90)
              </label>
              <div className="flex flex-wrap items-center gap-2">
                {EXPIRY_PRESETS.map((days) => (
                  <button
                    key={days}
                    type="button"
                    onClick={() => setExpiresInDays(days)}
                    className={cn(
                      'rounded-[6px] border px-2.5 py-1.5 font-mono text-[12px] transition-colors',
                      expiresInDays === days
                        ? 'border-primary bg-primary text-ivory'
                        : 'border-outline bg-ivory text-ink-muted hover:text-ink',
                    )}
                  >
                    {days}d
                  </button>
                ))}
                <input
                  id="share-link-expiry"
                  type="number"
                  min={1}
                  max={90}
                  value={expiresInDays}
                  onChange={(e) => {
                    const parsed = Number.parseInt(e.target.value, 10)
                    setExpiresInDays(Number.isNaN(parsed) ? 14 : parsed)
                  }}
                  className="w-20 rounded-[8px] border border-outline bg-ivory px-2.5 py-1.5 font-mono text-[13px] text-ink outline-none focus:border-primary"
                />
              </div>
            </div>
          </div>

          <div className="mt-4 flex flex-col gap-2.5">
            <label className="inline-flex cursor-pointer items-center gap-2 text-[13px] text-ink">
              <input
                type="checkbox"
                checked={allowClarifications}
                onChange={(e) => setAllowClarifications(e.target.checked)}
                className="size-4 accent-primary"
              />
              <span>Allow client to answer open clarification questions on this link</span>
            </label>

            {approvalStatus === 'CHANGES_REQUESTED' ? (
              <label className="inline-flex cursor-pointer items-center gap-2 text-[13px] text-ink">
                <input
                  type="checkbox"
                  checked={resetApprovalStatus}
                  onChange={(e) => setResetApprovalStatus(e.target.checked)}
                  className="size-4 accent-primary"
                />
                <span className="inline-flex items-center gap-1">
                  <RotateCcw className="size-3.5 text-terracotta" aria-hidden="true" />
                  Move project review status back to Pending Review
                </span>
              </label>
            ) : null}
          </div>

          {formValidationError ? (
            <p className="mt-3 text-[12px] font-medium text-terracotta-fg" role="alert">
              {formValidationError}
            </p>
          ) : null}

          <div className="mt-4 flex flex-wrap items-center justify-end gap-2">
            <button
              type="button"
              onClick={() => setIsComposerOpen(false)}
              className="rounded-[8px] border border-outline bg-ivory px-3.5 py-1.5 text-[13px] font-medium text-ink-muted hover:text-ink"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={isCreating}
              className="inline-flex items-center gap-1.5 rounded-[8px] bg-primary px-4 py-1.5 text-[13px] font-medium text-ivory hover:bg-sidebar-surface disabled:opacity-60"
            >
              {isCreating ? (
                <Loader2 className="size-3.5 animate-spin" aria-hidden="true" />
              ) : (
                <Link2 className="size-3.5 text-champagne" aria-hidden="true" />
              )}
              <span>Generate Invitation Link</span>
            </button>
          </div>
        </form>
      ) : null}

      {loadError ? (
        <div className="mt-5 rounded-[10px] border border-terracotta/40 bg-terracotta-bg px-4 py-3 text-[13px] text-terracotta-fg">
          {loadError}
        </div>
      ) : null}

      {isLoading ? (
        <div className="mt-5 flex items-center gap-2.5 py-6 text-[13px] text-ink-muted">
          <Loader2 className="size-4 animate-spin text-champagne" aria-hidden="true" />
          <span>Loading share links and client review history...</span>
        </div>
      ) : (
        <div className="mt-6 grid min-w-0 gap-6 lg:grid-cols-2">
          {/* Share Links Column */}
          <div className="flex min-w-0 flex-col gap-3">
            <div className="flex items-center justify-between">
              <h3 className="text-[13px] font-semibold tracking-wide text-ink-muted uppercase">
                Invitation Links ({shareLinks.length})
              </h3>
            </div>

            {shareLinks.length === 0 ? (
              <div className="rounded-[10px] border border-dashed border-outline bg-ivory-high p-4 text-[13px] text-ink-muted">
                No share links created yet. Generate an invitation link to let clients review this
                brief without creating an account.
              </div>
            ) : (
              <ul className="space-y-2.5">
                {shareLinks.map((link) => {
                  const linkMeta = formatShareLinkStatusMeta(link.status)
                  const isMutating = mutatingLinkIds.has(link.id)
                  return (
                    <li
                      key={link.id}
                      className="rounded-[10px] border border-outline bg-ivory-high p-3.5"
                    >
                      <div className="flex items-start justify-between gap-3">
                        <div className="min-w-0 space-y-1">
                          <div className="flex flex-wrap items-center gap-2">
                            <span className="truncate text-[14px] font-medium text-ink">
                              {link.label || 'Untitled Review Link'}
                            </span>
                            <span
                              className={cn(
                                'rounded-full border px-2 py-0.5 text-[10px] font-semibold tracking-wide uppercase',
                                linkMeta.badgeClass,
                              )}
                            >
                              {linkMeta.label}
                            </span>
                          </div>
                          <p className="text-[12px] text-ink-muted">
                            Created {formatReviewDateTime(link.created_at)} ·{' '}
                            {link.status === 'REVOKED' && link.revoked_at
                              ? `Revoked ${formatReviewDateTime(link.revoked_at)}`
                              : `Expires ${formatReviewDateTime(link.expires_at)}`}
                          </p>
                          <p className="text-[11px] text-ink-muted">
                            Clarification replies:{' '}
                            {link.allow_clarifications ? 'Enabled' : 'Read-only brief'}
                          </p>
                        </div>

                        <div className="flex shrink-0 items-center gap-1.5">
                          <button
                            type="button"
                            disabled={isMutating}
                            onClick={() => {
                              void onRefreshLinkStatus(link.id)
                            }}
                            title="Refresh link status"
                            aria-label={`Refresh status for ${link.label || 'share link'}`}
                            className="rounded-[6px] border border-outline bg-ivory p-1.5 text-ink-muted hover:text-ink disabled:opacity-50"
                          >
                            <RefreshCw
                              className={cn('size-3.5', isMutating && 'animate-spin')}
                              aria-hidden="true"
                            />
                          </button>

                          {link.status === 'ACTIVE' ? (
                            <button
                              type="button"
                              disabled={isMutating}
                              onClick={() => setRevokeCandidate(link)}
                              className="inline-flex items-center gap-1 rounded-[6px] border border-terracotta/40 bg-ivory px-2.5 py-1 text-[12px] font-medium text-terracotta-fg hover:bg-terracotta-bg disabled:opacity-50"
                            >
                              <Trash2 className="size-3" aria-hidden="true" />
                              <span>Revoke</span>
                            </button>
                          ) : null}
                        </div>
                      </div>
                    </li>
                  )
                })}
              </ul>
            )}
          </div>

          {/* Client Review History Column */}
          <div className="flex min-w-0 flex-col gap-3">
            <div className="flex items-center justify-between">
              <h3 className="text-[13px] font-semibold tracking-wide text-ink-muted uppercase">
                Client Feedback &amp; Approvals ({totalReviews})
              </h3>
            </div>

            {reviews.length === 0 ? (
              <div className="rounded-[10px] border border-dashed border-outline bg-ivory-high p-4 text-[13px] text-ink-muted">
                No client decisions recorded yet. Approvals and change requests submitted via share
                links will appear here chronologically.
              </div>
            ) : (
              <div className="space-y-2.5">
                <ul className="space-y-2.5">
                  {reviews.map((review) => (
                    <li
                      key={review.id}
                      className="rounded-[10px] border border-outline bg-ivory-high p-3.5"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex flex-wrap items-center gap-2">
                          <span
                            className={cn(
                              'inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[10px] font-semibold tracking-wide uppercase',
                              review.decision === 'APPROVED'
                                ? 'border-olive/40 bg-olive-bg text-olive-fg'
                                : 'border-terracotta/40 bg-terracotta-bg text-terracotta-fg',
                            )}
                          >
                            {review.decision === 'APPROVED' ? 'Approved' : 'Changes Requested'}
                          </span>
                          <span className="rounded bg-cream-low px-1.5 py-0.5 font-mono text-[11px] text-ink-muted">
                            Brief v{review.brief_version}
                          </span>
                        </div>
                        <span className="text-[11px] text-ink-muted">
                          {formatReviewDateTime(review.created_at)}
                        </span>
                      </div>

                      <p className="mt-2 text-[13px] font-medium text-ink">
                        {review.reviewer_name}
                        {review.reviewer_email ? (
                          <span className="font-normal text-ink-muted">
                            {' '}
                            ({review.reviewer_email})
                          </span>
                        ) : null}
                      </p>

                      {review.feedback ? (
                        <div className="mt-2 flex items-start gap-2 rounded-[8px] border border-outline-soft bg-ivory p-2.5 text-[13px] leading-[19px] text-ink">
                          <MessageSquareText
                            className="mt-0.5 size-3.5 shrink-0 text-ink-muted"
                            aria-hidden="true"
                          />
                          <p className="break-words whitespace-pre-wrap">{review.feedback}</p>
                        </div>
                      ) : null}
                    </li>
                  ))}
                </ul>

                {hasMoreReviews ? (
                  <button
                    type="button"
                    disabled={isLoadingMoreReviews}
                    onClick={() => {
                      void onLoadMoreReviews()
                    }}
                    className="inline-flex items-center justify-center gap-1.5 rounded-[8px] border border-outline bg-ivory-high px-3.5 py-2 text-[12px] font-medium text-ink hover:bg-cream-low disabled:opacity-60"
                  >
                    {isLoadingMoreReviews ? (
                      <Loader2 className="size-3.5 animate-spin" aria-hidden="true" />
                    ) : null}
                    <span>Load Older Reviews</span>
                  </button>
                ) : null}
              </div>
            )}
          </div>
        </div>
      )}

      {!isLoading ? (
        <div className="mt-6 grid min-w-0 gap-6 border-t border-outline-soft pt-6 lg:grid-cols-3">
          {/* Two-Way Client Discussion Thread */}
          <div className="flex min-w-0 flex-col gap-3 lg:col-span-2">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap items-center gap-2">
                <h3 className="text-[13px] font-semibold tracking-wide text-ink-muted uppercase">
                  Client Discussion Thread ({comments.length})
                </h3>
                {unreadClientCommentCount > 0 ? (
                  <span className="rounded-full border border-champagne bg-champagne/20 px-2 py-0.5 text-[10px] font-semibold tracking-wide text-ink uppercase">
                    {unreadClientCommentCount} Unread Client
                  </span>
                ) : null}
              </div>

              <div className="flex flex-wrap items-center gap-2">
                {shareLinks.length > 1 ? (
                  <select
                    aria-label="Filter comments by share link"
                    value={selectedThreadLinkId}
                    onChange={(e) => setSelectedThreadLinkId(e.target.value)}
                    className="rounded-[6px] border border-outline bg-ivory-high px-2.5 py-1 text-[12px] text-ink outline-none focus:border-primary"
                  >
                    <option value="all">All Links ({comments.length})</option>
                    {shareLinks.map((link) => (
                      <option key={link.id} value={link.id}>
                        {link.label || 'Untitled Review Link'}
                      </option>
                    ))}
                  </select>
                ) : null}

                {unreadClientCommentCount > 0 ? (
                  <button
                    type="button"
                    onClick={() => {
                      void onMarkCommentsRead(
                        selectedThreadLinkId === 'all' ? undefined : selectedThreadLinkId,
                      )
                    }}
                    className="inline-flex items-center gap-1 rounded-[6px] border border-outline bg-ivory-high px-2.5 py-1 text-[12px] font-medium text-ink hover:bg-cream-low"
                  >
                    <CheckCheck className="size-3.5 text-olive" aria-hidden="true" />
                    <span>Mark Read</span>
                  </button>
                ) : null}
              </div>
            </div>

            {visibleComments.length === 0 ? (
              <div className="rounded-[10px] border border-dashed border-outline bg-ivory-high p-4 text-[13px] text-ink-muted">
                No conversation messages yet. Client comments and your replies will appear here
                chronologically.
              </div>
            ) : (
              <ul className="space-y-2.5">
                {visibleComments.map((item) => {
                  const parentComment = item.parent_comment_id
                    ? commentsById.get(item.parent_comment_id)
                    : undefined
                  const isUnreadClient =
                    item.author_role === 'CLIENT' && item.owner_read_at === null
                  const linkStillActive = shareLinks.some(
                    (link) => link.id === item.share_link_id && link.status === 'ACTIVE',
                  )

                  return (
                    <li
                      key={item.id}
                      className={cn(
                        'rounded-[10px] border p-3.5',
                        item.author_role === 'OWNER'
                          ? 'border-champagne/45 bg-ivory'
                          : isUnreadClient
                            ? 'border-champagne bg-ivory-high'
                            : 'border-outline bg-ivory-high',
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
                          {item.share_link_label ? (
                            <span className="rounded bg-cream-low px-1.5 py-0.5 text-[11px] text-ink-muted">
                              {item.share_link_label}
                            </span>
                          ) : null}
                          {isUnreadClient ? (
                            <span className="rounded-full bg-champagne/25 px-2 py-0.5 text-[10px] font-semibold uppercase text-ink">
                              New
                            </span>
                          ) : null}
                        </div>

                        <div className="flex items-center gap-2">
                          <span className="text-[11px] text-ink-muted">
                            {formatReviewDateTime(item.created_at)}
                          </span>
                          {linkStillActive ? (
                            <button
                              type="button"
                              onClick={() => {
                                setReplyTarget(item)
                                setTargetShareLinkId(item.share_link_id)
                                setCommentError(null)
                              }}
                              className="inline-flex items-center gap-1 rounded-[6px] border border-outline bg-ivory px-2 py-0.5 text-[11px] font-medium text-ink hover:bg-cream-low"
                            >
                              <Reply className="size-3" aria-hidden="true" />
                              <span>Reply</span>
                            </button>
                          ) : null}
                        </div>
                      </div>

                      {parentComment ? (
                        <div className="mt-2 rounded-[6px] border-l-2 border-champagne bg-cream-low/60 px-2.5 py-1.5 text-[12px] text-ink-muted">
                          <span className="font-medium text-ink">
                            Replying to {parentComment.author_name}:
                          </span>{' '}
                          <span className="line-clamp-2">{parentComment.body}</span>
                        </div>
                      ) : null}

                      <p className="mt-2 break-words whitespace-pre-wrap text-[13px] leading-[19px] text-ink">
                        {item.body}
                      </p>
                    </li>
                  )
                })}
              </ul>
            )}

            {/* Owner Reply Composer */}
            {activeShareLinks.length > 0 ? (
              <form
                onSubmit={handleSubmitOwnerComment}
                className="rounded-[10px] border border-outline bg-ivory-high p-3.5"
              >
                {replyTarget ? (
                  <div className="mb-2 flex items-center justify-between gap-2 rounded-[6px] border border-champagne/50 bg-ivory px-2.5 py-1.5 text-[12px] text-ink">
                    <span className="truncate">
                      Replying to <strong>{replyTarget.author_name}</strong>:{' '}
                      {replyTarget.body}
                    </span>
                    <button
                      type="button"
                      onClick={() => setReplyTarget(null)}
                      aria-label="Cancel reply target"
                      className="rounded p-0.5 text-ink-muted hover:text-ink"
                    >
                      <X className="size-3.5" aria-hidden="true" />
                    </button>
                  </div>
                ) : activeShareLinks.length > 1 ? (
                  <div className="mb-2 flex flex-wrap items-center gap-2">
                    <label
                      htmlFor="owner-comment-link-select"
                      className="text-[12px] font-medium text-ink-muted"
                    >
                      Post to link thread:
                    </label>
                    <select
                      id="owner-comment-link-select"
                      value={resolvedTargetLinkId}
                      onChange={(e) => setTargetShareLinkId(e.target.value)}
                      className="rounded-[6px] border border-outline bg-ivory px-2.5 py-1 text-[12px] text-ink outline-none focus:border-primary"
                    >
                      {activeShareLinks.map((link) => (
                        <option key={link.id} value={link.id}>
                          {link.label || 'Untitled Review Link'}
                        </option>
                      ))}
                    </select>
                  </div>
                ) : null}

                <label htmlFor="owner-comment-input" className="sr-only">
                  Reply to client thread
                </label>
                <textarea
                  id="owner-comment-input"
                  rows={2}
                  maxLength={4000}
                  disabled={isPostingComment}
                  value={commentBody}
                  onChange={(e) => setCommentBody(e.target.value)}
                  placeholder="Write a reply visible to the client on this share link..."
                  className="w-full rounded-[8px] border border-outline bg-ivory px-3 py-2 text-[13px] text-ink outline-none focus:border-primary disabled:opacity-60"
                />

                {commentError ? (
                  <p role="alert" className="mt-1.5 text-[12px] text-terracotta-fg">
                    {commentError}
                  </p>
                ) : null}

                <div className="mt-2 flex justify-end">
                  <button
                    type="submit"
                    disabled={isPostingComment}
                    className="inline-flex items-center gap-1.5 rounded-[8px] bg-primary px-3.5 py-1.5 text-[12px] font-medium text-ivory hover:bg-sidebar-surface disabled:opacity-60"
                  >
                    {isPostingComment ? (
                      <Loader2 className="size-3.5 animate-spin" aria-hidden="true" />
                    ) : (
                      <Send className="size-3.5 text-champagne" aria-hidden="true" />
                    )}
                    <span>{replyTarget ? 'Send Reply' : 'Post Owner Comment'}</span>
                  </button>
                </div>
              </form>
            ) : shareLinks.length > 0 ? (
              <p className="text-[12px] text-ink-muted">
                Existing links are expired or revoked. Create a new active share link to continue the
                live conversation.
              </p>
            ) : null}
          </div>

          {/* Client-Initiated Clarification Requests Snapshot */}
          <div className="flex min-w-0 flex-col gap-3">
            <div className="flex items-center justify-between gap-2">
              <h3 className="text-[13px] font-semibold tracking-wide text-ink-muted uppercase">
                Client Questions ({clarificationRequests.length})
              </h3>
              {openClarificationReqCount > 0 ? (
                <span className="rounded-full border border-terracotta/40 bg-terracotta-bg px-2 py-0.5 text-[10px] font-semibold uppercase text-terracotta-fg">
                  {openClarificationReqCount} Open
                </span>
              ) : null}
            </div>

            {clarificationRequests.length === 0 ? (
              <div className="rounded-[10px] border border-dashed border-outline bg-ivory-high p-4 text-[13px] text-ink-muted">
                No client-submitted clarification requests yet. Questions asked by clients on active
                links appear here and in the Clarifications tab.
              </div>
            ) : (
              <ul className="space-y-2.5">
                {clarificationRequests.slice(0, 4).map((reqItem) => {
                  const reqStatusMeta = formatClientClarificationStatusMeta(reqItem.status)
                  return (
                    <li
                      key={reqItem.id}
                      className="rounded-[10px] border border-outline bg-ivory-high p-3"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-1.5">
                        <span className="text-[12px] font-medium text-ink">
                          {reqItem.requester_name}
                        </span>
                        <span
                          className={cn(
                            'rounded-full border px-2 py-0.5 text-[10px] font-semibold uppercase',
                            reqStatusMeta.badgeClass,
                          )}
                        >
                          {reqStatusMeta.label}
                        </span>
                      </div>
                      <p className="mt-1.5 line-clamp-2 text-[13px] text-ink">{reqItem.question}</p>
                      {reqItem.owner_response ? (
                        <p className="mt-1.5 line-clamp-2 rounded bg-ivory px-2 py-1 text-[12px] text-ink-muted">
                          Answer: {reqItem.owner_response}
                        </p>
                      ) : null}
                    </li>
                  )
                })}
              </ul>
            )}

            {onNavigateToClarifications ? (
              <button
                type="button"
                onClick={onNavigateToClarifications}
                className="inline-flex items-center justify-center gap-1.5 rounded-[8px] border border-outline bg-ivory-high px-3.5 py-2 text-[12px] font-medium text-ink hover:bg-cream-low"
              >
                <HelpCircle className="size-3.5 text-champagne" aria-hidden="true" />
                <span>Manage Client Clarifications</span>
              </button>
            ) : null}
          </div>
        </div>
      ) : null}

      {/* Revoke Confirmation Dialog */}
      {revokeCandidate ? (
        <div
          role="dialog"
          aria-modal="true"
          aria-labelledby="revoke-dialog-title"
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4 backdrop-blur-[2px]"
        >
          <div className="w-full max-w-md rounded-[14px] border border-outline bg-ivory p-5 shadow-xl">
            <h3 id="revoke-dialog-title" className="text-[16px] font-semibold text-ink">
              Revoke Share Link?
            </h3>
            <p className="mt-2 text-[13px] leading-[20px] text-ink-muted">
              Revoking{' '}
              <span className="font-medium text-ink">
                {revokeCandidate.label || 'this invitation link'}
              </span>{' '}
              will immediately block further client review access on this link. Previously submitted
              approvals and feedback remain preserved.
            </p>
            <div className="mt-5 flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setRevokeCandidate(null)}
                className="rounded-[8px] border border-outline bg-ivory-high px-3.5 py-2 text-[13px] font-medium text-ink-muted hover:text-ink"
              >
                Keep Active
              </button>
              <button
                type="button"
                disabled={mutatingLinkIds.has(revokeCandidate.id)}
                onClick={() => {
                  void handleConfirmRevoke()
                }}
                className="inline-flex items-center gap-1.5 rounded-[8px] bg-terracotta px-4 py-2 text-[13px] font-medium text-ivory hover:opacity-90 disabled:opacity-60"
              >
                {mutatingLinkIds.has(revokeCandidate.id) ? (
                  <Loader2 className="size-3.5 animate-spin" aria-hidden="true" />
                ) : null}
                <span>Confirm Revoke</span>
              </button>
            </div>
          </div>
        </div>
      ) : null}
    </section>
  )
}
