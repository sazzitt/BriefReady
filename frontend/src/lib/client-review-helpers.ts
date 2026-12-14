import { BriefReadyApiError } from '../services/apiClient.ts'
import type {
  ApprovalStatus,
  ClientClarificationStatus,
  OwnerBriefReviewItem,
  OwnerClarificationRequestItem,
  OwnerClarificationRequestListResponse,
  OwnerCommentItem,
  OwnerCommentListResponse,
  OwnerReviewListResponse,
  ReviewDecision,
  ShareLinkListResponse,
  ShareLinkStatus,
  ShareLinkSummary,
} from '../types/briefready.ts'

const EMAIL_REGEX = /^[^@\s]+@[^@\s]+\.[^@\s]+$/

// Volatile heap-only storage so React StrictMode double-mounts survive without persisting tokens
// to localStorage, sessionStorage, cookies, URLs, or backend fields. Refresh clears it cleanly.
let volatileInMemoryShareToken: string | null = null

export interface StatusMeta {
  label: string
  description: string
  badgeClass: string
}

export function isPublicReviewPathname(pathname: string): boolean {
  const normalized = pathname.replace(/\/+$/, '') || '/'
  return normalized === '/review'
}

export function extractShareTokenFromHash(hash: string): string | null {
  if (!hash) {
    return null
  }
  const stripped = hash.startsWith('#') ? hash.slice(1) : hash
  const trimmed = stripped.trim()
  if (!trimmed) {
    return null
  }
  const rawCandidate = trimmed.toLowerCase().startsWith('token=')
    ? trimmed.slice(6).trim()
    : trimmed
  if (!rawCandidate || rawCandidate.length > 512) {
    return null
  }
  return rawCandidate
}

/**
 * Extracts #<share_token> from location.hash, caches it strictly in JS heap memory for the active
 * render session, and immediately scrubs the URL hash via history.replaceState.
 */
export function consumeAndScrubShareTokenFromBrowserUrl(): string | null {
  if (typeof window === 'undefined') {
    return volatileInMemoryShareToken
  }
  const fromHash = extractShareTokenFromHash(window.location.hash)
  if (fromHash) {
    volatileInMemoryShareToken = fromHash
    const cleanUrl = `${window.location.pathname}${window.location.search}`
    window.history.replaceState(null, '', cleanUrl)
  }
  return volatileInMemoryShareToken
}

/** Test-only reset for in-memory token state across unit test assertions. */
export function resetInMemoryShareTokenForTests(): void {
  volatileInMemoryShareToken = null
}

/** Builds a fragment-based client invitation URL (/review#<token>) so tokens never hit query logs. */
export function buildShareInviteUrl(origin: string, rawToken: string): string {
  const cleanOrigin = origin.replace(/\/+$/, '')
  return `${cleanOrigin}/review#${rawToken}`
}

export function formatApprovalStatusMeta(status: ApprovalStatus | undefined): StatusMeta {
  switch (status) {
    case 'APPROVED':
      return {
        label: 'Approved',
        description: 'Client has signed off on this project brief.',
        badgeClass: 'border-olive/40 bg-olive-bg text-olive-fg',
      }
    case 'CHANGES_REQUESTED':
      return {
        label: 'Changes Requested',
        description: 'Client requested updates before final approval.',
        badgeClass: 'border-terracotta/40 bg-terracotta-bg text-terracotta-fg',
      }
    case 'PENDING_REVIEW':
      return {
        label: 'Pending Review',
        description: 'Shared with client and awaiting approval or feedback.',
        badgeClass: 'border-champagne/60 bg-champagne/15 text-ink',
      }
    case 'NONE':
    default:
      return {
        label: 'Not Shared Yet',
        description: 'No client review invitation has been sent yet.',
        badgeClass: 'border-outline bg-cream-low text-ink-muted',
      }
  }
}

export function formatShareLinkStatusMeta(status: ShareLinkStatus): {
  label: string
  badgeClass: string
} {
  switch (status) {
    case 'ACTIVE':
      return {
        label: 'Active',
        badgeClass: 'border-olive/40 bg-olive-bg text-olive-fg',
      }
    case 'EXPIRED':
      return {
        label: 'Expired',
        badgeClass: 'border-outline bg-cream-low text-ink-muted',
      }
    case 'REVOKED':
      return {
        label: 'Revoked',
        badgeClass: 'border-terracotta/40 bg-terracotta-bg text-terracotta-fg',
      }
  }
}

