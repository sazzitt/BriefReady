import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import type { Session } from '@supabase/supabase-js'
import {
  AuthContext,
  type AuthActionResult,
  type AuthContextValue,
  type AuthCredentials,
  type AuthStatus,
} from '@/lib/auth-context'
import { frontendEnv } from '@/lib/env'
import {
  getSupabaseClient,
  isSessionExpiringSoon,
  resolveValidAccessToken,
} from '@/lib/supabase'
import { BriefReadyApiError, createApiClient, createBriefReadyApi } from '@/services'

const JUDGE_DEMO_USER_STORAGE_KEY = 'briefready:judge_demo_user_id'

function readStoredDemoUserId(): string | null {
  if (typeof window === 'undefined') {
    return null
  }
  try {
    return window.sessionStorage.getItem(JUDGE_DEMO_USER_STORAGE_KEY)
  } catch {
    return null
  }
}

function writeStoredDemoUserId(userId: string | null): void {
  if (typeof window === 'undefined') {
    return
  }
  try {
    if (userId) {
      window.sessionStorage.setItem(JUDGE_DEMO_USER_STORAGE_KEY, userId)
    } else {
      window.sessionStorage.removeItem(JUDGE_DEMO_USER_STORAGE_KEY)
    }
  } catch {
    // Ignore storage unavailability safely.
  }
}

interface AuthProviderProps {
  children: ReactNode
}

