import type {
  SharedBrief,
  SharedClarificationAnswerRequest,
  SharedClarificationItem,
  SharedClarificationListResponse,
  SharedReviewApprovalRequest,
  SharedReviewChangesRequest,
  SharedReviewSubmissionResponse,
  SharedReviewWorkspace,
} from '../types/briefready.ts'
import { BriefReadyApiError, createApiClient } from './apiClient.ts'

export interface PublicClientReviewApiConfig {
  baseUrl: string
  fetchImpl?: typeof fetch
}

function normalizeShareToken(rawToken: string): string {
  const trimmed = rawToken.trim()
  if (!trimmed || trimmed.length > 512) {
    throw new BriefReadyApiError({
      status: 401,
      code: 'UNAUTHORIZED',
      message: 'Share token is missing or invalid. Please reopen your original invitation link.',
    })
  }
  return trimmed
}

/**
 * Isolated public client-review API client.
 * Never reads Supabase access tokens or anonymous claim tokens; sends X-Share-Token strictly by header.
 */
export function createPublicClientReviewApi(config: PublicClientReviewApiConfig) {
  const publicClient = createApiClient({
    baseUrl: config.baseUrl,
    fetchImpl: config.fetchImpl,
  })

  function shareHeaders(rawToken: string): Record<string, string> {
    return {
      'X-Share-Token': normalizeShareToken(rawToken),
    }
  }

  return {
    async getSharedWorkspace(
      shareToken: string,
      signal?: AbortSignal,
    ): Promise<SharedReviewWorkspace> {
      return await publicClient.request<SharedReviewWorkspace>('/api/v1/shared-review', {
        method: 'GET',
        headers: shareHeaders(shareToken),
        includeAuth: false,
        includeClaimToken: false,
        signal,
      })
    },

    async getSharedBrief(shareToken: string, signal?: AbortSignal): Promise<SharedBrief> {
      return await publicClient.request<SharedBrief>('/api/v1/shared-review/brief', {
        method: 'GET',
        headers: shareHeaders(shareToken),
        includeAuth: false,
        includeClaimToken: false,
        signal,
      })
    },

    async listSharedClarifications(
      shareToken: string,
      signal?: AbortSignal,
    ): Promise<SharedClarificationListResponse> {
      return await publicClient.request<SharedClarificationListResponse>(
        '/api/v1/shared-review/clarifications',
        {
          method: 'GET',
          headers: shareHeaders(shareToken),
          includeAuth: false,
          includeClaimToken: false,
          signal,
        },
      )
    },

    async answerSharedClarification(
      shareToken: string,
      clarificationId: string,
      payload: SharedClarificationAnswerRequest,
      signal?: AbortSignal,
    ): Promise<SharedClarificationItem> {
      return await publicClient.request<SharedClarificationItem>(
        `/api/v1/shared-review/clarifications/${clarificationId}`,
        {
          method: 'PATCH',
          body: payload,
          headers: shareHeaders(shareToken),
          includeAuth: false,
          includeClaimToken: false,
          signal,
        },
      )
    },

    async approveSharedBrief(
      shareToken: string,
      payload: SharedReviewApprovalRequest,
      signal?: AbortSignal,
    ): Promise<SharedReviewSubmissionResponse> {
      return await publicClient.request<SharedReviewSubmissionResponse>(
        '/api/v1/shared-review/approve',
        {
          method: 'POST',
          body: payload,
          headers: shareHeaders(shareToken),
          includeAuth: false,
          includeClaimToken: false,
          signal,
        },
      )
    },

    async requestChangesOnSharedBrief(
      shareToken: string,
      payload: SharedReviewChangesRequest,
      signal?: AbortSignal,
    ): Promise<SharedReviewSubmissionResponse> {
      return await publicClient.request<SharedReviewSubmissionResponse>(
        '/api/v1/shared-review/request-changes',
        {
          method: 'POST',
          body: payload,
          headers: shareHeaders(shareToken),
          includeAuth: false,
          includeClaimToken: false,
          signal,
        },
      )
    },
  }
}

export type PublicClientReviewApi = ReturnType<typeof createPublicClientReviewApi>