export function formatReviewDateTime(isoTimestamp: string): string {
  const date = new Date(isoTimestamp)
  if (Number.isNaN(date.getTime())) {
    return isoTimestamp
  }
  return new Intl.DateTimeFormat('en-US', {
    month: 'short',
    day: 'numeric',
    year: 'numeric',
    hour: 'numeric',
    minute: '2-digit',
  }).format(date)
}

export interface ReviewerFormInput {
  decision: ReviewDecision
  reviewerName: string
  reviewerEmail: string
  feedback: string
}

export type ReviewerValidationResult =
  | {
      valid: true
      normalized: {
        reviewer_name: string
        reviewer_email: string | null
        feedback: string | null
      }
    }
  | { valid: false; error: string }

export function validateReviewerSubmission(
  input: ReviewerFormInput,
): ReviewerValidationResult {
  const trimmedName = input.reviewerName.trim()
  if (!trimmedName) {
    return { valid: false, error: 'Please enter your name before submitting a review.' }
  }
  if (trimmedName.length > 120) {
    return { valid: false, error: 'Reviewer name must be 120 characters or fewer.' }
  }

  const trimmedEmail = input.reviewerEmail.trim()
  let normalizedEmail: string | null = null
  if (trimmedEmail) {
    if (trimmedEmail.length > 320 || !EMAIL_REGEX.test(trimmedEmail)) {
      return { valid: false, error: 'Please enter a valid email address or leave it blank.' }
    }
    normalizedEmail = trimmedEmail
  }

  const trimmedFeedback = input.feedback.trim()
  if (trimmedFeedback.length > 5000) {
    return { valid: false, error: 'Feedback must be 5,000 characters or fewer.' }
  }
  if (input.decision === 'CHANGES_REQUESTED' && !trimmedFeedback) {
    return {
      valid: false,
      error: 'Please describe the requested changes before submitting.',
    }
  }

  return {
    valid: true,
    normalized: {
      reviewer_name: trimmedName,
      reviewer_email: normalizedEmail,
      feedback: trimmedFeedback ? trimmedFeedback : null,
    },
  }
}

export function formatClientClarificationStatusMeta(
  status: ClientClarificationStatus,
): {
  label: string
  badgeClass: string
} {
  switch (status) {
    case 'RESOLVED':
      return {
        label: 'Resolved',
        badgeClass: 'border-olive/40 bg-olive-bg text-olive-fg',
      }
    case 'ANSWERED':
      return {
        label: 'Answered',
        badgeClass: 'border-champagne/60 bg-champagne/15 text-ink',
      }
    case 'OPEN':
    default:
      return {
        label: 'Open',
        badgeClass: 'border-terracotta/40 bg-terracotta-bg text-terracotta-fg',
      }
  }
}

export type CommentValidationResult =
  | { valid: true; normalized: { author_name: string; body: string } }
  | { valid: false; error: string }

export function validateCommentSubmission(input: {
  authorName: string
  body: string
  requireAuthorName?: boolean
}): CommentValidationResult {
  const trimmedAuthor = input.authorName.trim()
  if (input.requireAuthorName !== false && !trimmedAuthor) {
    return { valid: false, error: 'Please enter your name before posting a comment.' }
  }
  if (trimmedAuthor.length > 120) {
    return { valid: false, error: 'Name must be 120 characters or fewer.' }
  }

  const trimmedBody = input.body.trim()
  if (!trimmedBody) {
    return { valid: false, error: 'Please enter a comment message before posting.' }
  }
  if (trimmedBody.length > 4000) {
    return { valid: false, error: 'Comment message must be 4,000 characters or fewer.' }
  }

  return {
    valid: true,
    normalized: {
      author_name: trimmedAuthor || 'Project Owner',
      body: trimmedBody,
    },
  }
}

export type ClarificationRequestValidationResult =
  | {
      valid: true
      normalized: {
        requester_name: string
        question: string
        context_note: string | null
      }
    }
  | { valid: false; error: string }

export function validateClarificationRequestSubmission(input: {
  requesterName: string
  question: string
  contextNote: string
}): ClarificationRequestValidationResult {
  const trimmedName = input.requesterName.trim()
  if (!trimmedName) {
    return { valid: false, error: 'Please enter your name before requesting clarification.' }
  }
  if (trimmedName.length > 120) {
    return { valid: false, error: 'Name must be 120 characters or fewer.' }
  }

  const trimmedQuestion = input.question.trim()
  if (!trimmedQuestion) {
    return { valid: false, error: 'Please enter your clarification question.' }
  }
  if (trimmedQuestion.length > 2000) {
    return { valid: false, error: 'Clarification question must be 2,000 characters or fewer.' }
  }

  const trimmedContext = input.contextNote.trim()
  if (trimmedContext.length > 2000) {
    return { valid: false, error: 'Context note must be 2,000 characters or fewer.' }
  }

  return {
    valid: true,
    normalized: {
      requester_name: trimmedName,
      question: trimmedQuestion,
      context_note: trimmedContext || null,
    },
  }
}

