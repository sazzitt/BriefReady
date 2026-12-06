import {
  CheckSquare,
  FileCheck2,
  FileText,
  FolderOpen,
  HelpCircle,
  LayoutDashboard,
  ListChecks,
  Plus,
  Trash2,
  X,
} from 'lucide-react'
import { Button } from '@/components/ui/button'
import { cn } from '@/lib/utils'
import type { WorkspaceMetrics, WorkspaceSectionId } from '@/lib/workspace-helpers'
import type { ProjectSummary } from '@/types'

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
  onCloseMobile?: () => void
  activeSection: WorkspaceSectionId
  onSelectSection: (section: WorkspaceSectionId) => void
  metrics?: WorkspaceMetrics
  projects?: ProjectSummary[]
  activeProjectId?: string | null
  onSelectProject?: (projectId: string) => void
  onNewProject?: () => void
  onDeleteProject?: (projectId: string) => void
}

function getSectionBadge(id: WorkspaceSectionId, metrics?: WorkspaceMetrics): string | null {
  if (!metrics) {
    return null
  }
  if (id === 'results-dashboard' && metrics.requirementsCount > 0) {
    return String(metrics.requirementsCount)
  }
  if (id === 'clarification-questions' && metrics.openClarificationsCount > 0) {
    return String(metrics.openClarificationsCount)
  }
  if (id === 'deliverables-checklist' && metrics.totalDeliverablesCount > 0) {
    return `${metrics.completedDeliverablesCount}/${metrics.totalDeliverablesCount}`
  }
  return null
}

function SidebarContent({
  onCloseMobile,
  activeSection,
  onSelectSection,
  metrics,
  projects = [],
  activeProjectId,
  onSelectProject,
  onNewProject,
  onDeleteProject,
}: Omit<AppSidebarProps, 'isMobileOpen'>) {
  function handleNavClick(sectionId: WorkspaceSectionId) {
    onSelectSection(sectionId)
    onCloseMobile?.()
  }

  return (
    <div className="flex h-full flex-col bg-sidebar text-sidebar-foreground">
      <div className="flex h-14 shrink-0 items-center justify-between border-b border-sidebar-border px-4">
        <div className="flex items-center gap-2.5">
          <div className="flex size-8 items-center justify-center rounded-lg bg-sidebar-primary text-sidebar-primary-foreground shadow-xs">
            <ListChecks className="size-4" aria-hidden="true" />
          </div>
          <span className="text-base font-semibold tracking-tight">BriefReady</span>
        </div>
        {onCloseMobile ? (
          <Button
            type="button"
            variant="ghost"
            size="icon-sm"
            onClick={onCloseMobile}
            aria-label="Close navigation menu"
            className="md:hidden"
          >
            <X className="size-4" aria-hidden="true" />
          </Button>
        ) : null}
      </div>

      <nav aria-label="Workspace navigation" className="px-3 py-4">
        <ul className="space-y-1">
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon
            const isActive = item.id === activeSection
            const badge = getSectionBadge(item.id, metrics)
            return (
              <li key={item.id}>
                <button
                  type="button"
                  onClick={() => handleNavClick(item.id)}
                  aria-current={isActive ? 'page' : undefined}
                  className={cn(
                    'flex w-full items-center justify-between gap-2 rounded-lg px-3 py-2 text-left text-sm transition-colors',
                    isActive
                      ? 'bg-sidebar-accent font-medium text-sidebar-accent-foreground shadow-2xs ring-1 ring-sidebar-border'
                      : 'text-muted-foreground hover:bg-sidebar-accent/60 hover:text-sidebar-foreground',
                  )}
                >
                  <span className="flex min-w-0 items-center gap-3">
                    <Icon
                      className={cn(
                        'size-4 shrink-0',
                        isActive ? 'text-sidebar-primary' : 'text-muted-foreground',
                      )}
                      aria-hidden="true"
                    />
                    <span className="truncate">{item.label}</span>
                  </span>
                  {badge ? (
                    <span className="rounded-full bg-muted px-1.5 py-0.5 text-[11px] font-medium text-muted-foreground">
                      {badge}
                    </span>
                  ) : null}
                </button>
              </li>
            )
          })}
        </ul>
      </nav>

      <div className="mt-auto flex min-h-0 flex-1 flex-col border-t border-sidebar-border px-3 py-3">
        <div className="flex items-center justify-between px-1 pb-2">
          <span className="text-xs font-semibold tracking-wide text-muted-foreground uppercase">
            Projects
          </span>
          {onNewProject ? (
            <Button
              type="button"
              variant="ghost"
              size="xs"
              onClick={() => {
                onNewProject()
                onCloseMobile?.()
              }}
              aria-label="New project"
            >
              <Plus className="size-3.5" aria-hidden="true" />
              <span>New</span>
            </Button>
          ) : null}
        </div>

        <ul className="flex-1 space-y-1 overflow-y-auto">
          {projects.map((project) => {
            const isSelected = project.id === activeProjectId
            return (
              <li key={project.id} className="group flex items-center gap-1">
                <button
                  type="button"
                  onClick={() => {
                    onSelectProject?.(project.id)
                    onCloseMobile?.()
                  }}
                  className={cn(
                    'flex min-w-0 flex-1 items-center gap-2 rounded-md px-2.5 py-1.5 text-left text-xs transition-colors',
                    isSelected
                      ? 'bg-sidebar-accent font-medium text-sidebar-accent-foreground'
                      : 'text-muted-foreground hover:bg-sidebar-accent/60 hover:text-sidebar-foreground',
                  )}
                >
                  <FolderOpen className="size-3.5 shrink-0" aria-hidden="true" />
                  <span className="truncate">{project.title}</span>
                </button>
                {onDeleteProject ? (
                  <button
                    type="button"
                    aria-label={`Delete ${project.title}`}
                    onClick={() => onDeleteProject(project.id)}
                    className="rounded p-1 text-muted-foreground opacity-0 transition-opacity group-hover:opacity-100 hover:bg-destructive/10 hover:text-destructive focus:opacity-100"
                  >
                    <Trash2 className="size-3.5" aria-hidden="true" />
                  </button>
                ) : null}
              </li>
            )
          })}
          {projects.length === 0 ? (
            <li className="px-2 py-2 text-xs text-muted-foreground">
              No saved projects yet.
            </li>
          ) : null}
        </ul>
      </div>
    </div>
  )
}

export function AppSidebar({
  isMobileOpen = false,
  onCloseMobile,
  ...rest
}: AppSidebarProps) {
  return (
    <>
      <aside className="hidden w-64 shrink-0 border-r border-sidebar-border md:block">
        <div className="sticky top-0 h-screen">
          <SidebarContent {...rest} />
        </div>
      </aside>

      {isMobileOpen ? (
        <div
          className="fixed inset-0 z-50 flex md:hidden"
          role="dialog"
          aria-modal="true"
          aria-label="Mobile workspace navigation"
        >
          <div
            className="fixed inset-0 bg-foreground/20 backdrop-blur-[1px]"
            onClick={onCloseMobile}
            aria-hidden="true"
          />
          <aside className="relative z-10 h-full w-72 max-w-[85vw] border-r border-sidebar-border shadow-lg">
            <SidebarContent onCloseMobile={onCloseMobile} {...rest} />
          </aside>
        </div>
      ) : null}
    </>
  )
}
