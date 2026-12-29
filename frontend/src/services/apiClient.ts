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
  headers?: Record<string, string>
  claimTokenOverride?: string | null
  includeAuth?: boolean
  includeClaimToken?: boolean
  signal?: AbortSignal
  timeoutMs?: number
  onUploadProgress?: (percent: number) => void
}

const DEFAULT_REQUEST_TIMEOUT_MS = 25_000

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
      ...(options.headers ?? {}),
    }

    const isFormDataBody =
      typeof FormData !== 'undefined' && options.body instanceof FormData

    if (options.body !== undefined && !isFormDataBody) {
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
    const effectiveTimeoutMs =
      typeof options.timeoutMs === 'number' && options.timeoutMs > 0
        ? options.timeoutMs
        : DEFAULT_REQUEST_TIMEOUT_MS

    if (
      isFormDataBody &&
      options.onUploadProgress &&
      typeof XMLHttpRequest !== 'undefined' &&
      !config.fetchImpl
    ) {
      const xhrResponse = await new Promise<Response>((resolve, reject) => {
        const xhr = new XMLHttpRequest()
        xhr.open(options.method ?? 'POST', url, true)
        xhr.timeout = effectiveTimeoutMs
        for (const [key, val] of Object.entries(headers)) {
          xhr.setRequestHeader(key, val)
        }
        xhr.upload.onprogress = (event) => {
          if (event.lengthComputable && event.total > 0) {
            const pct = Math.min(100, Math.round((event.loaded / event.total) * 100))
            options.onUploadProgress?.(pct)
          }
        }
        xhr.onload = () => {
          const responseBody = xhr.status === 204 ? null : (xhr.responseText ?? '')
          resolve(new Response(responseBody, { status: xhr.status }))
        }
        xhr.onerror = () => {
          reject(new Error('Network request failed during upload.'))
        }
        xhr.ontimeout = () => {
          reject(
            new BriefReadyApiError({
              status: 408,
              code: 'REQUEST_TIMEOUT',
              message: 'Document upload timed out. Please check your connection and try again.',
            }),
          )
        }
        xhr.onabort = () => {
          reject(new DOMException('Upload aborted', 'AbortError'))
        }
        const abortHandler = () => xhr.abort()
        if (options.signal) {
          if (options.signal.aborted) {
            xhr.abort()
            return
          }
          options.signal.addEventListener('abort', abortHandler, { once: true })
        }
        xhr.send(options.body as FormData)
      }).catch((err: unknown) => {
        if (err instanceof BriefReadyApiError) {
          throw err
        }
        const message =
          err instanceof Error && err.message
            ? `Network request failed: ${err.message}`
            : 'Network request failed while uploading document.'
        throw new BriefReadyApiError({
          status: 0,
          code: 'NETWORK_ERROR',
          message,
        })
      })
      return { response: xhrResponse, accessTokenUsed }
    }

    const timeoutController = new AbortController()
    let didTimeout = false
    const timerId = setTimeout(() => {
      didTimeout = true
      timeoutController.abort()
    }, effectiveTimeoutMs)

    const onCallerAbort = () => {
      timeoutController.abort()
    }
    if (options.signal) {
      if (options.signal.aborted) {
        clearTimeout(timerId)
        throw new DOMException('Request aborted', 'AbortError')
      }
      options.signal.addEventListener('abort', onCallerAbort, { once: true })
    }

    let response: Response
    try {
      const serializedBody =
        options.body === undefined
          ? undefined
          : isFormDataBody
            ? (options.body as FormData)
            : JSON.stringify(options.body)

      response = await fetchFn(url, {
        method: options.method ?? 'GET',
        headers,
        body: serializedBody,
        signal: timeoutController.signal,
      })
    } catch (err) {
      if (didTimeout && !options.signal?.aborted) {
        throw new BriefReadyApiError({
          status: 408,
          code: 'REQUEST_TIMEOUT',
          message: 'The request timed out while waiting for BriefReady API. Please retry.',
        })
      }
      if (
        options.signal?.aborted ||
        (err instanceof Error && err.name === 'AbortError')
      ) {
        throw err
      }
      const rawMessage = err instanceof Error ? err.message : ''
      const isBrowserFetchFailure =
        err instanceof TypeError || /failed to fetch|networkerror|load failed/i.test(rawMessage)
      const message = isBrowserFetchFailure
        ? 'Unable to reach BriefReady API (the server may be waking up, deploying, or temporarily unreachable). Please retry in a few seconds.'
        : rawMessage
          ? `Network request failed: ${rawMessage}`
          : 'Network request failed while contacting BriefReady API.'
      throw new BriefReadyApiError({
        status: 0,
        code: 'NETWORK_ERROR',
        message,
      })
    } finally {
      clearTimeout(timerId)
      options.signal?.removeEventListener('abort', onCallerAbort)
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

    if (payload === null) {
      throw new BriefReadyApiError({
        status: response.status,
        code: 'INVALID_RESPONSE',
        message: 'Server returned an empty or invalid JSON response.',
      })
    }

    return payload as T
  }

  return { request }
}

export type ApiClient = ReturnType<typeof createApiClient>
