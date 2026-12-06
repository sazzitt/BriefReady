import { useMemo } from 'react'
import { useAuth } from '@/hooks/useAuth'
import { getStoredClaimToken } from '@/lib/claim-token'
import { frontendEnv } from '@/lib/env'
import { createApiClient } from '@/services/apiClient'
import { createBriefReadyApi, type BriefReadyApi } from '@/services/projectsApi'

export function useBriefReadyApi(): BriefReadyApi {
  const { getAccessToken, refreshAccessToken, handleSessionExpired, status } = useAuth()

  return useMemo(() => {
    const client = createApiClient({
      baseUrl: frontendEnv.apiBaseUrl,
      getAccessToken,
      refreshAccessToken,
      getClaimToken: () => getStoredClaimToken(),
      onUnauthorized: () => {
        if (status === 'authenticated') {
          void handleSessionExpired()
        }
      },
    })
    return createBriefReadyApi(client)
  }, [getAccessToken, refreshAccessToken, handleSessionExpired, status])
}
