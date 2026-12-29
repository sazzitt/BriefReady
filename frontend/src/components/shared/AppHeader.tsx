import { useState } from 'react'
import {
  BookmarkCheck,
  Home,
  Loader2,
  LogIn,
  LogOut,
  Menu,
  PanelLeftClose,
  PanelLeftOpen,
  Search,
  Sparkles,
} from 'lucide-react'
import { useAuth } from '@/hooks/useAuth'
import type { WorkspaceSectionId } from '@/lib/workspace-helpers'
import type { ProjectSummary } from '@/types'

interface AppHeaderProps {
  isMobileNavOpen: boolean
  isSidebarCollapsed: boolean
  activeSection: WorkspaceSectionId
  onOpenMobileNav: () => void
  onToggleSidebarCollapse: () => void
  searchQuery: string
  onSearchQueryChange: (value: string) => void
  activeProject?: ProjectSummary | null
  isClaiming?: boolean
  onClaimProject?: () => void
  onOpenAuthModal: () => void
  onReturnToLanding?: () => void
}

const SECTION_TITLES: Record<WorkspaceSectionId, string> = {
  'request-input': 'Project Request',
  'results-dashboard': 'Results Dashboard',
  'project-brief': 'Project Brief',
  'deliverables-checklist': 'Deliverables Checklist',
  'clarification-questions': 'Clarification Questions',
}

