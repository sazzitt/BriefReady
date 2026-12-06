import { useState, type ReactNode } from 'react'
import { AppHeader } from '@/components/shared/AppHeader'
import { AppSidebar } from '@/components/shared/AppSidebar'
import { AuthModal } from '@/components/shared/AuthModal'
import type { WorkspaceMetrics, WorkspaceSectionId } from '@/lib/workspace-helpers'
import type { ProjectSummary } from '@/types'

interface AppLayoutProps {
  children: ReactNode
  activeSection: WorkspaceSectionId
  onSelectSection: (section: WorkspaceSectionId) => void
  metrics: WorkspaceMetrics
  projects: ProjectSummary[]
  activeProject?: ProjectSummary | null
  isClaiming?: boolean
  onSelectProject: (projectId: string) => void
  onNewProject: () => void
  onDeleteProject: (projectId: string) => void
  onClaimProject: () => void
}

export function AppLayout({
  children,
  activeSection,
  onSelectSection,
  metrics,
  projects,
  activeProject = null,
  isClaiming = false,
  onSelectProject,
  onNewProject,
  onDeleteProject,
  onClaimProject,
}: AppLayoutProps) {
  const [isMobileNavOpen, setIsMobileNavOpen] = useState(false)
  const [isAuthModalOpen, setIsAuthModalOpen] = useState(false)

  return (
    <div className="flex min-h-screen w-full overflow-x-clip bg-muted/30 text-foreground">
      <AppSidebar
        isMobileOpen={isMobileNavOpen}
        onCloseMobile={() => setIsMobileNavOpen(false)}
        activeSection={activeSection}
        onSelectSection={onSelectSection}
        metrics={metrics}
        projects={projects}
        activeProjectId={activeProject?.id ?? null}
        onSelectProject={onSelectProject}
        onNewProject={onNewProject}
        onDeleteProject={onDeleteProject}
      />

      <div className="flex min-w-0 flex-1 flex-col">
        <AppHeader
          isMobileNavOpen={isMobileNavOpen}
          onOpenMobileNav={() => setIsMobileNavOpen(true)}
          activeProject={activeProject}
          isClaiming={isClaiming}
          onClaimProject={onClaimProject}
          onOpenAuthModal={() => setIsAuthModalOpen(true)}
        />

        <main className="flex-1 px-4 py-6 sm:px-6 sm:py-8 lg:px-8">
          <div className="mx-auto w-full max-w-4xl">{children}</div>
        </main>
      </div>

      <AuthModal isOpen={isAuthModalOpen} onClose={() => setIsAuthModalOpen(false)} />
    </div>
  )
}
