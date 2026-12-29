import type {
  AnalysisResponse,
  BriefReadyPipelineResponse,
  BriefRestoreRequest,
  BriefUpdateRequest,
  BriefVersionComparison,
  BriefVersionDetail,
  BriefVersionListResponse,
  ClarificationAnswerRequest,
  ClientClarificationStatus,
  ClientRequest,
  DeliverableToggleRequest,
  DocumentContentResponse,
  DocumentListResponse,
  DocumentSummary,
  GenerationJobStatusResponse,
  HealthResponse,
  JudgeDemoLoginResponse,
  JudgeSampleProjectResponse,
  OwnerClarificationRequestItem,
  OwnerClarificationRequestListResponse,
  OwnerClarificationRequestUpdateRequest,
  OwnerCommentCreateRequest,
  OwnerCommentItem,
  OwnerCommentListResponse,
  OwnerCommentMarkReadRequest,
  OwnerCommentMarkReadResponse,
  OwnerReviewListResponse,
  PersistedBrief,
  PersistedClarificationItem,
  PersistedDeliverableItem,
  ProjectClaimResponse,
  ProjectCreateRequest,
  ProjectCreateResponse,
  ProjectGenerateResponse,
  ProjectListResponse,
  ProjectStatus,
  ProjectSummary,
  ProjectUpdateRequest,
  ProjectWorkspace,
  ShareLinkCreateRequest,
  ShareLinkCreateResponse,
  ShareLinkListResponse,
  ShareLinkSummary,
} from '../types/briefready.ts'
import type { ApiClient } from './apiClient.ts'

export interface ListProjectsParams {
  status?: ProjectStatus
  limit?: number
  offset?: number
}

export interface ListBriefVersionsParams {
  limit?: number
  offset?: number
}

const TRANSIENT_RETRY_CODES = new Set([
  'NETWORK_ERROR',
  'REQUEST_TIMEOUT',
  'SERVICE_UNAVAILABLE',
])

function isRecoverableColdStartError(err: unknown): boolean {
  if (!(err instanceof Error)) {
    return false
  }
  if (err.name === 'AbortError') {
    return false
  }
  const maybeApi = err as { status?: unknown; code?: unknown }
  const status = typeof maybeApi.status === 'number' ? maybeApi.status : null
  const code = typeof maybeApi.code === 'string' ? maybeApi.code : null
  if (status === 401 || status === 403 || status === 404 || status === 422 || status === 429) {
    return false
  }
  if (status === 503 && /not configured/i.test(err.message)) {
    return false
  }
  return (
    status === 0 ||
    status === 408 ||
    status === 502 ||
    status === 503 ||
    (code !== null && TRANSIENT_RETRY_CODES.has(code))
  )
}

function waitAbortableMs(ms: number, signal?: AbortSignal): Promise<void> {
  if (ms <= 0) {
    return signal?.aborted
      ? Promise.reject(new DOMException('Request aborted', 'AbortError'))
      : Promise.resolve()
  }
  return new Promise((resolve, reject) => {
    if (signal?.aborted) {
      reject(new DOMException('Request aborted', 'AbortError'))
      return
    }
    const onAbort = () => {
      clearTimeout(timer)
      reject(new DOMException('Request aborted', 'AbortError'))
    }
    const timer = setTimeout(() => {
      signal?.removeEventListener('abort', onAbort)
      resolve()
    }, ms)
    signal?.addEventListener('abort', onAbort, { once: true })
  })
}

async function withTransientRetry<T>(
  operation: () => Promise<T>,
  options?: { maxRetries?: number; retryDelayMs?: number; signal?: AbortSignal },
): Promise<T> {
  const maxRetries = options?.maxRetries ?? 1
  const retryDelayMs = options?.retryDelayMs ?? 1000
  let attempt = 0
  while (true) {
    try {
      return await operation()
    } catch (err) {
      if (attempt >= maxRetries || options?.signal?.aborted || !isRecoverableColdStartError(err)) {
        throw err
      }
      attempt += 1
      await waitAbortableMs(retryDelayMs, options?.signal)
    }
  }
}

