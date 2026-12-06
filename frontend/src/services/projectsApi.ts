import type {
  AnalysisResponse,
  BriefReadyPipelineResponse,
  BriefUpdateRequest,
  ClarificationAnswerRequest,
  ClientRequest,
  DeliverableToggleRequest,
  HealthResponse,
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
} from '../types/briefready.ts'
import type { ApiClient } from './apiClient.ts'

export interface ListProjectsParams {
  status?: ProjectStatus
  limit?: number
  offset?: number
}

export function createBriefReadyApi(client: ApiClient) {
  return {
    getHealth(signal?: AbortSignal): Promise<HealthResponse> {
      return client.request<HealthResponse>('/health', {
        method: 'GET',
        includeAuth: false,
        includeClaimToken: false,
        signal,
      })
    },

    analyzeRequest(payload: ClientRequest, signal?: AbortSignal): Promise<AnalysisResponse> {
      return client.request<AnalysisResponse>('/api/v1/analyze', {
        method: 'POST',
        body: payload,
        includeAuth: false,
        includeClaimToken: false,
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
      return client.request<ProjectListResponse>(`/api/v1/projects${suffix}`, {
        method: 'GET',
        signal,
      })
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
        signal,
      })
    },

    getProjectWorkspace(projectId: string, signal?: AbortSignal): Promise<ProjectWorkspace> {
      return client.request<ProjectWorkspace>(`/api/v1/projects/${projectId}`, {
        method: 'GET',
        signal,
      })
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
        signal,
      })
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
        signal,
      })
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
  }
}

export type BriefReadyApi = ReturnType<typeof createBriefReadyApi>
