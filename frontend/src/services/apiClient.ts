import type { ErrorResponse } from '../types/api.ts'

export class BriefReadyApiError extends Error {
  readonly status: number
  readonly code: string
  readonly details: Array<Record<string, unknown>> | null

  constructor(options: {
    status: number
    code: string
    message: string
    details?: Array<Record<string, unknown>> | null
  }) {
    super(options.message)
    this.name = 'BriefReadyApiError'
    this.status = options.status
    this.code = options.code
    this.details = options.details ?? null
  }

  get isUnauthorized(): boolean {
    return this.status === 401 || this.code === 'UNAUTHORIZED'
  }

  get isNotFound(): boolean {
    return this.status === 404 || this.code === 'NOT_FOUND'
  }

  get isServiceUnavailable(): boolean {
    return this.status === 503 || this.code === 'SERVICE_UNAVAILABLE'
  }

  get isValidationError(): boolean {
    return this.status === 422 || this.code === 'VALIDATION_ERROR'
  }
}

export interface ApiClientConfig {
  baseUrl: string
  fetchImpl?: typeof fetch
  getAccessToken?: () => Promise<string | null>
  refreshAccessToken?: () => Promise<string | null>
  getClaimToken?: () => string | null
  onUnauthorized?: (error: BriefReadyApiError) => Promise<void> | void
}

export interface ApiRequestOptions {
  method?: 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE'
  body?: unknown
  claimTokenOverride?: string | null
  includeAuth?: boolean
  includeClaimToken?: boolean
  signal?: AbortSignal
}

function isErrorResponsePayload(value: unknown): value is ErrorResponse {
  if (!value || typeof value !== 'object') {
    return false
  }
  const maybeError = (value as { error?: unknown }).error
  if (!maybeError || typeof maybeError !== 'object') {
    return false
  }
  const detail = maybeError as Record<string, unknown>
  return typeof detail.code === 'string' && typeof detail.message === 'string'
}

async function parseJsonSafely(response: Response): Promise<unknown> {
  const text = await response.text()
  if (!text) {
    return null
  }
  try {
    return JSON.parse(text) as unknown
  } catch {
    return null
  }
}

export function createApiClient(config: ApiClientConfig) {
  const baseUrl = config.baseUrl.replace(/\/+$/, '')
  const fetchFn = config.fetchImpl ?? ((...args: Parameters<typeof fetch>) => fetch(...args))

  async function executeRequest(
    path: string,
    options: ApiRequestOptions,
    accessTokenOverride?: string | null,
  ): Promise<{ response: Response; accessTokenUsed: string | null }> {
    const headers: Record<string, string> = {
      Accept: 'application/json',
    }

    if (options.body !== undefined) {
      headers['Content-Type'] = 'application/json'
    }

    let accessTokenUsed: string | null = null
    if (options.includeAuth !== false) {
      accessTokenUsed =
        accessTokenOverride !== undefined
          ? accessTokenOverride
          : config.getAccessToken
            ? await config.getAccessToken()
            : null
      if (accessTokenUsed) {
        headers.Authorization = `Bearer ${accessTokenUsed}`
      }
    }

    if (options.includeClaimToken !== false) {
      const claimToken =
        options.claimTokenOverride !== undefined
          ? options.claimTokenOverride
          : config.getClaimToken?.() ?? null
      if (claimToken) {
        headers['X-Claim-Token'] = claimToken
      }
    }

    const normalizedPath = path.startsWith('/') ? path : `/${path}`
    const url = `${baseUrl}${normalizedPath}`

    let response: Response
    try {
      response = await fetchFn(url, {
        method: options.method ?? 'GET',
        headers,
        body: options.body !== undefined ? JSON.stringify(options.body) : undefined,
        signal: options.signal,
      })
    } catch (err) {
      const message =
        err instanceof Error && err.message
          ? `Network request failed: ${err.message}`
          : 'Network request failed while contacting BriefReady API.'
      throw new BriefReadyApiError({
        status: 0,
        code: 'NETWORK_ERROR',
        message,
      })
    }

    return { response, accessTokenUsed }
  }

  async function request<T>(path: string, options: ApiRequestOptions = {}): Promise<T> {
    let { response, accessTokenUsed } = await executeRequest(path, options)

    // Retry once on 401 when we sent an access token and a session refresh succeeds.
    if (
      response.status === 401 &&
      accessTokenUsed &&
      options.includeAuth !== false &&
      config.refreshAccessToken
    ) {
      const refreshedToken = await config.refreshAccessToken()
      if (refreshedToken && refreshedToken !== accessTokenUsed) {
        const retried = await executeRequest(path, options, refreshedToken)
        response = retried.response
      }
    }

    if (response.status === 204) {
      return undefined as T
    }

    const payload = await parseJsonSafely(response)
    if (!response.ok) {
      const apiError = isErrorResponsePayload(payload)
        ? new BriefReadyApiError({
            status: response.status,
            code: payload.error.code,
            message: payload.error.message,
            details: payload.error.details ?? null,
          })
        : new BriefReadyApiError({
            status: response.status,
            code: `HTTP_${response.status}`,
            message: `Request failed with HTTP status ${response.status}.`,
          })

      if (apiError.isUnauthorized && accessTokenUsed) {
        await config.onUnauthorized?.(apiError)
      }
      throw apiError
    }

    return payload as T
  }

  return { request }
}

export type ApiClient = ReturnType<typeof createApiClient>