export function AuthProvider({ children }: AuthProviderProps) {
  const supabase = useMemo(() => getSupabaseClient(), [])
  const [status, setStatus] = useState<AuthStatus>(() =>
    supabase ? 'loading' : 'unconfigured',
  )
  const [session, setSession] = useState<Session | null>(null)
  const [demoUserId, setDemoUserId] = useState<string | null>(() => readStoredDemoUserId())
  const [isSigningInAsJudge, setIsSigningInAsJudge] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const mountedRef = useRef(true)
  const judgeSignInInFlightRef = useRef<Promise<AuthActionResult> | null>(null)
  const pendingAccessTokenRef = useRef<{ token: string; expiresAt: number } | null>(null)
  const authGenerationRef = useRef(0)

  useEffect(() => {
    mountedRef.current = true
    if (!supabase) {
      return () => {
        mountedRef.current = false
      }
    }

    let cancelled = false
    const initGeneration = authGenerationRef.current

    supabase.auth
      .getSession()
      .then(({ data, error: sessionError }) => {
        if (cancelled || authGenerationRef.current !== initGeneration) {
          return
        }
        if (sessionError) {
          setError(sessionError.message)
          setSession(null)
          setStatus('unauthenticated')
          return
        }
        setSession(data.session)
        setStatus(data.session ? 'authenticated' : 'unauthenticated')
      })
      .catch(() => {
        if (cancelled || authGenerationRef.current !== initGeneration) {
          return
        }
        setError('Unable to restore your authentication session.')
        setSession(null)
        setStatus('unauthenticated')
      })

    const {
      data: { subscription },
    } = supabase.auth.onAuthStateChange((event, nextSession) => {
      if (!mountedRef.current) {
        return
      }
      if (event === 'SIGNED_OUT') {
        pendingAccessTokenRef.current = null
        writeStoredDemoUserId(null)
        setDemoUserId(null)
      } else if (nextSession) {
        pendingAccessTokenRef.current = null
        setError(null)
      }
      setSession(nextSession)
      setStatus(nextSession ? 'authenticated' : 'unauthenticated')
    })

    return () => {
      cancelled = true
      mountedRef.current = false
      subscription.unsubscribe()
    }
  }, [supabase])

  const handleSessionExpired = useCallback(async () => {
    authGenerationRef.current += 1
    pendingAccessTokenRef.current = null
    setError('Your session expired. Please sign in again.')
    setSession(null)
    if (supabase) {
      setStatus('unauthenticated')
      try {
        await supabase.auth.signOut({ scope: 'local' })
      } catch {
        // Best-effort local cleanup after expiry.
      }
    }
  }, [supabase])

  const getAccessToken = useCallback(async (): Promise<string | null> => {
    const pending = pendingAccessTokenRef.current
    if (pending && pending.expiresAt > Math.floor(Date.now() / 1000) + 30) {
      return pending.token
    }
    if (!supabase) {
      return null
    }
    return resolveValidAccessToken(supabase, {
      onSessionExpired: () => {
        void handleSessionExpired()
      },
    })
  }, [supabase, handleSessionExpired])

  const refreshAccessToken = useCallback(async (): Promise<string | null> => {
    pendingAccessTokenRef.current = null
    if (!supabase) {
      return null
    }
    const { data, error: refreshError } = await supabase.auth.refreshSession()
    if (refreshError || !data.session?.access_token) {
      await handleSessionExpired()
      return null
    }
    if (mountedRef.current) {
      setSession(data.session)
      setStatus('authenticated')
      setError(null)
    }
    return data.session.access_token
  }, [supabase, handleSessionExpired])

  const signIn = useCallback(
    async ({ email, password }: AuthCredentials): Promise<AuthActionResult> => {
      if (!supabase) {
        const message = 'Supabase authentication is not configured.'
        setError(message)
        return { ok: false, error: message }
      }
      authGenerationRef.current += 1
      pendingAccessTokenRef.current = null
      setError(null)
      const { data, error: signInError } = await supabase.auth.signInWithPassword({
        email: email.trim(),
        password,
      })
      if (signInError) {
        setError(signInError.message)
        return { ok: false, error: signInError.message }
      }
      setSession(data.session)
      setStatus(data.session ? 'authenticated' : 'unauthenticated')
      return { ok: true, error: null }
    },
    [supabase],
  )

  const signUp = useCallback(
    async ({ email, password, fullName }: AuthCredentials): Promise<AuthActionResult> => {
      if (!supabase) {
        const message = 'Supabase authentication is not configured.'
        setError(message)
        return { ok: false, error: message }
      }
      authGenerationRef.current += 1
      pendingAccessTokenRef.current = null
      setError(null)
      const trimmedName = fullName?.trim()
      const { data, error: signUpError } = await supabase.auth.signUp({
        email: email.trim(),
        password,
        options: trimmedName
          ? {
              data: {
                full_name: trimmedName,
              },
            }
          : undefined,
      })
      if (signUpError) {
        setError(signUpError.message)
        return { ok: false, error: signUpError.message }
      }
      setSession(data.session)
      setStatus(data.session ? 'authenticated' : 'unauthenticated')
      return {
        ok: true,
        error: null,
        requiresEmailConfirmation: !data.session,
      }
    },
    [supabase],
  )

  const signInAsJudge = useCallback(async (): Promise<AuthActionResult> => {
    if (!supabase) {
      const message = 'Supabase authentication is not configured.'
      setError(message)
      return { ok: false, error: message }
    }
    if (judgeSignInInFlightRef.current) {
      return judgeSignInInFlightRef.current
    }

    const attempt = (async (): Promise<AuthActionResult> => {
      setIsSigningInAsJudge(true)
      setError(null)
      try {
        if (
          session?.access_token &&
          session.user?.id &&
          session.user.id === demoUserId &&
          !isSessionExpiringSoon(session)
        ) {
          setStatus('authenticated')
          return { ok: true, error: null }
        }

        const demoApi = createBriefReadyApi(
          createApiClient({
            baseUrl: frontendEnv.apiBaseUrl,
          }),
        )
        const demoSession = await demoApi.loginAsJudgeDemo()

        const nowSeconds = Math.floor(Date.now() / 1000)
        const expiresIn = typeof demoSession.expires_in === 'number' && demoSession.expires_in > 0
          ? demoSession.expires_in
          : 3600
        const expiresAt = nowSeconds + expiresIn
        const optimisticSession: Session = {
          access_token: demoSession.access_token,
          refresh_token: demoSession.refresh_token,
          expires_in: expiresIn,
          expires_at: expiresAt,
          token_type: 'bearer',
          user: {
            id: demoSession.user_id,
            email: demoSession.email,
            app_metadata: { provider: 'email' },
            user_metadata: {
              full_name: demoSession.full_name ?? 'BriefReady Judge',
              is_demo: true,
            },
            aud: 'authenticated',
            created_at: new Date().toISOString(),
          },
        }

        // Hydrate verified session immediately so dashboard renders without waiting on Supabase /user round-trip.
        const signInGeneration = ++authGenerationRef.current
        pendingAccessTokenRef.current = {
          token: demoSession.access_token,
          expiresAt,
        }
        writeStoredDemoUserId(demoSession.user_id)
        setDemoUserId(demoSession.user_id)
        setSession(optimisticSession)
        setStatus('authenticated')

        void supabase.auth
          .setSession({
            access_token: demoSession.access_token,
            refresh_token: demoSession.refresh_token,
          })
          .then(({ data, error: setSessionError }) => {
            if (!mountedRef.current || authGenerationRef.current !== signInGeneration) {
              return
            }
            if (setSessionError || !data.session) {
              pendingAccessTokenRef.current = null
              writeStoredDemoUserId(null)
              setDemoUserId(null)
              setSession(null)
              setStatus('unauthenticated')
              setError(setSessionError?.message ?? 'Unable to establish judge demo session.')
              return
            }
            pendingAccessTokenRef.current = null
            setSession(data.session)
            setStatus('authenticated')
          })
          .catch(() => {
            if (!mountedRef.current || authGenerationRef.current !== signInGeneration) {
              return
            }
            pendingAccessTokenRef.current = null
            writeStoredDemoUserId(null)
            setDemoUserId(null)
            setSession(null)
            setStatus('unauthenticated')
            setError('Unable to establish judge demo session.')
          })

        return { ok: true, error: null }
      } catch (err) {
        writeStoredDemoUserId(null)
        setDemoUserId(null)
        const message =
          err instanceof BriefReadyApiError
            ? err.message
            : err instanceof Error && err.message
              ? err.message
              : 'Unable to sign in with Judge Demo mode.'
        setError(message)
        return { ok: false, error: message }
      } finally {
        judgeSignInInFlightRef.current = null
        if (mountedRef.current) {
          setIsSigningInAsJudge(false)
        }
      }
    })()

    judgeSignInInFlightRef.current = attempt
    return attempt
  }, [supabase, session, demoUserId])

  const signOut = useCallback(async () => {
    authGenerationRef.current += 1
    pendingAccessTokenRef.current = null
    setError(null)
    writeStoredDemoUserId(null)
    setDemoUserId(null)
    if (!supabase) {
      return
    }
    const { error: signOutError } = await supabase.auth.signOut()
    if (signOutError) {
      setError(signOutError.message)
      return
    }
    setSession(null)
    setStatus('unauthenticated')
  }, [supabase])

  const clearError = useCallback(() => {
    setError(null)
  }, [])

  const isDemoSession = Boolean(
    status === 'authenticated' &&
      session?.user &&
      (session.user.id === demoUserId || session.user.user_metadata?.is_demo === true),
  )

  const value = useMemo<AuthContextValue>(
    () => ({
      status,
      isConfigured: Boolean(supabase),
      isLoading: status === 'loading',
      isDemoSession,
      isSigningInAsJudge,
      session,
      user: session?.user ?? null,
      error,
      getAccessToken,
      refreshAccessToken,
      signIn,
      signUp,
      signInAsJudge,
      signOut,
      handleSessionExpired,
      clearError,
    }),
    [
      status,
      supabase,
      isDemoSession,
      isSigningInAsJudge,
      session,
      error,
      getAccessToken,
      refreshAccessToken,
      signIn,
      signUp,
      signInAsJudge,
      signOut,
      handleSessionExpired,
      clearError,
    ],
  )

  return <AuthContext value={value}>{children}</AuthContext>
}
