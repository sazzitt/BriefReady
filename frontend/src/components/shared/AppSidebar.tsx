import { useState } from 'react'
import {
  CheckSquare,
  FileCheck2,
  FileText,
  HelpCircle,
  LayoutDashboard,
  LogIn,
  LogOut,
  Plus,
  Trash2,
  X,
} from 'lucide-react'
import { BrandMark } from '@/components/shared/BrandMark'
import { useAuth } from '@/hooks/useAuth'
import { cn } from '@/lib/utils'
import type { WorkspaceMetrics, WorkspaceSectionId } from '@/lib/workspace-helpers'
import type { ProjectStatus, ProjectSummary } from '@/types'

interface NavItem {
  id: WorkspaceSectionId
  label: string
  icon: typeof FileText
}

const NAV_ITEMS: NavItem[] = [
  { id: 'request-input', label: 'Project Request', icon: FileText },
  { id: 'results-dashboard', label: 'Results Dashboard', icon: LayoutDashboard },
  { id: 'project-brief', label: 'Project Brief', icon: FileCheck2 },
  { id: 'deliverables-checklist', label: 'Deliverables Checklist', icon: CheckSquare },
  { id: 'clarification-questions', label: 'Clarification Questions', icon: HelpCircle },
]

interface AppSidebarProps {
  isMobileOpen?: boolean
  isCollapsed?: boolean
  onCloseMobile?: () => void
  activeSection: WorkspaceSectionId
  onSelectSection: (section: WorkspaceSectionId) => void
  metrics?: WorkspaceMetrics
  projects?: ProjectSummary[]
  searchQuery?: string
  activeProjectId?: string | null
  onSelectProject?: (projectId: string) => void
  onNewProject?: () => void
  onDeleteProject?: (projectId: string) => void
  onOpenAuthModal: () => void
}

function getStatusDotClass(status: ProjectStatus): string {
  switch (status) {
    case 'BRIEF_READY':
      return 'bg-olive'
    case 'IN_CLARIFICATION':
      return 'bg-terracotta'
    case 'ARCHIVED':
      return 'bg-sidebar-muted'
    default:
      return 'bg-champagne'
  }
}

function getUserInitials(email: string | undefined, fullName?: string): string {
  const source = fullName?.trim() || email?.trim() || 'BR'
  const parts = source.split(/[\s@._-]+/).filter(Boolean)
  if (parts.length >= 2) {
    return `${parts[0][0]}${parts[1][0]}`.toUpperCase()
  }
  return source.slice(0, 2).toUpperCase()
}

