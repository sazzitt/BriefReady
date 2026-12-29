import { Suspense, lazy, useCallback, useEffect, useRef, useState, type MouseEvent } from 'react'
import { Loader2 } from 'lucide-react'
import { EmptyWorkspaceState } from '@/components/shared/EmptyWorkspaceState'
import { JudgeDemoBanner } from '@/components/shared/JudgeDemoBanner'
import { WorkspaceNotice } from '@/components/shared/WorkspaceNotice'
import {
  WorkspaceTransitionOverlay,
  type WorkspaceTransitionOrigin,
  type WorkspaceTransitionPhase,
} from '@/components/shared/WorkspaceTransitionOverlay'
import { RequestInputView } from '@/features/request-input/RequestInputView'
import { useAuth } from '@/hooks/useAuth'
import { useBriefVersionHistory } from '@/hooks/useBriefVersionHistory'
import { useProjectClientReview } from '@/hooks/useProjectClientReview'
import { useProjectDocuments } from '@/hooks/useProjectDocuments'
import { useProjectWorkspace } from '@/hooks/useProjectWorkspace'
import { AppLayout } from '@/layouts/AppLayout'
import { isWorkspacePathname, shouldShowLandingPage } from '@/lib/landing-helpers'

const LandingPage = lazy(() =>
  import('@/features/landing/LandingPage').then((mod) => ({
    default: mod.LandingPage,
  })),
)
const ResultsDashboardView = lazy(() =>
  import('@/features/results-dashboard/ResultsDashboardView').then((mod) => ({
    default: mod.ResultsDashboardView,
  })),
)
const ProjectBriefView = lazy(() =>
  import('@/features/project-brief/ProjectBriefView').then((mod) => ({
    default: mod.ProjectBriefView,
  })),
)
const ProjectClientReviewSection = lazy(() =>
  import('@/features/client-review/ProjectClientReviewSection').then((mod) => ({
    default: mod.ProjectClientReviewSection,
  })),
)
const DeliverablesChecklistView = lazy(() =>
  import('@/features/deliverables-checklist/DeliverablesChecklistView').then((mod) => ({
    default: mod.DeliverablesChecklistView,
  })),
)
const ClarificationQuestionsView = lazy(() =>
  import('@/features/clarification-questions/ClarificationQuestionsView').then((mod) => ({
    default: mod.ClarificationQuestionsView,
  })),
)
const BriefVersionHistoryPanel = lazy(() =>
  import('@/features/project-brief/BriefVersionHistoryPanel').then((mod) => ({
    default: mod.BriefVersionHistoryPanel,
  })),
)
const DocumentContentModal = lazy(() =>
  import('@/features/documents/DocumentContentModal').then((mod) => ({
    default: mod.DocumentContentModal,
  })),
)

function SectionLoadingFallback({ label = 'Loading view...' }: { label?: string }) {
  return (
    <section className="flex items-center justify-center gap-3 rounded-[14px] border border-outline bg-ivory p-10 text-[14px] text-ink-muted">
      <Loader2 className="size-4 animate-spin text-champagne" aria-hidden="true" />
      <span>{label}</span>
    </section>
  )
}