export function AppHeader({
  isMobileNavOpen,
  isSidebarCollapsed,
  activeSection,
  onOpenMobileNav,
  onToggleSidebarCollapse,
  searchQuery,
  onSearchQueryChange,
  activeProject = null,
  isClaiming = false,
  onClaimProject,
  onOpenAuthModal,
  onReturnToLanding,
}: AppHeaderProps) {
  const {
    status,
    user,
    isDemoSession,
    isSigningInAsJudge,
    signInAsJudge,
    signOut,
    isConfigured,
  } = useAuth()
  const [signingInJudge, setSigningInJudge] = useState(false)
  const showClaimAction =
    Boolean(activeProject?.is_anonymous) &&
    status === 'authenticated' &&
    Boolean(onClaimProject)

  return (
    <header className="sticky top-0 z-20 flex h-16 shrink-0 items-center justify-between gap-2 border-b border-outline bg-ivory/80 px-3 backdrop-blur-md sm:gap-4 sm:px-4 lg:px-8">
      <div className="flex min-w-0 items-center gap-2.5">
        <button
          type="button"
          onClick={onOpenMobileNav}
          aria-label="Open navigation menu"
          aria-expanded={isMobileNavOpen}
          className="inline-flex size-9 items-center justify-center rounded-[8px] border border-outline bg-ivory text-ink-muted transition-colors hover:text-ink lg:hidden"
        >
          <Menu className="size-[18px]" aria-hidden="true" />
        </button>

        <button
          type="button"
          onClick={onToggleSidebarCollapse}
          aria-label={isSidebarCollapsed ? 'Expand sidebar' : 'Collapse sidebar'}
          className="hidden size-8 items-center justify-center rounded-[8px] text-ink-muted transition-colors hover:bg-cream-low hover:text-ink lg:inline-flex"
        >
          {isSidebarCollapsed ? (
            <PanelLeftOpen className="size-[18px]" aria-hidden="true" />
          ) : (
            <PanelLeftClose className="size-[18px]" aria-hidden="true" />
          )}
        </button>

        {onReturnToLanding ? (
          <button
            type="button"
            onClick={onReturnToLanding}
            aria-label="Back to landing page"
            title="Back to landing page"
            className="inline-flex h-8 shrink-0 items-center gap-1.5 rounded-[8px] border border-outline bg-ivory px-2 text-[12px] font-medium text-ink-muted transition-colors hover:border-champagne hover:bg-champagne-soft hover:text-ink sm:px-2.5"
          >
            <Home className="size-3.5 shrink-0" aria-hidden="true" />
            <span className="hidden xl:inline">Home</span>
          </button>
        ) : null}

        <nav aria-label="Breadcrumb" className="flex min-w-0 items-center gap-2">
          <span className="hidden text-[13px] font-medium text-ink-muted sm:inline">
            Project Workspace
          </span>
          <span className="hidden text-ink-muted/50 sm:inline" aria-hidden="true">
            /
          </span>
          <span className="truncate text-[15px] font-medium tracking-[-0.1px] text-ink">
            {activeProject ? activeProject.title : SECTION_TITLES[activeSection]}
          </span>
          {activeProject ? (
            <span className="hidden rounded-[6px] border border-champagne/60 bg-champagne-soft px-2 py-0.5 text-[11px] font-medium text-ink sm:inline-flex">
              {activeProject.status}
            </span>
          ) : null}
        </nav>
      </div>

      <div className="flex shrink-0 items-center gap-2 sm:gap-2.5">
        <label className="relative hidden w-60 items-center md:flex">
          <Search
            className="pointer-events-none absolute left-3 size-4 text-ink-muted"
            aria-hidden="true"
          />
          <input
            type="search"
            value={searchQuery}
            onChange={(e) => onSearchQueryChange(e.target.value)}
            placeholder="Search projects, specs..."
            aria-label="Search projects and specifications"
            className="w-full rounded-[8px] border border-outline bg-ivory/90 py-1.5 pr-3 pl-9 text-[13px] text-ink placeholder:text-ink-muted/70 transition-colors focus:border-primary focus:outline-none focus:ring-1 focus:ring-primary"
          />
        </label>

        {showClaimAction ? (
          <button
            type="button"
            disabled={isClaiming}
            onClick={onClaimProject}
            className="inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-[8px] border border-champagne bg-champagne-soft px-2.5 py-1.5 text-[12px] font-medium text-ink transition-colors hover:bg-champagne/30 disabled:opacity-60 sm:px-3 sm:text-[13px]"
          >
            {isClaiming ? (
              <Loader2 className="size-3.5 animate-spin" aria-hidden="true" />
            ) : (
              <BookmarkCheck className="size-3.5 text-primary" aria-hidden="true" />
            )}
            <span className="sm:hidden">Claim</span>
            <span className="hidden sm:inline">Claim Project</span>
          </button>
        ) : null}

        {status === 'loading' ? (
          <span className="text-[12px] text-ink-muted">Checking session...</span>
        ) : status === 'authenticated' && user ? (
          <div className="flex items-center gap-2">
            {isDemoSession ? (
              <span className="hidden items-center gap-1 rounded-[6px] border border-champagne bg-champagne-soft px-2 py-0.5 text-[11px] font-semibold text-ink sm:inline-flex">
                <Sparkles className="size-3 text-terracotta" aria-hidden="true" />
                Judge Demo
              </span>
            ) : null}
            <span className="hidden max-w-40 truncate text-[12px] text-ink-muted sm:inline">
              {user.email}
            </span>
            <button
              type="button"
              onClick={() => {
                void signOut()
              }}
              className="inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-[8px] border border-outline bg-ivory/90 px-2.5 py-1.5 text-[12px] font-medium text-ink transition-colors hover:bg-cream-low sm:px-3 sm:text-[13px]"
            >
              <LogOut className="size-3.5" aria-hidden="true" />
              <span>Sign Out</span>
            </button>
          </div>
        ) : (
          <div className="flex items-center gap-2">
            {isConfigured ? (
              <button
                type="button"
                disabled={signingInJudge || isSigningInAsJudge}
                onClick={() => {
                  setSigningInJudge(true)
                  void signInAsJudge().finally(() => {
                    setSigningInJudge(false)
                  })
                }}
                className="inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-[8px] border border-champagne bg-primary px-2.5 py-1.5 text-[12px] font-medium text-ivory transition-colors hover:bg-sidebar-surface disabled:opacity-60 sm:px-3 sm:text-[13px]"
              >
                {signingInJudge || isSigningInAsJudge ? (
                  <Loader2 className="size-3.5 animate-spin text-champagne" aria-hidden="true" />
                ) : (
                  <Sparkles className="size-3.5 text-champagne" aria-hidden="true" />
                )}
                <span className="sm:hidden">
                  {signingInJudge || isSigningInAsJudge ? 'Signing in...' : 'Judge Demo'}
                </span>
                <span className="hidden sm:inline">
                  {signingInJudge || isSigningInAsJudge
                    ? 'Signing in as Judge...'
                    : 'Continue as Judge — One Click'}
                </span>
              </button>
            ) : null}
            <button
              type="button"
              onClick={onOpenAuthModal}
              title={
                isConfigured
                  ? 'Sign in or create an account'
                  : 'Configure Supabase Auth environment variables'
              }
              className="inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-[8px] border border-outline bg-ivory/90 px-2.5 py-1.5 text-[12px] font-medium text-ink transition-colors hover:bg-cream-low sm:px-3 sm:text-[13px]"
            >
              <LogIn className="size-3.5" aria-hidden="true" />
              <span>Sign In</span>
            </button>
          </div>
        )}
      </div>
    </header>
  )
}
