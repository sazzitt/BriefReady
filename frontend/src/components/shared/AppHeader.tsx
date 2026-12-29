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
    <div className="pointer-events-none sticky top-0 z-20 shrink-0 px-3 pt-3 sm:px-5 lg:px-8">
      <header className="pointer-events-auto flex h-14 items-center justify-between gap-2 rounded-full border border-white/75 bg-ivory/78 px-2.5 pl-3 shadow-[0_10px_28px_rgba(23,23,23,0.07),0_2px_6px_rgba(23,23,23,0.04)] backdrop-blur-xl sm:gap-3 sm:px-3.5">
        <div className="flex min-w-0 items-center gap-1.5 sm:gap-2.5">
          <button
            type="button"
            onClick={onOpenMobileNav}
            aria-label="Open navigation menu"
            aria-expanded={isMobileNavOpen}
            className="inline-flex size-9 shrink-0 items-center justify-center rounded-full border border-outline/85 bg-ivory/90 text-ink-muted transition-colors hover:border-champagne/60 hover:bg-ivory hover:text-ink lg:hidden"
          >
            <Menu className="size-[18px]" aria-hidden="true" />
          </button>

          <button
            type="button"
            onClick={onToggleSidebarCollapse}
            aria-label={isSidebarCollapsed ? 'Expand sidebar' : 'Collapse sidebar'}
            className="hidden size-8 shrink-0 items-center justify-center rounded-full text-ink-muted transition-colors hover:bg-cream-low/90 hover:text-ink lg:inline-flex"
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
              className="inline-flex h-8 shrink-0 items-center gap-1.5 rounded-full border border-outline/85 bg-ivory/90 px-2 text-[12px] font-medium text-ink-muted transition-colors hover:border-champagne/60 hover:bg-champagne-soft hover:text-ink sm:px-2.5"
            >
              <Home className="size-3.5 shrink-0" aria-hidden="true" />
              <span className="hidden xl:inline">Home</span>
            </button>
          ) : null}

          <nav aria-label="Breadcrumb" className="flex min-w-0 items-center gap-2">
            <span className="hidden shrink-0 text-[13px] font-medium text-ink-muted sm:inline">
              Project Workspace
            </span>
            <span className="hidden shrink-0 text-ink-muted/50 sm:inline" aria-hidden="true">
              /
            </span>
            <span className="truncate text-[14px] font-medium tracking-[-0.1px] text-ink sm:text-[15px]">
              {activeProject ? activeProject.title : SECTION_TITLES[activeSection]}
            </span>
            {activeProject ? (
              <span className="hidden shrink-0 rounded-full border border-champagne/60 bg-champagne-soft px-2.5 py-0.5 text-[11px] font-medium text-ink sm:inline-flex">
                {activeProject.status}
              </span>
            ) : null}
          </nav>
        </div>

        <div className="flex shrink-0 items-center gap-1.5 sm:gap-2">
          <label className="relative hidden w-44 items-center md:flex xl:w-60">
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
              className="w-full rounded-full border border-outline/80 bg-ivory-high/85 py-1.5 pr-3.5 pl-9 text-[13px] text-ink placeholder:text-ink-muted/70 transition-colors focus:border-champagne focus:outline-none focus:ring-2 focus:ring-champagne/25"
            />
          </label>

          {showClaimAction ? (
            <button
              type="button"
              disabled={isClaiming}
              onClick={onClaimProject}
              className="inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-full border border-champagne/70 bg-champagne-soft px-2.5 py-1.5 text-[12px] font-medium text-ink transition-colors hover:border-champagne hover:bg-champagne/30 disabled:opacity-60 sm:px-3.5 sm:text-[13px]"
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
            <span className="whitespace-nowrap px-1.5 text-[12px] text-ink-muted">
              Checking session...
            </span>
          ) : status === 'authenticated' && user ? (
            <div className="flex items-center gap-1.5 sm:gap-2">
              {isDemoSession ? (
                <span className="hidden shrink-0 items-center gap-1 rounded-full border border-champagne/70 bg-champagne-soft px-2.5 py-0.5 text-[11px] font-semibold text-ink sm:inline-flex">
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
                className="inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-full border border-outline/90 bg-ivory/90 px-2.5 py-1.5 text-[12px] font-medium text-ink transition-colors hover:border-champagne/60 hover:bg-ivory sm:px-3.5 sm:text-[13px]"
              >
                <LogOut className="size-3.5" aria-hidden="true" />
                <span>Sign Out</span>
              </button>
            </div>
          ) : (
            <div className="flex items-center gap-1.5 sm:gap-2">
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
                  className="inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-full border border-champagne/40 bg-primary px-2.5 py-1.5 text-[12px] font-medium text-ivory shadow-[0_4px_14px_rgba(23,23,23,0.16)] transition-colors hover:bg-sidebar-surface disabled:opacity-60 sm:px-3.5 sm:text-[13px]"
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
                className="inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-full border border-outline/90 bg-ivory/90 px-2.5 py-1.5 text-[12px] font-medium text-ink transition-colors hover:border-champagne/60 hover:bg-ivory sm:px-3.5 sm:text-[13px]"
              >
                <LogIn className="size-3.5" aria-hidden="true" />
                <span>Sign In</span>
              </button>
            </div>
          )}
        </div>
      </header>
    </div>
  )
}
