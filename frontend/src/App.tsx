import { useState } from 'react'
import { Loader2 } from 'lucide-react'
import { EmptyWorkspaceState } from '@/components/shared/EmptyWorkspaceState'
import { WorkspaceNotice } from '@/components/shared/WorkspaceNotice'
import { ClarificationQuestionsView } from '@/features/clarification-questions/ClarificationQuestionsView'
import { DeliverablesChecklistView } from '@/features/deliverables-checklist/DeliverablesChecklistView'
import { ProjectBriefView } from '@/features/project-brief/ProjectBriefView'
import { RequestInputView } from '@/features/request-input/RequestInputView'
import { ResultsDashboardView } from '@/features/results-dashboard/ResultsDashboardView'
import { useAuth } from '@/hooks/useAuth'
import { useProjectWorkspace } from '@/hooks/useProjectWorkspace'
import { AppLayout } from '@/layouts/AppLayout'

export function App() {
  const { error: authError, clearError: clearAuthError } = useAuth()
  const [searchQuery, setSearchQuery] = useState('')
  const {
    projects,
    activeWorkspace,
    activeSection,
    metrics,
    isLoadingWorkspace,
    isGenerating,
    isSavingBrief,
    isRegeneratingBrief,
    isClaiming,
    mutatingIds,
    errorMessage,
    infoMessage,
    setActiveSection,
    startNewProject,
    loadWorkspace,
    submitNewRequest,
    regenerateExistingProject,
    deleteProjectById,
    answerClarificationItem,
    saveBriefEdits,
    regenerateBriefFromClarifications,
    toggleDeliverableItem,
    claimCurrentAnonymousProject,
    dismissMessages,
  } = useProjectWorkspace()

  function renderActiveSection() {
    if (isLoadingWorkspace) {
      return (
        <section className="flex items-center justify-center gap-3 rounded-[14px] border border-outline bg-ivory p-10 text-[14px] text-ink-muted">
          <Loader2 className="size-4 animate-spin text-champagne" aria-hidden="true" />
          <span>Loading project workspace...</span>
        </section>
      )
    }

    if (activeSection === 'request-input') {
      return (
        <RequestInputView
          key={activeWorkspace?.project.id ?? 'new'}
          activeProjectId={activeWorkspace?.project.id ?? null}
          initialText={activeWorkspace?.project.original_text ?? ''}
          initialContext={activeWorkspace?.project.project_context ?? null}
          isGenerating={isGenerating}
          onSubmitNew={submitNewRequest}
          onRegenerateExisting={regenerateExistingProject}
        />
      )
    }

    if (!activeWorkspace) {
      return (
        <EmptyWorkspaceState
          title="No project selected yet"
          description="Submit a client request or choose an existing project from the sidebar to inspect requirements, briefs, and deliverables."
          onGoToRequest={() => setActiveSection('request-input')}
        />
      )
    }

    switch (activeSection) {
      case 'results-dashboard':
        return activeWorkspace.current_analysis_run ? (
          <ResultsDashboardView
            workspace={activeWorkspace}
            metrics={metrics}
            projects={projects}
            searchQuery={searchQuery}
            onSelectProject={(projectId) => {
              void loadWorkspace(projectId, 'results-dashboard')
            }}
            onNewProject={startNewProject}
            onNavigateToClarifications={() =>
              setActiveSection('clarification-questions')
            }
            onNavigateToBrief={() => setActiveSection('project-brief')}
            onNavigateToRequest={() => setActiveSection('request-input')}
          />
        ) : (
          <EmptyWorkspaceState
            title="No analysis run available"
            description="Run the BriefReady analyzer on this project's request text to classify requirements."
            onGoToRequest={() => setActiveSection('request-input')}
          />
        )

      case 'project-brief':
        return activeWorkspace.current_brief ? (
          <ProjectBriefView
            key={activeWorkspace.current_brief.id}
            persistedBrief={activeWorkspace.current_brief}
            projectTitle={activeWorkspace.project.title}
            isSaving={isSavingBrief}
            isRegenerating={isRegeneratingBrief}
            onSaveEdits={saveBriefEdits}
            onRegenerate={regenerateBriefFromClarifications}
          />
        ) : (
          <EmptyWorkspaceState
            title="No project brief generated yet"
            description="Analyze a client request first to generate an editable ProjectBrief."
            onGoToRequest={() => setActiveSection('request-input')}
          />
        )

      case 'deliverables-checklist':
        return (
          <DeliverablesChecklistView
            deliverables={activeWorkspace.deliverables}
            projectTitle={activeWorkspace.project.title}
            mutatingIds={mutatingIds}
            onToggleCompleted={toggleDeliverableItem}
          />
        )

      case 'clarification-questions':
        return (
          <ClarificationQuestionsView
            questions={activeWorkspace.clarifications}
            projectTitle={activeWorkspace.project.title}
            mutatingIds={mutatingIds}
            isRegeneratingBrief={isRegeneratingBrief}
            onSaveAnswer={answerClarificationItem}
            onRegenerateBrief={regenerateBriefFromClarifications}
          />
        )
    }
  }

  return (
    <AppLayout
      activeSection={activeSection}
      onSelectSection={setActiveSection}
      metrics={metrics}
      projects={projects}
      activeProject={activeWorkspace?.project ?? null}
      searchQuery={searchQuery}
      onSearchQueryChange={setSearchQuery}
      isClaiming={isClaiming}
      onSelectProject={(projectId) => {
        void loadWorkspace(projectId, 'results-dashboard')
      }}
      onNewProject={startNewProject}
      onDeleteProject={(projectId) => {
        void deleteProjectById(projectId)
      }}
      onClaimProject={() => {
        void claimCurrentAnonymousProject()
      }}
    >
      <div className="space-y-5">
        {authError ? (
          <WorkspaceNotice
            variant="error"
            message={authError}
            onDismiss={clearAuthError}
          />
        ) : null}
        {errorMessage ? (
          <WorkspaceNotice
            variant="error"
            message={errorMessage}
            onDismiss={dismissMessages}
          />
        ) : null}
        {infoMessage ? (
          <WorkspaceNotice
            variant="info"
            message={infoMessage}
            onDismiss={dismissMessages}
          />
        ) : null}

        {renderActiveSection()}
      </div>
    </AppLayout>
  )
}

export default App
