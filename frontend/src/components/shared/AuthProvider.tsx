import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import type { Session } from '@supabase/supabase-js'
import {
  AuthContext,
  type AuthActionResult,
  type AuthContextValue,
  type AuthCredentials,
  type AuthStatus,
} from '@/lib/auth-context'
import { getSupabaseClient, resolveValidAccessToken } from '@/lib/supabase'

interface AuthProviderProps {
  children: ReactNode
}

export function AuthProvider({ children }: AuthProviderProps) {
  const supabase = useMemo(() => getSupabaseClient(), [])
  const [status, setStatus] = useState<AuthStatus>(() =>
    supabase ? 'loading' : 'unconfigured',
  )
  const [session, setSession] = useState<Session | null>(null)
  const [error, setError] = useState<string | null>(null)
  const mountedRef = useRef(true)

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

  const signOut = useCallback(async () => {
    setError(null)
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

  const value = useMemo<AuthContextValue>(
    () => ({
      status,
      isConfigured: Boolean(supabase),
      isLoading: status === 'loading',
      session,
      user: session?.user ?? null,
      error,
      getAccessToken,
      refreshAccessToken,
      signIn,
      signUp,
      signOut,
      handleSessionExpired,
      clearError,
    }),
    [
      status,
      supabase,
      session,
      error,
      getAccessToken,
      refreshAccessToken,
      signIn,
      signUp,
      signOut,
      handleSessionExpired,
      clearError,
    ],
  )

  return <AuthContext value={value}>{children}</AuthContext>
}
