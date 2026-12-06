export interface FrontendEnvConfig {
  apiBaseUrl: string
  supabaseUrl: string | null
  supabaseAnonKey: string | null
  isSupabaseAuthConfigured: boolean
}

const DEFAULT_API_BASE_URL = 'http://127.0.0.1:8000'

function normalizeOptionalEnv(value: unknown): string | null {
  if (typeof value !== 'string') {
    return null
  }
  const trimmed = value.trim()
  return trimmed.length > 0 ? trimmed : null
}

function normalizeUrlEnv(value: unknown): string | null {
  const normalized = normalizeOptionalEnv(value)
  return normalized ? normalized.replace(/\/+$/, '') : null
}

export function resolveFrontendEnv(
  rawEnv: Record<string, unknown> = (import.meta.env ?? {}) as Record<string, unknown>,
): FrontendEnvConfig {
  const apiBaseUrl = normalizeUrlEnv(rawEnv.VITE_API_BASE_URL) ?? DEFAULT_API_BASE_URL
  const supabaseUrl = normalizeUrlEnv(rawEnv.VITE_SUPABASE_URL)
  const supabaseAnonKey = normalizeOptionalEnv(rawEnv.VITE_SUPABASE_ANON_KEY)

  return {
    apiBaseUrl,
    supabaseUrl,
    supabaseAnonKey,
    isSupabaseAuthConfigured: Boolean(supabaseUrl && supabaseAnonKey),
  }
}

export const frontendEnv: FrontendEnvConfig = resolveFrontendEnv()
