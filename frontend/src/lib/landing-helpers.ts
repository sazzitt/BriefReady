import type { AuthStatus } from './auth-context.ts'

export interface LandingVisibilityInput {
  authStatus: AuthStatus
  hasStoredAnonToken: boolean
  hasEnteredWorkspace: boolean
  pathname?: string
}

/** Returns true when the URL explicitly requests the project workspace directly. */
export function isWorkspacePathname(pathname: string): boolean {
  const normalized = pathname.replace(/\/+$/, '') || '/'
  return normalized === '/app' || normalized === '/workspace'
}

/**
 * Determines whether to show the public editorial landing page instead of the workspace.
 * Signed-in users, returning anonymous draft owners, and explicit workspace visits bypass it.
 */
export function shouldShowLandingPage(input: LandingVisibilityInput): boolean {
  if (input.authStatus === 'loading' || input.authStatus === 'authenticated') {
    return false
  }
  if (input.hasStoredAnonToken || input.hasEnteredWorkspace) {
    return false
  }
  if (input.pathname && isWorkspacePathname(input.pathname)) {
    return false
  }
  return true
}
