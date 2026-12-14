import { useCallback, useEffect, useState } from 'react'
import { useBriefReadyApi } from '@/hooks/useBriefReadyApi'
import {
  buildShareInviteUrl,
  formatClientReviewError,
  resolveOwnerReviewLoadResults,
} from '@/lib/client-review-helpers'
import type {
  ApprovalStatus,
  OwnerBriefReviewItem,
  OwnerClarificationRequestItem,
  OwnerClarificationRequestUpdateRequest,
  OwnerCommentCreateRequest,
  OwnerCommentItem,
  ShareLinkCreateRequest,
  ShareLinkSummary,
} from '@/types'

const REVIEWS_PAGE_SIZE = 20

export interface EphemeralShareInvite {
  shareLink: ShareLinkSummary
  shareUrl: string
}

interface UseProjectClientReviewOptions {
  projectId: string | null
  hasBrief: boolean
  isActive?: boolean
  initialApprovalStatus: ApprovalStatus
  onApprovalStatusChange?: (status: ApprovalStatus) => void
}

interface ScopedReviewData {
  projectId: string
  shareLinks: ShareLinkSummary[]
  reviews: OwnerBriefReviewItem[]
  totalReviews: number
  hasMoreReviews: boolean
  approvalStatus: ApprovalStatus
  comments: OwnerCommentItem[]
  unreadClientCommentCount: number
  clarificationRequests: OwnerClarificationRequestItem[]
}