function SidebarContent({
  isCollapsed = false,
  onCloseMobile,
  activeSection,
  onSelectSection,
  metrics,
  projects = [],
  searchQuery = '',
  activeProjectId,
  onSelectProject,
  onNewProject,
  onDeleteProject,
  onOpenAuthModal,
}: Omit<AppSidebarProps, 'isMobileOpen'>) {
  const { status, user, signOut } = useAuth()
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null)

  const trimmedQuery = searchQuery.trim().toLowerCase()
  const filteredProjects = trimmedQuery
    ? projects.filter(
        (p) =>
          p.title.toLowerCase().includes(trimmedQuery) ||
          p.original_text.toLowerCase().includes(trimmedQuery),
      )
    : projects

  function handleNavClick(sectionId: WorkspaceSectionId) {
    onSelectSection(sectionId)
    onCloseMobile?.()
  }

  return (
    <div className="flex h-full flex-col justify-between border-r border-white/[0.06] bg-sidebar text-sidebar-foreground">
      <div className="flex min-h-0 flex-1 flex-col gap-6 p-4">
        {/* Brand */}
        <div
          className={cn(
            'flex items-center pt-1',
            isCollapsed ? 'justify-center' : 'justify-between px-1',
          )}
        >
          <button
            type="button"
            onClick={() => handleNavClick('request-input')}
            className="flex items-center gap-2.5 rounded-[6px] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-champagne"
          >
            <BrandMark size="sm" />
            {!isCollapsed ? (
              <span className="text-[17px] font-semibold tracking-[-0.025em] text-cream">
                BriefReady
              </span>
            ) : null}
          </button>
          {onCloseMobile ? (
            <button
              type="button"
              onClick={onCloseMobile}
              aria-label="Close navigation"
              className="inline-flex size-8 items-center justify-center rounded-full text-sidebar-muted transition-colors hover:bg-white/[0.06] hover:text-cream lg:hidden"
            >
              <X className="size-4" aria-hidden="true" />
            </button>
          ) : null}
        </div>

        {/* Primary Navigation */}
        <nav aria-label="Workspace navigation" className="flex flex-col gap-1">
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon
            const isActive = item.id === activeSection
            const openClarifications =
              item.id === 'clarification-questions' &&
              metrics &&
              metrics.openClarificationsCount > 0
                ? metrics.openClarificationsCount
                : null

            return (
              <button
                key={item.id}
                type="button"
                title={isCollapsed ? item.label : undefined}
                onClick={() => handleNavClick(item.id)}
                aria-current={isActive ? 'page' : undefined}
                className={cn(
                  'relative flex items-center rounded-[12px] border text-left transition-colors duration-150',
                  isCollapsed
                    ? 'justify-center px-2 py-2.5'
                    : 'justify-between gap-2 px-3 py-2.5',
                  isActive
                    ? 'border-champagne/35 bg-white/[0.08] text-cream shadow-[inset_0_1px_0_rgba(197,174,131,0.18)]'
                    : 'border-transparent text-sidebar-muted hover:bg-white/[0.05] hover:text-cream',
                )}
              >
                {isActive ? (
                  <span
                    className="absolute top-1/2 left-1 h-4 w-[2px] -translate-y-1/2 rounded-full bg-champagne"
                    aria-hidden="true"
                  />
                ) : null}
                <span className="flex min-w-0 items-center gap-2.5">
                  <Icon
                    className={cn(
                      'size-[18px] shrink-0',
                      isActive ? 'text-champagne' : 'text-current',
                    )}
                    aria-hidden="true"
                  />
                  {!isCollapsed ? (
                    <span className="truncate text-[13px] font-medium leading-[18px]">
                      {item.label}
                    </span>
                  ) : null}
                </span>

                {!isCollapsed && openClarifications !== null ? (
                  <span className="inline-flex h-5 min-w-[20px] shrink-0 items-center justify-center rounded-full bg-champagne px-1.5 font-mono text-[12px] font-medium text-ink tabular-nums">
                    {openClarifications}
                  </span>
                ) : null}
              </button>
            )
          })}
        </nav>

        {/* Saved Projects Section */}
        {!isCollapsed ? (
          <div className="flex min-h-0 flex-1 flex-col gap-2.5 border-t border-white/[0.06] pt-4">
            <div className="flex items-center justify-between px-1">
              <span className="text-[11px] font-medium tracking-[0.06em] text-sidebar-muted uppercase">
                Projects
              </span>
              {onNewProject ? (
                <button
                  type="button"
                  onClick={() => {
                    onNewProject()
                    onCloseMobile?.()
                  }}
                  aria-label="New project"
                  className="inline-flex items-center gap-1 rounded-full border border-white/[0.08] px-2.5 py-1 text-[12px] font-medium text-sidebar-muted transition-colors hover:border-champagne/35 hover:bg-white/[0.06] hover:text-cream"
                >
                  <Plus className="size-3.5" aria-hidden="true" />
                  <span>New</span>
                </button>
              ) : null}
            </div>

            <ul className="flex-1 space-y-1 overflow-y-auto pr-0.5">
              {filteredProjects.map((project) => {
                const isSelected = project.id === activeProjectId
                const isConfirming = confirmDeleteId === project.id

                return (
                  <li
                    key={project.id}
                    className={cn(
                      'group flex items-center justify-between gap-1 rounded-[12px] border transition-colors',
                      isSelected
                        ? 'border-champagne/30 bg-white/[0.07] text-cream'
                        : 'border-transparent text-sidebar-muted hover:bg-white/[0.05] hover:text-cream',
                    )}
                  >
                    <button
                      type="button"
                      onClick={() => {
                        setConfirmDeleteId(null)
                        onSelectProject?.(project.id)
                        onCloseMobile?.()
                      }}
                      className="flex min-w-0 flex-1 items-center gap-2.5 px-3 py-2 text-left"
                    >
                      <span
                        className={cn(
                          'size-2 shrink-0 rounded-full',
                          getStatusDotClass(project.status),
                        )}
                        aria-hidden="true"
                      />
                      <span className="truncate text-[13px] leading-[18px]">
                        {project.title}
                      </span>
                    </button>

                    {onDeleteProject ? (
                      isConfirming ? (
                        <button
                          type="button"
                          onClick={() => {
                            setConfirmDeleteId(null)
                            onDeleteProject(project.id)
                          }}
                          onMouseLeave={() => setConfirmDeleteId(null)}
                          className="mr-1.5 shrink-0 rounded-full bg-crimson px-2.5 py-0.5 text-[11px] font-medium text-ivory transition-colors hover:bg-crimson/90"
                        >
                          Confirm
                        </button>
                      ) : (
                        <button
                          type="button"
                          aria-label={`Delete ${project.title}`}
                          onClick={() => setConfirmDeleteId(project.id)}
                          className="mr-1.5 rounded-full p-1 text-sidebar-muted opacity-0 transition-opacity group-hover:opacity-100 hover:bg-crimson/20 hover:text-ivory focus:opacity-100"
                        >
                          <Trash2 className="size-3.5" aria-hidden="true" />
                        </button>
                      )
                    ) : null}
                  </li>
                )
              })}

              {filteredProjects.length === 0 ? (
                <li className="px-3 py-2 text-[12px] text-sidebar-muted">
                  {trimmedQuery ? 'No matching projects.' : 'No saved projects yet.'}
                </li>
              ) : null}
            </ul>
          </div>
        ) : (
          <div className="flex-1" />
        )}
      </div>

      {/* Bottom Account / Auth Card */}
      <div className="border-t border-white/[0.06] p-4">
        {status === 'authenticated' && user ? (
          <div
            className={cn(
              'flex items-center rounded-[14px] border border-white/[0.1] bg-white/[0.05] transition-colors hover:border-champagne/35',
              isCollapsed ? 'justify-center p-2' : 'justify-between gap-2 px-2.5 py-2',
            )}
          >
            <div className="flex min-w-0 items-center gap-2.5">
              <div className="flex size-8 shrink-0 items-center justify-center rounded-full bg-champagne text-[12px] font-semibold text-ink">
                {getUserInitials(
                  user.email,
                  typeof user.user_metadata?.full_name === 'string'
                    ? user.user_metadata.full_name
                    : undefined,
                )}
              </div>
              {!isCollapsed ? (
                <div className="flex min-w-0 flex-col">
                  <span className="truncate text-[13px] font-medium text-cream">
                    {typeof user.user_metadata?.full_name === 'string' &&
                    user.user_metadata.full_name.trim()
                      ? user.user_metadata.full_name
                      : 'Signed-in Account'}
                  </span>
                  <span className="truncate text-[11px] text-sidebar-muted">
                    {user.email}
                  </span>
                </div>
              ) : null}
            </div>
            {!isCollapsed ? (
              <button
                type="button"
                onClick={() => {
                  void signOut()
                }}
                aria-label="Sign out"
                title="Sign out"
                className="inline-flex size-7 shrink-0 items-center justify-center rounded-full text-sidebar-muted transition-colors hover:bg-white/[0.08] hover:text-cream"
              >
                <LogOut className="size-3.5" aria-hidden="true" />
              </button>
            ) : null}
          </div>
        ) : (
          <button
            type="button"
            onClick={() => {
              onOpenAuthModal()
              onCloseMobile?.()
            }}
            className={cn(
              'flex w-full items-center rounded-[14px] border border-white/[0.1] bg-white/[0.05] text-left transition-colors hover:border-champagne/35 hover:bg-white/[0.08]',
              isCollapsed ? 'justify-center p-2' : 'gap-2.5 px-2.5 py-2',
            )}
          >
            <div className="flex size-8 shrink-0 items-center justify-center rounded-full bg-champagne/20 text-champagne">
              <LogIn className="size-4" aria-hidden="true" />
            </div>
            {!isCollapsed ? (
              <div className="flex min-w-0 flex-col">
                <span className="truncate text-[13px] font-medium text-cream">
                  Sign In
                </span>
                <span className="truncate text-[11px] text-sidebar-muted">
                  Anonymous session active
                </span>
              </div>
            ) : null}
          </button>
        )}
      </div>
    </div>
  )
}

export function AppSidebar({
  isMobileOpen = false,
  isCollapsed = false,
  onCloseMobile,
  ...rest
}: AppSidebarProps) {
  return (
    <>
      <aside
        className={cn(
          'hidden shrink-0 transition-[width] duration-200 lg:block',
          isCollapsed ? 'w-20' : 'w-64',
        )}
      >
        <div className="sticky top-0 h-screen">
          <SidebarContent isCollapsed={isCollapsed} {...rest} />
        </div>
      </aside>

      {isMobileOpen ? (
        <div
          className="fixed inset-0 z-50 flex lg:hidden"
          role="dialog"
          aria-modal="true"
          aria-label="Mobile workspace navigation"
        >
          <div
            className="fixed inset-0 bg-primary/40 backdrop-blur-sm"
            onClick={onCloseMobile}
            aria-hidden="true"
          />
          <aside className="relative z-10 h-full w-72 max-w-[85vw] shadow-xl">
            <SidebarContent onCloseMobile={onCloseMobile} {...rest} />
          </aside>
        </div>
      ) : null}
    </>
  )
}
