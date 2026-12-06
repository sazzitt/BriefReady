import { BookmarkCheck, Loader2, LogIn, LogOut, Menu } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { useAuth } from '@/hooks/useAuth'
import type { ProjectSummary } from '@/types'

interface AppHeaderProps {
  isMobileNavOpen: boolean
  onOpenMobileNav: () => void
  activeProject?: ProjectSummary | null
  isClaiming?: boolean
  onClaimProject?: () => void
  onOpenAuthModal: () => void
}

export function AppHeader({
  isMobileNavOpen,
  onOpenMobileNav,
  activeProject = null,
  isClaiming = false,
  onClaimProject,
  onOpenAuthModal,
}: AppHeaderProps) {
  const { status, user, signOut, isConfigured } = useAuth()
  const showClaimAction =
    Boolean(activeProject?.is_anonymous) &&
    status === 'authenticated' &&
    Boolean(onClaimProject)

  return (
    <header className="sticky top-0 z-30 flex h-14 shrink-0 items-center justify-between gap-3 border-b border-border bg-background/95 px-4 backdrop-blur-xs sm:px-6">
      <div className="flex min-w-0 items-center gap-3">
        <Button
          type="button"
          variant="outline"
          size="icon-sm"
          onClick={onOpenMobileNav}
          aria-label="Open navigation menu"
          aria-expanded={isMobileNavOpen}
          className="md:hidden"
        >
          <Menu className="size-4" aria-hidden="true" />
        </Button>
        <div className="flex min-w-0 items-center gap-2 text-sm">
          <span className="font-semibold tracking-tight text-foreground md:hidden">
            BriefReady
          </span>
          <span className="text-muted-foreground md:hidden" aria-hidden="true">
            /
          </span>
          <span className="truncate font-medium text-foreground">
            {activeProject ? activeProject.title : 'Project Workspace'}
          </span>
          {activeProject ? (
            <span className="hidden rounded-full border border-border bg-muted/60 px-2 py-0.5 text-[11px] font-medium text-muted-foreground sm:inline-flex">
              {activeProject.status}
            </span>
          ) : null}
        </div>
      </div>

      <div className="flex items-center gap-2">
        {showClaimAction ? (
          <Button
            type="button"
            size="sm"
            variant="outline"
            disabled={isClaiming}
            onClick={onClaimProject}
          >
            {isClaiming ? (
              <Loader2 className="size-3.5 animate-spin" aria-hidden="true" />
            ) : (
              <BookmarkCheck className="size-3.5" aria-hidden="true" />
            )}
            <span>Claim Project</span>
          </Button>
        ) : null}

        {status === 'loading' ? (
          <span className="text-xs text-muted-foreground">Checking session...</span>
        ) : status === 'authenticated' && user ? (
          <div className="flex items-center gap-2">
            <span className="hidden max-w-44 truncate text-xs text-muted-foreground sm:inline">
              {user.email}
            </span>
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => {
                void signOut()
              }}
            >
              <LogOut className="size-3.5" aria-hidden="true" />
              <span>Sign Out</span>
            </Button>
          </div>
        ) : (
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={onOpenAuthModal}
            title={
              isConfigured
                ? 'Sign in or create an account'
                : 'Configure Supabase Auth environment variables'
            }
          >
            <LogIn className="size-3.5" aria-hidden="true" />
            <span>Sign In</span>
          </Button>
        )}
      </div>
    </header>
  )
}
