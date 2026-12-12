import { getStoredClaimToken } from '../lib/claim-token.ts'
import { frontendEnv } from '../lib/env.ts'
import { getSupabaseClient, resolveValidAccessToken } from '../lib/supabase.ts'
import { BriefReadyApiError, createApiClient, type ApiClient } from './apiClient.ts'
import {
  createPublicClientReviewApi,
  type PublicClientReviewApi,
} from './clientReviewApi.ts'
import { createBriefReadyApi, type BriefReadyApi, type ListProjectsParams } from './projectsApi.ts'

export {
  BriefReadyApiError,
  createApiClient,
  createBriefReadyApi,
  createPublicClientReviewApi,
}
export type { ApiClient, BriefReadyApi, ListProjectsParams, PublicClientReviewApi }

const sharedClient = createApiClient({
  baseUrl: frontendEnv.apiBaseUrl,
  getAccessToken: () => resolveValidAccessToken(getSupabaseClient()),
  getClaimToken: () => getStoredClaimToken(),
})

export const briefReadyApi: BriefReadyApi = createBriefReadyApi(sharedClient)

export const publicClientReviewApi: PublicClientReviewApi = createPublicClientReviewApi({
  baseUrl: frontendEnv.apiBaseUrl,
})
