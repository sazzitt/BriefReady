import { createClient, type Session, type SupabaseClient } from '@supabase/supabase-js'
import { frontendEnv, type FrontendEnvConfig } from './env.ts'

const TOKEN_EXPIRY_LEEWAY_SECONDS = 30

let cachedClient: SupabaseClient | null = null
let cachedSignature: string | null = null

export function createSupabaseBrowserClient(
  config: FrontendEnvConfig = frontendEnv,
): SupabaseClient | null {
  if (!config.isSupabaseAuthConfigured || !config.supabaseUrl || !config.supabaseAnonKey) {
    return null
  }

  return createClient(config.supabaseUrl, config.supabaseAnonKey, {
    auth: {
      persistSession: true,
      autoRefreshToken: true,
      detectSessionInUrl: true,
    },
  })
}

export function getSupabaseClient(): SupabaseClient | null {
  const signature = `${frontendEnv.supabaseUrl ?? ''}|${frontendEnv.supabaseAnonKey ?? ''}`
  if (cachedSignature === signature) {
    return cachedClient
  }
  cachedClient = createSupabaseBrowserClient(frontendEnv)
  cachedSignature = signature
  return cachedClient
}

export function isSessionExpiringSoon(
  session: Pick<Session, 'expires_at'> | null | undefined,
  nowSeconds: number = Math.floor(Date.now() / 1000),
): boolean {
  if (!session || typeof session.expires_at !== 'number') {
    return false
  }
  return session.expires_at <= nowSeconds + TOKEN_EXPIRY_LEEWAY_SECONDS
}

export async function resolveValidAccessToken(
  client: Pick<SupabaseClient, 'auth'> | null,
  options?: {
    onSessionExpired?: () => void
    nowSeconds?: number
  },
): Promise<string | null> {
  if (!client) {
    return null
  }

  const { data, error } = await client.auth.getSession()
  if (error || !data.session) {
    return null
  }

  if (!isSessionExpiringSoon(data.session, options?.nowSeconds)) {
    return data.session.access_token
  }

  const { data: refreshed, error: refreshError } = await client.auth.refreshSession()
  if (refreshError || !refreshed.session?.access_token) {
    options?.onSessionExpired?.()
    return null
  }
  return refreshed.session.access_token
}