export function validateShareClarificationAnswer(answerText: string): string | null {
  const trimmed = answerText.trim()
  if (!trimmed) {
    return 'Please enter an answer before saving.'
  }
  if (trimmed.length > 2000) {
    return 'Answer must be 2,000 characters or fewer.'
  }
  return null
}

export function formatClientReviewError(
  err: unknown,
  scope: 'owner' | 'public',
  fallback = 'Something went wrong while contacting BriefReady.',
): string {
  if (err instanceof BriefReadyApiError) {
    if (err.code === 'NETWORK_ERROR' || err.status === 0) {
      return 'Unable to connect to the server. Please check your internet connection and try again.'
    }
    if (err.status === 429 || err.code === 'RATE_LIMIT_EXCEEDED') {
      return 'Too many review requests were sent too quickly. Please wait a moment and try again.'
    }
    if (err.status === 401) {
      return scope === 'public'
        ? 'Your invitation token is missing or invalid. Please reopen the original link shared with you.'
        : 'Please sign in or ensure your workspace session is active to manage share links.'
    }
    if (err.status === 403) {
      return scope === 'public'
        ? err.message || 'Clarification replies and requests are disabled for this invitation link.'
        : err.message || 'You do not have permission to perform this action.'
    }
    if (err.status === 404) {
      return scope === 'public'
        ? err.message || 'This review link is invalid, has expired, or has been revoked.'
        : err.message || 'The requested project or share link could not be found.'
    }
    if (err.status === 409) {
      return err.message || 'A generated project brief is required before creating a share link.'
    }
    if (err.status === 422) {
      return err.message || 'Please check the submitted fields and try again.'
    }
    return err.message || fallback
  }

  if (err instanceof Error && err.message) {
    return err.message
  }
  return fallback
}

export interface OwnerReviewResolvedLoad {
  shareLinks: ShareLinkSummary[]
  reviews: OwnerBriefReviewItem[]
  totalReviews: number
  hasMoreReviews: boolean
  approvalStatus: ApprovalStatus
  comments: OwnerCommentItem[]
  unreadClientCommentCount: number
  clarificationRequests: OwnerClarificationRequestItem[]
  partialErrorMessage: string | null
}

/**
 * Resolves settled owner review fetches so share links and approvals still render
 * cleanly even if optional collaboration endpoints return an error (e.g. 503).
 */
export function resolveOwnerReviewLoadResults(
  linksResult: PromiseSettledResult<ShareLinkListResponse>,
  reviewsResult: PromiseSettledResult<OwnerReviewListResponse>,
  commentsResult: PromiseSettledResult<OwnerCommentListResponse>,
  clarificationReqResult: PromiseSettledResult<OwnerClarificationRequestListResponse>,
): OwnerReviewResolvedLoad {
  if (linksResult.status === 'rejected') {
    throw linksResult.reason
  }
  if (reviewsResult.status === 'rejected') {
    throw reviewsResult.reason
  }

  const linksResp = linksResult.value
  const reviewsResp = reviewsResult.value
  const commentsResp =
    commentsResult.status === 'fulfilled'
      ? commentsResult.value
      : { items: [], total: 0, unread_client_count: 0 }
  const clarificationReqResp =
    clarificationReqResult.status === 'fulfilled'
      ? clarificationReqResult.value
      : { items: [], total: 0, open_count: 0, answered_count: 0, resolved_count: 0 }

  const partialFailure =
    commentsResult.status === 'rejected'
      ? commentsResult.reason
      : clarificationReqResult.status === 'rejected'
        ? clarificationReqResult.reason
        : null

  return {
    shareLinks: linksResp.items,
    reviews: reviewsResp.items,
    totalReviews: reviewsResp.total,
    hasMoreReviews: reviewsResp.has_more,
    approvalStatus: reviewsResp.approval_status,
    comments: commentsResp.items,
    unreadClientCommentCount: commentsResp.unread_client_count,
    clarificationRequests: clarificationReqResp.items,
    partialErrorMessage:
      partialFailure !== null
        ? formatClientReviewError(
            partialFailure,
            'owner',
            'Client comments and clarification requests are temporarily unavailable.',
          )
        : null,
  }
}
