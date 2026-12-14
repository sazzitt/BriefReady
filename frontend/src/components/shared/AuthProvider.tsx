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
import type { JudgeSampleProjectResponse } from '@/types'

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
  const [error, setError] = useState<string | null>(null)
  const mountedRef = useRef(true)
  const prefetchedSampleRef = useRef<{
    userId: string
    promise: Promise<JudgeSampleProjectResponse>
  } | null>(null)
  const judgeSignInInFlightRef = useRef<Promise<AuthActionResult> | null>(null)

  useEffect(() => {
    mountedRef.current = true
    if (!supabase) {
      return () => {
        mountedRef.current = false
      }
    }

    let cancelled = false

    supabase.auth
      .getSession()
      .then(({ data, error: sessionError }) => {
        if (cancelled) {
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
        if (cancelled) {
          return
        }
        setError('Unable to restore your authentication session.')
        setSession(null)
        setStatus('unauthenticated')
      })

    const {
      data: { subscription },
    } = supabase.auth.onAuthStateChange((_event, nextSession) => {
      if (!mountedRef.current) {
        return
      }
      setSession(nextSession)
      setStatus(nextSession ? 'authenticated' : 'unauthenticated')
      if (nextSession) {
        setError(null)
      }
    })

    return () => {
      cancelled = true
      mountedRef.current = false
      subscription.unsubscribe()
    }
  }, [supabase])

  const handleSessionExpired = useCallback(async () => {
    setError('Your session expired. Please sign in again.')
    prefetchedSampleRef.current = null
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

  const consumePrefetchedJudgeSample = useCallback(
    (userId: string): Promise<JudgeSampleProjectResponse> | null => {
      const pending = prefetchedSampleRef.current
      if (!pending || pending.userId !== userId) {
        return null
      }
      prefetchedSampleRef.current = null
      return pending.promise
    },
    [],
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
      setError(null)
      try {
        const demoApi = createBriefReadyApi(
          createApiClient({
            baseUrl: frontendEnv.apiBaseUrl,
          }),
        )

        if (
          session?.access_token &&
          session.user?.id &&
          session.user.id === demoUserId &&
          !isSessionExpiringSoon(session)
        ) {
          prefetchedSampleRef.current = {
            userId: session.user.id,
            promise: demoApi.loadJudgeSampleProject(undefined, session.access_token),
          }
          setStatus('authenticated')
          return { ok: true, error: null }
        }

        const demoSession = await demoApi.loginAsJudgeDemo()

        // Write demo markers before setSession so onAuthStateChange sees isDemoSession=true immediately.
        writeStoredDemoUserId(demoSession.user_id)
        setDemoUserId(demoSession.user_id)

        // Launch ShopEase sample hydration in parallel with Supabase browser session activation.
        const samplePromise = demoApi.loadJudgeSampleProject(
          undefined,
          demoSession.access_token,
        )
        // Prevent unhandled rejection if session setup fails before workspace consumes it.
        void samplePromise.catch(() => undefined)
        prefetchedSampleRef.current = {
          userId: demoSession.user_id,
          promise: samplePromise,
        }

        const { data, error: setSessionError } = await supabase.auth.setSession({
          access_token: demoSession.access_token,
          refresh_token: demoSession.refresh_token,
        })
        if (setSessionError || !data.session) {
          prefetchedSampleRef.current = null
          writeStoredDemoUserId(null)
          setDemoUserId(null)
          const message = setSessionError?.message ?? 'Unable to establish judge demo session.'
          setError(message)
          return { ok: false, error: message }
        }
        setSession(data.session)
        setStatus('authenticated')
        return { ok: true, error: null }
      } catch (err) {
        prefetchedSampleRef.current = null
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
      }
    })()

    judgeSignInInFlightRef.current = attempt
    return attempt
  }, [supabase, session, demoUserId])

  const signOut = useCallback(async () => {
    setError(null)
    prefetchedSampleRef.current = null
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
      session,
      user: session?.user ?? null,
      error,
      getAccessToken,
      refreshAccessToken,
      signIn,
      signUp,
      signInAsJudge,
      consumePrefetchedJudgeSample,
      signOut,
      handleSessionExpired,
      clearError,
    }),
    [
      status,
      supabase,
      isDemoSession,
      session,
      error,
      getAccessToken,
      refreshAccessToken,
      signIn,
      signUp,
      signInAsJudge,
      consumePrefetchedJudgeSample,
      signOut,
      handleSessionExpired,
      clearError,
    ],
  )

  return <AuthContext value={value}>{children}</AuthContext>
}