export function App() {
  const { status: authStatus, isDemoSession, error: authError, clearError: clearAuthError } = useAuth()
  const [hasEnteredWorkspace, setHasEnteredWorkspace] = useState(() =>
    typeof window !== 'undefined' ? isWorkspacePathname(window.location.pathname) : false,
  )
  const [forceLandingView, setForceLandingView] = useState(false)
  const [transitionPhase, setTransitionPhase] = useState<WorkspaceTransitionPhase>('idle')
  const [transitionOrigin, setTransitionOrigin] = useState<WorkspaceTransitionOrigin>({
    x: 0,
    y: 0,
    radius: 0,
  })
  const transitionTimersRef = useRef<number[]>([])
  const [searchQuery, setSearchQuery] = useState('')
  const [openHistoryProjectId, setOpenHistoryProjectId] = useState<string | null>(null)
  const {
    projects,
    activeWorkspace,
    activeSection,
    metrics,
    hasStoredAnonToken,
    isLoadingWorkspace,
    isLoadingSample,
    workspaceRevision,
    isGenerating,
    analysisProgress,
    isSavingBrief,
    isRegeneratingBrief,
    isClaiming,
    mutatingIds,
    errorMessage,
    retryAction,
    infoMessage,
    setActiveSection,
    startNewProject,
    loadWorkspace,
    loadJudgeSampleProject,
    resetAnalysisProgress,
    submitNewRequest,
    regenerateExistingProject,
    deleteProjectById,
    answerClarificationItem,
    saveBriefEdits,
    applyRestoredBriefVersion,
    applyProjectDocuments,
    applyProjectApprovalStatus,
    regenerateBriefFromClarifications,
    toggleDeliverableItem,
    claimCurrentAnonymousProject,
    dismissMessages,
  } = useProjectWorkspace()

  const activeProjectId = activeWorkspace?.project.id ?? null
  const isVersionHistoryOpen =
    openHistoryProjectId !== null && openHistoryProjectId === activeProjectId

  const versionHistory = useBriefVersionHistory({
    projectId: activeProjectId,
    currentBriefVersion: activeWorkspace?.current_brief?.version ?? null,
    isOpen: isVersionHistoryOpen,
    onBriefRestored: applyRestoredBriefVersion,
  })

  const projectDocs = useProjectDocuments({
    projectId: activeProjectId,
    documents: activeWorkspace?.documents ?? [],
    onDocumentsChange: applyProjectDocuments,
  })

  const clientReview = useProjectClientReview({
    projectId: activeProjectId,
    hasBrief: Boolean(activeWorkspace?.current_brief),
    isActive:
      activeSection === 'project-brief' || activeSection === 'clarification-questions',
    initialApprovalStatus: activeWorkspace?.project.approval_status ?? 'NONE',
    onApprovalStatusChange: applyProjectApprovalStatus,
  })

  const isJudgeSampleProjectLoaded = Boolean(
    activeWorkspace &&
      (activeWorkspace.project.title === 'ShopEase E-Commerce Platform' ||
        activeWorkspace.documents?.some(
          (doc) => doc.filename === 'ShopEase_Project_Requirements.pdf',
        )),
  )
  const hasSamplePdf = Boolean(
    activeWorkspace?.documents?.some(
      (doc) =>
        doc.filename === 'ShopEase_Project_Requirements.pdf' &&
        doc.extraction_status === 'COMPLETED',
    ),
  )

  function handleAnalyseSampleProject() {
    if (!activeWorkspace || isGenerating) {
      return
    }
    setActiveSection('request-input')
    void regenerateExistingProject({
      original_text: activeWorkspace.project.original_text,
      project_context: activeWorkspace.project.project_context,
    })
  }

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
          key={`${activeWorkspace?.project.id ?? 'new'}:${workspaceRevision}`}
          activeProjectId={activeWorkspace?.project.id ?? null}
          initialText={activeWorkspace?.project.original_text ?? ''}
          initialContext={activeWorkspace?.project.project_context ?? null}
          primaryUpdateLabel={isJudgeSampleProjectLoaded ? 'Analyse Sample Project' : undefined}
          isGenerating={isGenerating}
          analysisProgress={analysisProgress}
          documents={activeWorkspace?.documents ?? []}
          uploadItems={projectDocs.uploadItems}
          uploadBannerError={projectDocs.uploadBannerError}
          uploadBannerNotice={projectDocs.uploadBannerNotice}
          onClearUploadFeedback={projectDocs.clearUploadFeedback}
          onDismissAnalysisFailure={resetAnalysisProgress}
          onUploadExistingFiles={projectDocs.uploadFiles}
          onInspectDocument={(docId) => {
            void projectDocs.openDocumentViewer(docId, null)
          }}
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
            isGenerating={isGenerating}
            uploadItems={projectDocs.uploadItems}
            uploadBannerError={projectDocs.uploadBannerError}
            uploadBannerNotice={projectDocs.uploadBannerNotice}
            isRefreshingDocuments={projectDocs.isRefreshingList}
            documentListError={projectDocs.listError}
            mutatingDocIds={projectDocs.mutatingDocIds}
            onUploadDocuments={projectDocs.uploadFiles}
            onClearDocumentFeedback={projectDocs.clearUploadFeedback}
            onRefreshDocuments={projectDocs.refreshDocuments}
            onRefreshDocumentStatus={projectDocs.refreshDocumentStatus}
            onInspectDocument={(docId, targetPage) => {
              void projectDocs.openDocumentViewer(docId, targetPage ?? null)
            }}
            onReprocessDocument={projectDocs.reprocessDocument}
            onDeleteDocument={projectDocs.deleteDocument}
            onAnalyzeWithDocuments={async () => {
              await regenerateExistingProject()
            }}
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
            workspace={activeWorkspace}
            approvalStatus={clientReview.approvalStatus}
            isSaving={isSavingBrief}
            isRegenerating={isRegeneratingBrief}
            onSaveEdits={saveBriefEdits}
            onRegenerate={regenerateBriefFromClarifications}
            onOpenVersionHistory={() => setOpenHistoryProjectId(activeWorkspace.project.id)}
            onInspectDocument={(docId, targetPage) => {
              void projectDocs.openDocumentViewer(docId, targetPage ?? null)
            }}
            reviewSection={
              <Suspense fallback={<SectionLoadingFallback label="Loading client collaboration..." />}>
                <ProjectClientReviewSection
                  approvalStatus={clientReview.approvalStatus}
                  shareLinks={clientReview.shareLinks}
                  reviews={clientReview.reviews}
                  comments={clientReview.comments}
                  unreadClientCommentCount={clientReview.unreadClientCommentCount}
                  clarificationRequests={clientReview.clarificationRequests}
                  totalReviews={clientReview.totalReviews}
                  hasMoreReviews={clientReview.hasMoreReviews}
                  isLoading={clientReview.isLoading}
                  isCreating={clientReview.isCreating}
                  isPostingComment={clientReview.isPostingComment}
                  isLoadingMoreReviews={clientReview.isLoadingMoreReviews}
                  mutatingLinkIds={clientReview.mutatingLinkIds}
                  loadError={clientReview.loadError}
                  actionError={clientReview.actionError}
                  actionNotice={clientReview.actionNotice}
                  newlyCreatedInvite={clientReview.newlyCreatedInvite}
                  onRefresh={clientReview.refresh}
                  onCreateShareLink={clientReview.createShareLink}
                  onRefreshLinkStatus={clientReview.refreshShareLinkStatus}
                  onRevokeLink={clientReview.revokeShareLink}
                  onLoadMoreReviews={clientReview.loadMoreReviews}
                  onCreateOwnerComment={clientReview.createOwnerComment}
                  onMarkCommentsRead={clientReview.markCommentsRead}
                  onNavigateToClarifications={() =>
                    setActiveSection('clarification-questions')
                  }
                  onDismissInvite={clientReview.dismissNewlyCreatedInvite}
                  onClearFeedback={clientReview.clearFeedback}
                />
              </Suspense>
            }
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
            clientRequests={clientReview.clarificationRequests}
            projectTitle={activeWorkspace.project.title}
            mutatingIds={mutatingIds}
            mutatingClientRequestIds={clientReview.mutatingClarificationRequestIds}
            isRegeneratingBrief={isRegeneratingBrief}
            onSaveAnswer={answerClarificationItem}
            onUpdateClientRequest={clientReview.updateClarificationRequest}
            onRegenerateBrief={regenerateBriefFromClarifications}
          />
        )
    }
  }

  useEffect(() => {
    return () => {
      for (const timer of transitionTimersRef.current) {
        window.clearTimeout(timer)
      }
      transitionTimersRef.current = []
    }
  }, [])

  const enterWorkspaceWithReveal = useCallback(
    (event?: MouseEvent<HTMLButtonElement>) => {
      if (transitionPhase !== 'idle') {
        return
      }
      if (
        typeof window === 'undefined' ||
        window.matchMedia('(prefers-reduced-motion: reduce)').matches
      ) {
        setForceLandingView(false)
        setHasEnteredWorkspace(true)
        window.scrollTo({ top: 0, behavior: 'auto' })
        return
      }

      const vw = window.innerWidth
      const vh = window.innerHeight
      const rect = event?.currentTarget?.getBoundingClientRect()
      const x = rect ? rect.left + rect.width / 2 : vw / 2
      const y = rect ? rect.top + rect.height / 2 : vh / 2
      const radius = Math.ceil(Math.hypot(Math.max(x, vw - x), Math.max(y, vh - y))) + 24

      for (const timer of transitionTimersRef.current) {
        window.clearTimeout(timer)
      }
      transitionTimersRef.current = []

      setTransitionOrigin({ x, y, radius })
      setTransitionPhase('expanding')

      let innerFrameId = 0
      const outerFrameId = window.requestAnimationFrame(() => {
        innerFrameId = window.requestAnimationFrame(() => {
          setTransitionPhase('holding')
        })
      })

      transitionTimersRef.current.push(
        window.setTimeout(() => {
          setForceLandingView(false)
          setHasEnteredWorkspace(true)
          window.scrollTo({ top: 0, behavior: 'auto' })
        }, 780),
        window.setTimeout(() => {
          setTransitionPhase('fading')
        }, 980),
        window.setTimeout(() => {
          setTransitionPhase('idle')
          window.cancelAnimationFrame(outerFrameId)
          window.cancelAnimationFrame(innerFrameId)
        }, 1380),
      )
    },
    [transitionPhase],
  )

  const handleReturnToLanding = useCallback(() => {
    setForceLandingView(true)
    if (typeof window !== 'undefined') {
      window.scrollTo({ top: 0, behavior: 'auto' })
    }
  }, [])

  const showLandingPage =
    forceLandingView ||
    (activeWorkspace === null &&
      shouldShowLandingPage({
        authStatus,
        hasStoredAnonToken,
        hasEnteredWorkspace,
        pathname: typeof window !== 'undefined' ? window.location.pathname : undefined,
      }))

  if (showLandingPage) {
    return (
      <>
        <Suspense fallback={<SectionLoadingFallback label="Loading BriefReady..." />}>
          <LandingPage onEnterWorkspace={enterWorkspaceWithReveal} />
        </Suspense>
        <WorkspaceTransitionOverlay phase={transitionPhase} origin={transitionOrigin} />
      </>
    )
  }

  return (
    <>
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
        onReturnToLanding={handleReturnToLanding}
      >
        <div className="min-w-0 space-y-5">
          {authStatus === 'authenticated' && (isDemoSession || activeSection === 'request-input') ? (
            <JudgeDemoBanner
              isSampleLoaded={isJudgeSampleProjectLoaded}
              hasSamplePdf={hasSamplePdf}
              hasGeneratedReport={Boolean(activeWorkspace?.current_analysis_run)}
              isLoadingSample={isLoadingSample}
              isGenerating={isGenerating}
              onLoadSampleProject={() => {
                void loadJudgeSampleProject()
              }}
              onAnalyseSampleProject={handleAnalyseSampleProject}
            />
          ) : null}
          {authError &&
          !(errorMessage && authError.trim() === errorMessage.trim()) ? (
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
              onRetry={retryAction?.onRetry}
              retryLabel={retryAction?.label}
              onDismiss={() => {
                if (authError && authError.trim() === errorMessage.trim()) {
                  clearAuthError()
                }
                dismissMessages()
              }}
            />
          ) : null}
          {infoMessage ? (
            <WorkspaceNotice
              variant="info"
              message={infoMessage}
              onDismiss={dismissMessages}
            />
          ) : null}

          <Suspense fallback={<SectionLoadingFallback />}>
            {renderActiveSection()}
          </Suspense>
        </div>
      </AppLayout>

      {isVersionHistoryOpen && Boolean(activeWorkspace?.current_brief) ? (
        <Suspense fallback={null}>
          <BriefVersionHistoryPanel
            isOpen={true}
            projectTitle={activeWorkspace?.project.title ?? 'Project Brief'}
            mode={versionHistory.mode}
            onModeChange={versionHistory.setMode}
            onClose={() => setOpenHistoryProjectId(null)}
            versions={versionHistory.versions}
            totalVersions={versionHistory.totalVersions}
            hasMoreVersions={versionHistory.hasMoreVersions}
            currentVersionNumber={versionHistory.currentVersionNumber}
            isLoadingList={versionHistory.isLoadingList}
            isLoadingMore={versionHistory.isLoadingMore}
            listError={versionHistory.listError}
            selectedVersionNumber={versionHistory.selectedVersionNumber}
            selectedDetail={versionHistory.selectedDetail}
            isLoadingDetail={versionHistory.isLoadingDetail}
            detailError={versionHistory.detailError}
            compareFromVersion={versionHistory.compareFromVersion}
            compareToVersion={versionHistory.compareToVersion}
            comparison={versionHistory.comparison}
            isLoadingComparison={versionHistory.isLoadingComparison}
            compareError={versionHistory.compareError}
            isRestoring={versionHistory.isRestoring}
            restoreError={versionHistory.restoreError}
            restoreNotice={versionHistory.restoreNotice}
            onSelectVersion={versionHistory.selectVersion}
            onLoadMore={versionHistory.loadMoreVersions}
            onRetryList={() => versionHistory.reloadVersions()}
            onRetryDetail={() => {
              if (versionHistory.selectedVersionNumber !== null) {
                versionHistory.selectVersion(versionHistory.selectedVersionNumber)
              }
            }}
            onCompareWithCurrent={versionHistory.openCompareForVersion}
            onChangeCompareFrom={versionHistory.setCompareFromVersion}
            onChangeCompareTo={versionHistory.setCompareToVersion}
            onRetryComparison={() => {
              if (
                versionHistory.compareFromVersion !== null &&
                versionHistory.compareToVersion !== null
              ) {
                void versionHistory.reloadComparison(
                  versionHistory.compareFromVersion,
                  versionHistory.compareToVersion,
                )
              }
            }}
            onRestoreVersion={versionHistory.restoreVersion}
            onClearRestoreFeedback={versionHistory.clearRestoreFeedback}
          />
        </Suspense>
      ) : null}

      {projectDocs.viewerState.isOpen && Boolean(activeWorkspace) ? (
        <Suspense fallback={null}>
          <DocumentContentModal
            key={`${projectDocs.viewerState.documentId ?? 'none'}-${projectDocs.viewerState.targetPage ?? 'all'}`}
            isOpen={true}
            content={projectDocs.viewerState.content}
            targetPage={projectDocs.viewerState.targetPage}
            isLoading={projectDocs.viewerState.isLoading}
            error={projectDocs.viewerState.error}
            isMutating={
              projectDocs.viewerState.documentId
                ? projectDocs.mutatingDocIds.has(projectDocs.viewerState.documentId)
                : false
            }
            onClose={projectDocs.closeDocumentViewer}
            onRetryLoad={() => {
              if (projectDocs.viewerState.documentId) {
                void projectDocs.openDocumentViewer(
                  projectDocs.viewerState.documentId,
                  projectDocs.viewerState.targetPage,
                )
              }
            }}
            onReprocess={projectDocs.reprocessDocument}
          />
        </Suspense>
      ) : null}
      <WorkspaceTransitionOverlay phase={transitionPhase} origin={transitionOrigin} />
    </>
  )
}

export default App
