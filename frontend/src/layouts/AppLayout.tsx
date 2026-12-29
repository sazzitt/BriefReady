import { useState, type ReactNode } from 'react'
import { AppHeader } from '@/components/shared/AppHeader'
import { AppSidebar } from '@/components/shared/AppSidebar'
import { AuthModal } from '@/components/shared/AuthModal'
import { cn } from '@/lib/utils'
import type { WorkspaceMetrics, WorkspaceSectionId } from '@/lib/workspace-helpers'
import type { ProjectSummary } from '@/types'

interface AppLayoutProps {
  children: ReactNode
  activeSection: WorkspaceSectionId
  onSelectSection: (section: WorkspaceSectionId) => void
  metrics: WorkspaceMetrics
  projects: ProjectSummary[]
  activeProject?: ProjectSummary | null
  searchQuery: string
  onSearchQueryChange: (value: string) => void
  isClaiming?: boolean
  onSelectProject: (projectId: string) => void
  onNewProject: () => void
  onDeleteProject: (projectId: string) => void
  onClaimProject: () => void
  onReturnToLanding?: () => void
}

const SECTION_MAX_WIDTH: Record<WorkspaceSectionId, string> = {
  'request-input': 'max-w-3xl',
  'results-dashboard': 'max-w-7xl',
  'project-brief': 'max-w-6xl',
  'deliverables-checklist': 'max-w-7xl',
  'clarification-questions': 'max-w-5xl',
}

export function AppLayout({
  children,
  activeSection,
  onSelectSection,
  metrics,
  projects,
  activeProject = null,
  searchQuery,
  onSearchQueryChange,
  isClaiming = false,
  onSelectProject,
  onNewProject,
  onDeleteProject,
  onClaimProject,
  onReturnToLanding,
}: AppLayoutProps) {
  const [isMobileNavOpen, setIsMobileNavOpen] = useState(false)
  const [isSidebarCollapsed, setIsSidebarCollapsed] = useState(false)
  const [isAuthModalOpen, setIsAuthModalOpen] = useState(false)

  return (
    <div className="flex min-h-screen w-full overflow-x-clip bg-cream paper-grain text-ink">
      <AppSidebar
        isMobileOpen={isMobileNavOpen}
        isCollapsed={isSidebarCollapsed}
        onCloseMobile={() => setIsMobileNavOpen(false)}
        activeSection={activeSection}
        onSelectSection={onSelectSection}
        metrics={metrics}
        projects={projects}
        searchQuery={searchQuery}
        activeProjectId={activeProject?.id ?? null}
        onSelectProject={onSelectProject}
        onNewProject={onNewProject}
        onDeleteProject={onDeleteProject}
        onOpenAuthModal={() => setIsAuthModalOpen(true)}
      />

      <div className="flex min-w-0 flex-1 flex-col">
        <AppHeader
          isMobileNavOpen={isMobileNavOpen}
          isSidebarCollapsed={isSidebarCollapsed}
          activeSection={activeSection}
          onOpenMobileNav={() => setIsMobileNavOpen(true)}
          onToggleSidebarCollapse={() => setIsSidebarCollapsed((prev) => !prev)}
          searchQuery={searchQuery}
          onSearchQueryChange={onSearchQueryChange}
          activeProject={activeProject}
          isClaiming={isClaiming}
          onClaimProject={onClaimProject}
          onOpenAuthModal={() => setIsAuthModalOpen(true)}
          onReturnToLanding={onReturnToLanding}
        />

        <main className="min-w-0 flex-1 px-3 pb-8 pt-4 sm:px-5 lg:px-8 lg:pt-5">
          <div className={cn('mx-auto w-full min-w-0', SECTION_MAX_WIDTH[activeSection])}>
            {children}
          </div>
        </main>
      </div>

      <AuthModal isOpen={isAuthModalOpen} onClose={() => setIsAuthModalOpen(false)} />
    </div>
  )
}
