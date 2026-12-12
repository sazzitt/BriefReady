import { useCallback, useEffect, useState } from 'react'
import { useBriefReadyApi } from '@/hooks/useBriefReadyApi'
import {
  buildShareInviteUrl,
  formatClientReviewError,
} from '@/lib/client-review-helpers'
import type {
  ApprovalStatus,
  OwnerBriefReviewItem,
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
}

export function useProjectClientReview({
  projectId,
  hasBrief,
  initialApprovalStatus,
  onApprovalStatusChange,
}: UseProjectClientReviewOptions) {
  const api = useBriefReadyApi()

  const [scopedData, setScopedData] = useState<ScopedReviewData | null>(null)
  const [isLoading, setIsLoading] = useState(false)
  const [isCreating, setIsCreating] = useState(false)
  const [isLoadingMoreReviews, setIsLoadingMoreReviews] = useState(false)
  const [mutatingLinkIds, setMutatingLinkIds] = useState<Set<string>>(() => new Set())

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
        const [linksResp, reviewsResp] = await Promise.all([
          api.listShareLinks(targetProjectId, signal),
          api.listProjectReviews(
            targetProjectId,
            { limit: REVIEWS_PAGE_SIZE, offset: 0 },
            signal,
          ),
        ])
        setScopedData({
          projectId: targetProjectId,
          shareLinks: linksResp.items,
          reviews: reviewsResp.items,
          totalReviews: reviewsResp.total,
          hasMoreReviews: reviewsResp.has_more,
          approvalStatus: reviewsResp.approval_status,
        })
        onApprovalStatusChange?.(reviewsResp.approval_status)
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
    if (!projectId || !hasBrief) {
      return
    }
    const controller = new AbortController()
    void loadLinksAndReviews(projectId, controller.signal)
    return () => controller.abort()
  }, [projectId, hasBrief, loadLinksAndReviews])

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
    isLoading,
    isCreating,
    isLoadingMoreReviews,
    mutatingLinkIds,
    loadError,
    actionError,
    actionNotice,
    newlyCreatedInvite,
    refresh,
    createShareLink,
    refreshShareLinkStatus,
    revokeShareLink,
    loadMoreReviews,
    dismissNewlyCreatedInvite,
    clearFeedback,
  }
}
