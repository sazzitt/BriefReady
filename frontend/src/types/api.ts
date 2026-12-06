/** Unified API error envelope matching backend app/schemas/error.py. */
export interface ErrorDetail {
  code: string
  message: string
  details: Array<Record<string, unknown>> | null
}

export interface ErrorResponse {
  error: ErrorDetail
}

export type KnownApiErrorCode =
  | 'VALIDATION_ERROR'
  | 'SERVICE_UNAVAILABLE'
  | 'RATE_LIMIT_EXCEEDED'
  | 'AI_PROVIDER_ERROR'
  | 'AI_PROVIDER_TIMEOUT'
  | 'UNAUTHORIZED'
  | 'FORBIDDEN'
  | 'NOT_FOUND'
  | 'CONFLICT'
  | 'NETWORK_ERROR'