export function useProjectClientReview({
  projectId,
  hasBrief,
  isActive = true,
  initialApprovalStatus,
  onApprovalStatusChange,
}: UseProjectClientReviewOptions) {
  const api = useBriefReadyApi()

  const [scopedData, setScopedData] = useState<ScopedReviewData | null>(null)
  const [isLoading, setIsLoading] = useState(false)
  const [isCreating, setIsCreating] = useState(false)
  const [isPostingComment, setIsPostingComment] = useState(false)
  const [isLoadingMoreReviews, setIsLoadingMoreReviews] = useState(false)
  const [mutatingLinkIds, setMutatingLinkIds] = useState<Set<string>>(() => new Set())
  const [mutatingClarificationRequestIds, setMutatingClarificationRequestIds] = useState<
    Set<string>
  >(() => new Set())

  const [loadErrorState, setLoadErrorState] = useState<{
    projectId: string
    message: string
  } | null>(null)
  const [actionErrorState, setActionErrorState] = useState<{
    projectId: string
    message: string
  } | null>(null)
  const [actionNoticeState, setActionNoticeState] = useState<{
    projectId: string
    message: string
  } | null>(null)
  const [newlyCreatedInviteState, setNewlyCreatedInviteState] =
    useState<EphemeralShareInvite | null>(null)

  const isCurrentScope = projectId !== null && scopedData?.projectId === projectId
  const shareLinks = isCurrentScope ? scopedData.shareLinks : []
  const reviews = isCurrentScope ? scopedData.reviews : []
  const totalReviews = isCurrentScope ? scopedData.totalReviews : 0
  const hasMoreReviews = isCurrentScope ? scopedData.hasMoreReviews : false
  const approvalStatus = isCurrentScope ? scopedData.approvalStatus : initialApprovalStatus
  const comments = isCurrentScope ? scopedData.comments : []
  const unreadClientCommentCount = isCurrentScope ? scopedData.unreadClientCommentCount : 0
  const clarificationRequests = isCurrentScope ? scopedData.clarificationRequests : []
  const loadError =
    projectId && loadErrorState?.projectId === projectId ? loadErrorState.message : null
  const actionError =
    projectId && actionErrorState?.projectId === projectId ? actionErrorState.message : null
  const actionNotice =
    projectId && actionNoticeState?.projectId === projectId ? actionNoticeState.message : null
  const newlyCreatedInvite =
    projectId && newlyCreatedInviteState?.shareLink.project_id === projectId
      ? newlyCreatedInviteState
      : null

  const loadLinksAndReviews = useCallback(
    async (targetProjectId: string, signal?: AbortSignal) => {
      setIsLoading(true)
      setLoadErrorState((prev) => (prev?.projectId === targetProjectId ? null : prev))
      try {
        const [linksResult, reviewsResult, commentsResult, clarificationReqResult] =
          await Promise.allSettled([
            api.listShareLinks(targetProjectId, signal),
            api.listProjectReviews(
              targetProjectId,
              { limit: REVIEWS_PAGE_SIZE, offset: 0 },
              signal,
            ),
            api.listProjectComments(targetProjectId, undefined, signal),
            api.listProjectClarificationRequests(targetProjectId, undefined, signal),
          ])

        const settledResults = [linksResult, reviewsResult, commentsResult, clarificationReqResult]
        const wasAborted =
          signal?.aborted ||
          settledResults.some(
            (res) =>
              res.status === 'rejected' &&
              res.reason instanceof DOMException &&
              res.reason.name === 'AbortError',
          )
        if (wasAborted) {
          return
        }

        const resolved = resolveOwnerReviewLoadResults(
          linksResult,
          reviewsResult,
          commentsResult,
          clarificationReqResult,
        )

        setScopedData({
          projectId: targetProjectId,
          shareLinks: resolved.shareLinks,
          reviews: resolved.reviews,
          totalReviews: resolved.totalReviews,
          hasMoreReviews: resolved.hasMoreReviews,
          approvalStatus: resolved.approvalStatus,
          comments: resolved.comments,
          unreadClientCommentCount: resolved.unreadClientCommentCount,
          clarificationRequests: resolved.clarificationRequests,
        })
        onApprovalStatusChange?.(resolved.approvalStatus)

        if (resolved.partialErrorMessage !== null) {
          setLoadErrorState({
            projectId: targetProjectId,
            message: resolved.partialErrorMessage,
          })
        }
      } catch (err) {
        if (err instanceof DOMException && err.name === 'AbortError') {
          return
        }
        setLoadErrorState({
          projectId: targetProjectId,
          message: formatClientReviewError(
            err,
            'owner',
            'Unable to load client share links and reviews.',
          ),
        })
      } finally {
        setIsLoading(false)
      }
    },
    [api, onApprovalStatusChange],
  )

  useEffect(() => {
    if (!projectId || !hasBrief || !isActive) {
      return
    }
    if (scopedData?.projectId === projectId) {
      return
    }
    const controller = new AbortController()
    void loadLinksAndReviews(projectId, controller.signal)
    return () => controller.abort()
  }, [projectId, hasBrief, isActive, scopedData?.projectId, loadLinksAndReviews])

  const refresh = useCallback(async () => {
    if (!projectId || !hasBrief) {
      return
    }
    setActionErrorState(null)
    await loadLinksAndReviews(projectId)
  }, [projectId, hasBrief, loadLinksAndReviews])

  const createShareLink = useCallback(
    async (payload: ShareLinkCreateRequest): Promise<boolean> => {
      if (!projectId) {
        return false
      }
      setIsCreating(true)
      setActionErrorState(null)
      setActionNoticeState(null)
      try {
        const created = await api.createShareLink(projectId, payload)
        setScopedData((prev) => {
          const base: ScopedReviewData =
            prev && prev.projectId === projectId
              ? prev
              : {
                  projectId,
                  shareLinks: [],
                  reviews: [],
                  totalReviews: 0,
                  hasMoreReviews: false,
                  approvalStatus: created.approval_status,
                  comments: [],
                  unreadClientCommentCount: 0,
                  clarificationRequests: [],
                }
          return {
            ...base,
            approvalStatus: created.approval_status,
            shareLinks: [
              created.share_link,
              ...base.shareLinks.filter((item) => item.id !== created.share_link.id),
            ],
          }
        })
        onApprovalStatusChange?.(created.approval_status)

        const origin =
          typeof window !== 'undefined' ? window.location.origin : 'https://briefready.app'
        setNewlyCreatedInviteState({
          shareLink: created.share_link,
          shareUrl: buildShareInviteUrl(origin, created.share_token),
        })
        setActionNoticeState({
          projectId,
          message:
            'Client review link created. Copy and share it now — raw tokens are never shown again.',
        })
        return true
      } catch (err) {
        setActionErrorState({
          projectId,
          message: formatClientReviewError(err, 'owner', 'Unable to create client share link.'),
        })
        return false
      } finally {
        setIsCreating(false)
      }
    },
    [api, onApprovalStatusChange, projectId],
  )

  const refreshShareLinkStatus = useCallback(
    async (shareLinkId: string) => {
      if (!projectId) {
        return
      }
      setActionErrorState(null)
      setMutatingLinkIds((prev) => new Set(prev).add(shareLinkId))
      try {
        const updated = await api.getShareLink(projectId, shareLinkId)
        setScopedData((prev) =>
          prev && prev.projectId === projectId
            ? {
                ...prev,
                shareLinks: prev.shareLinks.map((item) =>
                  item.id === updated.id ? updated : item,
                ),
              }
            : prev,
        )
      } catch (err) {
        setActionErrorState({
          projectId,
          message: formatClientReviewError(err, 'owner', 'Unable to refresh share link status.'),
        })
      } finally {
        setMutatingLinkIds((prev) => {
          const next = new Set(prev)
          next.delete(shareLinkId)
          return next
        })
      }
    },
    [api, projectId],
  )

  const revokeShareLink = useCallback(
    async (shareLinkId: string): Promise<boolean> => {
      if (!projectId) {
        return false
      }
      setActionErrorState(null)
      setActionNoticeState(null)
      setMutatingLinkIds((prev) => new Set(prev).add(shareLinkId))
      try {
        const revoked = await api.revokeShareLink(projectId, shareLinkId)
        setScopedData((prev) =>
          prev && prev.projectId === projectId
            ? {
                ...prev,
                shareLinks: prev.shareLinks.map((item) =>
                  item.id === revoked.id ? revoked : item,
                ),
              }
            : prev,
        )
        setNewlyCreatedInviteState((prev) =>
          prev && prev.shareLink.id === shareLinkId ? null : prev,
        )
        setActionNoticeState({
          projectId,
          message: 'Share link revoked. Past client feedback remains preserved.',
        })
        return true
      } catch (err) {
        setActionErrorState({
          projectId,
          message: formatClientReviewError(err, 'owner', 'Unable to revoke share link.'),
        })
        return false
      } finally {
        setMutatingLinkIds((prev) => {
          const next = new Set(prev)
          next.delete(shareLinkId)
          return next
        })
      }
    },
    [api, projectId],
  )

  const loadMoreReviews = useCallback(async () => {
    if (!projectId || isLoadingMoreReviews || !hasMoreReviews) {
      return
    }
    setIsLoadingMoreReviews(true)
    setActionErrorState(null)
    try {
      const nextPage = await api.listProjectReviews(projectId, {
        limit: REVIEWS_PAGE_SIZE,
        offset: reviews.length,
      })
      setScopedData((prev) => {
        if (!prev || prev.projectId !== projectId) {
          return prev
        }
        const existingIds = new Set(prev.reviews.map((item) => item.id))
        const appended = nextPage.items.filter((item) => !existingIds.has(item.id))
        return {
          ...prev,
          reviews: [...prev.reviews, ...appended],
          totalReviews: nextPage.total,
          hasMoreReviews: nextPage.has_more,
          approvalStatus: nextPage.approval_status,
        }
      })
      onApprovalStatusChange?.(nextPage.approval_status)
    } catch (err) {
      setActionErrorState({
        projectId,
        message: formatClientReviewError(err, 'owner', 'Unable to load additional reviews.'),
      })
    } finally {
      setIsLoadingMoreReviews(false)
    }
  }, [api, hasMoreReviews, isLoadingMoreReviews, onApprovalStatusChange, projectId, reviews.length])

  const createOwnerComment = useCallback(
    async (payload: OwnerCommentCreateRequest): Promise<boolean> => {
      if (!projectId) {
        return false
      }
      setIsPostingComment(true)
      setActionErrorState(null)
      setActionNoticeState(null)
      try {
        const created = await api.createProjectComment(projectId, payload)
        setScopedData((prev) => {
          if (!prev || prev.projectId !== projectId) {
            return prev
          }
          return {
            ...prev,
            comments: [...prev.comments, created],
          }
        })
        setActionNoticeState({
          projectId,
          message: 'Reply posted to client conversation.',
        })
        return true
      } catch (err) {
        setActionErrorState({
          projectId,
          message: formatClientReviewError(err, 'owner', 'Unable to post comment reply.'),
        })
        return false
      } finally {
        setIsPostingComment(false)
      }
    },
    [api, projectId],
  )

  const markCommentsRead = useCallback(
    async (shareLinkId?: string): Promise<void> => {
      if (!projectId) {
        return
      }
      setActionErrorState(null)
      try {
        const res = await api.markProjectCommentsRead(projectId, {
          share_link_id: shareLinkId ?? null,
        })
        const nowIso = new Date().toISOString()
        setScopedData((prev) => {
          if (!prev || prev.projectId !== projectId) {
            return prev
          }
          return {
            ...prev,
            unreadClientCommentCount: res.unread_client_count,
            comments: prev.comments.map((item) => {
              if (item.author_role !== 'CLIENT' || item.owner_read_at !== null) {
                return item
              }
              if (shareLinkId && item.share_link_id !== shareLinkId) {
                return item
              }
              return { ...item, owner_read_at: nowIso }
            }),
          }
        })
      } catch (err) {
        setActionErrorState({
          projectId,
          message: formatClientReviewError(err, 'owner', 'Unable to mark comments as read.'),
        })
      }
    },
    [api, projectId],
  )

  const updateClarificationRequest = useCallback(
    async (
      requestId: string,
      payload: OwnerClarificationRequestUpdateRequest,
    ): Promise<boolean> => {
      if (!projectId) {
        return false
      }
      setActionErrorState(null)
      setActionNoticeState(null)
      setMutatingClarificationRequestIds((prev) => new Set(prev).add(requestId))
      try {
        const updated = await api.updateProjectClarificationRequest(
          projectId,
          requestId,
          payload,
        )
        setScopedData((prev) =>
          prev && prev.projectId === projectId
            ? {
                ...prev,
                clarificationRequests: prev.clarificationRequests.map((item) =>
                  item.id === updated.id ? updated : item,
                ),
              }
            : prev,
        )
        setActionNoticeState({
          projectId,
          message:
            updated.status === 'RESOLVED'
              ? 'Client clarification request marked resolved.'
              : updated.status === 'ANSWERED'
                ? 'Response saved and visible on the client review link.'
                : 'Clarification request reopened.',
        })
        return true
      } catch (err) {
        setActionErrorState({
          projectId,
          message: formatClientReviewError(
            err,
            'owner',
            'Unable to update client clarification request.',
          ),
        })
        return false
      } finally {
        setMutatingClarificationRequestIds((prev) => {
          const next = new Set(prev)
          next.delete(requestId)
          return next
        })
      }
    },
    [api, projectId],
  )

  const dismissNewlyCreatedInvite = useCallback(() => {
    setNewlyCreatedInviteState(null)
  }, [])

  const clearFeedback = useCallback(() => {
    setActionErrorState(null)
    setActionNoticeState(null)
  }, [])

  return {
    shareLinks,
    reviews,
    totalReviews,
    hasMoreReviews,
    approvalStatus,
    comments,
    unreadClientCommentCount,
    clarificationRequests,
    isLoading,
    isCreating,
    isPostingComment,
    isLoadingMoreReviews,
    mutatingLinkIds,
    mutatingClarificationRequestIds,
    loadError,
    actionError,
    actionNotice,
    newlyCreatedInvite,
    refresh,
    createShareLink,
    refreshShareLinkStatus,
    revokeShareLink,
    loadMoreReviews,
    createOwnerComment,
    markCommentsRead,
    updateClarificationRequest,
    dismissNewlyCreatedInvite,
    clearFeedback,
  }
}