export function createBriefReadyApi(client: ApiClient) {
  return {
    getHealth(signal?: AbortSignal): Promise<HealthResponse> {
      return withTransientRetry(
        () =>
          client.request<HealthResponse>('/health', {
            method: 'GET',
            includeAuth: false,
            includeClaimToken: false,
            timeoutMs: 65_000,
            signal,
          }),
        { maxRetries: 1, retryDelayMs: 2000, signal },
      )
    },

    analyzeRequest(payload: ClientRequest, signal?: AbortSignal): Promise<AnalysisResponse> {
      return client.request<AnalysisResponse>('/api/v1/analyze', {
        method: 'POST',
        body: payload,
        includeAuth: false,
        includeClaimToken: false,
        timeoutMs: 120_000,
        signal,
      })
    },

    generateStatelessPipeline(
      payload: ClientRequest,
      signal?: AbortSignal,
    ): Promise<BriefReadyPipelineResponse> {
      return client.request<BriefReadyPipelineResponse>('/api/v1/generate', {
        method: 'POST',
        body: payload,
        includeAuth: false,
        includeClaimToken: false,
        timeoutMs: 120_000,
        signal,
      })
    },

    listProjects(
      params: ListProjectsParams = {},
      signal?: AbortSignal,
    ): Promise<ProjectListResponse> {
      const search = new URLSearchParams()
      if (params.status) {
        search.set('status', params.status)
      }
      if (typeof params.limit === 'number') {
        search.set('limit', String(params.limit))
      }
      if (typeof params.offset === 'number') {
        search.set('offset', String(params.offset))
      }
      const suffix = search.toString() ? `?${search.toString()}` : ''
      return withTransientRetry(
        () =>
          client.request<ProjectListResponse>(`/api/v1/projects${suffix}`, {
            method: 'GET',
            timeoutMs: 60_000,
            signal,
          }),
        { signal },
      )
    },

    createProject(
      payload: ProjectCreateRequest,
      signal?: AbortSignal,
    ): Promise<ProjectCreateResponse> {
      return client.request<ProjectCreateResponse>('/api/v1/projects', {
        method: 'POST',
        body: payload,
        signal,
      })
    },

    createAndGenerateProject(
      payload: ClientRequest,
      signal?: AbortSignal,
    ): Promise<ProjectGenerateResponse> {
      return client.request<ProjectGenerateResponse>('/api/v1/projects/generate', {
        method: 'POST',
        body: payload,
        timeoutMs: 180_000,
        signal,
      })
    },

    getProjectWorkspace(projectId: string, signal?: AbortSignal): Promise<ProjectWorkspace> {
      return withTransientRetry(
        () =>
          client.request<ProjectWorkspace>(`/api/v1/projects/${projectId}`, {
            method: 'GET',
            timeoutMs: 60_000,
            signal,
          }),
        { signal },
      )
    },

    updateProject(
      projectId: string,
      payload: ProjectUpdateRequest,
      signal?: AbortSignal,
    ): Promise<ProjectSummary> {
      return client.request<ProjectSummary>(`/api/v1/projects/${projectId}`, {
        method: 'PATCH',
        body: payload,
        signal,
      })
    },

    deleteProject(projectId: string, signal?: AbortSignal): Promise<void> {
      return client.request<void>(`/api/v1/projects/${projectId}`, {
        method: 'DELETE',
        signal,
      })
    },

    claimProject(
      projectId: string,
      claimTokenOverride?: string,
      signal?: AbortSignal,
    ): Promise<ProjectClaimResponse> {
      return client.request<ProjectClaimResponse>(`/api/v1/projects/${projectId}/claim`, {
        method: 'POST',
        claimTokenOverride,
        signal,
      })
    },

    generateForProject(
      projectId: string,
      payload?: ClientRequest,
      signal?: AbortSignal,
    ): Promise<ProjectWorkspace> {
      return client.request<ProjectWorkspace>(`/api/v1/projects/${projectId}/generate`, {
        method: 'POST',
        body: payload,
        timeoutMs: 180_000,
        signal,
      })
    },

    startGenerationJob(
      projectId: string,
      payload?: ClientRequest,
      signal?: AbortSignal,
    ): Promise<GenerationJobStatusResponse> {
      return client.request<GenerationJobStatusResponse>(
        `/api/v1/projects/${projectId}/generate-jobs`,
        {
          method: 'POST',
          body: payload,
          timeoutMs: 30_000,
          signal,
        },
      )
    },

    getGenerationJobStatus(
      projectId: string,
      jobId: string,
      signal?: AbortSignal,
    ): Promise<GenerationJobStatusResponse> {
      return client.request<GenerationJobStatusResponse>(
        `/api/v1/projects/${projectId}/generate-jobs/${jobId}`,
        {
          method: 'GET',
          timeoutMs: 20_000,
          signal,
        },
      )
    },

    answerClarification(
      projectId: string,
      clarificationId: string,
      payload: ClarificationAnswerRequest,
      signal?: AbortSignal,
    ): Promise<PersistedClarificationItem> {
      return client.request<PersistedClarificationItem>(
        `/api/v1/projects/${projectId}/clarifications/${clarificationId}`,
        {
          method: 'PATCH',
          body: payload,
          signal,
        },
      )
    },

    saveEditedBrief(
      projectId: string,
      payload: BriefUpdateRequest,
      signal?: AbortSignal,
    ): Promise<PersistedBrief> {
      return client.request<PersistedBrief>(`/api/v1/projects/${projectId}/brief`, {
        method: 'PUT',
        body: payload,
        signal,
      })
    },

    regenerateBrief(projectId: string, signal?: AbortSignal): Promise<PersistedBrief> {
      return client.request<PersistedBrief>(`/api/v1/projects/${projectId}/brief/regenerate`, {
        method: 'POST',
        timeoutMs: 180_000,
        signal,
      })
    },

    getCurrentBriefVersion(
      projectId: string,
      signal?: AbortSignal,
    ): Promise<BriefVersionDetail> {
      return client.request<BriefVersionDetail>(`/api/v1/projects/${projectId}/brief/current`, {
        method: 'GET',
        signal,
      })
    },

    listBriefVersions(
      projectId: string,
      params?: ListBriefVersionsParams,
      signal?: AbortSignal,
    ): Promise<BriefVersionListResponse> {
      const searchParams = new URLSearchParams()
      if (params?.limit !== undefined) {
        searchParams.set('limit', String(params.limit))
      }
      if (params?.offset !== undefined) {
        searchParams.set('offset', String(params.offset))
      }
      const query = searchParams.toString()
      const path = `/api/v1/projects/${projectId}/brief/versions${query ? `?${query}` : ''}`
      return client.request<BriefVersionListResponse>(path, {
        method: 'GET',
        signal,
      })
    },

    getBriefVersion(
      projectId: string,
      versionRef: number | string,
      signal?: AbortSignal,
    ): Promise<BriefVersionDetail> {
      const encodedRef = encodeURIComponent(String(versionRef))
      return client.request<BriefVersionDetail>(
        `/api/v1/projects/${projectId}/brief/versions/${encodedRef}`,
        {
          method: 'GET',
          signal,
        },
      )
    },

    compareBriefVersions(
      projectId: string,
      fromVersion: number,
      toVersion: number,
      signal?: AbortSignal,
    ): Promise<BriefVersionComparison> {
      const searchParams = new URLSearchParams({
        from_version: String(fromVersion),
        to_version: String(toVersion),
      })
      return client.request<BriefVersionComparison>(
        `/api/v1/projects/${projectId}/brief/compare?${searchParams.toString()}`,
        {
          method: 'GET',
          signal,
        },
      )
    },

    restoreBriefVersion(
      projectId: string,
      versionRef: number | string,
      payload?: BriefRestoreRequest,
      signal?: AbortSignal,
    ): Promise<BriefVersionDetail> {
      const encodedRef = encodeURIComponent(String(versionRef))
      return client.request<BriefVersionDetail>(
        `/api/v1/projects/${projectId}/brief/versions/${encodedRef}/restore`,
        {
          method: 'POST',
          body: payload ?? {},
          signal,
        },
      )
    },

    toggleDeliverable(
      projectId: string,
      deliverableId: string,
      payload: DeliverableToggleRequest,
      signal?: AbortSignal,
    ): Promise<PersistedDeliverableItem> {
      return client.request<PersistedDeliverableItem>(
        `/api/v1/projects/${projectId}/deliverables/${deliverableId}`,
        {
          method: 'PATCH',
          body: payload,
          signal,
        },
      )
    },

    uploadProjectDocument(
      projectId: string,
      file: File | Blob,
      options?: {
        filename?: string
        onUploadProgress?: (percent: number) => void
        signal?: AbortSignal
        claimTokenOverride?: string | null
      },
    ): Promise<DocumentSummary> {
      const formData = new FormData()
      const resolvedName =
        options?.filename ?? (file instanceof File ? file.name : 'document.pdf')
      formData.append('file', file, resolvedName)
      return client.request<DocumentSummary>(`/api/v1/projects/${projectId}/documents`, {
        method: 'POST',
        body: formData,
        onUploadProgress: options?.onUploadProgress,
        timeoutMs: 120_000,
        signal: options?.signal,
        claimTokenOverride: options?.claimTokenOverride,
      })
    },

    listProjectDocuments(
      projectId: string,
      signal?: AbortSignal,
    ): Promise<DocumentListResponse> {
      return client.request<DocumentListResponse>(`/api/v1/projects/${projectId}/documents`, {
        method: 'GET',
        signal,
      })
    },

    getProjectDocumentStatus(
      projectId: string,
      documentId: string,
      signal?: AbortSignal,
    ): Promise<DocumentSummary> {
      return client.request<DocumentSummary>(
        `/api/v1/projects/${projectId}/documents/${documentId}`,
        {
          method: 'GET',
          signal,
        },
      )
    },

    getProjectDocumentContent(
      projectId: string,
      documentId: string,
      signal?: AbortSignal,
    ): Promise<DocumentContentResponse> {
      return client.request<DocumentContentResponse>(
        `/api/v1/projects/${projectId}/documents/${documentId}/content`,
        {
          method: 'GET',
          signal,
        },
      )
    },

    reprocessProjectDocument(
      projectId: string,
      documentId: string,
      signal?: AbortSignal,
    ): Promise<DocumentSummary> {
      return client.request<DocumentSummary>(
        `/api/v1/projects/${projectId}/documents/${documentId}/reprocess`,
        {
          method: 'POST',
          signal,
        },
      )
    },

    deleteProjectDocument(
      projectId: string,
      documentId: string,
      signal?: AbortSignal,
    ): Promise<void> {
      return client.request<void>(
        `/api/v1/projects/${projectId}/documents/${documentId}`,
        {
          method: 'DELETE',
          signal,
        },
      )
    },

    createShareLink(
      projectId: string,
      payload: ShareLinkCreateRequest,
      signal?: AbortSignal,
    ): Promise<ShareLinkCreateResponse> {
      return client.request<ShareLinkCreateResponse>(
        `/api/v1/projects/${projectId}/share-links`,
        {
          method: 'POST',
          body: payload,
          signal,
        },
      )
    },

    listShareLinks(
      projectId: string,
      signal?: AbortSignal,
    ): Promise<ShareLinkListResponse> {
      return client.request<ShareLinkListResponse>(
        `/api/v1/projects/${projectId}/share-links`,
        {
          method: 'GET',
          signal,
        },
      )
    },

    getShareLink(
      projectId: string,
      shareLinkId: string,
      signal?: AbortSignal,
    ): Promise<ShareLinkSummary> {
      return client.request<ShareLinkSummary>(
        `/api/v1/projects/${projectId}/share-links/${shareLinkId}`,
        {
          method: 'GET',
          signal,
        },
      )
    },

    revokeShareLink(
      projectId: string,
      shareLinkId: string,
      signal?: AbortSignal,
    ): Promise<ShareLinkSummary> {
      return client.request<ShareLinkSummary>(
        `/api/v1/projects/${projectId}/share-links/${shareLinkId}/revoke`,
        {
          method: 'POST',
          signal,
        },
      )
    },

    listProjectReviews(
      projectId: string,
      params: ListBriefVersionsParams = {},
      signal?: AbortSignal,
    ): Promise<OwnerReviewListResponse> {
      const search = new URLSearchParams()
      if (typeof params.limit === 'number') {
        search.set('limit', String(params.limit))
      }
      if (typeof params.offset === 'number') {
        search.set('offset', String(params.offset))
      }
      const suffix = search.toString() ? `?${search.toString()}` : ''
      return client.request<OwnerReviewListResponse>(
        `/api/v1/projects/${projectId}/reviews${suffix}`,
        {
          method: 'GET',
          signal,
        },
      )
    },

    listProjectComments(
      projectId: string,
      shareLinkId?: string,
      signal?: AbortSignal,
    ): Promise<OwnerCommentListResponse> {
      const suffix = shareLinkId ? `?share_link_id=${encodeURIComponent(shareLinkId)}` : ''
      return client.request<OwnerCommentListResponse>(
        `/api/v1/projects/${projectId}/comments${suffix}`,
        {
          method: 'GET',
          signal,
        },
      )
    },

    createProjectComment(
      projectId: string,
      payload: OwnerCommentCreateRequest,
      signal?: AbortSignal,
    ): Promise<OwnerCommentItem> {
      return client.request<OwnerCommentItem>(`/api/v1/projects/${projectId}/comments`, {
        method: 'POST',
        body: payload,
        signal,
      })
    },

    markProjectCommentsRead(
      projectId: string,
      payload: OwnerCommentMarkReadRequest = {},
      signal?: AbortSignal,
    ): Promise<OwnerCommentMarkReadResponse> {
      return client.request<OwnerCommentMarkReadResponse>(
        `/api/v1/projects/${projectId}/comments/mark-read`,
        {
          method: 'POST',
          body: payload,
          signal,
        },
      )
    },

    listProjectClarificationRequests(
      projectId: string,
      status?: ClientClarificationStatus,
      signal?: AbortSignal,
    ): Promise<OwnerClarificationRequestListResponse> {
      const suffix = status ? `?status=${encodeURIComponent(status)}` : ''
      return client.request<OwnerClarificationRequestListResponse>(
        `/api/v1/projects/${projectId}/clarification-requests${suffix}`,
        {
          method: 'GET',
          signal,
        },
      )
    },

    updateProjectClarificationRequest(
      projectId: string,
      requestId: string,
      payload: OwnerClarificationRequestUpdateRequest,
      signal?: AbortSignal,
    ): Promise<OwnerClarificationRequestItem> {
      return client.request<OwnerClarificationRequestItem>(
        `/api/v1/projects/${projectId}/clarification-requests/${requestId}`,
        {
          method: 'PATCH',
          body: payload,
          signal,
        },
      )
    },

    loginAsJudgeDemo(signal?: AbortSignal): Promise<JudgeDemoLoginResponse> {
      return withTransientRetry(
        () =>
          client.request<JudgeDemoLoginResponse>('/api/v1/auth/judge-demo', {
            method: 'POST',
            includeAuth: false,
            includeClaimToken: false,
            timeoutMs: 45_000,
            signal,
          }),
        { maxRetries: 1, retryDelayMs: 1500, signal },
      )
    },

    loadJudgeSampleProject(
      signal?: AbortSignal,
      accessTokenOverride?: string | null,
    ): Promise<JudgeSampleProjectResponse> {
      const normalizedOverride = accessTokenOverride?.trim()
      return withTransientRetry(
        () =>
          client.request<JudgeSampleProjectResponse>('/api/v1/projects/judge-sample', {
            method: 'POST',
            includeAuth: !normalizedOverride,
            headers: normalizedOverride
              ? { Authorization: `Bearer ${normalizedOverride}` }
              : undefined,
            includeClaimToken: false,
            timeoutMs: 60_000,
            signal,
          }),
        { maxRetries: 1, retryDelayMs: 1500, signal },
      )
    },
  }
}

export type BriefReadyApi = ReturnType<typeof createBriefReadyApi>
