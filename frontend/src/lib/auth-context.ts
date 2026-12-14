import { createContext } from 'react'
import type { Session, User } from '@supabase/supabase-js'
import type { JudgeSampleProjectResponse } from '@/types'

export type AuthStatus = 'loading' | 'authenticated' | 'unauthenticated' | 'unconfigured'

export interface AuthCredentials {
  email: string
  password: string
  fullName?: string
}

export interface AuthActionResult {
  ok: boolean
  error: string | null
  requiresEmailConfirmation?: boolean
}

export interface AuthContextValue {
  status: AuthStatus
  isConfigured: boolean
  isLoading: boolean
  isDemoSession: boolean
  session: Session | null
  user: User | null
  error: string | null
  getAccessToken: () => Promise<string | null>
  refreshAccessToken: () => Promise<string | null>
  signIn: (credentials: AuthCredentials) => Promise<AuthActionResult>
  signUp: (credentials: AuthCredentials) => Promise<AuthActionResult>
  signInAsJudge: () => Promise<AuthActionResult>
  consumePrefetchedJudgeSample?: (userId: string) => Promise<JudgeSampleProjectResponse> | null
  signOut: () => Promise<void>
  handleSessionExpired: () => Promise<void>
  clearError: () => void
}

export const AuthContext = createContext<AuthContextValue | null>(null)
